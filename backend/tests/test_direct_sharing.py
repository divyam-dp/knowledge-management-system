from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.responses import FileResponse

from app.api.v1.endpoints import documents as documents_endpoint
from app.core import permissions
from app.repositories import resource_permission_repository
from app.schemas.documents import DocumentRenameRequest
from app.schemas.resource_permissions import DocumentPermissionGrantRequest
from app.services import assistant_service, document_sharing_service, vector_search_service


def user(role: str, user_id: str = "recipient", organization_id: str = "org-b"):
    return {
        "id": user_id,
        "role": role,
        "organization_id": organization_id,
    }


@pytest.mark.asyncio
async def test_external_recipient_can_read_only_the_explicit_document(monkeypatch):
    document = {"id": "doc-1", "organization_id": "org-a", "owner_id": "owner"}
    membership = {"status": "active", "role": "member"}
    grant = {"permission": "viewer"}
    get_membership = AsyncMock(return_value=membership)
    get_permission = AsyncMock(return_value=grant)
    monkeypatch.setattr(permissions, "get_membership", get_membership)
    monkeypatch.setattr(permissions, "get_resource_permission", get_permission)

    await permissions.ensure_can_read_document(user("member"), document)
    with pytest.raises(HTTPException) as exc_info:
        await permissions.ensure_can_manage_document(user("member"), document)

    assert exc_info.value.status_code == 403
    assert get_permission.await_args.kwargs["organization_id"] == "org-a"
    assert get_permission.await_args.kwargs["recipient_organization_id"] == "org-b"


@pytest.mark.asyncio
async def test_revoked_external_grant_denies_document_access(monkeypatch):
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(return_value={"status": "active", "role": "member"}),
    )
    monkeypatch.setattr(
        permissions,
        "get_resource_permission",
        AsyncMock(return_value=None),
    )

    with pytest.raises(HTTPException) as exc_info:
        await permissions.ensure_can_read_document(
            user("member"),
            {"id": "doc-1", "organization_id": "org-a"},
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_external_recipient_can_download_explicitly_shared_document(
    monkeypatch,
    tmp_path,
):
    stored_file = tmp_path / "shared.pdf"
    stored_file.write_bytes(b"controlled test document")
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "id": "doc-1",
                "organization_id": "org-a",
                "name": "shared.pdf",
                "content_type": "application/pdf",
                "storage_path": str(stored_file),
                "is_deleted": False,
            }
        ),
    )
    monkeypatch.setattr(
        documents_endpoint.local_storage,
        "STORAGE_DIR",
        tmp_path,
    )
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(return_value={"status": "active", "role": "member"}),
    )
    monkeypatch.setattr(
        permissions,
        "get_resource_permission",
        AsyncMock(return_value={"permission": "viewer"}),
    )

    response = await documents_endpoint.download_document_by_id(
        "doc-1",
        user("member"),
    )

    assert isinstance(response, FileResponse)
    assert response.path == str(stored_file)


