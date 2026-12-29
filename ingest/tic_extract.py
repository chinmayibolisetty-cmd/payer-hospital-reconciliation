"""Stream one gzipped Transparency in Coverage in-network file and keep only our hospitals and codes.

Nothing is written to disk except the output Parquet and a small JSON log, so a
1-2 GB file (20-40 GB of JSON) can be processed on a laptop or in Colab.

The file is read twice from its URL (or path):
  pass 1  provider_references -> the provider group IDs that contain one of our
          kept hospital NPIs, and which hospital (CCN) each NPI belongs to.
          The pass stops as soon as the provider_references array ends.
  pass 2  in_network items -> only our service codes, only rates that point to a
          kept provider group, flattened to one row per price and hospital NPI.

Usage:
  python ingest/tic_extract.py --url URL --insurer "Blue Shield of California"
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import shutil
import time
import urllib.request
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlsplit

import ijson
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
KEPT_NPIS = ROOT / "data" / "interim" / "npi_validated.parquet"
OUT_DIR = ROOT / "data" / "interim" / "tic"
USER_AGENT = "tic-extract/1.0"
READ_CHUNK = 1 << 20  # 1 MiB reads keep Python overhead per byte small

# Our 12 service codes: the 10 services in the hospital project's quality model plus
# the two delivery DRGs (788, 807). Left out: CPT 59400, 59510 and 99204, which the
# hospital project marks "may include professional fees", so they cannot be compared
# with a hospital's institutional (facility) rate.
SERVICE_CODES: dict[tuple[str, str], str] = {
    ("CPT", "70553"): "MRI brain, with and without contrast",
    ("CPT", "73721"): "MRI lower-limb joint (knee), no contrast",
    ("CPT", "74177"): "CT abdomen and pelvis, with contrast",
    ("CPT", "77067"): "Screening mammogram",
    ("CPT", "80053"): "Comprehensive metabolic panel",
    ("CPT", "85025"): "Complete blood count with differential",
    ("CPT", "45378"): "Diagnostic colonoscopy",
    ("CPT", "66984"): "Cataract removal with lens",
    ("CPT", "29881"): "Knee arthroscopy, meniscectomy",
    ("MS-DRG", "470"): "Major joint replacement of lower extremity, without MCC",
    ("MS-DRG", "788"): "Cesarean section without sterilization, without CC/MCC",
    ("MS-DRG", "807"): "Vaginal delivery without sterilization or D&C, without CC/MCC",
}
# CPT codes are HCPCS level I, so files may label them either way.
CODE_TYPE_ALIASES = {"CPT": "CPT", "HCPCS": "CPT", "MS-DRG": "MS-DRG"}
DRG_TYPES = {"MS-DRG"}

OUTPUT_COLUMNS = [
    "insurer", "network_id", "source_file", "file_date", "ccn", "npi", "tin", "tin_type",
    "provider_group_id", "billing_code", "billing_code_raw", "code_type",
    "negotiation_arrangement", "negotiated_type", "negotiated_rate", "billing_class",
    "setting", "service_code", "billing_code_modifier", "expiration_date",
]


@dataclass(frozen=True)
class Provider:
    """One of our hospital NPIs inside a provider group."""

    ccn: str
    npi: str
    tin: str | None
    tin_type: str | None


@dataclass
class Log:
    """Counts of what was seen and kept, saved next to the output."""

    backend: str = ""
    provider_groups_seen: int = 0
    provider_groups_kept: int = 0
    provider_references_remote: int = 0
    in_network_items_seen: int = 0
    in_network_items_kept: int = 0
    negotiated_rates_seen_in_kept_items: int = 0
    negotiated_rates_kept: int = 0
    rows_kept: int = 0
    inline_provider_groups: int = 0
    our_codes_other_type: Counter = field(default_factory=Counter)
    compressed_bytes: int = 0
    json_bytes_pass2: int = 0
    seconds_pass1: float = 0.0
    utf8_repaired: bool = False
    seconds_pass2: float = 0.0


MIN_FREE_BYTES = 1_000_000_000  # pause below 1 GB free: the laptop has little disk (CLAUDE.md)
DISK_CHECK_BYTES = 256 * 2**20  # check free space every 256 MB streamed
DISK_POLL_SECONDS = 60


def wait_for_disk(path: Path = ROOT, min_free: int = MIN_FREE_BYTES, poll: float = DISK_POLL_SECONDS,
                  sleep: Any = time.sleep, usage: Any = shutil.disk_usage) -> int:
    """Block while free disk space is below `min_free`; returns the seconds waited.

    Nothing here writes downloads to disk, but outputs, logs and other programs still use space,
    so a run pauses instead of filling the disk. A paused stream that the server drops is
    resumed by ResumingRaw.
    """
    waited = 0
    while usage(path).free < min_free:
        if waited == 0:
            print(f"disk guard: free space below {min_free / 1e9:.1f} GB, pausing", flush=True)
        sleep(poll)
        waited += poll
    if waited:
        print(f"disk guard: resumed after {waited:.0f} s", flush=True)
    return int(waited)


class CountingReader(io.RawIOBase):
    """Read-through wrapper that counts bytes (for throughput) and checks free disk as it goes."""

    def __init__(self, raw: IO[bytes]) -> None:
        self.raw = raw
        self.count = 0
        self.next_disk_check = DISK_CHECK_BYTES

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self.raw.read(len(buffer))
        buffer[: len(data)] = data
        self.count += len(data)
        if self.count >= self.next_disk_check:
            wait_for_disk()
            self.next_disk_check = self.count + DISK_CHECK_BYTES
        return len(data)


def c_backend() -> Any:
    """ijson's C backend; the pure-Python one is roughly 10x slower, so refuse to run without it."""
    return ijson.get_backend("yajl2_c")


