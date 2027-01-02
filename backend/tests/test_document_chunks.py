
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from pymongo import ReplaceOne

from app.repositories import document_chunk_repository as repo


@pytest.mark.asyncio
async def test_count_document_chunks_uses_document_and_organization_filter(
    monkeypatch,
):
    collection = MagicMock()
    collection.count_documents = AsyncMock(return_value=12)
    monkeypatch.setattr(
        repo,
        "get_database",
        lambda: {repo.COLLECTION_NAME: collection},
    )

    result = await repo.count_document_chunks("doc-1", "org-1")

    assert result == 12
    collection.count_documents.assert_awaited_once_with(
        {"document_id": "doc-1", "organization_id": "org-1"}
    )


def test_build_chunk_id_is_deterministic():
    assert repo.build_chunk_id("doc-1", 0) == "doc-1:0"
    assert repo.build_chunk_id("doc-1", 7) == "doc-1:7"


@pytest.mark.asyncio
async def test_replace_document_chunks_rejects_missing_job_ownership():
    with pytest.raises(
        ValueError,
        match="Job ID and worker ID are required",
    ):
        await repo.replace_document_chunks(
            document_id="doc-1",
            chunks=[
                {
                    "chunk_index": 0,
                    "content": "alpha",
                }
            ],
            organization_id="org-1",
        )

@pytest.mark.asyncio
async def test_replace_document_chunks_rejects_invalid_embedding(monkeypatch):
    monkeypatch.setattr(repo, "get_database", lambda: MagicMock())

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
            organization_id="org-1",
            job_id="job-1",
            worker_id="worker-1",
            attempt_number=1,
        )

@pytest.mark.asyncio
async def test_replace_document_chunks_rejects_empty_chunks():
    with pytest.raises(ValueError, match="At least one chunk is required"):
        await repo.replace_document_chunks(
            document_id="doc-1",
            chunks=[],
            organization_id="org-1",
            job_id="job-1",
            worker_id="worker-1",
            attempt_number=1,
        )


class _FakeAsyncCursor:
    def __init__(self, items=None):
        self._items = items or []

    async def to_list(self, length=None):
        return list(self._items)


class _FakeCollection:
    def __init__(self):
        self.bulk_write_calls = []
        self.delete_many_calls = []
        self.find_calls = []
        self.find_return_items = []

    async def bulk_write(self, operations, ordered=True, session=None):
        self.bulk_write_calls.append(
            (operations, ordered, session)
        )
        return MagicMock()

    async def delete_many(self, query, session=None):
        self.delete_many_calls.append((query, session))
        return MagicMock(deleted_count=0)

    def find(self, query, *args, **kwargs):
        self.find_calls.append((query, kwargs))
        return _FakeAsyncCursor(self.find_return_items)


def _make_fake_database(collection, jobs=None):
    database = MagicMock()

    def _getitem(name):
        if name == repo.PROCESSING_JOB_COLLECTION:
            return jobs or _FakeJobs()
        return collection

    database.__getitem__.side_effect = _getitem

    class _FakeSession:
        def __init__(self):
            self.transaction_calls = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def with_transaction(self, callback):
            self.transaction_calls += 1
            return await callback(self)

    session = _FakeSession()
    database.client.start_session = MagicMock(return_value=session)
    return database, session


class _FakeJobs:
    def __init__(self):
        self.update_one_calls = []

    async def update_one(self, query, update, **kwargs):
        self.update_one_calls.append((query, update, kwargs))
        return MagicMock(matched_count=1)


