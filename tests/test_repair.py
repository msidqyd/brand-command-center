"""The auto-repair step end to end, on saved bronze pages, with a fake AI and a fake email sender."""
from datetime import date

import pytest
import yaml

from alerts.common import mentions_brand
from repair import approve, repair
from repair.ai_client import CallFailed
from scraper import common, selectors as sel
from tests.test_validate import DAY, bronze_rows

GOOD = '[data-testid="lblPDPDetailProductPrice"]'
BROKEN = '[data-testid="lblPDPPriceRenamed"]'


class FakeAI:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    def ask(self, prompt, schema=None, context=None):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, "fake/model"


class NoAI:
    def ask(self, *a, **kw):
        raise AssertionError("the AI must not be called")


class Outbox(list):
    def __call__(self, text):
        self.append(text)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Today's bronze file + a selectors.yaml whose price selector is broken, all in tmp_path."""
    monkeypatch.setattr(common, "DATA_DIR", tmp_path / "bronze")
    # Built from the real file, but with price set to ONLY the broken selector, whatever the real
    # file holds today (e.g. an approved fix that kept an old selector as fallback).
    real = sel.SELECTORS_FILE.read_text(encoding="utf-8")
    header = "".join(line + "\n" for line in real.splitlines() if line.startswith("#"))
    cfg = yaml.safe_load(real)
    cfg["product"]["fields"]["price"]["css"] = [BROKEN]
    selectors_file = tmp_path / "selectors.yaml"
    selectors_file.write_text(header + yaml.safe_dump(cfg, sort_keys=False, default_flow_style=None, width=200),
                              encoding="utf-8")
    monkeypatch.setattr(sel, "SELECTORS_FILE", selectors_file)
    monkeypatch.setattr(sel, "PENDING_FILE", tmp_path / "selectors.pending.yaml")
    common.write_jsonl(bronze_rows(), common.bronze_path("raw_product_snapshots", DAY))
    return tmp_path


def today_rows():
    return common.read_jsonl(common.bronze_path("raw_product_snapshots", DAY))


def test_broken_selector_is_repaired_used_today_and_sent_for_approval(sandbox):
    ai, outbox = FakeAI({"price": GOOD}), Outbox()
    report = repair.run_quality(DAY, sender=outbox, client=ai)

    assert report["status"] == "repaired" and report["failing_fields"] == ["price"]
    assert report["changes"] == {"price": [GOOD, BROKEN]}           # new first, old kept as fallback
    # today's data is re-parsed with the fix (the CSS selector found the price again)
    rows = today_rows()
    assert [r["price"] for r in rows] == [83000, 62500, 110000]
    assert all(r["parse_method"] == "testid" and "+fix-" in r["parser_version"] for r in rows)
    assert (sandbox / "bronze" / DAY.isoformat() / "raw_product_snapshots.before_repair.jsonl").exists()
    # pending file for a person; selectors.yaml itself untouched
    pending = yaml.safe_load(sel.PENDING_FILE.read_text(encoding="utf-8"))
    assert pending["changes"]["price"] == {"old": [BROKEN], "new": [GOOD, BROKEN]}
    assert BROKEN in sel.SELECTORS_FILE.read_text(encoding="utf-8")
    # one approval email, competitor labels only
    assert len(outbox) == 1 and "waiting for approval" in outbox[0]
    assert "python -m repair.approve" in outbox[0] and "Competitor B" in outbox[0]
    assert not mentions_brand(outbox[0])
    # what the AI saw: trimmed public HTML, the failing field, the current selector
    prompt = ai.prompts[0]
    assert len(ai.prompts) == 1 and "lblPDPPriceRenamed" in prompt and "price" in prompt
    assert "<script" not in prompt and "<style" not in prompt and 'data-testid="review' not in prompt
    assert "Rp83.000" in prompt                                     # value hint from the text fallback


def test_next_run_uses_the_cache_and_does_not_email_again(sandbox):
    outbox = Outbox()
    repair.run_quality(DAY, sender=outbox, client=FakeAI({"price": GOOD}))
    common.write_jsonl(bronze_rows(), common.bronze_path("raw_product_snapshots", DAY))   # a new day, same layout
    report = repair.run_quality(DAY, sender=outbox, client=NoAI())
    assert report["status"] == "repaired" and report["source"].startswith("cache")
    assert len(outbox) == 1


def test_fix_that_breaks_known_good_pages_is_rejected_after_two_attempts(sandbox):
    """Original price instead of price looks fine on today's pages (no history to compare), but
    the 5 known-good fixtures show it is wrong."""
    wrong = '[data-testid="lblPDPDetailOriginalPrice"]'
    ai, outbox = FakeAI({"price": wrong}, {"price": wrong}), Outbox()
    report = repair.run_quality(DAY, sender=outbox, client=ai)
    assert report["status"] == "repair_failed" and len(ai.prompts) == 2
    assert all("known-good" in " ".join(a["rejected"]) for a in report["attempts"])
    assert "previous answer was rejected" in ai.prompts[1]
    assert not sel.PENDING_FILE.exists()
    assert [r["parse_method"] for r in today_rows()] == ["testid"] * 3          # data left as scraped
    assert len(outbox) == 1 and "no fix passed" in outbox[0]


