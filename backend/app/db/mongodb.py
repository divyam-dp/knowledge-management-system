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
        socketTimeoutMS=30000,
    )

    try:
        # 1. Verify MongoDB Atlas connection.
        await client.admin.command("ping")

        # Verify MongoDB deployment topology.
        hello = await client.admin.command("hello")

        replica_set = hello.get("setName")
        is_sharded = hello.get("msg") == "isdbgrid"
        sessions_supported = (
            hello.get("logicalSessionTimeoutMinutes") is not None
        )

        if not (replica_set or is_sharded):
            raise RuntimeError(
                "MongoDB transactions require a replica set "
                "or sharded cluster."
            )

        if not sessions_supported:
            raise RuntimeError(
                "MongoDB deployment does not support logical sessions."
            )

        print(
            "MongoDB topology verified | "
            f"Replica Set: {replica_set or 'N/A'} | "
            f"Sharded: {is_sharded}"
        )

        # 2. Select application database.
        database = client[settings.MONGODB_DATABASE]

        print("MongoDB Atlas connection established successfully.")

        # 3. Initialize document indexes.
        from app.repositories.document_repository import (
            initialize_document_indexes,
        )

        await initialize_document_indexes()
        print("MongoDB document indexes initialized successfully.")

        # 4. Initialize processing job indexes.
        from app.repositories.processing_job_repository import (
            initialize_processing_job_indexes,
        )

        await initialize_processing_job_indexes()
        print("MongoDB processing job indexes initialized successfully.")

        # 5. Initialize folder indexes.
        from app.repositories.folder_repository import (
            initialize_folder_indexes,
        )

        await initialize_folder_indexes()
        print("MongoDB folder indexes initialized successfully.")

        # 6. Initialize document chunk indexes.
        from app.repositories.document_chunk_repository import (
            initialize_document_chunk_indexes,
        )

        await initialize_document_chunk_indexes()
        print("MongoDB document chunk indexes initialized successfully.")

        # 7. Initialize user indexes.
        from app.repositories.user_repository import (
            initialize_user_indexes,
        )

        await initialize_user_indexes()
        print("MongoDB user indexes initialized successfully.")

        # 8. Initialize organization indexes.
        from app.repositories.organizations_repository import (
            initialize_organization_indexes,
        )

        await initialize_organization_indexes()
        print("MongoDB organization indexes initialized successfully.")

        # 9. Initialize organization membership indexes.
        from app.repositories.organizations_member_repository import (
            initialize_organization_member_indexes,
        )

        await initialize_organization_member_indexes()
        print(
            "MongoDB organization membership indexes "
            "initialized successfully."
        )

        # 10. Initialize organization join request indexes.
        from app.repositories.organizations_join_request_repository import (
            initialize_organization_join_request_indexes,
        )

        await initialize_organization_join_request_indexes()
        print(
            "MongoDB organization join request indexes "
            "initialized successfully."
        )
        
        # 11. Initialize resource permission indexes.
        from app.repositories.resource_permission_repository import (
            initialize_resource_permission_indexes,
        )

        await initialize_resource_permission_indexes()
        print(
            "MongoDB resource permission indexes "
            "initialized successfully."
        )
        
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
