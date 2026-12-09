from datetime import datetime, timezone, timedelta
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
        "parent_folder_id": folder_id,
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


async def get_deleted_folders() -> list[dict]:
    db = get_database()
    collection = db[COLLECTION_NAME]

    cursor = collection.find({
        "is_deleted": True,
    }).sort("deleted_at", -1)

    folders = await cursor.to_list(length=1000)

    for folder in folders:
        folder["id"] = folder.pop("_id")

    return folders


async def restore_folder(folder_id: str) -> dict | None:
    db = get_database()
    collection = db[COLLECTION_NAME]

    folder = await collection.find_one({
        "_id": folder_id,
        "is_deleted": True,
    })

    if folder is None:
        return None

    deleted_at = folder.get("deleted_at")

    if deleted_at is None:
        return None

    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)

    if deleted_at < now - timedelta(days=14):
        return None

    parent_folder_id = folder.get("parent_folder_id")

    if parent_folder_id is not None:
        parent = await get_folder_by_id(parent_folder_id)
        if parent is None:
            return None

    if await folder_name_exists(
        folder["name"],
        parent_folder_id,
    ):
        return None

    result = await collection.update_one(
        {
            "_id": folder_id,
            "is_deleted": True,
            "deleted_at": folder["deleted_at"],
        },
        {
            "$set": {
                "is_deleted": False,
                "updated_at": now,
            },
            "$unset": {
                "deleted_at": "",
            },
        },
    )

    if result.matched_count == 0:
        return None

    return await get_folder_by_id(folder_id)


async def permanently_delete_folder(folder_id: str) -> bool:
    db = get_database()
    collection = db[COLLECTION_NAME]

    folder = await collection.find_one({
        "_id": folder_id,
        "is_deleted": True,
    })

    if folder is None:
        return False

    deleted_at = folder.get("deleted_at")

    if deleted_at is None:
        return False

    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=timezone.utc)

    if deleted_at < datetime.now(timezone.utc) - timedelta(days=14):
        return False

    child_exists = await collection.find_one({
        "parent_folder_id": folder_id,
    })

    document_exists = await get_database()["documents"].find_one({
        "folder_id": folder_id,
    })

    if child_exists or document_exists:
        return False

    result = await collection.delete_one({
        "_id": folder_id,
        "is_deleted": True,
        "deleted_at": folder["deleted_at"],
    })

    return result.deleted_count == 1
