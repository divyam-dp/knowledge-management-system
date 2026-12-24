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
async def test_replace_document_chunks_opens_async_session_without_await(
    monkeypatch,
):
    class TransactionSession:
        def __init__(self):
            self.transaction_calls = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def with_transaction(self, callback):
            self.transaction_calls += 1
            return await callback(self)

    session = TransactionSession()
    collection = MagicMock()
    collection.bulk_write = AsyncMock()
    collection.delete_many = AsyncMock()
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[])
    collection.find.return_value = cursor

    jobs = MagicMock()
    jobs.update_one = AsyncMock(return_value=MagicMock(matched_count=1))
    database = MagicMock()
    database.__getitem__.side_effect = lambda name: (
        jobs if name == repo.PROCESSING_JOB_COLLECTION else collection
    )
    database.client.start_session = MagicMock(return_value=session)
    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(repo, "_normalize_embedding", lambda _: [0.0] * 384)

    stored = await repo.replace_document_chunks(
        document_id="doc-test",
        chunks=[{"chunk_index": 0, "content": "test chunk"}],
        organization_id="org-test",
        job_id="job-test",
        worker_id="worker-test",
        attempt_number=1,
    )

    assert stored == 1
    database.client.start_session.assert_called_once_with()
    assert session.transaction_calls == 1
