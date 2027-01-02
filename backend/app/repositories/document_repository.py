from datetime import datetime, timezone, timedelta
from fastapi import HTTPException
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from app.db.mongodb import get_database
from uuid import uuid4
import asyncio
import logging
logger = logging.getLogger(__name__)

from app.repositories.resource_permission_repository import (
    delete_resource_permissions_for_resource,
)

from app.repositories.document_chunk_repository import (
    delete_document_chunks,
)
from app.repositories.processing_job_repository import (
    cancel_document_processing_jobs,
    delete_processing_jobs_for_document,
)

from app.storage.local_storage import delete_file

COLLECTION_NAME = "documents"

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)

async def initialize_document_indexes() -> None:
    """Create indexes required for document metadata operations."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    await collection.create_index([("name", ASCENDING)])
    await collection.create_index([("created_by", ASCENDING)])
    await collection.create_index([("folder_id", ASCENDING)])
    await collection.create_index(
        [("organization_id", ASCENDING), ("folder_id", ASCENDING)]
    )
    await collection.create_index(
        [("organization_id", ASCENDING), ("is_deleted", ASCENDING)]
    )
    await collection.create_index(
        [("status", ASCENDING), ("created_at", DESCENDING)]
    )
    await collection.create_index(
        [("is_deleted", ASCENDING), ("created_at", DESCENDING)]
    )
    await collection.create_index(
        [("organization_id", ASCENDING), ("processing_status", ASCENDING), ("created_at", DESCENDING)]
    )
    await collection.create_index([("processing_job_id", ASCENDING)])


def _document_visibility_stages(
    user_id: str | None,
    user_role: str | None,
    recipient_organization_id: str | None = None,
) -> list[dict]:
    """
    Restrict documents to those visible to the current user.

    Organization owner/admin can see every document in the
    organization. Other users must own the document or have
    an explicit resource_permissions record.
    """

    if user_role in {"owner", "admin"}:
        return []

    # Fail closed if identity information is missing.
    if not user_id:
        return [{"$match": {"_id": {"$exists": False}}}]

    return [
        {
            "$lookup": {
                "from": "resource_permissions",
                "let": {
                    "document_id": "$_id",
                    "document_org_id": "$organization_id",
                    "recipient_org_id": recipient_organization_id,
                },
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$and": [
                                    {
                                        "$eq": [
                                            "$resource_type",
                                            "document",
                                        ]
                                    },
                                    {
                                        "$eq": [
                                            "$resource_id",
                                            "$$document_id",
                                        ]
                                    },
                                    {
                                        "$eq": [
                                            "$organization_id",
                                            "$$document_org_id",
                                        ]
                                    },
                                    {
                                        "$eq": [
                                            "$user_id",
                                            user_id,
                                        ]
                                    },
                                    {
                                        "$or": [
                                            {
                                                "$eq": [
                                                    "$recipient_organization_id",
                                                    "$$recipient_org_id",
                                                ]
                                            },
                                            {
                                                "$and": [
                                                    {
                                                        "$eq": [
                                                            "$$recipient_org_id",
                                                            "$$document_org_id",
                                                        ]
                                                    },
                                                    {
                                                        "$eq": [
                                                            {
                                                                "$ifNull": [
                                                                    "$recipient_organization_id",
                                                                    "$$document_org_id",
                                                                ]
                                                            },
                                                            "$$document_org_id",
                                                        ]
                                                    },
                                                ]
                                            },
                                        ]
                                    },
                                    {
                                        "$ne": [
                                            {
                                                "$ifNull": [
                                                    "$status",
                                                    "active",
                                                ]
                                            },
                                            "revoked",
                                        ]
                                    },
                                    {
                                        "$eq": [
                                            {
                                                "$ifNull": [
                                                    "$revoked_at",
                                                    None,
                                                ]
                                            },
                                            None,
                                        ]
                                    },
                                ]
                            }
                        }
                    },
                    {"$limit": 1},
                ],
                "as": "_user_permissions",
            }
        },
        {
            "$match": {
                "$or": [
                    {"owner_id": user_id},
                    {"created_by": user_id},
                    {"uploaded_by": user_id},
                    {"_user_permissions.0": {"$exists": True}},
                ]
            }
        },
        {"$unset": "_user_permissions"},
    ]


async def document_name_exists(
    filename: str,
    folder_id: str | None,
    exclude_document_id: str | None = None,
    organization_id: str | None = None,
) -> bool:
    """
    Check whether an active document already uses this name
    within the specified folder.

    exclude_document_id is used during rename so the current
    document does not conflict with its own existing name.
    """

    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {
        "name": filename,
        "folder_id": folder_id,
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ],
    }

    if exclude_document_id is not None:
        query["_id"] = {"$ne": exclude_document_id}

    if organization_id is not None:
        query["organization_id"] = organization_id

    existing_document = await collection.find_one(
        query,
        {"_id": 1},
    )

    return existing_document is not None


async def create_document(document_data: dict) -> dict:
    # Insert document metadata into MongoDB.
    db = get_database()
    collection = db[COLLECTION_NAME]

    document = document_data.copy()

    # Map API identifier to MongoDB primary identifier.
    document["_id"] = document.pop("id")

    # Preserve the timestamp supplied by the caller.
    document.setdefault("created_at", datetime.now(timezone.utc))

    document.setdefault("is_deleted", False)

    await collection.insert_one(document)

    return {
        **document,
        "id": document["_id"],
    }

async def delete_document_metadata(document_id: str) -> bool:
    # Remove document metadata from MongoDB.
    collection = get_database()[COLLECTION_NAME]

    result = await collection.delete_one({"_id": document_id})

    return result.deleted_count == 1

async def get_document_by_id(
    document_id: str,
    organization_id: str | None = None,
) -> dict | None:
    # Retrieve a document using its UUID.
    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {"_id": document_id}

    if organization_id is not None:
        query["organization_id"] = organization_id

    document = await collection.find_one(query)

    if document is None:
        return None

    document["id"] = document.pop("_id")

    return document


async def get_documents_by_name(
    filename: str,
    organization_id: str | None = None,
    user_id: str | None = None,
    user_role: str | None = None,
) -> list[dict]:
    """Retrieve visible active documents matching an exact filename."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "name": filename,
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ],
    }

    if organization_id is not None:
        query["organization_id"] = organization_id

    pipeline = [
        {"$match": query},
        *_document_visibility_stages(
            user_id,
            user_role,
            recipient_organization_id=organization_id,
        ),
        {"$sort": {"created_at": DESCENDING, "_id": DESCENDING}},
        {"$limit": 100},
    ]

    cursor = await collection.aggregate(pipeline)
    documents = await cursor.to_list(length=100)

    for document in documents:
        document["id"] = document.pop("_id")

    return documents


