from datetime import datetime, timezone
from uuid import uuid4

from pymongo import ASCENDING, ReturnDocument

from app.db.mongodb import get_database

COLLECTION_NAME = "resource_permissions"

RESOURCE_TYPE_DOCUMENT = "document"

DOCUMENT_PERMISSIONS = {
    "admin",
    "member",
    "viewer",
}

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)

def _serialize_permission(
    permission: dict | None,
) -> dict | None:
    if permission is None:
        return None

    result = permission.copy()
    result["id"] = str(result.pop("_id"))

    return result

async def initialize_resource_permission_indexes() -> None:
    """Initialize indexes for resource-level permissions."""

    collection = get_database()[COLLECTION_NAME]

    # One permission record per user per resource.
    await collection.create_index(
        [
            ("resource_type", ASCENDING),
            ("resource_id", ASCENDING),
            ("user_id", ASCENDING),
        ],
        unique=True,
        name="unique_resource_user_permission",
    )

    # Retrieve permissions granted to a user within an organization.
    await collection.create_index(
        [
            ("organization_id", ASCENDING),
            ("user_id", ASCENDING),
        ],
        name="organization_user_permissions",
    )

    # Retrieve all permissions associated with a resource.
    await collection.create_index(
        [
            ("resource_type", ASCENDING),
            ("resource_id", ASCENDING),
        ],
        name="resource_permissions_lookup",
    )

    # Optimize permission-aware document visibility lookups.
    await collection.create_index(
        [
            ("resource_type", ASCENDING),
            ("resource_id", ASCENDING),
            ("organization_id", ASCENDING),
            ("user_id", ASCENDING),
        ],
        name="document_acl_visibility_lookup",
    )
    await collection.create_index(
        [
            ("recipient_organization_id", ASCENDING),
            ("user_id", ASCENDING),
            ("status", ASCENDING),
        ],
        name="recipient_organization_user_permissions",
    )


def _active_permission_query() -> dict:
    return {
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    }


def _recipient_organization_query(
    recipient_organization_id: str,
    source_organization_id: str,
) -> dict:
    alternatives = [
        {"recipient_organization_id": recipient_organization_id},
    ]
    if recipient_organization_id == source_organization_id:
        alternatives.append(
            {"recipient_organization_id": {"$exists": False}}
        )
    return {"$or": alternatives}

async def get_resource_permission(
    resource_id: str,
    user_id: str,
    organization_id: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
    recipient_organization_id: str | None = None,
) -> dict | None:
    """Get one user's permission for a resource."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "resource_type": resource_type,
        "resource_id": resource_id,
        "organization_id": organization_id,
        "user_id": user_id,
        **_active_permission_query(),
    }
    if recipient_organization_id:
        query.update(
            _recipient_organization_query(
                recipient_organization_id,
                organization_id,
            )
        )

    permission = await collection.find_one(query)

    return _serialize_permission(permission)

async def get_resource_permissions(
    resource_id: str,
    organization_id: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
) -> list[dict]:
    """List explicitly granted permissions for a resource within an organization."""

    if not resource_id or not organization_id:
        raise ValueError(
            "Resource ID and organization ID cannot be empty."
        )

    collection = get_database()[COLLECTION_NAME]

    cursor = collection.find(
        {
            "resource_type": resource_type,
            "resource_id": resource_id,
            "organization_id": organization_id,
            **_active_permission_query(),
        }
    )

    permissions = await cursor.to_list(length=500)

    return [
        _serialize_permission(permission)
        for permission in permissions
    ]
    
async def get_user_resource_permissions(
    user_id: str,
    organization_id: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
    *,
    include_revoked: bool = False,
) -> list[dict]:
    """List a user's resource permissions within an organization."""

    collection = get_database()[COLLECTION_NAME]

    query = {
        "user_id": user_id,
        "organization_id": organization_id,
        "resource_type": resource_type,
    }
    if not include_revoked:
        query.update(_active_permission_query())
    cursor = collection.find(query)

    permissions = await cursor.to_list(length=500)

    return [
        _serialize_permission(permission)
        for permission in permissions
    ]

async def get_user_resource_permissions_for_resources(
    resource_ids: list[str],
    user_id: str,
    organization_id: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
    recipient_organization_id: str | None = None,
) -> list[dict]:
    """List a user's permissions for a batch of resources in an organization."""

    if not isinstance(resource_ids, list):
        raise ValueError("Resource IDs must be a list.")

    if not user_id or not organization_id or not resource_type:
        raise ValueError(
            "User ID, organization ID, and resource type cannot be empty."
        )

    if any(
        not isinstance(resource_id, str) or not resource_id.strip()
        for resource_id in resource_ids
    ):
        raise ValueError("Resource IDs must contain non-empty strings.")

    unique_resource_ids = list(dict.fromkeys(resource_ids))

    if not unique_resource_ids:
        return []

    collection = get_database()[COLLECTION_NAME]

    query = {
        "resource_type": resource_type,
        "resource_id": {"$in": unique_resource_ids},
        "organization_id": organization_id,
        "user_id": user_id,
        **_active_permission_query(),
    }
    if recipient_organization_id:
        query.update(
            _recipient_organization_query(
                recipient_organization_id,
                organization_id,
            )
        )

    cursor = collection.find(query)

    permissions = await cursor.to_list(length=None)

    return [
        _serialize_permission(permission)
        for permission in permissions
    ]

