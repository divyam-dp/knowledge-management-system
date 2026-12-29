
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories import document_repository as repo


@pytest.fixture
def collection_mock(monkeypatch):
    collection = MagicMock()
    collection.find_one = AsyncMock()
    collection.find_one_and_update = AsyncMock()
    collection.insert_one = AsyncMock()
    collection.delete_one = AsyncMock()

    db = MagicMock()
    db.__getitem__.return_value = collection

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def with_transaction(self, callback):
            return await callback(self)

    session = _FakeSession()
    db.client.start_session = MagicMock(return_value=session)

    monkeypatch.setattr(repo, "get_database", lambda: db)
    monkeypatch.setattr(
        repo, "cancel_document_processing_jobs", AsyncMock()
    )
    return collection


@pytest.mark.asyncio
async def test_create_document_maps_id_to_mongodb_id(collection_mock):
    data = {
        "id": "doc-123",
        "name": "report.txt",
        "created_by": "user-1",
    }

    result = await repo.create_document(data)

    inserted = collection_mock.insert_one.call_args.args[0]

    assert inserted["_id"] == "doc-123"
    assert "id" not in inserted
    assert inserted["is_deleted"] is False
    assert isinstance(inserted["created_at"], datetime)
    assert result["id"] == "doc-123"
    assert data["id"] == "doc-123"


@pytest.mark.asyncio
async def test_document_name_exists_returns_true_when_found(collection_mock):
    collection_mock.find_one.return_value = {"_id": "doc-123"}

    result = await repo.document_name_exists("report.txt", None)

    assert result is True


@pytest.mark.asyncio
async def test_document_name_exists_returns_false_when_missing(collection_mock):
    collection_mock.find_one.return_value = None

    result = await repo.document_name_exists("report.txt", None)

    assert result is False


@pytest.mark.asyncio
async def test_get_document_by_id_maps_mongodb_id(collection_mock):
    collection_mock.find_one.return_value = {
        "_id": "doc-123",
        "name": "report.txt",
    }

    result = await repo.get_document_by_id("doc-123")

    assert result == {
        "id": "doc-123",
        "name": "report.txt",
    }


@pytest.mark.asyncio
async def test_get_document_by_id_returns_none_when_missing(collection_mock):
    collection_mock.find_one.return_value = None

    result = await repo.get_document_by_id("missing")

    assert result is None


@pytest.mark.asyncio
async def test_delete_document_metadata_returns_true_when_deleted(collection_mock):
    collection_mock.delete_one.return_value = MagicMock(deleted_count=1)

    result = await repo.delete_document_metadata("doc-123")

    assert result is True


@pytest.mark.asyncio
async def test_delete_document_metadata_returns_false_when_missing(collection_mock):
    collection_mock.delete_one.return_value = MagicMock(deleted_count=0)

    result = await repo.delete_document_metadata("missing")

    assert result is False


@pytest.mark.asyncio
async def test_get_documents_by_name_returns_matching_documents(collection_mock):
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[
        {"_id": "doc-1", "name": "report.txt"},
        {"_id": "doc-2", "name": "report.txt"},
    ])
    collection_mock.aggregate = AsyncMock(return_value=cursor)

    result = await repo.get_documents_by_name("report.txt")

    assert len(result) == 2
    assert result[0]["id"] == "doc-1"
    assert result[1]["id"] == "doc-2"
    assert "_id" not in result[0]
    collection_mock.aggregate.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_documents_paginated_returns_items_and_total(collection_mock):
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[
        {
            "items": [{"id": "doc-1", "name": "report.txt"}],
            "metadata": [{"total": 5}],
        }
    ])

    collection_mock.aggregate = AsyncMock(return_value=cursor)

    result = await repo.get_documents_paginated(page=2, limit=2)

    assert result["total"] == 5
    assert len(result["items"]) == 1
    assert result["items"][0]["id"] == "doc-1"

    pipeline = collection_mock.aggregate.call_args.args[0]
    facet_items = pipeline[-1]["$facet"]["items"]
    assert {"$skip": 2} in facet_items
    assert {"$limit": 2} in facet_items


@pytest.mark.asyncio
async def test_rename_document_updates_name(collection_mock):
    collection_mock.update_one = AsyncMock(
        return_value=MagicMock(matched_count=1)
    )
    collection_mock.find_one.return_value = {
        "_id": "doc-1",
        "name": "updated.txt",
    }

    result = await repo.rename_document("doc-1", "updated.txt")

    assert result["id"] == "doc-1"
    assert result["name"] == "updated.txt"
    collection_mock.update_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_rename_document_returns_none_when_missing(collection_mock):
    collection_mock.update_one = AsyncMock(
        return_value=MagicMock(matched_count=0)
    )

    result = await repo.rename_document("missing", "updated.txt")

    assert result is None
    collection_mock.find_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_soft_delete_document_sets_deleted_status(collection_mock):
    now = datetime.now(timezone.utc)
    collection_mock.find_one_and_update = AsyncMock(
        return_value={
            "_id": "doc-1",
            "name": "report.txt",
            "is_deleted": True,
            "deleted_at": now,
        }
    )

    result = await repo.soft_delete_document("doc-1")

    assert result["id"] == "doc-1"
    assert result["is_deleted"] is True
    assert result["deleted_at"] == now
    collection_mock.find_one_and_update.assert_awaited_once()


@pytest.mark.asyncio
async def test_soft_delete_document_returns_none_when_missing(collection_mock):
    collection_mock.find_one_and_update = AsyncMock(return_value=None)

    result = await repo.soft_delete_document("missing")

    assert result is None
    collection_mock.find_one_and_update.assert_awaited_once()


@pytest.mark.asyncio
async def test_soft_delete_document_opens_async_session_without_await(monkeypatch):
    class TransactionSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def with_transaction(self, callback):
            return await callback(self)

    session = TransactionSession()
    collection = MagicMock()
    collection.find_one_and_update = AsyncMock(
        return_value={
            "_id": "doc-test",
            "is_deleted": True,
            "deleted_at": datetime.now(timezone.utc),
        }
    )
    db = MagicMock()
    db.__getitem__.return_value = collection
    db.client.start_session = MagicMock(return_value=session)
    cancel_jobs = AsyncMock(return_value=1)

    monkeypatch.setattr(repo, "get_database", lambda: db)
    monkeypatch.setattr(repo, "cancel_document_processing_jobs", cancel_jobs)

    result = await repo.soft_delete_document(
        "doc-test",
        organization_id="org-test",
    )

    assert result["id"] == "doc-test"
    db.client.start_session.assert_called_once_with()
    collection.find_one_and_update.assert_awaited_once()
    cancel_jobs.assert_awaited_once()
