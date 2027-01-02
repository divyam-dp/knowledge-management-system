import pytest

from app.services import domain_membership_service as service


@pytest.mark.asyncio
async def test_matching_email_domain_does_not_auto_grant_membership():
    user = {
        "_id": "user-1",
        "email": "employee@matching.example",
        "status": "active",
        "parent_organization_id": None,
    }

    result = await service.auto_assign_membership_by_verified_domain(user)

    assert result is None