async def get_documents_paginated(
    page: int,
    limit: int,
    organization_id: str | None = None,
    user_id: str | None = None,
    user_role: str | None = None,
) -> dict:
    """Retrieve a paginated list of documents visible to the user."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ]
    }

    if organization_id is not None:
        query["organization_id"] = organization_id

    skip = (page - 1) * limit

    pipeline = [
        {"$match": query},
        *_document_visibility_stages(
            user_id,
            user_role,
            recipient_organization_id=organization_id,
        ),
        {
            "$facet": {
                "items": [
                    {
                        "$sort": {
                            "created_at": DESCENDING,
                            "_id": DESCENDING,
                        }
                    },
                    {"$skip": skip},
                    {"$limit": limit},
                    {"$addFields": {"id": "$_id"}},
                    {"$project": {"_id": 0}},
                ],
                "metadata": [
                    {"$count": "total"},
                ],
            }
        },
    ]

    cursor = await collection.aggregate(pipeline)
    result = await cursor.to_list(length=1)

    if not result:
        return {"items": [], "total": 0}

    facet_result = result[0]
    metadata = facet_result.get("metadata", [])

    return {
        "items": facet_result.get("items", []),
        "total": metadata[0]["total"] if metadata else 0,
    }

async def rename_document(
    document_id: str,
    new_name: str,
    organization_id: str | None = None,
) -> dict | None:
    """
    Rename an active document in MongoDB.

    Only the document name is updated.
    The document ID and physical storage information remain unchanged.
    """

    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {
        "_id": document_id,
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ],
    }

    if organization_id is not None:
        query["organization_id"] = organization_id

    result = await collection.update_one(
        query,
        {
            "$set": {
                "name": new_name,
            }
        },
    )

    if result.matched_count == 0:
        return None

    find_query = {"_id": document_id}

    if organization_id is not None:
        find_query["organization_id"] = organization_id

    updated_document = await collection.find_one(find_query)

    if updated_document is None:
        return None

    updated_document["id"] = updated_document.pop("_id")

    return updated_document

async def soft_delete_document(
    document_id: str,
    deleted_by: str | None = None,
    organization_id: str | None = None,
) -> dict | None:
    """Move an active document to the bin and cancel its processing jobs."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {
        "_id": document_id,
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ],
        "permanent_delete_in_progress": {"$ne": True},
    }

    if organization_id is not None:
        query["organization_id"] = organization_id

    deleted_at = datetime.now(timezone.utc)

    update_fields = {
        "is_deleted": True,
        "deleted_at": deleted_at,
    }

    if deleted_by is not None:
        update_fields["deleted_by"] = deleted_by

    async def transaction_callback(session):
        deleted_document = await collection.find_one_and_update(
            query,
            {"$set": update_fields},
            return_document=ReturnDocument.AFTER,
            session=session,
        )

        if deleted_document is None:
            return None

        await cancel_document_processing_jobs(
            document_id=document_id,
            reason="Document moved to Recycle Bin",
            session=session,
        )

        deleted_document["id"] = deleted_document.pop("_id")

        return deleted_document

    async with db.client.start_session() as session:
        return await session.with_transaction(transaction_callback)

