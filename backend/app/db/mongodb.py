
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
        # 1. Verify MongoDB Atlas connection.
        await client.admin.command("ping")

        # 2. Select the application database.
        database = client[settings.MONGODB_DATABASE]

        print("MongoDB Atlas connection established successfully.")

        # 3. Initialize document and processing job indexes.
        from app.repositories.document_repository import (
            initialize_document_indexes,
        )
        from app.repositories.processing_job_repository import (
            initialize_processing_job_indexes,
        )

        await initialize_document_indexes()
        print("MongoDB document indexes initialized successfully.")

        await initialize_processing_job_indexes()
        print("MongoDB processing job indexes initialized successfully.")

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
