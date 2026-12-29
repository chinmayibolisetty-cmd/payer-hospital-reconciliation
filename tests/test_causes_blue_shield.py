"""Tests for analysis/causes_blue_shield.py on synthetic data only."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import causes_blue_shield as cb  # noqa: E402


def test_units_flag_whole_multiples_only() -> None:
    assert cb.units_flag(300.0, 100.0) and cb.units_flag(100.0, 405.0)
    assert not cb.units_flag(150.0, 100.0)


def test_first_cause_follows_the_guide_order() -> None:
    flags = {name: False for name in cb.ORDER} | {"missing field": False}
    assert cb.first_cause(flags) == "true conflict"
    assert cb.first_cause(flags | {"timing": True, "units or bundling": True}) == "timing"
    assert cb.first_cause(flags | {"missing field": True}) == "unknown"


def test_escalator_pattern_needs_a_common_ratio_in_the_yearly_range() -> None:
    ratios = [0.93, 0.931, 0.929, 0.93, 0.932, 0.70]
    cells = pd.DataFrame({"ccn": [f"A{i}" for i in range(6)], "code": ["470"] * 6, "category": ["different"] * 6,
                          "system": ["S"] * 6, "h_rate": [100 * r for r in ratios], "i_rate": [100.0] * 6})
    assert cb.escalator_pairs(cells) == {(f"A{i}", "470") for i in range(5)}
    flat = cells.assign(h_rate=[100 * r for r in np.linspace(0.6, 1.4, 6)])
    assert cb.escalator_pairs(flat) == set()


def test_pair_flags_from_hospital_rows_and_insurer_facts() -> None:
    hospital = pd.DataFrame({"ccn": ["A"], "code": ["470"], "rate": [80.0], "group": ["PPO/EPO"],
                             "billing_class_unknown": [False], "mrf_effective_date": ["2025-01-01"],
                             **{f: [False] for f in cb.DATA_FLAGS}})
    facts = pd.DataFrame({"nondollar": [True], "component": [False]},
                         index=pd.MultiIndex.from_tuples([("A", "470")], names=["ccn", "code"]))
    row = pd.Series({"ccn": "A", "code": "470", "h_rate": 80.0, "i_rate": 100.0})
    flags = cb.pair_flags(row, hospital, facts, set())
    assert flags["rate type"] and flags["plan or network"] and flags["timing"]
    assert not flags["units or bundling"] and cb.first_cause(flags) == "rate type"
