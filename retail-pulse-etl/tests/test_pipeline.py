"""End-to-end tests: generate data, run the pipeline against a temporary DuckDB, verify results."""

from __future__ import annotations

import json
from datetime import date, timedelta

import duckdb
import pytest

from src import pipeline
from src.config import Settings
from src.generate_sample_data import generate
from src.pipeline import run_pipeline

END_DATE = date.today()


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = Settings.from_data_dir(tmp_path / "data", exchange_api_retries=0, exchange_api_timeout=0.5)
    generate(s, seed=7, n_sales=400, n_products=15, days=30, end_date=END_DATE)
    return s


def scalar(settings: Settings, sql: str):
    con = duckdb.connect(str(settings.db_path), read_only=True)
    try:
        return con.execute(sql).fetchone()[0]
    finally:
        con.close()


def test_full_pipeline_builds_star_schema(settings):
    audit = run_pipeline(settings)

    assert audit.status == "SUCCESS"
    assert audit.rates_source == "local_file"
    assert audit.sales_inserted > 0 and audit.sales_rejected > 0
    # Every extracted row is either loaded or quarantined
    assert (
        audit.sales_inserted + audit.sales_updated + audit.sales_rejected == audit.sales_extracted
    )

    assert scalar(settings, "SELECT count(*) FROM fact_sales") == audit.sales_inserted
    assert scalar(settings, "SELECT count(*) FROM dim_products") == audit.products_inserted
    assert scalar(settings, "SELECT count(*) FROM dim_dates") > 0
    assert scalar(settings, "SELECT count(*) FROM etl_audit_logs") == 1
    assert scalar(settings, "SELECT count(*) FROM etl_rejected_records") == (
        audit.sales_rejected + audit.products_rejected
    )
    # Star-schema referential integrity
    assert (
        scalar(
            settings,
            "SELECT count(*) FROM fact_sales f LEFT JOIN dim_dates d USING (date_key) "
            "WHERE d.date_key IS NULL",
        )
        == 0
    )
    assert (
        scalar(
            settings,
            "SELECT count(*) FROM fact_sales f LEFT JOIN dim_products p USING (product_id) "
            "WHERE p.product_id IS NULL",
        )
        == 0
    )
    assert scalar(settings, "SELECT min(net_amount_usd) FROM fact_sales") > 0


def test_newer_product_version_wins_and_stale_loses(settings):
    run_pipeline(settings)
    names = dict(
        duckdb.connect(str(settings.db_path), read_only=True)
        .execute("SELECT product_id, name FROM dim_products")
        .fetchall()
    )
    assert names["P0001"].endswith(" v2")
    assert names["P0002"] != "STALE NAME"


def test_rejections_are_quarantined_to_csv_with_reasons(settings):
    run_pipeline(settings)
    files = list(settings.rejected_dir.glob("*_rejected_*.csv"))
    assert {f.name.split("_rejected_")[0] for f in files} == {"sales", "products"}
    assert all("error_reason" in f.read_text(encoding="utf-8").splitlines()[0] for f in files)


def test_pipeline_is_idempotent(settings):
    first = run_pipeline(settings)
    totals = scalar(settings, "SELECT count(*) || '/' || sum(net_amount_usd) FROM fact_sales")
    second = run_pipeline(settings)

    assert (
        scalar(settings, "SELECT count(*) || '/' || sum(net_amount_usd) FROM fact_sales") == totals
    )
    assert second.sales_inserted == 0
    assert second.sales_updated == first.sales_inserted
    assert scalar(settings, "SELECT count(*) FROM etl_audit_logs") == 2


def test_full_refresh_rebuilds_without_duplicates(settings):
    first = run_pipeline(settings)
    refreshed = run_pipeline(settings, full_refresh=True)

    assert refreshed.mode == "full_refresh"
    assert refreshed.sales_inserted == first.sales_inserted
    assert scalar(settings, "SELECT count(*) FROM fact_sales") == first.sales_inserted
    assert scalar(settings, "SELECT count(*) FROM etl_audit_logs") == 2


def test_date_partition_loads_only_that_day(settings):
    target = END_DATE - timedelta(days=3)
    audit = run_pipeline(settings, run_date=target)

    assert audit.sales_skipped > 0
    assert scalar(settings, "SELECT count(DISTINCT date_key) FROM fact_sales") == 1
    assert scalar(settings, "SELECT min(date_key) FROM fact_sales") == int(
        target.strftime("%Y%m%d")
    )


def test_date_and_full_refresh_are_mutually_exclusive(settings):
    with pytest.raises(ValueError):
        run_pipeline(settings, run_date=END_DATE, full_refresh=True)


def test_failed_run_rolls_back_and_is_audited(settings):
    settings.products_file.write_text("{not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        run_pipeline(settings)

    assert scalar(settings, "SELECT status FROM etl_audit_logs") == "FAILED"
    assert "JSONDecodeError" in scalar(settings, "SELECT error_message FROM etl_audit_logs")
    assert scalar(settings, "SELECT count(*) FROM fact_sales") == 0


def test_missing_input_file_fails_cleanly(settings):
    settings.sales_file.unlink()
    with pytest.raises(FileNotFoundError):
        run_pipeline(settings)
    assert scalar(settings, "SELECT status FROM etl_audit_logs") == "FAILED"


def test_unreachable_api_falls_back_to_local_feed(settings):
    unreachable = Settings.from_data_dir(
        settings.data_dir,
        exchange_api_url="http://127.0.0.1:9/rates",
        exchange_api_retries=0,
        exchange_api_timeout=0.5,
    )
    audit = run_pipeline(unreachable)
    assert audit.status == "SUCCESS"
    assert audit.rates_source == "local_file"


def test_cli_returns_nonzero_on_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("RETAIL_PULSE_DATA_DIR", str(tmp_path / "empty"))
    assert pipeline.main([]) == 1


def test_cli_generate_and_run(monkeypatch, tmp_path):
    monkeypatch.setenv("RETAIL_PULSE_DATA_DIR", str(tmp_path / "cli"))
    assert pipeline.main(["--generate-sample-data"]) == 0
    assert (tmp_path / "cli" / "warehouse" / "analytics.duckdb").exists()
