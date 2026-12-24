from datetime import datetime
from typing import Literal
from pydantic import BaseModel, EmailStr, Field, model_validator

DocumentPermission = Literal["admin", "member", "viewer"]

class DocumentPermissionGrantRequest(BaseModel):
    user_id: str | None = Field(default=None, min_length=1)
    recipient_email: EmailStr | None = None
    permission: DocumentPermission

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
    status: str = "active"
    revoked_at: datetime | None = None
    revoked_by: str | None = None

class DocumentPermissionListResponse(BaseModel):
    items: list[DocumentPermissionResponse]