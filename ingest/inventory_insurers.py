"""Inventory of in-network files for more insurers (no rate files are downloaded).

Streams each insurer's table of contents (TOC) with ijson at the event level, so even
Anthem's national TOC (about 12 GB compressed) is never held in memory or written to disk,
and hashes the bytes as they pass. Keeps one row per in-network file, flags files that
could cover California commercial products, sizes them with HEAD requests and reads the
first 64 KB of one file per network for its network name.

TOC URLs were found through AccessMRF's source API (www.accessmrf.com/api/sources/...,
month 2026-12-01). Cigna's own links are signed and expire, so its TOC is read from
AccessMRF's mirror; the file URLs inside still point to Cigna's host.

Output: data/interim/tic_inventory_insurers/<insurer key>.parquet, one file per TOC group
Usage:
  python ingest/inventory_insurers.py <insurer key> [...]   # stream and size: uhc healthnet cigna anthem kaiser
  python ingest/inventory_insurers.py report               # summary of all saved inventories
"""

from __future__ import annotations

import gzip
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import urllib.request
import zlib
from urllib.parse import quote

import ijson
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))
from inventory_tic import (CAPITATION, HIOS_STATE, NOT_MEDICAL, PARALLEL_REQUESTS, PEEK_BYTES,  # noqa: E402
                           USER_AGENT, HashingReader, head_all)

OUT_DIR = ROOT / "data" / "interim" / "tic_inventory_insurers"
NETWORK_CACHE = ROOT / "data" / "cache" / "tic_network_names_insurers.parquet"
EXISTING_INVENTORY = ROOT / "data" / "interim" / "tic_inventory.parquet"  # Blue Shield and Aetna
SAMPLE_PLAN_NAMES = 5
UHC = "https://transparency-in-coverage.uhc.com/api/v1/uhc/blobs/download/2026-12-01/2026-12-01_"


@dataclass(frozen=True)
class Toc:
    """One table of contents: insurer key, label, URL and whether it is gzipped."""

    key: str
    label: str
    url: str


TOCS: tuple[Toc, ...] = (
    Toc("anthem", "Anthem Inc (national)",
        "https://antm-pt-prod-dataz-nogbd-nophi-us-east1.s3.amazonaws.com/anthem/2026-12-01_anthem_index.json.gz"),
    Toc("uhc", "UnitedHealthcare of California", UHC + "UnitedHealthcare-of-California_index.json"),
    Toc("uhc", "UHC of California", UHC + "UHC-of-California_index.json"),
    Toc("uhc", "UnitedHealthcare Benefits Plan of California", UHC + "UnitedHealthcare-Benefits-Plan-of-California_index.json"),
    Toc("uhc", "UnitedHealthcare Benefits Plan of CA", UHC + "UnitedHealthcare-Benefits-Plan-of-CA_index.json"),
    Toc("cigna", "Cigna Health and Life Insurance Company (AccessMRF mirror)",
        "https://data.accessmrf.com/toc-mirrors/cigna/2026-12-01/2026-12-01_cigna-health-life-insurance-company_index.json.gz"
        "?accessmrf_filename=2026-12-01_cigna-health-life-insurance-company_index.json.gz"),
    # Kaiser's California TOCs (found through AccessMRF's source list, month 2026-12-01): per region,
    # Kaiser Foundation Health Plan (KFHP, the HMO), Kaiser Permanente Insurance Company (KPIC, PPO)
    # and self-funded plans (SF, issuer KPIC). Plain JSON; the rate files are single-member zips.
    *(Toc("kaiser", f"Kaiser {entity} {region.upper()}",
          f"https://healthy.kaiserpermanente.org/pricing/innetwork/{region}/2026-12-01_{entity}-{region.upper()}_index.json")
      for region in ("nc", "sc") for entity in ("KFHP", "KPIC", "SF")),
    Toc("healthnet", "Health Net (Centene)",
        "https://www.centene.com/content/dam/centene/Centene%20Corporate/json/DOCUMENT/2026-12-03_healthnet_index.json"),
)

