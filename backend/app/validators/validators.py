from pathlib import Path
from fastapi import HTTPException, status

ALLOWED_EXTENSIONS = {
    ".txt", ".md", ".pdf", ".docx", ".xlsx", 
    ".csv", ".json", ".jpeg", ".jpg", ".png",
}

FILE_SIGNATURES = {
    ".pdf": [b"%PDF-"],
    ".docx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
}

def validate_extension(filename: str)-> str:
    #reject directory paths
    if "/" in filename or "\\" in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename must not contain directory paths",
        )
    
    #reject empty filename
    if not filename or not filename.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename cannot be empty"
        )
    #reject invalid filename
    if not Path(filename).stem:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename",
        ) 
    
    extension = Path(filename).suffix.lower() #normalise extention
    
    #check valid extensions
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type",
        )
        
    return extension
    
def validate_file_signatures(extension: str, header: bytes) -> None:
    expected_signatures = FILE_SIGNATURES.get(extension.lower())
    
    #Text based format doesn't have a fixed signature
    if expected_signatures is None:
        return
    
    is_valid = any(
        header.startswith(signature)
        for signature in expected_signatures
    )
    
    if not is_valid:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file content for {extension} format"
        )
        