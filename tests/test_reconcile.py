"""Tests for analysis/reconcile.py on made-up rates only."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
from reconcile import (  # noqa: E402
    agreement_shares, classify, closest_pair, median_pair, score_cells, shuffle_insurer,
    chance_baseline, stratified_draw, synthetic_dry_run,
)


@pytest.mark.parametrize("h, i, category", [
    (100.9, 100.0, "exact"),        # within $1
    (10050.0, 10000.0, "exact"),    # within 0.5% of the insurer rate
    (10051.0, 10000.0, "close"),
    (110.0, 100.0, "close"),        # r = 1.1 is close (inclusive)
    (90.0, 100.0, "close"),
    (89.0, 100.0, "different"),
    (150.0, 100.0, "different"),    # r = 1.5 is different (inclusive)
    (50.0, 100.0, "different"),
    (151.0, 100.0, "very different"),
    (49.0, 100.0, "very different"),
])
def test_categories_use_ratio_hospital_over_insurer(h: float, i: float, category: str) -> None:
    assert classify(h, i) == category


def test_exact_denominator_is_the_insurer_rate() -> None:
    # I = 10,000, so the exact limit is 50.00. With H as the base the answers would flip.
    assert classify(9950.2, 10000.0) == "exact"   # gap 49.8 <= 50.00 (H-based limit 49.75)
    assert classify(10050.2, 10000.0) == "close"  # gap 50.2 > 50.00 (H-based limit 50.25)


def test_pair_rules() -> None:
    assert closest_pair([100.0, 300.0], [290.0, 1000.0]) == (300.0, 290.0)
    assert median_pair([100.0, 300.0, 500.0], [200.0, 400.0]) == (300.0, 300.0)


def test_score_cells_routes_one_side_and_rate_type() -> None:
    hospital = pd.DataFrame({"ccn": ["A", "B", "C"], "code": ["470"] * 3, "rate": [100.0, 100.0, 100.0]})
    insurer = pd.DataFrame({"ccn": ["A", "D"], "code": ["470"] * 2, "rate": [100.0, 100.0]})
    cells = score_cells(hospital, insurer, rate_type_only={("C", "470"), ("E", "470")}).set_index("ccn")["category"]
    assert cells.to_dict() == {"A": "exact", "B": "hospital only", "C": "rate-type mismatch", "D": "insurer only"}
    shares = agreement_shares(cells.reset_index())
    assert shares["exact"] == 1.0  # one-side and rate-type cells are not in the shares


def test_shuffle_keeps_cells_and_rates_within_code() -> None:
    insurer = pd.DataFrame({"ccn": list("ABCDE") * 2, "code": ["470"] * 5 + ["85025"] * 5,
                            "rate": [float(x) for x in range(10)]})
    shuffled = shuffle_insurer(insurer, seed=1)
    for code in ("470", "85025"):
        a, b = insurer[insurer.code == code], shuffled[shuffled.code == code]
        assert set(a.ccn) == set(b.ccn) and sorted(a.rate) == sorted(b.rate)
    assert not shuffled.sort_values(["code", "ccn"]).rate.tolist() == insurer.sort_values(["code", "ccn"]).rate.tolist()


def test_stratified_draw_is_fixed_and_spreads_systems() -> None:
    cells = pd.DataFrame({"ccn": [f"{n:03d}" for n in range(200)],
                          "service_group": ["imaging"] * 100 + ["labs"] * 60 + ["inpatient"] * 40,
                          "system": [f"S{n % 10}" for n in range(200)]})
    a, b = stratified_draw(cells, n=20, seed=5), stratified_draw(cells, n=20, seed=5)
    assert a.ccn.tolist() == b.ccn.tolist() and len(a) == 20
    assert a.service_group.value_counts().to_dict() == {"imaging": 10, "labs": 6, "inpatient": 4}
    assert a[a.service_group == "imaging"].system.value_counts().max() == 1


def test_synthetic_dry_run_recovers_the_mix() -> None:
    ok, expected, recovered = synthetic_dry_run()
    assert ok and (expected - recovered).abs().max() <= 0.01


def test_chance_baseline_is_fixed_by_seed_and_low_on_unrelated_rates() -> None:
    hospital = pd.DataFrame({"ccn": [f"H{n}" for n in range(30)], "code": ["470"] * 30,
                             "rate": [1000.0 * 1.5 ** n for n in range(30)]})
    insurer = hospital.copy()  # perfect agreement before shuffling
    a = chance_baseline(hospital, insurer, set(), seeds=range(1, 11))
    b = chance_baseline(hospital, insurer, set(), seeds=range(1, 11))
    assert a.equals(b) and list(a.index) == list(range(1, 11))
    assert a.mean() < 0.3  # rates 1.5x apart only agree where a hospital keeps its own rates


def test_setting_rule_applies_to_each_row() -> None:
    from reconcile import setting_allowed
    assert setting_allowed("45378", "outpatient") and setting_allowed("45378", "both")
    assert not setting_allowed("45378", "inpatient")  # Eisenhower 45378 "both; inpatient" case
    assert setting_allowed("807", "inpatient") and not setting_allowed("807", "outpatient")
    assert not setting_allowed("85025", None)


def test_campus_rule_for_050382() -> None:
    from reconcile import CAMPUS_RULES, campus_dropped
    assert campus_dropped("050382", "Qvh Ppo/Epo")
    assert not campus_dropped("050382", "Ich Ppo/Epo")      # the CCN's named campus stays
    assert not campus_dropped("050382", "Blue Shield PPO")  # untagged rows stay
    assert not campus_dropped("050001", "Qvh Ppo/Epo")      # rule is per CCN
    assert CAMPUS_RULES["050382"]["drop_npis"] == {"1063441293"}


def test_dry_run_gate() -> None:
    from reconcile import dry_run_gate
    assert dry_run_gate(True, pd.Series([0.10, 0.14, 0.16]))       # mean 0.133
    assert not dry_run_gate(True, pd.Series([0.15, 0.15]))         # mean must be under 0.15
    assert not dry_run_gate(False, pd.Series([0.05]))              # synthetic must pass too


def test_ccn_type_and_name_similarity() -> None:
    from reconcile import TAXONOMY_TYPE, ccn_type, full_name_similarity
    assert ccn_type("Acute Care Hospitals", "MEMORIALCARE LONG BEACH MEDICAL CENTER") == "general acute"
    assert ccn_type("Acute Care Hospitals", "LOMA LINDA UNIVERSITY CHILDREN'S HOSPITAL") == "children's"
    assert ccn_type("Childrens", "VALLEY CHILDREN'S HOSPITAL") == "children's"
    assert TAXONOMY_TYPE["282NC2000X"] == "children's" and TAXONOMY_TYPE["282NR1301X"] == "general acute"
    # a shared place word is not a match; the same name is
    assert full_name_similarity({"LOS", "ANGELES", "COUNTY", "OLIVE", "VIEW", "UCLA"}, {"LOS", "ANGELES"}) < 0.85
    assert full_name_similarity({"UCI", "LAKEWOOD"}, {"UCI", "LAKEWOOD"}) == 1.0


def test_at_own_site() -> None:
    from reconcile import at_own_site, normalize_address
    keys = {"050168": [normalize_address("101 E VALENCIA MESA DR")], "050116": [normalize_address("18300 ROSCOE BLVD")]}
    assert at_own_site("050168", "101 E VALENCIA MESA DR", "92835", keys) is True
    assert at_own_site("050116", "18300 ROSCOE BOULEVARD", "91328", keys) is True  # ZIP variant, suffix spelled out
    assert at_own_site("050168", "2767 E IMPERIAL HWY", "92821", keys) is False
    assert at_own_site("050999", "1 MAIN ST", "90000", keys) is None


DATA = Path(__file__).resolve().parents[1] / "data" / "interim" / "npi_validated.parquet"


@pytest.mark.skipif(not DATA.exists(), reason="needs data/interim/npi_validated.parquet")
def test_miller_childrens_npi_is_dropped_for_long_beach_memorial() -> None:
    from reconcile import multi_site_npis, npi_exclusions
    excluded = npi_exclusions()
    row = excluded[(excluded.ccn == "050485") & (excluded.npi == "1477596583")]
    assert len(row) == 1 and row.iloc[0]["rule"] == "type"
    review = excluded[(excluded.ccn == "050599") & (excluded.npi == "1346554631")]
    assert review["rule"].tolist() == ["enrollment review"]  # my decision: special-program CCN 059808
    flagged = set(zip(multi_site_npis().ccn, multi_site_npis().npi))
    assert ("050135", "1023010113") in flagged  # Hollywood / Van Nuys / Culver City
    assert ("050025", "1497021265") in flagged and ("050168", "1891904942") in flagged


@pytest.mark.parametrize("a, b, same", [
    ("UCI MEDICAL CENTER, 100 THE CITY DRIVE, SOUTH", "100 THE CITY DR S", True),  # building prefix, suffix
    ("757 WESTWOOD BLVD. GONDA OBSERVATION UNIT", "757 WESTWOOD PLZ", True),     # building text after suffix
    ("ONE HOAG DRIVE", "ONE HOAG DR", True),                                      # spelled number
    ("513 PARNASSUS AVE STE S-320", "513 PARNASSUS AVE", True),                  # suite
    ("1600 W AVENUE J", "1600 W AVENUE J", True),                                # name after the suffix word
    ("18300 HIGHWAY 18", "18300 US HIGHWAY 18", True),                           # route prefix
    ("2540 EAST ST", "2540 EAST STREET", True),                                  # direction word as the name
    ("15248 11TH ST", "15248 ELEVENTH ST", True),                                # ordinal
    ("4929 VAN NUYS BL", "4929 VAN NUYS BLVD", True),
    ("403 1700 4TH STREET", "1975 4TH STREET", False),                           # suite first; 275 apart
    ("2767 E IMPERIAL HWY", "101 E VALENCIA MESA DR", False),                    # another site
])
def test_address_normalization(a: str, b: str, same: bool) -> None:
    from reconcile import normalize_address, same_site
    assert same_site(normalize_address(a), normalize_address(b)) is same


@pytest.mark.parametrize("a, b, exact, within_100", [
    ("UCI MEDICAL CENTER, 100 THE CITY DRIVE, SOUTH", "101 THE CITY DR S", False, True),
    ("513 PARNASSUS AVE STE S-320", "505 PARNASSUS AVE", False, True),
    ("2315 STOCKTON BLVD", "2521 STOCKTON BLVD", False, False),
])
def test_s8_exact_vs_s8b_tolerance(a: str, b: str, exact: bool, within_100: bool) -> None:
    """S8 compares exact normalized addresses; S8b counts the same street within 100 numbers as one site."""
    from reconcile import S8B_HOUSE_NUMBER_TOLERANCE, normalize_address, same_site
    assert same_site(normalize_address(a), normalize_address(b)) is exact
    assert same_site(normalize_address(a), normalize_address(b), S8B_HOUSE_NUMBER_TOLERANCE) is within_100
