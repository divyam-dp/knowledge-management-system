import asyncio

from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
    get_database,
)


async def main():
    try:
        await connect_to_mongodb()

        collection = get_database()["document_chunks"]

        total_chunks = await collection.count_documents({})

        chunks_with_embeddings = await collection.count_documents({
            "embedding": {"$exists": True, "$ne": None}
        })

        print("\n===== VECTOR DATA CHECK =====")
        print("Total chunks:", total_chunks)
        print("Chunks with embeddings:", chunks_with_embeddings)

        sample = await collection.find_one(
            {},
            {
                "_id": 0,
                "document_id": 1,
                "chunk_index": 1,
                "content": 1,
                "embedding": 1,
            },
        )

        if sample:
            embedding = sample.get("embedding")

            print("\nSample chunk:")
            print("Document ID:", sample.get("document_id"))
            print("Chunk index:", sample.get("chunk_index"))
            print("Content:", str(sample.get("content", ""))[:200])
            print(
                "Embedding dimensions:",
                len(embedding) if isinstance(embedding, list) else "Missing",
            )
        else:
            print("\nNo chunks found in document_chunks.")

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
