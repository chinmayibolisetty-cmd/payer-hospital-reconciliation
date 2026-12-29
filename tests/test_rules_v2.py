"""Tests for the rules v2 candidates (synthetic rows only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import rules_v2 as r2  # noqa: E402


def test_identical_amount_needs_five_distinct_codes_at_one_npi() -> None:
    rows = pd.DataFrame({"npi": ["1"] * 5 + ["2"] * 4, "code": list("abcde") + list("abcd"),
                         "rate": [64.4] * 5 + [97.02] * 4})
    assert r2.insurer_flagged(rows) == {("1", 64.4)}
    rows.loc[0, "rate"] = 64.41  # one code differs: only 4 left
    assert r2.insurer_flagged(rows) == set()


def test_text_not_price_words() -> None:
    assert r2.text_not_price(pd.Series({"methodology": "percent of total billed charges"}))
    assert r2.text_not_price(pd.Series({"additional_payer_notes": "paid per unit, 15 minutes"}))
    assert not r2.text_not_price(pd.Series({"methodology": "fee schedule", "rate_basis": "fee_schedule"}))


def test_low_lines_need_three_codes_all_below_a_twentieth_of_median() -> None:
    base = {"ccn": "050001", "price_list_id": "p", "payer_name_raw": "X", "plan_name": "Y"}
    rows = pd.DataFrame([base | {"code": c, "negotiated_dollar": 10.0, "service_setting_median": 1000.0}
                         for c in "abc"])
    assert r2.low_lines(rows) == {("050001", "p", "X", "Y")}
    rows.loc[2, "negotiated_dollar"] = 60.0  # 6% of the median
    assert r2.low_lines(rows) == set()
    assert r2.low_lines(rows.iloc[:2]) == set()  # two codes only


def test_without_cells_removes_both_sides() -> None:
    h = pd.DataFrame({"ccn": ["1", "1"], "code": ["a", "b"]})
    i = pd.DataFrame({"ccn": ["1", "1"], "code": ["a", "b"]})
    h2, i2, rt = r2.without_cells(h, i, {("1", "a"), ("2", "c")}, {("1", "a")})
    assert h2["code"].tolist() == ["b"] and i2["code"].tolist() == ["b"] and rt == {("2", "c")}


def test_line_outliers_low_and_high_need_three_codes_each() -> None:
    base = {"ccn": "050001", "price_list_id": "p", "payer_name_raw": "X", "plan_name": "Y",
            "service_setting_median": 1000.0}
    amounts = {"a": 10.0, "b": 20.0, "c": 30.0, "d": 900.0, "e": 25000.0, "f": 30000.0}
    rows = pd.DataFrame([base | {"code": c, "negotiated_dollar": v, "price_row_id": c} for c, v in amounts.items()])
    assert r2.line_outliers(rows) == {"a", "b", "c"}  # 3 low codes; only 2 high codes
    rows.loc[3, "negotiated_dollar"] = 21000.0
    assert r2.line_outliers(rows) == {"a", "b", "c", "d", "e", "f"}
