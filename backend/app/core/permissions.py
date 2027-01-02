from fastapi import Depends, HTTPException, status

from app.core.dependencies import get_current_user
from app.schemas.organizations import OrgRole

from app.repositories.organizations_member_repository import get_membership
from app.repositories.resource_permission_repository import (
    get_resource_permission,
    get_user_resource_permissions_for_resources,
)
from app.schemas.organizations import MembershipStatus

ADMIN_ROLES = {OrgRole.OWNER.value, OrgRole.ADMIN.value}
WRITE_ROLES = ADMIN_ROLES | {OrgRole.MEMBER.value}


def is_admin(current_user: dict) -> bool:
    return current_user.get("role") in ADMIN_ROLES


def can_manage_owned_resource(current_user: dict, resource: dict) -> bool:
    # Admins manage every resource in their organization.
    # Members manage only resources they created or own.
    role = current_user.get("role")

    if role in ADMIN_ROLES:
        return True

    if role != OrgRole.MEMBER.value:
        return False

    user_id = current_user.get("id")

    if not user_id:
        return False

    return (
        resource.get("owner_id") == user_id
        or resource.get("uploaded_by") == user_id
        or resource.get("created_by") == user_id
    )


def ensure_can_write(current_user: dict) -> None:
    if current_user.get("role") not in WRITE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to perform this action.",
        )

def ensure_can_manage_folder(current_user: dict, folder: dict) -> None:
    if not can_manage_owned_resource(current_user, folder):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this folder.",
        )


def ensure_can_read_folder(current_user: dict, folder: dict) -> None:
    if not can_manage_owned_resource(current_user, folder):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this folder.",
        )


def ensure_can_permanently_delete(current_user: dict) -> None:
    if not is_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners and admins can permanently delete.",
        )


def require_roles(*allowed_roles: OrgRole):
    # Restrict access to users with one of the specified organization roles.
    if not allowed_roles:
        raise ValueError("At least one allowed role must be specified.")

    allowed_role_values = set()

    for role in allowed_roles:
        if not isinstance(role, OrgRole):
            raise ValueError(
                f"Invalid organization role: {role}"
            )

        allowed_role_values.add(role.value)

    async def role_checker(
        current_user: dict = Depends(get_current_user),
    ) -> dict:

        if current_user.get("role") not in allowed_role_values:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )

        return current_user

    return role_checker

async def require_current_organization(
    organization_id: str,
    current_user: dict = Depends(get_current_user),
) -> dict:
    # Ensure the requested organization matches the authenticated user's active organization.

    if current_user.get("organization_id") != organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access to this organization is not permitted.",
        )

    return current_user

async def get_document_access_level(
    current_user: dict,
    document: dict,
) -> str | None:
    """Resolve the user's effective document access level."""

    user_id = current_user.get("id")
    organization_id = document.get("organization_id")
    recipient_organization_id = current_user.get("organization_id")

    if not user_id or not organization_id or not recipient_organization_id:
        return None

    membership = await get_membership(
        organization_id=recipient_organization_id,
        user_id=user_id,
    )

    if (
        membership is None
        or membership.get("status") != MembershipStatus.ACTIVE.value
    ):
        return None

    role = membership.get("role")

    if role not in {
        OrgRole.OWNER.value,
        OrgRole.ADMIN.value,
        OrgRole.MEMBER.value,
        OrgRole.VIEWER.value,
    }:
        return None

    resource_id = document.get("id") or document.get("_id")

    if not resource_id:
        return None

    permission_record = await get_resource_permission(
        resource_id=resource_id,
        organization_id=organization_id,
        user_id=user_id,
        recipient_organization_id=recipient_organization_id,
    )

    if organization_id == recipient_organization_id:
        if role in ADMIN_ROLES:
            return role

        if (
            document.get("owner_id") == user_id
            or document.get("created_by") == user_id
            or document.get("uploaded_by") == user_id
        ):
            return "owner"

    if permission_record is None:
        return None

    permission = permission_record.get("permission")

    if permission not in {"admin", "member", "viewer"}:
        return None

    return permission

