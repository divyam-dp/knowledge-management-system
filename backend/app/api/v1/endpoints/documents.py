import logging
from uuid import UUID, uuid4
from pathlib import Path
from datetime import datetime, timezone
from math import ceil

from fastapi import (
    APIRouter,
    Depends,
    status,
    UploadFile,
    File,
    HTTPException,
    Query,
)
from fastapi.responses import FileResponse

from app.core.dependencies import get_current_user
from app.core.permissions import (
    ensure_can_manage_folder,
    ensure_can_manage_document,
    ensure_can_delete_document,
    ensure_can_restore_document,
    ensure_can_permanently_delete,
    ensure_can_read_document,
    ensure_can_write,
    ensure_can_share_document,
    ensure_can_manage_document_permissions,
    require_roles,
)

from app.schemas.documents import (
    DocumentProcessingStatusResponse,
    DocumentResponse,
    PaginatedDocumentResponse,
    DocumentRenameRequest,
    DocumentMoveRequest,
    UploadQueueResponse,
    UploadQueueItemResponse,
    DocumentActionResponse,
)

from app.validators.validators import (
    validate_extension,
    validate_file_signatures,
)

from app.storage import local_storage

from app.repositories.document_repository import (
    create_document,
    delete_document_metadata,
    get_document_by_id,
    get_documents_by_name,
    get_documents_paginated,
    document_name_exists,
    rename_document,
    move_document,
    soft_delete_document,
    get_deleted_documents_paginated,
    get_deleted_documents_by_name,
    get_deleted_document_by_id,
    restore_document as restore_document_repository,
    permanently_delete_document as permanently_delete_document_repository,
    set_document_processing_state,
    get_documents_by_ids,
)

from app.repositories.document_chunk_repository import (
    delete_document_chunks,
    count_document_chunks,
)

from app.repositories.folder_repository import get_folder_by_id
from app.repositories.processing_job_repository import (
    create_processing_job,
    get_job_for_document,
    list_processing_jobs_for_user,
    cancel_processing_job,
    cancel_processing_jobs_for_organization,
    request_job_retry,
)

from app.repositories.resource_permission_repository import (
    get_resource_permission,
    get_resource_permissions,
    upsert_resource_permission,
    revoke_resource_permission,
    list_active_permissions_for_user,
)

from app.schemas.resource_permissions import (
    DocumentPermissionGrantRequest,
    DocumentPermissionResponse,
    DocumentPermissionListResponse,
)

from app.repositories.organizations_member_repository import (
    get_active_membership_by_user,
    get_membership,
)

from app.repositories.user_repository import get_user_by_email, get_user_by_id
from app.schemas.users import UserStatus
from app.schemas.organizations import OrgRole
from app.services.document_sharing_service import (
    list_organization_sharing_activity,
    list_shared_documents,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)