# Product words in file or network names. Behavioral health, dental, vision etc. are out.
BEHAVIORAL = re.compile(r"behavior|behav-health|\bbh\b|mental", re.I)
GOVERNMENT = re.compile(r"medicare|medicaid|medi-?cal|\bmcal\b|dsnp|\bmapd?\b|wellcare|tricare", re.I)
INDIVIDUAL = re.compile(r"ambetter|exchange|individual|\bifp\b|covered.?ca", re.I)
CALIFORNIA = re.compile(r"(?<![a-z])(ca|california|southern-ca|northern-ca)(?![a-z])", re.I)
# Cigna's national networks (Open Access Plus, PPO, LocalPlus) can include California hospitals.
CIGNA_NATIONAL = re.compile(r"national-(oap|ppo)|open-access|localplus|pathwell", re.I)


def ascii_url(url: str) -> str:
    """URL with any non-ASCII character percent-encoded; already-encoded parts are kept."""
    return quote(url, safe=":/?&=%#+,;@~!$'()*[]")


def peek_network_name(url: str) -> str | None:
    """First network_name in an in-network file, from its first 64 KB (gzipped or plain JSON)."""
    request = urllib.request.Request(ascii_url(url), headers={"User-Agent": USER_AGENT,
                                                               "Range": f"bytes=0-{PEEK_BYTES - 1}"})
    with urllib.request.urlopen(request, timeout=60) as response:
        start = response.read(PEEK_BYTES)
    if start[:2] == b"\x1f\x8b":
        start = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(start)
    elif start[:4] == b"PK\x03\x04":  # zip: skip the local header, inflate the raw deflate data
        skip = 30 + int.from_bytes(start[26:28], "little") + int.from_bytes(start[28:30], "little")
        start = zlib.decompressobj(-zlib.MAX_WBITS).decompress(start[skip:])
    match = re.search(r'"network_name"\s*:\s*\[\s*"([^"]*)"', start.decode("utf-8", "replace"))
    return match.group(1) if match else None


MAX_RESUMES = 8


class ResumingReader:
    """File-like reader of a URL that reopens it with a Range request after a dropped connection.

    Reading continues at the next byte, so the decompressor and parser downstream never
    notice, and the bytes seen (and hashed) are the same as in one uninterrupted read.
    """

    def __init__(self, url: str, max_resumes: int = MAX_RESUMES, opener=None) -> None:
        self.url, self.max_resumes, self.resumes, self.position = url, max_resumes, 0, 0
        self.opener = opener or self._open
        self.response = self.opener(url, 0)

    @staticmethod
    def _open(url: str, start: int):
        headers = {"User-Agent": USER_AGENT} | ({"Range": f"bytes={start}-"} if start else {})
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120)

    def read(self, size: int = -1) -> bytes:
        while True:
            try:
                chunk = self.response.read(size)
                self.position += len(chunk)
                return chunk
            except (TimeoutError, ConnectionError, OSError) as error:
                if self.resumes >= self.max_resumes:
                    raise
                self.resumes += 1
                print(f"  connection lost at byte {self.position} ({type(error).__name__}); "
                      f"resume {self.resumes} of {self.max_resumes}", flush=True)
                time.sleep(5 * self.resumes)
                self.response = self.opener(self.url, self.position)

    def close(self) -> None:
        self.response.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def toc_stream(url: str):
    """Open a TOC for streaming; returns the resuming response, the hashing reader and a JSON byte reader."""
    response = ResumingReader(url)
    reader = HashingReader(response)
    gz = url.split("?", 1)[0].endswith(".gz")
    return response, reader, (gzip.GzipFile(fileobj=reader) if gz else reader)


def summarize_events(events, progress_every: int = 0) -> dict[str, dict]:
    """One summary per in-network file location, from ijson parse events.

    Plans are counted, not kept: per file, the number of plan entries, those with a
    California HIOS ID, the market types and a few plan names.
    """
    files: dict[str, dict] = {}
    plans: list[dict] = []
    locations: list[tuple[str, str | None]] = []
    plan: dict = {}
    entry: dict = {}
    n_structures = 0
    base = "reporting_structure.item"
    for prefix, event, value in events:
        if prefix == base and event == "start_map":
            plans, locations = [], []
        elif prefix == f"{base}.reporting_plans.item" and event == "start_map":
            plan = {}
        elif prefix.startswith(f"{base}.reporting_plans.item.") and event in ("string", "number"):
            plan[prefix.rsplit(".", 1)[1]] = str(value)
        elif prefix == f"{base}.reporting_plans.item" and event == "end_map":
            plans.append(plan)
        elif prefix == f"{base}.in_network_files.item" and event == "start_map":
            entry = {}
        elif prefix.startswith(f"{base}.in_network_files.item.") and event == "string":
            entry[prefix.rsplit(".", 1)[1]] = value
        elif prefix == f"{base}.in_network_files.item" and event == "end_map":
            locations.append((entry.get("location", ""), entry.get("description")))
        elif prefix == base and event == "end_map":
            n_structures += 1
            if progress_every and n_structures % progress_every == 0:
                print(f"  {n_structures} reporting structures, {len(files)} files", flush=True)
            add_structure(files, plans, locations)
    return files