MAX_RESUMES = 20


def open_url(url: str, start: int) -> IO[bytes]:
    """GET a URL from byte `start`; a resumed request must come back as 206 Partial Content."""
    headers = {"User-Agent": USER_AGENT} | ({"Range": f"bytes={start}-"} if start else {})
    response = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120)
    if start and getattr(response, "status", 206) != 206:
        response.close()
        raise ConnectionError(f"server ignored the Range request at byte {start}")
    return response


class ResumingRaw(io.RawIOBase):
    """A URL read as a stream that reopens it from the next byte after a dropped connection.

    Nothing is written to disk; downstream decompression and parsing never notice a resume.
    """

    def __init__(self, url: str, opener=open_url, max_resumes: int = MAX_RESUMES) -> None:
        self.url, self.opener, self.max_resumes = url, opener, max_resumes
        self.position, self.resumes = 0, 0
        self.response = opener(url, 0)

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        while True:
            try:
                chunk = self.response.read(len(buffer))
                break
            except (TimeoutError, ConnectionError, OSError) as error:
                if self.resumes >= self.max_resumes:
                    raise
                self.resumes += 1
                print(f"  {self.url.rsplit('/', 1)[-1][:60]}: connection lost at byte {self.position} "
                      f"({type(error).__name__}); resume {self.resumes}", flush=True)
                time.sleep(min(60, 5 * self.resumes))
                self.response = self.opener(self.url, self.position)
        buffer[:len(chunk)] = chunk
        self.position += len(chunk)
        return len(chunk)

    def close(self) -> None:
        self.response.close()
        super().close()


def open_raw(source: str) -> IO[bytes]:
    """Open a URL (resumable, no local copy) or a local path as a byte stream."""
    if re.match(r"https?://", source):
        return ResumingRaw(source)
    return open(source, "rb")


ZIP_LOCAL_HEADER = b"PK\x03\x04"


