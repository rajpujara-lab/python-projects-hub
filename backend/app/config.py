from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "SkyStay Travel API"
    # SQLite by default; for PostgreSQL use e.g. postgresql+asyncpg://user:pass@host:5432/travel
    database_url: str = "sqlite+aiosqlite:///./travel.db"
    jwt_secret: str = "change-me-in-production-please-use-a-long-random-string"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7

    redis_url: str | None = None  # e.g. redis://localhost:6379/0 ; falls back to in-memory locks
    hold_minutes: int = 10

    auto_create_tables: bool = True  # set False when using Alembic migrations
    seed_on_startup: bool = True
    scheduler_enabled: bool = True
    status_sim_interval_seconds: int = 60

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    public_base_url: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