# 1. UPLOAD DOCUMENT
@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_documents(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    ensure_can_write(current_user)

    storage_result = None
    saved_document = None
    document_id = str(uuid4())

    organization_id = current_user["organization_id"]
    user_id = current_user["id"]

    try:
        original_filename = file.filename or ""

        # Validate filename and extension.
        extension = validate_extension(original_filename)

        # Root folder for now.
        folder_id = None

        # Reject duplicate filenames within the organization.
        if await document_name_exists(
            original_filename,
            folder_id,
            organization_id=organization_id,
        ):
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

        now = datetime.now(timezone.utc)
        document = {
            "id": document_id,
            "name": original_filename,
            "description": None,
            "content_type": file.content_type or "application/octet-stream",
            "size": storage_result["size"],
            "folder_id": folder_id,
            "organization_id": organization_id,
            "created_at": now,
            "created_by": user_id,
            "status": "active",
            "processing_status": "queued",
            "processing_stage": "queued",
            "processing_progress": None,
            "processing_error": None,
            "processing_job_id": None,
            "processing_started_at": None,
            "processing_completed_at": None,
            "storage_filename": storage_result["storage_filename"],
            "storage_path": storage_result["storage_path"],
            "owner_id": user_id,
            "uploaded_by": user_id,
            "is_deleted": False,
        }

        # Step 1: Save document metadata.
        try:
            saved_document = await create_document(document)
            logger.info(
                "DOCUMENT UPLOAD | %s | ID: %s | METADATA SAVED SUCCESSFULLY",
                original_filename,
                document_id,
            )
        except Exception:
            try:
                local_storage.delete_file(storage_result["storage_path"])
            except Exception:
                logger.exception(
                    "Failed to clean up physical file after metadata insertion failure."
                )
            raise

        # Step 2: Create a background processing job.
        try:
            job = await create_processing_job(
                document_id=document_id,
                organization_id=organization_id,
                created_by=user_id,
            )
            await set_document_processing_state(
                document_id,
                organization_id=organization_id,
                status="queued",
                stage="queued",
                job_id=job["id"],
            )
            saved_document["processing_job_id"] = job["id"]
            saved_document["processing_status"] = "queued"
            saved_document["processing_stage"] = "queued"
            logger.info(
                "PROCESSING JOB | CREATED SUCCESSFULLY | DOCUMENT: %s | ID: %s | JOB: %s",
                original_filename,
                document_id,
                job["id"],
            )
        except Exception as exc:
            logger.exception(
                "Failed to create processing job for document %s.",
                document_id,
            )

            # Roll back document metadata.
            try:
                await delete_document_metadata(document_id)
            except Exception:
                logger.exception(
                    "Failed to roll back document metadata for %s.",
                    document_id,
                )

            # Roll back physical file.
            try:
                local_storage.delete_file(storage_result["storage_path"])
            except Exception:
                logger.exception(
                    "Failed to clean up physical file for document %s.",
                    document_id,
                )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Document upload could not be queued for processing.",
            ) from exc

        return saved_document

    finally:
        await file.close()

