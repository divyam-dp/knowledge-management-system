from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.api.v1.endpoints import documents as documents_endpoint
from app.api.v1.endpoints import folders as folders_endpoint
from app.api.v1.endpoints import join_requests as join_requests_endpoint
from app.api.v1.endpoints import memberships as memberships_endpoint
from app.api.v1.endpoints import users as users_endpoint
from app.core import dependencies as auth_dependencies
from app.core.dependencies import get_current_user, get_join_request_user
from app.repositories.pagination import PaginatedList


def _user(role: str = "owner") -> dict:
    return {
        "id": "user-1",
        "organization_id": "org-1",
        "role": role,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("token_type", [None, "onboarding", "password-reset"])
async def test_non_access_jwt_types_are_rejected(monkeypatch, token_type):
    decode = MagicMock(
        return_value={
            "sub": "user-1",
            "org_id": "org-1",
            "token_type": token_type,
        }
    )
    get_database = MagicMock()
    monkeypatch.setattr(auth_dependencies.jwt, "decode", decode)
    monkeypatch.setattr(auth_dependencies, "get_database", get_database)
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials="signed-token",
    )

    with pytest.raises(HTTPException) as exc_info:
        await auth_dependencies.get_current_user(credentials)

    assert exc_info.value.status_code == 401
    get_database.assert_not_called()


