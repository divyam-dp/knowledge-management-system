"""Security regressions for batched ACL resolution."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core import permissions
from app.repositories import resource_permission_repository as repo


def _active_membership(role: str = "member") -> dict:
    return {
        "organization_id": "org-b",
        "user_id": "user-1",
        "status": "active",
        "role": role,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "membership",
    [
        None,
        {"status": "inactive", "role": "admin"},
        {"status": "active", "role": "pending"},
    ],
    ids=["no-membership", "inactive-membership", "invalid-role"],
)
async def test_get_document_access_levels_rejects_inactive_or_invalid_membership(
    monkeypatch,
    membership,
):
    get_membership = AsyncMock(return_value=membership)
    get_permissions = AsyncMock(return_value=[])
    monkeypatch.setattr(permissions, "get_membership", get_membership)
    monkeypatch.setattr(
        permissions,
        "get_user_resource_permissions_for_resources",
        get_permissions,
    )

    result = await permissions.get_document_access_levels(
        current_user={"id": "user-1", "organization_id": "org-b"},
        documents=[
            {"id": "doc-1", "organization_id": "org-b"},
            {"id": "doc-2", "organization_id": "org-a"},
        ],
    )

    assert result == {}
    get_membership.assert_awaited_once_with(
        organization_id="org-b",
        user_id="user-1",
    )
    get_permissions.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_document_access_levels_resolves_mixed_batch_without_leaks(
    monkeypatch,
):
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(return_value=_active_membership("member")),
    )
    get_permissions = AsyncMock(
        side_effect=[
            [],
            [{"resource_id": "doc-shared", "permission": "viewer"}],
            [{"resource_id": "doc-revoked", "permission": "revoked"}],
        ]
    )
    monkeypatch.setattr(
        permissions,
        "get_user_resource_permissions_for_resources",
        get_permissions,
    )

    result = await permissions.get_document_access_levels(
        current_user={"id": "user-1", "organization_id": "org-b"},
        documents=[
            {"id": "doc-owned", "organization_id": "org-b", "owner_id": "user-1"},
            {"id": "doc-unshared", "organization_id": "org-b"},
            {"id": "doc-shared", "organization_id": "org-a"},
            {"id": "doc-revoked", "organization_id": "org-c"},
        ],
    )

    assert result == {
        "doc-owned": "owner",
        "doc-unshared": None,
        "doc-shared": "viewer",
        "doc-revoked": None,
    }
    assert get_permissions.await_count == 3
    assert get_permissions.await_args_list[0].kwargs == {
        "resource_ids": ["doc-unshared"],
        "user_id": "user-1",
        "organization_id": "org-b",
        "recipient_organization_id": "org-b",
    }
    assert get_permissions.await_args_list[1].kwargs == {
        "resource_ids": ["doc-shared"],
        "user_id": "user-1",
        "organization_id": "org-a",
        "recipient_organization_id": "org-b",
    }
    assert get_permissions.await_args_list[2].kwargs == {
        "resource_ids": ["doc-revoked"],
        "user_id": "user-1",
        "organization_id": "org-c",
        "recipient_organization_id": "org-b",
    }


@pytest.mark.asyncio
async def test_get_document_access_levels_grants_admin_all_same_org_documents(
    monkeypatch,
):
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(return_value=_active_membership("admin")),
    )
    get_permissions = AsyncMock(return_value=[])
    monkeypatch.setattr(
        permissions,
        "get_user_resource_permissions_for_resources",
        get_permissions,
    )

    result = await permissions.get_document_access_levels(
        current_user={"id": "user-1", "organization_id": "org-b"},
        documents=[
            {"id": "doc-1", "organization_id": "org-b"},
            {"id": "doc-2", "organization_id": "org-b"},
        ],
    )

    assert result == {"doc-1": "admin", "doc-2": "admin"}
    get_permissions.assert_not_awaited()


@pytest.mark.asyncio
async def test_assistant_drops_only_unauthorized_documents_in_multi_doc_batch(
    monkeypatch,
):
    from app.services import assistant_service
    from tests.test_assistant import make_chunk

    chunks = [
        {
            **make_chunk(),
            "document_id": "doc-ok",
            "id": "chunk-ok",
            "content": "ALLOWED_SENTINEL employees receive 20 days of leave.",
        },
        {
            **make_chunk(),
            "document_id": "doc-denied",
            "id": "chunk-denied",
            "content": "DENIED_SENTINEL confidential salary details.",
        },
    ]
    documents = [
        {"id": "doc-ok", "organization_id": "org-1", "is_deleted": False},
        {"id": "doc-denied", "organization_id": "org-1", "is_deleted": False},
    ]
    monkeypatch.setattr(
        assistant_service,
        "semantic_search",
        AsyncMock(return_value=chunks),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_documents_by_ids",
        AsyncMock(return_value=documents),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_document_access_levels",
        permissions.get_document_access_levels,
    )
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(return_value={
            "organization_id": "org-1",
            "user_id": "user-1",
            "status": "active",
            "role": "member",
        }),
    )
    monkeypatch.setattr(
        permissions,
        "get_user_resource_permissions_for_resources",
        AsyncMock(return_value=[
            {"resource_id": "doc-ok", "permission": "viewer"},
            {"resource_id": "doc-denied", "permission": "revoked"},
        ]),
    )
    create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Grounded [Source 1].")
                )
            ]
        )
    )
    monkeypatch.setattr(
        assistant_service,
        "groq_client",
        SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create)
            )
        ),
    )

    result = await assistant_service.ask_assistant(
        query="What is in the documents?",
        organization_id="org-1",
        user_id="user-1",
    )

    assert {source["document_id"] for source in result["sources"]} == {"doc-ok"}
    assert create.await_count == 1
    prompt = create.await_args.kwargs["messages"][1]["content"]
    assert "ALLOWED_SENTINEL" in prompt
    assert "DENIED_SENTINEL" not in prompt


@pytest.mark.asyncio
async def test_batch_permission_lookup_scopes_to_recipient_organization(
    monkeypatch,
):
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[])
    collection = MagicMock()
    collection.find.return_value = cursor
    monkeypatch.setattr(
        repo,
        "get_database",
        lambda: {repo.COLLECTION_NAME: collection},
    )

    await repo.get_user_resource_permissions_for_resources(
        resource_ids=["doc-1", "doc-1"],
        user_id="user-1",
        organization_id="org-a",
        recipient_organization_id="org-b",
    )

    query = collection.find.call_args.args[0]
    assert query["organization_id"] == "org-a"
    assert query["user_id"] == "user-1"
    assert query["resource_id"] == {"$in": ["doc-1"]}
    assert query["status"] == {"$ne": "revoked"}
    assert query["revoked_at"] is None
    assert query["$or"] == [{"recipient_organization_id": "org-b"}]
