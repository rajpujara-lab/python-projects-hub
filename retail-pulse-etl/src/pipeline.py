"""ETL orchestrator: extract -> transform -> load, with CLI and APScheduler support."""

from __future__ import annotations

import argparse
import logging
import sys
import uuid
from datetime import date, datetime, timedelta

import pandas as pd

from src.config import Settings, get_settings, setup_logging
from src.extract import extract_exchange_rates, extract_products, extract_sales
from src.generate_sample_data import generate
from src.load import AuditRecord, Warehouse, utcnow
from src.transform import build_dim_dates, transform_products, transform_sales

logger = logging.getLogger(__name__)


def _write_rejected_files(settings: Settings, run_id: str, rejected: pd.DataFrame) -> list[str]:
    """Quarantine rejected records as one CSV per source, tagged with the run id."""
    written = []
    if rejected.empty:
        return written
    settings.rejected_dir.mkdir(parents=True, exist_ok=True)
    for source, part in rejected.groupby("source"):
        path = settings.rejected_dir / f"{source}_rejected_{run_id}.csv"
        part.to_csv(path, index=False, encoding="utf-8")
        written.append(str(path))
    return written


def run_pipeline(
    settings: Settings, run_date: date | None = None, full_refresh: bool = False
) -> AuditRecord:
    """Run one ETL cycle. Returns the audit record; raises nothing for data-level problems.

    Infrastructure failures (missing files, unreadable feeds, DB errors) roll back the load,
    are recorded in `etl_audit_logs` with status FAILED, and are re-raised.
    """
    if run_date and full_refresh:
        raise ValueError("--date and --full-refresh are mutually exclusive")

    settings.ensure_dirs()
    started = utcnow()
    run_id = f"run_{started:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}"
    audit = AuditRecord(
        run_id=run_id,
        mode="full_refresh" if full_refresh else "incremental",
        status="FAILED",
        started_at=started,
        finished_at=started,
        run_date=run_date,
    )
    logger.info("Starting %s (mode=%s, date=%s)", run_id, audit.mode, run_date or "all")

    with Warehouse(settings.db_path) as wh:
        error: BaseException | None = None
        try:
            raw_sales = extract_sales(settings)
            raw_products = extract_products(settings)
            rates = extract_exchange_rates(
                settings,
                start=run_date - timedelta(days=settings.max_rate_staleness_days)
                if run_date
                else None,
                end=run_date,
            )
            audit.rates_source = rates.source

            products = transform_products(raw_products)
            known_ids = set(products.valid["product_id"])
            if not full_refresh:
                known_ids |= wh.known_product_ids()
            sales = transform_sales(
                raw_sales,
                rates.frame,
                known_ids,
                run_date=run_date,
                max_staleness_days=settings.max_rate_staleness_days,
            )
            dim_dates = build_dim_dates(sales.valid["order_date"])
            rejected = pd.concat([products.rejected, sales.rejected], ignore_index=True)

            with wh.transaction():
                if full_refresh:
                    wh.truncate_warehouse()
                product_stats = wh.upsert_products(products.valid)
                wh.upsert_dates(dim_dates)
                sales_stats = wh.upsert_sales(sales.valid, run_id)
                wh.log_rejections(run_id, rejected)

            _write_rejected_files(settings, run_id, rejected)

            audit.products_extracted = products.stats["extracted"]
            audit.products_inserted = product_stats.inserted
            audit.products_updated = product_stats.updated
            audit.products_rejected = products.stats["rejected"]
            audit.sales_extracted = sales.stats["extracted"]
            audit.sales_skipped = sales.stats["skipped"]
            audit.sales_inserted = sales_stats.inserted
            audit.sales_updated = sales_stats.updated
            audit.sales_rejected = sales.stats["rejected"]
            audit.status = "SUCCESS"
        except Exception as exc:  # recorded in the audit log, then re-raised
            logger.exception("Pipeline %s failed", run_id)
            audit.error_message = f"{type(exc).__name__}: {exc}"[:2000]
            error = exc
        finally:
            audit.finished_at = utcnow()
            wh.write_audit(audit)

        if error is not None:
            raise error

    logger.info(
        "Finished %s in %.2fs: sales +%d new/%d updated/%d rejected, products +%d/%d/%d",
        run_id, audit.duration_seconds, audit.sales_inserted, audit.sales_updated,
        audit.sales_rejected, audit.products_inserted, audit.products_updated,
        audit.products_rejected,
    )  # fmt: skip
    return audit


def run_scheduled(settings: Settings, cron: str) -> None:
    """Run once immediately, then on the given cron schedule until interrupted."""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    def job() -> None:
        try:
            run_pipeline(settings)
        except Exception:  # keep the scheduler alive; failure is already audited
            logger.error("Scheduled run failed; will retry on next trigger")

    scheduler = BlockingScheduler()
    scheduler.add_job(
        job,
        CronTrigger.from_crontab(cron),
        id="retail_pulse_etl",
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now().astimezone(),
    )
    logger.info("Scheduler started with cron '%s' (Ctrl+C to stop)", cron)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.pipeline", description="retail-pulse-etl pipeline runner"
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="Process only sales whose order_date equals this day (incremental partition)",
    )
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Clear fact/dimension tables and rebuild everything from the raw files",
    )
    parser.add_argument(
        "--schedule", action="store_true", help="Run immediately, then repeat on a cron schedule"
    )
    parser.add_argument("--cron", help="Cron expression for --schedule (default: from settings)")
    parser.add_argument(
        "--generate-sample-data",
        action="store_true",
        help="Generate sample raw files first if they do not exist",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.date and args.full_refresh:
        parser.error("--date and --full-refresh are mutually exclusive")
    if args.schedule and (args.date or args.full_refresh):
        parser.error("--schedule cannot be combined with --date or --full-refresh")

    settings = get_settings()
    setup_logging(settings.log_level)

    if args.generate_sample_data and not settings.sales_file.exists():
        generate(settings)

    try:
        if args.schedule:
            run_scheduled(settings, args.cron or settings.schedule_cron)
        else:
            run_pipeline(settings, run_date=args.date, full_refresh=args.full_refresh)
    except Exception as exc:
        print(f"Pipeline failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
