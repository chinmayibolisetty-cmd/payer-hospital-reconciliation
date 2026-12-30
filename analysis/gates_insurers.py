"""Inclusion gate per insurer (analysis/PLAN.md section 4A), counts only.

Condition 1: the chosen product's networks have institutional dollar rates for at least 30 of
the 200 hospitals on at least 5 of the 12 codes. Condition 2: the primary match has at least
50 pairs present on both sides. Both are evaluated on the primary match only.

Insurer side: the pooled primary extract (data/interim/tic/<insurer>_primary.parquet) under
the same row rules as Blue Shield (reconcile.insurer_rows: institutional, setting by code type,
no 26/TC, not expired, NPI exclusions), dated by the insurer's own file date.
Hospital side: the insurer's commercial rows of its chosen product under the Blue Shield
primary rules (comparable dollar, not professional, setting, campus rule, file within 12
months of the insurer's file date). Health Net's file is combined, so all its commercial rows
count (rule 4). Kaiser rows at Kaiser-owned hospitals are out on both sides.

No rate value is compared, printed or written: a pair is counted when both sides have a cell.

Usage:
  python analysis/gates_insurers.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "ingest"))
import reconcile as rc  # noqa: E402
import hospital_bsc as hb  # noqa: E402
import hospital_insurers as hi  # noqa: E402

OUT = ROOT / "analysis" / "GATES_insurers.md"
MIN_HOSPITALS = 30  # PLAN.md 4A condition 1
MIN_CODES = 5  # PLAN.md 4A condition 1, of the 12 codes
MIN_PAIRS = 50  # PLAN.md 4A condition 2

# Chosen product per insurer: PLAN.md 4A rule 2 table (tagged), not recomputed here.
INSURERS: dict[str, tuple[str, str]] = {
    "uhc": ("UnitedHealthcare", "HMO"),
    "anthem": ("Anthem Blue Cross (Elevance)", "HMO"),
    "aetna": ("Aetna (CVS Health)", "HMO"),
    "cigna": ("Cigna", "PPO"),
    "healthnet": ("Health Net (Centene)", "combined"),
    "kaiser": (hi.KAISER, "HMO"),
}


def primary_path(insurer: str) -> Path:
    """The insurer's pooled primary extract."""
    return rc.TIC_DIR / f"{insurer}_primary.parquet"


def primary_incomplete(insurer: str) -> int:
    """Selected primary parts whose extraction failed, from the run report (0 if none or no report)."""
    report = rc.ROOT / "data" / "interim" / "tic_screen" / insurer / "run_report.json"
    if not report.exists():
        return 0
    import json
    return int(json.loads(report.read_text()).get("parts_not_extracted", {}).get("primary", 0))


def file_date(path: Path) -> pd.Timestamp:
    """The insurer's file date: the most common posting date among its extracted rows."""
    dates = pd.read_parquet(path, columns=["file_date"])["file_date"]
    return pd.Timestamp(dates.mode().iloc[0])


def kaiser_ccns() -> set[str]:
    """Kaiser-owned sample hospitals."""
    table = rc.hospital_table()
    return set(table.loc[table["is_kaiser"].fillna(False).astype(bool), "ccn"])


def hospital_side(parent: str, product: str, toc_date: pd.Timestamp,
                  window_months: float = rc.WINDOW_MONTHS) -> pd.DataFrame:
    """Hospital rows of one insurer's primary match (keys only, no rate column)."""
    con = hb.connect()
    frame = con.sql("""
        select ccn, code, payer_name, payer_name_raw, plan_name, line_of_business, billing_class,
               setting, mrf_effective_date, is_comparable_dollar
        from hosp
    """).df()
    text = [hb.label_text(*r) for r in frame[["payer_name", "payer_name_raw", "plan_name"]].itertuples(index=False)]
    frame["parent"] = [hi.parent_of(t) for t in text]
    frame["segment"] = [hi.segment_of(t, lob) for t, lob in zip(text, frame["line_of_business"])]
    frame["product"] = [hi.product_of(t, p) for t, p in zip(text, frame["parent"])]
    return primary_hospital_rows(frame, parent, product, toc_date, window_months, kaiser_ccns())


def primary_hospital_rows(frame: pd.DataFrame, parent: str, product: str, toc_date: pd.Timestamp,
                          window_months: float, kaiser: set[str]) -> pd.DataFrame:
    """Rows passing the primary hospital rules for one insurer and product.

    product "combined" (Health Net, rule 4) keeps every commercial product.
    """
    gap = (pd.to_datetime(frame["mrf_effective_date"]) - toc_date).dt.days.abs() / rc.DAYS_PER_MONTH
    keep = ((frame["parent"] == parent) & (frame["segment"] == "commercial")
            & frame["is_comparable_dollar"].astype(bool) & (frame["billing_class"] != "professional")
            & (gap <= window_months))
    if product != "combined":
        keep &= frame["product"] == product
    if parent == hi.KAISER:
        keep &= ~frame["ccn"].isin(kaiser)
    keep &= np.array([rc.setting_allowed(c, s) for c, s in zip(frame["code"], frame["setting"])], dtype=bool)
    keep &= np.array([not rc.campus_dropped(c, p) for c, p in zip(frame["ccn"], frame["plan_name"])], dtype=bool)
    return frame[keep]


NOTES = {"healthnet": "no usable institutional rates for these hospitals in its California file"}
FLAGGED_BOTH = "billing class \"both\" counted as institutional, flagged"


