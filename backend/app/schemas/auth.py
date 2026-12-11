from pydantic import BaseModel, EmailStr, Field

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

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