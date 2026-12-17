from unittest.mock import AsyncMock, MagicMock

import pytest
from pymongo import ReplaceOne

from app.repositories import document_chunk_repository as repo


@pytest.fixture
def collection_mock(monkeypatch):
    collection = MagicMock()
    collection.bulk_write = AsyncMock()
    collection.delete_many = AsyncMock()

    db = MagicMock()
    db.__getitem__.return_value = collection
    monkeypatch.setattr(repo, "get_database", lambda: db)

    return collection


def test_build_chunk_id_is_deterministic():
    assert repo.build_chunk_id("doc-1", 0) == "doc-1:0"
    assert repo.build_chunk_id("doc-1", 7) == "doc-1:7"


@pytest.mark.asyncio
async def test_replace_document_chunks_upserts_deterministic_ids(
    collection_mock,
):
    chunks = [
        {"chunk_index": 0, "content": "alpha"},
        {"chunk_index": 1, "content": "beta"},
    ]

    count = await repo.replace_document_chunks(
        document_id="doc-1",
        chunks=chunks,
        organization_id="org-1",
        uploader_id="user-1",
    )

    assert count == 2

    operations = collection_mock.bulk_write.call_args.args[0]
    assert len(operations) == 2
    assert all(isinstance(operation, ReplaceOne) for operation in operations)

    first_document = operations[0]._doc
    assert first_document["id"] == "doc-1:0"
    assert first_document["organization_id"] == "org-1"
    assert first_document["uploader_id"] == "user-1"
    assert first_document["embedding"] is None

    stale_query = collection_mock.delete_many.call_args.args[0]
    assert stale_query["document_id"] == "doc-1"
    assert stale_query["id"] == {"$nin": ["doc-1:0", "doc-1:1"]}

    call_names = [call[0] for call in collection_mock.mock_calls]
    assert call_names.index("delete_many") < call_names.index("bulk_write")


@pytest.mark.asyncio
async def test_replace_document_chunks_with_no_chunks_deletes_existing(
    collection_mock,
):
    count = await repo.replace_document_chunks(
        document_id="doc-1",
        chunks=[],
    )

    assert count == 0
    collection_mock.bulk_write.assert_not_awaited()

    stale_query = collection_mock.delete_many.call_args.args[0]
    assert stale_query == {"document_id": "doc-1"}


@pytest.mark.asyncio
async def test_replace_document_chunks_persists_validated_embeddings(
    collection_mock,
):
    embedding = [0.1] * repo.EMBEDDING_DIMENSION

    count = await repo.replace_document_chunks(
        document_id="doc-1",
        chunks=[
            {
                "chunk_index": 0,
                "content": "alpha",
                "embedding": embedding,
            }
        ],
        organization_id="org-1",
        uploader_id="user-1",
    )

    assert count == 1
    operations = collection_mock.bulk_write.call_args.args[0]
    assert operations[0]._doc["embedding"] == embedding


@pytest.mark.asyncio
async def test_replace_document_chunks_rejects_invalid_embedding(
    collection_mock,
):
    with pytest.raises(ValueError):
        await repo.replace_document_chunks(
            document_id="doc-1",
            chunks=[
                {
                    "chunk_index": 0,
                    "content": "alpha",
                    "embedding": [0.1],
                }
            ],
        )

    collection_mock.delete_many.assert_not_awaited()
    collection_mock.bulk_write.assert_not_awaited()