# 2. LIST ACTIVE DOCUMENTS
@router.get(
    "/",
    response_model=PaginatedDocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def list_documents(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    result = await get_documents_paginated(
        page,
        limit,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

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


@router.get("/shared", status_code=status.HTTP_200_OK)
async def list_shared_documents_for_user(
    current_user: dict = Depends(get_current_user),
):
    return await list_shared_documents(
        user_id=current_user["id"],
        recipient_organization_id=current_user["organization_id"],
    )


@router.get(
    "/sharing-activity",
    status_code=status.HTTP_200_OK,
)
async def get_sharing_activity(
    current_user: dict = Depends(
        require_roles(OrgRole.OWNER, OrgRole.ADMIN)
    ),
):
    return await list_organization_sharing_activity(
        current_user["organization_id"]
    )


# 3. ACTIVE DOCUMENT SEARCH BY NAME
@router.get(
    "/by-name",
    response_model=list[DocumentResponse],
    status_code=status.HTTP_200_OK,
)
async def get_documents_by_filename(
    name: str = Query(..., min_length=1),
    current_user: dict = Depends(get_current_user),
):
    documents = await get_documents_by_name(
        name,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

    if not documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No documents found with this filename",
        )

    return documents

# 4. DOCUMENT BIN - PAGINATED LIST
@router.get(
    "/bin",
    status_code=status.HTTP_200_OK,
)
async def list_deleted_documents(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    result = await get_deleted_documents_paginated(
        page,
        limit,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
)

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

# 5. DOCUMENT BIN - SEARCH BY NAME
@router.get(
    "/bin/by-name",
    status_code=status.HTTP_200_OK,
)
async def get_deleted_documents_by_filename(
    name: str = Query(..., min_length=1),
    current_user: dict = Depends(get_current_user),
):
    documents = await get_deleted_documents_by_name(
        name,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

    if not documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No deleted documents found with this filename",
        )

    return documents

# 6. DOCUMENT BIN - GET DELETED DOCUMENT BY ID
@router.get(
    "/bin/{document_id}",
    status_code=status.HTTP_200_OK,
)
async def get_deleted_document_details(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    document = await get_deleted_document_by_id(
        document_id,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deleted document not found in bin",
        )

    await ensure_can_read_document(current_user, document)

    return document

@router.get(
    "/upload-queue",
    response_model=UploadQueueResponse,
    status_code=status.HTTP_200_OK,
)
async def get_upload_queue(
    limit: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    jobs = await list_processing_jobs_for_user(
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        limit=limit,
    )
    document_ids = [job["document_id"] for job in jobs if job.get("document_id")]
    docs = await get_documents_by_ids(
        document_ids,
        organization_id=current_user["organization_id"],
    )
    docs_by_id = {doc["id"]: doc for doc in docs}
    items = []
    for job in jobs:
        doc = docs_by_id.get(job.get("document_id"))
        if not doc:
            continue
        items.append(
            {
                "document_id": doc["id"],
                "job_id": job.get("id"),
                "filename": doc.get("name", "Unknown document"),
                "folder_id": doc.get("folder_id"),
                "status": job.get("status") or doc.get("processing_status", "pending"),
                "stage": job.get("stage") or doc.get("processing_stage"),
                "progress": doc.get("processing_progress"),
                "error": job.get("last_error") or doc.get("processing_error"),
                "attempt": int(job.get("attempts") or 0),
                "max_attempts": int(job.get("max_attempts") or 0),
                "created_at": job.get("created_at"),
                "updated_at": job.get("updated_at"),
                "started_at": job.get("started_at"),
                "completed_at": job.get("completed_at"),
                "cancelled_at": job.get("cancelled_at"),
            }
        )
    return {"items": items}


@router.get(
    "/{document_id}/processing-status",
    response_model=DocumentProcessingStatusResponse,
    status_code=status.HTTP_200_OK,
)
async def get_document_processing_status(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    # Retrieve document metadata.
    document = await get_document_by_id(
        document_id,
    )

    if document is None or document.get("is_deleted", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    await ensure_can_read_document(current_user, document)
    job = await get_job_for_document(
        document_id,
        organization_id=document["organization_id"],
    )

    # Retrieve stored chunks.
    chunk_count = await count_document_chunks(
        document_id,
        organization_id=document["organization_id"],
    )

    return {
        "document_id": document_id,
        "processing_status": (job or {}).get("status") or document.get("processing_status", "pending"),
        "processing_stage": (job or {}).get("stage") or document.get("processing_stage"),
        "processing_progress": document.get("processing_progress"),
        "processing_error": (job or {}).get("last_error") or document.get("processing_error"),
        "processing_job_id": (job or {}).get("id") or document.get("processing_job_id"),
        "chunk_count": chunk_count,
    }


@router.post(
    "/{document_id}/processing/cancel",
    response_model=DocumentActionResponse,
    status_code=status.HTTP_200_OK,
)
async def cancel_document_processing(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    document = await get_document_by_id(
        document_id,
    )
    if document is None or document.get("is_deleted", False):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    await ensure_can_manage_document(current_user, document)

    job = await get_job_for_document(document_id, organization_id=current_user["organization_id"])
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No processing job found for this document")
    cancelled = await cancel_processing_job(job["id"], organization_id=current_user["organization_id"])
    if cancelled is None:
        # Idempotent: if already terminal, return current state.
        job = await get_job_for_document(document_id, organization_id=current_user["organization_id"])
        return {
            "message": "Processing job is not cancellable in its current state.",
            "document_id": document_id,
            "job_id": (job or {}).get("id"),
            "processing_status": (job or {}).get("status"),
        }

    await set_document_processing_state(
        document_id,
        organization_id=current_user["organization_id"],
        status="cancelled",
        stage="cancelled",
        job_id=cancelled["id"],
        completed_at=datetime.now(timezone.utc),
    )
    return {
        "message": "Processing cancelled.",
        "document_id": document_id,
        "job_id": cancelled["id"],
        "processing_status": "cancelled",
    }


@router.post(
    "/processing/cancel-queue",
    response_model=DocumentActionResponse,
    status_code=status.HTTP_200_OK,
)
async def cancel_processing_queue(
    current_user: dict = Depends(
        require_roles(
            OrgRole.OWNER,
            OrgRole.ADMIN,
        )
    ),
):
    """Cancel all cancellable processing jobs for the current organization's queue.

    Intended for the frontend "clear queue" action. Cancels pending, queued,
    retrying, and actively-processing jobs owned by the organization.
    """
    organization_id = current_user["organization_id"]
    cancelled_count = await cancel_processing_jobs_for_organization(
        organization_id,
        reason="Cancelled by user via queue",
    )
    return {
        "message": f"Cancelled {cancelled_count} queued processing job(s).",
        "document_id": "",
        "job_id": None,
        "processing_status": "cancelled",
    }


@router.post(
    "/{document_id}/processing/retry",
    response_model=DocumentActionResponse,
    status_code=status.HTTP_200_OK,
)
async def retry_document_processing(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    document = await get_document_by_id(
        document_id,
        organization_id=current_user["organization_id"],
    )
    if document is None or document.get("is_deleted", False):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    await ensure_can_manage_document(current_user, document)

    job = await get_job_for_document(document_id, organization_id=current_user["organization_id"])
    if not job:
        # Create a fresh job if missing.
        job = await create_processing_job(
            document_id=document_id,
            organization_id=current_user["organization_id"],
            created_by=current_user["id"],
        )
    else:
        retried = await request_job_retry(job["id"], organization_id=current_user["organization_id"])
        if retried is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only failed or cancelled jobs can be retried.")
        job = retried

    await set_document_processing_state(
        document_id,
        organization_id=current_user["organization_id"],
        status="queued",
        stage="queued",
        progress=0,
        error=None,
        job_id=job["id"],
        reset_timestamps=True,
    )
    return {
        "message": "Processing queued for retry.",
        "document_id": document_id,
        "job_id": job["id"],
        "processing_status": "queued",
    }

# 6. DOWNLOAD ACTIVE DOCUMENT BY NAME
@router.get(
    "/download",
    status_code=status.HTTP_200_OK,
)
async def download_document_by_name(
    name: str = Query(..., min_length=1),
    current_user: dict = Depends(get_current_user),
):
    documents = await get_documents_by_name(
        name,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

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
    
    await ensure_can_read_document(current_user, document)

    stored_path = document.get("storage_path")

    if not stored_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file not found",
        )

    storage_path = Path(stored_path).resolve()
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

# 7. DOWNLOAD ACTIVE DOCUMENT BY ID
@router.get(
    "/{document_id}/download",
    status_code=status.HTTP_200_OK,
)
async def download_document_by_id(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):

    document = await get_document_by_id(
        document_id,
    )
    

    if document is None or document.get("is_deleted", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    await ensure_can_read_document(current_user, document)
    
    stored_path = document.get("storage_path")

    if not stored_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored file not found",
        )

    storage_path = Path(stored_path).resolve()
    storage_root = local_storage.STORAGE_DIR.resolve()

    # Prevent access outside the configured storage directory.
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

# 8. RENAME ACTIVE DOCUMENT BY NAME
@router.patch(
    "/by-name/rename",
    response_model=DocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def rename_document_by_filename(
    name: str = Query(..., min_length=1),
    request: DocumentRenameRequest = ...,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    # Find the active document using its current filename.
    documents = await get_documents_by_name(
        name,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )
    direct_permissions = await list_active_permissions_for_user(
        current_user["id"],
        current_user["organization_id"],
    )
    editable_external_ids = [
        permission["resource_id"]
        for permission in direct_permissions
        if permission.get("organization_id")
        != current_user["organization_id"]
        and permission.get("permission") in {"admin", "member"}
    ]
    if editable_external_ids:
        external_documents = await get_documents_by_ids(editable_external_ids)
        permission_by_id = {
            permission["resource_id"]: permission
            for permission in direct_permissions
            if permission.get("resource_id")
        }
        documents.extend(
            document
            for document in external_documents
            if document.get("name") == name
            and document.get("is_deleted") is not True
            and document.get("organization_id")
            == permission_by_id.get(document["id"], {}).get("organization_id")
        )
    documents = list(
        {document["id"]: document for document in documents}.values()
    )

    if not documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Do not arbitrarily rename when filenames are ambiguous.
    if len(documents) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Multiple documents found with this filename. "
                "Use a unique filename before renaming."
            ),
        )

    document = documents[0]

    await ensure_can_manage_document(current_user, document)

    document_id = document["id"]

    # Validate the new filename.
    old_extension = Path(document["name"]).suffix.lower()
    new_extension = validate_extension(request.name)

    if old_extension != new_extension:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Changing a document's file extension is not allowed",
        )

    # Check for duplicate names in the same folder.
    if await document_name_exists(
        filename=request.name,
        folder_id=document.get("folder_id"),
        exclude_document_id=document_id,
        organization_id=document["organization_id"],
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A document with this filename already exists in this folder",
        )

    # Update only the document name in MongoDB.
    updated_document = await rename_document(
        document_id=document_id,
        new_name=request.name,
        organization_id=document["organization_id"],
    )

    if updated_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    return updated_document

# 9. SOFT DELETE - MOVE DOCUMENT TO BIN
@router.delete(
    "/{document_id}",
    status_code=status.HTTP_200_OK,
)
async def delete_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    document = await get_document_by_id(
        document_id,
        organization_id=organization_id,
    )

    if document is None or document.get("is_deleted", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active document not found",
        )

    await ensure_can_delete_document(current_user, document)

    deleted_document = await soft_delete_document(
        document_id,
        deleted_by=current_user["id"],
        organization_id=organization_id,
    )

    if deleted_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active document not found",
        )

    # Cancel any in-flight processing so a worker cannot reindex a deleted doc.
    job = await get_job_for_document(document_id, organization_id=organization_id)
    if job:
        await cancel_processing_job(job["id"], organization_id=organization_id)
        await set_document_processing_state(
            document_id,
            organization_id=organization_id,
            status="cancelled",
            stage="cancelled",
            job_id=job.get("id"),
            completed_at=datetime.now(timezone.utc),
        )

    return {
        "message": "Document moved to bin successfully",
        "document_id": deleted_document["id"],
        "deleted_at": deleted_document["deleted_at"],
    }

# 10. RESTORE DOCUMENT FROM BIN BY NAME
@router.post(
    "/bin/by-name/restore",
    status_code=status.HTTP_200_OK,
)
async def restore_document_from_bin_by_name(
    name: str = Query(..., min_length=1),
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    documents = await get_deleted_documents_by_name(
        name,
        organization_id=current_user["organization_id"],
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

    if not documents:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No deleted document found with this filename",
        )

    if len(documents) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    "Multiple deleted documents have this filename. "
                    "Restoration is ambiguous."
                ),
                "documents": [
                    {
                        "name": document["name"],
                        "folder_id": document.get("folder_id"),
                        "deleted_at": document.get("deleted_at"),
                    }
                    for document in documents
                ],
            },
        )

    document = documents[0]

    await ensure_can_restore_document(current_user, document)

    result = await restore_document_repository(
        document["id"],
        organization_id=organization_id,
    )

    if result["status"] == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found in bin",
        )

    if result["status"] == "conflict":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Document could not be restored due to a filename "
                "conflict or concurrent modification"
            ),
        )

    if result["status"] == "expired":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Document retention period has expired.",
        )

    if result["status"] != "restored":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unexpected document restoration result.",
        )

    restored_document = result["document"]

    return {
        "message": "Document restored successfully",
        "name": restored_document["name"],
        "folder_id": restored_document.get("folder_id"),
    }

# 11. PERMANENTLY DELETE DOCUMENT FROM BIN BY ID
@router.delete(
    "/bin/{document_id}/permanent",
    status_code=status.HTTP_200_OK,
)

async def permanently_delete_document_from_bin(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    ensure_can_permanently_delete(current_user)

    organization_id = current_user["organization_id"]

    try:
        document_id = str(UUID(document_id))
    except (AttributeError, TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="document_id must be a valid UUID.",
        )

    document = await get_deleted_document_by_id(
        document_id,
        organization_id=organization_id,
        user_id=current_user["id"],
        user_role=current_user["role"],
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deleted document not found",
        )

    resolved_document_id = document["id"]

    # Cancel any in-flight processing before permanent deletion.
    job = await get_job_for_document(
        resolved_document_id,
        organization_id=organization_id,
    )
    if job:
        await cancel_processing_job(job["id"], organization_id=organization_id)

    result = await permanently_delete_document_repository(
        resolved_document_id,
        organization_id=organization_id,
    )

    if result["status"] == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found in bin",
        )

    if result["status"] == "missing_path":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Document storage path is missing",
        )

    if result["status"] == "missing_organization":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Document organization information is missing",
        )

    if result["status"] == "storage_error":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Physical file deletion failed",
        )

    if result["status"] == "cleanup_pending":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database cleanup is pending. Please retry shortly.",
            headers={"Retry-After": "30"},
        )

    if result["status"] == "conflict":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is being modified. Please retry.",
        )

    if result["status"] != "deleted":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unexpected permanent deletion result",
        )

    return {
        "message": "Document permanently deleted successfully",
        "name": result["name"],
        "id": resolved_document_id,
    }

