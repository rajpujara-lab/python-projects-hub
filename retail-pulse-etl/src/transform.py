"""Cleaning, validation, deduplication and USD normalization of raw retail data."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

logger = logging.getLogger(__name__)

REJECT_COLUMNS = ["source", "record_key", "error_reason", "raw_record"]
SALES_REQUIRED_COLUMNS = [
    "transaction_id",
    "order_date",
    "product_id",
    "customer_id",
    "quantity",
    "unit_price",
    "currency",
    "payment_method",
]
SALES_OUTPUT_COLUMNS = [
    "transaction_id",
    "date_key",
    "order_date",
    "product_id",
    "customer_id",
    "store_id",
    "payment_method",
    "quantity",
    "currency",
    "unit_price_local",
    "discount_pct",
    "exchange_rate",
    "gross_amount_usd",
    "discount_amount_usd",
    "net_amount_usd",
]
PRODUCT_COLUMNS = [
    "product_id",
    "name",
    "category",
    "brand",
    "unit_cost",
    "is_active",
    "updated_at",
]
EPOCH = datetime(1970, 1, 1)

PaymentMethod = Literal["credit_card", "debit_card", "paypal", "cash", "bank_transfer"]


# --------------------------------------------------------------------------- models
class SalesRecord(BaseModel):
    """Strict schema for one sales transaction."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    transaction_id: str = Field(min_length=1, max_length=64)
    order_date: date
    product_id: str = Field(min_length=1, max_length=32)
    customer_id: str = Field(min_length=1, max_length=32)
    store_id: str = Field(default="UNKNOWN", max_length=32)
    quantity: int = Field(gt=0, le=10_000)
    unit_price: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    discount_pct: float = Field(default=0.0, ge=0, le=100, allow_inf_nan=False)
    payment_method: PaymentMethod

    @field_validator("product_id", "currency", mode="before")
    @classmethod
    def _upper(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("payment_method", mode="before")
    @classmethod
    def _normalize_payment(cls, value: Any) -> Any:
        if isinstance(value, str):
            return re.sub(r"[\s\-]+", "_", value.strip().lower())
        return value

    @field_validator("order_date")
    @classmethod
    def _plausible_date(cls, value: date) -> date:
        if value < date(2000, 1, 1) or value > date.today() + timedelta(days=1):
            raise ValueError("order_date outside plausible range")
        return value


class ProductRecord(BaseModel):
    """Strict schema for one product catalog entry."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    product_id: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(default="Uncategorized", min_length=1, max_length=100)
    brand: str = Field(default="Unknown", min_length=1, max_length=100)
    unit_cost: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)
    is_active: bool = True
    updated_at: datetime = EPOCH

    @field_validator("product_id", mode="before")
    @classmethod
    def _upper(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("updated_at")
    @classmethod
    def _naive_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value


# --------------------------------------------------------------------------- results
@dataclass
class TransformResult:
    valid: pd.DataFrame
    rejected: pd.DataFrame
    stats: dict[str, int] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
def _format_errors(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "record"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def _reject_row(source: str, key: str, reason: str, raw: Any) -> dict[str, str]:
    return {
        "source": source,
        "record_key": key,
        "error_reason": reason,
        "raw_record": json.dumps(raw, default=str, ensure_ascii=False),
    }


def _rejects_frame(rows: list[dict[str, str]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=REJECT_COLUMNS)


def _drop_blank(record: dict) -> dict:
    """Treat empty/whitespace strings as missing so defaults and 'required' errors apply."""
    return {
        k: v
        for k, v in record.items()
        if v is not None and not (isinstance(v, str) and v.strip() == "")
    }


def clean_sales_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize header names and verify that all required columns exist."""
    out = df.copy()
    out.columns = [str(c).strip().lower().replace(" ", "_") for c in out.columns]
    missing = [c for c in SALES_REQUIRED_COLUMNS if c not in out.columns]
    if missing:
        raise ValueError(f"Sales data is missing required columns: {missing}")
    return out


# --------------------------------------------------------------------------- sales
def validate_sales(df: pd.DataFrame) -> TransformResult:
    """Validate every raw sales row against `SalesRecord`; quarantine failures."""
    valid_rows: list[dict] = []
    rejects: list[dict[str, str]] = []
    for line_no, raw in enumerate(df.to_dict("records"), start=2):  # line 1 is the header
        record = _drop_blank(raw)
        try:
            valid_rows.append(SalesRecord.model_validate(record).model_dump())
        except ValidationError as exc:
            key = str(raw.get("transaction_id") or "").strip() or f"line:{line_no}"
            rejects.append(_reject_row("sales", key, _format_errors(exc), raw))
    valid = pd.DataFrame(valid_rows, columns=list(SalesRecord.model_fields))
    if not valid.empty:
        valid["order_date"] = pd.to_datetime(valid["order_date"]).astype("datetime64[ns]")
    return TransformResult(valid, _rejects_frame(rejects), {"validation_rejected": len(rejects)})


def deduplicate_sales(df: pd.DataFrame) -> TransformResult:
    """Keep the last occurrence of each transaction_id; earlier copies are quarantined."""
    if df.empty:
        return TransformResult(df, _rejects_frame([]), {"duplicates_rejected": 0})
    is_dup = df.duplicated("transaction_id", keep="last")
    rejects = [
        _reject_row(
            "sales",
            row["transaction_id"],
            "duplicate transaction_id (superseded by a later record)",
            row,
        )
        for row in df[is_dup].to_dict("records")
    ]
    return TransformResult(
        df[~is_dup].reset_index(drop=True),
        _rejects_frame(rejects),
        {"duplicates_rejected": len(rejects)},
    )


def check_product_references(df: pd.DataFrame, known_product_ids: set[str]) -> TransformResult:
    """Reject sales pointing at products that do not exist in the dimension."""
    if df.empty:
        return TransformResult(df, _rejects_frame([]), {"unknown_product_rejected": 0})
    unknown = ~df["product_id"].isin(known_product_ids)
    rejects = [
        _reject_row("sales", row["transaction_id"], f"unknown product_id: {row['product_id']}", row)
        for row in df[unknown].to_dict("records")
    ]
    return TransformResult(
        df[~unknown].reset_index(drop=True),
        _rejects_frame(rejects),
        {"unknown_product_rejected": len(rejects)},
    )


def normalize_currency(
    df: pd.DataFrame,
    rates: pd.DataFrame,
    max_staleness_days: int = 7,
    base_currency: str = "USD",
) -> TransformResult:
    """Convert amounts to USD using the latest rate on or before each order date.

    Rates are expressed as units of currency per 1 USD, so USD = local / rate.
    """
    if df.empty:
        empty = pd.DataFrame(columns=SALES_OUTPUT_COLUMNS)
        return TransformResult(empty, _rejects_frame([]), {"rate_rejected": 0})

    work = df.copy()
    work["order_date"] = work["order_date"].astype("datetime64[ns]")
    work["_pos"] = range(len(work))

    foreign = work[work["currency"] != base_currency].sort_values("order_date")
    r = rates.copy()
    r["rate_date"] = pd.to_datetime(r["rate_date"]).astype("datetime64[ns]")
    r = r.sort_values("rate_date")
    if foreign.empty:
        merged_foreign = foreign.assign(rate=0.0, rate_date=foreign["order_date"])
    else:
        merged_foreign = pd.merge_asof(
            foreign,
            r,
            left_on="order_date",
            right_on="rate_date",
            by="currency",
            direction="backward",
        )
    base = work[work["currency"] == base_currency].assign(rate=1.0)
    base["rate_date"] = base["order_date"]  # base currency is always current
    merged = pd.concat([base, merged_foreign], ignore_index=True).sort_values("_pos")

    age = (merged["order_date"] - merged["rate_date"]).dt.days
    unusable = (merged["currency"] != base_currency) & (
        merged["rate"].isna() | (age > max_staleness_days)
    )
    rejects = []
    for row in merged[unusable].drop(columns=["rate", "rate_date", "_pos"]).to_dict("records"):
        reason = (
            f"no exchange rate for {row['currency']} on or within "
            f"{max_staleness_days} days before {pd.Timestamp(row['order_date']).date()}"
        )
        rejects.append(_reject_row("sales", row["transaction_id"], reason, row))

    ok = merged[~unusable].copy()
    ok["exchange_rate"] = ok["rate"].astype(float)
    gross = ok["quantity"] * ok["unit_price"]
    discount = gross * ok["discount_pct"] / 100
    ok["unit_price_local"] = ok["unit_price"]
    ok["gross_amount_usd"] = (gross / ok["exchange_rate"]).round(2)
    ok["discount_amount_usd"] = (discount / ok["exchange_rate"]).round(2)
    ok["net_amount_usd"] = ((gross - discount) / ok["exchange_rate"]).round(2)
    ok["date_key"] = (
        ok["order_date"].dt.year * 10000 + ok["order_date"].dt.month * 100 + ok["order_date"].dt.day
    ).astype("int64")
    result = ok[SALES_OUTPUT_COLUMNS].reset_index(drop=True)
    return TransformResult(result, _rejects_frame(rejects), {"rate_rejected": len(rejects)})


def transform_sales(
    raw: pd.DataFrame,
    rates: pd.DataFrame,
    known_product_ids: set[str],
    run_date: date | None = None,
    max_staleness_days: int = 7,
) -> TransformResult:
    """Full sales transformation: clean -> partition -> validate -> dedupe -> enrich."""
    df = clean_sales_columns(raw)
    extracted = len(df)

    skipped = 0
    if run_date is not None:
        in_partition = df["order_date"].astype(str).str.strip().str[:10] == run_date.isoformat()
        skipped = int((~in_partition).sum())
        df = df[in_partition]

    validated = validate_sales(df)
    deduped = deduplicate_sales(validated.valid)
    referenced = check_product_references(deduped.valid, known_product_ids)
    converted = normalize_currency(referenced.valid, rates, max_staleness_days)

    rejected = pd.concat(
        [x.rejected for x in (validated, deduped, referenced, converted)], ignore_index=True
    )
    stats = {"extracted": extracted, "skipped": skipped, "loaded_candidates": len(converted.valid)}
    for part in (validated, deduped, referenced, converted):
        stats.update(part.stats)
    stats["rejected"] = len(rejected)
    logger.info("Sales transform: %s", stats)
    return TransformResult(converted.valid, rejected, stats)


# --------------------------------------------------------------------------- products
def transform_products(records: list) -> TransformResult:
    """Validate the catalog and keep only the newest record per product_id."""
    valid_rows: list[dict] = []
    rejects: list[dict[str, str]] = []
    for idx, raw in enumerate(records, start=1):
        if not isinstance(raw, dict):
            rejects.append(_reject_row("products", f"item:{idx}", "record is not an object", raw))
            continue
        try:
            valid_rows.append(ProductRecord.model_validate(_drop_blank(raw)).model_dump())
        except ValidationError as exc:
            key = str(raw.get("product_id") or "").strip() or f"item:{idx}"
            rejects.append(_reject_row("products", key, _format_errors(exc), raw))

    valid = pd.DataFrame(valid_rows, columns=PRODUCT_COLUMNS)
    duplicates = 0
    if not valid.empty:
        valid["updated_at"] = pd.to_datetime(valid["updated_at"]).astype("datetime64[ns]")
        valid = valid.sort_values("updated_at", kind="stable")
        is_dup = valid.duplicated("product_id", keep="last")
        for row in valid[is_dup].to_dict("records"):
            rejects.append(
                _reject_row(
                    "products", row["product_id"], "superseded by a newer product record", row
                )
            )
        duplicates = int(is_dup.sum())
        valid = valid[~is_dup].sort_values("product_id").reset_index(drop=True)

    stats = {
        "extracted": len(records),
        "validation_rejected": len(rejects) - duplicates,
        "duplicates_rejected": duplicates,
        "rejected": len(rejects),
    }
    return TransformResult(valid, _rejects_frame(rejects), stats)


# --------------------------------------------------------------------------- dates
def build_dim_dates(dates: pd.Series) -> pd.DataFrame:
    """Build a gap-free calendar dimension spanning the given dates."""
    columns = [
        "date_key", "full_date", "year", "quarter", "month", "month_name",
        "day", "day_of_week", "day_name", "week_of_year", "is_weekend",
    ]  # fmt: skip
    if dates.empty:
        return pd.DataFrame(columns=columns)
    days = pd.date_range(pd.to_datetime(dates).min(), pd.to_datetime(dates).max(), freq="D")
    out = pd.DataFrame({"full_date": days})
    out["date_key"] = (days.year * 10000 + days.month * 100 + days.day).astype("int64")
    out["year"] = days.year
    out["quarter"] = days.quarter
    out["month"] = days.month
    out["month_name"] = days.strftime("%B")
    out["day"] = days.day
    out["day_of_week"] = days.dayofweek + 1  # 1 = Monday
    out["day_name"] = days.strftime("%A")
    out["week_of_year"] = days.isocalendar().week.astype(int).to_numpy()
    out["is_weekend"] = days.dayofweek >= 5
    return out[columns]
