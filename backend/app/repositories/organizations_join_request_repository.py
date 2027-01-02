from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ASCENDING
from pymongo.errors import DuplicateKeyError

from app.db.mongodb import get_database
from app.repositories.pagination import build_page
from app.schemas.organizations import JoinRequestStatus, OrgStatus

COLLECTION_NAME = "organization_join_requests"
ORGANIZATIONS_COLLECTION = "organizations"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_join_request(
    join_request: dict | None,
) -> dict | None:
    if join_request is None:
        return None

    result = join_request.copy()
    result["id"] = str(result.pop("_id"))
    return result


async def initialize_organization_join_request_indexes() -> None:
    """Initialize organization join request indexes."""

    collection = get_database()[COLLECTION_NAME]

    await collection.create_index(
        [
            ("organization_id", ASCENDING),
            ("user_id", ASCENDING),
        ],
        unique=True,
        partialFilterExpression={
            "status": JoinRequestStatus.PENDING.value
        },
        name="unique_pending_join_request",
    )

    await collection.create_index(
        [
            ("organization_id", ASCENDING),
            ("status", ASCENDING),
            ("created_at", ASCENDING),
        ],
        name="organization_join_request_status",
    )

    await collection.create_index(
        [
            ("user_id", ASCENDING),
            ("created_at", ASCENDING),
        ],
        name="user_join_request_history",
    )


async def create_join_request(
    organization_id: str,
    user_id: str,
    message: str | None = None,
) -> dict:
    """Create a pending join request for an active organization."""

    db = get_database()

    organizations = db[ORGANIZATIONS_COLLECTION]
    collection = db[COLLECTION_NAME]

    organization = await organizations.find_one(
        {"_id": organization_id}
    )

    if organization is None:
        raise ValueError("Organization does not exist.")

    if organization.get("status") != OrgStatus.ACTIVE.value:
        raise ValueError("Organization is not active.")

    existing_request = await collection.find_one(
        {
            "organization_id": organization_id,
            "user_id": user_id,
            "status": JoinRequestStatus.PENDING.value,
        }
    )

    if existing_request is not None:
        raise ValueError(
            "A pending join request already exists for this organization."
        )

    now = _utc_now()

    join_request = {
        "_id": str(uuid4()),
        "user_id": user_id,
        "organization_id": organization_id,
        "message": message,
        "status": JoinRequestStatus.PENDING.value,
        "reviewed_by": None,
        "reviewed_at": None,
        "created_at": now,
        "updated_at": now,
    }

    try:
        await collection.insert_one(join_request)
    except DuplicateKeyError as exc:
        raise ValueError(
            "A pending join request already exists for this organization."
        ) from exc

    return _serialize_join_request(join_request)


async def get_join_request(
    organization_id: str,
    request_id: str,
) -> dict | None:
    """Retrieve a join request belonging to an organization."""

    collection = get_database()[COLLECTION_NAME]

    join_request = await collection.find_one(
        {
            "_id": request_id,
            "organization_id": organization_id,
        }
    )

    return _serialize_join_request(join_request)


async def list_join_requests_by_organization(
    organization_id: str,
    status: JoinRequestStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Retrieve join requests belonging to an organization."""
    if not 1 <= limit <= 200:
        raise ValueError("Limit must be between 1 and 200.")
    if offset < 0:
        raise ValueError("Offset cannot be negative.")

    collection = get_database()[COLLECTION_NAME]

    query = {"organization_id": organization_id}

    if status is not None:
        query["status"] = status.value

    cursor = (
        collection.find(query)
        .sort("created_at", ASCENDING)
        .skip(offset)
        .limit(limit + 1)
    )

    join_requests = await cursor.to_list(length=limit + 1)

    return build_page(
        [
            _serialize_join_request(join_request)
            for join_request in join_requests
        ],
        limit=limit,
        offset=offset,
    )


async def list_join_requests_by_user(user_id: str) -> list[dict]:
    """Retrieve a user's join-request history."""

    collection = get_database()[COLLECTION_NAME]
    cursor = collection.find({"user_id": user_id}).sort(
        "created_at",
        -1,
    )
    join_requests = await cursor.to_list(length=100)
    return [
        _serialize_join_request(join_request)
        for join_request in join_requests
    ]


async def update_join_request_status(
    organization_id: str,
    request_id: str,
    status: JoinRequestStatus,
    reviewer_id: str,
) -> dict | None:
    """Mark a pending join request as approved or rejected."""

    collection = get_database()[COLLECTION_NAME]

    now = _utc_now()

    join_request = await collection.find_one_and_update(
        {
            "_id": request_id,
            "organization_id": organization_id,
            "status": JoinRequestStatus.PENDING.value,
        },
        {
            "$set": {
                "status": status.value,
                "reviewed_by": reviewer_id,
                "reviewed_at": now,
                "updated_at": now,
            }
        },
        return_document=True,
    )

    return _serialize_join_request(join_request)
