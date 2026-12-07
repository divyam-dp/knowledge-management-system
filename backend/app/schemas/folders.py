from datetime import datetime
from pydantic import BaseModel, Field, field_validator

class FolderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_folder_id: str | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Folder name cannot be empty")

        if "/" in value or "\\" in value:
            raise ValueError("Folder name must not contain directory paths")

        return value


class FolderRenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    
    @field_validator("name")
    @classmethod
    def validate_name(cls, value:str) -> str:
        value = value.strip()
        
        if not value:
            raise ValueError("Folder name cannot be empty")
        
        if "/" in value or "\\" in value:
            raise ValueError("Flder name must not contain / or  //")
        return value


class FolderResponse(BaseModel):
    id: str
    name: str
    parent_folder_id: str | None = None
    created_at: datetime
    updated_at: datetime
    created_by: str

class FolderListResponse(BaseModel):
    items: list[FolderResponse]
    total: int