class ZipMemberReader(io.RawIOBase):
    """First member of a zip archive, inflated while it streams (Kaiser publishes one JSON per zip).

    Reads the local file header at the start, so no seek to the central directory is needed;
    a deflate stream ends by itself, so a data descriptor after it does no harm.
    """

    def __init__(self, raw: IO[bytes]) -> None:
        header = raw.read(30)
        if header[:4] != ZIP_LOCAL_HEADER:
            raise ValueError("not a zip local file header")
        method = int.from_bytes(header[8:10], "little")
        if method not in (0, 8):
            raise ValueError(f"zip compression method {method} is not supported")
        raw.read(int.from_bytes(header[26:28], "little") + int.from_bytes(header[28:30], "little"))
        self.raw, self.inflate = raw, (zlib.decompressobj(-zlib.MAX_WBITS) if method == 8 else None)
        self.stored_left = int.from_bytes(header[18:22], "little") if method == 0 else 0
        self.pending = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        while not self.pending:
            if self.inflate is None:
                if self.stored_left <= 0:
                    return 0
                chunk = self.raw.read(min(READ_CHUNK, self.stored_left))
                self.stored_left -= len(chunk)
                self.pending = chunk
                if not chunk:
                    return 0
                continue
            if self.inflate.eof:
                return 0
            chunk = self.raw.read(READ_CHUNK)
            if not chunk:
                return 0
            self.pending = self.inflate.decompress(chunk)
        size = min(len(buffer), len(self.pending))
        buffer[:size], self.pending = self.pending[:size], self.pending[size:]
        return size


CONTROL_TO_SPACE = bytes(32 if b < 32 else b for b in range(256))


class Utf8Repair(io.RawIOBase):
    """Byte stream with invalid UTF-8 replaced by U+FFFD and raw control bytes by spaces.

    Used only after a file fails to parse for either problem (Kaiser's files carry Latin-1 bytes
    and raw tab characters inside provider names). Control bytes (0x00-0x1F) are legal in JSON only
    as whitespace between tokens, where a space means the same, and never occur inside a multibyte
    UTF-8 sequence, so the JSON keeps its structure; only text inside names changes.
    """

    def __init__(self, raw: IO[bytes]) -> None:
        import codecs

        self.raw, self.decoder, self.pending = raw, codecs.getincrementaldecoder("utf-8")("replace"), b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        while not self.pending:
            chunk = self.raw.read(READ_CHUNK)
            self.pending = self.decoder.decode(chunk, final=not chunk).encode("utf-8").translate(CONTROL_TO_SPACE)
            if not chunk:
                break
        size = min(len(buffer), len(self.pending))
        buffer[:size], self.pending = self.pending[:size], self.pending[size:]
        return size


def invalid_utf8(error: Exception) -> bool:
    """True for a parser error caused by invalid UTF-8 bytes or a raw control byte inside a string."""
    text = str(error)
    return ("invalid bytes in UTF8" in text or "invalid character inside string" in text
            or isinstance(error, UnicodeDecodeError))


def open_json(source: str, repair_utf8: bool = False) -> tuple[IO[bytes], CountingReader, CountingReader]:
    """JSON byte stream from a gzipped, zipped (one member) or plain source, detected from its first bytes.

    Returns the stream plus counters for compressed and unpacked bytes. repair_utf8 replaces
    invalid UTF-8 bytes (see Utf8Repair).
    """
    compressed = CountingReader(open_raw(source))
    buffered = io.BufferedReader(compressed, READ_CHUNK)
    start = buffered.peek(4)[:4]
    stream: IO[bytes]
    if start[:2] == b"\x1f\x8b":
        stream = gzip.GzipFile(fileobj=buffered)
    elif start == ZIP_LOCAL_HEADER:
        stream = io.BufferedReader(ZipMemberReader(buffered), READ_CHUNK)
    else:
        stream = buffered
    if repair_utf8:
        stream = io.BufferedReader(Utf8Repair(stream), READ_CHUNK)
    unpacked = CountingReader(stream)
    return io.BufferedReader(unpacked, READ_CHUNK), compressed, unpacked


def load_kept_npis(path: Path = KEPT_NPIS) -> dict[str, str]:
    """Kept hospital NPIs -> CCN. Each kept NPI belongs to one hospital (shared NPIs were assigned)."""
    frame = pd.read_parquet(path, columns=["ccn", "npi", "keep_flag"])
    kept = frame[frame["keep_flag"]]
    if kept["npi"].duplicated().any():
        raise ValueError("a kept NPI maps to more than one hospital")
    return dict(zip(kept["npi"].astype(str), kept["ccn"].astype(str)))


def normalize_code(code_type: str, code: Any) -> tuple[str, str] | None:
    """(our code type, code) if this billing code is one of ours, else None.

    DRGs are compared without leading zeros ("0470" and "470" are the same MS-DRG).
    """
    our_type = CODE_TYPE_ALIASES.get(str(code_type).upper())
    if our_type is None:
        return None
    value = str(code).strip()
    if our_type in DRG_TYPES:
        value = value.lstrip("0") or "0"
    key = (our_type, value)
    return key if key in SERVICE_CODES else None


