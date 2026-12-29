from pydantic import BaseModel, Field, field_validator
from datetime import datetime
from typing import Literal

ProcessingStatus = Literal[
    "pending",
    "queued",
    "processing",
    "extracting",
    "chunking",
    "embedding",
    "indexing",
    "completed",
    "failed",
    "cancelled",
    "retrying",
]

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
    processing_stage: str | None = None
    processing_progress: int | None = Field(default=None, ge=0, le=100)
    processing_error: str | None = None
    processing_job_id: str | None = None
    processing_started_at: datetime | None = None
    processing_completed_at: datetime | None = None
    chunk_count: int = Field(default=0, ge=0)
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
    processing_stage: str | None = None
    processing_progress: int | None = Field(default=None, ge=0, le=100)
    processing_error: str | None = None
    processing_job_id: str | None = None
    chunk_count: int = Field(ge=0)

class UploadQueueItemResponse(BaseModel):
    document_id: str
    job_id: str | None = None
    filename: str
    folder_id: str | None = None
    status: str
    stage: str | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    error: str | None = None
    attempt: int = 0
    max_attempts: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None

class UploadQueueResponse(BaseModel):
    items: list[UploadQueueItemResponse]

class DocumentActionResponse(BaseModel):
    message: str
    document_id: str = ""
    job_id: str | None = None
    processing_status: str | None = None