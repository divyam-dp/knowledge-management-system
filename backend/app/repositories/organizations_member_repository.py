import re
from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ASCENDING
from pymongo.errors import DuplicateKeyError

from app.db.mongodb import get_database
from app.repositories.pagination import build_page
from app.schemas.organizations import OrgRole, MembershipStatus

COLLECTION_NAME = "organization_members"
USERS_COLLECTION = "users"
organizations_COLLECTION = "organizations"
MAX_MEMBERSHIP_SEARCH_USERS = 1000

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)

def _serialize_membership(membership: dict | None) -> dict | None:
    if membership is None:
        return None

    result = membership.copy()
    result["id"] = str(result.pop("_id"))
    return result

async def initialize_organization_member_indexes():
    """Initialize organization membership indexes."""

    collection = get_database()[COLLECTION_NAME]

    await collection.create_index(
        [("user_id", ASCENDING)],
        unique=True,
        partialFilterExpression={
            "status": MembershipStatus.ACTIVE.value
        },
        name="unique_active_user_membership",
    )

    await collection.create_index(
        [("organization_id", ASCENDING), ("user_id", ASCENDING)],
        unique=True,
        name="unique_organization_user_membership",
    )

    await collection.create_index(
        [("organization_id", ASCENDING), ("status", ASCENDING)],
        name="organization_membership_status",
    )

    await collection.create_index(
        [("user_id", ASCENDING), ("joined_at", ASCENDING)],
        name="user_membership_history",
    )
    # Employee IDs must be unique within an organization.
    # Ignore records where employee_id is not provided.
    await collection.create_index(
        [
            ("organization_id", ASCENDING),
            ("employee_id", ASCENDING),
        ],
        unique=True,
        partialFilterExpression={
            "employee_id": {"$type": "string"}
        },
        name="unique_organization_employee_id",
    )

async def create_membership(
    user_id: str,
    organization_id: str,
    role: OrgRole,
    employee_id: str | None = None,
) -> dict:
    """
    Create a membership for a user in their current parent organization.

    Historical memberships must be reactivated through the transfer workflow.
    """

    db = get_database()

    users = db[USERS_COLLECTION]
    organizations = db[organizations_COLLECTION]
    memberships = db[COLLECTION_NAME]

    user = await users.find_one({"_id": user_id})

    if not user:
        raise ValueError("User does not exist.")

    organization = await organizations.find_one(
        {"_id": organization_id}
    )

    if not organization:
        raise ValueError("organization does not exist.")

    if organization.get("status") != "active":
        raise ValueError("Cannot create membership in an inactive organization.")

    if user.get("parent_organization_id") != organization_id:
        raise ValueError(
            "Membership organization must match the user's parent organization."
        )

    owner_user_id = organization.get("owner_user_id")

    if role == OrgRole.OWNER:
        if owner_user_id != user_id:
            raise ValueError(
                "Only the designated organization owner can have the Owner role."
            )

    elif owner_user_id == user_id:
        raise ValueError(
            "The designated organization owner must have the Owner role."
        )

    existing_active = await memberships.find_one(
        {
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if existing_active:
        raise ValueError(
            "User already has an active organization membership."
        )

    existing_membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": user_id,
        }
    )

    if existing_membership:
        raise ValueError(
            "Historical membership already exists. "
            "Use the organization transfer workflow to reactivate it."
        )

    now = _utc_now()

    membership = {
        "_id": str(uuid4()),
        "user_id": user_id,
        "organization_id": organization_id,
        "employee_id": employee_id,
        "role": role.value,
        "status": MembershipStatus.ACTIVE.value,
        "joined_at": now,
        "left_at": None,
        "created_at": now,
        "updated_at": now,
    }

    try:
        await memberships.insert_one(membership)
    except DuplicateKeyError as exc:
        raise ValueError(
            "Membership already exists or user already has an active membership."
        ) from exc

    return _serialize_membership(membership)

