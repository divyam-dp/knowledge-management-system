from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

DocumentPermission = Literal["admin", "member", "viewer"]

class DocumentPermissionGrantRequest(BaseModel):
    user_id: str = Field(min_length=1)
    permission: DocumentPermission

class DocumentPermissionResponse(BaseModel):
    id: str
    resource_id: str
    resource_type: str
    organization_id: str
    user_id: str
    permission: DocumentPermission
    granted_by: str
    created_at: datetime
    updated_at: datetime

class DocumentPermissionListResponse(BaseModel):
    items: list[DocumentPermissionResponse]