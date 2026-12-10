from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import create_access_token
from app.core.dependencies import get_current_user
from app.db.mongodb import get_database
from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.organizations import MembershipStatus, OrgStatus
from app.schemas.users import UserStatus

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)

password_hasher = PasswordHasher()

@router.post("/login", response_model=TokenResponse)
async def login(request: LoginRequest):
    db = get_database()

    email = request.email.strip().lower()

    user = await db["users"].find_one({"email": email})

    # Use a generic error to avoid revealing whether an email exists.
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    # Ensure the stored password hash exists.
    password_hash = user.get("password_hash")

    if not password_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    # Verify password using Argon2.
    try:
        password_hasher.verify(
            password_hash,
            request.password,
        )
    except (
        VerifyMismatchError,
        VerificationError,
        InvalidHashError,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    # Validate user account status.
    if user.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive or suspended.",
        )

    organization_id = user.get("parent_organization_id")

    if not organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User has no assigned organization.",
        )

    # Validate active organization membership.
    membership = await db["organization_members"].find_one(
        {
            "user_id": user["_id"],
            "organization_id": organization_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active organization membership required.",
        )

    # Validate organization status.
    organization = await db["organizations"].find_one(
        {"_id": organization_id}
    )

    if (
        organization is None
        or organization.get("status") != OrgStatus.ACTIVE.value
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization is inactive or unavailable.",
        )

    # Generate JWT access token.
    token, expires_in = create_access_token(
        user_id=user["_id"],
        organization_id=organization_id,
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "id": user["_id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "organization_id": organization_id,
            "role": membership["role"],
        },
    }

@router.get("/me")
async def get_logged_in_user(
    current_user: dict = Depends(get_current_user),
):
    return current_user
