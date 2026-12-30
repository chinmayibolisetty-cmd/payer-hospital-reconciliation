"""Tests for the agreement statistics (synthetic labels)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import second_labeler as sl  # noqa: E402


def test_kappa_perfect_chance_and_known_value() -> None:
    a = pd.Series(["x", "x", "y", "y"])
    assert sl.cohen_kappa(a, a) == 1.0
    assert sl.cohen_kappa(a, pd.Series(["x", "y", "x", "y"])) == 0.0
    # observed 0.75; chance 0.5*0.75 + 0.5*0.25 = 0.5 -> kappa 0.5
    assert abs(sl.cohen_kappa(a, pd.Series(["x", "x", "x", "y"])) - 0.5) < 1e-9


def test_join_distinct_non_empty() -> None:
    assert sl.join(pd.Series(["PPO", None, "PPO", "EPO", ""])) == "PPO | EPO"