@pytest.mark.asyncio
async def test_revoked_external_grant_blocks_download(monkeypatch, tmp_path):
    stored_file = tmp_path / "shared.pdf"
    stored_file.write_bytes(b"controlled test document")
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "id": "doc-1",
                "organization_id": "org-a",
                "name": "shared.pdf",
                "storage_path": str(stored_file),
                "is_deleted": False,
            }
        ),
    )
    monkeypatch.setattr(
        documents_endpoint.local_storage,
        "STORAGE_DIR",
        tmp_path,
    )
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(return_value={"status": "active", "role": "member"}),
    )
    monkeypatch.setattr(
        permissions,
        "get_resource_permission",
        AsyncMock(return_value=None),
    )

    with pytest.raises(HTTPException) as exc_info:
        await documents_endpoint.download_document_by_id(
            "doc-1",
            user("member"),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_permission_lookup_excludes_revoked_grants(monkeypatch):
    collection = MagicMock()
    collection.find_one = AsyncMock(return_value=None)
    database = {"resource_permissions": collection}
    monkeypatch.setattr(
        resource_permission_repository,
        "get_database",
        lambda: database,
    )

    result = await resource_permission_repository.get_resource_permission(
        resource_id="doc-1",
        user_id="recipient",
        organization_id="org-a",
        recipient_organization_id="org-b",
    )

    query = collection.find_one.call_args.args[0]
    assert result is None
    assert query["status"] == {"$ne": "revoked"}
    assert query["revoked_at"] is None
    assert {"recipient_organization_id": "org-b"} in query["$or"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_non_admin_roles_cannot_share_or_revoke(role, monkeypatch):
    source_user = user(role, organization_id="org-a")
    document = {"id": "doc-1", "organization_id": "org-a"}

    if role == "member":
        monkeypatch.setattr(
            permissions,
            "get_membership",
            AsyncMock(
                return_value={"status": "active", "role": "member"}
            ),
        )
        monkeypatch.setattr(
            permissions,
            "get_resource_permission",
            AsyncMock(return_value=None),
        )

    with pytest.raises(HTTPException) as share_error:
        await permissions.ensure_can_share_document(
            source_user,
            document,
            "viewer",
        )
    with pytest.raises(HTTPException) as revoke_error:
        await permissions.ensure_can_manage_document_permissions(
            source_user,
            document,
        )

    assert share_error.value.status_code == 403
    assert revoke_error.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["owner", "admin"])
async def test_owner_and_admin_can_share_and_manage_grants(role, monkeypatch):
    monkeypatch.setattr(
        permissions,
        "get_document_access_level",
        AsyncMock(return_value=role),
    )
    current_user = user(role, organization_id="org-a")
    document = {"id": "doc-1", "organization_id": "org-a"}

    await permissions.ensure_can_share_document(
        current_user,
        document,
        "viewer",
    )
    await permissions.ensure_can_manage_document_permissions(
        current_user,
        document,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_member_and_viewer_cannot_delete_or_restore(role):
    with pytest.raises(HTTPException) as delete_error:
        await permissions.ensure_can_delete_document(
            user(role, organization_id="org-a"),
            {"id": "doc-1", "organization_id": "org-a"},
        )
    with pytest.raises(HTTPException) as restore_error:
        await permissions.ensure_can_restore_document(
            user(role, organization_id="org-a"),
            {"id": "doc-1", "organization_id": "org-a"},
        )

    assert delete_error.value.status_code == 403
    assert restore_error.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["owner", "admin"])
async def test_owner_and_admin_can_delete_or_restore(role, monkeypatch):
    monkeypatch.setattr(
        permissions,
        "get_document_access_level",
        AsyncMock(return_value=role),
    )
    current_user = user(role, organization_id="org-a")
    document = {"id": "doc-1", "organization_id": "org-a"}

    await permissions.ensure_can_delete_document(current_user, document)
    await permissions.ensure_can_restore_document(current_user, document)


@pytest.mark.asyncio
@pytest.mark.parametrize("recipient_organization_id", ["org-a", "org-b"])
async def test_sharing_by_email_records_recipient_organization(
    monkeypatch,
    recipient_organization_id,
):
    document = {"id": "doc-1", "organization_id": "org-a", "is_deleted": False}
    recipient = {
        "id": "recipient",
        "email": "recipient@acme.com",
        "status": "active",
    }
    membership = {
        "organization_id": recipient_organization_id,
        "status": "active",
    }
    saved_grant = {"resource_id": "doc-1", "user_id": "recipient"}
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(return_value=document),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "ensure_can_share_document",
        AsyncMock(),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_user_by_email",
        AsyncMock(return_value=recipient),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_active_membership_by_user",
        AsyncMock(return_value=membership),
    )
    save_grant = AsyncMock(return_value=saved_grant)
    monkeypatch.setattr(documents_endpoint, "upsert_resource_permission", save_grant)

    await documents_endpoint.grant_document_permission(
        "doc-1",
        DocumentPermissionGrantRequest(
            recipient_email="recipient@acme.com",
            permission="viewer",
        ),
        user("admin", "admin-1", "org-a"),
    )

    assert save_grant.await_args.kwargs["user_id"] == "recipient"
    assert (
        save_grant.await_args.kwargs["recipient_organization_id"]
        == recipient_organization_id
    )
    assert save_grant.await_args.kwargs["recipient_email"] == "recipient@acme.com"


@pytest.mark.asyncio
async def test_sharing_rejects_unregistered_email(monkeypatch):
    save_grant = AsyncMock()
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(return_value={"id": "doc-1", "organization_id": "org-a"}),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "ensure_can_share_document",
        AsyncMock(),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_user_by_email",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(documents_endpoint, "upsert_resource_permission", save_grant)

    with pytest.raises(HTTPException) as exc_info:
        await documents_endpoint.grant_document_permission(
            "doc-1",
            DocumentPermissionGrantRequest(
                recipient_email="new@acme.com",
                permission="viewer",
            ),
            user("admin", "admin-1", "org-a"),
        )

    assert exc_info.value.status_code == 404
    assert "register" in exc_info.value.detail
    save_grant.assert_not_awaited()


