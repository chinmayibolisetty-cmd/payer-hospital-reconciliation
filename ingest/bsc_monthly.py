"""Blue Shield 1344 files from earlier 2026 months, for timing step 2 (docs/decision_log.md, 2026-12-29).

For each month: stream Blue Shield's table of contents and keep the month only if it lists a
1344 in-network file (name starting with the month's date and "_1344-"); then stream that file
with the same extractor (ingest/tic_extract.py) and keep only the filtered Parquet. Nothing
else is written: no TOC or rate file is saved.

Usage:
  python ingest/bsc_monthly.py [2026-05-01 ...]   # default: 2026-01-01 .. 2026-11-01
"""

from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import IO, Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))
import tic_extract as te  # noqa: E402

HOST = "https://mrf.healthsparq.com/bsca-egress.nophi.kyruushsq.com/prd/mrf/BSCA_I/BSCA"
OUT_DIR = ROOT / "data" / "interim" / "tic" / "bsc_1344_monthly"
MONTHS = [f"2026-{m:02d}-01" for m in range(1, 12)]
WORKERS = 1  # one month at a time (my decision 2026-12-29: resource safety)


def toc_url(date: str) -> str:
    """Blue Shield's table-of-contents URL for a posting date."""
    return f"{HOST}/{date}/tableOfContents/{date}_Blue-Shield-of-California_index.json.gz"


def is_1344(location: str, date: str) -> bool:
    """True for the month's 1344 in-network file."""
    name = location.rsplit("/", 1)[-1]
    return bool(re.match(rf"{re.escape(date)}_1344-", name))


def find_1344(stream: IO[bytes], date: str, backend: Any) -> str | None:
    """First 1344 in-network file location listed in a TOC stream, or None."""
    prefix = "reporting_structure.item.in_network_files.item.location"
    for item_prefix, event, value in backend.parse(stream):
        if item_prefix == prefix and event == "string" and is_1344(value, date):
            return value
    return None


def one_month(date: str) -> dict:
    """TOC check, then extraction, for one month; skips a month already extracted."""
    out = OUT_DIR / f"{date}_1344.parquet"
    record: dict[str, Any] = {"date": date, "toc_url": toc_url(date)}
    try:
        te.wait_for_disk()
        stream, _, _ = te.open_json(toc_url(date))
        location = find_1344(stream, date, te.c_backend())
        stream.close()
        record["listed_1344"] = location
        if location is None:
            return record | {"status": "TOC does not list 1344"}
        if out.exists():
            return record | {"status": "already extracted", "rows": len(pd.read_parquet(out, columns=["ccn"]))}
        frame, log = te.extract(location, "Blue Shield of California", te.load_kept_npis())
        frame["source_url"] = location
        frame.to_parquet(out, index=False)
        (OUT_DIR / f"{date}_1344.log.json").write_text(json.dumps(te.log_dict(log), indent=2))
        return record | {"status": "extracted", "rows": len(frame)}
    except Exception as error:  # reported, never skipped silently
        return record | {"status": f"error: {type(error).__name__}: {error}"[:300]}


def main(months: list[str]) -> None:
    """Run the months in parallel and write a small JSON report."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(WORKERS) as pool:
        results = []
        for result in pool.map(one_month, months):
            print(json.dumps(result), flush=True)
            results.append(result)
    (OUT_DIR / "report.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:] or MONTHS)
