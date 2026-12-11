from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

from app.core.config import settings

password_hasher = PasswordHasher()

ACCESS_TOKEN_TYPE = "access"
ONBOARDING_TOKEN_TYPE = "onboarding"

def hash_password(password: str) -> str:
    # Generate an Argon2 password hash.
    if not password:
        raise ValueError("Password cannot be empty.")

    return password_hasher.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    # Verify a password against its Argon2 hash.
    try:
        return password_hasher.verify(password_hash, password)
    except (
        VerifyMismatchError,
        VerificationError,
        InvalidHashError,
    ):
        return False

def create_access_token(
    user_id: str,
    organization_id: str,
) -> tuple[str, int]:
    if settings.ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
        raise ValueError("Token expiration must be greater than zero.")

    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in)

    payload = {
        "sub": user_id,
        "org_id": organization_id,
        "token_type": ACCESS_TOKEN_TYPE,
        "jti": str(uuid4()),
        "iat": now,
        "exp": expires_at,
    }

    token = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    return token, expires_in

def create_onboarding_token(user_id: str) -> tuple[str, int]:
    if settings.ONBOARDING_TOKEN_EXPIRE_MINUTES <= 0:
        raise ValueError("Token expiration must be greater than zero.")

    expires_in = settings.ONBOARDING_TOKEN_EXPIRE_MINUTES * 60

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in)

    payload = {
        "sub": user_id,
        "token_type": ONBOARDING_TOKEN_TYPE,
        "jti": str(uuid4()),
        "iat": now,
        "exp": expires_at,
    }

    token = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    return token, expires_in