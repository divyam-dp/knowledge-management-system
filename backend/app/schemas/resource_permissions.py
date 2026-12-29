
from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    field_validator,
    model_validator,
)

from app.core.email_validation import validate_email_address

DocumentPermission = Literal["admin", "member", "viewer"]
PermissionStatus = Literal["active", "revoked"]


class DocumentPermissionGrantRequest(BaseModel):
    user_id: str | None = Field(default=None, min_length=1)
    recipient_email: str | None = None
    permission: DocumentPermission

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("User ID cannot be empty.")
        return value

    @field_validator("recipient_email")
    @classmethod
    def validate_recipient_email(cls, value: str | None) -> str | None:
        if value is not None:
            return validate_email_address(value)
        return value

    @model_validator(mode="after")
    def validate_recipient(self):
        if bool(self.user_id) == bool(self.recipient_email):
            raise ValueError(
                "Provide exactly one recipient user_id or email address."
            )
        return self


class DocumentPermissionResponse(BaseModel):
    id: str
    resource_id: str
    resource_type: str
    organization_id: str
    user_id: str
    recipient_organization_id: str | None = None
    recipient_email: str | None = None
    permission: DocumentPermission
    granted_by: str
    created_at: datetime
    shared_at: datetime | None = None
    updated_at: datetime
    status: PermissionStatus = "active"
    revoked_at: datetime | None = None
    revoked_by: str | None = None


class DocumentPermissionListResponse(BaseModel):
    items: list[DocumentPermissionResponse]
