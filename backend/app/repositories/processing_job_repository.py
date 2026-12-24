from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from app.db.mongodb import get_database

COLLECTION_NAME = "processing_jobs"
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LEASE_SECONDS = 300
ACTIVE_JOB_STATUSES = {"pending", "queued", "processing", "retrying", "extracting", "chunking", "embedding", "indexing"}

async def initialize_processing_job_indexes():
    collection = get_database()[COLLECTION_NAME]
    await collection.create_index([("id", ASCENDING)], unique=True, name="processing_job_id_unique")
    await collection.create_index([("status", ASCENDING), ("created_at", ASCENDING)], name="processing_job_status_created")
    await collection.create_index([("status", ASCENDING), ("lease_expires_at", ASCENDING)], name="processing_job_lease")
    await collection.create_index([("document_id", ASCENDING)], name="processing_job_document")
    await collection.create_index([("organization_id", ASCENDING), ("created_by", ASCENDING), ("created_at", DESCENDING)], name="processing_job_org_user_created")

async def create_processing_job(
    document_id: str,
    *,
    organization_id: str | None = None,
    created_by: str | None = None,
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
        "organization_id": organization_id,
        "created_by": created_by,
        "status": "queued",
        "stage": "queued",
        "attempts": 0,
        "max_attempts": max_attempts,
        "lifetime_attempts": 0,
        "lifetime_retries": 0,
        "created_at": now,
        "updated_at": now,
        "started_at": None,
        "completed_at": None,
        "cancelled_at": None,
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

async def get_processing_job_by_id(job_id: str, session=None) -> dict | None:
    return await get_database()[COLLECTION_NAME].find_one({"id": job_id}, session=session)

async def get_latest_job_for_document(document_id: str) -> dict | None:
    return await get_database()[COLLECTION_NAME].find_one(
        {"document_id": document_id},
        sort=[("created_at", DESCENDING)],
    )

async def list_processing_jobs_for_user(*, organization_id: str, user_id: str, limit: int = 50) -> list[dict]:
    cursor = get_database()[COLLECTION_NAME].find(
        {"organization_id": organization_id, "created_by": user_id}
    ).sort("created_at", DESCENDING).limit(max(1, min(limit, 100)))
    return await cursor.to_list(length=limit)

async def recover_exhausted_jobs() -> int:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    result = await collection.update_many(
        {
            "status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]},
            "lease_expires_at": {"$lte": now},
            "$expr": {"$gte": ["$attempts", "$max_attempts"]},
        },
        {"$set": {"status": "failed", "stage": "failed", "updated_at": now, "worker_id": None, "lease_expires_at": None, "last_error": "Worker lease expired; maximum attempts reached"}},
    )
    return result.modified_count

async def recover_stale_jobs_on_startup() -> int:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)

    result = await collection.update_many(
        {
            "status": {
                "$in": [
                    "processing",
                    "extracting",
                    "chunking",
                    "embedding",
                    "indexing",
                ]
            },
            "lease_expires_at": {"$lte": now},
            "$expr": {"$lt": ["$attempts", "$max_attempts"]},
        },
        {
            "$set": {
                "status": "queued",
                "stage": "queued",
                "updated_at": now,
                "worker_id": None,
                "lease_expires_at": None,
            }
        },
    )

    await recover_exhausted_jobs()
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
                    {"status": {"$in": ["pending", "queued", "retrying"]}, "$expr": {"$lt": ["$attempts", "$max_attempts"]}},
                    {"status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "lease_expires_at": {"$lte": now}, "$expr": {"$lt": ["$attempts", "$max_attempts"]}},
                ]
            },
            {
                "$set": {
                    "status": "processing",
                    "stage": "extracting",
                    "worker_id": worker_id,
                    "started_at": now,
                    "updated_at": now,
                    "lease_expires_at": lease_expires_at,
                    "last_error": None,
                },
                "$inc": {"attempts": 1},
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
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    now = datetime.now(timezone.utc)

    result = await get_database()[COLLECTION_NAME].update_one(
        {
            "id": job_id,
            "worker_id": worker_id,
            "status": {
                "$in": [
                    "processing",
                    "extracting",
                    "chunking",
                    "embedding",
                    "indexing",
                ]
            },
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

async def update_job_stage(job_id: str, worker_id: str, *, stage: str, status: str | None = None, lease_seconds: int = DEFAULT_LEASE_SECONDS) -> bool:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    lease_expires_at = now + timedelta(seconds=max(1, lease_seconds))
    result = await collection.update_one(
        {
            "id": job_id,
            "status": "processing",
            "worker_id": worker_id,
            "lease_expires_at": {"$gt": now},
        },
        {"id": job_id, "worker_id": worker_id, "status": {"$nin": ["completed", "failed", "cancelled"]}},
        {"$set": {"stage": stage, "status": status or stage, "updated_at": now, "lease_expires_at": lease_expires_at}},
    )
    return result.matched_count == 1

async def is_job_cancelled(job_id: str) -> bool:
    job = await get_database()[COLLECTION_NAME].find_one({"id": job_id}, {"status": 1})
    return bool(job and job.get("status") == "cancelled")

async def mark_job_completed(job_id: str, worker_id: str, session=None) -> bool:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    result = await collection.update_one(
        {"id": job_id, "status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "worker_id": worker_id},
        {"$set": {"status": "completed", "stage": "completed", "completed_at": now, "updated_at": now, "worker_id": None, "lease_expires_at": None, "last_error": None}},
        session=session,
    )
    return result.modified_count == 1

async def mark_job_failed(job_id: str, worker_id: str, error: str, session=None) -> bool:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    result = await collection.update_one(
        {"id": job_id, "status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "worker_id": worker_id},
        [
            {
                "$set": {
                    "status": {"$cond": [{"$gte": ["$attempts", "$max_attempts"]}, "failed", "retrying"]},
                    "stage": {"$cond": [{"$gte": ["$attempts", "$max_attempts"]}, "failed", "queued"]},
                    "updated_at": now,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "last_error": str(error)[:2000],
                    "completed_at": {"$cond": [{"$gte": ["$attempts", "$max_attempts"]}, now, None]},
                }
            }
        ],
        session=session,
    )
    return result.modified_count == 1

async def cancel_processing_job(job_id: str, *, organization_id: str | None = None) -> dict | None:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    query = {"id": job_id, "status": {"$in": ["pending", "queued", "retrying", "processing", "extracting", "chunking", "embedding", "indexing"]}}
    if organization_id is not None:
        query["organization_id"] = organization_id
    return await collection.find_one_and_update(
        query,
        {"$set": {"status": "cancelled", "stage": "cancelled", "cancelled_at": now, "updated_at": now, "worker_id": None, "lease_expires_at": None}},
        return_document=ReturnDocument.AFTER,
    )

async def cancel_processing_jobs_for_organization(
    organization_id: str,
    *,
    reason: str = "Cancelled by user",
) -> int:
    """Cancel all cancellable processing jobs for an organization (the queue).

    Cancels pending, queued, retrying, and actively-processing jobs so the
    frontend can clear the processing queue in one call.
    """
    if not organization_id:
        raise ValueError("organization_id is required")
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    cancellable_statuses = [
        "pending",
        "queued",
        "retrying",
        "processing",
        "extracting",
        "chunking",
        "embedding",
        "indexing",
    ]
    result = await collection.update_many(
        {
            "organization_id": organization_id,
            "status": {"$in": cancellable_statuses},
        },
        {
            "$set": {
                "status": "cancelled",
                "stage": "cancelled",
                "cancelled_at": now,
                "cancellation_reason": reason[:500],
                "updated_at": now,
                "worker_id": None,
                "lease_expires_at": None,
            }
        },
    )
    return result.modified_count

async def cancel_owned_processing_job(job_id: str, worker_id: str) -> bool:
    now = datetime.now(timezone.utc)
    result = await get_database()[COLLECTION_NAME].update_one(
        {
            "id": job_id,
            "worker_id": worker_id,
            "status": {
                "$in": [
                    "processing",
                    "extracting",
                    "chunking",
                    "embedding",
                    "indexing",
                ]
            },
        },
        {
            "$set": {
                "status": "cancelled",
                "stage": "cancelled",
                "cancelled_at": now,
                "updated_at": now,
                "worker_id": None,
                "lease_expires_at": None,
            }
        },
    )
    return result.modified_count == 1

async def request_job_retry(job_id: str, *, organization_id: str | None = None) -> dict | None:
    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    query = {"id": job_id, "status": {"$in": ["failed", "cancelled"]}}
    if organization_id is not None:
        query["organization_id"] = organization_id
    return await collection.find_one_and_update(
        query,
        [
            {
                "$set": {
                    "status": "queued",
                    "stage": "queued",
                    "updated_at": now,
                    "started_at": None,
                    "completed_at": None,
                    "cancelled_at": None,
                    "worker_id": None,
                    "lease_expires_at": None,
                    "last_error": None,
                    # Preserve retry history: fold current attempts into lifetime
                    # counters before resetting the per-job attempt counter.
                    "lifetime_attempts": {"$add": ["$lifetime_attempts", "$attempts"]},
                    "lifetime_retries": {"$add": ["$lifetime_retries", 1]},
                    "attempts": 0,
                }
            }
        ],
        return_document=ReturnDocument.AFTER,
    )

async def get_job_for_document(document_id: str, *, organization_id: str | None = None) -> dict | None:
    query = {"document_id": document_id}
    if organization_id is not None:
        query["organization_id"] = organization_id
    return await get_database()[COLLECTION_NAME].find_one(query, sort=[("created_at", DESCENDING)])
