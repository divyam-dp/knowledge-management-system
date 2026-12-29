from app.db.mongodb import get_database
from app.repositories.resource_permission_repository import (
    list_active_permissions_for_user,
    list_permissions_for_recipient_organization,
    list_permissions_for_source_organization,
)


def _permission_status(permission: dict) -> str:
    if permission.get("status") == "revoked" or permission.get("revoked_at"):
        return "revoked"
    return "active"


async def _lookup_records(
    permissions: list[dict],
) -> tuple[dict, dict, dict]:
    if not permissions:
        return {}, {}, {}

    db = get_database()
    document_ids = list(
        {permission["resource_id"] for permission in permissions}
    )
    user_ids = list(
        {
            value
            for permission in permissions
            for value in (permission.get("user_id"), permission.get("granted_by"))
            if value
        }
    )
    organization_ids = list(
        {
            value
            for permission in permissions
            for value in (
                permission.get("organization_id"),
                permission.get("recipient_organization_id")
                or permission.get("organization_id"),
            )
            if value
        }
    )

    documents = await db["documents"].find(
        {"_id": {"$in": document_ids}},
    ).to_list(length=len(document_ids))
    owner_ids = {
        document.get("owner_id")
        or document.get("created_by")
        or document.get("uploaded_by")
        for document in documents
    }
    user_ids = list(set(user_ids) | {value for value in owner_ids if value})
    users = await db["users"].find(
        {"_id": {"$in": user_ids}},
        {"_id": 1, "email": 1, "full_name": 1},
    ).to_list(length=len(user_ids))
    organizations = await db["organizations"].find(
        {"_id": {"$in": organization_ids}},
        {"_id": 1, "name": 1},
    ).to_list(length=len(organization_ids))

    return (
        {document["_id"]: document for document in documents},
        {user["_id"]: user for user in users},
        {organization["_id"]: organization for organization in organizations},
    )


def _build_activity(
    permission: dict,
    document: dict | None,
    users: dict,
    organizations: dict,
    *,
    direction: str,
) -> dict:
    sender = users.get(permission.get("granted_by"), {})
    recipient = users.get(permission.get("user_id"), {})
    source_organization_id = permission.get("organization_id")
    recipient_organization_id = (
        permission.get("recipient_organization_id")
        or source_organization_id
    )
    status = _permission_status(permission)
    if (
        status == "active"
        and (document is None or document.get("is_deleted") is True)
    ):
        status = "unavailable"

    owner_id = None
    if document:
        owner_id = (
            document.get("owner_id")
            or document.get("created_by")
            or document.get("uploaded_by")
        )
    owner = users.get(owner_id, {})

    return {
        "document_id": permission.get("resource_id"),
        "document_name": document.get("name") if document else "Unavailable document",
        "document_owner_id": owner_id,
        "document_owner_name": owner.get("full_name"),
        "document_owner_email": owner.get("email"),
        "original_organization_id": source_organization_id,
        "original_organization_name": organizations.get(
            source_organization_id, {}
        ).get("name"),
        "shared_by_user_id": permission.get("granted_by"),
        "shared_by_name": sender.get("full_name"),
        "shared_by_email": sender.get("email"),
        "recipient_user_id": permission.get("user_id"),
        "recipient_name": recipient.get("full_name"),
        "recipient_email": (
            permission.get("recipient_email") or recipient.get("email")
        ),
        "recipient_organization_id": recipient_organization_id,
        "recipient_organization_name": organizations.get(
            recipient_organization_id, {}
        ).get("name"),
        "permission": permission.get("permission"),
        "shared_at": permission.get("shared_at") or permission.get("created_at"),
        "status": status,
        "revoked_at": permission.get("revoked_at"),
        "direction": direction,
        "can_revoke": direction == "outgoing" and status == "active",
    }


async def list_shared_documents(
    *,
    user_id: str,
    recipient_organization_id: str,
) -> list[dict]:
    """Return only active documents explicitly shared with this user."""

    permissions = await list_active_permissions_for_user(
        user_id,
        recipient_organization_id,
    )
    if not permissions:
        return []

    documents_by_id, users_by_id, organizations_by_id = await _lookup_records(
        permissions
    )
    items = []
    for permission in permissions:
        document = documents_by_id.get(permission["resource_id"])
        if (
            document is None
            or document.get("is_deleted") is True
            or document.get("organization_id")
            != permission.get("organization_id")
        ):
            continue

        activity = _build_activity(
            permission,
            document,
            users_by_id,
            organizations_by_id,
            direction="incoming",
        )
        items.append(
            {
                "id": document["_id"],
                "name": document["name"],
                "description": document.get("description"),
                "content_type": document.get("content_type"),
                "size": document.get("size", 0),
                "folder_id": None,
                "created_at": document.get("created_at"),
                "created_by": document.get("created_by", ""),
                "owner_id": document.get("owner_id"),
                "organization_id": document.get("organization_id"),
                "status": document.get("status", "active"),
                "processing_status": document.get(
                    "processing_status",
                    "pending",
                ),
                "processing_stage": document.get("processing_stage"),
                "processing_progress": document.get("processing_progress"),
                "processing_error": document.get("processing_error"),
                "sharing": {
                    "original_organization_id": activity[
                        "original_organization_id"
                    ],
                    "original_organization_name": activity[
                        "original_organization_name"
                    ],
                    "shared_by_user_id": activity["shared_by_user_id"],
                    "shared_by_name": activity["shared_by_name"],
                    "shared_by_email": activity["shared_by_email"],
                    "permission": activity["permission"],
                    "shared_at": activity["shared_at"],
                    "access_status": activity["status"],
                },
            }
        )
    return items


async def list_organization_sharing_activity(
    organization_id: str,
) -> list[dict]:
    """Return sharing activity originating from or received by an organization."""

    outgoing = await list_permissions_for_source_organization(
        organization_id
    )
    incoming = await list_permissions_for_recipient_organization(
        organization_id
    )
    permissions = [
        (permission, "outgoing")
        for permission in outgoing
    ] + [
        (permission, "incoming")
        for permission in incoming
        if permission.get("organization_id") != organization_id
    ]

    if not permissions:
        return []

    records = [permission for permission, _ in permissions]
    documents_by_id, users_by_id, organizations_by_id = await _lookup_records(
        records
    )

    activity = [
        _build_activity(
            permission,
            documents_by_id.get(permission.get("resource_id")),
            users_by_id,
            organizations_by_id,
            direction=direction,
        )
        for permission, direction in permissions
    ]
    return sorted(
        activity,
        key=lambda item: str(item.get("shared_at") or ""),
        reverse=True,
    )
