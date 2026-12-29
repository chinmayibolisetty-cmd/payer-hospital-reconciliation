"""Tests for the monthly 1344 TOC check (synthetic TOC)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
import bsc_monthly as bm  # noqa: E402
import tic_extract as te  # noqa: E402


def toc(locations: list[str]) -> io.BytesIO:
    body = {"reporting_entity_name": "x", "reporting_structure": [
        {"reporting_plans": [{"plan_name": "p"}],
         "in_network_files": [{"description": "d", "location": loc} for loc in locations]}]}
    return io.BytesIO(json.dumps(body).encode())


def test_finds_the_months_1344_file_only() -> None:
    base = "https://h/2026-05-01/inNetworkRates/"
    stream = toc([base + "2026-05-01_1341-A.json.gz", base + "2026-05-01_1344-Plan-B.json.gz"])
    assert bm.find_1344(stream, "2026-05-01", te.c_backend()) == base + "2026-05-01_1344-Plan-B.json.gz"


def test_none_when_1344_missing_or_from_another_month() -> None:
    stream = toc(["https://h/x/2026-04-01_1344-A.json.gz", "https://h/x/2026-05-01_13440-A.json.gz"])
    assert bm.find_1344(stream, "2026-05-01", te.c_backend()) is None