def add_structure(files: dict[str, dict], plans: list[dict], locations: list[tuple[str, str | None]]) -> None:
    """Add one reporting structure's plans to the summary of each of its in-network files."""
    n_ca = sum(1 for p in plans if (p.get("plan_id_type") or "").lower() == "hios"
               and (m := HIOS_STATE.match(p.get("plan_id") or "")) and m.group(1) == "CA")
    markets = {p.get("plan_market_type") or "" for p in plans}
    names = [p.get("plan_name") or "" for p in plans[:SAMPLE_PLAN_NAMES]]
    for location, description in locations:
        row = files.setdefault(location, {"description": description, "plan_entries": 0, "ca_plan_entries": 0,
                                          "markets": set(), "plan_names": []})
        row["plan_entries"] += len(plans)
        row["ca_plan_entries"] += n_ca
        row["markets"] |= markets
        if len(row["plan_names"]) < SAMPLE_PLAN_NAMES:
            row["plan_names"] += names[: SAMPLE_PLAN_NAMES - len(row["plan_names"])]


def file_name(url: str) -> str:
    """Last path part of a URL, without the query string."""
    return url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]


def scope(key: str, name: str, ca_plans: int, plan_names: str) -> str:
    """Why a file is or is not a candidate for California commercial products.

    Returns 'candidate: ...' or 'out: ...'. Rules are per insurer because each names
    its files differently (documented next to each branch).
    """
    text = f"{name} {plan_names}"
    if CAPITATION.search(name) or re.search(r"-cap_|_cap_|capitation", name, re.I):
        return "out: capitation"
    if NOT_MEDICAL.search(name) or BEHAVIORAL.search(name):
        return "out: not medical / behavioral health"
    if GOVERNMENT.search(name):
        return "out: government program"
    if INDIVIDUAL.search(name):
        return "out: individual market"
    if key == "anthem":
        # Anthem's own California networks are the S3 files named CA_<network code>.
        # Files on the anthem<state>.mrf.bcbs.com hosts follow the BlueCard plan-code
        # pattern (2026-12_<plan>_<code>) found on every Anthem state: other Blue plans.
        if name.startswith("CA_"):
            return "candidate: Anthem California network"
        if re.match(r"^\d{4}-\d{2}_\d{3}_", name):
            return "out: BlueCard (other Blue plan) file"
        return "candidate: California plans point to it" if ca_plans else "out: no California plan"
    if key == "uhc":
        # Every UHC TOC read here is a California entity; product code is in the file name.
        return "candidate: California entity"
    if key == "cigna":
        # Cigna names state networks <company>_<state>-<network> (az-localflex-...).
        state = re.search(r"company_([a-z]{2})-", name)
        if state and state.group(1) != "ca":
            return "out: other state's network"
        if CALIFORNIA.search(name):
            return "candidate: California network"
        if CIGNA_NATIONAL.search(name):
            return "candidate: national network (may include California)"
        return "out: other state's network"
    if key == "kaiser":
        # Only the six California TOCs are read; every file in them is a California region file.
        return "candidate: Kaiser California region"
    if key == "healthnet":
        return "candidate: California" if CALIFORNIA.search(text) or ca_plans else "out: other state"
    return "out: unknown insurer"


def network_label(file_name: str, network_name: str | None) -> str:
    """Network name from the file when present, else the network part of the file name.

    UHC names files <date>_<entity>_Insurer_<network>_<part>_in-network-rates; network_name
    is optional in the schema and UHC and Health Net leave it out of the file start.
    """
    if isinstance(network_name, str) and network_name and not network_name.startswith("(not read"):
        return network_name
    stem = re.sub(r"(_in-network(-rates)?)?\.json(\.gz)?$", "", file_name)
    match = re.search(r"_insurer_(.+)$", stem, re.I)
    label = match.group(1) if match else re.sub(r"^\d{4}-\d{2}-\d{2}_", "", stem)
    return re.sub(r"_[A-Z0-9]{1,3}$", "", label)  # trailing part code: _P3, _S1, _C2, _8


