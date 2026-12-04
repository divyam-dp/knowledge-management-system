from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException, status
from starlette.datastructures import UploadFile

from app.storage import local_storage


@pytest.fixture
def storage_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(local_storage, "STORAGE_DIR", tmp_path)
    return tmp_path


@pytest.mark.asyncio
async def test_save_file_writes_content_and_returns_metadata(storage_dir):
    file = UploadFile(file=BytesIO(b"Hello KMS"), filename="sample.txt")

    result = await local_storage.save_file(file, ".txt")

    saved_path = Path(result["storage_path"])
    assert result["size"] == 9
    assert result["storage_filename"].endswith(".txt")
    assert saved_path.parent == storage_dir
    assert saved_path.is_file()
    assert saved_path.read_bytes() == b"Hello KMS"


@pytest.mark.asyncio
async def test_save_file_generates_unique_names(storage_dir):
    first = await local_storage.save_file(
        UploadFile(file=BytesIO(b"first"), filename="same.txt"), ".txt"
    )
    second = await local_storage.save_file(
        UploadFile(file=BytesIO(b"second"), filename="same.txt"), ".txt"
    )

    assert first["storage_filename"] != second["storage_filename"]
    assert Path(first["storage_path"]).read_bytes() == b"first"
    assert Path(second["storage_path"]).read_bytes() == b"second"

@pytest.mark.asyncio
async def test_save_file_rejects_empty_file_and_leaves_no_partial_file(storage_dir):
    file = UploadFile(file=BytesIO(b""), filename="empty.txt")

    with pytest.raises(HTTPException) as exc_info:
        await local_storage.save_file(file, ".txt")

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert list(storage_dir.iterdir()) == []

@pytest.mark.asyncio
async def test_save_file_rejects_oversized_file_and_cleans_partial_file(storage_dir, monkeypatch):
    monkeypatch.setattr(local_storage, "MAX_FILE_SIZE", 5)
    monkeypatch.setattr(local_storage, "CHUNK_SIZE", 4)
    file = UploadFile(file=BytesIO(b"12345678"), filename="large.txt")

    with pytest.raises(HTTPException) as exc_info:
        await local_storage.save_file(file, ".txt")

    assert exc_info.value.status_code == status.HTTP_413_CONTENT_TOO_LARGE
    assert list(storage_dir.iterdir()) == []

def test_delete_file_removes_existing_file(storage_dir):
    target = storage_dir / "stored.txt"
    target.write_text("stored content", encoding="utf-8")

    local_storage.delete_file(str(target))

    assert not target.exists()


def test_delete_file_ignores_missing_file(storage_dir):
    missing = storage_dir / "missing.txt"

    local_storage.delete_file(str(missing))

    assert not missing.exists()