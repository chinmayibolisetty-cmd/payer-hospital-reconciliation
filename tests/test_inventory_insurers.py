"""Tests for the event-level TOC summary and scope rules in ingest/inventory_insurers.py."""

import io
import json
import sys
from pathlib import Path

import ijson

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
from inventory_insurers import product_of, scope, summarize_events  # noqa: E402

TOC = {"reporting_entity_name": "x", "reporting_structure": [
    {"reporting_plans": [{"plan_name": "A", "plan_id_type": "HIOS", "plan_id": "12345CA001", "plan_market_type": "group"},
                         {"plan_name": "B", "plan_id_type": "EIN", "plan_id": "123456789", "plan_market_type": "group"}],
     "in_network_files": [{"description": "f1", "location": "https://h/CA_ABC.json.gz"}]},
    {"in_network_files": [{"description": "f1", "location": "https://h/CA_ABC.json.gz"},
                          {"description": "f2", "location": "https://h/OH_X.json.gz"}],
     "reporting_plans": [{"plan_name": "C", "plan_id_type": "HIOS", "plan_id": "99999OH001", "plan_market_type": "individual"}]},
]}


def test_summarize_events_counts_plans_per_file_in_any_key_order() -> None:
    files = summarize_events(ijson.parse(io.BytesIO(json.dumps(TOC).encode())))
    ca = files["https://h/CA_ABC.json.gz"]
    assert (ca["plan_entries"], ca["ca_plan_entries"]) == (3, 1)
    assert ca["markets"] == {"group", "individual"} and ca["plan_names"] == ["A", "B", "C"]
    assert files["https://h/OH_X.json.gz"]["ca_plan_entries"] == 0


def test_scope_rules() -> None:
    assert scope("anthem", "CA_HXCVMED0000.json.gz", 0, "").startswith("candidate")
    assert scope("anthem", "2026-12_020_02E0_in-network-rates_1_of_3.json.gz", 0, "") == "out: BlueCard (other Blue plan) file"
    assert scope("cigna", "2026-12-01_cigna_southern-ca-hmo_in-network-rates.json.gz", 0, "").startswith("candidate")
    assert scope("cigna", "2026-12-01_cigna_southern-ca-hmo-cap_in-network-rates.json.gz", 0, "") == "out: capitation"
    assert scope("cigna", "2026-12-01_cigna_alabama-hmo_in-network-rates.json.gz", 0, "") == "out: other state's network"
    assert scope("cigna", "2026-12-01_cigna_savannah-gatekeeper-ppo_in-network-rates.json.gz", 0, "") == "out: other state's network"
    assert scope("cigna", "2026-12-01_cigna-health-life-insurance-company_az-localflex-incl-ebh-and-pathwell_in-network-rates.json.gz",
                 0, "") == "out: other state's network"
    assert scope("cigna", "2026-12-01_cigna_pathwell-ppo_in-network-rates.json.gz", 0, "").startswith("candidate: national")
    assert scope("uhc", "x_Insurer_Behavior-Health_P3_in-network-rates.json.gz", 0, "") == "out: not medical / behavioral health"
    assert scope("kaiser", "2026-12-01_KFHP_NC-COMMERCIAL_in-network-rates.zip", 89, "") == "candidate: Kaiser California region"
    assert scope("healthnet", "2026-12-03_centene_healthnet-or_in-network.json", 0, "") == "out: other state"
    assert scope("healthnet", "2026-12-03_centene_ambetter-ca_in-network.json", 0, "") == "out: individual market"


def test_product_of() -> None:
    assert product_of("UHC-Benefits_Insurer_PPO-00_P3", None) == "PPO"
    assert product_of("UHC_Insurer_EPO-00_S1", None) == "EPO"
    assert product_of("CA_X", "Prudent Buyer PPO") == "PPO"
    assert product_of("x", "HMO/POS") == "unclear: HMO/POS"


def test_network_label_and_duplicates() -> None:
    import pandas as pd
    from inventory_insurers import network_label, possible_duplicates
    a = "2026-12-01_UnitedHealthcare-Benefits-Plan-of-California_Insurer_PPO-00_P3_in-network-rates.json.gz"
    b = "2026-12-01_UnitedHealthcare-Benefits-Plan-of-CA_Insurer_PPO-00_P3_in-network-rates.json.gz"
    assert network_label(a, None) == network_label(b, None) == "PPO-00"
    assert network_label("x.json.gz", "NATIONAL OAP") == "NATIONAL OAP"
    frame = pd.DataFrame({"insurer": ["uhc"] * 3, "scope": ["candidate: x"] * 3, "network_label": ["PPO-00", "PPO-00", "EPO-00"],
                          "size_bytes": [15568715429, 15568715417, 15219847021], "file_name": [a, b, "c"]})
    dups = possible_duplicates(frame)
    assert list(dups["network_label"]) == ["PPO-00"] and int(dups["count"].iloc[0]) == 2


def test_resuming_reader_continues_at_next_byte(monkeypatch) -> None:
    from inventory_insurers import ResumingReader
    data = b"0123456789" * 10
    calls = []

    class Flaky:
        def __init__(self, start: int, fail_after: int | None) -> None:
            self.buf, self.fail_after, self.sent = io.BytesIO(data[start:]), fail_after, 0

        def read(self, size: int = -1) -> bytes:
            if self.fail_after is not None and self.sent >= self.fail_after:
                raise TimeoutError
            chunk = self.buf.read(size)
            self.sent += len(chunk)
            return chunk

        def close(self) -> None:
            pass

    def opener(url: str, start: int):
        calls.append(start)
        return Flaky(start, 30 if start == 0 else None)

    monkeypatch.setattr("inventory_insurers.time.sleep", lambda seconds: None)  # no waiting in the test
    reader = ResumingReader("u", opener=opener)
    out = b"".join(iter(lambda: reader.read(7), b""))
    assert out == data and calls == [0, 35] and reader.resumes == 1