def group_providers(groups: Iterable[dict], kept: dict[str, str]) -> list[Provider]:
    """Our hospital NPIs in a list of provider_groups ({npi: [...], tin: {type, value}})."""
    found = []
    for group in groups or []:
        tin = group.get("tin") or {}
        for npi in group.get("npi") or []:
            npi = str(npi)
            if npi in kept:
                found.append(Provider(kept[npi], npi, tin.get("value"), tin.get("type")))
    return found


def until_top_level_array_ends(events: Iterator[tuple], key: str) -> Iterator[tuple]:
    """Pass parse events through and stop when the top-level array `key` closes.

    This lets pass 1 skip the (much larger) in_network section.
    """
    inside = False
    for prefix, event, value in events:
        yield prefix, event, value
        if prefix == key and event == "start_array":
            inside = True
        elif inside and prefix == key and event == "end_array":
            return


def read_provider_references(stream: IO[bytes], kept: dict[str, str], log: Log,
                             backend: Any) -> dict[Any, list[Provider]]:
    """Pass 1: provider_group_id -> our hospital NPIs in that group."""
    events = until_top_level_array_ends(backend.parse(stream), "provider_references")
    groups: dict[Any, list[Provider]] = {}
    for reference in backend.items(events, "provider_references.item", use_float=True):
        log.provider_groups_seen += 1
        if "location" in reference and "provider_groups" not in reference:
            # A remote reference file; not fetched here, but counted so it is not missed.
            log.provider_references_remote += 1
            continue
        providers = group_providers(reference.get("provider_groups"), kept)
        if providers:
            groups[reference["provider_group_id"]] = providers
    log.provider_groups_kept = len(groups)
    return groups


def file_metadata(source: str) -> dict[str, str | None]:
    """Source file name, its posting date and network ID, from the file name."""
    name = Path(urlsplit(source).path).name
    date = re.match(r"(\d{4}-\d{2}-\d{2})_", name)
    # Blue Shield: leading network number; Aetna: the pl- plan code.
    network = re.match(r"\d{4}-\d{2}-\d{2}_(\d+)-", name) or re.search(r"_(pl-[0-9a-z]+-hr\d+)", name)
    return {
        "source_file": name,
        "file_date": date.group(1) if date else None,
        "network_id": network.group(1) if network else None,
    }


def price_rows(item: dict, code: tuple[str, str], groups: dict[Any, list[Provider]],
               kept: dict[str, str], log: Log) -> Iterator[dict]:
    """Flat rows for one in_network item: one per negotiated price and hospital NPI."""
    for rate in item.get("negotiated_rates") or []:
        log.negotiated_rates_seen_in_kept_items += 1
        providers = [p for ref in rate.get("provider_references") or [] for p in groups.get(ref, [])]
        group_ids = [ref for ref in rate.get("provider_references") or [] for _ in groups.get(ref, [])]
        if rate.get("provider_groups"):  # v1-style inline groups, if any file still uses them
            log.inline_provider_groups += 1
            inline = group_providers(rate["provider_groups"], kept)
            providers += inline
            group_ids += [None] * len(inline)
        if not providers:
            continue
        log.negotiated_rates_kept += 1
        for price in rate.get("negotiated_prices") or []:
            for provider, group_id in zip(providers, group_ids):
                yield {
                    "ccn": provider.ccn,
                    "npi": provider.npi,
                    "tin": provider.tin,
                    "tin_type": provider.tin_type,
                    "provider_group_id": None if group_id is None else str(group_id),
                    "billing_code": code[1],
                    "billing_code_raw": str(item.get("billing_code")),
                    "code_type": code[0],
                    "negotiation_arrangement": item.get("negotiation_arrangement"),
                    "negotiated_type": price.get("negotiated_type"),
                    "negotiated_rate": price.get("negotiated_rate"),
                    "billing_class": price.get("billing_class"),
                    "setting": price.get("setting"),
                    "service_code": ",".join(sorted(map(str, price.get("service_code") or []))) or None,
                    "billing_code_modifier": ",".join(map(str, price.get("billing_code_modifier") or [])) or None,
                    "expiration_date": price.get("expiration_date"),
                }


