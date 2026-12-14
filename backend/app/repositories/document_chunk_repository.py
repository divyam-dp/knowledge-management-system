from datetime import datetime, timezone

from pymongo import ASCENDING, ReplaceOne

from app.db.mongodb import get_database


COLLECTION_NAME = "document_chunks"


def build_chunk_id(document_id: str, chunk_index: int) -> str:
    # Deterministic chunk identifiers make re-processing idempotent.
    return f"{document_id}:{chunk_index}"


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

    await collection.create_index(
        [("organization_id", ASCENDING), ("document_id", ASCENDING)],
        name="chunk_organization_document_lookup",
    )


async def replace_document_chunks(
    document_id: str,
    chunks: list[dict],
    organization_id: str | None = None,
    uploader_id: str | None = None,
) -> int:
    # Replace existing chunks for a document idempotently.
    # Chunk IDs are derived from the document id and chunk index so retries
    # overwrite the same records instead of inserting duplicates.
    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)
    documents = []

    for position, chunk in enumerate(chunks):
        chunk_index = chunk.get("chunk_index", position)

        chunk_document = chunk.copy()
        chunk_document["id"] = build_chunk_id(document_id, chunk_index)
        chunk_document["document_id"] = document_id
        chunk_document["chunk_index"] = chunk_index
        chunk_document["organization_id"] = organization_id
        chunk_document["uploader_id"] = uploader_id
        chunk_document["created_at"] = now
        chunk_document["updated_at"] = now
        chunk_document["embedding"] = None

        documents.append(chunk_document)

    chunk_ids = [document["id"] for document in documents]

    # Remove stale chunks first, including chunks created with the old
    # random-ID scheme, to avoid conflicting with the unique
    # (document_id, chunk_index) index during upsert.
    stale_query = {"document_id": document_id}

    if chunk_ids:
        stale_query["id"] = {"$nin": chunk_ids}

    await collection.delete_many(stale_query)

    if documents:
        await collection.bulk_write(
            [
                ReplaceOne({"id": document["id"]}, document, upsert=True)
                for document in documents
            ]
        )

    return len(documents)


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
