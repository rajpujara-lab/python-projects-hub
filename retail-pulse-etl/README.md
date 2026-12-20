# retail-pulse-etl

Multi-source retail & exchange-rate ETL pipeline with strict data-quality validation, a DuckDB star-schema warehouse and a Streamlit monitoring/analytics dashboard. Runs fully offline: no paid APIs, no cloud services.

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Raw sources (data/raw)"]
        A[sales_transactions.csv]
        B[products.json]
        C[exchange rates<br/>REST API or exchange_rates.json]
    end

    subgraph Pipeline["src/pipeline.py"]
        E[extract.py<br/>CSV / JSON / API + fallback]
        T[transform.py<br/>clean, Pydantic v2 validation,<br/>dedupe, FX to USD]
        L[load.py<br/>idempotent upsert<br/>in one transaction]
    end

    subgraph DW["DuckDB: data/warehouse/analytics.duckdb"]
        DP[(dim_products)]
        DD[(dim_dates)]
        FS[(fact_sales)]
        AU[(etl_audit_logs)]
        RJ[(etl_rejected_records)]
    end

    Q[data/rejected/*.csv<br/>quarantined rows + reasons]
    D[Streamlit dashboard<br/>src/dashboard.py]

    A --> E
    B --> E
    C --> E
    E --> T --> L
    T -- invalid rows --> Q
    L --> DP & DD & FS & AU & RJ
    DW --> D
```

```text
CSV/JSON/API --> extract --> transform --> load --> DuckDB star schema --> Streamlit
                               |  (invalid rows)                  |
                               +--> data/rejected/*.csv            +--> etl_audit_logs / etl_rejected_records
```

### Star schema

| Table | Grain / key | Notes |
|---|---|---|
| `fact_sales` | 1 row per `transaction_id` (PK) | Quantity, local price, exchange rate, gross/discount/net **USD** amounts, `run_id` lineage |
| `dim_products` | `product_id` (PK) | Newest catalog version wins (by `updated_at`) |
| `dim_dates` | `date_key` = `YYYYMMDD` (PK) | Gap-free calendar: year, quarter, month, week, weekday, weekend flag |
| `etl_audit_logs` | `run_id` (PK) | One row per run: status, mode, duration, rows extracted/inserted/updated/rejected, error message |
| `etl_rejected_records` | per rejected record | Source, record key, error reason, raw payload (also written to `data/rejected/`) |

### How the pipeline works

1. **Extract** - sales CSV is read as strings (validation, not pandas, decides types); product JSON; exchange rates from `RETAIL_PULSE_EXCHANGE_API_URL` (retries + timeout) with automatic **fallback** to `data/raw/exchange_rates.json`. With no URL configured the local feed is used.
2. **Transform**
   - Pydantic v2 schemas (`SalesRecord`, `ProductRecord`) enforce types, ranges, ISO dates, 3-letter currency codes and allowed payment methods. Formatting noise (case, whitespace, `Credit Card` vs `credit_card`) is repaired; real defects are rejected with a field-level reason.
   - Deduplication: last `transaction_id` wins (earlier copies quarantined); newest product version wins.
   - Referential integrity: sales for unknown products are rejected.
   - Currency normalization: `USD = local / rate` using the latest rate on or before the order date (weekend gaps forward-filled up to `RETAIL_PULSE_MAX_RATE_STALENESS_DAYS`, otherwise rejected).
3. **Load** - `INSERT ... ON CONFLICT DO UPDATE` upserts inside a single transaction (all-or-nothing). Re-running is **idempotent**. Every run - including failed ones - writes an `etl_audit_logs` row.

Accounting invariant: `inserted + updated + rejected = extracted` for runs without `--date`.

## Setup

Requires Python 3.11+.

```bash
# Linux / macOS
make install                        # creates .venv and installs requirements
# Windows (PowerShell)
python -m venv .venv; .\.venv\Scripts\python -m pip install -r requirements.txt
```

Optional: `cp .env.example .env` and adjust settings (all have defaults).

## Usage

Commands below use `python`; activate the venv first (or use `.venv/bin/python` / `.venv\Scripts\python`).

```bash
python -m src.generate_sample_data           # create dirty+clean sample data in data/raw
python -m src.pipeline                       # incremental, idempotent upsert of everything
python -m src.pipeline --date 2025-01-31     # only sales whose order_date is that day
python -m src.pipeline --full-refresh        # wipe fact/dimension tables and rebuild
python -m src.pipeline --generate-sample-data  # generate sample data first if missing
python -m src.pipeline --schedule            # run now, then on cron (APScheduler)
python -m src.pipeline --schedule --cron "*/15 * * * *"
streamlit run src/dashboard.py               # dashboard at http://localhost:8501
```

`--date` and `--full-refresh` are mutually exclusive. With `--date`, rows from other days are *skipped* (not rejected). The CLI exits non-zero when a run fails.

Equivalent `make` targets: `make data run run-date DATE=2025-01-31 full-refresh schedule dashboard test lint format check`.

### Dashboard

- **Pipeline health** - last run status, duration, success rate, warehouse row counts, rows per run, run history.
- **Data quality** - rejections by reason/run/source, filterable quarantine table, CSV download.
- **Sales analytics** - KPIs (net/gross revenue, discounts, orders, AOV, customers), daily revenue with 7-day average, category/product/payment/currency/weekday breakdowns, date and category filters.

> DuckDB allows one writer process at a time. The dashboard opens short-lived read-only connections and retries briefly, so a view during an ETL run may show a short "warehouse busy" message - just click *Refresh data*.

### Exchange-rate API contract

If `RETAIL_PULSE_EXCHANGE_API_URL` is set, the pipeline calls it (with optional `?start=YYYY-MM-DD&end=YYYY-MM-DD`) and expects:

```json
{"base": "USD", "rates": {"2025-01-31": {"EUR": 0.92, "GBP": 0.79}}}
```

Rates are *units of currency per 1 USD*. On any failure it logs a warning and falls back to the local JSON feed; the source used (`api` / `local_file`) is recorded in `etl_audit_logs.rates_source`.

## Docker

```bash
docker compose up --build                      # ETL once -> dashboard on :8501
docker compose --profile scheduler up -d       # also run the cron scheduler
docker compose down
```

`./data` is bind-mounted into the containers. The container user has UID 1000; on Linux hosts make sure `./data` is writable by it.

## Testing & quality

```bash
python -m pytest -q          # unit tests + end-to-end test on a temporary DuckDB
python -m ruff check . && python -m ruff format --check .
```

## Project layout

```text
retail-pulse-etl/
├── data/{raw,rejected,warehouse}/   # generated inputs, quarantined rows, analytics.duckdb
├── src/
│   ├── config.py                    # paths, settings (env/.env), logging
│   ├── generate_sample_data.py      # realistic dirty + clean sample data
│   ├── extract.py                   # CSV, JSON and exchange-rate extractors (API + fallback)
│   ├── transform.py                 # cleaning, Pydantic validation, dedupe, USD normalization
│   ├── load.py                      # DuckDB star schema, upserts, audit + rejection logs
│   ├── pipeline.py                  # orchestrator + CLI + APScheduler
│   └── dashboard.py                 # Streamlit UI
├── tests/                           # test_transform.py, test_pipeline.py
├── Dockerfile  docker-compose.yml  Makefile  requirements.txt  ruff.toml  .env.example
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `RETAIL_PULSE_DATA_DIR` | `./data` | Root of `raw/`, `rejected/`, `warehouse/` |
| `RETAIL_PULSE_DB_PATH` | `<data>/warehouse/analytics.duckdb` | DuckDB file |
| `RETAIL_PULSE_EXCHANGE_API_URL` | _(empty)_ | Optional rates API; empty = local feed |
| `RETAIL_PULSE_EXCHANGE_API_TIMEOUT` / `_RETRIES` | `5` / `2` | API call behaviour |
| `RETAIL_PULSE_MAX_RATE_STALENESS_DAYS` | `7` | Max age of a forward-filled rate |
| `RETAIL_PULSE_SCHEDULE_CRON` | `0 2 * * *` | Cron for `--schedule` |
| `RETAIL_PULSE_LOG_LEVEL` | `INFO` | Logging level |
