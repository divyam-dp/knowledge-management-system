from pydantic import BaseModel, Field, field_validator

from app.core.email_validation import validate_email_address

class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return validate_email_address(value)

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