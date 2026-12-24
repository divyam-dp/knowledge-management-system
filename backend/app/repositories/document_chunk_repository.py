from datetime import datetime, timezone
from math import isfinite
from numbers import Real

from pymongo import ASCENDING, ReplaceOne

from app.db.mongodb import get_database

COLLECTION_NAME = "document_chunks"
PROCESSING_JOB_COLLECTION = "processing_jobs"
EMBEDDING_DIMENSION = 384

def build_chunk_id(document_id: str, chunk_index: int) -> str:
    """Generate deterministic chunk identifiers."""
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
        raise ValueError(
            "Chunk embedding values must be finite numbers."
        )

    return [float(value) for value in embedding]

async def initialize_document_chunk_indexes() -> None:
    """Initialize indexes required for chunk retrieval."""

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
    organization_id: str,
    uploader_id: str | None = None,
    job_id: str | None = None,
    worker_id: str | None = None,
    attempt_number: int | None = None,
    session=None,
) -> int:
    """
    Atomically replace document chunks.

    The processing job is updated inside the same transaction.
    This acts as a fencing write: an expired worker cannot commit
    chunk changes after another worker has reclaimed the job.
    """

    if not document_id:
        raise ValueError("Document ID is required.")

    if not isinstance(chunks, list) or not chunks:
        raise ValueError("At least one chunk is required.")

    if not organization_id:
        raise ValueError("Organization ID is required.")

    if not job_id or not worker_id:
        raise ValueError("Job ID and worker ID are required.")

    if (
        not isinstance(attempt_number, int)
        or isinstance(attempt_number, bool)
        or attempt_number < 1
    ):
        raise ValueError("A valid processing attempt number is required.")

    database = get_database()
    client = database.client

    documents = []
    seen_chunk_indexes = set()

    now = datetime.now(timezone.utc)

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
            raise ValueError(
                "Chunk index must be a non-negative integer."
            )

        if chunk_index in seen_chunk_indexes:
            raise ValueError(
                f"Duplicate chunk index: {chunk_index}"
            )

        seen_chunk_indexes.add(chunk_index)

        chunk_document = chunk.copy()

        chunk_document["id"] = build_chunk_id(
            document_id,
            chunk_index,
        )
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

    chunk_ids = [
        document["id"]
        for document in documents
    ]

    jobs = database[PROCESSING_JOB_COLLECTION]
    collection = database[COLLECTION_NAME]

    async def transaction_callback(session):
        # Fencing write: validate and write to the job record
        # inside the same transaction as the chunk replacement.
        ownership_time = datetime.now(timezone.utc)
        ownership = await jobs.update_one(
            {
                "id": job_id,
                "document_id": document_id,
                "status": "processing",
                "worker_id": worker_id,
                "attempts": attempt_number,
                "lease_expires_at": {
                    "$gt": ownership_time,
                },
            },
            {
                "$inc": {
                    "chunk_write_fence": 1,
                },
                "$set": {
                    "updated_at": ownership_time,
                },
            },
        )

        stale_query = {
            "document_id": document_id,
            "organization_id": organization_id,
            "id": {"$nin": chunk_ids},
        }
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

            if ownership.matched_count != 1:
                raise RuntimeError(
                    f"Worker no longer owns processing job {job_id}."
                )

            # Preserve original creation timestamps when chunks exist.
            existing_cursor = collection.find(
                {
                    "document_id": document_id,
                    "organization_id": organization_id,
                    "id": {"$in": chunk_ids},
                },
                {
                    "id": 1,
                    "created_at": 1,
                },
                session=session,
            )

            existing_chunks = await existing_cursor.to_list(
                length=None
            )

            existing_created_at = {
                item["id"]: item.get("created_at", now)
                for item in existing_chunks
            }

            for document in documents:
                document["created_at"] = existing_created_at.get(
                    document["id"],
                    now,
                )

            # Remove obsolete chunks within the same transaction.
            await collection.delete_many(
                {
                    "document_id": document_id,
                    "organization_id": organization_id,
                    "id": {"$nin": chunk_ids},
                },
                session=session,
            )

            # Replace or insert the current generation of chunks.
            operations = [
                ReplaceOne(
                    {
                        "id": document["id"],
                        "organization_id": organization_id,
                    },
                    document,
                    upsert=True,
                )
                for document in documents
            ]

            if operations:
                await collection.bulk_write(
                    operations,
                    ordered=True,
                    session=session,
                )

            return len(documents)

    async with await client.start_session() as session:
        stored_count = await session.with_transaction(
            transaction_callback
        )

    return stored_count

async def get_document_chunks(
    document_id: str,
    organization_id: str,
) -> list[dict]:
    """Retrieve document chunks in their original order."""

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


async def delete_document_chunks(
    document_id: str,
    organization_id: str,
    session=None,
) -> int:
    """Delete all chunks associated with a document."""

    if not document_id:
        raise ValueError("Document ID is required.")

    if not organization_id:
        raise ValueError("Organization ID is required.")

    collection = get_database()[COLLECTION_NAME]

    result = await collection.delete_many(
        {
            "document_id": document_id,
            "organization_id": organization_id,
        },
        session=session,
    )

    return result.deleted_count