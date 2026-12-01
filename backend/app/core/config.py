"""Application settings loaded from environment variables."""

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
            if self.jwt_secret == "development-only-change-me" or len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be a unique secret of at least 32 characters in production")
            if "lims:lims@" in self.database_url:
                raise ValueError("DATABASE_URL must not use the development database credentials in production")
        return self


settings = Settings()
