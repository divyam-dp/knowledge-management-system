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
        documents = db["documents"]
        chunks = db["document_chunks"]

        print("\n========== AVAILABLE DOCUMENTS ==========\n")

        cursor = documents.find(
            {"is_deleted": False},
            {
                "_id": 1,
                "name": 1,
                "processing_status": 1,
            },
        )

        available_documents = []

        async for doc in cursor:
            available_documents.append(doc)
            print(
                f"Name: {doc.get('name')}\n"
                f"ID: {doc['_id']}\n"
                f"Status: {doc.get('processing_status')}\n"
                f"{'-' * 50}"
            )

        if not available_documents:
            print("No active documents found.")
            return

        document_id = input(
            "\nEnter Document ID to view chunks: "
        ).strip()

        document = await documents.find_one({
            "_id": document_id,
            "is_deleted": False,
        })

        if not document:
            print("Document not found.")
            return

        print(f"\n========== CHUNKS: {document.get('name')} ==========\n")

        cursor = chunks.find(
            {"document_id": document_id}
        ).sort("chunk_index", 1)

        total = await chunks.count_documents({
            "document_id": document_id
        })

        print(f"Total chunks: {total}\n")

        async for chunk in cursor:
            embedding = chunk.get("embedding")

            embedding_status = (
                f"Available ({len(embedding)} dimensions)"
                if isinstance(embedding, list)
                else "Missing"
            )

            print("=" * 70)
            print(f"Chunk ID: {chunk.get('id')}")
            print(f"Index: {chunk.get('chunk_index')}")
            print(f"Section: {chunk.get('section_title')}")
            print(f"Page: {chunk.get('page_number')}")
            print(f"Size: {chunk.get('chunk_size')}")
            print(f"Embedding: {embedding_status}")
            print("-" * 70)
            print(chunk.get("content", ""))
            print()

        print("=" * 70)
        print("CHUNK INSPECTION COMPLETED")

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