def product_of(name: str, network: str | None) -> str:
    """Product named in a file or network name: HMO, EPO, POS, PPO, OAP or unclear."""
    text = f"{name} {network or ''}".upper()
    found = [p for p, pat in (("HMO", r"HMO"), ("EPO", r"EPO|EP1|EXCLUSIVE"), ("POS", r"POS|PS1"),
                              ("OAP", r"\bOAP\b|-OAP|OPEN.ACCESS"), ("PPO", r"(?<!E)PPO|PP1|PRUDENT"))
             if re.search(pat, text)]
    return found[0] if len(found) == 1 else ("unclear: " + "/".join(found) if found else "unclear")


def inventory(key: str) -> pd.DataFrame:
    """Stream every TOC of one insurer and return its file table (no sizes yet)."""
    frames = []
    for toc in (t for t in TOCS if t.key == key):
        start = time.time()
        response, reader, stream = toc_stream(toc.url)
        with response:
            files = summarize_events(ijson.parse(stream), progress_every=2000 if key == "anthem" else 0)
        print(f"{toc.label}: {len(files)} in-network files; TOC {reader.n_bytes} bytes, SHA-256 "
              f"{reader.sha256.hexdigest()}; {time.time() - start:.0f} s", flush=True)
        rows = [{"insurer": key, "toc_label": toc.label, "toc_url": toc.url, "toc_bytes": reader.n_bytes,
                 "toc_sha256": reader.sha256.hexdigest(), "file_url": url, "file_name": file_name(url),
                 "description": f["description"], "plan_entries": f["plan_entries"],
                 "ca_plan_entries": f["ca_plan_entries"], "markets": "; ".join(sorted(f["markets"])),
                 "plan_names": "; ".join(f["plan_names"])} for url, f in files.items()]
        frames.append(pd.DataFrame(rows))
    frame = pd.concat(frames, ignore_index=True)
    frame["scope"] = [scope(key, n, c, p) for n, c, p in zip(frame["file_name"], frame["ca_plan_entries"], frame["plan_names"])]
    return frame


