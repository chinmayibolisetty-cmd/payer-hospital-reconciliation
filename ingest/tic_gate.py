"""Pre-registered institutional-rate gate for one extracted TiC file (counts only, no rate values).

Gate (docs/decision_log.md, 2026-12-21): proceed only if the file has institutional
rates for at least 50 of the 200 sample hospitals on at least 5 of our 12 codes.

Usage:
  python ingest/tic_gate.py data/interim/tic/<file>.parquet
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))
from tic_extract import KEPT_NPIS, SERVICE_CODES  # noqa: E402

GATE_MIN_HOSPITALS = 50  # pre-registered
GATE_MIN_CODES = 5  # pre-registered, out of the 12 in SERVICE_CODES
SAMPLE_SIZE = 200  # hospitals in the primary model sample (npi_validated covers exactly these)


def hospitals_passing(frame: pd.DataFrame, min_codes: int = GATE_MIN_CODES) -> pd.Index:
    """Hospitals (CCN) with institutional rows on at least `min_codes` of our codes."""
    institutional = frame[frame["billing_class"] == "institutional"]
    codes = institutional.groupby("ccn")["billing_code"].nunique()
    return codes[codes >= min_codes].index


def gate_passes(frame: pd.DataFrame) -> bool:
    """The pre-registered gate."""
    return len(hospitals_passing(frame)) >= GATE_MIN_HOSPITALS


def counts_report(frame: pd.DataFrame, sample_ccns: set[str]) -> str:
    """Counts the gate needs: billing class, institutional coverage, professional-only hospitals."""
    inst = frame[frame["billing_class"] == "institutional"]
    lines = [
        f"rows kept: {len(frame)}",
        "billing_class rows:\n" + frame["billing_class"].value_counts(dropna=False).to_string(),
        f"institutional: {inst['ccn'].nunique()} hospitals, {inst['billing_code'].nunique()} of {len(SERVICE_CODES)} codes",
        "institutional negotiated_type rows:\n" + inst["negotiated_type"].value_counts(dropna=False).to_string(),
        "institutional setting rows:\n" + inst["setting"].value_counts(dropna=False).to_string(),
    ]
    prof_only = set(frame["ccn"]) - set(inst["ccn"])
    # sample_ccns holds the hospitals with a kept NPI (199); the one without (Kaiser Vacaville) cannot appear.
    lines.append(f"hospitals in file: {frame['ccn'].nunique()} of {SAMPLE_SIZE}; "
                 f"professional rows only: {len(prof_only)}; not in file: {SAMPLE_SIZE - frame['ccn'].nunique()} "
                 f"(incl. {SAMPLE_SIZE - len(sample_ccns)} with no kept NPI)")
    table = inst.pivot_table(index="ccn", columns="billing_code", values="npi", aggfunc="size", fill_value=0)
    per_code = (table > 0).sum().rename("hospitals")
    lines.append("institutional hospitals per code:\n" + per_code.to_string())
    codes_per_hospital = (table > 0).sum(axis=1).value_counts().sort_index()
    lines.append("hospitals by number of codes with institutional rows:\n" + codes_per_hospital.to_string())
    passing = len(hospitals_passing(frame))
    verdict = "PASS" if passing >= GATE_MIN_HOSPITALS else "FAIL"
    lines.append(f"GATE: {passing} hospitals with institutional rows on >= {GATE_MIN_CODES} codes "
                 f"(needs >= {GATE_MIN_HOSPITALS} of {SAMPLE_SIZE}): {verdict}")
    return "\n\n".join(lines)


def main(path: str) -> None:
    """Print the counts report and save the hospital x code count table next to the extract."""
    frame = pd.read_parquet(path, columns=["ccn", "npi", "billing_code", "billing_class",
                                           "negotiated_type", "setting"])
    sample = set(pd.read_parquet(KEPT_NPIS, columns=["ccn"])["ccn"])
    print(counts_report(frame, sample))
    inst = frame[frame["billing_class"] == "institutional"]
    table = inst.pivot_table(index="ccn", columns="billing_code", values="npi", aggfunc="size", fill_value=0)
    out = Path(path).with_suffix(".institutional_counts.csv")
    table.to_csv(out)
    print(f"\nhospital x code row counts: {out}")


if __name__ == "__main__":
    main(sys.argv[1])
