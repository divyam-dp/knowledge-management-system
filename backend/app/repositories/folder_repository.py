from datetime import datetime, timezone
from pymongo import ASCENDING
from app.db.mongodb import get_database

COLLECTION_NAME = "folders"


async def initialize_folder_indexes() -> None:
    # Create indexes required for folder operations.
    db = get_database()
    collection = db[COLLECTION_NAME]

    await collection.create_index(
        [("parent_folder_id", ASCENDING)]
    )

    await collection.create_index(
        [("is_deleted", ASCENDING)]
    )


async def create_folder(folder_data: dict) -> dict:
    #Create a new folder.
    db = get_database()
    collection = db[COLLECTION_NAME]

    folder = folder_data.copy()
    folder["_id"] = folder.pop("id")

    folder.setdefault("created_at", datetime.now(timezone.utc))
    folder.setdefault("updated_at", datetime.now(timezone.utc))
    folder.setdefault("is_deleted", False)

    await collection.insert_one(folder)

    return {
        **folder,
        "id": folder["_id"],
    }


async def get_folders(
    parent_folder_id: str | None = None,
) -> list[dict]:
    # List folders under a specified parent.

    db = get_database()
    collection = db[COLLECTION_NAME]

    cursor = collection.find({
        "parent_folder_id": parent_folder_id,
        "is_deleted": False,
    }).sort("name", ASCENDING)

    folders = await cursor.to_list(length=1000)

    for folder in folders:
        folder["id"] = folder.pop("_id")

    return folders


async def folder_name_exists(
    name: str,
    parent_folder_id: str | None,
) -> bool:
    #Check for duplicate folder names under the same parent.

    db = get_database()
    collection = db[COLLECTION_NAME]

    existing = await collection.find_one(
        {
            "name": name,
            "parent_folder_id": parent_folder_id,
            "is_deleted": False,
        },
        {"_id": 1},
    )

    return existing is not None

async def get_folder_by_id(folder_id: str) -> dict | None:
    # Retrieve an active folder by ID.
    db = get_database()
    collection = db[COLLECTION_NAME]

    folder = await collection.find_one({
        "_id": folder_id,
        "is_deleted": False,
    })

    if folder is None:
        return None

    folder["id"] = folder.pop("_id")

    return folder

async def rename_folder(folder_id:str, new_name:str) -> dict | None:
    db = get_database()
    collection = db[COLLECTION_NAME]
    
    result = await collection.update_one(
        {
            "_id": folder_id,
            "is_deleted": False,
        },
        {
            "$set":{
                "name" : new_name,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )
    if result.matched_count == 0:
        return None
    return await get_folder_by_id(folder_id)

async def get_folder_contents(folder_id: str) -> dict:
    # retrive folder's active files and subfolders
    db = get_database()
    folder_collection = db["folders"]
    
    child_folder_cursor = folder_collection.find({
        "parent_folder": folder_id,
        "is_deleted": False,
    }).sort("name", ASCENDING)
    
    child_folders = await child_folder_cursor.to_list(length=1000)
    
    for folder in child_folders:
        folder["id"] = folder.pop("_id")
        
    document_collection = db["documents"]
    document_cursor = document_collection.find({
            "folder_id": folder_id,
            "$or": [{"is_deleted": False},
                    {"is_deleted": {"$exists": False}},]            
        }).sort("name", ASCENDING)
    
    documents = await document_cursor.to_list(length=1000)
    
    for document in documents:
        document["id"] = document.pop("_id")
    
    return{
        "child_folders": child_folders,
        "documents": documents,
        "total_folders": len(child_folders),
        "total_documents": len(documents),
    }
    

async def folder_has_documents(folder_id: str) -> bool:
    """Check whether an active folder contains active documents."""

    db = get_database()
    collection = db["documents"]

    document = await collection.find_one(
        {
            "folder_id": folder_id,
            "$or": [
                {"is_deleted": False},
                {"is_deleted": {"$exists": False}},
            ],
        },
        {"_id": 1},
    )

    return document is not None


async def folder_has_child_folders(folder_id: str) -> bool:
    """Check whether an active folder contains active child folders."""

    db = get_database()
    collection = db[COLLECTION_NAME]

    child_folder = await collection.find_one(
        {
            "parent_folder_id": folder_id,
            "is_deleted": False,
        },
        {"_id": 1},
    )

    return child_folder is not None


async def soft_delete_folder(folder_id: str) -> dict | None:
    # Soft-delete a folder without physically removing its record.
    db = get_database()
    collection = db[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    result = await collection.update_one(
        {
            "_id": folder_id,
            "is_deleted": False,
        },
        {
            "$set": {
                "is_deleted": True,
                "deleted_at": now,
                "updated_at": now,
            },
        },
    )

    if result.matched_count == 0:
        return None

    deleted_folder = await collection.find_one(
        {"_id": folder_id}
    )

    if deleted_folder is None:
        return None

    deleted_folder["id"] = deleted_folder.pop("_id")

    return deleted_folder
