"""Tests for ingest/network_extract.py: pass-1 screening of parts, the cap, de-duplication."""

import gzip
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from network_extract import choose_parts, dedupe_rates, largest_network, network_product, screen_part  # noqa: E402

KEPT = {"1111111111": "050001", "2222222222": "050002"}


def part(tmp_path: Path, name: str, npis: list[int]) -> str:
    """A small gzipped part whose in_network section is broken: pass 1 must not read it."""
    head = json.dumps({"reporting_entity_name": "T", "provider_references": [
        {"provider_group_id": i, "provider_groups": [{"npi": [n], "tin": {"type": "ein", "value": "1"}}]}
        for i, n in enumerate(npis)]})
    body = head[:-1] + ', "in_network": [ {"broken": '
    path = tmp_path / name
    path.write_bytes(gzip.compress(body.encode()))
    return str(path)


def test_screen_two_sample_parts(tmp_path: Path) -> None:
    with_ours = screen_part(part(tmp_path, "CA_A.json.gz", [1111111111, 9999999999, 2222222222]), KEPT)
    without = screen_part(part(tmp_path, "CA_B.json.gz", [9999999999, 8888888888]), KEPT)
    assert (with_ours["matched_npis"], with_ours["hospitals"]) == (2, "050001;050002")
    assert (without["matched_npis"], without["hospitals"]) == (0, "")
    assert with_ours["provider_groups_seen"] == 3 and with_ours["remote_references"] == 0


def screen_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "source": ["a", "b", "c", "d", "e"],
        "size_bytes": [60, 50, 40, 30, 10],
        "matched_npis": [5, 9, 5, 0, 1],
        "hospitals": ["050001;050002", "050001;050003", "050004", "", "050005"],
    })


def test_all_matching_parts_fit_under_the_cap() -> None:
    selected, report = choose_parts(screen_frame(), cap_bytes=1000)
    assert set(selected["source"]) == {"a", "b", "c", "e"}  # d has none of our NPIs
    assert report["status"] == "full coverage" and report["selected_bytes"] == 160


def test_cap_takes_parts_by_matched_npis_and_reports_partial_coverage() -> None:
    # Order: b (9), then c (5, smaller than a), then a (5), then e (1). Cap 100: b + c = 90; a would pass it.
    selected, report = choose_parts(screen_frame(), cap_bytes=100)
    assert selected["source"].tolist() == ["b", "c"]
    assert report["status"] == "partial coverage"
    assert report["parts_left_out"] == ["a", "e"]
    assert report["hospitals_left_out"] == ["050002", "050005"]  # 050001 is also in b


def test_identical_rates_across_parts_are_kept_once() -> None:
    row = {"ccn": "050001", "npi": "1", "tin": "1", "billing_code": "470", "negotiated_type": "negotiated",
           "negotiated_rate": 30000.0, "billing_class": "institutional", "setting": "inpatient"}
    frame = pd.DataFrame([row | {"provider_group_id": "7", "source_file": "p1"},
                          row | {"provider_group_id": "12", "source_file": "p2"},  # same rate, other part
                          row | {"negotiated_rate": 31000.0, "provider_group_id": "3", "source_file": "p2"}])
    out = dedupe_rates(frame)
    assert out["negotiated_rate"].tolist() == [30000.0, 31000.0]


def test_part_with_unreadable_remote_references_counts_as_matching() -> None:
    screen = screen_frame().assign(remote_references=[0, 0, 0, 2, 0])  # d: no NPI found, but remote refs
    selected, report = choose_parts(screen, cap_bytes=1000)
    assert "d" in set(selected["source"]) and report["remote_reference_parts"] == 1
    # d ranks by the NPIs pass 1 found (0), so it is the first left out under a tight cap.
    _, tight = choose_parts(screen, cap_bytes=150)
    assert tight["parts_left_out"] == ["e", "d"]


def test_largest_network_of_a_product_by_total_size() -> None:
    parts = pd.DataFrame({
        "network_label": ["HMO A", "HMO A", "HMO B", "PPO A"],
        "product": ["HMO", "HMO", "HMO", "PPO"],
        "size_bytes": [40, 40, 70, 500],
    })
    assert largest_network(parts, "HMO") == {"network": "HMO A", "parts": 2, "bytes": 80}
    assert largest_network(parts, "EPO")["network"] is None


def test_aetna_network_product() -> None:
    assert network_product("AHF HMO") == "HMO"
    assert network_product("AHF PPO") == "PPO"
    assert network_product("AHF OA MC") == "OAP"
    assert network_product("Aetna Open Access Managed Choice") == "OAP"
