import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _configured_env_file() -> Path | None:
    """Resolve the optional dotenv path; an empty override disables dotenv."""
    override = os.getenv("KMS_ENV_FILE")
    if override is None:
        return BACKEND_DIR / ".env"
    if not override.strip():
        return None
    return Path(override).expanduser()


class Settings(BaseSettings):
    APP_NAME: str = "Knowledge Management System"
    MONGODB_URI: str
    MONGODB_DATABASE: str = "kms_db"

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        extra="ignore",
    )
    
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 300
    ONBOARDING_TOKEN_EXPIRE_MINUTES: int = 30

    GROQ_API_KEY: str
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    ENVIRONMENT: str = "production"

    @field_validator("MONGODB_URI")
    @classmethod
    def validate_mongodb_uri(cls, value: str) -> str:
        value = value.strip()
        if (
            not value
            or any(marker in value.upper() for marker in ("YOUR_", "PLACEHOLDER"))
            or "<" in value
            or ">" in value
        ):
            raise ValueError("MONGODB_URI must be configured with a real connection URI.")
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"mongodb", "mongodb+srv"}
            or not parsed.hostname
        ):
            raise ValueError(
                "MONGODB_URI must use mongodb:// or mongodb+srv:// and include a host."
            )
        return value

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_jwt_secret_key(cls, value: str) -> str:
        value = value.strip()
        if (
            len(value) < 32
            or value.upper() in {
                "GENERATE_A_RANDOM_SECRET",
                "CHANGE_ME",
                "YOUR_JWT_SECRET_KEY",
            }
            or "YOUR_" in value.upper()
            or "<" in value
            or ">" in value
        ):
            raise ValueError(
                "JWT_SECRET_KEY must be a non-placeholder secret of at least 32 characters."
            )
        return value

    @field_validator("GROQ_API_KEY")
    @classmethod
    def validate_groq_api_key(cls, value: str) -> str:
        value = value.strip()
        if (
            not value
            or value.upper().startswith("YOUR_")
            or value.upper() == "PLACEHOLDER"
            or "<" in value
            or ">" in value
        ):
            raise ValueError("GROQ_API_KEY must be configured with a non-placeholder key.")
        return value

settings = Settings(_env_file=_configured_env_file())
