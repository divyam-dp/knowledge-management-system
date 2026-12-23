from datetime import datetime, timezone
from math import isfinite
from numbers import Real

from pymongo import ASCENDING, ReplaceOne

from app.db.mongodb import get_database

COLLECTION_NAME = "document_chunks"
EMBEDDING_DIMENSION = 384


def build_chunk_id(document_id: str, chunk_index: int) -> str:
    # Deterministic chunk identifiers make re-processing idempotent.
    return f"{document_id}:{chunk_index}"


def _normalize_embedding(embedding) -> list[float]:
    if embedding is None:
        raise ValueError("Chunk embedding is required.")

    if (
        not isinstance(embedding, (list, tuple))
        or len(embedding) != EMBEDDING_DIMENSION
    ):
        raise ValueError(
            f"Chunk embedding must contain {EMBEDDING_DIMENSION} values."
        )

    if not all(
        isinstance(value, Real)
        and not isinstance(value, bool)
        and isfinite(value)
        for value in embedding
    ):
        raise ValueError("Chunk embedding values must be finite numbers.")

    return [float(value) for value in embedding]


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
    session=None,
) -> int:
    # Replace existing chunks for a document idempotently.
    # Chunk IDs are derived from the document id and chunk index so retries
    # overwrite the same records instead of inserting duplicates.
    if not document_id:
        raise ValueError("Document ID is required.")

    if not isinstance(chunks, list):
        raise ValueError("Chunks must be provided as a list.")

    if not chunks:
        raise ValueError("At least one chunk is required.")

    if not organization_id:
        raise ValueError(
            "Organization ID is required for document chunks."
        )

    collection = get_database()[COLLECTION_NAME]
    now = datetime.now(timezone.utc)
    documents = []
    seen_chunk_indexes = set()

    for position, chunk in enumerate(chunks):
        if not isinstance(chunk, dict):
            raise ValueError("Each chunk must be a dictionary.")

        if not chunk.get("content"):
            raise ValueError("Chunk content is required.")

        chunk_index = chunk.get("chunk_index", position)
        if (
            not isinstance(chunk_index, int)
            or isinstance(chunk_index, bool)
            or chunk_index < 0
        ):
            raise ValueError("Chunk index must be a non-negative integer.")

        if chunk_index in seen_chunk_indexes:
            raise ValueError(f"Duplicate chunk index: {chunk_index}")

        seen_chunk_indexes.add(chunk_index)

        chunk_document = chunk.copy()
        chunk_document["id"] = build_chunk_id(document_id, chunk_index)
        chunk_document["document_id"] = document_id
        chunk_document["chunk_index"] = chunk_index
        chunk_document["organization_id"] = organization_id
        chunk_document["uploader_id"] = uploader_id
        chunk_document["created_at"] = now
        chunk_document["updated_at"] = now
        chunk_document["embedding"] = _normalize_embedding(
            chunk.get("embedding")
        )

        documents.append(chunk_document)

    chunk_ids = [document["id"] for document in documents]

    # Remove stale chunks first, including chunks created with the old
    # random-ID scheme, to avoid conflicting with the unique
    # (document_id, chunk_index) index during upsert.
    stale_query = {
        "document_id": document_id,
        "organization_id": organization_id,
    }

    if chunk_ids:
        stale_query["id"] = {"$nin": chunk_ids}

    await collection.delete_many(stale_query, session=session)

    if documents:
        await collection.bulk_write(
            [
                ReplaceOne(
                    {
                        "id": document["id"],
                        "organization_id": organization_id,
                    },
                    document,
                    upsert=True,
                )
                for document in documents
            ],
            session=session,
        )

    return len(documents)

async def get_document_chunks(
    document_id: str,
    organization_id: str,
) -> list[dict]:
    if not document_id:
        raise ValueError("Document ID is required.")

    if not organization_id:
        raise ValueError("Organization ID is required.")

    collection = get_database()[COLLECTION_NAME]

    cursor = collection.find(
        {
            "document_id": document_id,
            "organization_id": organization_id,
        }
    ).sort("chunk_index", ASCENDING)

    return await cursor.to_list(length=None)


async def delete_document_chunks(document_id: str, organization_id: str) -> int:
    # Delete all chunks associated with a document.
    if not document_id:
        raise ValueError("Document ID is required.")

    if not organization_id:
        raise ValueError("Organization ID is required.")

    collection = get_database()[COLLECTION_NAME]

    result = await collection.delete_many(
        {
            "document_id": document_id,
            "organization_id": organization_id
        }
    )

    return result.deleted_count