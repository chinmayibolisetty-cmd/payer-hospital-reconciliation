"""Tests for ingest/network_extract.py: pass-1 screening of parts, the cap, de-duplication."""

import gzip
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from network_extract import (choose_across_networks, choose_parts, dedupe_rates, expected_plan,  # noqa: E402
                             largest_network, network_product, pool_networks, product_networks,
                             drop_kaiser_hospitals, kaiser_network, kaiser_product, screen_part, uhc_products)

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


def test_every_network_of_the_product_largest_first_then_replication_gets_the_rest() -> None:
    parts = pd.DataFrame({
        "network_label": ["HMO A", "HMO A", "HMO B", "PPO A"],
        "product": ["HMO", "HMO", "HMO", "PPO"],
        "size_bytes": [40, 40, 70, 500],
    })
    networks = product_networks(parts, "HMO")
    assert networks["network"].tolist() == ["HMO A", "HMO B"]  # 80 before 70
    plan = expected_plan(networks, largest_network(parts, "PPO"), cap_bytes=200)
    assert plan["status"].tolist() == ["full", "full", "partial"]
    assert plan["extracted_bytes"].tolist() == [80, 70, 50]
    assert expected_plan(networks, None, cap_bytes=100)["status"].tolist() == ["full", "partial"]
    assert expected_plan(networks, None, cap_bytes=80)["status"].tolist() == ["full", "left out"]


def test_choose_across_networks_passes_the_remaining_cap_on() -> None:
    first = screen_frame()  # matching parts a, b, c, e = 160 bytes
    second = pd.DataFrame({"source": ["x", "y"], "size_bytes": [30, 20], "matched_npis": [3, 2],
                           "hospitals": ["050006", "050007"]})
    selected, reports = choose_across_networks([first, second], cap_bytes=190)
    assert reports[0]["status"] == "full coverage" and reports[0]["selected_bytes"] == 160
    assert reports[1]["status"] == "partial coverage" and selected["source"].tolist()[-1] == "x"
    assert reports[1]["hospitals_left_out"] == ["050007"]


def test_rates_pooled_across_networks_are_kept_once() -> None:
    row = {"ccn": "050001", "npi": "1", "tin": "1", "billing_code": "470", "negotiated_rate": 100.0}
    pooled = pool_networks([pd.DataFrame([row, row | {"billing_code": "807"}]), pd.DataFrame([row])])
    assert len(pooled) == 2


def test_uhc_hmo_licensee_files_are_hmo_and_vendor_files_out() -> None:
    inventory = pd.DataFrame({
        "network_label": ["Choice-Plus", "SignatureValue-Harmony", "OBH-California", "OHPH-ST", "PPO-00"],
        "toc_label": ["UHC of California", "UnitedHealthcare of California", "UnitedHealthcare of California",
                      "UHC of California", "UnitedHealthcare Benefits Plan of California"],
        "product": ["unclear", "unclear", "unclear", "unclear", "PPO"],
    })
    assert uhc_products(inventory) == ["HMO", "HMO", "out", "out", "PPO"]


def test_kaiser_networks_by_entity_and_region() -> None:
    assert kaiser_network("2026-12-01_KFHP_NC-COMMERCIAL_in-network-rates.zip") == "KFHP NC"
    assert kaiser_network("2026-12-01_SELF-FUNDED_SC-COMMERCIAL_in-network-rates.zip") == "SELF-FUNDED SC"
    assert [kaiser_product(n) for n in ["KFHP NC", "KPIC SC", "SELF-FUNDED NC"]] == ["HMO", "PPO", "unclear"]


def test_kaiser_screening_skips_kaiser_owned_hospitals() -> None:
    assert drop_kaiser_hospitals({"1": "050001", "2": "050002"}, {"050002"}) == {"1": "050001"}


def test_a_part_that_fails_to_screen_is_recorded_not_raised() -> None:
    from network_extract import screen_one

    result = screen_one(("/no/such/part.json.gz", "part.json.gz", "N", 10, KEPT))
    assert result["matched_npis"] == 0 and result["error"].startswith("FileNotFoundError")


def test_aetna_parts_use_the_resolved_url(tmp_path, monkeypatch) -> None:
    import pandas as pd
    import network_extract as ne
    path = tmp_path / "inv.parquet"
    pd.DataFrame({"insurer": ["Aetna", "Aetna"], "is_relevant": [True, True],
                  "network_name": ["AHF HMO", "AHF HMO"], "file_name": ["a.json.gz", "b.json.gz"],
                  "file_url": ["https://h//prd/a.json.gz", "https://h//prd/b.json.gz"],
                  "resolved_url": ["https://h/egress/prd/a.json.gz", None],
                  "size_bytes": [1, 2]}).to_parquet(path)
    monkeypatch.setattr(ne, "AETNA_INVENTORY", path)
    parts = ne.candidate_parts("aetna")
    assert parts["source"].tolist() == ["https://h/egress/prd/a.json.gz", "https://h//prd/b.json.gz"]
