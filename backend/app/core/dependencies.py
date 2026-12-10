import jwt

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError

from app.core.config import settings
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