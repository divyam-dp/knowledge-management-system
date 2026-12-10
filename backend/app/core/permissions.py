from fastapi import Depends, HTTPException, status

from app.core.dependencies import get_current_user
from app.schemas.organizations import OrgRole


def require_roles(*allowed_roles: OrgRole):
    # Restrict an endpoint to specific organization roles.
    # The authenticated user's active membership role is
    # retrieved through get_current_user().
    allowed_role_values = {
        role.value for role in allowed_roles
    }

    async def role_checker(
        current_user: dict = Depends(get_current_user),
    ) -> dict:

        user_role = current_user.get("role")

        if user_role not in allowed_role_values:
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
    #Ensure the requested organization matches the
    #authenticated user's active organization.
    if current_user.get("organization_id") != organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access to this organization is not permitted.",
        )

    return current_user