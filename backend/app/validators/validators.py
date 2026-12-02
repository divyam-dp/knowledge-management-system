from pathlib import Path
from fastapi import HTTPException, status

ALLOWED_EXTENSIONS = [
    ".txt",
    ".md",
    ".pdf",
    ".docx",
    ".xlsx",
    ".csv",
    ".pdf",
    ".json",
    ".jpeg",
    ".jpg",
    ".png",
    
]


FILE_SIGNATURES = {
    ".pdf": [b"%PDF-"],
    ".docx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    # ".csv": []
}

def validate_extension(filename: str)-> str:
    extension = Path(filename).suffix.lower()
    
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            statuscode=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported File Type",
        )
        
    return extension
    
    
def validate_file_signatures(extension: str, header: bytes) -> None:
    expected_signatures = FILE_SIGNATURES.get(extension)
    
    #Text based format doesn't have a fixed signature
    if expected_signatures is None:
        return
    
    is_valid = any(
        header.startswith(signature)
        for signature in expected_signatures
    )
    
    if not is_valid:
        raise HTTPException(
            statuscode = status.HTTP_400_BAD_REQUEST,
            detail="Invalid file content for {extension} format"
        )
  

            
