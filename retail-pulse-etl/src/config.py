"""Centralized paths, settings and logging setup."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PREFIX = "RETAIL_PULSE_"

SALES_FILENAME = "sales_transactions.csv"
PRODUCTS_FILENAME = "products.json"
RATES_FILENAME = "exchange_rates.json"
DB_FILENAME = "analytics.duckdb"

BASE_CURRENCY = "USD"


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings. Build with `get_settings()` or `from_data_dir()`."""

    data_dir: Path
    db_path: Path
    exchange_api_url: str | None = None
    exchange_api_timeout: float = 5.0
    exchange_api_retries: int = 2
    max_rate_staleness_days: int = 7
    schedule_cron: str = "0 2 * * *"
    log_level: str = "INFO"
    base_currency: str = BASE_CURRENCY

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def rejected_dir(self) -> Path:
        return self.data_dir / "rejected"

    @property
    def warehouse_dir(self) -> Path:
        return self.db_path.parent

    @property
    def sales_file(self) -> Path:
        return self.raw_dir / SALES_FILENAME

    @property
    def products_file(self) -> Path:
        return self.raw_dir / PRODUCTS_FILENAME

    @property
    def rates_file(self) -> Path:
        return self.raw_dir / RATES_FILENAME

    @classmethod
    def from_data_dir(cls, data_dir: Path | str, **overrides) -> Settings:
        data_dir = Path(data_dir)
        overrides.setdefault("db_path", data_dir / "warehouse" / DB_FILENAME)
        return cls(data_dir=data_dir, **overrides)

    def ensure_dirs(self) -> None:
        for path in (self.raw_dir, self.rejected_dir, self.warehouse_dir):
            path.mkdir(parents=True, exist_ok=True)


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(ENV_PREFIX + name)
    return value if value not in (None, "") else default


def get_settings() -> Settings:
    """Load settings from environment variables (and a local .env file, if any)."""
    load_dotenv(PROJECT_ROOT / ".env")
    data_dir = Path(_env("DATA_DIR", str(PROJECT_ROOT / "data")))
    if not data_dir.is_absolute():
        data_dir = (PROJECT_ROOT / data_dir).resolve()
    db_path = _env("DB_PATH")
    overrides: dict = {
        "exchange_api_url": _env("EXCHANGE_API_URL"),
        "exchange_api_timeout": float(_env("EXCHANGE_API_TIMEOUT", "5")),
        "exchange_api_retries": int(_env("EXCHANGE_API_RETRIES", "2")),
        "max_rate_staleness_days": int(_env("MAX_RATE_STALENESS_DAYS", "7")),
        "schedule_cron": _env("SCHEDULE_CRON", "0 2 * * *"),
        "log_level": _env("LOG_LEVEL", "INFO").upper(),
    }
    if db_path:
        path = Path(db_path)
        overrides["db_path"] = path if path.is_absolute() else (PROJECT_ROOT / path).resolve()
    return Settings.from_data_dir(data_dir, **overrides)


def setup_logging(level: str = "INFO") -> None:
    """Configure root logging once; safe to call repeatedly."""
    root = logging.getLogger()
    root.setLevel(level)
    if not any(getattr(h, "_retail_pulse", False) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        )
        handler._retail_pulse = True  # type: ignore[attr-defined]
        root.addHandler(handler)
