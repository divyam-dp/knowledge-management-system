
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

    monkeypatch.setattr(
        documents_endpoint,
        "get_job_for_document",
        AsyncMock(return_value=None),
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
        documents_endpoint,
        "ensure_can_delete_document",
        AsyncMock(),
    )

    soft_delete = AsyncMock(
        return_value={
            "id": "doc-1",
            "deleted_at": "now",
        }
    )

    monkeypatch.setattr(
        documents_endpoint,
        "soft_delete_document",
        soft_delete,
    )

    monkeypatch.setattr(
        documents_endpoint,
        "get_job_for_document",
        AsyncMock(return_value=None),
    )

    await documents_endpoint.delete_document(
        document_id="doc-1",
        current_user=make_user("owner", "owner-1"),
    )

    soft_delete.assert_awaited_once()

    assert soft_delete.call_args.kwargs["deleted_by"] == "owner-1"
    assert soft_delete.call_args.kwargs["organization_id"] == "org-1"


@pytest.mark.asyncio
async def test_permanent_delete_requires_admin():
    with pytest.raises(HTTPException) as exc_info:
        await documents_endpoint.permanently_delete_document_from_bin(
            document_id="not-a-uuid",
            current_user=make_user("member", "member-1"),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_permanent_delete_removes_chunks(monkeypatch):
    """Permanent deletion routes through the repository's real deletion flow
    and verifies that chunks and resource permissions are cleaned up within
    the database transaction."""
    document_id = "00000000-0000-0000-0000-000000000001"
    organization_id = "org-1"

    # Track calls made inside the deletion transaction.
    captured = {
        "delete_chunks_args": None,
        "delete_permissions_args": None,
        "delete_jobs_args": None,
        "transaction_session": None,
    }

    async def mock_delete_document_chunks(
        document_id: str, organization_id: str, session=None
    ):
        captured["delete_chunks_args"] = (document_id, organization_id)
        captured["transaction_session"] = session
        return 0

    async def mock_delete_resource_permissions_for_resource(
        resource_id: str, organization_id: str, session=None
    ):
        captured["delete_permissions_args"] = (
            resource_id,
            organization_id,
        )
        return 0

    async def mock_delete_processing_jobs_for_document(
        document_id: str, session=None
    ):
        captured["delete_jobs_args"] = document_id
        return 0

    monkeypatch.setattr(
        document_repository,
        "delete_document_chunks",
        mock_delete_document_chunks,
    )
    monkeypatch.setattr(
        document_repository,
        "delete_resource_permissions_for_resource",
        mock_delete_resource_permissions_for_resource,
    )
    monkeypatch.setattr(
        document_repository,
        "delete_processing_jobs_for_document",
        mock_delete_processing_jobs_for_document,
    )
    monkeypatch.setattr(
        document_repository,
        "cancel_document_processing_jobs",
        AsyncMock(),
    )
    monkeypatch.setattr(
        document_repository,
        "delete_file",
        MagicMock(),
    )

    # Fake database/collection that lets the deletion flow proceed.
    class _FakeCollection:
        def __init__(self):
            self.find_one_return = {
                "_id": document_id,
                "name": "report.txt",
                "organization_id": organization_id,
                "storage_path": "/storage/doc.pdf",
                "is_deleted": True,
                "permanent_delete_in_progress": False,
            }

        async def find_one(self, query, session=None):
            # Return the document for the initial lookup and the
            # token-verified lookup inside the transaction.
            return dict(self.find_one_return)

        async def update_one(self, query, update, session=None):
            return MagicMock(matched_count=1)

        async def delete_one(self, query, session=None):
            return MagicMock(deleted_count=1)

    fake_collection = _FakeCollection()
    fake_db = MagicMock()
    fake_db.__getitem__.side_effect = lambda name: fake_collection

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def with_transaction(self, callback):
            return await callback(self)

    fake_session = _FakeSession()
    fake_db.client.start_session = MagicMock(return_value=fake_session)

    monkeypatch.setattr(
        document_repository,
        "get_database",
        lambda: fake_db,
    )

    result = await document_repository.permanently_delete_document(
        document_id,
        organization_id=organization_id,
    )

    # The repository flow should complete successfully.
    assert result["status"] == "deleted"

    # delete_document_chunks is called inside the transaction with the
    # correct document id, organization id, and an active session.
    assert captured["delete_chunks_args"] == (document_id, organization_id)
    assert captured["transaction_session"] is fake_session

    # Associated resource permissions are cleaned up in the same transaction.
    assert captured["delete_permissions_args"] == (
        document_id,
        organization_id,
    )

    # Processing jobs for the document are also removed.
    assert captured["delete_jobs_args"] == document_id


@pytest.mark.asyncio
async def test_viewer_cannot_create_folder():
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

    monkeypatch.setattr(
        document_repository,
        "get_database",
        lambda: db,
    )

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

    monkeypatch.setattr(
        folder_repository,
        "get_database",
        lambda: db,
    )

    result = await folder_repository.get_folder_by_id(
        "folder-1",
        organization_id="org-1",
    )

    assert result is None

    query = collection.find_one.call_args.args[0]

    assert query["organization_id"] == "org-1"
    assert query["_id"] == "folder-1"