async def get_document_access_levels(
    current_user: dict,
    documents: list[dict],
) -> dict[str, str | None]:
    """Resolve effective access levels for multiple documents in one batch."""

    user_id = current_user.get("id")
    organization_id = current_user.get("organization_id")

    if not user_id or not organization_id:
        return {}

    if not isinstance(documents, list) or not documents:
        return {}

    # Validate active membership once for the entire batch.
    membership = await get_membership(
        organization_id=organization_id,
        user_id=user_id,
    )

    if (
        membership is None
        or membership.get("status") != MembershipStatus.ACTIVE.value
    ):
        return {}

    role = membership.get("role")

    if role not in {
        OrgRole.OWNER.value,
        OrgRole.ADMIN.value,
        OrgRole.MEMBER.value,
        OrgRole.VIEWER.value,
    }:
        return {}

    access_levels: dict[str, str | None] = {}
    documents_requiring_acl: dict[str, list[str]] = {}

    for document in documents:
        resource_id = document.get("id") or document.get("_id")

        if not resource_id:
            continue

        resource_id = str(resource_id)
        document_organization_id = document.get("organization_id")
        if not document_organization_id:
            continue

        if document_organization_id == organization_id:
            if role in ADMIN_ROLES:
                access_levels[resource_id] = role
                continue

            if (
                document.get("owner_id") == user_id
                or document.get("created_by") == user_id
                or document.get("uploaded_by") == user_id
            ):
                access_levels[resource_id] = "owner"
                continue

        documents_requiring_acl.setdefault(
            document_organization_id,
            [],
        ).append(resource_id)

    if not documents_requiring_acl:
        return access_levels

    permission_records = []
    for source_organization_id, resource_ids in documents_requiring_acl.items():
        permission_records.extend(
            await get_user_resource_permissions_for_resources(
                resource_ids=list(dict.fromkeys(resource_ids)),
                user_id=user_id,
                organization_id=source_organization_id,
                recipient_organization_id=organization_id,
            )
        )

    permission_map = {
        str(record["resource_id"]): record.get("permission")
        for record in permission_records
        if isinstance(record, dict) and record.get("resource_id")
    }

    for resource_ids in documents_requiring_acl.values():
        for resource_id in resource_ids:
            permission = permission_map.get(resource_id)
            if permission in {"admin", "member", "viewer"}:
                access_levels[resource_id] = permission
            else:
                access_levels[resource_id] = None

    return access_levels

async def ensure_can_read_document(
    current_user: dict,
    document: dict,
) -> None:
    access_level = await get_document_access_level(
        current_user,
        document,
    )

    if access_level not in {"owner", "admin", "member", "viewer"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this document.",
        )


async def ensure_can_manage_document(
    current_user: dict,
    document: dict,
) -> None:
    access_level = await get_document_access_level(
        current_user,
        document,
    )

    if access_level not in {"owner", "admin", "member"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to edit this document.",
        )


async def ensure_can_delete_document(
    current_user: dict,
    document: dict,
) -> None:
    if current_user.get("role") not in ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners and admins can delete documents.",
        )

    access_level = await get_document_access_level(
        current_user,
        document,
    )

    if access_level not in {"owner", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the document owner or an authorized admin can delete this document.",
        )


async def ensure_can_restore_document(
    current_user: dict,
    document: dict,
) -> None:
    if current_user.get("role") not in ADMIN_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners and admins can restore documents.",
        )

    access_level = await get_document_access_level(
        current_user,
        document,
    )

    if access_level not in {"owner", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the document owner or an authorized admin can restore this document.",
        )

async def ensure_can_share_document(
    current_user: dict,
    document: dict,
    target_permission: str,
) -> None:
    if (
        current_user.get("role") not in WRITE_ROLES
        or current_user.get("organization_id")
        != document.get("organization_id")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to share this document."
        )

    access_level = await get_document_access_level(
        current_user,
        document,
    )

    if access_level is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this document.",
        )

    # Grant options are governed by the caller's organization role, not by
    # their effective access level on this document. A MEMBER who owns a
    # document must not be able to grant ADMIN (privilege escalation).
    allowed_grants = {
        OrgRole.OWNER.value: {"admin", "member", "viewer"},
        OrgRole.ADMIN.value: {"admin", "member", "viewer"},
        OrgRole.MEMBER.value: {"member", "viewer"},
    }

    user_role = current_user.get("role")
    if target_permission not in allowed_grants.get(user_role, set()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to grant this document permission.",
        )
        
async def ensure_can_manage_document_permissions(
    current_user: dict,
    document: dict,
) -> None:
    """Allow only document owners and resource admins to manage document ACLs."""

    if (
        current_user.get("role") not in ADMIN_ROLES
        or current_user.get("organization_id")
        != document.get("organization_id")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only source-organization owners and admins can manage document permissions.",
        )

    access_level = await get_document_access_level(
        current_user,
        document,
    )

    if access_level not in {"owner", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to manage document permissions.",
        )
