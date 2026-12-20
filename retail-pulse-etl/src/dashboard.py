"""Streamlit dashboard: pipeline health, data-quality rejections and sales analytics.

Run with:  streamlit run src/dashboard.py
"""

from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

# Allow `streamlit run src/dashboard.py` from the project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings  # noqa: E402

PAGE_TITLE = "Retail Pulse ETL"
RUN_COLORS = {"SUCCESS": "#2e9e5b", "FAILED": "#d64545"}


# --------------------------------------------------------------------------- data access
def _connect(db_path: str) -> duckdb.DuckDBPyConnection:
    """Open a short-lived read-only connection (retrying while a pipeline run holds the lock)."""
    last_error: Exception | None = None
    for _ in range(4):
        try:
            return duckdb.connect(db_path, read_only=True)
        except duckdb.IOException as exc:
            last_error = exc
            time.sleep(0.5)
    raise RuntimeError(f"Warehouse is busy or unreadable: {last_error}")


@st.cache_data(ttl=30, show_spinner=False)
def query(db_path: str, sql: str, params: tuple = ()) -> pd.DataFrame:
    con = _connect(db_path)
    try:
        return con.execute(sql, list(params)).df()
    finally:
        con.close()


def reason_category(reason: str) -> str:
    """Collapse row-specific error text into a stable bucket for charting."""
    if reason.startswith("unknown product_id"):
        return "unknown product_id"
    if reason.startswith("no exchange rate"):
        return "no exchange rate"
    if reason.startswith("duplicate"):
        return "duplicate transaction_id"
    if reason.startswith("superseded"):
        return "superseded product version"
    return reason.split("; ")[0].split(":")[0] + " invalid"


def sales_filter(start: date, end: date, categories: tuple[str, ...]) -> tuple[str, tuple]:
    clause = "d.full_date BETWEEN ? AND ?"
    params: list = [start, end]
    if categories:
        clause += f" AND p.category IN ({', '.join('?' * len(categories))})"
        params += list(categories)
    return clause, tuple(params)


SALES_FROM = (
    "FROM fact_sales f JOIN dim_dates d USING (date_key) JOIN dim_products p USING (product_id)"
)


def kpis(db: str, where: str, params: tuple) -> dict:
    frame = query(
        db,
        f"""SELECT CAST(coalesce(sum(f.net_amount_usd), 0) AS DOUBLE) AS net,
                   CAST(coalesce(sum(f.gross_amount_usd), 0) AS DOUBLE) AS gross,
                   CAST(coalesce(sum(f.discount_amount_usd), 0) AS DOUBLE) AS discount,
                   count(*) AS orders, coalesce(sum(f.quantity), 0) AS units,
                   count(DISTINCT f.customer_id) AS customers
            {SALES_FROM} WHERE {where}""",
        params,
    )
    # to_dict keeps int columns as ints (Series.iloc would upcast to float)
    return frame.to_dict("records")[0]


# --------------------------------------------------------------------------- tabs


def render_pipeline_health(db: str) -> None:
    runs = query(db, "SELECT * FROM etl_audit_logs ORDER BY started_at DESC LIMIT 200")
    if runs.empty:
        st.info("No pipeline runs recorded yet. Run `python -m src.pipeline`.")
        return

    last = runs.iloc[0]
    recent = runs.head(30)
    success_rate = (recent["status"] == "SUCCESS").mean() * 100
    c = st.columns(5)
    c[0].metric("Last run", last["status"])
    c[1].metric("Last run started (UTC)", f"{last['started_at']:%Y-%m-%d %H:%M}")
    c[2].metric("Duration", f"{last['duration_seconds']:.2f}s")
    c[3].metric("Success rate (last 30)", f"{success_rate:.0f}%")
    c[4].metric("Total runs", len(runs))
    if last["status"] == "FAILED":
        st.error(f"Latest run {last['run_id']} failed: {last['error_message']}")

    warehouse = query(
        db,
        """SELECT (SELECT count(*) FROM fact_sales) AS fact_sales,
                  (SELECT count(*) FROM dim_products) AS dim_products,
                  (SELECT count(*) FROM dim_dates) AS dim_dates,
                  (SELECT count(*) FROM etl_rejected_records) AS rejected_total""",
    ).to_dict("records")[0]
    w = st.columns(4)
    w[0].metric("fact_sales rows", f"{warehouse['fact_sales']:,}")
    w[1].metric("dim_products rows", f"{warehouse['dim_products']:,}")
    w[2].metric("dim_dates rows", f"{warehouse['dim_dates']:,}")
    w[3].metric("Rejected records (all runs)", f"{warehouse['rejected_total']:,}")

    ordered = runs.sort_values("started_at")
    left, right = st.columns(2)
    outcome = ordered.melt(
        id_vars=["run_id"],
        value_vars=["sales_inserted", "sales_updated", "sales_rejected"],
        var_name="outcome",
        value_name="rows",
    )
    outcome["outcome"] = outcome["outcome"].str.replace("sales_", "")
    left.plotly_chart(
        px.bar(outcome, x="run_id", y="rows", color="outcome", title="Sales rows per run",
               color_discrete_map={"inserted": "#2e9e5b", "updated": "#3b82c4",
                                   "rejected": "#d64545"}),
        width="stretch",
    )  # fmt: skip
    right.plotly_chart(
        px.line(ordered, x="started_at", y="duration_seconds", markers=True,
                color="status", color_discrete_map=RUN_COLORS, title="Run duration (s)"),
        width="stretch",
    )  # fmt: skip

    st.subheader("Run history")
    st.dataframe(runs.drop(columns=["finished_at"]), width="stretch", hide_index=True)


