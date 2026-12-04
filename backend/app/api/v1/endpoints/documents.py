import logging
from uuid import uuid4
from pathlib import Path
from datetime import datetime, timezone

from fastapi import APIRouter, status, UploadFile, File

from app.schemas.documents import DocumentResponse
from app.validators.validators import(validate_extension, validate_file_signatures)
from app.storage import local_storage
from app.repositories.document_repository import create_document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["Documents"])

# STORAGE_DIR = Path("storage/documents")
# MAX_FILE_SIZE = 100 * 1024 * 1024 #100MB

# ALLOWED_EXTENSIONS = [
#     ".txt", ".md", ".pdf", ".docx", ".xlsx", 
#     ".csv", ".json", ".jpeg", ".jpg", ".png",
# ]

@router.post("/upload", 
             response_model=DocumentResponse,
             status_code=status.HTTP_201_CREATED,
)

async def upload_documents(file: UploadFile = File(...)):
    storage_result = None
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
            "storage_filename": storage_result["storage_filename"],
            "storage_path": storage_result["storage_path"],
            "owner_id": "EMP001",
            "is_deleted": False,
        }

        try:
            saved_document = await create_document(document)
        except Exception:
            try:
                local_storage.delete_file(storage_result["storage_path"])
            except Exception:
                logger.exception(
                    "Failed to clean up uploaded file after MongoDB insertion failure."
                )
            raise

        return saved_document

    finally:
        # Always close uploaded file
        await file.close()
    
