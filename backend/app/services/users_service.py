
from datetime import datetime, timezone
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.db.mongodb import get_database
from app.schemas.organizations import OrgRole, MembershipStatus, OrgStatus
from app.schemas.users import (
    UserRegistrationRequest,
    UserSignupRequest,
    UserStatus,
)
from app.core.security import hash_password
from app.services.domain_membership_service import (
    auto_assign_membership_by_verified_domain,
)

USERS_COLLECTION = "users"
ORGANIZATIONS_COLLECTION = "organizations"
MEMBERS_COLLECTION = "organization_members"

async def signup_user(user_data: UserSignupRequest) -> dict:
    db = get_database()

    users_collection = db[USERS_COLLECTION]

    existing_user = await users_collection.find_one(
        {"email": user_data.email}
    )

    if existing_user is not None:
        raise ValueError("Email already registered.")

    user_id = str(uuid4())
    now = datetime.now(timezone.utc)

    user = {
        "_id": user_id,
        "email": user_data.email,
        "full_name": user_data.full_name,
        "password_hash": hash_password(user_data.password),
        "parent_organization_id": None,
        "status": UserStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    try:
        await users_collection.insert_one(user)
    except DuplicateKeyError as exc:
        raise ValueError("Email already registered.") from exc

    auto_assignment = await auto_assign_membership_by_verified_domain(user)

    response_user = {
        "id": user_id,
        "email": user["email"],
        "full_name": user["full_name"],
        "parent_organization_id": None,
        "status": user["status"],
        "created_at": now,
        "updated_at": now,
    }

    if auto_assignment is not None:
        assigned_user = auto_assignment["user"]
        assigned_membership = auto_assignment["membership"]

        response_user["parent_organization_id"] = assigned_user.get(
            "parent_organization_id"
        )
        response_user["updated_at"] = assigned_user.get(
            "updated_at",
            response_user["updated_at"],
        )

        return {
            "user": response_user,
            "membership": {
                "id": str(assigned_membership["_id"]),
                "user_id": user_id,
                "organization_id": assigned_membership["organization_id"],
                "employee_id": assigned_membership.get("employee_id"),
                "role": assigned_membership["role"],
                "status": assigned_membership["status"],
                "joined_at": assigned_membership.get("joined_at"),
                "created_at": assigned_membership.get("created_at"),
                "updated_at": assigned_membership.get("updated_at"),
            },
        }

    return {
        "user": response_user
    }

async def register_user(
    user_data: UserRegistrationRequest,
    *,
    organization_id: str,
) -> dict:
    db = get_database()

    users_collection = db[USERS_COLLECTION]
    organizations_collection = db[ORGANIZATIONS_COLLECTION]
    memberships_collection = db[MEMBERS_COLLECTION]

    organization_name = user_data.parent_organization_name.strip()

    # Resolve the organization from the authenticated caller's organization ID.
    # Never allow a request body to choose a different organization by name.
    organization = await organizations_collection.find_one(
        {
            "_id": organization_id,
            "status": OrgStatus.ACTIVE.value,
        }
    )

    if organization is None:
        raise ValueError("Organization not found or inactive.")

    if organization.get("name", "").strip().casefold() != organization_name.casefold():
        raise ValueError("Organization name does not match the authenticated organization.")

    organization_id = organization["_id"]

    user_id = str(uuid4())
    membership_id = str(uuid4())
    now = datetime.now(timezone.utc)

    hashed_password = hash_password(user_data.password)

    user = {
        "_id": user_id,
        "email": user_data.email,
        "full_name": user_data.full_name,
        "password_hash": hashed_password,
        "parent_organization_id": organization_id,
        "status": UserStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    membership = {
        "_id": membership_id,
        "user_id": user_id,
        "organization_id": organization_id,
        "employee_id": user_data.employee_id,
        "role": OrgRole.MEMBER.value,
        "status": MembershipStatus.ACTIVE.value,
        "joined_at": now,
        "left_at": None,
        "created_at": now,
        "updated_at": now,
    }

    try:
        async with db.client.start_session() as session:
            async with await session.start_transaction():

                await users_collection.insert_one(user, session=session)

                await memberships_collection.insert_one(
                    membership,
                    session=session,
                )

    except DuplicateKeyError as exc:
        details = exc.details or {}
        key_pattern = details.get("keyPattern", {})
        key_value = details.get("keyValue", {})

        if "email" in key_pattern or "email" in key_value:
            raise ValueError("Email already registered.") from exc

        if "employee_id" in key_pattern or "employee_id" in key_value:
            raise ValueError(
                "Employee ID already exists in this organization."
            ) from exc

        raise ValueError(
            "Duplicate user or membership record."
        ) from exc

    return {
        "user": {
            "id": user_id,
            "email": user["email"],
            "full_name": user["full_name"],
            "parent_organization_id": organization_id,
            "status": user["status"],
            "created_at": now,
            "updated_at": now,
        },
        "membership": {
            "id": membership_id,
            "user_id": user_id,
            "organization_id": organization_id,
            "employee_id": user_data.employee_id,
            "role": membership["role"],
            "status": membership["status"],
            "created_at": now,
            "updated_at": now,
        },
    }
