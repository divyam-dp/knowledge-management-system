from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException

from app.db.mongodb import get_database
from app.schemas.users import UserStatus, UserResponse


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
        "updated_at": datetime.now(timezone.utc),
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
