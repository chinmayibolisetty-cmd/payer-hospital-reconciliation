"""Tests for the gold-set helpers (synthetic values only)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import gold_causes as gc  # noqa: E402


def test_split_is_half_per_system_and_balanced_overall() -> None:
    systems = pd.Series(["A"] * 9 + ["B"] * 3 + ["C"] * 1 + ["D"] * 7)
    labels = gc.split_by_system(systems)
    assert (labels == "dev").sum() == (labels == "test").sum() == 10
    for system in "ABCD":
        counts = labels[systems == system].value_counts()
        assert abs(counts.get("dev", 0) - counts.get("test", 0)) <= 1


def test_split_is_reproducible() -> None:
    systems = pd.Series(list("AABBBCCCC"))
    assert gc.split_by_system(systems).equals(gc.split_by_system(systems))


def test_join_values_keeps_distinct_non_empty_in_order() -> None:
    assert gc.join_values(pd.Series(["PPO", None, "PPO/EPO", "PPO", np.nan, ""])) == "PPO | PPO/EPO"


def test_side_fields_prefixes_and_counts_rows() -> None:
    rows = pd.DataFrame({"setting": ["outpatient", "outpatient"], "plan_name": ["A", "B"]})
    out = gc.side_fields(rows, ["setting", "plan_name", "missing"], "h_")
    assert out == {"h_rows": 2, "h_setting": "outpatient", "h_plan_name": "A | B", "h_missing": ""}


def test_saved_split_is_read_not_recomputed(tmp_path) -> None:
    saved = pd.DataFrame({"ccn": ["1", "1", "2"], "code": ["a", "b", "a"], "split": ["test", "dev", "dev"]})
    path = tmp_path / "gold.csv"
    saved.to_csv(path, index=False)
    gold = pd.DataFrame({"ccn": ["2", "1", "1"], "code": ["a", "b", "a"]})
    assert gc.saved_split(gold, path).tolist() == ["dev", "dev", "test"]


def test_saved_split_refuses_unknown_pairs(tmp_path) -> None:
    import pytest
    path = tmp_path / "gold.csv"
    pd.DataFrame({"ccn": ["1"], "code": ["a"], "split": ["dev"]}).to_csv(path, index=False)
    with pytest.raises(ValueError):
        gc.saved_split(pd.DataFrame({"ccn": ["9"], "code": ["z"]}), path)
