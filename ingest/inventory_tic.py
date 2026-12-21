"""Inventory insurer Transparency in Coverage (TiC) files without downloading them.

Streams each table of contents (TOC) over HTTP, gunzipping and parsing it on the fly
with ijson, so a large TOC is never held in memory or written to disk. Writes one row
per file the TOC points to, then sends a HEAD request to every in-network file kept for
this project to record its size.

Output: data/interim/tic_inventory.parquet
Usage: python ingest/inventory_tic.py
"""

import gzip
import zlib
import hashlib
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import ijson
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT_FILE = ROOT / "data" / "interim" / "tic_inventory.parquet"
# HEAD results, so a rerun does not ask the server again. Delete to refresh sizes.
HEAD_CACHE = ROOT / "data" / "cache" / "tic_head.parquet"
# First network name in one file per network, read from its first 64 KB.
NETWORK_CACHE = ROOT / "data" / "cache" / "tic_network_names.parquet"
PEEK_BYTES = 65536
USER_AGENT = "tic-inventory/1.0"
# A few HEAD requests at a time: quick, and light for the file host.
PARALLEL_REQUESTS = 8
SAMPLE_PLAN_NAMES = 5


@dataclass(frozen=True)
class Toc:
    """One table of contents and where it was found."""

    insurer: str
    source: str  # the insurer's TiC brand or plan group
    url: str


# Current TOCs, found through AccessMRF (www.accessmrf.com/sources), which records the
# URLs that each insurer's HealthSparq portal lists. Update monthly.
TOCS = (
    Toc(
        "Blue Shield of California", "BSCA (all plans)",
        "https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA/"
        "2026-12-01/tableOfContents/2026-12-01_Blue-Shield-of-California_index.json.gz",
    ),
    Toc(
        "Aetna", "ALICFI (fully insured): Aetna Health of California Inc.",
        "https://mrf.healthsparq.com/aetnacvs-egress.nophi.kyruushsq.com/prd/mrf/AETNACVS_I/"
        "ALICFI/2026-12-05/tableOfContents/2026-12-05_Aetna-Health-of-California-Inc-_index.json.gz",
    ),
    Toc(
        "Aetna", "ALICFI (fully insured): Aetna Life Insurance Company",
        "https://mrf.healthsparq.com/aetnacvs-egress.nophi.kyruushsq.com/prd/mrf/AETNACVS_I/"
        "ALICFI/2026-12-05/tableOfContents/2026-12-05_Aetna-Life-Insurance-Company_index.json.gz",
    ),
)

# Files for benefits that never involve a hospital stay or procedure. "Child Dental" is
# left alone: ACA metal-tier medical plans that include pediatric dental carry it in
# their name (Blue-Shield-Gold-80-PPO-350-25-Child-Dental).
NOT_MEDICAL = re.compile(
    r"(?<!CHILD-)(?<!CHILD )(?<![A-Z])DENTAL|CHIRO|(?<![A-Z])ACU(?![A-Z])|ACUPUNCTURE|VISION|EYEMED|PHARMACY|\bRX\b",
    re.I,
)
# Blue Shield's own files. Its TOC also lists other Blue plans' networks (BlueCard, on
# bsca.mrf.bcbs.com) and a few UnitedHealthcare files: not its California contracts.
BSC_OWN_PREFIX = "https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/"
# Capitation files hold per-member-per-month amounts, not prices for a service.
CAPITATION = re.compile(r"cap-rates", re.I)
# Aetna's TOCs list file URLs without the host folder ("healthsparq.com//prd/..."), which
# the server rejects (HTTP 400). The folder is the one the TOC itself is served from.
AETNA_BROKEN_PREFIX = "https://mrf.healthsparq.com//prd/"
AETNA_PREFIX = "https://mrf.healthsparq.com/aetnacvs-egress.nophi.kyruushsq.com/prd/"
# A HIOS plan ID is 5 digits, a 2-letter state, then more: 40733CA011.
HIOS_STATE = re.compile(r"^\d{5}([A-Z]{2})")