@pytest.mark.asyncio
async def test_replace_document_chunks_opens_async_session_without_await(
    monkeypatch,
):
    collection = _FakeCollection()
    jobs = _FakeJobs()
    database, session = _make_fake_database(collection, jobs=jobs)

    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda _: [0.0] * repo.EMBEDDING_DIMENSION,
    )

    stored = await repo.replace_document_chunks(
        document_id="doc-test",
        chunks=[
            {
                "chunk_index": 0,
                "content": "test chunk",
            }
        ],
        organization_id="org-test",
        job_id="job-test",
        worker_id="worker-test",
        attempt_number=1,
    )

    assert stored == 1
    database.client.start_session.assert_called_once_with()
    assert session.transaction_calls == 1
    assert jobs.update_one_calls[0][2]["session"] is session

    # Fencing write validates job ownership inside the transaction.
    assert len(collection.bulk_write_calls) == 1
    operations, _ordered, session_arg = collection.bulk_write_calls[0]
    assert session_arg is session

    # Each chunk is replaced with an upsert using its deterministic chunk id.
    assert len(operations) == 1
    op = operations[0]
    assert isinstance(op, ReplaceOne)
    assert op._upsert is True
    assert op._filter["id"] == repo.build_chunk_id("doc-test", 0)
    assert op._filter["organization_id"] == "org-test"
    assert op._doc["content"] == "test chunk"
    assert op._doc["document_id"] == "doc-test"
    assert op._doc["chunk_index"] == 0
    assert op._doc["organization_id"] == "org-test"

    # Embedding is normalized to the expected dimension.
    assert len(op._doc["embedding"]) == repo.EMBEDDING_DIMENSION
    assert all(v == 0.0 for v in op._doc["embedding"])

    # Stale chunks are removed with $nin over the new chunk ids.
    assert len(collection.delete_many_calls) == 1
    delete_query, delete_session = collection.delete_many_calls[0]
    assert delete_session is session
    assert delete_query["document_id"] == "doc-test"
    assert delete_query["organization_id"] == "org-test"
    assert "id" in delete_query
    assert delete_query["id"]["$nin"] == [
        repo.build_chunk_id("doc-test", 0)
    ]


@pytest.mark.asyncio
async def test_replace_document_chunks_uses_deterministic_chunk_ids(
    monkeypatch,
):
    """Persisted documents carry deterministic chunk ids built from
    document_id + chunk_index, and ReplaceOne filters on that id."""
    collection = _FakeCollection()
    database, _session = _make_fake_database(collection)

    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda _: [0.0] * repo.EMBEDDING_DIMENSION,
    )

    await repo.replace_document_chunks(
        document_id="doc-abc",
        chunks=[
            {"chunk_index": 0, "content": "first"},
            {"chunk_index": 3, "content": "second"},
        ],
        organization_id="org-abc",
        job_id="job-abc",
        worker_id="worker-abc",
        attempt_number=2,
    )

    assert len(collection.bulk_write_calls) == 1
    operations = collection.bulk_write_calls[0][0]
    assert len(operations) == 2

    ids = [op._filter["id"] for op in operations]
    assert repo.build_chunk_id("doc-abc", 0) in ids
    assert repo.build_chunk_id("doc-abc", 3) in ids
    for op in operations:
        assert op._upsert is True
        assert op._filter["organization_id"] == "org-abc"
        assert op._doc["document_id"] == "doc-abc"
        assert op._doc["organization_id"] == "org-abc"


@pytest.mark.asyncio
async def test_replace_document_chunks_removes_stale_chunks_with_nin(
    monkeypatch,
):
    """Obsolete chunks are removed with a $nin filter over the new chunk ids,
    scoped to the document and organization."""
    collection = _FakeCollection()
    collection.find_return_items = []
    database, _session = _make_fake_database(collection)

    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda _: [0.0] * repo.EMBEDDING_DIMENSION,
    )

    await repo.replace_document_chunks(
        document_id="doc-stale",
        chunks=[{"chunk_index": 0, "content": "only chunk"}],
        organization_id="org-stale",
        job_id="job-stale",
        worker_id="worker-stale",
        attempt_number=1,
    )

    assert len(collection.delete_many_calls) == 1
    query, session_arg = collection.delete_many_calls[0]
    assert query["document_id"] == "doc-stale"
    assert query["organization_id"] == "org-stale"
    assert query["id"]["$nin"] == [repo.build_chunk_id("doc-stale", 0)]
    assert session_arg is not None


