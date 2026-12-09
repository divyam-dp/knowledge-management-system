from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ASCENDING

from app.db.mongodb import get_database


COLLECTION_NAME = "document_chunks"


async def initialize_document_chunk_indexes() -> None:
    # Initialize indexes for chunk retrieval.
    collection = get_database()[COLLECTION_NAME]

    await collection.create_index(
        [("id", ASCENDING)],
        unique=True,
        name="chunk_id_unique",
    )

    await collection.create_index(
        [("document_id", ASCENDING), ("chunk_index", ASCENDING)],
        unique=True,
        name="document_chunk_index_unique",
    )

    await collection.create_index(
        [("document_id", ASCENDING)],
        name="chunk_document_lookup",
    )


async def replace_document_chunks(
    document_id: str,
    chunks: list[dict],
) -> int:
    # Replace existing chunks for a document.
    collection = get_database()[COLLECTION_NAME]

    documents = []

    for chunk in chunks:
        chunk_document = chunk.copy()

        chunk_document["id"] = str(uuid4())
        chunk_document["created_at"] = datetime.now(timezone.utc)
        chunk_document["embedding"] = None

        documents.append(chunk_document)

    # Remove previous chunks before inserting regenerated chunks.
    await collection.delete_many({"document_id": document_id})

    if not documents:
        return 0

    result = await collection.insert_many(documents)

    return len(result.inserted_ids)


async def get_document_chunks(document_id: str) -> list[dict]:
    # Retrieve chunks belonging to a document.
    collection = get_database()[COLLECTION_NAME]

    cursor = collection.find(
        {"document_id": document_id}
    ).sort("chunk_index", ASCENDING)

    return await cursor.to_list(length=None)


async def delete_document_chunks(document_id: str) -> int:
    # Delete all chunks associated with a document.
    collection = get_database()[COLLECTION_NAME]

    result = await collection.delete_many(
        {"document_id": document_id}
    )

    return result.deleted_count
