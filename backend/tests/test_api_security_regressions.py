from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.v1.endpoints import documents as documents_endpoint
from app.api.v1.endpoints import folders as folders_endpoint
from app.api.v1.endpoints import join_requests as join_requests_endpoint
from app.api.v1.endpoints import memberships as memberships_endpoint
from app.api.v1.endpoints import users as users_endpoint
from app.core.dependencies import get_current_user


def _user(role: str = "owner") -> dict:
    return {
        "id": "user-1",
        "organization_id": "org-1",
        "role": role,
    }


def _test_app(*routers, current_user: dict | None = None) -> FastAPI:
    app = FastAPI()
    for router in routers:
        app.include_router(router, prefix="/api/v1")
    if current_user is not None:
        async def override_current_user():
            return current_user

        app.dependency_overrides[get_current_user] = override_current_user
    return app


@pytest.mark.asyncio
async def test_user_registration_requires_authentication():
    app = _test_app(users_endpoint.router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/users/",
            json={
                "email": "new-member@example.test",
                "full_name": "New Member",
                "password": "test-password-123",
                "parent_organization_name": "Acme",
            },
        )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_non_admin_cannot_register_organization_member(monkeypatch):
    register_user = AsyncMock()
    monkeypatch.setattr(users_endpoint, "register_user", register_user)
    app = _test_app(users_endpoint.router, current_user=_user("member"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/users/",
            json={
                "email": "new-member@example.test",
                "full_name": "New Member",
                "password": "test-password-123",
                "parent_organization_name": "Acme",
            },
        )

    assert response.status_code == 403
    register_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_registration_is_bound_to_authenticated_organization(monkeypatch):
    register_user = AsyncMock(
        return_value={"user": {"id": "new-user"}, "membership": {}}
    )
    monkeypatch.setattr(users_endpoint, "register_user", register_user)
    app = _test_app(users_endpoint.router, current_user=_user("admin"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/users/",
            json={
                "email": "new-member@example.test",
                "full_name": "New Member",
                "password": "test-password-123",
                "parent_organization_name": "Acme",
            },
        )

    assert response.status_code == 201
    register_user.assert_awaited_once()
    assert register_user.await_args.kwargs["organization_id"] == "org-1"


@pytest.mark.asyncio
async def test_folder_contents_filters_documents_without_effective_acl(monkeypatch):
    monkeypatch.setattr(
        folders_endpoint,
        "get_folder_by_id",
        AsyncMock(return_value={"id": "folder-1", "name": "Private"}),
    )
    monkeypatch.setattr(
        folders_endpoint,
        "get_folder_contents",
        AsyncMock(
            return_value={
                "child_folders": [],
                "documents": [
                    {"id": "visible-doc", "name": "Shared"},
                    {"id": "private-doc", "name": "Restricted"},
                ],
                "total_folders": 0,
                "total_documents": 2,
            }
        ),
    )
    monkeypatch.setattr(
        folders_endpoint,
        "get_document_access_levels",
        AsyncMock(
            return_value={"visible-doc": "viewer"}
        ),
    )

    result = await folders_endpoint.get_folder_contents_endpoint(
        "folder-1",
        current_user=_user("member"),
    )

    assert [document["id"] for document in result["documents"]] == [
        "visible-doc"
    ]
    assert result["total_documents"] == 1


@pytest.mark.asyncio
async def test_viewer_cannot_cancel_organization_queue(monkeypatch):
    cancel_jobs = AsyncMock(return_value=2)
    monkeypatch.setattr(
        documents_endpoint,
        "cancel_processing_jobs_for_organization",
        cancel_jobs,
    )
    app = _test_app(
        documents_endpoint.router,
        current_user=_user("viewer"),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/documents/processing/cancel-queue"
        )

    assert response.status_code == 403
    cancel_jobs.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_can_cancel_organization_queue(monkeypatch):
    cancel_jobs = AsyncMock(return_value=2)
    monkeypatch.setattr(
        documents_endpoint,
        "cancel_processing_jobs_for_organization",
        cancel_jobs,
    )
    app = _test_app(
        documents_endpoint.router,
        current_user=_user("admin"),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/documents/processing/cancel-queue"
        )

    assert response.status_code == 200
    cancel_jobs.assert_awaited_once_with(
        "org-1",
        reason="Cancelled by user via queue",
    )


@pytest.mark.asyncio
async def test_expired_document_restore_returns_gone_not_server_error(monkeypatch):
    monkeypatch.setattr(
        documents_endpoint,
        "get_deleted_documents_by_name",
        AsyncMock(return_value=[{"id": "doc-1", "name": "old.pdf"}]),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "ensure_can_restore_document",
        AsyncMock(),
    )
    restore = AsyncMock(return_value={"status": "expired"})
    monkeypatch.setattr(
        documents_endpoint,
        "restore_document_repository",
        restore,
    )
    app = _test_app(
        documents_endpoint.router,
        current_user=_user("owner"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/documents/bin/by-name/restore",
            params={"name": "old.pdf"},
        )

    assert response.status_code == 410
    assert response.json()["detail"] == "Document retention period has expired."
    restore.assert_awaited_once_with("doc-1", organization_id="org-1")


@pytest.mark.asyncio
async def test_permanent_document_delete_calls_repository_with_valid_arguments(
    monkeypatch,
):
    document_id = "11111111-1111-4111-8111-111111111111"
    monkeypatch.setattr(
        documents_endpoint,
        "get_deleted_document_by_id",
        AsyncMock(return_value={"id": document_id, "name": "old.pdf"}),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_job_for_document",
        AsyncMock(return_value=None),
    )
    permanent_delete = AsyncMock(
        return_value={"status": "deleted", "name": "old.pdf"}
    )
    monkeypatch.setattr(
        documents_endpoint,
        "permanently_delete_document_repository",
        permanent_delete,
    )
    app = _test_app(
        documents_endpoint.router,
        current_user=_user("owner"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.delete(
            f"/api/v1/documents/bin/{document_id}/permanent"
        )

    assert response.status_code == 200
    permanent_delete.assert_awaited_once_with(
        document_id,
        organization_id="org-1",
    )


@pytest.mark.asyncio
async def test_member_cannot_list_organization_join_requests(monkeypatch):
    list_requests = AsyncMock(return_value=[])
    monkeypatch.setattr(
        join_requests_endpoint,
        "get_organization_join_requests",
        list_requests,
    )
    app = _test_app(
        join_requests_endpoint.router,
        current_user=_user("member"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/api/v1/organizations/org-1/join-requests/"
        )

    assert response.status_code == 403
    list_requests.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_can_list_organization_join_requests(monkeypatch):
    list_requests = AsyncMock(return_value=[])
    monkeypatch.setattr(
        join_requests_endpoint,
        "get_organization_join_requests",
        list_requests,
    )
    app = _test_app(
        join_requests_endpoint.router,
        current_user=_user("admin"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/api/v1/organizations/org-1/join-requests/"
        )

    assert response.status_code == 200
    list_requests.assert_awaited_once_with(
        organization_id="org-1",
        status=None,
    )


@pytest.mark.asyncio
async def test_source_admin_cannot_transfer_member_without_destination_approval():
    app = _test_app(
        memberships_endpoint.router,
        current_user=_user("admin"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/organizations/org-1/members/user-2/transfer",
            json={
                "new_organization_id": "org-2",
                "new_role": "admin",
            },
        )

    assert response.status_code == 403
    assert "destination-organization approval" in response.json()["detail"]
