from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, status

from app.db.mongodb import get_database
from app.schemas.users import (
    UserStatus,
    UserResponse,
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
async def get_users():
    db = get_database()

    users = await db["users"].find().to_list(length=100)

    return [serialize_user(user) for user in users]


@router.get("/{user_id}")
async def get_user(user_id: str):
    db = get_database()

    user = await db["users"].find_one({"_id": user_id})

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found.",
        )

    return serialize_user(user)

@router.get("/employee/{employee_id}")
async def get_user_by_employee_id(employee_id: str):
    db = get_database()

    membership = await db["organization_members"].find_one(
        {"employee_id": employee_id}
    )

    if not membership:
        raise HTTPException(
            status_code=404,
            detail="Employee not found.",
        )

    user = await db["users"].find_one(
        {"_id": membership["user_id"]}
    )

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found.",
        )

    return serialize_user(user)

@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_new_user(request: UserRegistrationRequest):
    try:
        return await register_user(request)

    except ValueError as exc:
        print(f"Registration failed: {exc}")

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
        
@router.patch("/{user_id}/status")
async def update_user_status(
    user_id: str,
    status: UserStatus,
):
    db = get_database()

    user = await db["users"].find_one({"_id": user_id})

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found.",
        )

    await db["users"].update_one(
        {"_id": user_id},
        {
            "$set": {
                "status": status.value,
                "updated_at": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc
                ),
            }
        },
    )

    updated_user = await db["users"].find_one({"_id": user_id})

    return serialize_user(updated_user)