async def reactivate_membership(
    user_id: str,
    organization_id: str,
    role: OrgRole,
    employee_id: str | None = None,
) -> dict:
    """Reactivate an existing historical membership after explicit approval."""

    db = get_database()

    users = db[USERS_COLLECTION]
    organizations = db[organizations_COLLECTION]
    memberships = db[COLLECTION_NAME]

    user = await users.find_one({"_id": user_id})

    if not user:
        raise ValueError("User does not exist.")

    organization = await organizations.find_one(
        {"_id": organization_id}
    )

    if not organization:
        raise ValueError("organization does not exist.")

    if organization.get("status") != "active":
        raise ValueError("Cannot reactivate membership in an inactive organization.")

    if user.get("parent_organization_id") != organization_id:
        raise ValueError(
            "Membership organization must match the user's parent organization."
        )

    owner_user_id = organization.get("owner_user_id")

    if role == OrgRole.OWNER:
        if owner_user_id != user_id:
            raise ValueError(
                "Only the designated organization owner can have the Owner role."
            )

    elif owner_user_id == user_id:
        raise ValueError(
            "The designated organization owner must have the Owner role."
        )

    existing_active = await memberships.find_one(
        {
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if existing_active:
        raise ValueError(
            "User already has an active organization membership."
        )

    existing_membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": user_id,
        }
    )

    if existing_membership is None:
        raise ValueError("Historical membership not found.")

    now = _utc_now()

    membership = await memberships.find_one_and_update(
        {
            "_id": existing_membership["_id"],
            "organization_id": organization_id,
            "user_id": user_id,
            "status": {"$ne": MembershipStatus.ACTIVE.value},
        },
        {
            "$set": {
                "employee_id": (
                    employee_id
                    if employee_id is not None
                    else existing_membership.get("employee_id")
                ),
                "role": role.value,
                "status": MembershipStatus.ACTIVE.value,
                "joined_at": now,
                "left_at": None,
                "updated_at": now,
            }
        },
        return_document=True,
    )

    if membership is None:
        raise ValueError("Membership could not be reactivated.")

    return _serialize_membership(membership)


async def get_membership(
    organization_id: str,
    user_id: str,
    active_only: bool = False,
) -> dict | None:
    """Retrieve a user's membership in a specific organization.

    Args:
        organization_id: Organization identifier.
        user_id: User identifier.
        active_only: If True, return only active memberships.
    """

    collection = get_database()[COLLECTION_NAME]

    query = {
        "organization_id": organization_id,
        "user_id": user_id,
    }

    if active_only:
        query["status"] = MembershipStatus.ACTIVE.value

    membership = await collection.find_one(query)

    return _serialize_membership(membership)