def _test_app(*routers, current_user: dict | None = None) -> FastAPI:
    app = FastAPI()
    for router in routers:
        app.include_router(router, prefix="/api/v1")
    if current_user is not None:
        async def override_current_user():
            return current_user

        app.dependency_overrides[get_current_user] = override_current_user
        app.dependency_overrides[get_join_request_user] = override_current_user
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
async def test_admin_cannot_suspend_another_admin(monkeypatch):
    users = MagicMock()
    users.find_one = AsyncMock(
        return_value={
            "_id": "admin-2",
            "parent_organization_id": "org-1",
            "status": "active",
            "email": "admin2@example.test",
            "full_name": "Another Admin",
            "created_at": None,
            "updated_at": None,
        }
    )
    users.update_one = AsyncMock()
    memberships = MagicMock()
    memberships.find_one = AsyncMock(
        return_value={"role": "admin", "status": "active"}
    )
    organizations = MagicMock()
    organizations.find_one = AsyncMock(
        return_value={"_id": "org-1", "owner_user_id": "user-1"}
    )
    database = {
        "users": users,
        "organization_members": memberships,
        "organizations": organizations,
    }
    monkeypatch.setattr(users_endpoint, "get_database", lambda: database)

    with pytest.raises(HTTPException) as exc_info:
        await users_endpoint.update_user_status(
            "admin-2",
            users_endpoint.UserStatus.SUSPENDED,
            current_user=_user("admin"),
        )

    assert exc_info.value.status_code == 403
    users.update_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_folder_contents_filters_documents_without_effective_acl(monkeypatch):
    monkeypatch.setattr(
        folders_endpoint,
        "get_folder_by_id",
        AsyncMock(
            return_value={
                "id": "folder-1",
                "name": "Private",
                "owner_id": "user-1",
            }
        ),
    )
    monkeypatch.setattr(
        folders_endpoint,
        "get_folder_contents",
        AsyncMock(
            return_value={
                "child_folders": [
                    {"id": "own-child", "owner_id": "user-1"},
                    {"id": "other-child", "owner_id": "user-2"},
                ],
                "documents": [
                    {"id": "visible-doc", "name": "Shared"},
                    {"id": "private-doc", "name": "Restricted"},
                ],
                "total_folders": 2,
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
    assert [folder["id"] for folder in result["child_folders"]] == [
        "own-child"
    ]
    assert result["total_folders"] == 1


@pytest.mark.asyncio
async def test_member_folder_listing_excludes_other_users_folders(monkeypatch):
    monkeypatch.setattr(
        folders_endpoint,
        "get_folders",
        AsyncMock(
            return_value=[
                {"id": "own-folder", "owner_id": "user-1"},
                {"id": "other-folder", "owner_id": "user-2"},
            ]
        ),
    )

    result = await folders_endpoint.list_folders(
        parent_folder_id=None,
        current_user=_user("member"),
    )

    assert [folder["id"] for folder in result["items"]] == ["own-folder"]
    assert result["total"] == 1


@pytest.mark.asyncio
async def test_member_cannot_read_another_users_folder(monkeypatch):
    monkeypatch.setattr(
        folders_endpoint,
        "get_folder_by_id",
        AsyncMock(
            return_value={"id": "other-folder", "owner_id": "user-2"}
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await folders_endpoint.get_folder_details(
            "other-folder",
            current_user=_user("member"),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_member_cannot_create_subfolder_in_another_users_folder(
    monkeypatch,
):
    monkeypatch.setattr(
        folders_endpoint,
        "get_folder_by_id",
        AsyncMock(
            return_value={"id": "other-folder", "owner_id": "user-2"}
        ),
    )
    folder_name_exists = AsyncMock(return_value=False)
    monkeypatch.setattr(
        folders_endpoint,
        "folder_name_exists",
        folder_name_exists,
    )

    with pytest.raises(HTTPException) as exc_info:
        await folders_endpoint.create_new_folder(
            request=folders_endpoint.FolderCreateRequest(
                name="Injected",
                parent_folder_id="other-folder",
            ),
            current_user=_user("member"),
        )

    assert exc_info.value.status_code == 403
    folder_name_exists.assert_not_awaited()


@pytest.mark.asyncio
async def test_member_cannot_move_document_into_another_users_folder(
    monkeypatch,
):
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "id": "doc-1",
                "name": "private.pdf",
                "organization_id": "org-1",
                "folder_id": None,
            }
        ),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "ensure_can_manage_document",
        AsyncMock(),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_folder_by_id",
        AsyncMock(
            return_value={"id": "other-folder", "owner_id": "user-2"}
        ),
    )
    move_document = AsyncMock()
    monkeypatch.setattr(
        documents_endpoint,
        "move_document",
        move_document,
    )

    with pytest.raises(HTTPException) as exc_info:
        await documents_endpoint.move_existing_document(
            "doc-1",
            documents_endpoint.DocumentMoveRequest(
                folder_id="other-folder"
            ),
            current_user=_user("member"),
        )

    assert exc_info.value.status_code == 403
    move_document.assert_not_awaited()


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
async def test_member_sees_only_own_organization_join_requests(monkeypatch):
    list_requests = AsyncMock(return_value=[])
    user_requests = AsyncMock(
        return_value=[
            {
                "id": "own-request",
                "user_id": "user-1",
                "organization_id": "org-1",
                "status": "pending",
            },
            {
                "id": "other-request",
                "user_id": "user-2",
                "organization_id": "org-1",
                "status": "pending",
            },
            {
                "id": "other-org-request",
                "user_id": "user-1",
                "organization_id": "org-2",
                "status": "pending",
            },
        ]
    )
    monkeypatch.setattr(
        join_requests_endpoint,
        "get_organization_join_requests",
        list_requests,
    )
    monkeypatch.setattr(
        join_requests_endpoint,
        "get_user_join_requests",
        user_requests,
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

    assert response.status_code == 200
    assert [request["id"] for request in response.json()] == [
        "own-request"
    ]
    list_requests.assert_not_awaited()
    user_requests.assert_awaited_once_with("user-1")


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
        limit=50,
        offset=0,
    )


@pytest.mark.asyncio
async def test_admin_join_request_listing_forwards_page_parameters(monkeypatch):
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
            "/api/v1/organizations/org-1/join-requests/?limit=25&offset=50"
        )

    assert response.status_code == 200
    list_requests.assert_awaited_once_with(
        organization_id="org-1",
        status=None,
        limit=25,
        offset=50,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query",),
    [
        ("limit=0",),
        ("limit=201",),
        ("offset=-1",),
        ("limit=abc",),
        ("offset=abc",),
    ],
)
async def test_admin_join_request_listing_rejects_invalid_pagination(
    query,
    monkeypatch,
):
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
            f"/api/v1/organizations/org-1/join-requests/?{query}"
        )

    assert response.status_code == 422
    list_requests.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("items", "has_more", "next_offset", "expected_has_more", "expected_next"),
    [
        ([{"id": "item-1"}], False, None, "false", None),
        ([{"id": "item-1"}], True, 25, "true", "25"),
        ([], False, None, "false", None),
    ],
    ids=["last-page", "middle-page", "empty"],
)
async def test_admin_join_request_listing_sets_pagination_headers(
    items,
    has_more,
    next_offset,
    expected_has_more,
    expected_next,
    monkeypatch,
):
    list_requests = AsyncMock(
        return_value=PaginatedList(
            items,
            has_more=has_more,
            next_offset=next_offset,
        )
    )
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
            "/api/v1/organizations/org-1/join-requests/?limit=25&offset=0"
        )

    assert response.status_code == 200
    assert response.json() == items
    assert response.headers["x-has-more"] == expected_has_more
    assert response.headers.get("x-next-offset") == expected_next


