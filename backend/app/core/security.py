from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt

from app.core.config import settings


def create_access_token(
    user_id: str,
    organization_id: str,
) -> tuple[str, int]:
    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in)

    payload = {
        "sub": user_id,
        "org_id": organization_id,
        "jti": str(uuid4()),
        "iat": now,
        "exp": expires_at,
    }

    token = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    if settings.ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
        raise ValueError("Token expiration must be greater than zero.")
    
    return token, expires_in