@pytest.mark.asyncio
async def test_external_member_grant_can_rename_only_shared_document(monkeypatch):
    source_document = {
        "id": "doc-1",
        "name": "shared.pdf",
        "organization_id": "org-a",
        "folder_id": None,
        "is_deleted": False,
    }
    monkeypatch.setattr(
        documents_endpoint,
        "get_documents_by_name",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "list_active_permissions_for_user",
        AsyncMock(
            return_value=[
                {
                    "resource_id": "doc-1",
                    "organization_id": "org-a",
                    "permission": "member",
                },
                {
                    "resource_id": "unrelated-doc",
                    "organization_id": "org-a",
                    "permission": "viewer",
                },
            ]
        ),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_documents_by_ids",
        AsyncMock(return_value=[source_document]),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "ensure_can_manage_document",
        AsyncMock(),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "document_name_exists",
        AsyncMock(return_value=False),
    )
    rename = AsyncMock(return_value={"id": "doc-1", "name": "renamed.pdf"})
    monkeypatch.setattr(documents_endpoint, "rename_document", rename)

    await documents_endpoint.rename_document_by_filename(
        name="shared.pdf",
        request=DocumentRenameRequest(name="renamed.pdf"),
        current_user=user("member"),
    )

    assert rename.await_args.kwargs["document_id"] == "doc-1"
    assert rename.await_args.kwargs["organization_id"] == "org-a"


@pytest.mark.asyncio
async def test_shared_listing_preserves_source_and_sender_metadata(monkeypatch):
    permission = {
        "resource_id": "doc-1",
        "organization_id": "org-a",
        "recipient_organization_id": "org-b",
        "user_id": "recipient",
        "granted_by": "sender",
        "permission": "viewer",
        "shared_at": "2026-01-02T00:00:00Z",
    }

    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        async def to_list(self, length=None):
            return self.rows

    class Collection:
        def __init__(self, rows):
            self.rows = rows

        def find(self, *_args, **_kwargs):
            return Cursor(self.rows)

    database = {
        "documents": Collection(
            [
                {
                    "_id": "doc-1",
                    "name": "Shared.pdf",
                    "organization_id": "org-a",
                    "owner_id": "owner",
                    "created_by": "owner",
                    "status": "active",
                }
            ]
        ),
        "users": Collection(
            [
                {"_id": "recipient", "email": "recipient@acme.com"},
                {"_id": "sender", "full_name": "Sender"},
                {"_id": "owner", "full_name": "Owner"},
            ]
        ),
        "organizations": Collection(
            [
                {"_id": "org-a", "name": "Source Org"},
                {"_id": "org-b", "name": "Recipient Org"},
            ]
        ),
    }
    monkeypatch.setattr(
        document_sharing_service,
        "list_active_permissions_for_user",
        AsyncMock(return_value=[permission]),
    )
    monkeypatch.setattr(
        document_sharing_service,
        "get_database",
        lambda: database,
    )

    result = await document_sharing_service.list_shared_documents(
        user_id="recipient",
        recipient_organization_id="org-b",
    )

    assert len(result) == 1
    assert result[0]["organization_id"] == "org-a"
    assert result[0]["sharing"]["original_organization_name"] == "Source Org"
    assert result[0]["sharing"]["shared_by_name"] == "Sender"
    assert result[0]["sharing"]["permission"] == "viewer"
    assert result[0]["sharing"]["access_status"] == "active"


@pytest.mark.asyncio
async def test_admin_activity_shows_outgoing_and_incoming_grants(monkeypatch):
    permission = {
        "resource_id": "doc-1",
        "organization_id": "org-a",
        "recipient_organization_id": "org-b",
        "user_id": "recipient",
        "granted_by": "sender",
        "permission": "member",
        "shared_at": "2026-01-02T00:00:00Z",
        "status": "active",
    }

    async def source_permissions(organization_id):
        return [permission] if organization_id == "org-a" else []

    async def recipient_permissions(organization_id):
        return [permission] if organization_id == "org-b" else []

    monkeypatch.setattr(
        document_sharing_service,
        "list_permissions_for_source_organization",
        source_permissions,
    )
    monkeypatch.setattr(
        document_sharing_service,
        "list_permissions_for_recipient_organization",
        recipient_permissions,
    )
    monkeypatch.setattr(
        document_sharing_service,
        "_lookup_records",
        AsyncMock(
            return_value=(
                {
                    "doc-1": {
                        "_id": "doc-1",
                        "name": "Shared.pdf",
                        "organization_id": "org-a",
                        "owner_id": "owner",
                    }
                },
                {
                    "sender": {"full_name": "Sender"},
                    "recipient": {
                        "full_name": "Recipient",
                        "email": "recipient@acme.com",
                    },
                    "owner": {"full_name": "Owner"},
                },
                {
                    "org-a": {"name": "Source Org"},
                    "org-b": {"name": "Recipient Org"},
                },
            )
        ),
    )

    outgoing = await document_sharing_service.list_organization_sharing_activity(
        "org-a"
    )
    incoming = await document_sharing_service.list_organization_sharing_activity(
        "org-b"
    )

    assert outgoing[0]["direction"] == "outgoing"
    assert outgoing[0]["can_revoke"] is True
    assert outgoing[0]["document_owner_name"] == "Owner"
    assert outgoing[0]["recipient_organization_name"] == "Recipient Org"
    assert incoming[0]["direction"] == "incoming"
    assert incoming[0]["can_revoke"] is False
    assert incoming[0]["original_organization_name"] == "Source Org"


