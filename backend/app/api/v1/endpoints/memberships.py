from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from app.core.permissions import (
    require_current_organization,
    require_roles,
)
from app.schemas.organizations import OrgRole, MembershipStatus

from app.repositories.organizations_member_repository import (
    deactivate_membership,
    get_memberships_by_organization,
    update_membership_role,
)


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
    response: Response,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        memberships = await get_memberships_by_organization(
            organization_id=organization_id,
            status=MembershipStatus.ACTIVE,
            search=search,
            limit=limit,
            offset=offset,
        )
        response.headers["X-Has-More"] = (
            "true" if getattr(memberships, "has_more", False) else "false"
        )
        next_offset = getattr(memberships, "next_offset", None)
        if next_offset is not None:
            response.headers["X-Next-Offset"] = str(next_offset)
        return memberships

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
    raise HTTPException(
        status_code=403,
        detail=(
            "Cross-organization transfers require destination-organization "
            "approval. Revoke the current membership, then request access "
            "to the destination organization."
        ),
    )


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