async def get_deleted_documents_paginated(
    page: int,
    limit: int,
    organization_id: str,
    user_id: str | None = None,
    user_role: str | None = None,
) -> dict:
    """Retrieve deleted documents visible to the current user."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "is_deleted": True,
        "organization_id": organization_id,
    }

    skip = (page - 1) * limit

    pipeline = [
        {"$match": query},
        *_document_visibility_stages(
            user_id,
            user_role,
            recipient_organization_id=organization_id,
        ),
        {
            "$facet": {
                "items": [
                    {
                        "$sort": {
                            "deleted_at": DESCENDING,
                            "_id": DESCENDING,
                        }
                    },
                    {"$skip": skip},
                    {"$limit": limit},
                    {"$addFields": {"id": "$_id"}},
                    {"$project": {"_id": 0}},
                ],
                "metadata": [{"$count": "total"}],
            }
        },
    ]

    cursor = await collection.aggregate(pipeline)
    result = await cursor.to_list(length=1)

    if not result:
        return {"items": [], "total": 0}

    facet_result = result[0]
    metadata = facet_result.get("metadata", [])

    return {
        "items": facet_result.get("items", []),
        "total": metadata[0]["total"] if metadata else 0,
    }


async def get_deleted_documents_by_name(
    filename: str,
    organization_id: str,
    user_id: str | None = None,
    user_role: str | None = None,
) -> list[dict]:
    """Find deleted documents visible to the user by exact filename."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "name": filename,
        "is_deleted": True,
        "organization_id": organization_id,
    }

    pipeline = [
        {"$match": query},
        *_document_visibility_stages(
            user_id,
            user_role,
            recipient_organization_id=organization_id,
        ),
        {"$sort": {"deleted_at": DESCENDING, "_id": DESCENDING}},
        {"$limit": 100},
        {"$addFields": {"id": "$_id"}},
        {"$project": {"_id": 0}},
    ]

    cursor = await collection.aggregate(pipeline)
    return await cursor.to_list(length=100)


