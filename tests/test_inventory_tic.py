"""Tests for ingest/inventory_tic.py. No network calls."""

import gzip
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))

from inventory_tic import (  # noqa: E402
    Toc, is_gzipped, is_relevant, network_id, reporting_structures, resolve_url, summarize,
)

BSC = Toc("Blue Shield of California", "test", "https://example.org/toc.json.gz")
AETNA = Toc("Aetna", "test", "https://example.org/toc.json.gz")


def toc_stream(structures: list[dict]) -> io.BytesIO:
    """A gzipped TOC like the ones insurers publish."""
    body = {"reporting_entity_name": "X", "reporting_structure": structures}
    return io.BytesIO(gzip.compress(json.dumps(body).encode()))


def plan(name: str, plan_id: str = "940360524", id_type: str = "ein") -> dict:
    return {"plan_name": name, "plan_id": plan_id, "plan_id_type": id_type, "plan_market_type": "group"}


def test_one_row_per_file_with_all_its_plans() -> None:
    structures = [
        {"reporting_plans": [plan("A")], "in_network_files": [{"location": "u/f1.json.gz", "description": "in-network file"}],
         "allowed_amount_file": {"location": "u/aa.json.gz", "description": "allowed amount file"}},
        {"reporting_plans": [plan("B")], "in_network_files": [{"location": "u/f1.json.gz", "description": "in-network file"}]},
    ]
    frame = summarize(BSC, reporting_structures(toc_stream(structures)))
    in_network = frame[frame["file_type"] == "in-network"].iloc[0]
    assert len(frame) == 2
    assert (in_network["n_plans"], in_network["plan_names"], in_network["file_name"]) == (2, "A; B", "f1.json.gz")
    assert set(frame["file_type"]) == {"in-network", "allowed-amount"}


OWN = "https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/2026-12-01/inNetworkRates/"


def row(insurer: Toc, file_name: str, plans: list[dict], file_type: str = "in-network", base: str = OWN):
    structures = [{"reporting_plans": plans, "in_network_files": [{"location": f"{base}{file_name}"}]}]
    out = summarize(insurer, reporting_structures(toc_stream(structures))).iloc[0]
    return out.copy() if file_type == "in-network" else out.copy().replace({"in-network": file_type})


def test_relevance_rules() -> None:
    assert is_relevant(row(BSC, "2026-12-01_100-PPO_BSC.json.gz", [plan("PPO")]))
    assert not is_relevant(row(BSC, "2026-12-01_000117-HMO-EPO-Chiro_BSC.json.gz", [plan("HMO-EPO-Chiro")]))
    assert not is_relevant(row(BSC, "x.json.gz", [plan("Dental PPO")]))
    assert not is_relevant(row(BSC, "2026-12-01_Blue-Shield-of-California_Dental_0229_in-network.json.gz", [plan("X")]))
    assert not is_relevant(row(BSC, "2026-12-01_1-PPO-Acu_BSC.json.gz", [plan("PPO-Acu")]))
    # Other Blue plans' networks and capitation files are out.
    assert not is_relevant(row(BSC, "2026-12_720_27B0_in-network-rates_24_of_25.json.gz?&Expires=1",
                               [plan("PPO")], base="https://bsca.mrf.bcbs.com/"))
    assert not is_relevant(row(BSC, "2026-12-01_Blue-Shield-of-California_PMPM-1224-H07_cap-rates.json.gz", [plan("HMO")]))
    assert not is_relevant(row(BSC, "2026-12-01_EYEMED_Blue-Shield-of-California_in-network-rates.json.gz", [plan("X")]))
    # Medical plans that include pediatric dental stay in.
    assert is_relevant(row(BSC, "2026-12-01_5-Blue-Shield-Gold-80-PPO-350-25-Child-Dental_BSC.json.gz",
                           [plan("Blue Shield Gold 80 PPO 350/25 Child Dental")]))
    assert not is_relevant(row(BSC, "x.json.gz", [plan("PPO")], file_type="allowed-amount"))
    # Aetna: only files with a California HIOS plan.
    assert is_relevant(row(AETNA, "pl-1.json.gz", [plan("Open Access", "40733CA011", "hios")]))
    assert not is_relevant(row(AETNA, "pl-2.json.gz", [plan("Open Access", "40733TX011", "hios")]))
    assert not is_relevant(row(AETNA, "pl-3.json.gz", [plan("Employer plan", "123456789", "ein")]))


def test_gzip_detection() -> None:
    assert is_gzipped("f.json.gz", "application/octet-stream", None)
    assert is_gzipped("f.json", "text/plain", "gzip")
    assert not is_gzipped("f.json", "application/json", None)
    assert not is_gzipped("f.json", float("nan"), None)  # failed HEAD: no headers


def test_aetna_url_is_resolved() -> None:
    broken = "https://mrf.healthsparq.com//prd/mrf/AETNACVS_I/ALICFI/2026-12-05/inNetworkRates/f.json.gz"
    assert resolve_url(broken) == (
        "https://mrf.healthsparq.com/aetnacvs-egress.nophi.kyruushsq.com/prd/mrf/AETNACVS_I/"
        "ALICFI/2026-12-05/inNetworkRates/f.json.gz"
    )
    fine = "https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/x.json.gz"
    assert resolve_url(fine) == fine


def test_network_id() -> None:
    assert network_id("Blue Shield of California", "2026-12-01_1344-Blue-Shield-Gold-80-PPO_Blue-Shield-of-California.json.gz") == "1344"
    assert network_id("Blue Shield of California", "2026-12-01_EYEMED_Blue-Shield-of-California.json.gz") is None
    assert network_id("Aetna", "2026-12-05_pl-gt-hr23-b039_Aetna-Life-Insurance-Company.json.gz") == "pl-gt-hr23"
