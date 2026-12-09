from uuid import uuid4
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, status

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
):
    parent_folder_id = request.parent_folder_id

    # Validate the parent folder when creating a nested folder.
    if parent_folder_id is not None:
        parent_folder = await get_folder_by_id(parent_folder_id)

        if parent_folder is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent folder not found",
            )

    if await folder_name_exists(
        request.name,
        parent_folder_id,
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
        "created_at": now,
        "updated_at": now,
        "created_by": "EMP001",
        "is_deleted": False,
    }

    return await create_folder(folder)

@router.get(
    "/bin",
    response_model=FolderListResponse,
)
async def list_deleted_folders():
    folders = await get_deleted_folders()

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
):
    folders = await get_folders(parent_folder_id)

    return {
        "items": folders,
        "total": len(folders),
    }


@router.get(
    "/{folder_id}",
    response_model=FolderResponse,
    status_code=status.HTTP_200_OK,
)
async def get_folder_details(folder_id: str):

    folder = await get_folder_by_id(folder_id)

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    return folder

@router.patch(
    "/{folder_id}/rename",
    response_model=FolderResponse,
    status_code=status.HTTP_200_OK,
)
async def rename_existing_folder(
    folder_id: str,
    request: FolderRenameRequest,
):
    folder = await get_folder_by_id(folder_id)

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )
        
    if folder["name"] != request.name:
        if await folder_name_exists(
            request.name,
            folder["parent_folder_id"],
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A folder with this name already exists under this parent",
            )

    updated_folder = await rename_folder(
        folder_id,
        request.name,
    )
    return updated_folder

@router.get(
    "/{folder_id}/contents",
    status_code=status.HTTP_200_OK,
)
async def get_folder_contents_endpoint(folder_id: str):
    folder = await get_folder_by_id(folder_id)

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    contents = await get_folder_contents(folder_id)

    return {
        "folder": folder,
        **contents,
    }
    

@router.delete(
    "/{folder_id}",
    status_code=status.HTTP_200_OK,
)
async def delete_folder(folder_id: str):
    # Verify that the folder exists and is active.
    folder = await get_folder_by_id(folder_id)

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Folder not found",
        )

    # Prevent deletion if active documents exist.
    if await folder_has_documents(folder_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder contains documents. Move or delete them first.",
        )

    # Prevent deletion if active child folders exist.
    if await folder_has_child_folders(folder_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder contains child folders. Move or delete them first.",
        )

    # Soft-delete the empty folder.
    deleted_folder = await soft_delete_folder(folder_id)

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
async def restore_deleted_folder(folder_id: str):
    folder = await restore_folder(folder_id)

    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder cannot be restored. Check retention, parent folder, or duplicate name.",
        )

    return folder


@router.delete("/bin/{folder_id}/permanent")
async def permanently_delete_folder_endpoint(folder_id: str):
    deleted = await permanently_delete_folder(folder_id)

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Folder cannot be permanently deleted. Check its contents and retention period.",
        )

    return {
        "message": "Folder permanently deleted",
        "folder_id": folder_id,
    }