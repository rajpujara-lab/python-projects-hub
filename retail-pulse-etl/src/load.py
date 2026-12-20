"""DuckDB star-schema warehouse: idempotent upserts, rejection log and ETL audit trail."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb
import pandas as pd

logger = logging.getLogger(__name__)

SCHEMA_DDL = [
    """
    CREATE TABLE IF NOT EXISTS dim_products (
        product_id         VARCHAR PRIMARY KEY,
        name               VARCHAR NOT NULL,
        category           VARCHAR NOT NULL,
        brand              VARCHAR NOT NULL,
        unit_cost          DECIMAL(18, 2) NOT NULL,
        is_active          BOOLEAN NOT NULL,
        source_updated_at  TIMESTAMP,
        loaded_at          TIMESTAMP NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS dim_dates (
        date_key      INTEGER PRIMARY KEY,
        full_date     DATE NOT NULL,
        year          SMALLINT NOT NULL,
        quarter       SMALLINT NOT NULL,
        month         SMALLINT NOT NULL,
        month_name    VARCHAR NOT NULL,
        day           SMALLINT NOT NULL,
        day_of_week   SMALLINT NOT NULL,
        day_name      VARCHAR NOT NULL,
        week_of_year  SMALLINT NOT NULL,
        is_weekend    BOOLEAN NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS fact_sales (
        transaction_id       VARCHAR PRIMARY KEY,
        date_key             INTEGER NOT NULL,
        product_id           VARCHAR NOT NULL,
        customer_id          VARCHAR NOT NULL,
        store_id             VARCHAR NOT NULL,
        payment_method       VARCHAR NOT NULL,
        quantity             INTEGER NOT NULL,
        currency             VARCHAR NOT NULL,
        unit_price_local     DECIMAL(18, 4) NOT NULL,
        discount_pct         DECIMAL(5, 2) NOT NULL,
        exchange_rate        DECIMAL(18, 6) NOT NULL,
        gross_amount_usd     DECIMAL(18, 2) NOT NULL,
        discount_amount_usd  DECIMAL(18, 2) NOT NULL,
        net_amount_usd       DECIMAL(18, 2) NOT NULL,
        run_id               VARCHAR NOT NULL,
        loaded_at            TIMESTAMP NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS etl_audit_logs (
        run_id             VARCHAR PRIMARY KEY,
        run_date           DATE,
        mode               VARCHAR NOT NULL,
        status             VARCHAR NOT NULL,
        started_at         TIMESTAMP NOT NULL,
        finished_at        TIMESTAMP NOT NULL,
        duration_seconds   DOUBLE NOT NULL,
        rates_source       VARCHAR,
        sales_extracted    INTEGER NOT NULL DEFAULT 0,
        sales_skipped      INTEGER NOT NULL DEFAULT 0,
        sales_inserted     INTEGER NOT NULL DEFAULT 0,
        sales_updated      INTEGER NOT NULL DEFAULT 0,
        sales_rejected     INTEGER NOT NULL DEFAULT 0,
        products_extracted INTEGER NOT NULL DEFAULT 0,
        products_inserted  INTEGER NOT NULL DEFAULT 0,
        products_updated   INTEGER NOT NULL DEFAULT 0,
        products_rejected  INTEGER NOT NULL DEFAULT 0,
        error_message      VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS etl_rejected_records (
        run_id        VARCHAR NOT NULL,
        source        VARCHAR NOT NULL,
        record_key    VARCHAR,
        error_reason  VARCHAR NOT NULL,
        raw_record    VARCHAR,
        rejected_at   TIMESTAMP NOT NULL
    )
    """,
]

DIM_DATE_COLUMNS = [
    "date_key", "full_date", "year", "quarter", "month", "month_name",
    "day", "day_of_week", "day_name", "week_of_year", "is_weekend",
]  # fmt: skip
DIM_PRODUCT_COLUMNS = [
    "product_id", "name", "category", "brand", "unit_cost", "is_active",
    "source_updated_at", "loaded_at",
]  # fmt: skip
FACT_COLUMNS = [
    "transaction_id", "date_key", "product_id", "customer_id", "store_id", "payment_method",
    "quantity", "currency", "unit_price_local", "discount_pct", "exchange_rate",
    "gross_amount_usd", "discount_amount_usd", "net_amount_usd", "run_id", "loaded_at",
]  # fmt: skip


def utcnow() -> datetime:
    """Naive UTC timestamp (DuckDB TIMESTAMP columns are timezone-less)."""
    return datetime.now(UTC).replace(tzinfo=None)


@dataclass
class LoadStats:
    inserted: int = 0
    updated: int = 0


@dataclass
class AuditRecord:
    run_id: str
    mode: str
    status: str
    started_at: datetime
    finished_at: datetime
    run_date: date | None = None
    rates_source: str | None = None
    sales_extracted: int = 0
    sales_skipped: int = 0
    sales_inserted: int = 0
    sales_updated: int = 0
    sales_rejected: int = 0
    products_extracted: int = 0
    products_inserted: int = 0
    products_updated: int = 0
    products_rejected: int = 0
    error_message: str | None = None

    @property
    def duration_seconds(self) -> float:
        return round((self.finished_at - self.started_at).total_seconds(), 3)


class Warehouse:
    """Thin wrapper around a DuckDB connection implementing the load contract."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(self.db_path))
        self.init_schema()

    def __enter__(self) -> Warehouse:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def close(self) -> None:
        self.con.close()

    def init_schema(self) -> None:
        for ddl in SCHEMA_DDL:
            self.con.execute(ddl)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Atomic unit of work: commit on success, roll back on any exception."""
        self.con.execute("BEGIN TRANSACTION")
        try:
            yield
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        else:
            self.con.execute("COMMIT")

    # ------------------------------------------------------------------ reads
    def known_product_ids(self) -> set[str]:
        return {r[0] for r in self.con.execute("SELECT product_id FROM dim_products").fetchall()}

    def table_count(self, table: str) -> int:
        return self.con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    # ------------------------------------------------------------------ writes
    def truncate_warehouse(self) -> None:
        """Remove all dimensional and fact data (audit and rejection history are kept)."""
        for table in ("fact_sales", "dim_products", "dim_dates"):
            self.con.execute(f"DELETE FROM {table}")
        logger.info("Full refresh: cleared fact_sales, dim_products and dim_dates")

    def _upsert(self, table: str, key: str, df: pd.DataFrame, columns: list[str]) -> LoadStats:
        if df.empty:
            return LoadStats()
        stage = df[columns].copy()
        self.con.register("stage_df", stage)
        try:
            updated = self.con.execute(
                f"SELECT count(*) FROM stage_df s WHERE EXISTS "
                f"(SELECT 1 FROM {table} t WHERE t.{key} = s.{key})"
            ).fetchone()[0]
            col_list = ", ".join(columns)
            assignments = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c != key)
            self.con.execute(
                f"INSERT INTO {table} ({col_list}) SELECT {col_list} FROM stage_df "
                f"ON CONFLICT ({key}) DO UPDATE SET {assignments}"
            )
        finally:
            self.con.unregister("stage_df")
        return LoadStats(inserted=len(stage) - updated, updated=updated)

    def upsert_dates(self, dim_dates: pd.DataFrame) -> LoadStats:
        return self._upsert("dim_dates", "date_key", dim_dates, DIM_DATE_COLUMNS)

    def upsert_products(self, products: pd.DataFrame) -> LoadStats:
        if products.empty:
            return LoadStats()
        stage = products.rename(columns={"updated_at": "source_updated_at"}).assign(
            loaded_at=utcnow()
        )
        return self._upsert("dim_products", "product_id", stage, DIM_PRODUCT_COLUMNS)

    def upsert_sales(self, sales: pd.DataFrame, run_id: str) -> LoadStats:
        if sales.empty:
            return LoadStats()
        stage = sales.assign(run_id=run_id, loaded_at=utcnow())
        return self._upsert("fact_sales", "transaction_id", stage, FACT_COLUMNS)

    def log_rejections(self, run_id: str, rejected: pd.DataFrame) -> int:
        if rejected.empty:
            return 0
        stage = rejected.assign(run_id=run_id, rejected_at=utcnow())[
            ["run_id", "source", "record_key", "error_reason", "raw_record", "rejected_at"]
        ]
        self.con.register("rejected_df", stage)
        try:
            self.con.execute("INSERT INTO etl_rejected_records SELECT * FROM rejected_df")
        finally:
            self.con.unregister("rejected_df")
        return len(stage)

    def write_audit(self, audit: AuditRecord) -> None:
        self.con.execute(
            """
            INSERT INTO etl_audit_logs (
                run_id, run_date, mode, status, started_at, finished_at, duration_seconds,
                rates_source, sales_extracted, sales_skipped, sales_inserted, sales_updated,
                sales_rejected, products_extracted, products_inserted, products_updated,
                products_rejected, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                audit.run_id, audit.run_date, audit.mode, audit.status, audit.started_at,
                audit.finished_at, audit.duration_seconds, audit.rates_source,
                audit.sales_extracted, audit.sales_skipped, audit.sales_inserted,
                audit.sales_updated, audit.sales_rejected, audit.products_extracted,
                audit.products_inserted, audit.products_updated, audit.products_rejected,
                audit.error_message,
            ],
        )  # fmt: skip