def render_data_quality(db: str) -> None:
    rejected = query(
        db,
        """SELECT run_id, source, record_key, error_reason, raw_record, rejected_at
           FROM etl_rejected_records ORDER BY rejected_at DESC LIMIT 20000""",
    )
    if rejected.empty:
        st.success("No rejected records - all data passed validation.")
        return
    rejected["category"] = rejected["error_reason"].map(reason_category)

    runs = ["All runs", *rejected["run_id"].drop_duplicates().tolist()]
    f = st.columns(3)
    run = f[0].selectbox("Run", runs)
    sources = f[1].multiselect("Source", sorted(rejected["source"].unique()))
    categories = f[2].multiselect("Reason", sorted(rejected["category"].unique()))
    view = rejected
    if run != "All runs":
        view = view[view["run_id"] == run]
    if sources:
        view = view[view["source"].isin(sources)]
    if categories:
        view = view[view["category"].isin(categories)]

    totals = query(
        db, "SELECT coalesce(sum(sales_extracted - sales_skipped), 0) AS n FROM etl_audit_logs"
    ).iloc[0]["n"]
    m = st.columns(3)
    m[0].metric("Rejected records (filtered)", f"{len(view):,}")
    m[1].metric("Distinct reasons", view["category"].nunique())
    sales_rejected = int(rejected["source"].eq("sales").sum())
    m[2].metric(
        "Sales rejection rate (all runs)",
        f"{sales_rejected / totals * 100:.1f}%" if totals else "n/a",
    )

    left, right = st.columns(2)
    by_reason = view.groupby(["category", "source"]).size().reset_index(name="count")
    left.plotly_chart(
        px.bar(by_reason.sort_values("count"), x="count", y="category", color="source",
               orientation="h", title="Rejections by reason"),
        width="stretch",
    )  # fmt: skip
    by_run = view.groupby(["run_id", "source"]).size().reset_index(name="count")
    right.plotly_chart(
        px.bar(by_run, x="run_id", y="count", color="source", title="Rejections by run"),
        width="stretch",
    )  # fmt: skip

    st.subheader("Quarantined records")
    st.dataframe(view.drop(columns=["category"]), width="stretch", hide_index=True)
    st.download_button(
        "Download as CSV",
        view.to_csv(index=False).encode("utf-8"),
        file_name="rejected_records.csv",
        mime="text/csv",
    )


