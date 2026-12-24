import jwt

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError

from app.core.config import settings
from app.core.security import ACCESS_TOKEN_TYPE, ONBOARDING_TOKEN_TYPE
from app.db.mongodb import get_database
from app.schemas.organizations import MembershipStatus, OrgStatus
from app.schemas.users import UserStatus

bearer_scheme = HTTPBearer(auto_error=False)

async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
) -> dict:

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )

        user_id = payload.get("sub")
        organization_id = payload.get("org_id")
        token_type = payload.get("token_type")

        if token_type == ONBOARDING_TOKEN_TYPE:
            raise InvalidTokenError(
                "Onboarding token is not valid for this resource."
            )

        if not user_id or not organization_id:
            raise InvalidTokenError("Missing token claims.")

    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    db = get_database()

    user = await db["users"].find_one({"_id": user_id})

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
        )

    if user.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive or suspended.",
        )

    membership = await db["organization_members"].find_one(
        {
            "user_id": user_id,
            "organization_id": organization_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active organization membership required.",
        )

    if user.get("parent_organization_id") != organization_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization membership does not match user account.",
        )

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

    return {
        "id": user["_id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "status": user["status"],
        "organization_id": organization_id,
        "role": membership["role"],
    }

async def get_onboarding_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
) -> dict:

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )

        user_id = payload.get("sub")
        token_type = payload.get("token_type")

        if not user_id or token_type != ONBOARDING_TOKEN_TYPE:
            raise InvalidTokenError("Invalid onboarding token.")

    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired onboarding token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    db = get_database()

    user = await db["users"].find_one({"_id": user_id})

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
        )

    if user.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive or suspended.",
        )

    active_membership = await db["organization_members"].find_one(
        {
            "user_id": user_id,
            "status": MembershipStatus.ACTIVE.value,
        }
    )

    if active_membership is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Onboarding is no longer available. Please log in again.",
        )

    return {
        "id": user["_id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "status": user["status"],
    }


async def get_join_request_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
) -> dict:
    """Authenticate a user's own request history before or after approval."""

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        user_id = payload.get("sub")
        token_type = payload.get("token_type")

        if (
            not user_id
            or token_type
            not in {ACCESS_TOKEN_TYPE, ONBOARDING_TOKEN_TYPE}
        ):
            raise InvalidTokenError("Invalid join request token.")
    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if token_type == ACCESS_TOKEN_TYPE:
        return await get_current_user(credentials)

    user = await get_database()["users"].find_one({"_id": user_id})
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
        )
    if user.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive or suspended.",
        )

    return {
        "id": user["_id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "status": user["status"],
    }