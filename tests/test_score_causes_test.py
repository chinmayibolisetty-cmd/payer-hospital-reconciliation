"""Tests for test-half scoring (synthetic labels only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import score_causes_test as st  # noqa: E402


def test_per_cause_precision_recall_f1() -> None:
    truth = pd.Series(["a", "a", "b", "b"])
    pred = pd.Series(["a", "b", "b", "no rule"])
    table = st.per_cause(truth, pred).set_index("cause")
    assert table.loc["a", "precision"] == 1.0 and table.loc["a", "recall"] == 0.5
    assert table.loc["b", "precision"] == 0.5 and table.loc["b", "recall"] == 0.5 and table.loc["b", "F1"] == 0.5
    assert pd.isna(table.loc["no rule", "recall"])
    assert abs(st.macro_f1(table.reset_index()) - (2 / 3 + 0.5) / 2) < 1e-9


def test_v1_mapping_only_same_meaning() -> None:
    assert st.v1_prediction("plan or network") == "plan_network"
    assert st.v1_prediction("timing") == "v1: timing"


def test_blind_sample_hides_labels_and_is_reproducible() -> None:
    test = pd.DataFrame({"row": range(1, 31), "ccn": ["x"] * 30, "h_rate": ["1"] * 30,
                         "true_cause": ["uniform_gap"] * 30, "note": [""] * 30})
    a, b = st.blind_sample(test, n=5), st.blind_sample(test, n=5)
    assert a["row"].tolist() == b["row"].tolist() and len(a) == 5
    assert "true_cause" not in a and "note" not in a and "second_label" in a