def read_in_network(stream: IO[bytes], groups: dict[Any, list[Provider]], kept: dict[str, str],
                    log: Log, backend: Any) -> Iterator[dict]:
    """Pass 2: rows for our codes and hospitals from the in_network array."""
    for item in backend.items(stream, "in_network.item", use_float=True):
        log.in_network_items_seen += 1
        code = normalize_code(item.get("billing_code_type", ""), item.get("billing_code", ""))
        if code is None:
            bare = str(item.get("billing_code", "")).strip().lstrip("0")
            if any(bare == c.lstrip("0") for _, c in SERVICE_CODES):
                log.our_codes_other_type[f"{item.get('billing_code_type')}:{item.get('billing_code')}"] += 1
            continue
        log.in_network_items_kept += 1
        yield from price_rows(item, code, groups, kept, log)


def extract(source: str, insurer: str, kept: dict[str, str],
            network_id: str | None = None) -> tuple[pd.DataFrame, Log]:
    """Run both passes over one file and return the kept rows and the log.

    A file that fails for invalid UTF-8 is read again with those bytes replaced.
    """
    try:
        return extract_once(source, insurer, kept, network_id, repair_utf8=False)
    except Exception as error:
        if not invalid_utf8(error):
            raise
        frame, log = extract_once(source, insurer, kept, network_id, repair_utf8=True)
        log.utf8_repaired = True
        return frame, log


def extract_once(source: str, insurer: str, kept: dict[str, str], network_id: str | None,
                 repair_utf8: bool) -> tuple[pd.DataFrame, Log]:
    """Both passes over one file, optionally repairing invalid UTF-8."""
    backend = c_backend()
    log = Log(backend=backend.backend)
    meta = file_metadata(source)
    meta["network_id"] = network_id or meta["network_id"]

    start = time.monotonic()
    stream, compressed, _ = open_json(source, repair_utf8)
    with stream:
        groups = read_provider_references(stream, kept, log, backend)
    log.seconds_pass1 = time.monotonic() - start

    start = time.monotonic()
    stream, compressed, unpacked = open_json(source, repair_utf8)
    with stream:
        rows = list(read_in_network(stream, groups, kept, log, backend))
    log.seconds_pass2 = time.monotonic() - start
    log.compressed_bytes = compressed.count
    log.json_bytes_pass2 = unpacked.count

    frame = pd.DataFrame(rows)
    for column, value in [("insurer", insurer), *meta.items()]:
        frame[column] = value
    frame = frame.reindex(columns=OUTPUT_COLUMNS)
    log.rows_kept = len(frame)
    return frame, log


def log_dict(log: Log) -> dict:
    """The log as plain JSON-ready values."""
    out = dict(vars(log))
    out["our_codes_other_type"] = dict(log.our_codes_other_type)
    seconds = log.seconds_pass2 or float("nan")
    out["json_mb_per_second_pass2"] = round(log.json_bytes_pass2 / 1e6 / seconds, 1)
    return out


def main(argv: list[str] | None = None) -> pd.DataFrame:
    """Command-line entry point: extract one file to data/interim/tic/<file>.parquet."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True, help="URL or local path of the in-network file")
    parser.add_argument("--insurer", required=True)
    parser.add_argument("--network-id", help="defaults to the ID in the file name")
    parser.add_argument("--kept-npis", type=Path, default=KEPT_NPIS)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)

    kept = load_kept_npis(args.kept_npis)
    frame, log = extract(args.url, args.insurer, kept, args.network_id)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"\.json(\.gz)?$", "", file_metadata(args.url)["source_file"])
    out = args.out_dir / f"{stem}.parquet"
    frame.to_parquet(out, index=False)
    summary = log_dict(log)
    (args.out_dir / f"{stem}.log.json").write_text(json.dumps(summary, indent=2))
    print(f"ijson backend: {log.backend}", flush=True)
    print(json.dumps(summary, indent=2))
    print(f"wrote {out} ({len(frame)} rows)")
    return frame


if __name__ == "__main__":
    main()
