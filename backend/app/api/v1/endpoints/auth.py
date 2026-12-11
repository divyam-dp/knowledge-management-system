from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import (
    create_access_token,
    create_onboarding_token,
    verify_password,
)
from app.core.dependencies import get_current_user, get_onboarding_user
from app.db.mongodb import get_database
from app.schemas.auth import (
    AuthenticatedUser,
    LoginRequest,
    OnboardingTokenResponse,
    OnboardingUser,
    TokenResponse,
)
from app.schemas.organizations import MembershipStatus, OrgStatus
from app.schemas.users import UserSignupRequest, UserStatus
from app.services.domain_membership_service import (
    auto_assign_membership_by_verified_domain,
)
from app.services.users_service import signup_user

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)

@router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(request: UserSignupRequest):
    try:
        return await signup_user(request)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

@router.post(
    "/login",
    response_model=TokenResponse | OnboardingTokenResponse,
)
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
    if not verify_password(request.password, password_hash):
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

    membership = None

    if organization_id:
        # Validate active organization membership.
        membership = await db["organization_members"].find_one(
            {
                "user_id": user["_id"],
                "organization_id": organization_id,
                "status": MembershipStatus.ACTIVE.value,
            }
        )

    if not organization_id or membership is None:
        auto_assignment = await auto_assign_membership_by_verified_domain(user)

        if auto_assignment is not None:
            user = auto_assignment["user"]
            membership = auto_assignment["membership"]
            organization_id = auto_assignment["organization"]["_id"]
        else:
            token, expires_in = create_onboarding_token(user["_id"])

            return OnboardingTokenResponse(
                access_token=token,
                expires_in=expires_in,
                onboarding=True,
                user=OnboardingUser(
                    id=user["_id"],
                    email=user["email"],
                    full_name=user["full_name"],
                    organization_id=None,
                    role=None,
                ),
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

    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=AuthenticatedUser(
            id=user["_id"],
            email=user["email"],
            full_name=user["full_name"],
            organization_id=organization_id,
            role=membership["role"],
        ),
    )

@router.get("/me")
async def get_logged_in_user(
    current_user: dict = Depends(get_current_user),
):
    return current_user

@router.get("/onboarding/me")
async def get_onboarding_profile(
    current_user: dict = Depends(get_onboarding_user),
):
    return {
        "id": current_user["id"],
        "email": current_user["email"],
        "full_name": current_user["full_name"],
        "status": current_user["status"],
    }