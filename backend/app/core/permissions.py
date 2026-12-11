from fastapi import Depends, HTTPException, status

from app.core.dependencies import get_current_user
from app.schemas.organizations import OrgRole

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