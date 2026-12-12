import pytest

from quality.validate import FALLBACK, PRICE_JUMP, Issue, check_rows
from repair.classify import BLOCKED, LAYOUT_CHANGED, OK, SUSPECT_VALUE, classify_day, classify_page, page_problem
from tests.test_validate import DAY, bronze_rows, broken

REAL = bronze_rows()[0]


def page(**kw):
    return {**REAL, **kw}


@pytest.mark.parametrize("row, reason", [
    (page(status="BLOCKED", html="", error="captcha"), "refused"),
    (page(http_status=403), "HTTP 403"),
    (page(http_status=429), "HTTP 429"),
    (page(status="ERROR", html=""), "empty page"),
    (page(html="<html><body><h1>Security Check</h1><p>Slide to verify</p></body></html>"), "CAPTCHA"),
    (page(final_url="https://www.tokopedia.com/login?ld=x", html="<p>" + "Masuk ke akun " * 30 + "</p>"), "login"),
    (page(html="<html><body><p>Masuk Diperlukan</p>" + "<p>teks</p>" * 50 + "</body></html>"), "login"),
    (page(html="<html><body><p>Memuat...</p></body></html>"), "empty page"),
])
def test_blocked_pages(row, reason):
    assert reason in page_problem(row)
    category, _ = classify_page(row, [Issue("k", "price", FALLBACK, "x")])
    assert category == BLOCKED                     # blocked wins: never sent to the AI


def test_real_page_with_header_login_button_is_not_blocked():
    """Every Tokopedia page has a 'Masuk' button in its header; that is not a login wall."""
    assert page_problem(REAL) is None


def test_layout_changed_suspect_and_ok():
    assert classify_page(REAL, [Issue("k", "price", FALLBACK, "x")])[0] == LAYOUT_CHANGED
    assert classify_page(REAL, [Issue("k", "price", PRICE_JUMP, "+52%")])[0] == SUSPECT_VALUE
    assert classify_page(REAL, [Issue("k", "price", PRICE_JUMP, "+52%")], systematic_jump=True)[0] == LAYOUT_CHANGED
    assert classify_page(REAL, []) == (OK, "")


def test_broken_selector_classifies_every_page_as_layout_changed():
    rows = bronze_rows()
    classes = classify_day(rows, check_rows(rows, DAY, broken(), prev={}))
    assert {c for c, _ in classes.values()} == {LAYOUT_CHANGED}


def test_one_price_jump_is_suspect_but_most_pages_jumping_is_layout():
    rows = bronze_rows()
    one = {rows[0]["product_key"]: 40_000}                       # 83.000 vs 40.000 = +108%
    classes = classify_day(rows, check_rows(rows, DAY, prev=one))
    assert [c for c, _ in classes.values()].count(SUSPECT_VALUE) == 1
    all_jump = {r["product_key"]: 10_000 for r in rows}
    classes = classify_day(rows, check_rows(rows, DAY, prev=all_jump))
    assert {c for c, _ in classes.values()} == {LAYOUT_CHANGED}
