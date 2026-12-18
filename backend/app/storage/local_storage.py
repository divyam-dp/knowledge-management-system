
from pathlib import Path
from uuid import uuid4
from fastapi import HTTPException, UploadFile, status

STORAGE_DIR = Path(__file__).resolve().parent / "documents"

MAX_FILE_SIZE = 100 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024

async def save_file(file: UploadFile, extension: str) -> dict:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    storage_filename = f"{uuid4()}{extension}"
    storage_path = STORAGE_DIR / storage_filename

    filesize = 0

    try:
        with storage_path.open("wb") as destination:
            while chunk := await file.read(CHUNK_SIZE):
                filesize += len(chunk)

                if filesize > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="File exceeds maximum allowed size of 100 MB",
                    )

                destination.write(chunk)

        if filesize == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Empty files are not allowed",
            )

        return {
            "storage_filename": storage_filename,
            "storage_path": str(storage_path),
            "size": filesize,
        }

    except Exception:
        if storage_path.exists():
            storage_path.unlink()
        raise

def delete_file(storage_path: str) -> None:
    path = Path(storage_path).resolve()
    storage_root = STORAGE_DIR.resolve()

    try:
        path.relative_to(storage_root)
    except ValueError:
        raise ValueError(
            "File deletion denied: path is outside document storage directory"
        )

    if path == storage_root:
        raise ValueError(
            "File deletion denied: cannot delete the storage directory"
        )

    if not path.exists():
        return

    if not path.is_file():
        raise ValueError(
            "File deletion denied: target is not a regular file"
        )

    path.unlink()