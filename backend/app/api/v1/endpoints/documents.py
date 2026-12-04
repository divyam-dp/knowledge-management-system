from uuid import uuid4
from pathlib import Path
from datetime import datetime, timezone

from fastapi import APIRouter, Query, status, UploadFile, File, HTTPException

from app.schemas.common import PaginationResponse
from app.schemas.documents import DocumentCreateRequest, DocumentResponse
from app.validators.validators import(validate_extension, validate_file_signatures)
from app.storage import local_storage

router = APIRouter(prefix="/documents", tags=["Documents"])

STORAGE_DIR = Path("storage/documents")
MAX_FILE_SIZE = 100 * 1024 * 1024 #100MB

ALLOWED_EXTENSIONS = [
    ".txt", ".md", ".pdf", ".docx", ".xlsx", 
    ".csv", ".json", ".jpeg", ".jpg", ".png",
]

@router.post("/upload", 
             response_model=DocumentResponse,
             status_code=status.HTTP_201_CREATED,
)

async def upload_documents(file: UploadFile = File(...)):

    try:
        # 1. Validate filename and extension
        original_filename = file.filename or ""
        extension = validate_extension(original_filename)

        # 2. Read first 8 bytes for signature validation
        header = await file.read(8)

        # 3. Validate actual file content
        validate_file_signatures(extension, header)

        # 4. Reset file pointer before storage
        await file.seek(0)

        # 5. Save file through local storage service
        storage_result = await local_storage.save_file(
            file,
            extension,
        )

        # 6. Construct temporary document metadata
        document = {
            "id": str(uuid4()),
            "name": original_filename,
            "description": None,
            "content_type": file.content_type or "application/octet-stream",
            "size": storage_result["size"],
            "folder_id": None,
            "created_at": datetime.now(timezone.utc),
            "created_by": "EMP001",
            "status": "active",
        }

        return document

    finally:
        # Always close uploaded file
        await file.close()


# @router.get("", response_model = PaginationResponse)
# def list_documents(
#     page: int = Query(1, ge=1),
#     limit: int = Query(20, ge=1, le=100),
# ):
#     return{
#         "items": [],
#         "page": page,
#         "limit": limit,
#         "total": 0,
#         "total_pages": 0,
#     }
    
# def create_documents(payload:DocumentCreateRequest):
#     document = {
#         "id": str(uuid4()),
#         "name": original_filename,
#         "description": None,
#         "content_type": file.content_type or "application/octet-stream",
#         "size": filesize,
#         "folder_id": None,
#         "created_at": datetime.now(timezone.utc),
#         "created_by": "EMP001",
#         "status": "active"
#     }
    
#     return document