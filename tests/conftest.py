"""Shared test helpers. Tests read saved pages from tests/fixtures/ and never touch live sites."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Tests use invented brands (tests/fixtures/targets.test.yaml), never the real git-ignored
# config/targets.local.yaml, so they run the same on GitHub Actions and on the home PC.
os.environ["BCC_TARGETS_FILE"] = str(FIXTURES / "targets.test.yaml")


@pytest.fixture
def fixture_html():
    def _read(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")
    return _read