def render_analytics(db: str) -> None:
    bounds = query(db, "SELECT min(full_date) AS lo, max(full_date) AS hi FROM dim_dates").iloc[0]
    if pd.isna(bounds["lo"]) or query(db, "SELECT count(*) AS n FROM fact_sales").iloc[0]["n"] == 0:
        st.info("The warehouse has no sales yet. Run the pipeline first.")
        return
    lo, hi = pd.Timestamp(bounds["lo"]).date(), pd.Timestamp(bounds["hi"]).date()

    f = st.columns([2, 3])
    picked = f[0].date_input("Order date range", (lo, hi), min_value=lo, max_value=hi)
    start, end = (picked[0], picked[-1]) if len(picked) else (lo, hi)
    all_categories = query(db, "SELECT DISTINCT category FROM dim_products ORDER BY 1")["category"]
    selected = f[1].multiselect("Category", all_categories.tolist())
    where, params = sales_filter(start, end, tuple(selected))

    k = kpis(db, where, params)
    if k["orders"] == 0:
        st.warning("No sales match the selected filters.")
        return
    m = st.columns(6)
    m[0].metric("Net revenue (USD)", f"${k['net']:,.0f}")
    m[1].metric("Gross revenue (USD)", f"${k['gross']:,.0f}")
    m[2].metric("Discounts (USD)", f"${k['discount']:,.0f}")
    m[3].metric("Orders", f"{k['orders']:,}")
    m[4].metric("Avg order value", f"${k['net'] / k['orders']:,.2f}")
    m[5].metric("Customers", f"{k['customers']:,}")

    daily = query(
        db,
        f"""SELECT d.full_date AS date, CAST(sum(f.net_amount_usd) AS DOUBLE) AS net_revenue
            {SALES_FROM} WHERE {where} GROUP BY 1 ORDER BY 1""",
        params,
    )
    daily["7-day average"] = daily["net_revenue"].rolling(7, min_periods=1).mean()
    st.plotly_chart(
        px.line(
            daily, x="date", y=["net_revenue", "7-day average"], title="Daily net revenue (USD)"
        ),
        width="stretch",
    )

    def grouped(expr: str, limit: int = 10) -> pd.DataFrame:
        return query(
            db,
            f"""SELECT {expr} AS label, CAST(sum(f.net_amount_usd) AS DOUBLE) AS net_revenue,
                       sum(f.quantity) AS units
                {SALES_FROM} WHERE {where} GROUP BY 1 ORDER BY 2 DESC LIMIT {limit}""",
            params,
        )

    a, b = st.columns(2)
    a.plotly_chart(
        px.bar(grouped("p.category"), x="label", y="net_revenue", title="Revenue by category",
               labels={"label": "category"}),
        width="stretch",
    )  # fmt: skip
    b.plotly_chart(
        px.bar(grouped("p.name || ' (' || p.product_id || ')'").sort_values("net_revenue"),
               x="net_revenue", y="label", orientation="h", title="Top 10 products",
               labels={"label": "product"}),
        width="stretch",
    )  # fmt: skip

    c, d, e = st.columns(3)
    c.plotly_chart(
        px.pie(grouped("f.payment_method"), names="label", values="net_revenue", hole=0.45,
               title="Payment methods"),
        width="stretch",
    )  # fmt: skip
    d.plotly_chart(
        px.bar(grouped("f.currency"), x="label", y="net_revenue",
               title="Revenue by original currency (USD)", labels={"label": "currency"}),
        width="stretch",
    )  # fmt: skip
    weekday = grouped("d.day_of_week || ' ' || d.day_name", limit=7).sort_values("label")
    e.plotly_chart(
        px.bar(weekday, x="label", y="net_revenue", title="Revenue by weekday",
               labels={"label": "weekday"}),
        width="stretch",
    )  # fmt: skip


# --------------------------------------------------------------------------- app
def main() -> None:
    st.set_page_config(page_title=PAGE_TITLE, page_icon="📈", layout="wide")
    st.title("📈 Retail Pulse ETL")
    st.caption("Pipeline health, data quality and sales analytics on the DuckDB star schema")

    settings = get_settings()
    db = str(settings.db_path)
    with st.sidebar:
        st.header("Controls")
        if st.button("Refresh data", width="stretch"):
            st.cache_data.clear()
            st.rerun()
        st.caption(f"Warehouse: `{settings.db_path}`")

    if not Path(db).exists():
        st.warning(
            "Warehouse not found. Generate data and run the pipeline first:\n\n"
            "`python -m src.generate_sample_data && python -m src.pipeline`"
        )
        return

    try:
        health, quality, analytics = st.tabs(
            ["🩺 Pipeline health", "🧪 Data quality", "💰 Sales analytics"]
        )
        with health:
            render_pipeline_health(db)
        with quality:
            render_data_quality(db)
        with analytics:
            render_analytics(db)
    except (RuntimeError, duckdb.Error) as exc:
        st.error(f"Could not read the warehouse: {exc}")


main()
