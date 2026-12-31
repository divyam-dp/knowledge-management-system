
import asyncio

from app.db.mongodb import (
    connect_to_mongodb,
    get_database,
    close_mongodb_connection,
)


async def main():
    await connect_to_mongodb()

    try:
        collection = get_database()["documents"]

        document_ids = [
            "4e687462-71bf-4ef1-9a57-2567eb435db1",
            "8b6ac8f4-8c3b-4517-bcdf-32ac5db39e3d",
        ]

        for document_id in document_ids:
            document = await collection.find_one({"_id": document_id})

            print(f"\nDocument ID: {document_id}")
            print(f"Found: {document is not None}")

            if document:
                print("Processing status:", document.get("processing_status"))
                print("Deleted:", document.get("is_deleted"))
                print("Storage path:", document.get("storage_path"))

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
