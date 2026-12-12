"""Alert rules, sending, the weekly summary and review themes, with fake BigQuery, Telegram
and Gemini. Nothing here touches the network."""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ai import review_themes
from alerts import common as acommon
from alerts import mail, rules, telegram, weekly_summary
from scraper import common

NOW = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)     # Monday 08:00 WIB
FIX = json.loads((Path(__file__).parent / "fixtures" / "alerts.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "DATA_DIR", tmp_path / "bronze")


class FakeWarehouse:
    def __init__(self, **rows):
        self.rows = {telegram.PRICE_SQL: FIX["price_watch"], telegram.RANK_SQL: FIX["search_rank"],
                     telegram.FRESH_SQL: [{"last_ok": NOW - timedelta(hours=5)}],
                     weekly_summary.PRICES_SQL: FIX["week_prices"], weekly_summary.SHARE_SQL: FIX["share"],
                     review_themes.REVIEWS_SQL: FIX["reviews"]}
        self.tables = {}
        self.queries = []

    def query(self, sql):
        self.queries.append(sql)
        return self.rows[sql]

    def replace_table(self, table, rows, schema):
        assert all(set(r) == {c for c, _ in schema} for r in rows)
        self.tables[table] = [dict(r) for r in rows]


# ---------------------------------------------------------------- rules
def test_price_drop_and_new_promo():
    found = rules.price_alerts(FIX["price_watch"], NOW)
    assert [(a["alert_type"], a["competitor_label"]) for a in found] == [
        ("price_drop", "Competitor C"), ("new_promo", "Competitor A")]
    assert "Rp 75.000 → Rp 62.500 (-16.7%)" in found[0]["message"]


def test_price_drop_threshold_is_inclusive():
    row = dict(FIX["price_watch"][0], price_change_pct=-10.0)
    assert rules.price_alerts([row], NOW)
    assert not rules.price_alerts([dict(row, price_change_pct=-9.9)], NOW)


def test_rank_moves():
    messages = [a["message"] for a in rules.rank_alerts(FIX["search_rank"], NOW)]
    assert messages == [
        '⬆️ Competitor B on "serum": #43 → #4',
        '⬇️ Competitor D on "serum": #3 → off page 1',
        '⬆️ Competitor E on "serum": off page 1 → #37',
    ]                       # Competitor A moved 4 places (below the limit); "sunscreen" not scraped today


def test_pipeline_alerts():
    today = date(2026, 12, 14)
    fresh = NOW - timedelta(hours=26)
    assert rules.pipeline_alerts(NOW, today, fresh, {"pages_ok": 12}, 15) == []          # 80% is enough
    kinds = rules.pipeline_alerts(NOW, today, fresh - timedelta(minutes=1), {"pages_ok": 11}, 15, True)
    assert [a["message"].split()[1] for a in kinds] == ["No", "Only", "The"]
    assert rules.pipeline_alerts(NOW, today, None, None, 15)[0]["severity"] == "error"


# ---------------------------------------------------------------- sending
def test_sends_once_and_publishes_history():
    warehouse, sent = FakeWarehouse(), []
    first = telegram.run_alerts(warehouse, sent.append, now=NOW)
    assert first["ok"] and first["new"] == first["sent"] == 5 and len(sent) == 1
    second = telegram.run_alerts(warehouse, sent.append, now=NOW + timedelta(hours=1))
    assert second["new"] == second["sent"] == 0 and len(sent) == 1
    assert len(warehouse.tables["mart.alerts"]) == 5
    assert all(r["sent_at"] for r in warehouse.tables["mart.alerts"])


def test_failed_send_is_retried():
    def broken(text):
        raise acommon.ApiError("HTTP 500")

    warehouse, sent = FakeWarehouse(), []
    assert telegram.run_alerts(warehouse, broken, now=NOW)["ok"] is False
    assert telegram.run_alerts(warehouse, sent.append, now=NOW)["sent"] == 5


def test_waits_without_telegram_and_drops_old_news():
    warehouse, sent = FakeWarehouse(), []
    telegram.run_alerts(warehouse, None, now=NOW)
    old = acommon.read_history("alerts", "alerts")
    assert len(old) == 5 and telegram.pending(old, NOW + timedelta(days=4)) == []


def test_dry_run_saves_nothing():
    warehouse = FakeWarehouse()
    result = telegram.run_alerts(warehouse, None, now=NOW, dry_run=True)
    assert "-16.7%" in result["messages"][0]
    assert acommon.read_history("alerts", "alerts") == [] and warehouse.tables == {}


def test_bigquery_down_still_reports_the_pipeline():
    sent = []
    warehouse = telegram.NoWarehouse(RuntimeError("no credentials"))
    result = telegram.run_alerts(warehouse, sent.append, now=NOW, job_failed=True)
    assert result["ok"] is False and "daily job failed" in sent[0] and "No fresh data" in sent[0]


def test_brand_names_never_leave():
    rows = [dict(FIX["price_watch"][0], product_alias="Somethinc serum")]
    assert telegram.merge_new([], rules.price_alerts(rows, NOW)) == []


def test_long_digest_is_split():
    alerts = [{"message": "x" * 1500} for _ in range(5)]
    parts = telegram.chunks(alerts)
    assert len(parts) == 3 and all(len(text) <= telegram.MAX_MESSAGE for text, _ in parts)


def test_api_error_hides_the_token(monkeypatch):

    def refuse(request, timeout):
        raise acommon.urllib.error.URLError("refused")

    monkeypatch.setattr(acommon.urllib.request, "urlopen", refuse)
    with pytest.raises(acommon.ApiError) as error:
        acommon.post_json("https://api.telegram.org/botSECRET/sendMessage", {})
    assert "SECRET" not in str(error.value)


# ---------------------------------------------------------------- weekly summary
def test_weekly_summary_five_bullets_once_a_week():
    warehouse, sent = FakeWarehouse(), []
    text, ok = weekly_summary.run_weekly(warehouse, sent.append, now=NOW)
    assert ok and sent == [text] and text.count("•") == 5
    assert "biggest drop Competitor C · P2 -16.7%" in text
    assert "DemoSkin sold 40 units" in text and "Competitor B leads" in text
    weekly_summary.run_weekly(warehouse, sent.append, now=NOW + timedelta(days=1))
    assert len(sent) == 1
    weekly_summary.run_weekly(warehouse, sent.append, now=NOW + timedelta(days=7))
    assert len(sent) == 2


def test_weekly_summary_without_history():
    text = weekly_summary.build_summary([], [], [])
    assert text.count("•") == 5 and "no complaint themes yet" in text


def test_no_sales_share_when_no_counter_moved():
    share = [dict(r, est_units_7d=0, est_unit_share_pct=0.0) if not r["is_own_brand"] else r
             for r in FIX["share"]]
    bullet = weekly_summary.sales_bullet(share)
    assert "no competitor sold counter moved" in bullet and "%" not in bullet


# ---------------------------------------------------------------- review themes
def fake_model(prompts):
    def call(prompt):
        prompts.append(prompt)
        return json.dumps(FIX["gemini_themes"])
    return call


def test_review_themes_public_text_only():
    warehouse, prompts = FakeWarehouse(), []
    result = review_themes.run_themes(warehouse, fake_model(prompts), "fake", now=NOW)
    assert result == {"calls": 2, "skipped": 0, "failed": 0}
    assert warehouse.queries == [review_themes.REVIEWS_SQL]          # one table, nothing else
    assert "silver.reviews" in review_themes.REVIEWS_SQL and "sales" not in review_themes.REVIEWS_SQL
    sent = "\n".join(prompts).lower()
    assert "somethinc" not in sent and "@" not in sent and "081234567890" not in sent
    themes = [r["theme"] for r in warehouse.tables["mart.review_themes"]]
    assert "Packaging leaks in delivery" in themes and not any("Somethinc" in t for t in themes)


def test_review_themes_skips_unchanged_reviews_and_survives_errors():
    warehouse, prompts = FakeWarehouse(), []
    review_themes.run_themes(warehouse, fake_model(prompts), "fake", now=NOW)
    again = review_themes.run_themes(warehouse, fake_model(prompts), "fake", now=NOW + timedelta(days=7))
    assert again["skipped"] == 2 and len(prompts) == 2

    def limited(prompt):
        raise acommon.ApiError("HTTP 429")

    warehouse.rows[review_themes.REVIEWS_SQL] = FIX["reviews"][:1]
    failed = review_themes.run_themes(warehouse, limited, "fake", now=NOW + timedelta(days=14))
    assert failed["failed"] == 1 and warehouse.tables["mart.review_themes"]      # old themes kept


# ---------------------------------------------------------------- gmail
class FakeSMTP:
    sent: list = []
    login_error = None

    def __init__(self, host, port, **kwargs):
        assert (host, port) == ("smtp.gmail.com", 465)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def login(self, user, password):
        if self.login_error:
            raise self.login_error
        assert password == "abcdabcdabcdabcd"

    def send_message(self, message):
        self.sent.append(message)


@pytest.fixture
def gmail(monkeypatch):
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(FakeSMTP, "sent", [])
    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd abcd abcd abcd")
    monkeypatch.delenv("ALERT_EMAIL_TO", raising=False)


def test_gmail_sends_alerts(gmail):
    result = telegram.run_alerts(FakeWarehouse(), telegram.default_sender(), now=NOW)
    message, = FakeSMTP.sent
    assert result["sent"] == 5 and message["To"] == "me@example.com"
    assert message["Subject"] == "Brand Command Center: 5 line(s)"
    assert "-16.7%" in message.get_content()


def test_gmail_bad_password_keeps_alerts_pending(gmail, monkeypatch):
    monkeypatch.setattr(FakeSMTP, "login_error", mail.smtplib.SMTPAuthenticationError(535, b"no"))
    assert telegram.run_alerts(FakeWarehouse(), telegram.default_sender(), now=NOW)["ok"] is False
    assert len(telegram.pending(acommon.read_history("alerts", "alerts"), NOW)) == 5


def test_no_sender_when_nothing_configured(monkeypatch):
    for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
    assert telegram.default_sender() is None
