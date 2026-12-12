"""Load config/selectors.yaml and apply a proposed fix on top of it.

    cfg = load_selectors()                       # the approved file
    cfg = with_product_css(cfg, {"price": ['[data-testid="x"]']})   # today's fix, approved file untouched
"""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any, Optional

import yaml

from scraper.css import compile_selector

ROOT = Path(__file__).resolve().parent.parent
SELECTORS_FILE = ROOT / "config" / "selectors.yaml"
PENDING_FILE = ROOT / "config" / "selectors.pending.yaml"
PARSERS = ("text", "price", "count", "rating", "percent")

_cache: dict[str, dict[str, Any]] = {}


def load_selectors(path: Optional[Path] = None) -> dict[str, Any]:
    """The selector config, checked: every CSS selector must compile. Cached until the file changes."""
    path = path or SELECTORS_FILE
    text = path.read_text(encoding="utf-8")
    key = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if key not in _cache:
        cfg = yaml.safe_load(text)
        check_selectors(cfg)
        _cache.clear()
        _cache[key] = cfg
    return copy.deepcopy(_cache[key])


def check_selectors(cfg: dict[str, Any]) -> None:
    fields = cfg["product"]["fields"]
    for name, spec in fields.items():
        if spec.get("parse") not in PARSERS:
            raise ValueError(f"selectors.yaml: product.fields.{name}.parse must be one of {PARSERS}")
        if not spec.get("css"):
            raise ValueError(f"selectors.yaml: product.fields.{name}.css is empty")
        for sel in spec["css"]:
            compile_selector(sel)
    missing = set(cfg["product"]["required"]) - set(fields)
    if missing:
        raise ValueError(f"selectors.yaml: required fields without selectors: {sorted(missing)}")
    for sel in cfg["search"]["results_area"] + [cfg["search"]["card"]]:
        compile_selector(sel)


def product_css(cfg: dict[str, Any]) -> dict[str, list[str]]:
    return {name: list(spec["css"]) for name, spec in cfg["product"]["fields"].items()}


def with_product_css(cfg: dict[str, Any], changes: dict[str, list[str]]) -> dict[str, Any]:
    """A copy of `cfg` where the CSS lists of the given product fields are replaced."""
    out = copy.deepcopy(cfg)
    for name, css in changes.items():
        out["product"]["fields"][name]["css"] = list(css)
    check_selectors(out)
    return out
