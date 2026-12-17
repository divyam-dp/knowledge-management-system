import asyncio
from pprint import pprint

from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
    get_database,
)


async def main():
    try:
        await connect_to_mongodb()

        database = get_database()
        documents = database["documents"]
        chunks = database["document_chunks"]

        document = await documents.find_one({})
        document_id = document.get("_id") if document else None

        print("\n===== DOCUMENT ID =====")
        print(document_id)

        if document_id:
            matching_chunks = await chunks.count_documents({
                "document_id": document_id
            })
            print("Matching chunks:", matching_chunks)

        print("\n===== CHUNK DISTRIBUTION =====")

        pipeline = [
            {
                "$group": {
                    "_id": "$document_id",
                    "chunk_count": {"$sum": 1},
                    "embedded_count": {
                        "$sum": {
                            "$cond": [
                                {"$isArray": "$embedding"},
                                1,
                                0,
                            ]
                        }
                    },
                }
            },
            {"$sort": {"chunk_count": -1}},
            {"$limit": 10},
        ]

        cursor = await chunks.aggregate(pipeline)

        async for item in cursor:
            pprint(item)

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
