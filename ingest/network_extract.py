"""Network-level extraction for one representative insurer network (PLAN.md section 4A).

The representative is a network, which may be split over many files ("parts"). The rule:
  1. pass 1 (provider_references only) runs on every part, to find the parts that
     contain one of our kept hospital NPIs; pass 1 stops where provider_references ends;
  2. only matching parts are extracted (pass 2, ingest/tic_extract.py);
  3. a download cap of 150 GB compressed per insurer: if the matching parts exceed it,
     parts are taken in descending order of matched NPIs until the next part would pass
     the cap, and the insurer is reported as "partial coverage", with the parts and
     hospitals left out;
  4. identical rate rows found in several parts are kept once before pairing.

Usage:
  python ingest/network_extract.py screen --insurer anthem --network "CA PPO SELECT" [--limit N]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tic_extract as te  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INVENTORY_DIR = ROOT / "data" / "interim" / "tic_inventory_insurers"
SCREEN_DIR = ROOT / "data" / "interim" / "tic_screen"
# Fixed before the tag (my decision 2026-12-21): at most 150 GB of compressed parts are
# extracted per insurer. Pass-1 reads are not counted against it (they stop early).
DOWNLOAD_CAP_BYTES = 150 * 10**9

# Columns that identify a rate row independently of the part it came from. provider_group_id
# is left out on purpose: group IDs are numbered within each file, so the same contract
# gets different IDs in different parts.
RATE_KEY = ["ccn", "npi", "tin", "tin_type", "billing_code", "code_type", "negotiation_arrangement",
            "negotiated_type", "negotiated_rate", "billing_class", "setting", "service_code",
            "billing_code_modifier", "expiration_date"]


def screen_part(source: str, kept: dict[str, str]) -> dict[str, Any]:
    """Pass 1 on one part: which kept NPIs (and hospitals) it references, and bytes read."""
    backend = te.c_backend()
    log = te.Log(backend=backend.backend)
    start = time.monotonic()
    stream, compressed, unpacked = te.open_json(source)
    with stream:
        groups = te.read_provider_references(stream, kept, log, backend)
    npis = sorted({p.npi for providers in groups.values() for p in providers})
    return {
        "source": source,
        "matched_npis": len(npis),
        "npis": ";".join(npis),
        "hospitals": ";".join(sorted({kept[n] for n in npis})),
        "provider_groups_seen": log.provider_groups_seen,
        "provider_groups_kept": log.provider_groups_kept,
        # A part whose references live in remote files cannot be screened by pass 1.
        "remote_references": log.provider_references_remote,
        "compressed_bytes_read": compressed.count,
        "json_bytes_read": unpacked.count,
        "seconds": round(time.monotonic() - start, 1),
    }


def choose_parts(screen: pd.DataFrame, cap_bytes: int = DOWNLOAD_CAP_BYTES) -> tuple[pd.DataFrame, dict]:
    """Matching parts to extract under the cap, and the coverage report.

    screen needs source, size_bytes, matched_npis and hospitals (';'-joined CCNs).
    Order: most matched NPIs first; ties go to the smaller file, then the name, so the
    choice is fixed in advance and does not depend on file order in the TOC.
    """
    matching = screen[screen["matched_npis"] > 0].sort_values(
        ["matched_npis", "size_bytes", "source"], ascending=[False, True, True])
    total, chosen = 0, []
    for row in matching.itertuples(index=False):
        if total + row.size_bytes > cap_bytes:
            break
        chosen.append(row.source)
        total += row.size_bytes
    selected = matching[matching["source"].isin(chosen)]
    left = matching[~matching["source"].isin(chosen)]
    hospitals = lambda frame: {h for value in frame["hospitals"] for h in str(value).split(";") if h}  # noqa: E731
    report = {
        "parts": len(screen),
        "matching_parts": len(matching),
        "matching_bytes": int(matching["size_bytes"].sum()),
        "selected_parts": len(selected),
        "selected_bytes": int(total),
        "status": "full coverage" if left.empty else "partial coverage",
        "parts_left_out": left["source"].tolist(),
        "hospitals_left_out": sorted(hospitals(left) - hospitals(selected)),
    }
    return selected, report


def dedupe_rates(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep one copy of rate rows that appear identically in several parts."""
    key = [c for c in RATE_KEY if c in frame.columns]
    return frame.drop_duplicates(subset=key, keep="first").reset_index(drop=True)


def network_parts(insurer: str, network: str) -> pd.DataFrame:
    """Candidate parts of one network from the insurer inventory, with sizes."""
    inventory = pd.read_parquet(INVENTORY_DIR / f"{insurer}.parquet")
    parts = inventory[inventory["scope"].str.startswith("candidate") & (inventory["network_label"] == network)]
    return parts[["request_url", "file_name", "size_bytes"]].rename(columns={"request_url": "source"})


def main(argv: list[str] | None = None) -> None:
    """Pass-1 screen of a network's parts (smallest first with --limit); writes a Parquet."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["screen"])
    parser.add_argument("--insurer", required=True)
    parser.add_argument("--network", required=True)
    parser.add_argument("--limit", type=int, help="screen only the N smallest parts (a test)")
    args = parser.parse_args(argv)
    parts = network_parts(args.insurer, args.network).sort_values("size_bytes")
    if args.limit:
        parts = parts.head(args.limit)
    kept = te.load_kept_npis()
    rows = []
    for part in parts.itertuples(index=False):
        result = screen_part(part.source, kept) | {"file_name": part.file_name, "size_bytes": part.size_bytes}
        rows.append(result)
        print(f"{part.file_name}: {result['matched_npis']} kept NPIs, {len(result['hospitals'].split(';')) if result['hospitals'] else 0} "
              f"hospitals, {result['provider_groups_seen']} groups, remote refs {result['remote_references']}, "
              f"read {result['compressed_bytes_read'] / 1e6:.1f} of {part.size_bytes / 1e6:.1f} MB in {result['seconds']} s", flush=True)
    SCREEN_DIR.mkdir(parents=True, exist_ok=True)
    out = SCREEN_DIR / f"{args.insurer}_{args.network.replace(' ', '_')}{'_test' if args.limit else ''}.parquet"
    pd.DataFrame(rows).to_parquet(out, index=False)
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