async def get_active_membership_by_user(user_id: str) -> dict | None:
    """Retrieve the user's current active organization membership."""

    collection = get_database()[COLLECTION_NAME]

    membership = await collection.find_one(
        {
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    return _serialize_membership(membership)

async def get_memberships_by_organization(
    organization_id: str,
    status: MembershipStatus | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Retrieve organization memberships enriched with active user profiles."""
    if not 1 <= limit <= 200:
        raise ValueError("Limit must be between 1 and 200.")
    if offset < 0:
        raise ValueError("Offset cannot be negative.")

    db = get_database()

    memberships_collection = db[COLLECTION_NAME]
    users_collection = db[USERS_COLLECTION]

    query = {"organization_id": organization_id}

    if status is not None:
        query["status"] = status.value

    search_term = (search or "").strip()
    if search_term:
        escaped_search = re.escape(search_term)
        matching_users = await users_collection.find(
            {
                "status": "active",
                "$or": [
                    {"email": {"$regex": escaped_search, "$options": "i"}},
                    {
                        "full_name": {
                            "$regex": escaped_search,
                            "$options": "i",
                        }
                    },
                ],
            },
            {"_id": 1},
        ).limit(MAX_MEMBERSHIP_SEARCH_USERS + 1).to_list(
            length=MAX_MEMBERSHIP_SEARCH_USERS + 1
        )
        if len(matching_users) > MAX_MEMBERSHIP_SEARCH_USERS:
            raise ValueError(
                "Search matches more than 1000 active users; "
                "narrow the search."
            )
        matching_user_ids = [user["_id"] for user in matching_users]
        if not matching_user_ids:
            return build_page([], limit=limit, offset=offset)
        query["user_id"] = {"$in": matching_user_ids}

    cursor = (
        memberships_collection.find(query)
        .sort("created_at", ASCENDING)
        .skip(offset)
        .limit(limit + 1)
    )
    memberships = await cursor.to_list(length=limit + 1)

    if not memberships:
        return build_page([], limit=limit, offset=offset)

    has_more = len(memberships) > limit
    memberships = memberships[:limit]
    user_ids = [membership["user_id"] for membership in memberships]

    user_query = {
        "_id": {"$in": user_ids},
        "status": "active",
    }

    users_cursor = users_collection.find(
        user_query,
        {"_id": 1, "email": 1, "full_name": 1},
    ).limit(len(user_ids))
    users = await users_cursor.to_list(length=len(user_ids))

    users_by_id = {
        user["_id"]: user
        for user in users
    }

    result = []

    for membership in memberships:
        user = users_by_id.get(membership["user_id"])

        if not user:
            continue

        enriched_membership = _serialize_membership(membership)

        enriched_membership["email"] = user.get("email")
        enriched_membership["full_name"] = user.get("full_name")

        result.append(enriched_membership)

    return build_page(
        result,
        limit=limit,
        offset=offset,
        has_more=has_more,
    )

async def get_user_membership_history(user_id: str) -> list[dict]:
    """Retrieve all current and historical memberships for a user."""

    collection = get_database()[COLLECTION_NAME]

    cursor = collection.find(
        {"user_id": user_id}
    ).sort("joined_at", ASCENDING)

    memberships = await cursor.to_list(length=None)

    return [
        _serialize_membership(membership)
        for membership in memberships
    ]

async def update_membership_role(
    organization_id: str,
    user_id: str,
    new_role: OrgRole,
    acting_user_id: str,
) -> dict | None:
    # Update an active membership's role with hierarchy enforcement.
    # Organization ownership cannot be changed through this function.
    db = get_database()
    memberships = db[COLLECTION_NAME]
    organizations = db[organizations_COLLECTION]

    if new_role == OrgRole.OWNER:
        raise ValueError(
            "Ownership cannot be assigned through membership role updates."
        )

    if acting_user_id == user_id:
        raise ValueError("You cannot change your own role.")

    organization = await organizations.find_one(
        {"_id": organization_id}
    )

    if not organization:
        raise ValueError("Organization does not exist.")

    # Verify the acting user's active membership and actual role.
    acting_membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": acting_user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if not acting_membership:
        raise ValueError("Active acting membership not found.")

    acting_role = acting_membership.get("role")

    if acting_role not in {
        OrgRole.OWNER.value,
        OrgRole.ADMIN.value,
    }:
        raise ValueError("You are not authorized to change member roles.")

    # Retrieve the target's active membership.
    target_membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if not target_membership:
        return None

    if organization.get("owner_user_id") == user_id:
        raise ValueError("The organization owner cannot be demoted.")

    target_role = target_membership.get("role")

    if acting_role == OrgRole.ADMIN.value:
        if target_role == OrgRole.ADMIN.value:
            raise ValueError("Admins cannot modify another Admin's role.")

        if new_role == OrgRole.ADMIN:
            raise ValueError("Admins cannot assign the Admin role.")

        allowed_target_roles = [
            OrgRole.MEMBER.value,
            OrgRole.VIEWER.value,
        ]
    else:
        allowed_target_roles = [
            OrgRole.MEMBER.value,
            OrgRole.VIEWER.value,
            OrgRole.ADMIN.value,
        ]

    # Recheck the target role during the update to prevent race conditions.
    membership = await memberships.find_one_and_update(
        {
            "organization_id": organization_id,
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
            "role": {"$in": allowed_target_roles},
        },
        {
            "$set": {
                "role": new_role.value,
                "updated_at": _utc_now(),
            }
        },
        return_document=True,
    )

    return _serialize_membership(membership)

async def deactivate_membership(
    organization_id: str,
    user_id: str,
    acting_user_id: str,
) -> dict | None:
    """Deactivate an active membership and clear the user's org assignment."""

    db = get_database()

    organizations = db[organizations_COLLECTION]
    memberships = db[COLLECTION_NAME]
    users = db[USERS_COLLECTION]

    organization = await organizations.find_one(
        {"_id": organization_id}
    )

    if not organization:
        raise ValueError("organization does not exist.")

    if organization.get("owner_user_id") == user_id:
        raise ValueError("The organization owner cannot be removed.")

    if acting_user_id == user_id:
        raise ValueError("You cannot revoke your own membership.")

    membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if not membership:
        return None

    acting_membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": acting_user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if not acting_membership:
        raise ValueError("Active acting membership not found.")

    acting_role = acting_membership.get("role")
    target_role = membership.get("role")

    if acting_role not in {OrgRole.OWNER.value, OrgRole.ADMIN.value}:
        raise ValueError("You are not authorized to revoke member access.")

    if acting_role == OrgRole.ADMIN.value and target_role == OrgRole.ADMIN.value:
        raise ValueError("Admins cannot revoke another Admin's access.")

    now = _utc_now()

    updated_membership = await memberships.find_one_and_update(
        {
            "_id": membership["_id"],
            "organization_id": organization_id,
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        },
        {
            "$set": {
                "status": MembershipStatus.REMOVED.value,
                "left_at": now,
                "updated_at": now,
            }
        },
        return_document=True,
    )

    if updated_membership is None:
        return None

    await users.update_one(
        {
            "_id": user_id,
            "parent_organization_id": organization_id,
        },
        {
            "$set": {
                "parent_organization_id": None,
                "updated_at": now,
            }
        },
    )

    return _serialize_membership(updated_membership)

async def remove_membership(
    organization_id: str,
    user_id: str,
) -> dict | None:
    """
    Prevent independent removal of an active primary membership.

    Membership removal must be coordinated with the user's parent organization
    update through a transfer or employee deactivation service.
    """

    db = get_database()

    organizations = db[organizations_COLLECTION]
    memberships = db[COLLECTION_NAME]

    organization = await organizations.find_one(
        {"_id": organization_id}
    )

    if not organization:
        raise ValueError("organization does not exist.")

    if organization.get("owner_user_id") == user_id:
        raise ValueError("The organization owner cannot be removed.")

    membership = await memberships.find_one(
        {
            "organization_id": organization_id,
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if not membership:
        return None

    raise ValueError(
        "An active primary membership cannot be removed independently. "
        "Use the organization transfer or employee deactivation service."
    )

async def transfer_user_organization(
    user_id: str,
    new_organization_id: str,
    new_role: OrgRole,
    new_employee_id: str | None = None,
) -> dict:
    """
    Transfer a user from their current organization to another organization.

    The following operations happen atomically:
    1. Validate the user and both organizations.
    2. Validate the current membership and ownership.
    3. Deactivate the old membership.
    4. Create or reactivate the destination membership.
    5. Update the user's parent organization.
    """

    if new_role == OrgRole.OWNER:
        raise ValueError(
            "organization ownership cannot be assigned through employee transfer."
        )

    db = get_database()

    users = db[USERS_COLLECTION]
    organizations = db[organizations_COLLECTION]
    memberships = db[COLLECTION_NAME]

    client = db.client

    async with client.start_session() as session:
        async with await session.start_transaction():

            # 1. Validate user.
            user = await users.find_one(
                {"_id": user_id},
                session=session,
            )

            if not user:
                raise ValueError("User does not exist.")

            if user.get("status") != "active":
                raise ValueError("Inactive or suspended users cannot be transferred.")

            # 2. Validate destination organization.
            destination_org = await organizations.find_one(
                {"_id": new_organization_id},
                session=session,
            )

            if not destination_org:
                raise ValueError("Destination organization does not exist.")

            if destination_org.get("status") != "active":
                raise ValueError("Destination organization is not active.")

            if destination_org.get("owner_user_id") == user_id:
                raise ValueError(
                    "The destination organization owner must use the ownership workflow."
                )

            # 3. Retrieve current active membership.
            current_membership = await memberships.find_one(
                {
                    "user_id": user_id,
                    "status": MembershipStatus.ACTIVE.value,
                },
                session=session,
            )

            if not current_membership:
                raise ValueError("User has no active organization membership.")

            old_organization_id = current_membership["organization_id"]

            if old_organization_id == new_organization_id:
                raise ValueError(
                    "User already belongs to the destination organization."
                )

            # 4. Validate parent organization consistency.
            if user.get("parent_organization_id") != old_organization_id:
                raise ValueError(
                    "User parent organization does not match active membership."
                )

            # 5. Validate source organization.
            source_org = await organizations.find_one(
                {"_id": old_organization_id},
                session=session,
            )

            if not source_org:
                raise ValueError("Current organization does not exist.")

            if source_org.get("status") != "active":
                raise ValueError("Current organization is not active.")

            # 6. Protect authoritative ownership.
            is_designated_owner = (
                source_org.get("owner_user_id") == user_id
            )

            has_owner_role = (
                current_membership.get("role") == OrgRole.OWNER.value
            )

            if is_designated_owner or has_owner_role:
                raise ValueError(
                    "organization owners cannot be transferred through this workflow. "
                    "Transfer ownership first."
                )

            # 7. End the current membership.
            now = _utc_now()

            old_membership_result = await memberships.update_one(
                {
                    "_id": current_membership["_id"],
                    "status": MembershipStatus.ACTIVE.value,
                },
                {
                    "$set": {
                        "status": MembershipStatus.INACTIVE.value,
                        "left_at": now,
                        "updated_at": now,
                    }
                },
                session=session,
            )

            if old_membership_result.modified_count != 1:
                raise ValueError(
                    "Could not deactivate the current organization membership."
                )

            # 8. Create or reactivate destination membership.
            existing_destination_membership = await memberships.find_one(
                {
                    "organization_id": new_organization_id,
                    "user_id": user_id,
                },
                session=session,
            )

            if existing_destination_membership:
                destination_membership = await memberships.find_one_and_update(
                    {
                        "_id": existing_destination_membership["_id"],
                    },
                    {
                        "$set": {
                            "employee_id": new_employee_id,
                            "role": new_role.value,
                            "status": MembershipStatus.ACTIVE.value,
                            "joined_at": now,
                            "left_at": None,
                            "updated_at": now,
                        }
                    },
                    return_document=True,
                    session=session,
                )

            else:
                destination_membership = {
                    "_id": str(uuid4()),
                    "user_id": user_id,
                    "organization_id": new_organization_id,
                    "employee_id": new_employee_id,
                    "role": new_role.value,
                    "status": MembershipStatus.ACTIVE.value,
                    "joined_at": now,
                    "left_at": None,
                    "created_at": now,
                    "updated_at": now,
                }

                await memberships.insert_one(
                    destination_membership,
                    session=session,
                )

            # 9. Update the user's current parent organization.
            user_update_result = await users.update_one(
                {
                    "_id": user_id,
                    "parent_organization_id": old_organization_id,
                },
                {
                    "$set": {
                        "parent_organization_id": new_organization_id,
                        "updated_at": now,
                    }
                },
                session=session,
            )

            if user_update_result.modified_count != 1:
                raise ValueError(
                    "Could not update the user's parent organization."
                )

            return {
                "user_id": user_id,
                "old_organization_id": old_organization_id,
                "new_organization_id": new_organization_id,
                "membership": _serialize_membership(
                    destination_membership
                ),
                "transferred_at": now,
            }
