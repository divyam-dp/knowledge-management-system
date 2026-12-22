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
    ensure_can_manage_document,
    ensure_can_delete_document,
    ensure_can_restore_document,
    ensure_can_permanently_delete,
    ensure_can_read_document,
    ensure_can_write,
    ensure_can_share_document,
    ensure_can_manage_document_permissions,
)

from app.schemas.documents import (
    DocumentProcessingStatusResponse,
    DocumentResponse,
    PaginatedDocumentResponse,
    DocumentRenameRequest,
    DocumentMoveRequest,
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
)

from app.repositories.document_chunk_repository import (
    delete_document_chunks,
    get_document_chunks,
)

from app.repositories.folder_repository import get_folder_by_id
from app.repositories.processing_job_repository import create_processing_job

from app.repositories.resource_permission_repository import (
    get_resource_permission,
    get_resource_permissions,
    upsert_resource_permission,
    revoke_resource_permission,
)

from app.schemas.resource_permissions import (
    DocumentPermissionGrantRequest,
    DocumentPermissionResponse,
    DocumentPermissionListResponse,
)

from app.repositories.organizations_member_repository import (
    get_membership,
)

from app.repositories.user_repository import get_user_by_id
from app.schemas.users import UserStatus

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

        document = {
            "id": document_id,
            "name": original_filename,
            "description": None,
            "content_type": file.content_type or "application/octet-stream",
            "size": storage_result["size"],
            "folder_id": folder_id,
            "organization_id": organization_id,
            "created_at": datetime.now(timezone.utc),
            "created_by": user_id,
            "status": "active",
            "processing_status": "pending",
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
            await create_processing_job(document_id=document_id)
            logger.info(
            "PROCESSING JOB | CREATED SUCCESSFULLY | DOCUMENT: %s | ID: %s | STATUS: PENDING",
            original_filename,
            document_id,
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
        organization_id=current_user["organization_id"],
    )

    if document is None or document.get("is_deleted", False):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
        
    await ensure_can_read_document(current_user, document)
    
    # Retrieve stored chunks.
    chunks = await get_document_chunks(
        document_id,
        organization_id=current_user["organization_id"],
    )

    return {
        "document_id": document_id,
        "processing_status": document.get("processing_status", "pending"),
        "chunk_count": len(chunks),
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
        organization_id=current_user["organization_id"],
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
        organization_id=organization_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A document with this filename already exists in this folder",
        )

    # Update only the document name in MongoDB.
    updated_document = await rename_document(
        document_id=document_id,
        new_name=request.name,
        organization_id=organization_id,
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
    target_user_id = request.user_id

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

    # 3. Prevent users from granting permissions to themselves.
    if target_user_id == current_user["id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot grant document permissions to yourself.",
        )

    # 4. Verify that the target user belongs to this organization.
    membership = await get_membership(
        organization_id=organization_id,
        user_id=target_user_id,
        active_only=True,
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target user is not an active member of this organization.",
        )

    # 5. Verify that the target user account is active.
    target_user = await get_user_by_id(target_user_id)

    if (
        target_user is None
        or target_user.get("status") != UserStatus.ACTIVE.value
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
