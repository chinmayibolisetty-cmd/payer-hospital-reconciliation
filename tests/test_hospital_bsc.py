"""Tests for the hospital-side Blue Shield mapping in ingest/hospital_bsc.py."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from hospital_bsc import classify, coverage, is_blue_shield, label_text  # noqa: E402


@pytest.mark.parametrize("payer, plan, expected", [
    ("blue shield of california", "Blue Shield PPO", True),
    ("california physicians' service, dba blue shield of california", "HMO", True),
    ("blue_shield", "QHP", True),
    ("anthem blue cross", "PPO", False),
    ("blue cross blue shield", "Blue Shield", False),  # BlueCard / out-of-state Blues
    ("blue cross - ar", "BLUE SHIELD COMMERCIAL", False),
    ("aetna", "PPO", False),
])
def test_blue_shield_of_california_only(payer: str, plan: str, expected: bool) -> None:
    assert is_blue_shield(label_text(payer, None, plan)) is expected


@pytest.mark.parametrize("payer, plan, lob, product", [
    ("blue shield of california", "Blue Shield PPO", "Commercial", "PPO"),
    ("blue shield", "Tandem Ppo", "Commercial", "PPO"),
    ("blue shield", "Commercial|ACO Trio", "Commercial", "HMO"),
    ("blue shield", "Hmo/Pos", "Commercial", "HMO"),
    ("blue shield eppo", "BLUE SHIELD EPPO", "Commercial", "EPO"),
    ("blue shield", "Ppo/Epo", "Commercial", "unclear"),
    ("blue shield", "COMM", "Commercial", "unclear"),
    ("blue shield non-epn", "BLUE SHIELD NON-EPN", "Commercial", "unclear"),
    ("blue shield", "EPN", "Commercial", "other"),
    ("blue shield", "Covered California/IFP/PPO", "Commercial", "other"),
    ("blue shield ca", "Commercial|Exchange", "Exchange/individual", "other"),
    ("blue shield mcr adv", "BLUE SHIELD MCR ADV", "Medicare Advantage", "other"),
    ("mc blue shield promise health plan", "SHPS SHEN", "Commercial", "other"),
    ("blue shield behav hlth", "BLUE SHIELD BEHAV HLTH", "Commercial", "other"),
])
def test_product_classification(payer: str, plan: str, lob: str, product: str) -> None:
    assert classify(label_text(payer, None, plan), lob)[0] == product


def test_coverage_counts_cells_once_per_side() -> None:
    hospital = {("050001", "470"), ("050002", "470"), ("050003", "85025")}
    insurer = {("050001", "470"), ("050004", "85025")}
    table = coverage(hospital, insurer)
    assert table.loc["470"].tolist() == [1, 1, 0]
    assert table.loc["85025"].tolist() == [0, 1, 1]
    assert table.loc["total"].tolist() == [1, 2, 1]


def test_match_groups_follow_the_product_decision() -> None:
    from hospital_bsc import MATCHES, match_group
    assert match_group("unclear", "several products named: EPO/PPO") == "PPO/EPO"
    assert match_group("unclear", "several products named: HMO/PPO") == "HMO/PPO mix"
    assert match_group("unclear", "several products named: HMO/EPO/PPO") == "HMO/PPO mix"
    assert match_group("unclear", "no product named") == "no product named"
    assert match_group("EPO", "one product named") == "EPO"
    assert MATCHES["1344 primary"] == {"PPO", "EPO", "PPO/EPO"}
    assert MATCHES["1344 S3 strict PPO"] == {"PPO"}
    assert MATCHES["1344 primary"] < MATCHES["1344 S2 broader"]
    assert "other" not in set().union(*MATCHES.values())  # individual market (EPN) never matches


@pytest.mark.parametrize("payer, plan, product", [
    ("blue shield", "MCRPPO", "other"),   # Medicare Advantage written as a prefix (hand check round 1)
    ("blue shield", "MCRHMO", "other"),
    ("blue shield ppo", "BLUE SHIELD VALUE EXCHANG", "other"),  # truncated "exchange"
])
def test_hand_check_round1_regex_fixes(payer: str, plan: str, product: str) -> None:
    assert classify(label_text(payer, None, plan), "Commercial")[0] == product


def test_mcr_prefix_reason_and_ordinary_names_unchanged() -> None:
    assert classify(label_text("blue shield", None, "MCRPPO"), "Commercial") == ("other", "government program")
    assert classify(label_text("blue shield", None, "Blue Shield PPO"), "Commercial")[0] == "PPO"
