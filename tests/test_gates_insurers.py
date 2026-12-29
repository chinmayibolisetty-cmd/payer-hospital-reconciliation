"""Tests for the per-insurer gate counts (synthetic keys only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import gates_insurers as gi  # noqa: E402

TOC = pd.Timestamp("2026-12-01")


def insurer(hospitals: int, codes: int) -> pd.DataFrame:
    return pd.DataFrame([(f"{h:06d}", f"c{k}") for h in range(hospitals) for k in range(codes)], columns=["ccn", "code"])


def test_gate_passes_only_with_both_conditions() -> None:
    ins = insurer(30, 5)
    hosp = insurer(10, 5)  # 50 shared cells
    counts = gi.gate_counts(ins, set(), hosp)
    assert counts["hospitals with >= 5 codes"] == 30 and counts["primary pairs"] == 50 and counts["gate"]
    counts = gi.gate_counts(insurer(29, 5), set(), hosp)
    assert not counts["condition 1"] and counts["condition 2"] and not counts["gate"]
    counts = gi.gate_counts(ins, set(), insurer(9, 5))
    assert counts["condition 1"] and not counts["condition 2"]


def hospital_frame() -> pd.DataFrame:
    base = dict(parent="Cigna", segment="commercial", is_comparable_dollar=True, billing_class="institutional",
                setting="outpatient", code="70450", ccn="050001", plan_name=None, product="PPO",
                mrf_effective_date="2026-06-01")
    rows = [base,
            base | {"product": "HMO"},
            base | {"billing_class": "professional"},
            base | {"mrf_effective_date": "2025-06-01"},  # more than 12 months before the insurer file
            base | {"segment": "Medicare"},
            base | {"setting": "inpatient"},  # CPT must be outpatient or both
            base | {"parent": "Aetna (CVS Health)"}]
    return pd.DataFrame(rows)


def test_hospital_rows_follow_primary_rules() -> None:
    kept = gi.primary_hospital_rows(hospital_frame(), "Cigna", "PPO", TOC, 12, set())
    assert len(kept) == 1 and kept["product"].iloc[0] == "PPO"


def test_combined_keeps_every_commercial_product_and_kaiser_hospitals_are_out() -> None:
    frame = hospital_frame().assign(parent="Health Net (Centene)")
    assert len(gi.primary_hospital_rows(frame, "Health Net (Centene)", "combined", TOC, 12, set())) == 3  # the last row is relabelled Health Net too
    frame = hospital_frame().assign(parent=gi.hi.KAISER, product="HMO")
    assert len(gi.primary_hospital_rows(frame, gi.hi.KAISER, "HMO", TOC, 12, {"050001"})) == 0
