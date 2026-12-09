"""Generate fictional "DemoSkin" orders, shaped like a marketplace seller-center order export.

DemoSkin is made up; no real customer data exists anywhere in this project. Orders contain no
buyer names, phones or addresses, only province-level region (like a real export minus the PII).

Deterministic: the same date always produces the same orders (the random generator is seeded
with the date), so re-running a day gives identical rows and the loader stays idempotent.

Patterns built in, so the dashboard has something to find:
- weekends sell ~15% more; payday (25th to 1st) ~35% more; 12.12 and 11.11 campaigns ~3x
- a slow upward trend over time
- ~4% cancelled and ~1.5% returned orders

Usage:
  python scripts/gen_own_sales.py                  # today (WIB) only, used by the daily run
  python scripts/gen_own_sales.py --backfill 90    # the 90 days up to today, one file per day
  python scripts/gen_own_sales.py --date 2026-11-30
Writes data/bronze/<date>/raw_own_sales.jsonl
"""
from __future__ import annotations

import argparse
import logging
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scraper.common import WIB, bronze_path, setup_logging, today_wib, write_jsonl  # noqa: E402

log = logging.getLogger("gen_own_sales")
BRAND = "DemoSkin"
EPOCH = date(2026, 1, 1)           # trend is measured from here
BASE_ORDERS_PER_DAY = 40

# sku, product name, list price (Rp), popularity weight
CATALOG = [
    ("DS-SRM-NIA-20", "DemoSkin Niacinamide 10% Brightening Serum 20ml", 89_000, 30),
    ("DS-SRM-VTC-20", "DemoSkin Vitamin C 5% Glow Serum 20ml", 95_000, 20),
    ("DS-SUN-GEL-50", "DemoSkin Aqua Sun Gel SPF50 PA++++ 50ml", 69_000, 35),
    ("DS-MST-CER-30", "DemoSkin Ceramide Barrier Moisturizer 30g", 79_000, 18),
    ("DS-TNR-BHA-100", "DemoSkin 2% BHA Clarifying Toner 100ml", 72_000, 12),
    ("DS-BND-GLOW", "DemoSkin Glow Bundle (Serum Vit C + Sun Gel)", 149_000, 8),
]
PROVINCES = [("DKI Jakarta", 18), ("Jawa Barat", 22), ("Jawa Timur", 16), ("Jawa Tengah", 12),
             ("Banten", 8), ("Sumatera Utara", 6), ("DI Yogyakarta", 4), ("Bali", 3),
             ("Sulawesi Selatan", 4), ("Kalimantan Timur", 3), ("Riau", 4)]
PAYMENTS = [("COD", 22), ("GoPay", 28), ("Transfer Bank", 15), ("Kartu Kredit", 5),
            ("OVO", 10), ("DANA", 12), ("Paylater", 8)]
COURIERS = [("J&T Express", 30), ("SiCepat", 25), ("JNE", 20), ("AnterAja", 10), ("GoSend", 8), ("GrabExpress", 7)]
SHIPPING_FEE = {"GoSend": 18_000, "GrabExpress": 18_000}


def _pick(rng: random.Random, options: list[tuple]) -> tuple:
    return rng.choices(options, weights=[o[-1] for o in options], k=1)[0]


def demand_factor(d: date) -> float:
    """How busy a day is compared with a normal weekday."""
    f = 1.0 + 0.004 * max((d - EPOCH).days, 0) / 3       # ~+0.13% per day trend
    if d.weekday() >= 5:
        f *= 1.15
    if d.day >= 25 or d.day == 1:
        f *= 1.35
    if (d.month, d.day) in ((11, 11), (12, 12)):
        f *= 3.0
    return f


def discount_pct(d: date, rng: random.Random) -> int:
    """Campaign days get deeper discounts; otherwise 0-20%."""
    if (d.month, d.day) in ((11, 11), (12, 12)):
        return rng.choice([30, 35, 40])
    return rng.choice([0, 0, 5, 10, 10, 15, 20])


def orders_for_day(d: date) -> list[dict[str, Any]]:
    rng = random.Random(f"{BRAND}-{d.isoformat()}")
    n_orders = max(1, int(rng.gauss(BASE_ORDERS_PER_DAY * demand_factor(d), 6)))
    rows: list[dict[str, Any]] = []
    for i in range(1, n_orders + 1):
        # order time: mostly evenings in Jakarta time, stored in UTC
        hour = min(23, max(0, int(rng.gauss(19, 4))))
        created_wib = datetime.combine(d, time(hour, rng.randrange(60), rng.randrange(60)), tzinfo=WIB)
        status = rng.choices(["Selesai", "Dibatalkan", "Dikembalikan"], weights=[94.5, 4, 1.5])[0]
        province = _pick(rng, PROVINCES)[0]
        payment = _pick(rng, PAYMENTS)[0]
        courier = _pick(rng, COURIERS)[0]
        order_id = f"DS{d:%y%m%d}{i:04d}"
        for line_no in range(1, rng.choices([1, 2, 3], weights=[75, 20, 5])[0] + 1):
            sku, name, price, _ = _pick(rng, CATALOG)
            qty = rng.choices([1, 2, 3], weights=[80, 15, 5])[0]
            disc = discount_pct(d, rng)
            unit_paid = int(round(price * (100 - disc) / 100, -2))
            rows.append({
                "scrape_date": d.isoformat(),           # export date = partition key in bronze
                "order_id": order_id,
                "order_line": line_no,
                "order_created_at": created_wib.astimezone(timezone.utc).isoformat(),
                "order_status": status,
                "sku": sku,
                "product_name": name,
                "quantity": qty,
                "unit_list_price": price,
                "discount_pct": disc,
                "unit_paid_price": unit_paid,
                "line_total": unit_paid * qty if status == "Selesai" else 0,
                "shipping_fee": SHIPPING_FEE.get(courier, 10_000) if line_no == 1 else 0,
                "payment_method": payment,
                "courier": courier,
                "shipping_province": province,
                "brand": BRAND,
                "is_synthetic": True,
            })
    return rows


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="generate this day, YYYY-MM-DD (default: today WIB)")
    ap.add_argument("--backfill", type=int, default=0, help="generate this many days ending today")
    opts = ap.parse_args(argv)
    end = date.fromisoformat(opts.date) if opts.date else today_wib()
    days = [end - timedelta(days=k) for k in range(max(opts.backfill, 1) - 1, -1, -1)]
    for d in days:
        rows = orders_for_day(d)
        write_jsonl(rows, bronze_path("raw_own_sales", d))
        log.info("own sales %s: %d order lines", d, len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
