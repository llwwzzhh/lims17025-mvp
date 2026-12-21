import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _production_settings(*, database_password: str, jwt_secret: str = "j" * 64) -> Settings:
    return Settings(
        _env_file=None,
        environment="production",
        database_url=f"postgresql+asyncpg://lims:{database_password}@localhost:5432/lims",
        jwt_secret=jwt_secret,
    )


def test_production_accepts_distinct_strong_database_and_jwt_secrets():
    settings = _production_settings(database_password="d" * 64)
    assert settings.environment == "production"


@pytest.mark.parametrize("database_password", ["", "lims", "short-password", "replace-with-a-strong-unique-database-password"])
def test_production_rejects_missing_or_short_database_password(database_password: str):
    with pytest.raises(ValidationError, match="DATABASE_URL password"):
        _production_settings(database_password=database_password)


def test_production_rejects_short_jwt_secret():
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        _production_settings(database_password="d" * 64, jwt_secret="too-short")


@pytest.mark.parametrize("jwt_secret", ["replace-with-at-least-32-random-characters", "development-only-change-me"])
def test_production_rejects_placeholder_jwt_secrets(jwt_secret: str):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        _production_settings(database_password="d" * 64, jwt_secret=jwt_secret)


def test_development_keeps_local_defaults_for_developer_setup():
    settings = Settings(
        _env_file=None,
        environment="development",
        jwt_secret="development-only-change-me",
    )
    assert settings.jwt_secret == "development-only-change-me"
