import pytest
from fastapi import HTTPException

from app.validators.validators import (
    validate_extension,
    validate_file_signatures,
    ALLOWED_EXTENSIONS,
)


# Valid extension tests
@pytest.mark.parametrize(
    "filename, expected",
    [
        ("report.txt", ".txt"),
        ("notes.md", ".md"),
        ("document.pdf", ".pdf"),
        ("report.docx", ".docx"),
        ("data.xlsx", ".xlsx"),
        ("records.csv", ".csv"),
        ("config.json", ".json"),
        ("REPORT.PDF", ".pdf"),
    ],
)
def test_validate_extension_accepts_allowed_extensions(filename, expected):
    assert validate_extension(filename) == expected


# Invalid filename tests
@pytest.mark.parametrize(
    "filename, expected_detail",
    [
        ("", "Filename cannot be empty"),
        ("   ", "Filename cannot be empty"),
        ("folder/report.txt", "Filename must not contain directory paths"),
        ("folder\\report.txt", "Filename must not contain directory paths"),
        (".txt", "Unsupported file type"),
        ("report.exe", "Unsupported file type"),
        ("report", "Unsupported file type"),
    ],
)
def test_validate_extension_rejects_invalid_filenames(
    filename, expected_detail
):
    with pytest.raises(HTTPException) as exc:
        validate_extension(filename)

    assert exc.value.status_code == 400
    assert exc.value.detail == expected_detail


# Valid file signature tests
@pytest.mark.parametrize(
    "extension, header",
    [
        (".pdf", b"%PDF-1.7"),
        (".docx", b"PK\x03\x04"),
        (".xlsx", b"PK\x03\x04"),
    ],
)
def test_validate_file_signatures_accepts_valid_signatures(extension, header):
    assert validate_file_signatures(extension, header) is None


# Invalid file signature tests
@pytest.mark.parametrize(
    "extension, header",
    [
        (".pdf", b"NOTPDF"),
        (".docx", b"INVALID"),
        (".xlsx", b"INVALID"),
    ],
)
def test_validate_file_signatures_rejects_invalid_signatures(extension, header):
    with pytest.raises(HTTPException) as exc:
        validate_file_signatures(extension, header)

    assert exc.value.status_code == 400
    assert exc.value.detail == f"Invalid file content for {extension} format"


# Text-based formats do not require fixed signatures
@pytest.mark.parametrize("extension", [".txt", ".md", ".csv", ".json"])
def test_validate_file_signatures_skips_text_formats(extension):
    assert validate_file_signatures(extension, b"any content") is None


# Extension normalization for signature validation
def test_validate_file_signatures_is_case_insensitive():
    assert validate_file_signatures(".PDF", b"%PDF-1.7") is None
'@ | Set-Content .\tests\test_validators.py'
