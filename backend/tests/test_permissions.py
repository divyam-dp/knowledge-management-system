import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.core import permissions
from app.schemas.organizations import OrgRole, MembershipStatus

from types import SimpleNamespace

def make_membership(
    role=OrgRole.MEMBER.value,
    status=MembershipStatus.ACTIVE.value,
):
    return {
        "role": role,
        "status": status,
    }

def make_user(
    user_id="user-1",
    organization_id="org-1",
):
    return {
        "id": user_id,
        "organization_id": organization_id,
    }

def make_document(
    document_id="doc-1",
    organization_id="org-1",
    owner_id="owner-1",
):
    return {
        "_id": document_id,
        "organization_id": organization_id,
        "owner_id": owner_id,
    }
    
@pytest.mark.asyncio
async def test_acl_lookup_uses_correct_resource_and_user(monkeypatch):
    membership_mock = AsyncMock(
        return_value=make_membership(OrgRole.MEMBER.value)
    )

    acl_mock = AsyncMock(
        return_value={"permission": "viewer"}
    )

    monkeypatch.setattr(
        permissions, "get_membership", membership_mock
    )
    monkeypatch.setattr(
        permissions, "get_resource_permission", acl_mock
    )

    result = await permissions.get_document_access_level(
        make_user("user-1"),
        make_document("doc-1", owner_id="owner-2"),
    )

    assert result == "viewer"

    acl_mock.assert_awaited_once_with(
        resource_id="doc-1",
        organization_id="org-1",
        user_id="user-1",
        recipient_organization_id="org-1",
    )