def gate_counts(insurer_dollar: pd.DataFrame, rate_type_only: set[tuple[str, str]],
                hospital: pd.DataFrame) -> dict:
    """Counts for both gate conditions from insurer dollar rows and hospital rows (keys only)."""
    insurer_cells = set(zip(insurer_dollar["ccn"], insurer_dollar["code"]))
    hospital_cells = set(zip(hospital["ccn"], hospital["code"]))
    codes = insurer_dollar.groupby("ccn")["code"].nunique()
    passing = int((codes >= MIN_CODES).sum())
    pairs = insurer_cells & hospital_cells
    return {
        "insurer hospitals": int(insurer_dollar["ccn"].nunique()),
        "insurer cells": len(insurer_cells),
        "both rows": int(insurer_dollar.get("billing_class_both", pd.Series(dtype=bool)).sum()),
        "hospitals with >= 5 codes": passing,
        "condition 1": passing >= MIN_HOSPITALS,
        "hospital-side hospitals": int(hospital["ccn"].nunique()),
        "hospital-side cells": len(hospital_cells),
        "primary pairs": len(pairs),
        "pair hospitals": len({c for c, _ in pairs}),
        "condition 2": len(pairs) >= MIN_PAIRS,
        "rate-type-only cells": len(rate_type_only),
        "gate": passing >= MIN_HOSPITALS and len(pairs) >= MIN_PAIRS,
    }


def insurer_side(insurer: str) -> tuple[pd.DataFrame, set, pd.Timestamp]:
    """Insurer dollar rows and rate-type-only cells under the primary rules (billing class
    "both" eligible and flagged, as reconcile.insurer_rows does), Kaiser hospitals left out."""
    path = primary_path(insurer)
    toc = file_date(path)
    dollar, rate_type_only = rc.insurer_rows(path=path, toc_date=toc)
    kaiser = kaiser_ccns()
    dollar = dollar[~dollar["ccn"].isin(kaiser)]
    rate_type_only = {(c, k) for c, k in rate_type_only if c not in kaiser}
    return dollar, rate_type_only, toc


def billing_classes(insurer: str) -> dict:
    """Row counts by billing class in the insurer's primary extract."""
    return pd.read_parquet(primary_path(insurer), columns=["billing_class"])["billing_class"].value_counts().to_dict()


def row_text(insurer: str, parent: str, product: str, counts: dict, toc: pd.Timestamp, classes: dict) -> dict:
    """One table row for the report."""
    yes = lambda ok: "pass" if ok else "fail"  # noqa: E731
    return {"insurer": parent, "product": product, "file date": toc.date().isoformat(),
            "billing class rows": "; ".join(f"{k} {v}" for k, v in classes.items()),
            "hospitals with insurer dollar rates": counts["insurer hospitals"]
            if not counts["both rows"] else f"{counts['insurer hospitals']} ({FLAGGED_BOTH})",
            "with >= 5 codes (needs 30)": f"{counts['hospitals with >= 5 codes']} ({yes(counts['condition 1'])})",
            "hospital-side cells": counts["hospital-side cells"],
            "primary pairs (needs 50)": f"{counts['primary pairs']} ({yes(counts['condition 2'])})",
            "pair hospitals": counts["pair hospitals"],
            "rate-type-only cells": counts["rate-type-only cells"],
            "gate": yes(counts["gate"]) + (f"; {NOTES[insurer]}" if insurer in NOTES else "")}


def main(insurers: list[str] | None = None) -> pd.DataFrame:
    """Gate per insurer; writes analysis/GATES_insurers.md."""
    rows = []
    for insurer in insurers or list(INSURERS):
        parent, product = INSURERS[insurer]
        if not primary_path(insurer).exists():
            rows.append({"insurer": parent, "product": product, "gate": "no extract yet"})
            continue
        incomplete = primary_incomplete(insurer)
        if incomplete:
            rows.append({"insurer": parent, "product": product,
                         "gate": f"not evaluated: {incomplete} primary parts not extracted yet"})
            continue
        dollar, rate_type_only, toc = insurer_side(insurer)
        hospital = hospital_side(parent, product, toc)
        rows.append(row_text(insurer, parent, product, gate_counts(dollar, rate_type_only, hospital), toc,
                             billing_classes(insurer)))
    table = pd.DataFrame(rows)
    out = ["# Inclusion gate per insurer (counts only)\n",
           "Generated by analysis/gates_insurers.py under analysis/PLAN.md section 4A (tag preregistration-v1). "
           "No rate is compared: a primary pair is a hospital x code cell present on both sides. "
           "Agreement has not been computed for these insurers.\n",
           "Gate: condition 1, institutional dollar rates for at least 30 of the 200 hospitals on at least 5 of "
           "the 12 codes; condition 2, at least 50 primary pairs. An insurer that fails is reported from S2 only, "
           "labeled \"secondary, not primary\".\n",
           rc_md(table)]
    out.append("\nBilling class \"both\" (professional and institutional) is eligible as institutional and flagged "
               "(post-tag decision 2026-12-29, docs/decision_log.md); Kaiser labels every rate \"both\". "
               "The gate result does not change with or without it.\n")
    OUT.write_text("\n".join(out) + "\n")
    print(table.to_string(index=False))
    return table


def rc_md(frame: pd.DataFrame) -> str:
    """Markdown table."""
    head = "| " + " | ".join(map(str, frame.columns)) + " |"
    rule = "|" + "---|" * len(frame.columns)
    body = ["| " + " | ".join("" if pd.isna(v) else str(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join([head, rule, *body])


if __name__ == "__main__":
    main(sys.argv[1:] or None)