async def get_deleted_document_by_id(
    document_id: str,
    organization_id: str,
    user_id: str | None = None,
    user_role: str | None = None,
) -> dict | None:
    """Retrieve a deleted document only if visible to the current user."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "_id": document_id,
        "is_deleted": True,
        "organization_id": organization_id,
    }

    pipeline = [
        {"$match": query},
        *_document_visibility_stages(
            user_id,
            user_role,
            recipient_organization_id=organization_id,
        ),
        {"$limit": 1},
        {"$addFields": {"id": "$_id"}},
        {"$project": {"_id": 0}},
    ]

    cursor = await collection.aggregate(pipeline)
    documents = await cursor.to_list(length=1)

    return documents[0] if documents else None

async def restore_document(
    document_id: str,
    organization_id: str | None = None,
) -> dict:
    # Restore a document from Bin within the 14-day retention period, at original file location
    db = get_database()
    collection = db[COLLECTION_NAME]

    # Find the document only if it is currently in Bin.
    find_query = {
        "_id": document_id,
        "is_deleted": True,
        "permanent_delete_in_progress": {"$ne": True},
    }

    if organization_id is not None:
        find_query["organization_id"] = organization_id

    document = await collection.find_one(find_query)

    if document is None:
        return {"status": "not_found"}

    deleted_at = document.get("deleted_at")

    # Documents without a deletion timestamp cannot be safely restored.
    if deleted_at is None:
        return {"status": "expired"}

    # PyMongo may return a naive datetime. Treat it as UTC.
    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)
    retention_cutoff = now - timedelta(days=14)

    if deleted_at < retention_cutoff:
        return {"status": "expired"}

    # Prevent restoring a document if an active document
    # already has the same name in its original folder.
    duplicate_exists = await document_name_exists(
        filename=document["name"],
        folder_id=document.get("folder_id"),
        organization_id=organization_id,
    )

    if duplicate_exists:
        return {"status": "conflict"}

    # Use the original deletion timestamp in the update query
    # to prevent restoring a document changed concurrently.
    restore_query = {
        "_id": document_id,
        "is_deleted": True,
        "deleted_at": document["deleted_at"],
        "permanent_delete_in_progress": {"$ne": True},
    }

    if organization_id is not None:
        restore_query["organization_id"] = organization_id

    result = await collection.update_one(
        restore_query,
        {
            "$set": {
                "is_deleted": False,
                "status": "active",
            },
            "$unset": {
                "deleted_at": "",
                "deleted_by": "",
            },
        },
    )

    if result.matched_count == 0:
        return {"status": "conflict"}

    restored_query = {
        "_id": document_id,
        "is_deleted": False,
    }

    if organization_id is not None:
        restored_query["organization_id"] = organization_id

    restored_document = await collection.find_one(restored_query)

    if restored_document is None:
        return {"status": "conflict"}

    restored_document["id"] = restored_document.pop("_id")

    return {
        "status": "restored",
        "document": restored_document,
    }


async def permanently_delete_document(
    document_id: str,
    organization_id: str | None = None,
) -> dict:
    """Permanently remove a deleted document and all associated data."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    find_query = {
        "_id": document_id,
        "is_deleted": True,
    }

    if organization_id is not None:
        find_query["organization_id"] = organization_id

    document = await collection.find_one(find_query)

    if document is None:
        return {"status": "not_found"}

    storage_path = document.get("storage_path")
    if not storage_path:
        return {"status": "missing_path"}

    document_org_id = document.get("organization_id")
    if not document_org_id:
        return {"status": "missing_organization"}

    now = datetime.now(timezone.utc)
    lease_cutoff = now - timedelta(minutes=5)
    deletion_token = str(uuid4())

    # Claim the document or reclaim an abandoned deletion.
    claim_query = {
        "_id": document_id,
        "is_deleted": True,
        "$or": [
            {"permanent_delete_in_progress": {"$ne": True}},
            {
                "permanent_delete_in_progress": True,
                "$or": [
                    {"permanent_delete_started_at": {"$lte": lease_cutoff}},
                    {"permanent_delete_started_at": {"$exists": False}},
                ],
            },
        ],
    }

    if organization_id is not None:
        claim_query["organization_id"] = organization_id

    claim_result = await collection.update_one(
        claim_query,
        {
            "$set": {
                "permanent_delete_in_progress": True,
                "permanent_delete_started_at": now,
                "permanent_delete_token": deletion_token,
            },
            "$unset": {
                "permanent_delete_file_deleted_at": "",
                "permanent_delete_failure_at": "",
            },
        },
    )

    if claim_result.matched_count == 0:
        return {"status": "conflict"}

    lease_lost = asyncio.Event()
    stop_heartbeat = asyncio.Event()

    async def renew_deletion_lease():
        while not stop_heartbeat.is_set():
            try:
                await asyncio.wait_for(
                    stop_heartbeat.wait(),
                    timeout=30,
                )
                break
            except asyncio.TimeoutError:
                pass

            try:
                renewal_result = await collection.update_one(
                    {
                        "_id": document_id,
                        "is_deleted": True,
                        "permanent_delete_token": deletion_token,
                    },
                    {
                        "$set": {
                            "permanent_delete_started_at": datetime.now(
                                timezone.utc
                            ),
                        }
                    },
                )

                if renewal_result.matched_count != 1:
                    lease_lost.set()
                    break

            except Exception:
                logger.exception(
                    "Failed to renew permanent deletion lease for %s",
                    document_id,
                )
                lease_lost.set()
                break

    heartbeat_task = asyncio.create_task(renew_deletion_lease())

    try:
        # Cancel active processing jobs before deleting the file.
        await cancel_document_processing_jobs(
            document_id=document_id,
            reason="Document permanently deleted",
        )

        if lease_lost.is_set():
            return {"status": "conflict"}

        # Physical storage deletion is outside MongoDB transactions.
        try:
            await asyncio.to_thread(delete_file, storage_path)
        except (HTTPException, OSError, ValueError):
            await collection.update_one(
                {
                    "_id": document_id,
                    "permanent_delete_token": deletion_token,
                },
                {
                    "$unset": {
                        "permanent_delete_in_progress": "",
                        "permanent_delete_started_at": "",
                        "permanent_delete_token": "",
                        "permanent_delete_file_deleted_at": "",
                        "permanent_delete_failure_at": "",
                    }
                },
            )
            return {"status": "storage_error"}

        if lease_lost.is_set():
            return {"status": "conflict"}

        try:
            await collection.update_one(
                {
                    "_id": document_id,
                    "permanent_delete_token": deletion_token,
                },
                {
                    "$set": {
                        "permanent_delete_file_deleted_at": datetime.now(
                            timezone.utc
                        ),
                    }
                },
            )
        except Exception:
            logger.exception(
                "Failed to record file deletion for %s",
                document_id,
            )
            return {"status": "cleanup_pending"}

        if lease_lost.is_set():
            return {"status": "conflict"}

        # Clean up all MongoDB records atomically.
        async def transaction_callback(session):
            if lease_lost.is_set():
                raise RuntimeError(
                    "Document deletion lease was lost."
                )

            active_document = await collection.find_one(
                {
                    "_id": document_id,
                    "organization_id": document_org_id,
                    "is_deleted": True,
                    "permanent_delete_token": deletion_token,
                },
                session=session,
            )

            if active_document is None:
                raise RuntimeError(
                    "Document deletion claim was lost before database cleanup."
                )

            await delete_document_chunks(
                document_id=document_id,
                organization_id=document_org_id,
                session=session,
            )

            await delete_resource_permissions_for_resource(
                resource_id=document_id,
                organization_id=document_org_id,
                session=session,
            )

            await delete_processing_jobs_for_document(
                document_id=document_id,
                session=session,
            )

            result = await collection.delete_one(
                {
                    "_id": document_id,
                    "organization_id": document_org_id,
                    "is_deleted": True,
                    "permanent_delete_token": deletion_token,
                },
                session=session,
            )

            if result.deleted_count != 1:
                raise RuntimeError(
                    "Document metadata could not be deleted."
                )

            return True

        try:
            async with db.client.start_session() as session:
                await session.with_transaction(transaction_callback)
        except Exception:
            logger.exception(
                "Database cleanup failed for permanent deletion of %s",
                document_id,
            )
            if lease_lost.is_set():
                return {"status": "conflict"}

            try:
                await collection.update_one(
                    {
                        "_id": document_id,
                        "permanent_delete_token": deletion_token,
                    },
                    {
                        "$set": {
                            "permanent_delete_failure_at": datetime.now(
                                timezone.utc
                            ),
                        }
                    },
                )
            except Exception:
                logger.exception(
                    "Failed to record cleanup failure for %s",
                    document_id,
                )

            return {"status": "cleanup_pending"}

        return {
            "status": "deleted",
            "document_id": document_id,
            "name": document.get("name"),
        }

    finally:
        # Always stop the heartbeat, including on errors and early returns.
        stop_heartbeat.set()
        await heartbeat_task


