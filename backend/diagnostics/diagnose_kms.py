import asyncio
from collections import Counter
from pprint import pprint

from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
    get_database,
)

DOCUMENTS_COLLECTION = "documents"
CHUNKS_COLLECTION = "document_chunks"
JOBS_COLLECTION = "processing_jobs"


async def main():
    try:
        await connect_to_mongodb()
        db = get_database()

        documents = db[DOCUMENTS_COLLECTION]
        chunks = db[CHUNKS_COLLECTION]
        jobs = db[JOBS_COLLECTION]

        print("\n" + "=" * 65)
        print("                 KMS DATABASE DIAGNOSTICS")
        print("=" * 65)

        # 1. Overall counts
        total_documents = await documents.count_documents({})
        active_documents = await documents.count_documents({
            "is_deleted": False
        })
        deleted_documents = await documents.count_documents({
            "is_deleted": True
        })
        total_chunks = await chunks.count_documents({})

        chunks_with_embedding = await chunks.count_documents({
            "embedding": {"$type": "array"}
        })

        chunks_without_embedding = await chunks.count_documents({
            "$or": [
                {"embedding": None},
                {"embedding": {"$exists": False}},
            ]
        })

        print("\n[1] OVERALL COUNTS")
        print("Total documents:", total_documents)
        print("Active documents:", active_documents)
        print("Deleted documents:", deleted_documents)
        print("Total chunks:", total_chunks)
        print("Chunks with embedding arrays:", chunks_with_embedding)
        print("Chunks missing/null embeddings:", chunks_without_embedding)

        # 2. Document processing statuses
        print("\n[2] DOCUMENT PROCESSING STATUS")

        status_pipeline = [
            {
                "$group": {
                    "_id": "$processing_status",
                    "count": {"$sum": 1},
                }
            }
        ]

        status_cursor = await documents.aggregate(status_pipeline)

        async for item in status_cursor:
            print(item)

        # 3. Processing job statuses
        print("\n[3] PROCESSING JOB STATUS")

        job_pipeline = [
            {
                "$group": {
                    "_id": "$status",
                    "count": {"$sum": 1},
                }
            }
        ]

        job_cursor = await jobs.aggregate(job_pipeline)

        async for item in job_cursor:
            print(item)

        # 4. Chunk distribution by document ID
        print("\n[4] CHUNKS PER DOCUMENT")

        distribution_pipeline = [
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
                    "null_embedding_count": {
                        "$sum": {
                            "$cond": [
                                {
                                    "$or": [
                                        {"$eq": ["$embedding", None]},
                                        {
                                            "$not": [
                                                {"$isArray": "$embedding"}
                                            ]
                                        },
                                    ]
                                },
                                1,
                                0,
                            ]
                        }
                    },
                }
            },
            {"$sort": {"chunk_count": -1}},
            {"$limit": 20},
        ]

        distribution_cursor = await chunks.aggregate(
            distribution_pipeline
        )

        distributions = []

        async for item in distribution_cursor:
            distributions.append(item)
            pprint(item)

        # 5. Document-to-chunk ID mapping
        print("\n[5] DOCUMENT AND CHUNK ID MAPPING")

        document_cursor = documents.find(
            {},
            {
                "_id": 1,
                "name": 1,
                "processing_status": 1,
                "status": 1,
                "is_deleted": 1,
            },
        ).limit(30)

        async for document in document_cursor:
            document_id = document["_id"]

            chunk_count = await chunks.count_documents({
                "document_id": document_id
            })

            embedded_count = await chunks.count_documents({
                "document_id": document_id,
                "embedding": {"$type": "array"},
            })

            print({
                "document_id": document_id,
                "name": document.get("name"),
                "processing_status": document.get("processing_status"),
                "status": document.get("status"),
                "is_deleted": document.get("is_deleted"),
                "chunk_count": chunk_count,
                "embedded_count": embedded_count,
            })

        # 6. Sample document
        print("\n[6] SAMPLE DOCUMENT")

        sample_document = await documents.find_one({})

        if sample_document:
            pprint(sample_document)

        # 7. Sample chunk
        print("\n[7] SAMPLE CHUNK")

        sample_chunk = await chunks.find_one({})

        if sample_chunk:
            embedding = sample_chunk.get("embedding")

            sample_chunk.pop("_id", None)

            if isinstance(embedding, list):
                sample_chunk["embedding"] = (
                    f"<{len(embedding)} dimensions>"
                )

            pprint(sample_chunk)

        # 8. Embedding dimension distribution
        print("\n[8] EMBEDDING DIMENSIONS")

        dimension_pipeline = [
            {
                "$match": {
                    "embedding": {"$type": "array"}
                }
            },
            {
                "$project": {
                    "dimension": {"$size": "$embedding"}
                }
            },
            {
                "$group": {
                    "_id": "$dimension",
                    "count": {"$sum": 1},
                }
            },
        ]

        dimension_cursor = await chunks.aggregate(
            dimension_pipeline
        )

        async for item in dimension_cursor:
            pprint(item)

        # 9. Final diagnostic summary
        print("\n" + "=" * 65)
        print("                  DIAGNOSTIC SUMMARY")
        print("=" * 65)

        print("Documents:", total_documents)
        print("Chunks:", total_chunks)
        print("Embedded chunks:", chunks_with_embedding)
        print("Missing embeddings:", chunks_without_embedding)

        if total_chunks == 0:
            print("RESULT: No chunks stored.")
        elif chunks_with_embedding == 0:
            print("RESULT: No embeddings stored. Backfill required.")
        elif chunks_with_embedding < total_chunks:
            print("RESULT: Partial embedding coverage.")
        else:
            print("RESULT: All chunks have embedding arrays.")

        print("=" * 65)

    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
