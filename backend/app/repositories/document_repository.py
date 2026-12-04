from datetime import datetime, timezone
from pymongo import ASCENDING, DESCENDING
from app.db.mongodb import get_database

COLLECTION_NAME = "documents"

async def initialize_document_indexes() -> None:
    # Create indexes required for document metadata operations.
    
    db = get_database()
    collection = db[COLLECTION_NAME]

    await collection.create_index([("name", ASCENDING)])

    await collection.create_index([("created_by", ASCENDING)])

    await collection.create_index([("folder_id", ASCENDING)])

    await collection.create_index([("status", ASCENDING), ("created_at", DESCENDING)])

    await collection.create_index([("is_deleted", ASCENDING), ("created_at", DESCENDING)])


async def create_document(document_data: dict) -> dict:
    # Insert document metadata into MongoDB.
    
    db = get_database()
    collection = db[COLLECTION_NAME]
    
    document = document_data.copy()

    # Map API identifier to MongoDB primary identifier
    document["_id"] = document.pop("id")

    # Preserve the timestamp supplied by the caller
    document.setdefault("created_at", datetime.now(timezone.utc))

    document.setdefault("is_deleted", False)

    await collection.insert_one(document)

    return {
        **document,
        "id": document["_id"],
    }


async def get_document_by_id(document_id: str) -> dict | None:
    # Retrieve a document using its UUID.
    
    db = get_database()
    collection = db[COLLECTION_NAME]
    document = await collection.find_one({"_id": document_id})
    if document is None:
        return None
    
    document["id"] = document.pop("_id")
         
    return document
