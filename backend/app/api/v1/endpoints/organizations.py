
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db.mongodb import get_database
from app.schemas.organizations import OrgStatus
from app.services.organizations_service import (
    create_organization_with_owner,
)


router = APIRouter(
    prefix="/organizations",
    tags=["organizations"],
)


class organizationCreateRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=150)
    owner_email: str
    owner_full_name: str = Field(min_length=2, max_length=150)
    password_hash: str = Field(min_length=1)
    employee_id: str | None = None


@router.post("/", status_code=201)
async def create_organization(request: organizationCreateRequest):
    try:
        return await create_organization_with_owner(
            organization_name=request.organization_name,
            owner_email=request.owner_email,
            owner_full_name=request.owner_full_name,
            password_hash=request.password_hash,
            employee_id=request.employee_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.get("/")
async def get_organizations():
    db = get_database()

    organizations = await db["organizations"].find(
        {"status": OrgStatus.ACTIVE.value}
    ).to_list(length=100)

    return [
        {
            "id": organization["_id"],
            "name": organization["name"],
            "owner_user_id": organization["owner_user_id"],
            "status": organization["status"],
            "created_at": organization["created_at"],
        }
        for organization in organizations
    ]


@router.get("/{organization_id}")
async def get_organization(organization_id: str):
    db = get_database()

    organization = await db["organizations"].find_one(
        {"_id": organization_id}
    )

    if not organization:
        raise HTTPException(
            status_code=404,
            detail="organization not found.",
        )

    return {
        "id": organization["_id"],
        "name": organization["name"],
        "owner_user_id": organization["owner_user_id"],
        "status": organization["status"],
        "created_at": organization["created_at"],
        "updated_at": organization["updated_at"],
    }
