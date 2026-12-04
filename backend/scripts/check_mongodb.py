import asyncio

from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
    get_database,
)


async def main():
    try:
        await connect_to_mongodb()

        db = get_database()

        print(f"Connected database: {db.name}")

        collections = await db.list_collection_names()
        print("Existing collections:", collections)

        print("MongoDB Atlas verification successful.")

    except Exception as error:
        print("MongoDB connection verification failed.")
        print(f"Error: {error}")
        raise

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())