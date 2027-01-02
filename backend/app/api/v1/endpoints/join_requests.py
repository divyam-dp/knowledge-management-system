from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from app.core.dependencies import (
    get_join_request_user,
    get_onboarding_user,
)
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
    get_user_join_requests,
    review_join_request,
    submit_join_request,
)

router = APIRouter(
    prefix="/organizations",
    tags=["Organization Join Requests"],
)


@router.get("/me/join-requests")
async def list_my_join_requests(
    current_user: dict = Depends(get_join_request_user),
):
    return await get_user_join_requests(current_user["id"])


@router.post(
    "/{organization_id}/join-requests/",
    status_code=status.HTTP_201_CREATED,
)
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
    "/{organization_id}/join-requests/",
    dependencies=[
        Depends(require_current_organization),
    ],
)
async def list_organization_join_requests(
    organization_id: str,
    response: Response,
    current_user: dict = Depends(get_join_request_user),
    request_status: JoinRequestStatus | None = Query(
        default=None,
        alias="status",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    try:
        if current_user.get("role") not in {
            OrgRole.OWNER.value,
            OrgRole.ADMIN.value,
        }:
            requests = await get_user_join_requests(current_user["id"])
            requests = [
                request
                for request in requests
                if request.get("user_id") == current_user["id"]
                and request.get("organization_id") == organization_id
                and (
                    request_status is None
                    or request.get("status") == request_status.value
                )
            ]
        else:
            requests = await get_organization_join_requests(
                organization_id=organization_id,
                status=request_status,
                limit=limit,
                offset=offset,
            )

        response.headers["X-Has-More"] = (
            "true" if getattr(requests, "has_more", False) else "false"
        )
        next_offset = getattr(requests, "next_offset", None)
        if next_offset is not None:
            response.headers["X-Next-Offset"] = str(next_offset)
        return requests

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.patch("/{organization_id}/join-requests/{request_id}")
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
