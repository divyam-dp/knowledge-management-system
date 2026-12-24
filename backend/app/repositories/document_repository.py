
from datetime import datetime, timezone, timedelta
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from app.db.mongodb import get_database
from app.repositories.resource_permission_repository import (
    delete_resource_permissions_for_resource,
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
        *_document_visibility_stages(user_id, user_role),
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
        *_document_visibility_stages(user_id, user_role),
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
    """Move an active document to the bin without deleting its file."""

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

    deleted_at = datetime.now(timezone.utc)

    update_fields = {
        "is_deleted": True,
        "deleted_at": deleted_at,
    }

    if deleted_by is not None:
        update_fields["deleted_by"] = deleted_by

    result = await collection.update_one(
        query,
        {
            "$set": update_fields,
        },
    )

    if result.matched_count == 0:
        return None

    find_query = {"_id": document_id}

    if organization_id is not None:
        find_query["organization_id"] = organization_id

    deleted_document = await collection.find_one(find_query)

    if deleted_document is None:
        return None

    deleted_document["id"] = deleted_document.pop("_id")

    return deleted_document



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
        *_document_visibility_stages(user_id, user_role),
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
        *_document_visibility_stages(user_id, user_role),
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
        *_document_visibility_stages(user_id, user_role),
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
    ## Permanently delete a document from Bin.
    ## Physical file deletion happens before MongoDB metadata deletion.
    ## Only documents within the 14-day retention period are eligible.

    db = get_database()
    collection = db[COLLECTION_NAME]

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

    if deleted_at is None:
        return {"status": "expired"}

    # Treat naive MongoDB datetimes as UTC.
    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=timezone.utc)

    retention_cutoff = datetime.now(timezone.utc) - timedelta(days=14)

    if deleted_at < retention_cutoff:
        return {"status": "expired"}

    storage_path = document.get("storage_path")

    if not storage_path:
        return {"status": "missing_path"}

    # Atomically claim the document to prevent concurrent restoration.
    claim_query = {
        "_id": document_id,
        "is_deleted": True,
        "deleted_at": document["deleted_at"],
        "permanent_delete_in_progress": {"$ne": True},
    }

    if organization_id is not None:
        claim_query["organization_id"] = organization_id

    claim_result = await collection.update_one(
        claim_query,
        {
            "$set": {
                "permanent_delete_in_progress": True,
            }
        },
    )

    if claim_result.matched_count == 0:
        return {"status": "conflict"}

    # Delete the physical file first.
    try:
        delete_file(storage_path)

    except FileNotFoundError:
        # The physical file is already absent.
        # Continue removing its Bin metadata.

        pass

    except (OSError, ValueError):
        # Keep MongoDB metadata so the operation can be investigated
        # or retried. Release the deletion claim.
        release_query = {
            "_id": document_id,
            "permanent_delete_in_progress": True,
        }

        if organization_id is not None:
            release_query["organization_id"] = organization_id

        await collection.update_one(
            release_query,
            {
                "$unset": {
                    "permanent_delete_in_progress": "",
                }
            },
        )

        return {"status": "storage_error"}

    # Remove metadata only after physical file deletion succeeds
    # or the physical file is confirmed missing.
    delete_query = {
        "_id": document_id,
        "is_deleted": True,
        "deleted_at": document["deleted_at"],
        "permanent_delete_in_progress": True,
    }

    if organization_id is not None:
        delete_query["organization_id"] = organization_id

    result = await collection.delete_one(delete_query)

    if result.deleted_count == 0:
        return {"status": "conflict"}

    await delete_resource_permissions_for_resource(
        resource_id=document_id,
        organization_id=organization_id or document["organization_id"],
    )

    return {
        "status": "deleted",
        "document_id": document_id,
        "name": document["name"],
    }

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
    if not document_ids:
        return []
    collection = get_database()[COLLECTION_NAME]
    query = {"_id": {"$in": document_ids}}
    if organization_id is not None:
        query["organization_id"] = organization_id
    cursor = collection.find(query)
    docs = await cursor.to_list(length=len(document_ids))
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
    reset_timestamps: bool = False,
) -> bool:
    collection = get_database()[COLLECTION_NAME]

    query = {"_id": document_id}
    if organization_id is not None:
        query["organization_id"] = organization_id

    set_fields = {
        "processing_status": status,
        "processing_stage": stage,
        "processing_progress": progress,
        "processing_error": str(error)[:2000] if error else None,
    }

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