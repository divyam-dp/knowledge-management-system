import pytest
from pydantic import ValidationError

from app.core.config import Settings, _configured_env_file


REQUIRED_SETTINGS = {
    "MONGODB_URI": "mongodb://localhost:27017/kms",
    "JWT_SECRET_KEY": "a" * 32,
    "GROQ_API_KEY": "gsk_test_key",
}


def test_empty_kms_env_file_override_disables_dotenv(monkeypatch):
    monkeypatch.setenv("KMS_ENV_FILE", "")

    assert _configured_env_file() is None


def _settings_with(**overrides: str) -> Settings:
    return Settings(_env_file=None, **(REQUIRED_SETTINGS | overrides))


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("MONGODB_URI", ""),
        ("MONGODB_URI", "https://db.example.test"),
        ("MONGODB_URI", "mongodb+srv://YOUR_USER:YOUR_PASSWORD@YOUR_CLUSTER.example"),
        ("JWT_SECRET_KEY", ""),
        ("JWT_SECRET_KEY", "short"),
        ("JWT_SECRET_KEY", "GENERATE_A_RANDOM_SECRET"),
        ("GROQ_API_KEY", ""),
        ("GROQ_API_KEY", "YOUR_GROQ_API_KEY"),
    ],
)
def test_settings_reject_missing_or_invalid_required_values(setting, value):
    with pytest.raises(ValidationError) as exc_info:
        _settings_with(**{setting: value})

    assert setting in str(exc_info.value)


@pytest.mark.parametrize("setting", tuple(REQUIRED_SETTINGS))
def test_settings_require_each_required_value(setting, monkeypatch):
    for name, value in REQUIRED_SETTINGS.items():
        monkeypatch.delenv(name, raising=False)
        if name != setting:
            monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    assert setting in str(exc_info.value)


def test_settings_accept_valid_required_values():
    settings = _settings_with(
        MONGODB_URI="mongodb+srv://db.example.test/kms",
        JWT_SECRET_KEY="s" * 48,
        GROQ_API_KEY="gsk_test_key",
    )

    assert settings.MONGODB_URI == "mongodb+srv://db.example.test/kms"
    assert settings.JWT_SECRET_KEY == "s" * 48
    assert settings.GROQ_API_KEY == "gsk_test_key"


def test_settings_read_required_values_from_patched_environment(monkeypatch):
    for name, value in REQUIRED_SETTINGS.items():
        monkeypatch.setenv(name, value)

    settings = Settings(_env_file=None)

    assert settings.MONGODB_URI == REQUIRED_SETTINGS["MONGODB_URI"]
    assert settings.JWT_SECRET_KEY == REQUIRED_SETTINGS["JWT_SECRET_KEY"]
    assert settings.GROQ_API_KEY == REQUIRED_SETTINGS["GROQ_API_KEY"]


def test_settings_reject_invalid_environment_values(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "not-a-mongodb-uri")
    monkeypatch.setenv("JWT_SECRET_KEY", "too-short")
    monkeypatch.setenv("GROQ_API_KEY", "YOUR_GROQ_API_KEY")

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    errors = str(exc_info.value)
    assert "MONGODB_URI" in errors
    assert "JWT_SECRET_KEY" in errors
    assert "GROQ_API_KEY" in errors
