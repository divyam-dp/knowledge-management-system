from pydantic import BaseModel, Field, field_validator
from datetime import datetime

class DocumentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    content_type: str
    size: int = Field(ge=0)
    folder_id: str | None = None

class DocumentResponse(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=255) #prevents empty doc name
    description: str | None = None
    content_type: str
    size: int = Field(ge=0)#prevents negative file size
    folder_id: str | None = None
    organization_id: str | None = None
    created_at: datetime
    created_by: str
    owner_id: str | None = None
    uploaded_by: str | None = None
    status: str
    processing_status: str = "pending"
    is_deleted: bool = False
    deleted_at: datetime | None = None
    deleted_by: str | None = None

class PaginationMetadata(BaseModel):
    page: int
    limit: int
    total: int
    total_pages: int

class PaginatedDocumentResponse(BaseModel):
    items: list[DocumentResponse]
    pagination: PaginationMetadata

class DocumentRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Filename cannot be empty")

        if "/" in value or "\\" in value:
            raise ValueError("Filename must not contain directory paths")

        return value
    
class DocumentMoveRequest(BaseModel):
    folder_id: str | None = None

class DocumentProcessingStatusResponse(BaseModel):
    document_id: str
    processing_status: str
    chunk_count: int = Field(ge=0)