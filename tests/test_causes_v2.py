"""Tests for Step 5 rules v2 (synthetic values only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import causes_v2 as c2  # noqa: E402


def test_uniform_pairs_median_version_needs_three_near_median() -> None:
    pairs = pd.DataFrame({"ccn": ["1"] * 4 + ["2"] * 3, "code": list("abcd") + list("abc"),
                          "h_rate": [80, 80.5, 79.5, 50, 80, 50, 120], "i_rate": [100] * 7})
    assert c2.uniform_pairs_median(pairs) == {("1", "a"), ("1", "b"), ("1", "c")}


def test_uniform_v3_groups_regardless_of_median() -> None:
    # three pairs at 0.80, six at 0.96: the median is 0.96 but the 0.80 group is uniform too
    rates = [80, 80, 80.5, 96, 96, 96, 96, 96, 96, 50]
    pairs = pd.DataFrame({"ccn": ["1"] * 10, "code": list("abcdefghij"), "h_rate": rates, "i_rate": [100] * 10})
    flagged = c2.uniform_pairs(pairs)
    assert {("1", "a"), ("1", "b"), ("1", "c")} <= flagged and ("1", "j") not in flagged
    spread = pd.DataFrame({"ccn": ["1"] * 3, "code": list("abc"), "h_rate": [80, 81, 82], "i_rate": [100] * 3})
    assert c2.uniform_pairs(spread) == set()  # 82 / 80 = 1.025 > 1.02


def test_drg_single_needs_same_amount_for_both_drgs_at_one_hospital() -> None:
    insurer = pd.DataFrame({"ccn": ["1", "1", "2", "2"], "code": ["788", "807", "788", "807"],
                            "rate": [100.0, 100.0, 100.0, 90.0]})
    assert c2.drg_single(insurer) == {("1", "788", 100.0), ("1", "807", 100.0)}


def test_first_cause_order_and_near_other_network() -> None:
    flags = {"insurer_not_price": False, "hospital_not_price": False, "drg_single_rate": True,
             "uniform_gap": True, "plan_network": False}
    assert c2.first_cause(flags) == "drg_single_rate"
    assert c2.first_cause({k: False for k in flags}) == "no rule"
    assert c2.near_other_network(101.5, [100.0]) and not c2.near_other_network(103.0, [100.0])


def test_export_hides_rule_outputs_and_keeps_test_only(tmp_path) -> None:
    gold = pd.DataFrame({"ccn": ["1", "2"], "h_rate": ["5", "6"], "rules_v1_cause": ["timing", "x"],
                         "split": ["dev", "test"], "true_cause": ["uniform_gap", ""], "note": ["", ""]})
    out = c2.export_test(gold, tmp_path / "t.csv")
    assert out["ccn"].tolist() == ["2"] and "rules_v1_cause" not in out and "split" not in out
    assert out["row"].tolist() == [1] and "h_rate" in out
