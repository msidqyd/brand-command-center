from datetime import date

from loader.bq_load import SCHEMAS, check_rows
from scripts.gen_own_sales import demand_factor, orders_for_day


def test_same_day_same_orders():
    assert orders_for_day(date(2026, 11, 3)) == orders_for_day(date(2026, 11, 3))
    assert orders_for_day(date(2026, 11, 3)) != orders_for_day(date(2026, 11, 4))


def test_rows_match_bronze_schema():
    d = date(2026, 11, 3)
    rows = orders_for_day(d)
    check_rows("raw_own_sales", rows, d)                     # raises if a column is unknown
    assert {c for c, _ in SCHEMAS["raw_own_sales"]} == set(rows[0])


def test_values_are_sensible():
    rows = orders_for_day(date(2026, 11, 3))
    assert all(r["quantity"] >= 1 and r["unit_paid_price"] > 0 for r in rows)
    assert all(r["line_total"] == 0 for r in rows if r["order_status"] != "Selesai")
    assert all(r["is_synthetic"] for r in rows)
    assert len({(r["order_id"], r["order_line"]) for r in rows}) == len(rows)


def test_campaign_day_is_busier():
    assert demand_factor(date(2026, 12, 12)) > 2 * demand_factor(date(2026, 12, 9))
    assert len(orders_for_day(date(2026, 12, 12))) > len(orders_for_day(date(2026, 12, 9)))
