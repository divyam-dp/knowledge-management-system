
from datetime import datetime, timezone
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.db.mongodb import get_database
from app.schemas.users import UserCreateInternal, UserStatus
from app.schemas.organisations import OrgRole, OrgStatus, MembershipStatus


USERS_COLLECTION = "users"
ORGANIZATIONS_COLLECTION = "organizations"
MEMBERS_COLLECTION = "organization_members"


async def create_organization_with_owner(
    organization_name: str,
    owner_email: str,
    owner_full_name: str,
    password_hash: str,
    employee_id: str | None = None,
) -> dict:
    """
    Create an organization and its initial Owner user.

    Creates:
    1. Organization
    2. Owner user
    3. Owner membership
    """

    db = get_database()

    organizations = db[ORGANIZATIONS_COLLECTION]
    users = db[USERS_COLLECTION]
    memberships = db[MEMBERS_COLLECTION]

    organization_id = str(uuid4())
    user_id = str(uuid4())
    now = datetime.now(timezone.utc)

    organization_name = organization_name.strip()

    if not organization_name:
        raise ValueError("Organization name cannot be empty.")

    # Validate and normalize user details.
    user_data = UserCreateInternal(
        email=owner_email,
        full_name=owner_full_name,
        password_hash=password_hash,
        parent_organization_id=organization_id,
    )

    organization = {
        "_id": organization_id,
        "name": organization_name,
        "owner_user_id": user_id,
        "status": OrgStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    user = {
        "_id": user_id,
        "email": user_data.email,
        "full_name": user_data.full_name,
        "password_hash": user_data.password_hash,
        "parent_organization_id": organization_id,
        "status": UserStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    membership = {
        "_id": str(uuid4()),
        "user_id": user_id,
        "organization_id": organization_id,
        "employee_id": employee_id,
        "role": OrgRole.OWNER.value,
        "status": MembershipStatus.ACTIVE.value,
        "joined_at": now,
        "left_at": None,
        "created_at": now,
        "updated_at": now,
    }

    client = db.client

    try:
        async with await client.start_session() as session:
            async with session.start_transaction():

                await organizations.insert_one(
                    organization,
                    session=session,
                )

                await users.insert_one(
                    user,
                    session=session,
                )

                await memberships.insert_one(
                    membership,
                    session=session,
                )

    except DuplicateKeyError as exc:
        raise ValueError(
            "An organization owner with this email may already exist."
        ) from exc

    return {
        "organization": {
            "id": organization_id,
            "name": organization_name,
            "owner_user_id": user_id,
            "status": OrgStatus.ACTIVE.value,
        },
        "owner": {
            "id": user_id,
            "email": user_data.email,
            "full_name": user_data.full_name,
            "role": OrgRole.OWNER.value,
        },
        "membership": {
            "id": membership["_id"],
            "employee_id": employee_id,
            "status": MembershipStatus.ACTIVE.value,
        },
    }


async def transfer_employee(
    user_id: str,
    new_organization_id: str,
    new_role: OrgRole,
    employee_id: str | None = None,
) -> dict:
    """Transfer an employee to another organization."""

    from app.repositories.organisation_member_repository import (
        transfer_user_organization,
    )

    return await transfer_user_organization(
        user_id=user_id,
        new_organization_id=new_organization_id,
        new_role=new_role,
        new_employee_id=employee_id,
    )
