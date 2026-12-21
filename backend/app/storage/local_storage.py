import logging
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

logger = logging.getLogger(__name__)

STORAGE_DIR = Path(__file__).resolve().parent / "documents"
MAX_FILE_SIZE = 100 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


async def save_file(file: UploadFile, extension: str) -> dict:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    extension = extension.lower().strip()
    if extension and not extension.startswith("."):
        extension = f".{extension}"

    if not extension or len(extension) > 20:
        raise HTTPException(status_code=400, detail="Invalid file extension")

    storage_filename = f"{uuid.uuid4().hex}{extension}"
    storage_path = STORAGE_DIR / storage_filename
    total_size = 0

    try:
        with storage_path.open("wb") as destination:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break

                total_size += len(chunk)

                if total_size > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="File exceeds the maximum allowed size of 100 MB",
                    )

                destination.write(chunk)

        if total_size == 0:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file is empty",
            )

        return {
            "storage_path": str(storage_path.resolve()),
            "storage_filename": storage_filename,
            "size": total_size,
        }

    except HTTPException:
        storage_path.unlink(missing_ok=True)
        raise
    except OSError as exc:
        storage_path.unlink(missing_ok=True)
        logger.exception("Failed to save uploaded file")
        raise HTTPException(
            status_code=500,
            detail="Failed to save uploaded file",
        ) from exc
    finally:
        await file.close()


def delete_file(storage_path: str) -> None:
    try:
        target_path = Path(storage_path).resolve()
        storage_root = STORAGE_DIR.resolve()

        if not target_path.is_relative_to(storage_root):
            raise HTTPException(
                status_code=400,
                detail="Invalid storage path",
            )

        target_path.unlink(missing_ok=True)

    except HTTPException:
        raise
    except OSError as exc:
        logger.exception("Failed to delete file")
        raise HTTPException(
            status_code=500,
            detail="Failed to delete stored file",
        ) from exc