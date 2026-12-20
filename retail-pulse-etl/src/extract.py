"""Extractors for the sales CSV, product catalog JSON and exchange-rate feed (API or file)."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date

import pandas as pd

from src.config import Settings

logger = logging.getLogger(__name__)

RATE_COLUMNS = ["rate_date", "currency", "rate"]


@dataclass
class ExtractedRates:
    """Exchange rates as units of currency per 1 unit of base currency (USD)."""

    frame: pd.DataFrame
    source: str


def extract_sales(settings: Settings) -> pd.DataFrame:
    """Read the sales CSV as strings so that validation (not pandas) decides on types."""
    path = settings.sales_file
    if not path.exists():
        raise FileNotFoundError(f"Sales file not found: {path}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    logger.info("Extracted %d sales rows from %s", len(df), path.name)
    return df


def extract_products(settings: Settings) -> list:
    """Read the product catalog JSON (a list, or an object with a `products` list)."""
    path = settings.products_file
    if not path.exists():
        raise FileNotFoundError(f"Product catalog not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("products") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise ValueError(f"{path.name} must contain a list of products or a 'products' list")
    logger.info("Extracted %d product records from %s", len(records), path.name)
    return records


def parse_rates_payload(
    payload: dict, base_currency: str, start: date | None = None, end: date | None = None
) -> pd.DataFrame:
    """Convert `{"base": "USD", "rates": {date: {CUR: rate}}}` into a long DataFrame."""
    if not isinstance(payload, dict) or not isinstance(payload.get("rates"), dict):
        raise ValueError("Exchange-rate payload must contain a 'rates' object")
    if payload.get("base", base_currency) != base_currency:
        raise ValueError(f"Unsupported base currency {payload.get('base')!r}")

    rows = []
    for day, by_currency in payload["rates"].items():
        rate_date = date.fromisoformat(day)
        if (start and rate_date < start) or (end and rate_date > end):
            continue
        for currency, rate in by_currency.items():
            rows.append((rate_date, str(currency).upper(), float(rate)))
    df = pd.DataFrame(rows, columns=RATE_COLUMNS)
    df["rate_date"] = pd.to_datetime(df["rate_date"])
    return df[df["rate"] > 0].reset_index(drop=True)


def _fetch_rates_from_api(settings: Settings, start: date | None, end: date | None) -> pd.DataFrame:
    params = {}
    if start:
        params["start"] = start.isoformat()
    if end:
        params["end"] = end.isoformat()
    url = settings.exchange_api_url or ""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)

    last_error: Exception | None = None
    for attempt in range(1, settings.exchange_api_retries + 2):
        try:
            request = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=settings.exchange_api_timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return parse_rates_payload(payload, settings.base_currency)
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            last_error = exc
            logger.warning("Exchange-rate API attempt %d failed: %s", attempt, exc)
            if attempt <= settings.exchange_api_retries:
                time.sleep(min(2 ** (attempt - 1) * 0.5, 4))
    raise ConnectionError(f"Exchange-rate API unavailable: {last_error}")


def extract_exchange_rates(
    settings: Settings, start: date | None = None, end: date | None = None
) -> ExtractedRates:
    """Fetch rates from the configured REST API, falling back to the local JSON feed."""
    if settings.exchange_api_url:
        try:
            df = _fetch_rates_from_api(settings, start, end)
            logger.info("Loaded %d exchange rates from API", len(df))
            return ExtractedRates(df, "api")
        except ConnectionError as exc:
            logger.warning("%s; falling back to local feed %s", exc, settings.rates_file.name)

    path = settings.rates_file
    if not path.exists():
        raise FileNotFoundError(f"Exchange-rate feed not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    df = parse_rates_payload(payload, settings.base_currency, start, end)
    logger.info("Loaded %d exchange rates from %s", len(df), path.name)
    return ExtractedRates(df, "local_file")