@router.patch(
    "/{document_id}/move",
    response_model=DocumentResponse,
    status_code=status.HTTP_200_OK,
)
async def move_existing_document(
    document_id: str,
    request: DocumentMoveRequest,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    # Find the document.
    document = await get_document_by_id(
        document_id,
        organization_id=organization_id,
    )

    if document is None or document.get("is_deleted", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active document not found",
        )

    await ensure_can_manage_document(current_user, document)

    destination_folder_id = request.folder_id
    current_folder_id = document.get("folder_id")

    # Validate destination folder.
    if destination_folder_id is not None:
        destination_folder = await get_folder_by_id(
            destination_folder_id,
            organization_id=organization_id,
        )

        if destination_folder is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Destination folder not found",
            )
        ensure_can_manage_folder(current_user, destination_folder)

    # No operation needed if the document is already there.
    if current_folder_id == destination_folder_id:
        return document

    # Prevent duplicate filenames in the destination folder.
    if await document_name_exists(
        filename=document["name"],
        folder_id=destination_folder_id,
        exclude_document_id=document_id,
        organization_id=organization_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A document with this filename already exists in the destination folder",
        )

    # Perform the move.
    updated_document = await move_document(
        document_id=document_id,
        destination_folder_id=destination_folder_id,
        organization_id=organization_id,
    )

    if updated_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document could not be moved",
        )

    return updated_document