def network_names(urls: list[str], cache: Path = NETWORK_CACHE) -> dict[str, str | None]:
    """First network_name per file URL, peeking at files not already cached."""
    from concurrent.futures import ThreadPoolExecutor

    known = pd.read_parquet(cache) if cache.exists() else pd.DataFrame(columns=["file_url", "network_name"])
    # Earlier failed peeks are retried.
    known = known[~known["network_name"].fillna("").str.startswith("(not read")]
    missing = sorted(set(urls) - set(known["file_url"]))

    def safe(url: str) -> str | None:
        try:
            return peek_network_name(url)
        except Exception as error:  # a file that refuses a range request keeps no name
            return f"(not read: {type(error).__name__})"

    with ThreadPoolExecutor(PARALLEL_REQUESTS) as pool:
        names = list(pool.map(safe, missing))
    known = pd.concat([known, pd.DataFrame({"file_url": missing, "network_name": names})], ignore_index=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    known.to_parquet(cache, index=False)
    return dict(zip(known["file_url"], known["network_name"]))


def size_and_name(frame: pd.DataFrame) -> pd.DataFrame:
    """Add HEAD sizes and network names for candidate files (one peek per distinct size+name stem)."""
    candidates = frame[frame["scope"].str.startswith("candidate")]
    frame["request_url"] = frame["file_url"].map(ascii_url)
    heads = head_all(frame.loc[candidates.index, "request_url"].unique().tolist()).rename(columns={"resolved_url": "request_url"})
    frame = frame.merge(heads[["request_url", "http_status", "size_bytes", "last_modified"]], on="request_url", how="left")
    # One peek per file stem without part numbers, so a 40-part network is read once.
    stem = frame["file_name"].str.replace(r"(_\d+_of_\d+|_part\d+|_P\d+|_S\d+|_C\d+)", "", regex=True)
    frame["stem"] = stem
    first = frame[frame["scope"].str.startswith("candidate")].groupby("stem")["file_url"].first()
    names = network_names(first.tolist())
    frame["network_name"] = frame["stem"].map({s: names.get(u) for s, u in first.items()})
    frame["network_label"] = [network_label(f, n) for f, n in zip(frame["file_name"], frame["network_name"])]
    frame["product"] = [product_of(n, w) for n, w in zip(frame["file_name"], frame["network_label"])]
    return frame


DUPLICATE_SIZE_TOLERANCE = 1e-6  # relative size gap; entity names inside a file shift its size by a few bytes


def possible_duplicates(frame: pd.DataFrame) -> pd.DataFrame:
    """Candidate files with the same network label and sizes within 1 part per million.

    Only a flag: duplicates are confirmed by hashing the extracted rows, as for 1344/1341.
    """
    cand = frame[frame["scope"].str.startswith("candidate") & frame["size_bytes"].notna()]
    rows = []
    for (insurer, label), group in cand.groupby(["insurer", "network_label"]):
        sizes = group["size_bytes"].sort_values()
        if len(sizes) > 1 and (sizes.max() - sizes.min()) / sizes.max() <= DUPLICATE_SIZE_TOLERANCE:
            rows.append({"insurer": insurer, "network_label": label, "count": len(sizes), "size_gb": sizes.max() / 1e9})
    return pd.DataFrame(rows, columns=["insurer", "network_label", "count", "size_gb"])


def report() -> None:
    """Per insurer: candidate files, total GB, largest file, network names; plus Aetna from the existing inventory."""
    for path in sorted(p for p in OUT_DIR.glob("*.parquet") if not p.stem.endswith("_streamed")):
        frame = pd.read_parquet(path)
        print(f"\n===== {path.stem}: TOCs " + "; ".join(
            f"{r.toc_label} ({r.toc_bytes} bytes, SHA-256 {r.toc_sha256[:12]}...)"
            for r in frame.drop_duplicates("toc_url").itertuples()))
        print(frame["scope"].value_counts().to_string())
        cand = frame[frame["scope"].str.startswith("candidate")]
        if cand.empty:
            continue
        top = cand.loc[cand["size_bytes"].idxmax()] if cand["size_bytes"].notna().any() else None
        print(f"candidates: {len(cand)} files, {cand['size_bytes'].sum() / 1e9:.1f} GB compressed; "
              f"HTTP not 200: {int((cand['http_status'] != 200).sum())}")
        if top is not None:
            print(f"largest: {top['file_name']} ({top['size_bytes'] / 1e9:.2f} GB), network {top['network_label']}")
        nets = (cand.groupby(["product", "network_label"], dropna=False)
                .agg(files=("file_url", "size"), gb=("size_bytes", lambda s: round(s.sum() / 1e9, 1)),
                     ca_plans=("ca_plan_entries", "sum"))
                .sort_values("gb", ascending=False))
        print(nets.head(40).to_string())
        dups = possible_duplicates(frame)
        print(f"possible duplicates (same network label, size within 1 ppm): {int(dups['count'].sum()) if len(dups) else 0} "
              f"files in {len(dups)} groups" + ("\n" + dups.to_string(index=False) if len(dups) else ""))
    if EXISTING_INVENTORY.exists():
        aetna = pd.read_parquet(EXISTING_INVENTORY)
        aetna = aetna[(aetna["insurer"] == "Aetna") & aetna["is_relevant"]]
        print(f"\n===== aetna (existing inventory, TOCs 2026-12-05): {len(aetna)} candidate files, "
              f"{aetna['size_bytes'].sum() / 1e9:.1f} GB; largest {aetna['size_bytes'].max() / 1e9:.2f} GB")
        print(aetna.groupby("network_name", dropna=False).agg(files=("file_url", "size"),
              gb=("size_bytes", lambda s: round(s.sum() / 1e9, 1))).sort_values("gb", ascending=False).head(15).to_string())


def main(args: list[str]) -> None:
    """Stream and size the named insurers, or print the report."""
    if args == ["report"]:
        report()
        return
    for key in args:
        streamed = OUT_DIR / f"{key}_streamed.parquet"
        if streamed.exists():
            raw = pd.read_parquet(streamed)
        else:
            raw = inventory(key)
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            raw.to_parquet(streamed, index=False)
        # Scope rules are re-applied on every run, so a rule change needs no new stream.
        raw["scope"] = [scope(key, n, c, pn) for n, c, pn in zip(raw["file_name"], raw["ca_plan_entries"], raw["plan_names"])]
        frame = size_and_name(raw)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        frame.drop(columns=["stem"]).to_parquet(OUT_DIR / f"{key}.parquet", index=False)
        print(f"saved {key}.parquet: {len(frame)} files, {int(frame['scope'].str.startswith('candidate').sum())} candidates")


if __name__ == "__main__":
    main(sys.argv[1:])
