from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories import organizations_join_request_repository as request_repository
from app.schemas.organizations import JoinRequestStatus, OrgRole
from app.services import join_requests_service


@pytest.mark.asyncio
async def test_duplicate_pending_join_request_is_rejected(monkeypatch):
    organizations = MagicMock()
    organizations.find_one = AsyncMock(return_value={"status": "active"})
    requests = MagicMock()
    requests.find_one = AsyncMock(return_value={"status": "pending"})
    requests.insert_one = AsyncMock()
    database = {"organizations": organizations, "organization_join_requests": requests}
    monkeypatch.setattr(request_repository, "get_database", lambda: database)

    with pytest.raises(ValueError, match="pending join request already exists"):
        await request_repository.create_join_request(
            organization_id="org-a",
            user_id="requester",
        )

    requests.insert_one.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["member", "viewer"])
async def test_members_and_viewers_cannot_review_join_requests(monkeypatch, role):
    monkeypatch.setattr(
        join_requests_service,
        "get_join_request",
        AsyncMock(
            return_value={
                "id": "request-1",
                "user_id": "requester",
                "status": "pending",
            }
        ),
    )
    monkeypatch.setattr(
        join_requests_service,
        "get_membership",
        AsyncMock(return_value={"status": "active", "role": role}),
    )

    with pytest.raises(ValueError, match="not authorized"):
        await join_requests_service.review_join_request(
            organization_id="org-a",
            request_id="request-1",
            decision=JoinRequestStatus.APPROVED,
            reviewer_id="reviewer",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["owner", "admin"])
async def test_owner_or_admin_approval_creates_default_member_membership(
    monkeypatch,
    role,
):
    monkeypatch.setattr(
        join_requests_service,
        "get_join_request",
        AsyncMock(
            return_value={
                "id": "request-1",
                "user_id": "requester",
                "status": "pending",
            }
        ),
    )
    get_membership = AsyncMock(
        side_effect=[
            {"status": "active", "role": role},
            None,
        ]
    )
    monkeypatch.setattr(join_requests_service, "get_membership", get_membership)
    monkeypatch.setattr(
        join_requests_service,
        "get_active_membership_by_user",
        AsyncMock(return_value=None),
    )
    users = MagicMock()
    users.find_one = AsyncMock(return_value={"_id": "requester"})
    users.update_one = AsyncMock()
    members = MagicMock()
    members.update_one = AsyncMock()
    database = {"users": users, "organization_members": members}
    monkeypatch.setattr(join_requests_service, "get_database", lambda: database)

    membership = {
        "id": "membership-1",
        "user_id": "requester",
        "organization_id": "org-a",
        "role": "member",
        "status": "active",
    }
    create_membership = AsyncMock(return_value=membership)
    monkeypatch.setattr(
        join_requests_service,
        "create_membership",
        create_membership,
    )
    update_request = AsyncMock(
        return_value={"id": "request-1", "status": "approved"}
    )
    monkeypatch.setattr(
        join_requests_service,
        "update_join_request_status",
        update_request,
    )

    result = await join_requests_service.review_join_request(
        organization_id="org-a",
        request_id="request-1",
        decision=JoinRequestStatus.APPROVED,
        reviewer_id="reviewer",
    )

    assert result["membership"] == membership
    assert result["request"]["status"] == "approved"
    assert create_membership.await_args.kwargs["role"] == OrgRole.MEMBER
    assert update_request.await_args.kwargs["status"] == JoinRequestStatus.APPROVED