async def recover_interrupted_permanent_deletions(limit: int = 20) -> int:
    if limit < 1:
        raise ValueError("limit must be at least 1")

    collection = get_database()[COLLECTION_NAME]
    lease_cutoff = datetime.now(timezone.utc) - timedelta(minutes=5)

    cursor = collection.find(
        {
            "is_deleted": True,
            "permanent_delete_in_progress": True,
            "$or": [
                {"permanent_delete_started_at": {"$lte": lease_cutoff}},
                {"permanent_delete_started_at": {"$exists": False}},
            ],
        },
        {"_id": 1, "organization_id": 1},
    ).limit(limit)

    stale_documents = await cursor.to_list(length=limit)
    recovered = 0

    for stale_document in stale_documents:
        document_id = stale_document.get("_id")
        if not document_id:
            continue

        try:
            result = await permanently_delete_document(
                str(document_id),
                organization_id=stale_document.get("organization_id"),
            )
        except Exception:
            logger.exception(
                "Recovery failed for interrupted permanent deletion of %s",
                document_id,
            )
            continue

        if result.get("status") == "deleted":
            recovered += 1

    return recovered


async def move_document(
    document_id: str,
    destination_folder_id: str | None,
    organization_id: str | None = None,
) -> dict | None:
    # Move an active document to another folder or root.

    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {
        "_id": document_id,
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ],
    }

    if organization_id is not None:
        query["organization_id"] = organization_id

    result = await collection.update_one(
        query,
        {
            "$set": {
                "folder_id": destination_folder_id,
            }
        },
    )

    if result.matched_count == 0:
        return None

    find_query = {"_id": document_id}

    if organization_id is not None:
        find_query["organization_id"] = organization_id

    updated_document = await collection.find_one(find_query)

    if updated_document is None:
        return None

    updated_document["id"] = updated_document.pop("_id")

    return updated_document

