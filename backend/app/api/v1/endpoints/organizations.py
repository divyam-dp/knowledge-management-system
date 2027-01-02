import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.dependencies import get_onboarding_user
from app.core.permissions import require_current_organization
from app.repositories.organizations_repository import (
    get_organization_by_id,
)
from app.schemas.organizations import OrgStatus
from app.services.organizations_service import (
    create_organization_for_onboarding_user,
    create_organization_with_owner,
)
from app.db.mongodb import get_database

router = APIRouter(
    prefix="/organizations",
    tags=["Organizations"],
)

class OrganizationCreateRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=150)
    owner_email: str
    owner_full_name: str = Field(min_length=2, max_length=150)
    password: str = Field(min_length=8, max_length=128)
    employee_id: str | None = Field(default=None, max_length=50)

class OnboardingOrganizationCreateRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=150)
    employee_id: str | None = Field(default=None, max_length=50)

@router.post("/onboarding", status_code=201)
async def create_organization_for_onboarding(
    request: OnboardingOrganizationCreateRequest,
    current_user: dict = Depends(get_onboarding_user),
):
    try:
        return await create_organization_for_onboarding_user(
            user_id=current_user["id"],
            organization_name=request.organization_name,
            employee_id=request.employee_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

@router.post("/", status_code=201)
async def create_organization(request: OrganizationCreateRequest):
    try:
        return await create_organization_with_owner(
            organization_name=request.organization_name,
            owner_email=request.owner_email,
            owner_full_name=request.owner_full_name,
            password=request.password,
            employee_id=request.employee_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

@router.get("/")
async def get_organizations(
    search: str | None = Query(default=None, min_length=1),
):
    # Public organization discovery for user registration.
    db = get_database()

    query = {"status": OrgStatus.ACTIVE.value}

    if search is not None and search.strip():
        query["name"] = {
            "$regex": re.escape(search.strip()),
            "$options": "i",
        }

    organizations = await db["organizations"].find(
        query,
        {
            "_id": 1,
            "name": 1,
        },
    ).to_list(length=100)

    return [
        {
            "id": organization["_id"],
            "name": organization["name"],
        }
        for organization in organizations
    ]

@router.get("/{organization_id}")
async def get_organization(
    organization_id: str,
    current_user: dict = Depends(require_current_organization),
):
    organization = await get_organization_by_id(organization_id)

    if not organization:
        raise HTTPException(
            status_code=404,
            detail="Organization not found.",
        )

    if organization.get("status") != OrgStatus.ACTIVE.value:
        raise HTTPException(
            status_code=404,
            detail="Organization not found.",
        )

    return {
        "id": organization["id"],
        "name": organization["name"],
        "status": organization["status"],
        "created_at": organization["created_at"],
        "updated_at": organization["updated_at"],
    }