@pytest.mark.asyncio
async def test_vector_search_includes_only_active_shared_source_document(monkeypatch):
    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        async def to_list(self, length=None):
            return self.rows

    candidate = {
        "document_id": "doc-1",
        "organization_id": "org-a",
        "content": "shared content",
        "score": 0.9,
    }
    main_cursor = Cursor([])
    shared_cursor = Cursor([candidate])
    chunk_collection = MagicMock()
    chunk_collection.aggregate = AsyncMock(
        side_effect=[main_cursor, shared_cursor]
    )
    document_cursor = Cursor(
        [
            {
                "_id": "doc-1",
                "organization_id": "org-a",
                "name": "Shared.pdf",
                "is_deleted": False,
            }
        ]
    )
    documents = MagicMock()
    documents.find.return_value = document_cursor
    database = {
        "document_chunks": chunk_collection,
        "documents": documents,
    }
    monkeypatch.setattr(
        vector_search_service,
        "get_database",
        lambda: database,
    )
    monkeypatch.setattr(
        vector_search_service,
        "encode_query",
        lambda _query: [0.0] * vector_search_service.EMBEDDING_DIMENSION,
    )
    monkeypatch.setattr(
        vector_search_service,
        "list_active_permissions_for_user",
        AsyncMock(
            return_value=[
                {
                    "organization_id": "org-a",
                    "resource_id": "doc-1",
                }
            ]
        ),
    )
    monkeypatch.setattr(
        vector_search_service,
        "get_document_access_levels",
        AsyncMock(return_value={"doc-1": "viewer"}),
    )
    monkeypatch.setattr(
        vector_search_service,
        "get_membership",
        AsyncMock(
            return_value={"status": "active", "role": "member"}
        ),
    )

    result = await vector_search_service.semantic_search(
        query="shared content",
        organization_id="org-b",
        user_id="recipient",
        top_k=1,
    )

    assert len(result) == 1
    assert result[0]["document_id"] == "doc-1"
    shared_pipeline = chunk_collection.aggregate.await_args_list[1].args[0]
    assert shared_pipeline[0]["$vectorSearch"]["filter"]["organization_id"] == "org-a"
    assert shared_pipeline[1]["$match"]["document_id"]["$in"] == ["doc-1"]


@pytest.mark.asyncio
async def test_assistant_reauthorizes_external_shared_document(monkeypatch):
    chunk = {
        "document_id": "doc-1",
        "content": "authorized text",
        "document_name": "Shared.pdf",
    }
    monkeypatch.setattr(
        assistant_service,
        "semantic_search",
        AsyncMock(return_value=[chunk]),
    )
    get_documents = AsyncMock(
        return_value=[
            {
                "id": "doc-1",
                "organization_id": "org-a",
                "name": "Shared.pdf",
            }
        ]
    )
    monkeypatch.setattr(
        assistant_service,
        "get_documents_by_ids",
        get_documents,
    )
    get_access_levels = AsyncMock(return_value={"doc-1": "viewer"})
    monkeypatch.setattr(
        assistant_service,
        "get_document_access_levels",
        get_access_levels,
    )
    client = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Grounded answer")
                )
            ]
        )
    )
    monkeypatch.setattr(assistant_service, "get_groq_client", lambda: client)

    result = await assistant_service.ask_assistant(
        "What is in this file?",
        organization_id="org-b",
        user_id="recipient",
    )

    assert result["answer"] == "Grounded answer"
    assert result["sources"][0]["document_id"] == "doc-1"
    get_documents.assert_awaited_once_with(["doc-1"])
    get_access_levels.assert_awaited_once_with(
        current_user={"id": "recipient", "organization_id": "org-b"},
        documents=get_documents.return_value,
    )


@pytest.mark.asyncio
async def test_assistant_drops_revoked_document_before_context(monkeypatch):
    monkeypatch.setattr(
        assistant_service,
        "semantic_search",
        AsyncMock(
            return_value=[
                {"document_id": "doc-1", "content": "revoked text"}
            ]
        ),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_documents_by_ids",
        AsyncMock(
            return_value=[
                {"id": "doc-1", "organization_id": "org-a"}
            ]
        ),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_document_access_levels",
        AsyncMock(return_value={"doc-1": None}),
    )
    client = MagicMock()
    client.chat.completions.create = AsyncMock()
    monkeypatch.setattr(assistant_service, "get_groq_client", lambda: client)

    result = await assistant_service.ask_assistant(
        "What is in this file?",
        organization_id="org-b",
        user_id="recipient",
    )

    assert result["sources"] == []
    client.chat.completions.create.assert_not_awaited()
