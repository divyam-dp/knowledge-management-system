from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import vector_search_service as service


EMBEDDING = [0.1] * 384


def make_chunk(document_id="doc-1", chunk_index=0, score=0.9):
    return {
        "id": f"{document_id}:{chunk_index}",
        "document_id": document_id,
        "chunk_index": chunk_index,
        "content": "Policy content",
        "section_title": "Policy",
        "page_number": 1,
        "metadata": {"source_type": "document"},
        "score": score,
    }


def make_document(document_id="doc-1", name="policy.txt", **overrides):
    document = {
        "_id": document_id,
        "name": name,
        "owner_id": "other-user",
        "created_by": "other-user",
        "uploaded_by": "other-user",
        "organization_id": "org-1",
    }
    document.update(overrides)
    return document


def make_search_context(
    monkeypatch,
    *,
    membership,
    candidates,
    documents,
    permission_records=None,
):
    chunk_cursor = MagicMock()
    chunk_cursor.to_list = AsyncMock(return_value=candidates)
    chunk_collection = MagicMock()
    chunk_collection.aggregate = AsyncMock(return_value=chunk_cursor)

    document_cursor = MagicMock()
    document_cursor.to_list = AsyncMock(return_value=documents)
    document_collection = MagicMock()
    document_collection.find = MagicMock(return_value=document_cursor)

    db = MagicMock()
    db.__getitem__.side_effect = {
        "document_chunks": chunk_collection,
        "documents": document_collection,
    }.__getitem__

    encode_query = MagicMock(return_value=EMBEDDING)
    get_membership = AsyncMock(return_value=membership)
    get_permissions = AsyncMock(return_value=permission_records or [])

    monkeypatch.setattr(service, "get_database", lambda: db)
    monkeypatch.setattr(service, "encode_query", encode_query)
    monkeypatch.setattr(service, "get_membership", get_membership)
    monkeypatch.setattr(
        service,
        "get_user_resource_permissions_for_resources",
        get_permissions,
    )

    return SimpleNamespace(
        chunk_collection=chunk_collection,
        document_collection=document_collection,
        encode_query=encode_query,
        get_membership=get_membership,
        get_permissions=get_permissions,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["owner", "admin"])
async def test_org_admin_roles_can_read_any_document(monkeypatch, role):
    context = make_search_context(
        monkeypatch,
        membership={"role": role, "status": "active"},
        candidates=[make_chunk()],
        documents=[make_document()],
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="admin-1",
        top_k=5,
    )

    assert len(results) == 1
    assert results[0]["document_name"] == "policy.txt"
    assert "access_level" not in results[0]
    context.get_permissions.assert_not_awaited()

    pipeline = context.chunk_collection.aggregate.call_args.args[0]
    vector_stage = pipeline[0]["$vectorSearch"]
    assert vector_stage["index"] == service.INDEX_NAME
    assert vector_stage["queryVector"] == EMBEDDING


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "membership",
    [
        None,
        {"role": "member", "status": "removed"},
        {"role": "guest", "status": "active"},
    ],
)
async def test_invalid_membership_returns_no_results(monkeypatch, membership):
    context = make_search_context(
        monkeypatch,
        membership=membership,
        candidates=[make_chunk()],
        documents=[make_document()],
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="user-1",
        top_k=5,
    )

    assert results == []
    context.encode_query.assert_not_called()
    context.get_permissions.assert_not_awaited()
    context.chunk_collection.aggregate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "owner_field",
    ["owner_id", "created_by", "uploaded_by"],
)
async def test_member_can_read_owned_document(monkeypatch, owner_field):
    context = make_search_context(
        monkeypatch,
        membership={"role": "member", "status": "active"},
        candidates=[make_chunk()],
        documents=[make_document(**{owner_field: "user-1"})],
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="user-1",
        top_k=5,
    )

    assert len(results) == 1
    assert results[0]["document_name"] == "policy.txt"


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", ["admin", "member", "viewer"])
async def test_member_can_read_explicitly_shared_document(
    monkeypatch,
    permission,
):
    context = make_search_context(
        monkeypatch,
        membership={"role": "member", "status": "active"},
        candidates=[make_chunk()],
        documents=[make_document()],
        permission_records=[
            {"resource_id": "doc-1", "permission": permission}
        ],
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="user-1",
        top_k=5,
    )

    assert len(results) == 1
    context.get_permissions.assert_awaited_once_with(
        resource_ids=["doc-1"],
        user_id="user-1",
        organization_id="org-1",
        resource_type="document",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permission_records",
    [
        [],
        [{"resource_id": "doc-1", "permission": "none"}],
    ],
)
async def test_member_without_valid_permission_gets_no_results(
    monkeypatch,
    permission_records,
):
    make_search_context(
        monkeypatch,
        membership={"role": "member", "status": "active"},
        candidates=[make_chunk()],
        documents=[make_document()],
        permission_records=permission_records,
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="user-1",
        top_k=5,
    )

    assert results == []


@pytest.mark.asyncio
async def test_results_preserve_order_apply_top_k_and_filter_documents(
    monkeypatch,
):
    context = make_search_context(
        monkeypatch,
        membership={"role": "member", "status": "active"},
        candidates=[
            make_chunk("doc-1", score=0.9),
            make_chunk("doc-2", score=0.8),
            make_chunk("doc-3", score=0.7),
        ],
        documents=[
            make_document("doc-1", name="one.txt", owner_id="user-1"),
            make_document("doc-2", name="two.txt", created_by="user-1"),
        ],
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="user-1",
        top_k=2,
    )

    assert [result["document_id"] for result in results] == [
        "doc-1",
        "doc-2",
    ]
    assert [result["score"] for result in results] == [0.9, 0.8]

    document_query = context.document_collection.find.call_args.args[0]
    assert document_query["organization_id"] == "org-1"
    assert document_query["is_deleted"] == {"$ne": True}

    projection = context.document_collection.find.call_args.args[1]
    assert {"owner_id", "created_by", "uploaded_by"} <= set(projection)
    assert "access_level" not in projection
    assert "allowed_user_ids" not in projection


@pytest.mark.asyncio
async def test_missing_documents_return_no_results(monkeypatch):
    context = make_search_context(
        monkeypatch,
        membership={"role": "member", "status": "active"},
        candidates=[make_chunk()],
        documents=[],
    )

    results = await service.semantic_search(
        query="leave policy",
        organization_id="org-1",
        user_id="user-1",
        top_k=5,
    )

    assert results == []
    context.get_permissions.assert_not_awaited()
