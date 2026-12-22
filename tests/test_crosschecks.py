"""Tests for analysis/crosschecks.py and the S9 / tolerance-curve helpers in analysis/reconcile.py."""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
from crosschecks import ein_from_url, enrollment_status, tin_check, tin_digits  # noqa: E402
from reconcile import s9_cells, tolerance_curve  # noqa: E402


def test_enrollment_status() -> None:
    kept = pd.DataFrame({"ccn": ["050001", "050001", "050002"], "npi": ["1", "2", "3"]})
    enrolled = pd.DataFrame({"npi": ["1", "2"], "ccn": ["050001", "05T001"], "enrolled_name": ["A", "A REHAB"]})
    status = enrollment_status(kept, enrolled).set_index("npi")["status"].to_dict()
    assert status == {"1": "confirmed", "2": "different CCN", "3": "not in file"}


def test_ein_from_file_name() -> None:
    assert ein_from_url("https://x/621658512_sierra-vista_standardcharges.csv", "123") == "621658512"
    assert ein_from_url("https://x/94-1105628-san-jose-standard-charges.csv", None) == "941105628"
    assert ein_from_url("https://x/240000141_Montclair_standardcharges.json", "240000141") is None  # license number
    assert ein_from_url("https://x/Reports.aspx", None) is None
    assert tin_digits("94-1450151") == "941450151" and tin_digits("12") is None


def test_tin_check_per_pair() -> None:
    insurer = pd.DataFrame({"ccn": ["A", "B", "C"], "code": ["470"] * 3, "tin": ["11-1111111", "22-2222222", "33-3333333"]})
    hospital = pd.DataFrame({"ccn": ["A", "B", "C"], "code": ["470"] * 3, "price_list_id": ["p1", "p2", "p3"]})
    result = tin_check(insurer, hospital, {"p1": "111111111", "p2": "999999999"}).set_index("ccn")["result"].to_dict()
    assert result == {"A": "match", "B": "mismatch", "C": "no EIN"}


def test_s9_needs_every_insurer_npi_confirmed() -> None:
    insurer = pd.DataFrame({"ccn": ["A", "A", "B"], "code": ["470", "470", "470"], "npi": ["1", "2", "3"]})
    hospital = pd.DataFrame({"ccn": ["A", "B"], "code": ["470", "470"]})
    enrollment = pd.DataFrame({"ccn": ["A", "A", "B"], "npi": ["1", "2", "3"], "status": ["confirmed", "not in file", "confirmed"]})
    assert s9_cells(insurer, hospital, enrollment) == {("B", "470")}


def test_tolerance_curve() -> None:
    cells = pd.DataFrame({"category": ["exact", "close", "different", "insurer only"],
                          "rel_gap": [0.004, 0.08, 0.3, None]})
    curve = tolerance_curve(cells)
    assert curve[0.005] == 1 / 3 and curve[0.10] == 2 / 3 and curve[0.25] == 2 / 3
    assert curve.is_monotonic_increasing
