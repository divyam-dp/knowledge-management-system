from uuid import uuid4
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.dependencies import get_current_user
from app.core.permissions import (
    get_document_access_levels,
    ensure_can_read_folder,
    ensure_can_manage_folder,
    can_manage_owned_resource,
    ensure_can_permanently_delete,
    ensure_can_write,
)

from app.schemas.folders import (
    FolderCreateRequest,
    FolderResponse,
    FolderListResponse,
    FolderRenameRequest,
)

from app.repositories.folder_repository import (
    create_folder,
    get_folders,
    folder_name_exists,
    get_folder_by_id,
    get_deleted_folder_by_id,
    rename_folder,
    get_folder_contents,
    folder_has_documents,
    folder_has_child_folders,
    soft_delete_folder,
    get_deleted_folders,
    restore_folder,
    permanently_delete_folder,
)


router = APIRouter(
    prefix="/folders",
    tags=["Folders"],
)


@router.post(
    "/",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_new_folder(
    request: FolderCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    ensure_can_write(current_user)

    organization_id = current_user["organization_id"]
    user_id = current_user["id"]
    parent_folder_id = request.parent_folder_id

    # Validate the parent folder when creating a nested folder.
    if parent_folder_id is not None:
        parent_folder = await get_folder_by_id(
            parent_folder_id,
            organization_id=organization_id,
        )

        if parent_folder is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent folder not found",
            )

        ensure_can_manage_folder(current_user, parent_folder)

    if await folder_name_exists(
        request.name,
        parent_folder_id,
        organization_id=organization_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A folder with this name already exists under this parent",
        )

    now = datetime.now(timezone.utc)

    folder = {
        "id": str(uuid4()),
        "name": request.name,
        "parent_folder_id": parent_folder_id,
        "organization_id": organization_id,
        "created_at": now,
        "updated_at": now,
        "created_by": user_id,
        "owner_id": user_id,
        "is_deleted": False,
    }

    return await create_folder(folder)

@router.get(
    "/bin",
    response_model=FolderListResponse,
)
async def list_deleted_folders(
    current_user: dict = Depends(get_current_user),
):
    folders = await get_deleted_folders(
        organization_id=current_user["organization_id"],
    )
    folders = [
        folder
        for folder in folders
        if can_manage_owned_resource(current_user, folder)
    ]

    return {
        "items": folders,
        "total": len(folders),
    }

@router.get(
    "/",
    response_model=FolderListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_folders(
    parent_folder_id: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    folders = await get_folders(
        parent_folder_id,
        organization_id=current_user["organization_id"],
    )
    folders = [
        folder
        for folder in folders
        if can_manage_owned_resource(current_user, folder)
    ]

    return {
        "items": folders,
        "total": len(folders),
    }


@router.get(
    "/{folder_id}",
    response_model=FolderResponse,
    status_code=status.HTTP_200_OK,
)
async def get_folder_details(
    folder_id: str,
    current_user: dict = Depends(get_current_user),
):

    folder = await get_folder_by_id(
        folder_id,
        organization_id=current_user["organization_id"],
    )

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    ensure_can_read_folder(current_user, folder)

    return folder

@router.patch(
    "/{folder_id}/rename",
    response_model=FolderResponse,
    status_code=status.HTTP_200_OK,
)
async def rename_existing_folder(
    folder_id: str,
    request: FolderRenameRequest,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    folder = await get_folder_by_id(
        folder_id,
        organization_id=organization_id,
    )

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    ensure_can_manage_folder(current_user, folder)

    if folder["name"] != request.name:
        if await folder_name_exists(
            request.name,
            folder["parent_folder_id"],
            organization_id=organization_id,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A folder with this name already exists under this parent",
            )

    updated_folder = await rename_folder(
        folder_id,
        request.name,
        organization_id=organization_id,
    )
    return updated_folder

@router.get(
    "/{folder_id}/contents",
    status_code=status.HTTP_200_OK,
)
async def get_folder_contents_endpoint(
    folder_id: str,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    folder = await get_folder_by_id(
        folder_id,
        organization_id=organization_id,
    )

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    ensure_can_read_folder(current_user, folder)

    contents = await get_folder_contents(
        folder_id,
        organization_id=organization_id,
    )
    child_folders = [
        child
        for child in contents.get("child_folders", [])
        if can_manage_owned_resource(current_user, child)
    ]
    documents = contents.get("documents", [])
    access_levels = await get_document_access_levels(
        current_user=current_user,
        documents=documents,
    )
    visible_documents = [
        document
        for document in documents
        if access_levels.get(
            str(document.get("id") or document.get("_id"))
        )
        in {"owner", "admin", "member", "viewer"}
    ]

    return {
        "folder": folder,
        **contents,
        "child_folders": child_folders,
        "total_folders": len(child_folders),
        "documents": visible_documents,
        "total_documents": len(visible_documents),
    }
    

@router.delete(
    "/{folder_id}",
    status_code=status.HTTP_200_OK,
)
async def delete_folder(
    folder_id: str,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    # Verify that the folder exists and is active.
    folder = await get_folder_by_id(
        folder_id,
        organization_id=organization_id,
    )

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    ensure_can_manage_folder(current_user, folder)

    # Prevent deletion if active documents exist.
    if await folder_has_documents(folder_id, organization_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder contains documents. Move or delete them first.",
        )

    # Prevent deletion if active child folders exist.
    if await folder_has_child_folders(folder_id, organization_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder contains child folders. Move or delete them first.",
        )

    # Soft-delete the empty folder.
    deleted_folder = await soft_delete_folder(
        folder_id,
        deleted_by=current_user["id"],
        organization_id=organization_id,
    )

    if deleted_folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder could not be deleted",
        )

    return {
        "message": "Folder moved to bin successfully",
        "folder_id": deleted_folder["id"],
        "deleted_at": deleted_folder["deleted_at"],
    }



@router.post(
    "/bin/{folder_id}/restore",
    response_model=FolderResponse,
)
async def restore_deleted_folder(
    folder_id: str,
    current_user: dict = Depends(get_current_user),
):
    organization_id = current_user["organization_id"]

    deleted_folder = await get_deleted_folder_by_id(
        folder_id,
        organization_id=organization_id,
    )

    if deleted_folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Deleted folder not found in bin",
        )

    ensure_can_manage_folder(current_user, deleted_folder)

    folder = await restore_folder(
        folder_id,
        organization_id=organization_id,
    )

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder cannot be restored. Check retention, parent folder, or duplicate name.",
        )

    return folder


@router.delete("/bin/{folder_id}/permanent")
async def permanently_delete_folder_endpoint(
    folder_id: str,
    current_user: dict = Depends(get_current_user),
):
    ensure_can_permanently_delete(current_user)

    deleted = await permanently_delete_folder(
        folder_id,
        organization_id=current_user["organization_id"],
    )

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder cannot be permanently deleted. Check its contents and retention period.",
        )

    return {
        "message": "Folder permanently deleted",
        "folder_id": folder_id,
    }