async def upsert_resource_permission(
    resource_id: str,
    organization_id: str,
    user_id: str,
    permission: str,
    granted_by: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
    recipient_organization_id: str | None = None,
    recipient_email: str | None = None,
) -> dict:
    """Create or update a user's permission for a resource."""

    if permission not in DOCUMENT_PERMISSIONS:
        raise ValueError("Invalid document permission.")

    if not all(
        [resource_id, organization_id, user_id, granted_by]
    ):
        raise ValueError("Permission identifiers cannot be empty.")

    collection = get_database()[COLLECTION_NAME]
    now = _utc_now()

    result = await collection.find_one_and_update(
        {
            "resource_type": resource_type,
            "resource_id": resource_id,
            "organization_id": organization_id,
            "user_id": user_id,
        },
        {
            "$set": {
                "organization_id": organization_id,
                "permission": permission,
                "granted_by": granted_by,
                "recipient_organization_id": (
                    recipient_organization_id or organization_id
                ),
                "recipient_email": recipient_email,
                "status": "active",
                "shared_at": now,
                "revoked_at": None,
                "revoked_by": None,
                "updated_at": now,
            },
            "$setOnInsert": {
                "_id": str(uuid4()),
                "created_at": now,
            },
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )

    return _serialize_permission(result)

async def revoke_resource_permission(
    resource_id: str,
    user_id: str,
    organization_id: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
    *,
    revoked_by: str | None = None,
) -> bool:
    """Revoke a user's explicit permission for a resource."""

    collection = get_database()[COLLECTION_NAME]

    now = _utc_now()
    result = await collection.update_one(
        {
            "resource_type": resource_type,
            "resource_id": resource_id,
            "organization_id": organization_id,
            "user_id": user_id,
            **_active_permission_query(),
        },
        {
            "$set": {
                "status": "revoked",
                "revoked_at": now,
                "revoked_by": revoked_by,
                "updated_at": now,
            }
        },
    )

    return result.modified_count == 1


async def list_permissions_for_source_organization(
    organization_id: str,
) -> list[dict]:
    """List grants originating from an organization, including revoked grants."""

    collection = get_database()[COLLECTION_NAME]
    cursor = collection.find(
        {
            "resource_type": RESOURCE_TYPE_DOCUMENT,
            "organization_id": organization_id,
        }
    ).sort("shared_at", -1)
    permissions = await cursor.to_list(length=500)
    return [
        _serialize_permission(permission)
        for permission in permissions
    ]


async def list_permissions_for_recipient_organization(
    organization_id: str,
) -> list[dict]:
    """List grants received by an organization, including revoked grants."""

    collection = get_database()[COLLECTION_NAME]
    cursor = collection.find(
        {
            "resource_type": RESOURCE_TYPE_DOCUMENT,
            "recipient_organization_id": organization_id,
        }
    ).sort("shared_at", -1)
    permissions = await cursor.to_list(length=500)
    return [
        _serialize_permission(permission)
        for permission in permissions
    ]


async def list_active_permissions_for_user(
    user_id: str,
    recipient_organization_id: str,
) -> list[dict]:
    """List direct document grants available to a user in their current organization."""

    collection = get_database()[COLLECTION_NAME]
    cursor = collection.find(
        {
            "resource_type": RESOURCE_TYPE_DOCUMENT,
            "user_id": user_id,
            **_active_permission_query(),
            "$or": [
                {"recipient_organization_id": recipient_organization_id},
                {
                    "recipient_organization_id": {"$exists": False},
                    "organization_id": recipient_organization_id,
                },
            ],
        }
    ).sort("shared_at", -1)
    permissions = await cursor.to_list(length=500)
    return [
        _serialize_permission(permission)
        for permission in permissions
    ]


async def delete_resource_permissions_for_resource(
    resource_id: str,
    organization_id: str,
    resource_type: str = RESOURCE_TYPE_DOCUMENT,
    session=None,
) -> int:
    """Delete every explicit permission record for a resource."""

    if not resource_id or not organization_id:
        raise ValueError(
            "Resource ID and organization ID cannot be empty."
        )

    collection = get_database()[COLLECTION_NAME]

    result = await collection.delete_many(
        {
            "resource_type": resource_type,
            "resource_id": resource_id,
            "organization_id": organization_id,
        },
        session=session,
    )

    return result.deleted_count