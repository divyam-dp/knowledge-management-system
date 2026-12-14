import re

from pydantic import BaseModel, Field, field_validator

class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip().lower()
        pattern = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        if not re.fullmatch(pattern, value):
            raise ValueError("Invalid email address")

        return value

class AuthenticatedUser(BaseModel):
    id: str
    email: str
    full_name: str
    organization_id: str
    role: str
    
class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AuthenticatedUser

class OnboardingUser(BaseModel):
    id: str
    email: str
    full_name: str
    organization_id: str | None = None
    role: str | None = None

class OnboardingTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    onboarding: bool
    user: OnboardingUser