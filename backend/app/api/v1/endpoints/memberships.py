from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.permissions import (
    require_current_organization,
    require_roles,
)
from app.schemas.organizations import OrgRole, MembershipStatus

from app.repositories.organizations_member_repository import (
    deactivate_membership,
    get_memberships_by_organization,
    get_active_membership_by_user,
    update_membership_role,
)

from app.services.organizations_service import transfer_employee


router = APIRouter(
    prefix="/organizations/{organization_id}/members",
    tags=["Organization Memberships"],
    dependencies=[Depends(require_current_organization),
    ],
)

class MembershipRoleUpdateRequest(BaseModel):
    role: OrgRole

class EmployeeTransferRequest(BaseModel):
    new_organization_id: str
    new_role: OrgRole
    employee_id: str | None = None

@router.get("/")
async def list_organization_members(
    organization_id: str,
    search: str | None = None,
):
    try:
        return await get_memberships_by_organization(
            organization_id=organization_id,
            status=MembershipStatus.ACTIVE,
            search=search,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

@router.patch("/{user_id}/role")
async def change_member_role(
    organization_id: str,
    user_id: str,
    request: MembershipRoleUpdateRequest,
    current_user: dict = Depends(
        require_roles(OrgRole.OWNER, OrgRole.ADMIN)
    ),
):
    try:
        membership = await update_membership_role(
            organization_id=organization_id,
            user_id=user_id,
            new_role=request.role,
            acting_user_id=current_user["id"],
        )

        if not membership:
            raise HTTPException(
                status_code=404,
                detail="Active membership not found.",
            )

        return membership

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.post("/{user_id}/transfer")
async def transfer_member(
    organization_id: str,
    user_id: str,
    request: EmployeeTransferRequest,
    current_user: dict = Depends(
        require_roles(OrgRole.OWNER, OrgRole.ADMIN)
    ),
):
    try:
        current_membership = await get_active_membership_by_user(
            user_id
        )

        if (
            not current_membership
            or current_membership.get("organization_id") != organization_id
        ):
            raise HTTPException(
                status_code=404,
                detail="Active membership not found in this organization.",
            )

        return await transfer_employee(
            user_id=user_id,
            new_organization_id=request.new_organization_id,
            new_role=request.new_role,
            employee_id=request.employee_id,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.delete("/{user_id}")
async def revoke_member_access(
    organization_id: str,
    user_id: str,
    current_user: dict = Depends(
        require_roles(OrgRole.OWNER, OrgRole.ADMIN)
    ),
):
    try:
        membership = await deactivate_membership(
            organization_id=organization_id,
            user_id=user_id,
            acting_user_id=current_user["id"],
        )

        if not membership:
            raise HTTPException(
                status_code=404,
                detail="Active membership not found.",
            )

        return {
            "message": "Member access revoked.",
            "membership": membership,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
