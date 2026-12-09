from datetime import datetime, timezone
from uuid import uuid4
from pymongo import ASCENDING

from app.db.mongodb import get_database
from app.schemas.users import UserCreateInternal, UserStatus


COLLECTION_NAME = "users"


async def initialize_user_indexes() -> None:
    # Initialize indexes for user records.
    collection = get_database()[COLLECTION_NAME]

    # Each email must belong to exactly one user.
    await collection.create_index(
        [("email", ASCENDING)],
        unique=True,
        name="unique_user_email",
    )

    # Supports organization-based user lookup.
    await collection.create_index(
        [("parent_organization_id", ASCENDING)],
        name="user_parent_organization",
    )

async def create_user(user_data: UserCreateInternal) -> dict:
    # Create a user with a precomputed password hash.
    # Password hashing is handled by the authentication service.
    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    user = {
        "_id": str(uuid4()),
        "email": user_data.email,
        "full_name": user_data.full_name,
        "password_hash": user_data.password_hash,
        "parent_organization_id": user_data.parent_organization_id,
        "status": UserStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    await collection.insert_one(user)

    result = user.copy()
    result["id"] = result.pop("_id")

    return result

async def get_user_by_id(user_id: str) -> dict | None:
    # Retrieve a user by ID.
    collection = get_database()[COLLECTION_NAME]

    user = await collection.find_one({"_id": user_id})

    if user is None:
        return None

    user["id"] = user.pop("_id")

    return user

async def get_user_by_email(email: str) -> dict | None:
    # Retrieve a user by normalized email.
    collection = get_database()[COLLECTION_NAME]

    normalized_email = email.strip().lower()

    user = await collection.find_one({
        "email": normalized_email,
    })

    if user is None:
        return None

    user["id"] = user.pop("_id")

    return user

async def update_user_status(
    user_id: str,
    status: UserStatus,
) -> dict | None:
    # Update a user's account status.
    collection = get_database()[COLLECTION_NAME]

    result = await collection.update_one(
        {"_id": user_id},
        {
            "$set": {
                "status": status.value,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )

    if result.matched_count == 0:
        return None

    return await get_user_by_id(user_id)