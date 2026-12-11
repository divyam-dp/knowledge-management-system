from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.dependencies import get_onboarding_user
from app.core.permissions import (
    require_current_organization,
    require_roles,
)
from app.schemas.organizations import (
    JoinRequestCreateRequest,
    JoinRequestDecisionRequest,
    JoinRequestStatus,
    OrgRole,
)
from app.services.join_requests_service import (
    get_organization_join_requests,
    review_join_request,
    submit_join_request,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/join-requests",
    tags=["Organization Join Requests"],
)


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_organization_join_request(
    organization_id: str,
    request: JoinRequestCreateRequest,
    current_user: dict = Depends(get_onboarding_user),
):
    try:
        return await submit_join_request(
            organization_id=organization_id,
            user_id=current_user["id"],
            message=request.message,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get(
    "/",
    dependencies=[
        Depends(require_current_organization),
        Depends(require_roles(OrgRole.OWNER, OrgRole.ADMIN)),
    ],
)
async def list_organization_join_requests(
    organization_id: str,
    request_status: JoinRequestStatus | None = Query(
        default=None,
        alias="status",
    ),
):
    try:
        return await get_organization_join_requests(
            organization_id=organization_id,
            status=request_status,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.patch("/{request_id}")
async def process_organization_join_request(
    organization_id: str,
    request_id: str,
    request: JoinRequestDecisionRequest,
    current_user: dict = Depends(
        require_roles(OrgRole.OWNER, OrgRole.ADMIN)
    ),
    _: dict = Depends(require_current_organization),
):
    try:
        return await review_join_request(
            organization_id=organization_id,
            request_id=request_id,
            decision=request.status,
            reviewer_id=current_user["id"],
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
