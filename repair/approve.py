"""A person approves (or rejects) the selector fix waiting in config/selectors.pending.yaml.

    python -m repair.approve --show      # print what is waiting
    python -m repair.approve             # copy the new selectors into config/selectors.yaml
    python -m repair.approve --reject    # throw the proposal away (and forget it in the fix cache)

Approving keeps a copy of the old selectors.yaml in data/repair/backups/ and deletes the pending file.
The comment block at the top of selectors.yaml is kept; other comments are not (the file is rewritten).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Optional

import yaml

from repair.repair import _read_json, _write_json, repair_dir
from scraper import selectors as sel
from scraper.common import setup_logging, utc_now

log = logging.getLogger("approve")


def read_pending(path: Path) -> Optional[dict[str, Any]]:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or None) if path.exists() else None


def approve(selectors_file: Optional[Path] = None, pending_file: Optional[Path] = None) -> dict[str, Any]:
    selectors_file = selectors_file or sel.SELECTORS_FILE
    pending_file = pending_file or sel.PENDING_FILE
    pending = read_pending(pending_file)
    if not pending:
        raise SystemExit("nothing is waiting for approval")
    text = selectors_file.read_text(encoding="utf-8")
    cfg = sel.with_product_css(yaml.safe_load(text), {f: c["new"] for f, c in pending["changes"].items()})
    backup = repair_dir() / "backups" / f"selectors_{utc_now():%Y%m%dT%H%M%SZ}.yaml"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(text, encoding="utf-8")
    header = "".join(line + "\n" for line in _leading_comments(text))
    selectors_file.write_text(header + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True,
                                                      default_flow_style=None, width=200), encoding="utf-8")
    pending_file.unlink()
    log.info("approved: %s now in %s (old file kept in %s)", sorted(pending["changes"]), selectors_file.name, backup)
    return pending


def reject(pending_file: Optional[Path] = None) -> dict[str, Any]:
    pending_file = pending_file or sel.PENDING_FILE
    pending = read_pending(pending_file)
    if not pending:
        raise SystemExit("nothing is waiting for approval")
    cache_file = repair_dir() / "fix_cache.json"
    new = {f: c["new"] for f, c in pending["changes"].items()}
    cache = {fp: v for fp, v in _read_json(cache_file, {}).items() if v["changes"] != new}
    _write_json(cache_file, cache)
    pending_file.unlink()
    log.info("rejected: %s (removed from the fix cache too)", sorted(pending["changes"]))
    return pending


def _leading_comments(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        out.append(line)
    return out


def main(argv: Optional[list[str]] = None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--show", action="store_true")
    group.add_argument("--reject", action="store_true")
    opts = ap.parse_args(argv)
    if opts.show:
        pending = read_pending(sel.PENDING_FILE)
        sys.stdout.write((json.dumps(pending, indent=2, ensure_ascii=False) if pending
                          else "nothing is waiting for approval") + "\n")
        return 0
    (reject if opts.reject else approve)()
    return 0


if __name__ == "__main__":
    sys.exit(main())
