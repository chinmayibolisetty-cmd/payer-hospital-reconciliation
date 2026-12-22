"""Tests for analysis/crosschecks.py and the S9 / tolerance-curve helpers in analysis/reconcile.py."""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
from crosschecks import (counts_for_parent, ein_from_url, enrollment_links, enrollment_status, parent_ccn,  # noqa: E402
                         review_drops, tin_check, tin_digits, write_review)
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


def test_unit_parent_rule() -> None:
    """Psych (S) and swing-bed (U) units count for the parent; T units, 33xx and 98xx do not."""
    assert parent_ccn("05S058", None) == "050058" and parent_ccn("05U042", "") == "050042"
    assert parent_ccn("05T717", None) is None and parent_ccn("05T717", "050717") is None
    assert parent_ccn("053309", "050485") is None and parent_ccn("059808", "050599") is None
    assert parent_ccn("05S058", "050058") == "050058" and parent_ccn("050058", None) is None
    assert not counts_for_parent("05T168") and counts_for_parent("05S116")


def test_enrollment_links_use_parent(tmp_path) -> None:
    path = tmp_path / "enrollments.csv"
    pd.DataFrame({"NPI": ["1", "2", "3"], "CCN": ["05S058", "05T017", "053309"],
                  "CAH OR HOSPITAL CCN": ["", "", "050485"], "ORGANIZATION NAME": ["A", "B", "C"]}).to_csv(path, index=False)
    links = set(zip(enrollment_links(path)["npi"], enrollment_links(path)["ccn"]))
    assert links == {("1", "05S058"), ("1", "050058"), ("2", "05T017"), ("3", "053309")}


def test_review_decisions_are_kept_and_only_drop(tmp_path, monkeypatch) -> None:
    import crosschecks as cc
    path = tmp_path / "review.csv"
    names = pd.DataFrame({"ccn": ["050001", "050002"], "hospital_name": ["A", "B"]})
    monkeypatch.setattr(cc.pd, "read_parquet", lambda *a, **k: names)
    status = pd.DataFrame({"ccn": ["050001", "050002"], "npi": ["1", "2"], "status": ["different CCN"] * 2,
                           "enrolled_ccns": ["05T001", "059802"], "enrolled_names": ["A", "B"]})
    kept = pd.DataFrame({"ccn": ["050001", "050002"], "npi": ["1", "2"], "org_name": ["A", "B"], "source": ["x", "y"]})
    write_review(status, kept, path)
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    frame.loc[frame.npi == "2", ["my_decision", "decision_reason"]] = ["drop", "special program"]
    frame.loc[frame.npi == "1", ["my_decision", "decision_reason"]] = ["keep", "own unit"]
    frame.to_csv(path, index=False)
    write_review(status, kept, path)  # rerun: decisions survive
    assert review_drops(path).values.tolist() == [["050002", "2", "special program"]]
