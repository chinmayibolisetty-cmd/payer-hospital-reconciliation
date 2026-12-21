"""Tests for ingest/validate_npis.py. No network calls."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))

from validate_npis import (  # noqa: E402
    NAME_THRESHOLD,
    Hospital,
    Site,
    add_ownership,
    best_name_score,
    decide_ownership,
    fetch_npi,
    is_federal,
    keep_npi,
    check_working_copy,
    load_decisions,
    name_similarity,
    parse_response,
)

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
    assert row["type_ok"] is False


def test_state_is_the_practice_location() -> None:
    assert parse_response(NPI, response())["state"] == "CA"


def test_npi_missing_from_nppes_is_flagged() -> None:
    row = parse_response(NPI, {"result_count": 0, "results": []})
    assert row["in_nppes"] is False
    assert row["type_ok"] is False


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


# --- Ownership ---

HOSPITAL_SITE = Site("100 MAIN ST", "94596", 37.90, -122.06)
KAISER = Hospital(
    name="KAISER FOUNDATION HOSPITAL - WALNUT CREEK",
    location_names=("WALNUT CREEK MEDICAL CENTER",),
    owner_names=("Kaiser Permanente",),
    cities=("WALNUT CREEK",),
    sites=(HOSPITAL_SITE,),
)
JOHN_MUIR = Hospital(
    name="JOHN MUIR MEDICAL CENTER - WALNUT CREEK CAMPUS",
    owner_names=("John Muir Health",),
    cities=("WALNUT CREEK",),
    sites=(Site("1601 YGNACIO VALLEY RD", "94598", 37.913, -122.041),),
)
FAR = Site("1 ELSEWHERE AVE", "90001", 34.0, -118.2)


def site_north(km: float) -> Site:
    """A site this many km north of the hospital (1 degree of latitude is 111.19 km)."""
    return Site("7 OTHER RD", "94500", HOSPITAL_SITE.latitude + km / 111.19, HOSPITAL_SITE.longitude)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("VA GREATER LOS ANGELES HEALTHCARE SYSTEM", True),
        ("FRESNO VAMC", True),
        ("VACCHCS", True),
        ("Department of Veterans Affairs", True),
        ("DEPARTMENT OF VETRANS AFFAIRS", True),  # misspelled in NPPES
        ("DEFENSE FINANCE & ACTG SERV", True),
        ("NAVAL MEDICAL CENTER SAN DIEGO", True),
        ("VALLEY PRESBYTERIAN HOSPITAL", False),
        ("VACAVILLE MEDICAL CENTER", False),
        ("HANFORD COMMUNITY MEDICAL CENTER - NAVY RESOURCE SHARING", False),
    ],
)
def test_federal_names(name: str, expected: bool) -> None:
    assert is_federal([name]) is expected


@pytest.mark.parametrize("source", ["Trilliant", "state", "hospital file; state"])
def test_va_npi_is_excluded_from_any_source(source: str) -> None:
    # Even at the hospital's own address.
    owned, reason = decide_ownership(source, ["FRESNO VA MEDICAL CENTER"], "CA", HOSPITAL_SITE, KAISER)
    assert (owned, reason) == (False, "federal facility")


@pytest.mark.parametrize("source", ["state", "hospital file", "Trilliant; state"])
def test_state_or_own_file_npi_needs_no_name_check(source: str) -> None:
    assert decide_ownership(source, ["UNRELATED NAME"], "CA", FAR, KAISER)[0] is True
    assert decide_ownership("Trilliant", ["UNRELATED NAME"], "CA", FAR, KAISER)[0] is False


def test_name_threshold_boundary() -> None:
    word = "ABCDEFGHIJKLMNOPQRST"  # 20 letters: each changed letter costs 0.05
    at, below = word[:17] + "XYZ", word[:16] + "WXYZ"
    assert name_similarity({word}, {at}) == pytest.approx(NAME_THRESHOLD)
    hospital = Hospital(name=word)
    assert decide_ownership("Trilliant", [at], "CA", FAR, hospital) == (True, "name match")
    assert name_similarity({word}, {below}) < NAME_THRESHOLD
    assert decide_ownership("Trilliant", [below], "CA", FAR, hospital)[0] is False


def test_health_system_name_counts() -> None:
    assert decide_ownership("Trilliant", ["KAISER PERMANETE"], "CA", FAR, KAISER)[0] is True


def test_shared_place_name_is_not_a_match() -> None:
    assert best_name_score(["WALNUT CREEK MEDICAL CLINIC INC"], KAISER) < NAME_THRESHOLD
    # A hospital named only for its city is still matched on that name.
    oroville = Hospital(name="OROVILLE HOSPITAL", cities=("OROVILLE",))
    assert best_name_score(["OROVILLE HOSPITAL"], oroville) == 1


def test_same_address_goes_to_review() -> None:
    site = Site("100 N MAIN STREET STE 5", "94596")
    decision = decide_ownership("Trilliant", ["OLD NAME"], "CA", site, KAISER)
    assert decision == (False, "review: name differs, same address")
    other_zip = Site("100 MAIN ST", "94500")
    decision = decide_ownership("Trilliant", ["OLD NAME"], "CA", other_zip, KAISER)
    assert decision == (False, "review: name differs, distance unknown")


@pytest.mark.parametrize(
    ("km", "expected"),
    [
        (0.5, (False, "review: name differs, within 3 km")),
        (2.99, (False, "review: name differs, within 3 km")),
        (3.01, (False, "name differs, over 3 km away")),
    ],
)
def test_distance_bands(km: float, expected: tuple[bool, str]) -> None:
    assert decide_ownership("Trilliant", ["OTHER"], "CA", site_north(km), KAISER) == expected


def shared_links(org_name: str) -> pd.DataFrame:
    """One hospital-type NPI linked to both Walnut Creek hospitals."""
    row = {
        "npi": NPI, "org_name": org_name, "other_names": None, "address": "1 X ST",
        "zip5": "94598", "state": "CA", "type_ok": True,
    }
    return pd.DataFrame([
        row | {"ccn": "050072", "source": "Trilliant"},
        row | {"ccn": "050180", "source": "Trilliant; state"},
    ])


@pytest.mark.parametrize(
    ("org_name", "kept"),
    [
        ("JOHN MUIR HEALTH, WALNUT CREEK MEDICAL CENTER", ["050180"]),
        ("KAISER FOUNDATION HOSPITALS", ["050072"]),
        ("SOMEONE ELSE", []),  # no match: dropped from both, even with a state source
    ],
)
def test_shared_npi_goes_to_the_matching_owner(org_name: str, kept: list[str]) -> None:
    hospitals = {"050072": KAISER, "050180": JOHN_MUIR}
    result = add_ownership(shared_links(org_name), hospitals, {})
    assert result.loc[result["keep_flag"], "ccn"].tolist() == kept


def test_shared_npi_matching_both_is_dropped() -> None:
    hospitals = {"050072": JOHN_MUIR, "050180": JOHN_MUIR}
    result = add_ownership(shared_links("JOHN MUIR HEALTH"), hospitals, {})
    assert not result["keep_flag"].any()
    assert set(result["ownership_reason"]) == {"shared: several names match"}


def test_owned_npi_still_needs_the_type_rule() -> None:
    links = shared_links("JOHN MUIR HEALTH").iloc[[1]].assign(type_ok=False)
    result = add_ownership(links, {"050180": JOHN_MUIR}, {})
    assert result["owned"].all() and not result["keep_flag"].any()


@pytest.mark.parametrize("source", ["Trilliant", "state", "hospital file"])
def test_npi_outside_california_is_excluded(source: str) -> None:
    # Real case: NPI 1194826453 in Joplin, MO has the same name as the Oxnard hospital.
    oxnard = Hospital(name="ST JOHNS REGIONAL MEDICAL CENTER", cities=("OXNARD",))
    joplin = Site("2727 MCCLELLAND BLVD", "64804")
    names = ["ST JOHNS REGIONAL MEDICAL CENTER"]
    assert decide_ownership(source, names, "MO", joplin, oxnard) == (
        False, "practice address outside California"
    )
    assert decide_ownership(source, names, "CA", joplin, oxnard)[0] is True


@pytest.mark.parametrize(("decision", "kept"), [("", False), ("reject", False), ("keep", True)])
def test_review_npi_is_kept_only_if_i_say_so(decision: str, kept: bool) -> None:
    links = shared_links("OLD NAME").iloc[[1]].assign(
        source="Trilliant", address="1601 YGNACIO VALLEY RD"
    )
    result = add_ownership(links, {"050180": JOHN_MUIR}, {}, {("050180", NPI): decision})
    assert result["ownership_reason"].tolist() == ["review: name differs, same address"]
    assert result["keep_flag"].tolist() == [kept]


def test_keep_decision_cannot_rescue_an_excluded_npi() -> None:
    links = shared_links("FRESNO VAMC").iloc[[1]]
    result = add_ownership(links, {"050180": JOHN_MUIR}, {}, {("050180", NPI): "keep"})
    assert not result["keep_flag"].any()


def test_decisions_are_read_back(tmp_path: Path) -> None:
    path = tmp_path / "npi_decisions.csv"
    path.write_text(f"ccn,npi,my_decision,decision_reason\n50180,{NPI}, Keep ,x\n")
    assert load_decisions(path) == {("050180", NPI): "keep"}  # as a spreadsheet saves it


@pytest.mark.parametrize(
    "rows",
    [f"050180,{NPI},maybe,x\n", f"050180,{NPI},,x\n", f"050180,{NPI},keep,x\n050180,{NPI},reject,y\n"],
)
def test_bad_decisions_are_refused(tmp_path: Path, rows: str) -> None:
    path = tmp_path / "npi_decisions.csv"
    path.write_text("ccn,npi,my_decision,decision_reason\n" + rows)
    with pytest.raises(ValueError):
        load_decisions(path)


def test_unsaved_working_copy_decision_stops_the_run(tmp_path: Path) -> None:
    path = tmp_path / "npi_review.csv"
    path.write_text(f"ccn,npi,my_decision\n050180,{NPI},keep\n050072,{NPI},\n")
    check_working_copy(path, {("050180", NPI): "keep"})  # saved: fine
    with pytest.raises(ValueError):
        check_working_copy(path, {})
