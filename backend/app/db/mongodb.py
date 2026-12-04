
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import settings


client: AsyncMongoClient | None = None
database: AsyncDatabase | None = None


async def connect_to_mongodb() -> None:
    global client, database

    if client is not None:
        return

    client = AsyncMongoClient(
        settings.MONGODB_URI,
        serverSelectionTimeoutMS=10000,
        connectTimeoutMS=10000,
    )

    try:
        await client.admin.command("ping") #verify Atlass connectivity
        database = client[settings.MONGODB_DATABASE] #select app database
        print("MongoDB Atlas connection established successfully.")
        
        from app.repositories.document_repository import initialize_document_indexes
        await initialize_document_indexes()
        print("MongoDB document indexes initialised successfully")
        
        
    except Exception:
        await client.close()
        client = None
        database = None
        raise


async def close_mongodb_connection() -> None:
    global client, database

    if client is not None:
        await client.close()

    client = None
    database = None

    print("MongoDB connection closed.")


def get_database() -> AsyncDatabase:
    if database is None:
        raise RuntimeError(
            "MongoDB is not connected. "
            "Initialize the database during application startup."
        )

    return database
