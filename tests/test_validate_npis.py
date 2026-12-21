"""Tests for ingest/validate_npis.py. No network calls."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))

from validate_npis import fetch_npi, keep_npi, parse_response  # noqa: E402

NPI = "1234567893"


def response(enumeration_type: str = "NPI-2", taxonomies: list[dict] | None = None) -> dict:
    """A minimal NPPES response with one record."""
    return {
        "result_count": 1,
        "results": [{
            "number": NPI,
            "enumeration_type": enumeration_type,
            "basic": {"organization_name": "TEST HOSPITAL"},
            "addresses": [
                {"address_purpose": "MAILING", "state": "TX"},
                {"address_purpose": "LOCATION", "state": "CA"},
            ],
            "taxonomies": taxonomies or [],
        }],
    }


@pytest.mark.parametrize(
    ("enumeration_type", "taxonomy", "expected"),
    [
        ("NPI-2", "282N00000X", True),   # general acute care
        ("NPI-2", "282NC0060X", True),   # critical access
        ("NPI-2", "283X00000X", True),   # rehabilitation hospital
        ("NPI-2", "284300000X", True),   # special hospital
        ("NPI-2", "283Q00000X", False),  # psychiatric hospital
        ("NPI-2", "282E00000X", False),  # long-term care hospital
        ("NPI-2", "273R00000X", False),  # psychiatric unit
        ("NPI-2", "261QM1300X", False),  # clinic
        ("NPI-1", "282N00000X", False),  # a person, whatever the taxonomy
        ("NPI-2", None, False),
        (None, None, False),
    ],
)
def test_keep_rule(enumeration_type: str | None, taxonomy: str | None, expected: bool) -> None:
    assert keep_npi(enumeration_type, taxonomy) is expected


def test_only_the_primary_taxonomy_counts() -> None:
    row = parse_response(NPI, response(taxonomies=[
        {"code": "282N00000X", "desc": "General Acute Care Hospital", "primary": False},
        {"code": "261Q00000X", "desc": "Clinic/Center", "primary": True},
    ]))
    assert row["taxonomy_code"] == "261Q00000X"
    assert row["keep_flag"] is False


def test_state_is_the_practice_location() -> None:
    assert parse_response(NPI, response())["state"] == "CA"


def test_npi_missing_from_nppes_is_flagged() -> None:
    row = parse_response(NPI, {"result_count": 0, "results": []})
    assert row["in_nppes"] is False
    assert row["keep_flag"] is False


def test_cached_npi_is_not_requested_again(tmp_path: Path) -> None:
    calls = []

    def get(url: str) -> dict:
        calls.append(url)
        return response()

    first = fetch_npi(NPI, tmp_path, get, delay=0)
    assert fetch_npi(NPI, tmp_path, get, delay=0) == first
    assert len(calls) == 1


def test_api_errors_are_not_cached(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        fetch_npi(NPI, tmp_path, lambda url: {"Errors": [{"description": "bad"}]}, delay=0)
    assert list(tmp_path.iterdir()) == []
