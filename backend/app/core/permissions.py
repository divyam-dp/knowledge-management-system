from fastapi import Depends, HTTPException, status

from app.core.dependencies import get_current_user
from app.schemas.organizations import OrgRole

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


def ensure_can_manage_document(current_user: dict, document: dict) -> None:
    if not can_manage_owned_resource(current_user, document):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this document.",
        )


def ensure_can_manage_folder(current_user: dict, folder: dict) -> None:
    if not can_manage_owned_resource(current_user, folder):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this folder.",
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