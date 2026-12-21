"""Tests for the pre-registered institutional-rate gate in ingest/tic_gate.py."""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from tic_gate import gate_passes, hospitals_passing  # noqa: E402

CODES = ["70553", "73721", "74177", "77067", "80053", "85025"]


def rows(n_hospitals: int, n_codes: int, billing_class: str = "institutional") -> pd.DataFrame:
    return pd.DataFrame([{"ccn": f"05{h:04d}", "npi": str(h), "billing_code": c, "billing_class": billing_class}
                         for h in range(n_hospitals) for c in CODES[:n_codes] for _ in range(2)])


def test_hospital_needs_five_distinct_institutional_codes() -> None:
    assert len(hospitals_passing(rows(3, 5))) == 3
    assert len(hospitals_passing(rows(3, 4))) == 0  # repeated rows on 4 codes do not count as 5


def test_professional_rows_do_not_count() -> None:
    frame = pd.concat([rows(60, 4), rows(60, 6, "professional")])
    assert len(hospitals_passing(frame)) == 0


def test_gate_threshold_is_fifty_hospitals() -> None:
    assert gate_passes(rows(50, 5))
    assert not gate_passes(rows(49, 6))
