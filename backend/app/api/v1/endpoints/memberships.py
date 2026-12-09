
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.schemas.organisations import OrgRole
from app.repositories.organisation_member_repository import (
    get_memberships_by_organization,
    update_membership_role,
)
from app.services.organisation_service import transfer_employee


router = APIRouter(
    prefix="/organizations/{organization_id}/members",
    tags=["Organization Memberships"],
)


class MembershipRoleUpdateRequest(BaseModel):
    role: OrgRole


class EmployeeTransferRequest(BaseModel):
    new_organization_id: str
    new_role: OrgRole
    employee_id: str | None = None


@router.get("/")
async def list_organization_members(organization_id: str):
    try:
        return await get_memberships_by_organization(organization_id)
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
):
    try:
        membership = await update_membership_role(
            organization_id=organization_id,
            user_id=user_id,
            new_role=request.role,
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
):
    try:
        result = await transfer_employee(
            user_id=user_id,
            new_organization_id=request.new_organization_id,
            new_role=request.new_role,
            employee_id=request.employee_id,
        )

        return result

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