def test_answers_that_are_not_selectors_are_ignored(sandbox):
    ai = FakeAI({"price": "<script>alert(1)</script>", "rating": GOOD}, {"code": "import os"})
    report = repair.run_quality(DAY, sender=Outbox(), client=ai)
    assert report["status"] == "repair_failed"
    assert all("no usable selector" in a["error"] for a in report["attempts"])


def test_provider_outage_stops_after_one_attempt(sandbox):
    ai = FakeAI(CallFailed("all_failed", "gemini: rate_limited"))
    report = repair.run_quality(DAY, sender=Outbox(), client=ai)
    assert report["status"] == "repair_failed" and len(ai.prompts) == 1


def test_blocked_page_means_no_ai_and_an_alert(sandbox):
    rows = bronze_rows() + [{"product_key": "x", "competitor_label": "Competitor A", "status": "BLOCKED",
                             "http_status": 403, "html": "", "error": "captcha"}]
    common.write_jsonl(rows, common.bronze_path("raw_product_snapshots", DAY))
    outbox = Outbox()
    report = repair.run_quality(DAY, sender=outbox, client=NoAI())
    assert report["status"] == "blocked"
    assert len(outbox) == 1 and "refused" in outbox[0] and "No AI repair" in outbox[0]
    assert not sel.PENDING_FILE.exists()
    repair.run_quality(DAY, sender=outbox, client=NoAI())
    assert len(outbox) == 1                                         # one alert per day


def test_healthy_day_does_nothing(sandbox):
    sel.SELECTORS_FILE.write_text(sel.SELECTORS_FILE.read_text(encoding="utf-8").replace(BROKEN, GOOD),
                                  encoding="utf-8")
    outbox = Outbox()
    report = repair.run_quality(DAY, sender=outbox, client=NoAI())
    assert report["status"] == "ok" and outbox == []
    assert (sandbox / "repair" / "reports" / f"{DAY}.json").exists()


def test_email_failure_is_retried_next_run(sandbox):
    def down(text):
        raise RuntimeError("smtp down")

    repair.run_quality(DAY, sender=down, client=FakeAI({"price": GOOD}))
    outbox = Outbox()
    repair.run_quality(DAY, sender=outbox, client=NoAI())
    assert len(outbox) == 1 and "waiting for approval" in outbox[0]


def test_known_good_pages_match_with_the_real_selectors():
    assert repair.known_good_failures(sel.load_selectors()) == []


def test_fingerprint_ignores_generated_class_names():
    html = bronze_rows()[0]["html"]
    assert repair.fingerprint(html, ["price"]) == repair.fingerprint(html.replace("css-", "xyz-"), ["price"])
    assert repair.fingerprint(html, ["price"]) != repair.fingerprint(html, ["rating"])


def test_approve_promotes_the_fix_and_keeps_the_header(sandbox):
    repair.run_quality(DAY, sender=Outbox(), client=FakeAI({"price": GOOD}))
    approve.approve()
    text = sel.SELECTORS_FILE.read_text(encoding="utf-8")
    assert text.startswith("# Where the parsers find each value")
    assert sel.load_selectors()["product"]["fields"]["price"]["css"] == [GOOD, BROKEN]
    assert not sel.PENDING_FILE.exists()
    assert list((sandbox / "repair" / "backups").glob("selectors_*.yaml"))
    report = repair.run_quality(DAY, sender=Outbox(), client=NoAI())
    assert report["status"] == "ok"


def test_reject_removes_the_pending_fix_and_its_cache_entry(sandbox):
    repair.run_quality(DAY, sender=Outbox(), client=FakeAI({"price": GOOD}))
    approve.reject()
    assert not sel.PENDING_FILE.exists()
    assert repair._read_json(sandbox / "repair" / "fix_cache.json", None) == {}
    assert BROKEN in sel.SELECTORS_FILE.read_text(encoding="utf-8")


def test_price_jump_hidden_by_the_broken_selector_is_reported_after_the_fix(sandbox):
    common.write_jsonl([{"product_key": "avoskin-ysb-serum", "status": "ok", "price": 40_000}],
                       common.bronze_path("raw_product_snapshots", date(2026, 12, 10)))
    outbox = Outbox()
    report = repair.run_quality(DAY, sender=outbox, client=FakeAI({"price": GOOD}))
    assert report["status"] == "repaired"
    assert report["suspect_values"] == ["Competitor B (1 page): +108% vs last known Rp40,000"]
    assert "Also check" in outbox[0] and "+108%" in outbox[0]
