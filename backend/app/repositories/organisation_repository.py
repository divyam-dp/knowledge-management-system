from datetime import datetime, timezone
from uuid import uuid4
from pymongo import ASCENDING

from app.db.mongodb import get_database
from app.schemas.organisations import OrgStatus

COLLECTION_NAME = "organizations"

async def initialize_organization_indexes() -> None:
    # Initialize indexes for organization records
    collection = get_database()[COLLECTION_NAME]

    await collection.create_index(
        [("owner_user_id", ASCENDING)],
        name="organization_owner",
    )

    await collection.create_index(
        [("status", ASCENDING)],
        name="organization_status",
    )

async def create_organization(
    name: str,
    owner_user_id: str,
) -> dict:
    # Create an organization record.
    # The caller must ensure the owner user exists.
    # Organization creation and owner membership creation
    # must eventually be coordinated by a service layer.

    collection = get_database()[COLLECTION_NAME]

    now = datetime.now(timezone.utc)

    organization = {
        "_id": str(uuid4()),
        "name": name.strip(),
        "owner_user_id": owner_user_id,
        "status": OrgStatus.ACTIVE.value,
        "created_at": now,
        "updated_at": now,
    }

    if not organization["name"]:
        raise ValueError("Organization name cannot be empty")

    await collection.insert_one(organization)

    result = organization.copy()
    result["id"] = result.pop("_id")

    return result


async def get_organization_by_id(
    organization_id: str,
) -> dict | None:
    # Retrieve an organization by ID.
    collection = get_database()[COLLECTION_NAME]

    organization = await collection.find_one({
        "_id": organization_id,
    })

    if organization is None:
        return None

    organization["id"] = organization.pop("_id")

    return organization

async def update_organization_status(
    organization_id: str,
    status: OrgStatus,
) -> dict | None:
    # Update organization status.
    collection = get_database()[COLLECTION_NAME]

    result = await collection.update_one(
        {"_id": organization_id},
        {
            "$set": {
                "status": status.value,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )

    if result.matched_count == 0:
        return None

    return await get_organization_by_id(organization_id)