# 12. GRANT OR UPDATE DOCUMENT PERMISSION
@router.post(
    "/{document_id}/permissions",
    response_model=DocumentPermissionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def grant_document_permission(
    document_id: str,
    request: DocumentPermissionGrantRequest,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    # 1. Retrieve the active document.
    document = await get_document_by_id(
        document_id,
        organization_id=organization_id,
    )

    if document is None or document.get("is_deleted", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active document not found.",
        )

    # 2. Authorize the grant operation.
    await ensure_can_share_document(
        current_user,
        document,
        request.permission,
    )

    target_user = (
        await get_user_by_email(str(request.recipient_email))
        if request.recipient_email is not None
        else await get_user_by_id(request.user_id or "")
    )
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "The recipient must register before you can share "
                "a document with them."
            ),
        )
    target_user_id = target_user["id"]

    # 3. Prevent users from granting permissions to themselves.
    if target_user_id == current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot grant document permissions to yourself.",
        )

    # 4. Require the registered recipient to have an active organization.
    membership = await get_active_membership_by_user(target_user_id)

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The recipient must join an organization before "
                "receiving shared documents."
            ),
        )

    # 5. Verify that the target user account is active.
    if (
        target_user.get("status") != UserStatus.ACTIVE.value
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target user account is not active.",
        )

    # 6. Create or update the permission record.
    permission_record = await upsert_resource_permission(
        resource_id=document_id,
        organization_id=organization_id,
        user_id=target_user_id,
        permission=request.permission,
        granted_by=current_user["id"],
        recipient_organization_id=membership["organization_id"],
        recipient_email=target_user.get("email"),
    )

    return permission_record


