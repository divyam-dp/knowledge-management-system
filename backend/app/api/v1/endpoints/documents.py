from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

from fastapi import APIRouter, Query, status, UploadFile, File, HTTPException

from app.schemas.common import PaginationResponse
from app.schemas.documents import DocumentCreateRequest, DocumentResponse
from app.validators.file_validator import(validate_extension, validate_file_signatures)

router = APIRouter(prefix="/documents", tags=["Documents"])

STORAGE_DIR = Path("storage/documents")
MAX_FILE_SIZE = 100 * 1024 * 1024 #100MB

ALLOWED_EXTENSIONS = [
    ".txt",
    ".md",
    ".pdf",
    ".docx",
    ".xlsx",
    ".csv",
    ".pdf",
    ".json",
    ".jpeg",
    ".jpg",
    ".png",
    
]

@router.post("/upload", 
             response_model=DocumentResponse,
             status_code=status.HTTP_201_CREATED,
)

async def upload_documents(file: UploadFile = File(...)):
    #file name
    if not file.filename:
        raise HTTPException(
            status_code = 400,
            detail = "Filename is required"
        )
    
    original_filename = Path(file.filename).name
    extension = Path(original_filename).suffix.lower()
    
    #validate file extension
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported File Type",
        )
    
    #Read file header, reads first 9 bytes of magic numbers w/o loading full memory
    header = await file.read(8)
    
    #validate actual file bytes
    validate_file_signatures(extension, header)
    
    #Reset file pointer before handling
    await file.seek(0)
    
        
    #Create storage directory
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    
    #generete unique storage name
    storage_filename = f"{uuid4()}{extension}"
    storage_path = STORAGE_DIR / storage_filename
    
    filesize = 0
    
    try:
        with storage_path.open("wb") as destination:
            while True:
                chunk = await file.read(1024*1024)
                
                if not chunk:
                    break
                
                filesize += len(chunk)
                
                if filesize > MAX_FILE_SIZE:
                    raise Exception(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detial="File exceeds maximum aloowed size of 100MB"
                    )
                destination.write(chunk)
                
        if filesize == 0:
            raise Exception(
                status_code = status.HTTP_400_BAD_REQUEST,
                detiail="Empty files are not allowed"
            )
            
    except Exception:
        if storage_path.exists():
            storage_path.unlink
        raise
    finally:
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

    document = {
        "id": str(uuid4()),
        "name": original_filename,
        "description": None,
        "content_type": file.content_type or "application/octet-stream",
        "size": filesize,
        "folder_id": None,
        "created_at": datetime.now(timezone.utc),
        "created_by": "EMP001",
        "status": "active"
    }
    
    return document