def open_stream(url: str):
    """Open a URL for streaming."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(request, timeout=120)


class HashingReader:
    """File-like wrapper that hashes and counts the bytes read through it."""

    def __init__(self, raw) -> None:
        self.raw, self.sha256, self.n_bytes = raw, hashlib.sha256(), 0

    def read(self, size: int = -1) -> bytes:
        chunk = self.raw.read(size)
        self.sha256.update(chunk)
        self.n_bytes += len(chunk)
        return chunk


def reporting_structures(stream) -> Iterator[dict]:
    """Yield each reporting_structure entry of a gzipped TOC, one at a time."""
    yield from ijson.items(gzip.GzipFile(fileobj=stream), "reporting_structure.item")


def file_entries(structure: dict) -> Iterator[tuple[str, dict]]:
    """(file type, file) pairs of one reporting structure.

    The schema has in_network_files as a list and allowed_amount_file as one object.
    """
    for entry in structure.get("in_network_files") or []:
        yield "in-network", entry
    allowed = structure.get("allowed_amount_file")
    for entry in allowed if isinstance(allowed, list) else [allowed] if allowed else []:
        yield "allowed-amount", entry


def plan_state(plan: dict) -> str | None:
    """State in a HIOS plan ID, or None for other ID types."""
    if (plan.get("plan_id_type") or "").lower() != "hios":
        return None
    match = HIOS_STATE.match(plan.get("plan_id") or "")
    return match.group(1) if match else None


def summarize(toc: Toc, structures: Iterable[dict]) -> pd.DataFrame:
    """One row per file and type, with the plans that point to it."""
    files: dict[tuple[str, str], dict] = {}
    for structure in structures:
        plans = structure.get("reporting_plans") or []
        for file_type, entry in file_entries(structure):
            key = (entry.get("location"), file_type)
            row = files.setdefault(key, {
                "insurer": toc.insurer, "toc_source": toc.source, "toc_url": toc.url,
                "file_type": file_type, "file_url": entry.get("location"),
                "description": entry.get("description"), "plans": {},
            })
            for plan in plans:
                plan_key = (plan.get("plan_id_type"), plan.get("plan_id"), plan.get("plan_name"))
                row["plans"][plan_key] = plan
    rows = []
    for row in files.values():
        plans = list(row.pop("plans").values())
        names = sorted({p.get("plan_name") or "" for p in plans})
        rows.append(row | {
            "n_plans": len(plans),
            "plan_names": "; ".join(names[:SAMPLE_PLAN_NAMES]),
            "plan_market_types": "; ".join(sorted({p.get("plan_market_type") or "" for p in plans})),
            "plan_id_types": "; ".join(sorted({p.get("plan_id_type") or "" for p in plans})),
            "plan_states": "; ".join(sorted({s for p in plans if (s := plan_state(p))})),
            "file_name": (row["file_url"] or "").split("?", 1)[0].rsplit("/", 1)[-1],
            "file_host": urlsplit(row["file_url"] or "").netloc or None,
        })
    return pd.DataFrame(rows)


def is_relevant(row: pd.Series) -> bool:
    """In-network file for commercial medical plans that can cover California hospitals.

    Every Blue Shield of California plan is a California plan, but only files it hosts
    itself are its own contracts. Aetna's TOCs are national, so an Aetna file needs at least
    one plan with a California HIOS ID.
    """
    if row["file_type"] != "in-network" or CAPITATION.search(row["file_name"]):
        return False
    if NOT_MEDICAL.search(row["file_name"]) or NOT_MEDICAL.search(row["plan_names"]):
        return False
    if row["insurer"] == "Blue Shield of California":
        return row["file_url"].startswith(BSC_OWN_PREFIX)
    return "CA" in row["plan_states"].split("; ")


def resolve_url(url: str) -> str:
    """The URL that actually serves a file, fixing Aetna's missing host folder."""
    if url.startswith(AETNA_BROKEN_PREFIX):
        return AETNA_PREFIX + url.removeprefix(AETNA_BROKEN_PREFIX)
    return url


def head(url: str) -> dict:
    """Size and type of a file from a HEAD request; nothing is downloaded."""
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            headers, status = response.headers, response.status
    except urllib.error.HTTPError as error:
        return {"http_status": error.code, "size_bytes": None, "content_type": None,
                "content_encoding": None, "last_modified": None}
    size = headers.get("Content-Length")
    return {
        "http_status": status, "size_bytes": int(size) if size else None,
        "content_type": headers.get("Content-Type"),
        "content_encoding": headers.get("Content-Encoding"),
        "last_modified": headers.get("Last-Modified"),
    }


def is_gzipped(file_name: str, content_type: str | None, content_encoding: str | None) -> bool:
    """Whether the file is served gzipped, by name or headers. Missing headers are None."""
    text = lambda value: value.lower() if isinstance(value, str) else ""  # noqa: E731
    return (
        file_name.endswith(".gz")
        or text(content_encoding) == "gzip"
        or "gzip" in text(content_type)
    )