async def update_document_processing_result(
    document_id: str,
    processing_summary: dict,
) -> bool:
    collection = get_database()[COLLECTION_NAME]

    result = await collection.update_one(
        {"_id": document_id},
        {
            "$set": {
                "processing_status": "completed",
                "processing_summary": processing_summary,
                "processing_summary_logged": False,
            }
        },
    )

    return result.matched_count == 1


async def get_documents_by_ids(
    document_ids: list[str],
    *,
    organization_id: str | None = None,
) -> list[dict]:
    unique_ids = list(dict.fromkeys(document_ids))
    if not unique_ids:
        return []
    collection = get_database()[COLLECTION_NAME]
    query = {"_id": {"$in": unique_ids}}
    if organization_id is not None:
        query["organization_id"] = organization_id
    cursor = collection.find(query)
    docs = await cursor.to_list(length=len(unique_ids))
    for doc in docs:
        doc["id"] = doc.pop("_id")
    return docs

async def set_document_processing_state(
    document_id: str,
    *,
    organization_id: str | None = None,
    status: str,
    stage: str | None = None,
    progress: int | None = None,
    error: str | None = None,
    job_id: str | None = None,
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
    chunk_count: int | None = None,
    reset_timestamps: bool = False,
) -> bool:
    collection = get_database()[COLLECTION_NAME]

    query = {"_id": document_id}
    if organization_id is not None:
        query["organization_id"] = organization_id

    # Do not overwrite terminal statuses with non-terminal updates.
    terminal_statuses = {"completed", "failed", "cancelled"}
    existing = await collection.find_one(query, {"processing_status": 1})
    if existing and existing.get("processing_status") in terminal_statuses:
        if status not in terminal_statuses:
            return False

    set_fields = {
        "processing_status": status,
        "processing_stage": stage,
        "processing_progress": progress,
        "processing_error": str(error)[:2000] if error else None,
    }

    if chunk_count is not None:
        set_fields["chunk_count"] = chunk_count

    if job_id is not None:
        set_fields["processing_job_id"] = job_id

    if not reset_timestamps:
        if started_at is not None:
            set_fields["processing_started_at"] = started_at

        if completed_at is not None:
            set_fields["processing_completed_at"] = completed_at

    update = {"$set": set_fields}

    if reset_timestamps:
        update["$unset"] = {
            "processing_started_at": "",
            "processing_completed_at": "",
        }

    result = await collection.update_one(query, update)
    return result.matched_count == 1
