from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.v1.endpoints import memberships as memberships_endpoint
from app.repositories import organizations_member_repository as member_repo
from app.schemas.auth import LoginRequest
from app.schemas.organizations import OrgRole
from app.schemas.users import UserRegistrationRequest
from app.services import organizations_service, users_service


class FakeTransactionContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def start_transaction(self):
        return FakeTransactionContext()


class FakeClient:
    def start_session(self):
        return FakeSession()


class FakeDatabase:
    def __init__(self, collections):
        self.client = FakeClient()
        self._collections = collections

    def __getitem__(self, name):
        return self._collections[name]


def make_collection(**methods):
    collection = MagicMock()
    for name, value in methods.items():
        setattr(collection, name, value)
    return collection


def test_login_accepts_reserved_test_email_domain():
    request = LoginRequest(
        email="  Owner@Acme.Test  ",
        password="KmsTest!2026",
    )

    assert request.email == "owner@acme.test"


@pytest.mark.asyncio
async def test_create_organization_with_owner_awaits_transaction(monkeypatch):
    organizations = make_collection(
        find_one=AsyncMock(return_value=None),
        insert_one=AsyncMock(),
    )
    users = make_collection(
        find_one=AsyncMock(return_value=None),
        insert_one=AsyncMock(),
    )
    memberships = make_collection(insert_one=AsyncMock())

    database = FakeDatabase(
        {
            "organizations": organizations,
            "users": users,
            "organization_members": memberships,
        }
    )

    monkeypatch.setattr(
        organizations_service,
        "get_database",
        lambda: database,
    )

    result = await organizations_service.create_organization_with_owner(
        organization_name="Acme Test Organization",
        owner_email="owner@acme.test",
        owner_full_name="Acme Owner",
        password="KmsTest!2026",
    )

    assert result["organization"]["name"] == "Acme Test Organization"
    assert result["owner"]["role"] == OrgRole.OWNER.value
    users.insert_one.assert_awaited_once()
    memberships.insert_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_onboarding_user_creates_organization_without_duplicate_user(
    monkeypatch,
):
    organizations = make_collection(
        find_one=AsyncMock(return_value=None),
        insert_one=AsyncMock(),
    )
    users = make_collection(
        find_one=AsyncMock(
            return_value={
                "_id": "user-owner",
                "email": "owner@acme.test",
                "full_name": "Acme Owner",
                "status": "active",
                "parent_organization_id": None,
            }
        ),
        insert_one=AsyncMock(),
        update_one=AsyncMock(
            return_value=MagicMock(modified_count=1),
        ),
    )
    memberships = make_collection(
        find_one=AsyncMock(return_value=None),
        insert_one=AsyncMock(),
    )

    database = FakeDatabase(
        {
            "organizations": organizations,
            "users": users,
            "organization_members": memberships,
        }
    )

    monkeypatch.setattr(
        organizations_service,
        "get_database",
        lambda: database,
    )

    result = await organizations_service.create_organization_for_onboarding_user(
        user_id="user-owner",
        organization_name="Acme Test Organization",
    )

    assert result["owner"]["id"] == "user-owner"
    assert result["organization"]["owner_user_id"] == "user-owner"
    users.insert_one.assert_not_awaited()
    users.update_one.assert_awaited_once()
    memberships.insert_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_register_user_awaits_transaction(monkeypatch):
    organizations = make_collection(
        find_one=AsyncMock(
            return_value={
                "_id": "org-acme",
                "name": "Acme Test Organization",
                "status": "active",
            }
        )
    )
    users = make_collection(insert_one=AsyncMock())
    memberships = make_collection(insert_one=AsyncMock())

    database = FakeDatabase(
        {
            "organizations": organizations,
            "users": users,
            "organization_members": memberships,
        }
    )

    monkeypatch.setattr(users_service, "get_database", lambda: database)

    result = await users_service.register_user(
        UserRegistrationRequest(
            email="member@acme.test",
            full_name="Acme Member",
            password="KmsTest!2026",
            parent_organization_name="Acme Test Organization",
        ),
        organization_id="org-acme",
    )

    assert result["user"]["parent_organization_id"] == "org-acme"
    users.insert_one.assert_awaited_once()
    memberships.insert_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_transfer_user_organization_awaits_transaction(monkeypatch):
    user = {
        "_id": "user-1",
        "status": "active",
        "parent_organization_id": "org-old",
    }
    destination_org = {
        "_id": "org-new",
        "status": "active",
        "owner_user_id": "owner-new",
    }
    source_org = {
        "_id": "org-old",
        "status": "active",
        "owner_user_id": "owner-old",
    }
    current_membership = {
        "_id": "membership-old",
        "user_id": "user-1",
        "organization_id": "org-old",
        "role": "member",
        "status": "active",
    }

    users = make_collection(
        find_one=AsyncMock(return_value=user),
        update_one=AsyncMock(
            return_value=MagicMock(modified_count=1),
        ),
    )

    def find_organization(query, *args, **kwargs):
        if query.get("_id") == "org-new":
            return destination_org
        if query.get("_id") == "org-old":
            return source_org
        return None

    organizations = make_collection(
        find_one=AsyncMock(side_effect=find_organization),
    )

    memberships = make_collection(
        find_one=AsyncMock(
            side_effect=[current_membership, None],
        ),
        update_one=AsyncMock(
            return_value=MagicMock(modified_count=1),
        ),
        insert_one=AsyncMock(),
    )

    database = FakeDatabase(
        {
            "organizations": organizations,
            "users": users,
            "organization_members": memberships,
        }
    )

    monkeypatch.setattr(member_repo, "get_database", lambda: database)

    result = await member_repo.transfer_user_organization(
        user_id="user-1",
        new_organization_id="org-new",
        new_role=OrgRole.MEMBER,
    )

    assert result["old_organization_id"] == "org-old"
    assert result["new_organization_id"] == "org-new"
    assert result["membership"]["id"] == memberships.insert_one.call_args.args[0]["_id"]
    users.update_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_change_member_role_uses_authenticated_user_id(monkeypatch):
    update_role = AsyncMock(
        return_value={"id": "membership-1", "role": "admin"},
    )

    monkeypatch.setattr(
        memberships_endpoint,
        "update_membership_role",
        update_role,
    )

    result = await memberships_endpoint.change_member_role(
        organization_id="org-1",
        user_id="user-2",
        request=memberships_endpoint.MembershipRoleUpdateRequest(
            role=OrgRole.ADMIN,
        ),
        current_user={"id": "owner-1", "role": "owner"},
    )

    assert result["role"] == "admin"
    update_role.assert_awaited_once()
    assert update_role.call_args.kwargs["acting_user_id"] == "owner-1"
    assert "acting_user_role" not in update_role.call_args.kwargs