# 13. LIST DOCUMENT PERMISSIONS
@router.get(
    "/{document_id}/permissions",
    response_model=DocumentPermissionListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_document_permissions(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    # 1. Retrieve the document.
    document = await get_document_by_id(
        document_id,
        organization_id=organization_id,
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    # 2. Verify permission-management access.
    await ensure_can_manage_document_permissions(
        current_user,
        document,
    )

    # 3. Retrieve explicit document ACL records.
    permissions = await get_resource_permissions(
        resource_id=document_id,
        organization_id=organization_id,
    )

    return {
        "items": permissions,
    }


# 14. REVOKE DOCUMENT PERMISSION
@router.delete(
    "/{document_id}/permissions/{user_id}",
    status_code=status.HTTP_200_OK,
)
async def revoke_document_permission(
    document_id: str,
    user_id: str,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    # 1. Retrieve the document.
    document = await get_document_by_id(
        document_id,
        organization_id=organization_id,
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    # 2. Verify permission-management access.
    await ensure_can_manage_document_permissions(
        current_user,
        document,
    )

    # 3. Revoke the target user's explicit permission.
    revoked = await revoke_resource_permission(
        resource_id=document_id,
        user_id=user_id,
        organization_id=organization_id,
        revoked_by=current_user["id"],
    )

    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document permission not found.",
        )

    return {
        "message": "Document permission revoked successfully.",
        "document_id": document_id,
        "user_id": user_id,
    }
