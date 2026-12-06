
from datetime import datetime, timezone

from pymongo import ASCENDING, DESCENDING

from app.db.mongodb import get_database


COLLECTION_NAME = "documents"


async def initialize_document_indexes() -> None:
    """Create indexes required for document metadata operations."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    await collection.create_index([("name", ASCENDING)])

    await collection.create_index([("created_by", ASCENDING)])

    await collection.create_index([("folder_id", ASCENDING)])

    await collection.create_index(
        [("status", ASCENDING), ("created_at", DESCENDING)]
    )

    await collection.create_index(
        [("is_deleted", ASCENDING), ("created_at", DESCENDING)]
    )


async def document_name_exists(
    filename: str,
    folder_id: str | None,
    exclude_document_id: str | None = None,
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

    existing_document = await collection.find_one(
        query,
        {"_id": 1},
    )

    return existing_document is not None


async def create_document(document_data: dict) -> dict:
    """Insert document metadata into MongoDB."""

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


async def get_document_by_id(document_id: str) -> dict | None:
    """Retrieve a document using its UUID."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    document = await collection.find_one({"_id": document_id})

    if document is None:
        return None

    document["id"] = document.pop("_id")

    return document


async def get_documents_by_name(filename: str) -> list[dict]:
    """Retrieve active documents matching an exact filename."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    cursor = collection.find({
        "name": filename,
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ],
    })

    documents = await cursor.to_list(length=100)

    for document in documents:
        document["id"] = document.pop("_id")

    return documents


async def get_documents_paginated(page: int, limit: int) -> dict:
    """Retrieve a paginated list of active documents."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {
        "$or": [
            {"is_deleted": False},
            {"is_deleted": {"$exists": False}},
        ]
    }

    skip = (page - 1) * limit

    total = await collection.count_documents(query)

    cursor = (
        collection.find(query)
        .sort([
            ("created_at", DESCENDING),
            ("_id", DESCENDING),
        ])
        .skip(skip)
        .limit(limit)
    )

    documents = await cursor.to_list(length=limit)

    for document in documents:
        document["id"] = document.pop("_id")

    return {
        "items": documents,
        "total": total,
    }

async def rename_document(
    document_id: str,
    new_name: str,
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

    updated_document = await collection.find_one(
        {"_id": document_id}
    )

    if updated_document is None:
        return None

    updated_document["id"] = updated_document.pop("_id")

    return updated_document

async def soft_delete_document(document_id: str) -> dict | None:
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

    deleted_at = datetime.now(timezone.utc)

    result = await collection.update_one(
        query,
        {
            "$set": {
                "is_deleted": True,
                "deleted_at": deleted_at,
            }
        },
    )

    if result.matched_count == 0:
        return None

    deleted_document = await collection.find_one(
        {"_id": document_id}
    )

    if deleted_document is None:
        return None

    deleted_document["id"] = deleted_document.pop("_id")

    return deleted_document


async def get_deleted_documents_paginated(
    page: int,
    limit: int,
) -> dict:
    """Retrieve deleted documents with pagination."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    query = {"is_deleted": True}
    skip = (page - 1) * limit

    total = await collection.count_documents(query)

    cursor = (
        collection.find(query)
        .sort([
            ("deleted_at", DESCENDING),
            ("_id", DESCENDING),
        ])
        .skip(skip)
        .limit(limit)
    )

    documents = await cursor.to_list(length=limit)

    for document in documents:
        document["id"] = document.pop("_id")

    return {
        "items": documents,
        "total": total,
    }


async def get_deleted_documents_by_name(
    filename: str,
) -> list[dict]:
    """Find deleted documents by exact filename."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    cursor = collection.find({
        "name": filename,
        "is_deleted": True,
    }).sort("deleted_at", DESCENDING)

    documents = await cursor.to_list(length=100)

    for document in documents:
        document["id"] = document.pop("_id")

    return documents


async def get_deleted_document_by_id(
    document_id: str,
) -> dict | None:
    """Retrieve a deleted document using its UUID."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    document = await collection.find_one({
        "_id": document_id,
        "is_deleted": True,
    })

    if document is None:
        return None

    document["id"] = document.pop("_id")

    return document
