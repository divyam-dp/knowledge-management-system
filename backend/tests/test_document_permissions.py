from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import documents as documents_endpoint
from app.api.v1.endpoints import folders as folders_endpoint
from app.core import permissions
from app.repositories import document_repository, folder_repository


def make_user(role: str, user_id: str = "user-1", org_id: str = "org-1"):
    return {
        "id": user_id,
        "role": role,
        "organization_id": org_id,
    }


def test_admin_can_manage_any_document():
    assert permissions.can_manage_owned_resource(
        make_user("admin", "admin-1"),
        {"owner_id": "someone-else"},
    ) is True


def test_member_can_manage_own_document():
    assert permissions.can_manage_owned_resource(
        make_user("member", "member-1"),
        {"owner_id": "member-1"},
    ) is True


def test_member_cannot_manage_other_users_document():
    assert permissions.can_manage_owned_resource(
        make_user("member", "member-1"),
        {"owner_id": "member-2"},
    ) is False


def test_viewer_cannot_write():
    with pytest.raises(HTTPException) as exc_info:
        permissions.ensure_can_write(make_user("viewer"))

    assert exc_info.value.status_code == 403


def test_member_cannot_permanently_delete():
    with pytest.raises(HTTPException) as exc_info:
        permissions.ensure_can_permanently_delete(make_user("member"))

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_delete_document_rejects_non_owner_member(monkeypatch):
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "id": "doc-1",
                "owner_id": "other-user",
                "organization_id": "org-1",
            }
        ),
    )
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(
            return_value={"role": "member", "status": "active"}
        ),
    )
    monkeypatch.setattr(
        permissions,
        "get_resource_permission",
        AsyncMock(return_value=None),
    )
    soft_delete = AsyncMock()
    monkeypatch.setattr(
        documents_endpoint,
        "soft_delete_document",
        soft_delete,
    )

    with pytest.raises(HTTPException) as exc_info:
        await documents_endpoint.delete_document(
            document_id="doc-1",
            current_user=make_user("member", "member-1"),
        )

    assert exc_info.value.status_code == 403
    soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_document_records_deleted_by(monkeypatch):
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "id": "doc-1",
                "owner_id": "member-1",
                "organization_id": "org-1",
            }
        ),
    )
    monkeypatch.setattr(
        permissions,
        "get_membership",
        AsyncMock(
            return_value={"role": "member", "status": "active"}
        ),
    )
    soft_delete = AsyncMock(
        return_value={"id": "doc-1", "deleted_at": "now"},
    )
    monkeypatch.setattr(
        documents_endpoint,
        "soft_delete_document",
        soft_delete,
    )

    await documents_endpoint.delete_document(
        document_id="doc-1",
        current_user=make_user("member", "member-1"),
    )

    assert soft_delete.call_args.kwargs["deleted_by"] == "member-1"
    assert soft_delete.call_args.kwargs["organization_id"] == "org-1"


@pytest.mark.asyncio
async def test_permanent_delete_requires_admin(monkeypatch):
    with pytest.raises(HTTPException) as exc_info:
        await documents_endpoint.permanently_delete_document_from_bin(
            name="report.txt",
            current_user=make_user("member", "member-1"),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_permanent_delete_removes_chunks(monkeypatch):
    monkeypatch.setattr(
        documents_endpoint,
        "get_deleted_documents_by_name",
        AsyncMock(return_value=[{"id": "doc-1", "name": "report.txt"}]),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "permanently_delete_document_repository",
        AsyncMock(return_value={"status": "deleted", "name": "report.txt"}),
    )
    delete_chunks = AsyncMock()
    monkeypatch.setattr(
        documents_endpoint,
        "delete_document_chunks",
        delete_chunks,
    )

    result = await documents_endpoint.permanently_delete_document_from_bin(
        name="report.txt",
        current_user=make_user("owner", "owner-1"),
    )

    assert result["message"] == "Document permanently deleted successfully"
    delete_chunks.assert_awaited_once_with("doc-1")


@pytest.mark.asyncio
async def test_viewer_cannot_create_folder(monkeypatch):
    with pytest.raises(HTTPException) as exc_info:
        await folders_endpoint.create_new_folder(
            request=folders_endpoint.FolderCreateRequest(name="Reports"),
            current_user=make_user("viewer"),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_document_queries_are_scoped_to_organization(monkeypatch):
    collection = MagicMock()
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[])
    collection.aggregate = AsyncMock(return_value=cursor)

    db = MagicMock()
    db.__getitem__.return_value = collection
    monkeypatch.setattr(document_repository, "get_database", lambda: db)

    await document_repository.get_documents_paginated(
        page=1,
        limit=10,
        organization_id="org-1",
    )

    pipeline = collection.aggregate.call_args.args[0]
    assert pipeline[0]["$match"]["organization_id"] == "org-1"


@pytest.mark.asyncio
async def test_folder_lookup_is_scoped_to_organization(monkeypatch):
    collection = MagicMock()
    collection.find_one = AsyncMock(return_value=None)

    db = MagicMock()
    db.__getitem__.return_value = collection
    monkeypatch.setattr(folder_repository, "get_database", lambda: db)

    result = await folder_repository.get_folder_by_id(
        "folder-1",
        organization_id="org-1",
    )

    assert result is None
    query = collection.find_one.call_args.args[0]
    assert query["organization_id"] == "org-1"
    assert query["_id"] == "folder-1"
