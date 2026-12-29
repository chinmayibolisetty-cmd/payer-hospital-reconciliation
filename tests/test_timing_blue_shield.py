"""Tests for timing step 2 helpers (synthetic values only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import timing_blue_shield as tb  # noqa: E402

M = [pd.Timestamp(f"2026-{m:02d}-01") for m in (5, 6, 12)]


def test_closest_month_and_tie_to_earlier() -> None:
    assert tb.closest_month(pd.Timestamp("2026-03-01"), M) == M[0]
    assert tb.closest_month(pd.Timestamp("2026-06-10"), M) == M[1]
    tie = pd.Timestamp("2026-05-01") + (M[1] - M[0]) / 2
    assert tb.closest_month(tie, M) == M[0]


def test_cell_dates_median_of_distinct_file_dates() -> None:
    h = pd.DataFrame({"ccn": ["1"] * 4, "code": ["a"] * 4,
                      "mrf_effective_date": ["2026-01-01", "2026-01-01", "2026-03-01", "2026-05-01"]})
    out = tb.cell_dates(h)
    assert out["file_dates"].iloc[0] == 3 and out["hospital_date"].iloc[0] == pd.Timestamp("2026-03-01")


def test_repair_uses_matched_month_and_drops_missing_cells() -> None:
    pairs = pd.DataFrame({"ccn": ["1", "2"], "code": ["a", "a"], "category": ["different", "close"],
                          "hospital_date": [pd.Timestamp("2026-05-10"), pd.Timestamp("2026-06-01")]})
    hospital = pd.DataFrame({"ccn": ["1", "2"], "code": ["a", "a"], "rate": [100.0, 100.0]})
    by_month = {M[0]: pd.DataFrame({"ccn": ["1"], "code": ["a"], "rate": [100.0]}),
                M[1]: pd.DataFrame({"ccn": ["9"], "code": ["a"], "rate": [1.0]})}
    out = tb.repair(pairs, hospital, by_month, M[:2])
    assert out["matched_category"].tolist()[0] == "exact" and out["matched_category"].isna().tolist()[1]


def test_difference_is_matched_minus_december() -> None:
    frame = pd.DataFrame({"category": ["close", "different"], "matched_category": ["close", "exact"]})
    d = tb.difference(frame)
    assert d["date-matched"] == 1.0 and d["December"] == 0.5 and d["difference"] == 0.5
