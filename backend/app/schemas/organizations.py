from datetime import datetime, timezone
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, field_validator

class OrgStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"

class OrgRole(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"

class MembershipStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    REMOVED = "removed"

class JoinRequestStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"

class OrgBase(BaseModel):
    name: str = Field(min_length=1, max_length=150)

    model_config = ConfigDict(str_strip_whitespace=True)

def normalize_email_domain(value: str | None) -> str | None:
    if value is None:
        return None

    domain = value.strip().lower()

    if not domain:
        return None

    if "@" in domain:
        domain = domain.rsplit("@", 1)[-1].strip().lower()

    return domain or None

class OrgRecord(BaseModel):
    id: str
    name: str
    owner_user_id: str
    status: OrgStatus = OrgStatus.ACTIVE
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

class OrgResponse(BaseModel):
    id: str
    name: str
    owner_user_id: str
    status: OrgStatus
    created_at: datetime
    updated_at: datetime

class OrgMembershipRecord(BaseModel):
    id: str
    user_id: str
    organization_id: str
    role: OrgRole
    employee_id: str | None = None
    status: MembershipStatus = MembershipStatus.ACTIVE
    joined_at: datetime
    left_at: datetime | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

class OrgMembershipResponse(BaseModel):
    id: str
    user_id: str
    organization_id: str
    role: OrgRole
    status: MembershipStatus
    created_at: datetime
    updated_at: datetime

class JoinRequestCreateRequest(BaseModel):
    message: str | None = Field(default=None, max_length=500)

class JoinRequestDecisionRequest(BaseModel):
    status: JoinRequestStatus

    @field_validator("status")
    @classmethod
    def validate_decision(
        cls,
        value: JoinRequestStatus,
    ) -> JoinRequestStatus:
        if value == JoinRequestStatus.PENDING:
            raise ValueError("Decision must be approved or rejected.")

        return value