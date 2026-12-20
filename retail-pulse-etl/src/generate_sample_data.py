"""Generate realistic sample data: clean rows mixed with deliberately dirty ones."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import random
from datetime import UTC, date, datetime, timedelta

from src.config import Settings, get_settings, setup_logging

logger = logging.getLogger(__name__)

CATEGORIES = {
    "Electronics": ["Aurora", "Voltix", "Nimbus"],
    "Home & Kitchen": ["Hearth", "Casa", "Brewline"],
    "Apparel": ["Northwind", "Thread&Co", "Urbanic"],
    "Sports": ["Peak", "Stride", "Orbit"],
    "Beauty": ["Lumen", "Petal", "Glow"],
}
ADJECTIVES = ["Smart", "Classic", "Pro", "Eco", "Ultra", "Compact", "Premium", "Essential"]
NOUNS = {
    "Electronics": ["Headphones", "Speaker", "Charger", "Webcam", "Keyboard"],
    "Home & Kitchen": ["Blender", "Kettle", "Toaster", "Lamp", "Cookware Set"],
    "Apparel": ["Jacket", "Sneakers", "Hoodie", "Backpack", "Jeans"],
    "Sports": ["Yoga Mat", "Dumbbells", "Water Bottle", "Running Belt", "Skipping Rope"],
    "Beauty": ["Face Serum", "Moisturizer", "Shampoo", "Lip Balm", "Perfume"],
}
PAYMENT_METHODS = ["credit_card", "debit_card", "paypal", "cash", "bank_transfer"]
BASE_RATES = {"EUR": 0.92, "GBP": 0.79, "JPY": 150.0, "CAD": 1.36, "AUD": 1.52, "INR": 83.0}
CURRENCY_WEIGHTS = {"USD": 40, "EUR": 20, "GBP": 12, "JPY": 8, "CAD": 8, "AUD": 6, "INR": 6}

SALES_COLUMNS = [
    "transaction_id",
    "order_date",
    "product_id",
    "customer_id",
    "store_id",
    "quantity",
    "unit_price",
    "currency",
    "discount_pct",
    "payment_method",
]


def _build_products(rng: random.Random, n_products: int, end: date) -> list[dict]:
    products = []
    categories = list(CATEGORIES)
    for i in range(1, n_products + 1):
        category = categories[i % len(categories)]
        price = round(rng.uniform(8, 400), 2)
        products.append(
            {
                "product_id": f"P{i:04d}",
                "name": f"{rng.choice(ADJECTIVES)} {rng.choice(NOUNS[category])}",
                "category": category,
                "brand": rng.choice(CATEGORIES[category]),
                "list_price_usd": price,
                "unit_cost": round(price * rng.uniform(0.35, 0.7), 2),
                "is_active": rng.random() > 0.08,
                "updated_at": datetime.combine(
                    end - timedelta(days=rng.randint(10, 90)), datetime.min.time()
                ).isoformat(),
            }
        )
    return products


def _dirty_products(rng: random.Random, products: list[dict]) -> list[dict]:
    """Add stale duplicates, a renamed update and a few invalid records."""
    out = [dict(p) for p in products]
    # Newer version of an existing product (should win on dedupe)
    newer = dict(products[0], name=products[0]["name"] + " v2", updated_at="2099-01-01T00:00:00")
    out.append(newer)
    # Older stale duplicate of another product (should lose on dedupe)
    out.append(dict(products[1], name="STALE NAME", updated_at="2000-01-01T00:00:00"))
    # Invalid records
    out.append({"product_id": "", "name": "No id", "category": "Sports", "unit_cost": 5})
    out.append(dict(products[2], product_id="P9001", name="  ", updated_at="2025-01-01T00:00:00"))
    out.append(dict(products[3], product_id="P9002", unit_cost=-4.0))
    out.append(dict(products[4], product_id="P9003", updated_at="not-a-timestamp"))
    rng.shuffle(out)
    return out


def _build_rates(rng: random.Random, start: date, end: date) -> dict[str, dict[str, float]]:
    """Daily random-walk rates (units of currency per 1 USD); weekends are missing on purpose."""
    current = dict(BASE_RATES)
    rates: dict[str, dict[str, float]] = {}
    day = start
    while day <= end:
        for cur in current:
            current[cur] *= 1 + rng.uniform(-0.004, 0.004)
        if day.weekday() < 5:
            rates[day.isoformat()] = {c: round(v, 4) for c, v in current.items()}
        day += timedelta(days=1)
    return rates


def _to_local_price(price_usd: float, currency: str, rate: float) -> str:
    if currency == "USD":
        return f"{price_usd:.2f}"
    local = price_usd * rate
    return f"{local:.0f}" if currency == "JPY" else f"{local:.2f}"


def _build_sales(
    rng: random.Random,
    products: list[dict],
    rates: dict[str, dict[str, float]],
    n_sales: int,
    start: date,
    end: date,
) -> list[dict]:
    days = (end - start).days
    currencies = list(CURRENCY_WEIGHTS)
    weights = list(CURRENCY_WEIGHTS.values())
    sorted_rate_days = sorted(rates)
    rows: list[dict] = []
    for i in range(1, n_sales + 1):
        day = start + timedelta(days=rng.randint(0, days))
        product = rng.choice(products)
        currency = rng.choices(currencies, weights)[0]
        rate_day = max((d for d in sorted_rate_days if d <= day.isoformat()), default=None)
        rate = rates[rate_day][currency] if currency != "USD" and rate_day else 1.0
        jitter = rng.uniform(0.9, 1.1)
        rows.append(
            {
                "transaction_id": f"T{i:07d}",
                "order_date": day.isoformat(),
                "product_id": product["product_id"],
                "customer_id": f"C{rng.randint(1, 600):05d}",
                "store_id": f"S{rng.randint(1, 12):02d}",
                "quantity": str(rng.choices([1, 2, 3, 4, 5, 10], [45, 25, 12, 8, 6, 4])[0]),
                "unit_price": _to_local_price(product["list_price_usd"] * jitter, currency, rate),
                "currency": currency,
                "discount_pct": str(rng.choices([0, 5, 10, 15, 25], [60, 15, 12, 8, 5])[0]),
                "payment_method": rng.choice(PAYMENT_METHODS),
            }
        )
    return rows


def _inject_dirt(rng: random.Random, rows: list[dict], end: date) -> list[dict]:
    """Corrupt ~10% of rows with realistic defects and append exact duplicates."""
    n = len(rows)
    defects = [
        lambda r: r.update(quantity=str(-rng.randint(1, 5))),
        lambda r: r.update(quantity="0"),
        lambda r: r.update(quantity="two"),
        lambda r: r.update(unit_price=""),
        lambda r: r.update(unit_price="-19.99"),
        lambda r: r.update(order_date="2025-13-45"),
        lambda r: r.update(order_date="yesterday"),
        lambda r: r.update(order_date=(end + timedelta(days=400)).isoformat()),
        lambda r: r.update(product_id=""),
        lambda r: r.update(product_id="P_UNKNOWN"),
        lambda r: r.update(currency="XXX"),
        lambda r: r.update(currency="US"),
        lambda r: r.update(discount_pct="150"),
        lambda r: r.update(payment_method="bitcoin"),
        lambda r: r.update(customer_id=""),
        lambda r: r.update(transaction_id=""),
    ]
    for idx in rng.sample(range(n), k=int(n * 0.07)):
        rng.choice(defects)(rows[idx])

    # Harmless formatting noise that cleaning must repair (not reject)
    for idx in rng.sample(range(n), k=int(n * 0.05)):
        rows[idx]["currency"] = rows[idx]["currency"].lower()
        rows[idx]["product_id"] = f" {rows[idx]['product_id']} "
        rows[idx]["payment_method"] = rows[idx]["payment_method"].upper().replace("_", " ")

    # Exact duplicate re-sends (at-least-once delivery)
    rows.extend(dict(rows[idx]) for idx in rng.sample(range(n), k=int(n * 0.03)))
    rng.shuffle(rows)
    return rows


def generate(
    settings: Settings,
    seed: int = 42,
    n_sales: int = 2000,
    n_products: int = 40,
    days: int = 60,
    end_date: date | None = None,
) -> dict[str, int]:
    """Write sales CSV, products JSON and exchange-rate JSON feed into `settings.raw_dir`."""
    rng = random.Random(seed)
    end = end_date or date.today()
    start = end - timedelta(days=days - 1)
    settings.ensure_dirs()

    products = _build_products(rng, n_products, end)
    rates = _build_rates(rng, start - timedelta(days=7), end)
    sales = _inject_dirt(rng, _build_sales(rng, products, rates, n_sales, start, end), end)

    with settings.sales_file.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SALES_COLUMNS)
        writer.writeheader()
        writer.writerows(sales)

    dirty_products = _dirty_products(rng, products)
    settings.products_file.write_text(
        json.dumps(
            {"generated_at": datetime.now(UTC).isoformat(), "products": dirty_products},
            indent=2,
        ),
        encoding="utf-8",
    )
    settings.rates_file.write_text(
        json.dumps(
            {
                "base": settings.base_currency,
                "source": "local-mock-feed",
                "generated_at": datetime.now(UTC).isoformat(),
                "rates": rates,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    counts = {
        "sales_rows": len(sales),
        "product_records": len(dirty_products),
        "rate_days": len(rates),
    }
    logger.info("Sample data written to %s: %s", settings.raw_dir, counts)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate sample retail data.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--sales", type=int, default=2000, help="Number of base sales rows")
    parser.add_argument("--products", type=int, default=40)
    parser.add_argument("--days", type=int, default=60, help="History window in days")
    parser.add_argument("--end-date", type=date.fromisoformat, default=None, help="YYYY-MM-DD")
    args = parser.parse_args(argv)

    settings = get_settings()
    setup_logging(settings.log_level)
    generate(settings, args.seed, args.sales, args.products, args.days, args.end_date)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