@pytest.mark.asyncio
async def test_membership_listing_forwards_page_parameters(monkeypatch):
    list_members = AsyncMock(return_value=[])
    monkeypatch.setattr(
        memberships_endpoint,
        "get_memberships_by_organization",
        list_members,
    )
    app = _test_app(
        memberships_endpoint.router,
        current_user=_user("admin"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/api/v1/organizations/org-1/members/?limit=25&offset=50"
        )

    assert response.status_code == 200
    list_members.assert_awaited_once_with(
        organization_id="org-1",
        status=memberships_endpoint.MembershipStatus.ACTIVE,
        search=None,
        limit=25,
        offset=50,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("items", "has_more", "next_offset", "expected_has_more", "expected_next"),
    [
        ([{"id": "item-1"}], False, None, "false", None),
        ([{"id": "item-1"}], True, 25, "true", "25"),
        ([], False, None, "false", None),
    ],
    ids=["last-page", "middle-page", "empty"],
)
async def test_membership_listing_sets_pagination_headers(
    items,
    has_more,
    next_offset,
    expected_has_more,
    expected_next,
    monkeypatch,
):
    list_members = AsyncMock(
        return_value=PaginatedList(
            items,
            has_more=has_more,
            next_offset=next_offset,
        )
    )
    monkeypatch.setattr(
        memberships_endpoint,
        "get_memberships_by_organization",
        list_members,
    )
    app = _test_app(
        memberships_endpoint.router,
        current_user=_user("admin"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/api/v1/organizations/org-1/members/?limit=25&offset=0"
        )

    assert response.status_code == 200
    assert response.json() == items
    assert response.headers["x-has-more"] == expected_has_more
    assert response.headers.get("x-next-offset") == expected_next


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query",),
    [
        ("limit=0",),
        ("limit=201",),
        ("offset=-1",),
        ("limit=abc",),
        ("offset=abc",),
    ],
)
async def test_membership_listing_rejects_invalid_pagination(
    query,
    monkeypatch,
):
    list_members = AsyncMock(return_value=[])
    monkeypatch.setattr(
        memberships_endpoint,
        "get_memberships_by_organization",
        list_members,
    )
    app = _test_app(
        memberships_endpoint.router,
        current_user=_user("admin"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            f"/api/v1/organizations/org-1/members/?{query}"
        )

    assert response.status_code == 422
    list_members.assert_not_awaited()


@pytest.mark.asyncio
async def test_membership_listing_maps_search_user_cap_error_to_400(monkeypatch):
    list_members = AsyncMock(
        side_effect=ValueError(
            "Search matches more than 1000 active users; narrow the search."
        )
    )
    monkeypatch.setattr(
        memberships_endpoint,
        "get_memberships_by_organization",
        list_members,
    )
    app = _test_app(
        memberships_endpoint.router,
        current_user=_user("admin"),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/api/v1/organizations/org-1/members/?search=a&limit=50"
        )

    assert response.status_code == 400
    assert "more than 1000 active users" in response.json()["detail"]
    list_members.assert_awaited_once_with(
        organization_id="org-1",
        status=memberships_endpoint.MembershipStatus.ACTIVE,
        search="a",
        limit=50,
        offset=0,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("router", "path", "repository_module", "repository_attr"),
    [
        (
            memberships_endpoint.router,
            "/api/v1/organizations/org-2/members/",
            memberships_endpoint,
            "get_memberships_by_organization",
        ),
        (
            join_requests_endpoint.router,
            "/api/v1/organizations/org-2/join-requests/",
            join_requests_endpoint,
            "get_organization_join_requests",
        ),
    ],
    ids=["members", "join-requests"],
)
async def test_admin_cannot_list_another_organizations_records(
    router,
    path,
    repository_module,
    repository_attr,
    monkeypatch,
):
    repository_call = AsyncMock(return_value=[])
    monkeypatch.setattr(repository_module, repository_attr, repository_call)
    app = _test_app(router, current_user=_user("admin"))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get(path)

    assert response.status_code == 403
    repository_call.assert_not_awaited()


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
