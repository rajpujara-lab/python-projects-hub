"""Unit tests for validation, deduplication, currency normalization and edge cases."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.transform import (
    ProductRecord,
    SalesRecord,
    build_dim_dates,
    clean_sales_columns,
    deduplicate_sales,
    normalize_currency,
    transform_products,
    transform_sales,
    validate_sales,
)

KNOWN = {"P0001", "P0002"}


def sale(**overrides) -> dict:
    row = {
        "transaction_id": "T1",
        "order_date": "2025-03-12",
        "product_id": "P0001",
        "customer_id": "C1",
        "store_id": "S01",
        "quantity": "2",
        "unit_price": "10.00",
        "currency": "USD",
        "discount_pct": "10",
        "payment_method": "credit_card",
    }
    row.update(overrides)
    return row


def rates(rows: list[tuple[str, str, float]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["rate_date", "currency", "rate"])
    df["rate_date"] = pd.to_datetime(df["rate_date"])
    return df


EUR_RATES = rates([("2025-03-10", "EUR", 0.5), ("2025-03-12", "EUR", 0.8)])


# ------------------------------------------------------------------ pydantic models
def test_sales_record_normalizes_formatting_noise():
    rec = SalesRecord.model_validate(
        sale(currency=" eur ", product_id=" p0001 ", payment_method="Credit Card")
    )
    assert (rec.currency, rec.product_id, rec.payment_method) == ("EUR", "P0001", "credit_card")


@pytest.mark.parametrize(
    ("overrides", "expected_field"),
    [
        ({"quantity": "0"}, "quantity"),
        ({"quantity": "-3"}, "quantity"),
        ({"quantity": "1.5"}, "quantity"),
        ({"quantity": "abc"}, "quantity"),
        ({"unit_price": "-1"}, "unit_price"),
        ({"unit_price": "nan"}, "unit_price"),
        ({"unit_price": "inf"}, "unit_price"),
        ({"order_date": "2025-13-45"}, "order_date"),
        ({"order_date": "yesterday"}, "order_date"),
        ({"order_date": "1980-01-01"}, "order_date"),
        ({"order_date": "2999-01-01"}, "order_date"),
        ({"currency": "US"}, "currency"),
        ({"currency": "US1"}, "currency"),
        ({"discount_pct": "101"}, "discount_pct"),
        ({"discount_pct": "-1"}, "discount_pct"),
        ({"payment_method": "bitcoin"}, "payment_method"),
        ({"transaction_id": ""}, "transaction_id"),
        ({"customer_id": ""}, "customer_id"),
    ],
)
def test_validate_sales_rejects_bad_rows_with_reason(overrides, expected_field):
    result = validate_sales(pd.DataFrame([sale(**overrides)]))
    assert result.valid.empty
    assert len(result.rejected) == 1
    assert expected_field in result.rejected.iloc[0]["error_reason"]


def test_blank_optional_fields_use_defaults():
    result = validate_sales(pd.DataFrame([sale(discount_pct="", store_id="  ")]))
    assert len(result.rejected) == 0
    row = result.valid.iloc[0]
    assert row["discount_pct"] == 0.0
    assert row["store_id"] == "UNKNOWN"


def test_rejected_record_keeps_raw_payload_and_key():
    result = validate_sales(pd.DataFrame([sale(transaction_id="", quantity="x")]))
    rej = result.rejected.iloc[0]
    assert rej["record_key"] == "line:2"
    assert '"quantity": "x"' in rej["raw_record"]


def test_missing_required_columns_raises():
    with pytest.raises(ValueError, match="missing required columns"):
        clean_sales_columns(pd.DataFrame([{"transaction_id": "T1"}]))


def test_clean_columns_normalizes_headers():
    df = pd.DataFrame([{" Transaction ID ": "T1", **{k: v for k, v in sale().items()}}])
    df = df.drop(columns=["transaction_id"])
    assert "transaction_id" in clean_sales_columns(df).columns


# ------------------------------------------------------------------ deduplication
def test_deduplicate_keeps_last_and_quarantines_earlier_copies():
    df = validate_sales(
        pd.DataFrame([sale(quantity="1"), sale(quantity="5"), sale(transaction_id="T2")])
    ).valid
    result = deduplicate_sales(df)
    assert sorted(result.valid["transaction_id"]) == ["T1", "T2"]
    assert result.valid.set_index("transaction_id").loc["T1", "quantity"] == 5
    assert len(result.rejected) == 1
    assert "duplicate" in result.rejected.iloc[0]["error_reason"]


def test_valid_copy_survives_when_a_later_duplicate_is_invalid():
    result = transform_sales(pd.DataFrame([sale(), sale(quantity="-1")]), EUR_RATES, KNOWN)
    assert len(result.valid) == 1
    assert len(result.rejected) == 1


# ------------------------------------------------------------------ currency normalization
def test_usd_amounts_and_discount_math():
    result = transform_sales(pd.DataFrame([sale()]), EUR_RATES, KNOWN)
    row = result.valid.iloc[0]
    assert row["exchange_rate"] == 1.0
    assert row["gross_amount_usd"] == 20.0
    assert row["discount_amount_usd"] == 2.0
    assert row["net_amount_usd"] == 18.0
    assert row["date_key"] == 20250312


def test_foreign_currency_converted_with_same_day_rate():
    result = transform_sales(
        pd.DataFrame([sale(currency="EUR", unit_price="8.00", discount_pct="0")]), EUR_RATES, KNOWN
    )
    row = result.valid.iloc[0]
    assert row["exchange_rate"] == 0.8
    assert row["net_amount_usd"] == pytest.approx(20.0)  # 2 * 8 EUR / 0.8


def test_rate_is_forward_filled_from_previous_day():
    result = transform_sales(
        pd.DataFrame([sale(currency="EUR", order_date="2025-03-11", unit_price="5")]),
        EUR_RATES,
        KNOWN,
    )
    assert result.valid.iloc[0]["exchange_rate"] == 0.5


def test_stale_or_missing_rate_is_rejected():
    df = pd.DataFrame(
        [
            sale(transaction_id="T1", currency="EUR", order_date="2025-02-01"),  # too early
            sale(transaction_id="T2", currency="JPY"),  # currency not in feed
            sale(transaction_id="T3", currency="XXX"),  # unknown currency
        ]
    )
    result = transform_sales(df, EUR_RATES, KNOWN, max_staleness_days=7)
    assert result.valid.empty
    assert result.rejected["error_reason"].str.contains("no exchange rate").all()
    assert len(result.rejected) == 3


def test_mixed_currencies_preserve_all_rows():
    df = pd.DataFrame(
        [
            sale(transaction_id="T1"),
            sale(transaction_id="T2", currency="EUR"),
            sale(transaction_id="T3"),
        ]
    )
    result = normalize_currency(validate_sales(df).valid, EUR_RATES)
    assert sorted(result.valid["transaction_id"]) == ["T1", "T2", "T3"]


# ------------------------------------------------------------------ referential integrity
def test_unknown_product_is_rejected():
    result = transform_sales(pd.DataFrame([sale(product_id="NOPE")]), EUR_RATES, KNOWN)
    assert result.valid.empty
    assert "unknown product_id" in result.rejected.iloc[0]["error_reason"]


def test_run_date_partition_skips_other_days_without_rejecting():
    df = pd.DataFrame(
        [sale(transaction_id="T1"), sale(transaction_id="T2", order_date="2025-03-11")]
    )
    result = transform_sales(df, EUR_RATES, KNOWN, run_date=date(2025, 3, 12))
    assert list(result.valid["transaction_id"]) == ["T1"]
    assert result.stats["skipped"] == 1
    assert result.rejected.empty


def test_empty_input_is_handled():
    result = transform_sales(pd.DataFrame(columns=list(sale())), EUR_RATES, KNOWN)
    assert result.valid.empty and result.rejected.empty
    assert result.stats["extracted"] == 0


def test_accounting_adds_up():
    df = pd.DataFrame(
        [sale(transaction_id=f"T{i}") for i in range(5)]
        + [sale(transaction_id="T0"), sale(transaction_id="BAD", quantity="0")]
    )
    result = transform_sales(df, EUR_RATES, KNOWN)
    assert len(result.valid) + len(result.rejected) == result.stats["extracted"] == 7


# ------------------------------------------------------------------ products
def product(**overrides) -> dict:
    row = {
        "product_id": "p1",
        "name": " Widget ",
        "category": "Home",
        "brand": "Acme",
        "unit_cost": 3.5,
        "is_active": True,
        "updated_at": "2025-01-01T00:00:00",
    }
    row.update(overrides)
    return row


def test_product_record_normalizes_and_defaults():
    rec = ProductRecord.model_validate({"product_id": " p9 ", "name": "X", "unit_cost": 1})
    assert rec.product_id == "P9"
    assert rec.category == "Uncategorized"
    assert rec.is_active is True


def test_products_keep_newest_version():
    result = transform_products(
        [
            product(name="Old", updated_at="2024-01-01T00:00:00"),
            product(name="New", updated_at="2025-06-01T00:00:00"),
            product(name="Older", updated_at="2023-01-01T00:00:00"),
        ]
    )
    assert len(result.valid) == 1
    assert result.valid.iloc[0]["name"] == "New"
    assert result.stats["duplicates_rejected"] == 2


def test_products_timezone_aware_timestamps_are_made_naive_utc():
    result = transform_products([product(updated_at="2025-01-01T05:00:00+05:00")])
    assert result.valid.iloc[0]["updated_at"] == pd.Timestamp("2025-01-01 00:00:00")


@pytest.mark.parametrize(
    "bad",
    [
        {"product_id": ""},
        {"name": "   "},
        {"unit_cost": -1},
        {"unit_cost": "free"},
        {"updated_at": "not-a-timestamp"},
    ],
)
def test_invalid_products_are_quarantined(bad):
    result = transform_products([product(**bad), "not-a-dict"])
    assert result.valid.empty
    assert len(result.rejected) == 2
    assert (result.rejected["source"] == "products").all()


# ------------------------------------------------------------------ dim_dates
def test_dim_dates_is_gap_free_and_correct():
    dim = build_dim_dates(pd.Series(pd.to_datetime(["2025-03-14", "2025-03-17"])))
    assert list(dim["date_key"]) == [20250314, 20250315, 20250316, 20250317]
    saturday = dim[dim["date_key"] == 20250315].iloc[0]
    assert saturday["day_name"] == "Saturday"
    assert bool(saturday["is_weekend"]) is True
    assert saturday["quarter"] == 1


def test_dim_dates_empty():
    assert build_dim_dates(pd.Series([], dtype="datetime64[ns]")).empty