@pytest.mark.asyncio
async def test_replace_document_chunks_persists_normalized_embedding(
    monkeypatch,
):
    """Embeddings pass through _normalize_embedding into the persisted doc."""
    collection = _FakeCollection()
    database, _session = _make_fake_database(collection)

    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda emb: [float(v) for v in emb],
    )

    await repo.replace_document_chunks(
        document_id="doc-embed",
        chunks=[
            {
                "chunk_index": 0,
                "content": "embed chunk",
                "embedding": [1, 2, 3],
            }
        ],
        organization_id="org-embed",
        job_id="job-embed",
        worker_id="worker-embed",
        attempt_number=1,
    )

    op = collection.bulk_write_calls[0][0][0]
    assert op._doc["embedding"] == [1.0, 2.0, 3.0]


@pytest.mark.asyncio
async def test_replace_document_chunks_preserves_existing_created_at(
    monkeypatch,
):
    """Existing created_at values are preserved for chunks that already
    exist; only new chunks get the current timestamp."""
    existing_created_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    collection = _FakeCollection()
    collection.find_return_items = [
        {"id": repo.build_chunk_id("doc-preserve", 0), "created_at": existing_created_at}
    ]
    database, _session = _make_fake_database(collection)

    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda _: [0.0] * repo.EMBEDDING_DIMENSION,
    )

    await repo.replace_document_chunks(
        document_id="doc-preserve",
        chunks=[{"chunk_index": 0, "content": "preserved"}],
        organization_id="org-preserve",
        job_id="job-preserve",
        worker_id="worker-preserve",
        attempt_number=1,
    )

    op = collection.bulk_write_calls[0][0][0]
    assert op._doc["created_at"] == existing_created_at

@pytest.mark.asyncio
async def test_replace_document_chunks_fencing_write_requires_current_worker_and_lease(
    monkeypatch,
):
    collection = _FakeCollection()
    jobs = _FakeJobs()
    database, _session = _make_fake_database(collection, jobs=jobs)
    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda _: [0.0] * repo.EMBEDDING_DIMENSION,
    )

    await repo.replace_document_chunks(
        document_id="doc-fence",
        chunks=[{"chunk_index": 0, "content": "fenced"}],
        organization_id="org-fence",
        job_id="job-fence",
        worker_id="worker-fence",
        attempt_number=2,
    )

    fence_query, fence_update, kwargs = jobs.update_one_calls[0]
    assert fence_query["id"] == "job-fence"
    assert fence_query["document_id"] == "doc-fence"
    assert fence_query["status"] == "processing"
    assert fence_query["worker_id"] == "worker-fence"
    assert fence_query["attempts"] == 2
    assert "$gt" in fence_query["lease_expires_at"]
    assert fence_update["$inc"] == {"chunk_write_fence": 1}
    assert "session" in kwargs


@pytest.mark.asyncio
async def test_replace_document_chunks_aborts_when_ownership_fence_does_not_match(
    monkeypatch,
):
    collection = _FakeCollection()
    jobs = _FakeJobs()
    jobs.update_one = AsyncMock(return_value=MagicMock(matched_count=0))
    database, _session = _make_fake_database(collection, jobs=jobs)
    monkeypatch.setattr(repo, "get_database", lambda: database)
    monkeypatch.setattr(
        repo,
        "_normalize_embedding",
        lambda _: [0.0] * repo.EMBEDDING_DIMENSION,
    )

    with pytest.raises(RuntimeError, match="no longer owns processing job"):
        await repo.replace_document_chunks(
            document_id="doc-fence",
            chunks=[{"chunk_index": 0, "content": "fenced"}],
            organization_id="org-fence",
            job_id="job-fence",
            worker_id="stale-worker",
            attempt_number=1,
        )

    assert collection.bulk_write_calls == []
    assert collection.delete_many_calls == []