def head_all(urls: list[str], cache: Path = HEAD_CACHE) -> pd.DataFrame:
    """HEAD results for every URL, asking the server only for URLs not in the cache."""
    known = pd.read_parquet(cache) if cache.exists() else pd.DataFrame(columns=["resolved_url"])
    missing = sorted(set(urls) - set(known["resolved_url"]))
    print(f"HEAD requests: {len(missing)} new, {len(urls) - len(missing)} cached", flush=True)
    with ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
        new = pd.DataFrame([{"resolved_url": u} | h for u, h in zip(missing, pool.map(head, missing))])
    # Only answers from the server are cached; a network error raises before this line.
    results = pd.concat([known, new], ignore_index=True) if len(new) else known
    cache.parent.mkdir(parents=True, exist_ok=True)
    results.to_parquet(cache, index=False)
    return results[results["resolved_url"].isin(urls)]


def network_id(insurer: str, file_name: str) -> str | None:
    """Network or plan code in a file name: Blue Shield's leading number, Aetna's pl- code.

    Blue Shield repeats one network's file for every plan or employer that uses it.
    """
    pattern = r"^\d{4}-\d{2}-\d{2}_(\d+)-" if insurer == "Blue Shield of California" else r"_(pl-[0-9a-z]+-hr\d+)"
    match = re.search(pattern, file_name)
    return match.group(1) if match else None


def peek_network_name(url: str) -> str | None:
    """First network_name in a gzipped in-network file, from its first bytes only."""
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Range": f"bytes=0-{PEEK_BYTES - 1}"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        start = response.read()
    text = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(start).decode("utf-8", "replace")
    match = re.search(r'"network_name"\s*:\s*\[\s*"([^"]*)"', text)
    return match.group(1) if match else None


def network_names(first_urls: dict[str, str], cache: Path = NETWORK_CACHE) -> dict[str, str | None]:
    """network_name by network ID, reading one file per ID not already cached."""
    known = pd.read_parquet(cache) if cache.exists() else pd.DataFrame(columns=["network_id", "network_name"])
    missing = sorted(set(first_urls) - set(known["network_id"]))
    with ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
        names = list(pool.map(peek_network_name, [first_urls[i] for i in missing]))
    known = pd.concat([known, pd.DataFrame({"network_id": missing, "network_name": names})], ignore_index=True)
    known.to_parquet(cache, index=False)
    return dict(zip(known["network_id"], known["network_name"]))


def main() -> None:
    """Inventory every TOC, then size the relevant in-network files."""
    frames = []
    for toc in TOCS:
        with open_stream(toc.url) as response:
            reader = HashingReader(response)
            frame = summarize(toc, reporting_structures(reader))
        print(f"{toc.source}: {len(frame)} files, TOC {reader.n_bytes} bytes,"
              f" SHA-256 {reader.sha256.hexdigest()}", flush=True)
        frames.append(frame)
    inventory = pd.concat(frames, ignore_index=True)
    inventory["is_relevant"] = inventory.apply(is_relevant, axis=1)
    inventory["resolved_url"] = inventory["file_url"].map(resolve_url)
    urls = inventory.loc[inventory["is_relevant"], "resolved_url"].unique().tolist()
    inventory = inventory.merge(head_all(urls), on="resolved_url", how="left")
    inventory["network_id"] = [network_id(i, f) for i, f in zip(inventory["insurer"], inventory["file_name"])]
    relevant = inventory[inventory["is_relevant"] & inventory["network_id"].notna()]
    first_urls = relevant.groupby("network_id")["resolved_url"].first().to_dict()
    inventory["network_name"] = inventory["network_id"].map(network_names(first_urls))
    inventory["is_gzipped"] = [
        is_gzipped(n, t, e) if r else None
        for n, t, e, r in zip(inventory["file_name"], inventory["content_type"],
                              inventory["content_encoding"], inventory["is_relevant"])
    ]
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    inventory.to_parquet(OUT_FILE, index=False)
    kept = inventory[inventory["is_relevant"]]
    print(f"{OUT_FILE.name}: {len(inventory)} files, {len(kept)} relevant,"
          f" {kept['size_bytes'].sum() / 1e9:.1f} GB compressed")


if __name__ == "__main__":
    main()
