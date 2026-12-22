from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pymongo import ASCENDING, ReturnDocument
from app.db.mongodb import get_database

COLLECTION_NAME = "processing_jobs"
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LEASE_SECONDS = 300

async def initialize_processing_job_indexes():
    # Create indexes required for job lookup and worker claiming.
    collection = get_database()[COLLECTION_NAME]

    await collection.create_index(
        [("id", ASCENDING)],
        unique=True,
        name="processing_job_id_unique",
    )

    await collection.create_index(
        [("status", ASCENDING), ("created_at", ASCENDING)],
        name="processing_job_status_created",
    )

    await collection.create_index(
        [("status", ASCENDING), ("lease_expires_at", ASCENDING)],
        name="processing_job_lease",
    )

    await collection.create_index(
        [("document_id", ASCENDING)],
        name="processing_job_document",
    )

async def create_processing_job(
    document_id: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> dict:
    # Create a pending processing job for an uploaded document.
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    job = {
        "id": str(uuid4()),
        "document_id": document_id,
        "status": "pending",
        "attempts": 0,
        "max_attempts": max_attempts,
        "created_at": now,
        "updated_at": now,
        "started_at": None,
        "completed_at": None,
        "worker_id": None,
        "lease_expires_at": None,
        "last_error": None,
    }

    await collection.insert_one(job)

    return job

async def cancel_document_processing_jobs(
    document_id: str,
    reason: str = "Document moved to Recycle Bin",
    session=None,
) -> int:
    """Cancel pending or active jobs associated with a document."""
    if not document_id:
        raise ValueError("document_id is required")

    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)

    result = await collection.update_many(
        {
            "document_id": document_id,
            "status": {"$in": ["pending", "processing"]},
        },
        {
            "$set": {
                "status": "cancelled",
                "cancelled_at": now,
                "cancellation_reason": reason[:500],
                "updated_at": now,
                "worker_id": None,
                "lease_expires_at": None,
            }
        },
        session=session,
    )

    return result.modified_count

async def delete_processing_jobs_for_document(
    document_id: str,
    session=None,
) -> int:
    """Delete all processing job records associated with a document."""
    if not document_id:
        raise ValueError("document_id is required")

    collection = get_database()[COLLECTION_NAME]

    result = await collection.delete_many(
        {"document_id": document_id},
        session=session,
    )

    return result.deleted_count

async def recover_exhausted_jobs() -> int:
    # Mark expired processing jobs as failed when retries are exhausted.
    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    result = await collection.update_many(
        {
            "status": "processing",
            "lease_expires_at": {"$lte": now},
            "$expr": {
                "$gte": ["$attempts", "$max_attempts"]
            },
        },
        {
            "$set": {
                "status": "failed",
                "updated_at": now,
                "worker_id": None,
                "lease_expires_at": None,
                "last_error": "Worker lease expired; maximum attempts reached",
            }
        },
    )

    return result.modified_count

async def claim_next_job(
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> dict | None:
    # Atomically claim the oldest available job.
    # Also allows another worker to reclaim a job whose lease has expired.
    if not worker_id or not worker_id.strip():
        raise ValueError("worker_id is required")
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be at least 1")

    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)
    lease_expires_at = now + timedelta(seconds=lease_seconds)

    await recover_exhausted_jobs()

    job = await collection.find_one_and_update(
        {
            "$or": [
                {
                    "status": "pending",
                    "$expr": {
                        "$lt": ["$attempts", "$max_attempts"]
                    },
                },
                {
                    "status": "processing",
                    "lease_expires_at": {"$lte": now},
                    "$expr": {
                        "$lt": ["$attempts", "$max_attempts"]
                    },
                },
            ]
        },
        {
            "$set": {
                "status": "processing",
                "worker_id": worker_id,
                "started_at": now,
                "updated_at": now,
                "lease_expires_at": lease_expires_at,
                "last_error": None,
            },
            "$inc": {
                "attempts": 1,
            },
        },
        sort=[("created_at", ASCENDING)],
        return_document=ReturnDocument.AFTER,
    )

    return job

async def renew_job_lease(
    job_id: str,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Extend the lease while the current worker owns the job."""

    if not worker_id or not worker_id.strip():
        raise ValueError("worker_id is required")

    if lease_seconds < 1:
        raise ValueError("lease_seconds must be at least 1")

    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    result = await collection.update_one(
        {
            "id": job_id,
            "status": "processing",
            "worker_id": worker_id,
            "lease_expires_at": {"$gt": now},
        },
        {
            "$set": {
                "lease_expires_at": now + timedelta(seconds=lease_seconds),
                "updated_at": now,
            }
        },
    )

    return result.modified_count == 1

async def mark_job_completed(
    job_id: str,
    worker_id: str,
) -> bool:
    """Mark a job completed if it is still owned by this worker."""
    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    result = await collection.update_one(
        {
            "id": job_id,
            "status": "processing",
            "worker_id": worker_id,
            "lease_expires_at": {"$gt": now},
        },
        {
            "$set": {
                "status": "completed",
                "completed_at": now,
                "updated_at": now,
                "worker_id": None,
                "lease_expires_at": None,
                "last_error": None,
            }
        },
    )

    return result.modified_count == 1



async def mark_job_failed(
    job_id: str,
    worker_id: str,
    error: str,
) -> bool:
    # Record failure and schedule retry if attempts remain.
    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    result = await collection.update_one(
        {
            "id": job_id,
            "status": "processing",
            "worker_id": worker_id,
            "lease_expires_at": {"$gt": now},
        },
        [
            {
                "$set": {
                    "status": {
                        "$cond": [
                            {"$gte": ["$attempts", "$max_attempts"]},
                            "failed",
                            "pending",
                        ]
                    },
                    "updated_at": now,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "last_error": str(error)[:2000],
                }
            }
        ],
    )

    return result.modified_count == 1
