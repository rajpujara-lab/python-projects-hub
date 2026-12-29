from functools import lru_cache

from pydantic import AnyUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = Field(min_length=1)
    jwt_secret: str = Field(min_length=32)
    jwt_issuer: str = "wardgrid-his"
    jwt_audience: str = "wardgrid-api"
    access_token_minutes: int = Field(default=15, ge=5, le=60)
    break_glass_minutes: int = Field(default=30, ge=5, le=60)
    cors_origins: str = "http://localhost:5173"

    @field_validator("database_url")
    @classmethod
    def validate_database_scheme(cls, value: str) -> str:
        if not (
            value.startswith("postgresql+asyncpg://") or value.startswith("sqlite+aiosqlite://")
        ):
            raise ValueError("DATABASE_URL must use postgresql+asyncpg or sqlite+aiosqlite")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        return [str(AnyUrl(origin)).rstrip("/") for origin in origins]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
