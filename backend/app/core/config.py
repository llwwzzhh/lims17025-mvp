"""Application settings loaded from environment variables."""

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    app_name: str = "Laboratory LIMS API"
    environment: str = "development"
    database_url: str = "postgresql+asyncpg://lims:lims@localhost:5432/lims"
    jwt_secret: str = "development-only-change-me"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    attachment_storage_root: str = "./var/lims-attachments"
    attachment_max_bytes: int = 20971520

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.environment.lower() in {"production", "prod"}:
            if self.jwt_secret == "development-only-change-me" or len(self.jwt_secret) < 32 or self.jwt_secret.startswith("replace-with-"):
                raise ValueError("JWT_SECRET must be a unique secret of at least 32 characters in production")
            try:
                database_password = make_url(self.database_url).password
            except Exception as exc:
                raise ValueError("DATABASE_URL must be a valid SQLAlchemy database URL in production") from exc
            if (
                not database_password
                or len(database_password) < 32
                or database_password.startswith("replace-with-")
            ):
                raise ValueError("DATABASE_URL password must be a unique secret of at least 32 characters in production")
        return self


settings = Settings()
