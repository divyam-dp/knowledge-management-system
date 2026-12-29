
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import vector_search_service as service


def run(coro):
    return asyncio.run(coro)


def make_cursor(data):
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=data)
    return cursor


def setup_search(monkeypatch, candidates, documents, access_levels):
    chunk_collection = MagicMock()
    chunk_collection.aggregate = AsyncMock(
        return_value=make_cursor(candidates)
    )

    document_collection = MagicMock()
    document_collection.find.return_value = make_cursor(documents)

    database = {
        service.CHUNK_COLLECTION: chunk_collection,
        service.DOCUMENT_COLLECTION: document_collection,
    }

    monkeypatch.setattr(
        service, "get_database", lambda: database
    )
    monkeypatch.setattr(
        service, "encode_query", lambda query: [0.1] * 384
    )
    monkeypatch.setattr(
        service,
        "list_active_permissions_for_user",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        service,
        "get_document_access_levels",
        AsyncMock(return_value=access_levels),
    )
    monkeypatch.setattr(
        service,
        "get_membership",
        AsyncMock(
            return_value={"status": "active", "role": "member"}
        ),
    )

    return chunk_collection, document_collection


def test_rejects_empty_query():
    with pytest.raises(ValueError, match="Search query"):
        run(service.semantic_search("", "org-1", "user-1"))


@pytest.mark.parametrize("top_k", [0, -1, 21, True, 1.5, "5"])
def test_rejects_invalid_top_k(top_k):
    with pytest.raises(ValueError):
        run(
            service.semantic_search(
                "test query", "org-1", "user-1", top_k
            )
        )


def test_rejects_invalid_embedding_dimension(monkeypatch):
    monkeypatch.setattr(
        service, "get_database",
        lambda: {
            service.CHUNK_COLLECTION: MagicMock(),
            service.DOCUMENT_COLLECTION: MagicMock(),
        },
    )

    monkeypatch.setattr(
        service, "encode_query",
        lambda query: [0.1] * 100,
    )
    monkeypatch.setattr(
        service,
        "get_membership",
        AsyncMock(
            return_value={"status": "active", "role": "member"}
        ),
    )

    with pytest.raises(RuntimeError, match="embedding dimension"):
        run(
            service.semantic_search(
                "test query", "org-1", "user-1"
            )
        )

def test_returns_only_authorized_chunks(monkeypatch):
    candidates = [
        {
            "id": "chunk-1",
            "document_id": "doc-1",
            "content": "Authorized content",
            "score": 0.98,
        },
        {
            "id": "chunk-2",
            "document_id": "doc-2",
            "content": "Unauthorized content",
            "score": 0.95,
        },
    ]

    documents = [
        {"_id": "doc-1", "name": "Document 1"},
        {"_id": "doc-2", "name": "Document 2"},
    ]

    setup_search(
        monkeypatch,
        candidates,
        documents,
        {"doc-1": "member", "doc-2": None},
    )

    results = run(
        service.semantic_search(
            "test query", "org-1", "user-1", top_k=5
        )
    )

    assert len(results) == 1
    assert results[0]["id"] == "chunk-1"
    assert results[0]["document_name"] == "Document 1"


def test_respects_top_k(monkeypatch):
    candidates = [
        {
            "id": f"chunk-{i}",
            "document_id": f"doc-{i}",
            "content": f"Content {i}",
            "score": 1 - i * 0.01,
        }
        for i in range(3)
    ]

    documents = [
        {"_id": f"doc-{i}", "name": f"Document {i}"}
        for i in range(3)
    ]

    setup_search(
        monkeypatch,
        candidates,
        documents,
        {
            "doc-0": "owner",
            "doc-1": "member",
            "doc-2": "viewer",
        },
    )

    results = run(
        service.semantic_search(
            "test query", "org-1", "user-1", top_k=2
        )
    )

    assert len(results) == 2
    assert [item["id"] for item in results] == [
        "chunk-0",
        "chunk-1",
    ]


def test_returns_empty_when_no_parent_documents(monkeypatch):
    candidates = [
        {
            "id": "chunk-1",
            "document_id": "missing-doc",
            "content": "Some content",
        }
    ]

    setup_search(monkeypatch, candidates, [], {})

    results = run(
        service.semantic_search(
            "test query", "org-1", "user-1"
        )
    )

    assert results == []


def test_returns_empty_when_all_permissions_denied(monkeypatch):
    candidates = [
        {
            "id": "chunk-1",
            "document_id": "doc-1",
            "content": "Restricted content",
        }
    ]

    documents = [
        {"_id": "doc-1", "name": "Restricted document"}
    ]

    setup_search(
        monkeypatch,
        candidates,
        documents,
        {"doc-1": None},
    )

    results = run(
        service.semantic_search(
            "test query", "org-1", "user-1"
        )
    )

    assert results == []
