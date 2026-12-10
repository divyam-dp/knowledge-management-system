from datetime import datetime, timezone
from enum import Enum
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator

class UserStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"

class UserBase(BaseModel):
    email: str
    full_name: str = Field(min_length=2, max_length=150)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip().lower()
        pattern = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        if not re.fullmatch(pattern, value):
            raise ValueError("Invalid email address")

        return value

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Full name cannot be empty")

        return value

class UserCreateInternal(UserBase):
    ## Internal user creation model.
    ## Accepts an already-generated password hash.

    password_hash: str = Field(min_length=1)
    parent_organization_name: str = Field(min_length=1, max_length=255)

class UserRegistrationRequest(UserBase):
    password: str = Field(min_length=8, max_length=128)
    parent_organization_name: str = Field(min_length=1, max_length=255)
    employee_id: str | None = Field(default=None, max_length=50)

    @field_validator("parent_organization_name")
    @classmethod
    def validate_organization_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("organization name cannot be empty")
        return value
    
class UserRecord(UserBase):
    #Internal representation of a user stored in MongoDB.
    ## Never return this model directly from an API.

    id: str
    password_hash: str
    parent_organization_name: str
    status: UserStatus = UserStatus.ACTIVE
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class UserResponse(UserBase):
    # Public user response. Deliberately excludes password_hash.
    model_config = ConfigDict(from_attributes=True)
    id: str
    parent_organization_name: str
    status: UserStatus
    created_at: datetime
    updated_at: datetime

class UserStatusUpdateRequest(BaseModel):
    status: UserStatus