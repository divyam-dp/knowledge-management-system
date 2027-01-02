import re
from datetime import datetime, timezone
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.db.mongodb import get_database
from app.schemas.users import UserCreateInternal, UserStatus
from app.schemas.organizations import OrgRole, OrgStatus, MembershipStatus
from app.core.security import hash_password, verify_password

USERS_COLLECTION = "users"
ORGANIZATIONS_COLLECTION = "organizations"
MEMBERS_COLLECTION = "organization_members"

async def create_organization_with_owner(
    organization_name: str,
    owner_email: str,
    owner_full_name: str,
    password: str,
    employee_id: str | None = None,
) -> dict:
    """
    Create an organization, its owner user, and owner membership.
    """

    db = get_database()

    organizations = db[ORGANIZATIONS_COLLECTION]
    users = db[USERS_COLLECTION]
    memberships = db[MEMBERS_COLLECTION]

    organization_id = str(uuid4())
    now = datetime.now(timezone.utc)

    organization_name = organization_name.strip()
    normalized_email = owner_email.strip().lower()

    if not organization_name:
        raise ValueError("Organization name cannot be empty.")

    duplicate_organization = await organizations.find_one(
        {
            "name": {
                "$regex": f"^{re.escape(organization_name)}$",
                "$options": "i",
            }
        }
    )

    if duplicate_organization is not None:
        raise ValueError(
            "An organization with this name already exists."
        )

    existing_user = await users.find_one({"email": normalized_email})

    if existing_user is not None:
        if not verify_password(
            password,
            existing_user.get("password_hash", ""),
        ):
            raise ValueError("Invalid email or password.")

        if existing_user.get("parent_organization_id"):
            raise ValueError(
                "User already belongs to an organization."
            )

        user_id = existing_user["_id"]
        user_document = None
        full_name = existing_user["full_name"]

    else:
        user_id = str(uuid4())
        hashed_password = hash_password(password)

        # Validate owner details.
        user_data = UserCreateInternal(
            email=normalized_email,
            full_name=owner_full_name,
            password_hash=hashed_password,
            parent_organization_id=organization_id,
        )

        full_name = user_data.full_name
        user_document = {
            "_id": user_id,
            "email": user_data.email,
            "full_name": user_data.full_name,
            "password_hash": user_data.password_hash,
            "parent_organization_id": organization_id,
            "status": UserStatus.ACTIVE.value,
            "created_at": now,
            "updated_at": now,
        }

    organization = {
        "_id": organization_id,
        "name": organization_name,
        "owner_user_id": user_id,
        "status": OrgStatus.ACTIVE.value,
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
        async with client.start_session() as session:
            async with await session.start_transaction():

                await organizations.insert_one(
                    organization,
                    session=session,
                )

                if user_document is not None:
                    await users.insert_one(
                        user_document,
                        session=session,
                    )
                else:
                    user_update_result = await users.update_one(
                        {
                            "_id": user_id,
                            "parent_organization_id": None,
                        },
                        {
                            "$set": {
                                "parent_organization_id": organization_id,
                                "updated_at": now,
                            }
                        },
                        session=session,
                    )

                    if user_update_result.modified_count != 1:
                        raise ValueError(
                            "User already belongs to an organization."
                        )

                await memberships.insert_one(
                    membership,
                    session=session,
                )

    except DuplicateKeyError as exc:
        details = exc.details or {}
        key_pattern = details.get("keyPattern", {})
        key_value = details.get("keyValue", {})

        if "email" in key_pattern or "email" in key_value:
            raise ValueError("Email already registered.") from exc

        if "user_id" in key_pattern or "user_id" in key_value:
            raise ValueError(
                "User already has an active organization membership."
            ) from exc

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
            "email": normalized_email,
            "full_name": full_name,
            "role": OrgRole.OWNER.value,
        },
        "membership": {
            "id": membership["_id"],
            "employee_id": employee_id,
            "status": MembershipStatus.ACTIVE.value,
        },
    }

async def create_organization_for_onboarding_user(
    user_id: str,
    organization_name: str,
    employee_id: str | None = None,
) -> dict:
    """
    Create an organization for an already-authenticated onboarding user.

    The existing user account is promoted to OWNER instead of creating a
    duplicate user record.
    """

    db = get_database()

    organizations = db[ORGANIZATIONS_COLLECTION]
    users = db[USERS_COLLECTION]
    memberships = db[MEMBERS_COLLECTION]

    organization_name = organization_name.strip()

    if not organization_name:
        raise ValueError("Organization name cannot be empty.")

    duplicate_organization = await organizations.find_one(
        {
            "name": {
                "$regex": f"^{re.escape(organization_name)}$",
                "$options": "i",
            }
        }
    )

    if duplicate_organization is not None:
        raise ValueError(
            "An organization with this name already exists."
        )

    user = await users.find_one({"_id": user_id})

    if user is None:
        raise ValueError("User does not exist.")

    if user.get("status") != UserStatus.ACTIVE.value:
        raise ValueError(
            "Inactive or suspended users cannot create an organization."
        )

    if user.get("parent_organization_id"):
        raise ValueError(
            "User already belongs to an organization."
        )

    existing_active = await memberships.find_one(
        {
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if existing_active is not None:
        raise ValueError(
            "User already has an active organization membership."
        )

    organization_id = str(uuid4())
    now = datetime.now(timezone.utc)

    organization = {
        "_id": organization_id,
        "name": organization_name,
        "owner_user_id": user_id,
        "status": OrgStatus.ACTIVE.value,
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
        async with client.start_session() as session:
            async with await session.start_transaction():

                await organizations.insert_one(
                    organization,
                    session=session,
                )

                user_update_result = await users.update_one(
                    {
                        "_id": user_id,
                        "parent_organization_id": None,
                        "status": UserStatus.ACTIVE.value,
                    },
                    {
                        "$set": {
                            "parent_organization_id": organization_id,
                            "updated_at": now,
                        }
                    },
                    session=session,
                )

                if user_update_result.modified_count != 1:
                    raise ValueError(
                        "User already belongs to an organization."
                    )

                await memberships.insert_one(
                    membership,
                    session=session,
                )

    except DuplicateKeyError as exc:
        details = exc.details or {}
        key_pattern = details.get("keyPattern", {})
        key_value = details.get("keyValue", {})

        if "user_id" in key_pattern or "user_id" in key_value:
            raise ValueError(
                "User already has an active organization membership."
            ) from exc

        raise ValueError(
            "An organization with this name may already exist."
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
            "email": user["email"],
            "full_name": user["full_name"],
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

    from app.repositories.organizations_member_repository import (
        transfer_user_organization,
    )

    return await transfer_user_organization(
        user_id=user_id,
        new_organization_id=new_organization_id,
        new_role=new_role,
        new_employee_id=employee_id,
    )
