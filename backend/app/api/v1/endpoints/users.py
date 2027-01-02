from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.dependencies import get_current_user
from app.core.permissions import require_roles
from app.db.mongodb import get_database
from app.schemas.organizations import OrgRole, MembershipStatus
from app.schemas.users import (
    UserStatus,
    UserRegistrationRequest,
)
from app.services.users_service import register_user

router = APIRouter(
    prefix="/users",
    tags=["Users"],
)

def serialize_user(user: dict) -> dict:
    """Convert MongoDB user document into an API response."""

    return {
        "id": user["_id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "parent_organization_id": user["parent_organization_id"],
        "status": user["status"],
        "created_at": user["created_at"],
        "updated_at": user["updated_at"],
    }

@router.get("/")
async def get_users(
    current_user: dict = Depends(get_current_user),
):
    """List users belonging to the authenticated organization."""

    db = get_database()

    users = await db["users"].find(
        {
            "parent_organization_id": current_user["organization_id"]
        }
    ).to_list(length=100)

    return [serialize_user(user) for user in users]

@router.get("/employee/{employee_id}")
async def get_user_by_employee_id(
    employee_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Retrieve an employee within the authenticated organization."""

    db = get_database()

    membership = await db["organization_members"].find_one(
        {
            "employee_id": employee_id,
            "organization_id": current_user["organization_id"],
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found.",
        )

    user = await db["users"].find_one(
        {
            "_id": membership["user_id"],
            "parent_organization_id": current_user["organization_id"],
        }
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found.",
        )

    return serialize_user(user)

@router.get("/{user_id}")
async def get_user(
    user_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Retrieve a user within the authenticated organization."""

    db = get_database()

    user = await db["users"].find_one(
        {
            "_id": user_id,
            "parent_organization_id": current_user["organization_id"],
        }
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    return serialize_user(user)

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_new_user(
    request: UserRegistrationRequest,
    current_user: dict = Depends(
        require_roles(
            OrgRole.OWNER,
            OrgRole.ADMIN,
        )
    ),
):
    """Register a user in the authenticated owner's/admin's organization."""

    try:
        return await register_user(
            request,
            organization_id=current_user["organization_id"],
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
@router.patch("/{user_id}/status")
async def update_user_status(
    user_id: str,
    status_value: UserStatus,
    current_user: dict = Depends(
        require_roles(
            OrgRole.OWNER,
            OrgRole.ADMIN,
        )
    ),
):
    """Update a user's status within the authenticated organization."""

    db = get_database()

    organization_id = current_user["organization_id"]

    user = await db["users"].find_one(
        {
            "_id": user_id,
            "parent_organization_id": organization_id,
        }
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    target_membership = await db["organization_members"].find_one(
        {
            "user_id": user_id,
            "organization_id": organization_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if target_membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active organization membership not found.",
        )

    organization = await db["organizations"].find_one(
        {"_id": organization_id}
    )

    if target_membership.get("role") == OrgRole.OWNER.value or (
        organization and organization.get("owner_user_id") == user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The organization owner cannot be deactivated through this endpoint.",
        )

    if (
        current_user["role"] == OrgRole.ADMIN.value
        and target_membership.get("role")
        in {OrgRole.OWNER.value, OrgRole.ADMIN.value}
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admins cannot change the status of an owner or another admin.",
        )

    await db["users"].update_one(
        {
            "_id": user_id,
            "parent_organization_id": organization_id,
        },
        {
            "$set": {
                "status": status_value.value,
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )

    updated_user = await db["users"].find_one(
        {
            "_id": user_id,
            "parent_organization_id": organization_id,
        }
    )

    return serialize_user(updated_user)
