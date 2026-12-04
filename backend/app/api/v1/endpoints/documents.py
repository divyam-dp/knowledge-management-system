
import logging
from uuid import uuid4
from pathlib import Path
from datetime import datetime, timezone
from math import ceil

from fastapi import APIRouter, status, UploadFile, File, HTTPException, Query
from fastapi.responses import FileResponse

from app.schemas.documents import (
    DocumentResponse,
    PaginatedDocumentResponse,
)

from app.validators.validators import (
    validate_extension,
    validate_file_signatures,
)

from app.storage import local_storage

from app.repositories.document_repository import (
    create_document,
    get_document_by_id,
    get_documents_by_name,
    get_documents_paginated,
    document_name_exists,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_documents(file: UploadFile = File(...)):
    storage_result = None

    try:
        original_filename = file.filename or ""

        # Validate filename and extension.
        extension = validate_extension(original_filename)

        # Root folder for now. Folder selection will be integrated later.
        folder_id = None

        # Reject duplicate filenames before saving the physical file.
        if await document_name_exists(original_filename, folder_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A document with this filename already exists in this folder",
            )

        # Validate file signature.
        header = await file.read(8)
        validate_file_signatures(extension, header)

        await file.seek(0)

        # Save original file locally.
        storage_result = await local_storage.save_file(file, extension)

        document = {
            "id": str(uuid4()),
            "name": original_filename,
            "description": None,
            "content_type": file.content_type or "application/octet-stream",
            "size": storage_result["size"],
            "folder_id": folder_id,
            "created_at": datetime.now(timezone.utc),
            "created_by": "EMP001",
            "status": "active",
            "storage_filename": storage_result["storage_filename"],
            "storage_path": storage_result["storage_path"],
            "owner_id": "EMP001",
            "is_deleted": False,
        }

        # Save document metadata in MongoDB.
        try:
            saved_document = await create_document(document)

        except Exception:
            # Remove the physical file if MongoDB insertion fails.
            try:
                local_storage.delete_file(
                    storage_result["storage_path"]
                )
            except Exception:
                logger.exception(
                    "Failed to clean up uploaded file after MongoDB insertion failure."
                )

            raise

        return saved_document

    finally:
        await file.close()


@router.get(
    "/by-name",
    response_model=list[DocumentResponse],
    status_code=status.HTTP_200_OK,
)
async def get_documents_by_filename(
    name: str = Query(..., min_length=1),
):
    documents = await get_documents_by_name(name)

    if not documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No documents found with this filename",
        )

    return documents


@router.get(
    "/",
    response_model=PaginatedDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def list_documents(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
):
    result = await get_documents_paginated(page, limit)

    total_pages = ceil(result["total"] / limit)

    return {
        "items": result["items"],
        "pagination": {
            "page": page,
            "limit": limit,
            "total": result["total"],
            "total_pages": total_pages,
        },
    }


@router.get(
    "/download",
    status_code=status.HTTP_200_OK,
)
async def download_document_by_name(
    name: str = Query(..., min_length=1),
):
    documents = await get_documents_by_name(name)

    if not documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    if len(documents) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    "Multiple documents found with this filename. "
                    "Select a document using its ID."
                ),
                "documents": [
                    {
                        "id": document["id"],
                        "name": document["name"],
                        "folder_id": document.get("folder_id"),
                        "created_at": (
                            document["created_at"].isoformat()
                            if isinstance(
                                document.get("created_at"),
                                datetime,
                            )
                            else None
                        ),
                    }
                    for document in documents
                ],
            },
        )

    document = documents[0]

    storage_path = Path(
        document.get("storage_path", "")
    ).resolve()

    storage_root = local_storage.STORAGE_DIR.resolve()

    try:
        storage_path.relative_to(storage_root)

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file not found",
        )

    if not storage_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file not found",
        )

    return FileResponse(
        path=str(storage_path),
        media_type=document.get(
            "content_type",
            "application/octet-stream",
        ),
        filename=document["name"],
    )


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_document(document_id: str):
    document = await get_document_by_id(document_id)

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    return document
