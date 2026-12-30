"""Tests for analysis/results_blue_shield.py on synthetic data only."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import results_blue_shield as rb  # noqa: E402


def test_file_gap_is_the_mean_over_distinct_price_files() -> None:
    hospital = pd.DataFrame({
        "ccn": ["A", "A", "A", "B"], "code": ["470"] * 4, "price_list_id": [1, 1, 2, 3],
        "mrf_effective_date": ["2026-12-01", "2026-12-01", "2025-12-01", "2026-06-01"]})
    gaps = rb.file_gap(hospital)
    assert abs(gaps[("A", "470")] - (0 + 365 / 30.44) / 2) < 1e-9  # two files, mean gap
    assert abs(gaps[("B", "470")] - 183 / 30.44) < 1e-9


def cells(n_systems: int = 6, per: int = 10, agree_share: float = 0.5) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    for s in range(n_systems):
        for k in range(per):
            category = "exact" if rng.random() < agree_share else "different"
            rows.append({"ccn": f"H{s}{k % 5}", "code": "470", "category": category, "system": f"S{s}",
                         "coverage": "both sides", "h_rate": 100.0, "i_rate": 100.0 if category == "exact" else 80.0,
                         "service_group": "inpatient"})
    return pd.DataFrame(rows)


def test_share_table_point_and_interval_bracket() -> None:
    frame = cells()
    table = rb.share_table(frame, "category", ["exact", "different"], "system", reps=200)
    assert table["n"].sum() == len(frame)
    assert ((table["low"] <= table["share"]) & (table["share"] <= table["high"])).all()


def test_by_system_interval_only_with_enough_hospitals_and_small_flag() -> None:
    frame = cells(n_systems=2, per=10)
    frame.loc[frame["system"] == "S1", "ccn"] = "ONLY"  # one hospital in S1
    table = rb.group_table(frame.assign(system_name=frame["system"]), "system_name", "ccn", reps=100,
                           min_hospitals=5).set_index("system_name")
    assert pd.notna(table.loc["S0", "low"]) and pd.isna(table.loc["S1", "low"])
    assert table["flag"].str.startswith("small").all()  # 10 pairs each < 50


def test_direction_median_log_ratio() -> None:
    frame = pd.DataFrame({"h_rate": [110.0, 90.0, 120.0], "i_rate": [100.0, 100.0, 100.0]})
    result = rb.direction(frame)
    assert abs(result["median log(H/I)"] - np.log(1.1)) < 1e-12
    assert abs(result["share H > I"] - 2 / 3) < 1e-12


def model_cells(ownership: list[str], seed: int = 1, n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    groups = ["procedures", "imaging", "labs", "inpatient"]
    return pd.DataFrame({
        "category": rng.choice(["exact", "different"], size=n), "service_group": rng.choice(groups, size=n),
        "ownership_group": rng.choice(ownership, size=n), "in_system": rng.random(n) < 0.7,
        "file_gap": rng.uniform(0, 12, size=n), "multi_rate": rng.random(n) < 0.5,
        "system": [f"S{i % 30}" for i in range(n)]})


def test_model_not_estimable_when_an_ownership_category_is_empty() -> None:
    result = rb.model_result(model_cells(["nonprofit", "for-profit"]))
    assert not result["estimable"]
    assert "own = government" in result["reasons"][0] and "labs merged" in result["reasons"][1]


def test_model_fits_with_all_categories_and_exploratory_two_level_ownership() -> None:
    full = rb.model_result(model_cells(["nonprofit", "for-profit", "government"]))
    assert full["estimable"] and not full["merged_labs"] and len(full["table"]) == 8
    two = rb.model_result(model_cells(["nonprofit", "for-profit"]), ownership=["nonprofit", "for-profit"])
    assert two["estimable"] and len(two["table"]) == 7


def test_model_fallback_merges_labs_when_labs_is_empty() -> None:
    frame = model_cells(["nonprofit", "for-profit", "government"])
    frame = frame[frame["service_group"] != "labs"]
    result = rb.model_result(frame)
    assert result["estimable"] and result["merged_labs"]


def test_keep_pairs_drops_only_scored_cells_outside_the_set() -> None:
    frame = pd.DataFrame({"ccn": ["A", "B", "C"], "code": ["470"] * 3,
                          "category": ["exact", "different", "hospital only"]})
    kept = rb.keep_pairs(frame, {("A", "470")})
    assert kept["ccn"].tolist() == ["A", "C"]


def test_copy_check_counts_identical_values_and_other_payers() -> None:
    bsc = pd.DataFrame({"ccn": ["A", "A"], "code": ["470", "807"], "rate": [100.0, 50.0]})
    insurer = pd.DataFrame({"ccn": ["A", "A"], "code": ["470", "807"], "rate": [100.0, 55.0]})
    others = pd.DataFrame({"ccn": ["A", "A", "A"], "code": ["470", "470", "807"], "rate": [100.0, 100.0, 50.0],
                           "parent": ["Aetna (CVS Health)", "Blue Shield of California", "Cigna"],
                           "payer": ["Aetna", "Blue Shield", "Cigna"]})
    row = rb.copy_check(others, bsc, insurer, {"A"}).iloc[0]
    assert row["codes with a Blue Shield rate"] == 2 and row["codes identical to a 1344 rate"] == 1
    assert row["of those, same value posted for another payer"] == 1
    assert row["their parent companies"] == "Aetna (CVS Health)"  # Cigna's 50 is not an identical 1344 value


def test_public_version_withholds_named_sections_and_check_finds_names() -> None:
    import results_blue_shield as rb
    text = ("# R\n\n## 5. By service group\n\nok\n\n## 6. By hospital system (descriptive, not a ranking)\n\n"
            "| Acme Health | 3 |\n\n### Exploratory, not pre-registered: without Acme, x\n\n**Primary agreement "
            "without Zenith Health**\n\n| ccn | a | b | c | d | e |\n|---|---|---|---|---|---|\n| 050001 | 7 | 2 | 1 | 3 | X |\n"
            "| 050002 | 5 | 0 | 0 | 0 |  |\n\n## 10. Sensitivity\n\nok\n")
    text = text.replace("without Acme, x", "without Zenith Health, and a copy check")
    public = rb.public_version(text)
    assert "Acme Health" not in public and "050001" not in public and "Zenith Health" not in public
    assert "2 hospital x code cells" in public and "## 10. Sensitivity" in public
    assert rb.check_public(public, ["Acme Health", "Zenith Health"]) == []
    assert rb.check_public(text, ["Acme Health"]) == ["Acme Health", "050001", "050002"]
