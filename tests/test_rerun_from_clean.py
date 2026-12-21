"""A rerun from an empty data folder gives the same kept NPIs.

Runs the whole pipeline (export from the hospital project, then NPI validation) into a
temporary folder. NPPES answers come from the existing cache instead of the network, so
the test is fast and repeatable; the fetch and caching code still runs as usual.
"""

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))

import export_from_hospital_project as export  # noqa: E402
import validate_npis as validate  # noqa: E402

# The kept set produced by ingest/npi_decisions.csv at commit time: its size and the
# SHA-256 of the sorted "ccn,npi" lines. Update both, with a decision log entry, when the
# rules or decisions change on purpose.
EXPECTED_KEPT = 660
EXPECTED_KEPT_SHA256 = "674ecce2bf3e260a7a2b9295b1548073e02eae4961342e7aa65a7063495a03b4"

needs_inputs = pytest.mark.skipif(
    not (export.SOURCE_DB.exists() and validate.CACHE_DIR.exists()),
    reason="needs the hospital project database and the NPPES cache",
)


def kept_fingerprint(validated) -> tuple[int, str]:
    """Number of kept links and a checksum of them."""
    kept = validated.loc[validated["keep_flag"], ["ccn", "npi"]]
    lines = sorted(f"{ccn},{npi}" for ccn, npi in kept.itertuples(index=False))
    return len(lines), hashlib.sha256("\n".join(lines).encode()).hexdigest()


def cached_nppes(url: str) -> dict:
    """Answer an NPPES request from the saved responses, never the network."""
    npi = url.rsplit("number=", 1)[1]
    return json.loads((validate.CACHE_DIR / f"{npi}.json").read_text())


@needs_inputs
def test_rerun_from_clean_data_folder_gives_same_kept_set(tmp_path: Path) -> None:
    export.main(tmp_path / validate.EXPORTS)
    validated = validate.main(tmp_path, get=cached_nppes, delay=0)
    assert (tmp_path / validate.CACHE).exists()  # the run built its own cache
    assert kept_fingerprint(validated) == (EXPECTED_KEPT, EXPECTED_KEPT_SHA256)
