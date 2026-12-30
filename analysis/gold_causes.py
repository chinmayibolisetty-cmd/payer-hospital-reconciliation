"""Gold set for Step 5: every Blue Shield mismatched primary pair, with both sides' full fields.

One row per mismatched pair (different or very different) of the primary match. It carries
both rates and H/I, the rules-v1 cause, every field of the hospital rows whose rate equals H
and of the 1344 rows whose rate equals I, Blue Shield's 1341 (HMO) rates for the same cell, and
empty true_cause / note columns for hand labels. Pairs are split 50/50 into dev and test,
stratified by hospital system with a fixed seed, so cause rules can be tuned on dev and judged
once on test (guide Step 5).

Negotiated rates here are amounts in contracts between insurer and hospital, not what a
patient pays.

Usage:
  python analysis/gold_causes.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "ingest"))
import causes_blue_shield as cb  # noqa: E402
import hospital_bsc as hb  # noqa: E402
import reconcile as rc  # noqa: E402
import results_blue_shield as rb  # noqa: E402

PRIVATE = ROOT / "reports" / "private"  # untracked: names hospitals with mismatch details
OUT = PRIVATE / "gold_causes.csv"
SPLIT_SEED = 20261229  # fixed before the split was drawn (docs/decision_log.md, 2026-12-29)

HOSPITAL_FIELDS = ["payer_name", "payer_name_raw", "plan_name", "line_of_business", "methodology", "rate_basis",
                   "setting", "billing_class", "description", "all_codes", "code_billing_note",
                   "additional_generic_notes", "additional_payer_notes", "normalization_notes",
                   "mrf_effective_date", "crawl_date", "estimated_amount", "gross_charge", "discounted_cash",
                   "min_negotiated", "max_negotiated", "negotiated_percentage", "negotiated_algorithm",
                   "billing_class_unknown", "is_over_50x_median", "is_under_50th_median", "is_duplicate",
                   "price_list_id", "price_row_id"]
INSURER_FIELDS = ["npi", "tin", "tin_type", "negotiation_arrangement", "negotiated_type", "billing_class",
                  "setting", "service_code", "billing_code_modifier", "expiration_date", "billing_code_raw",
                  "source_file", "file_date"]


def join_values(values: pd.Series) -> str:
    """Distinct non-empty values of one field across the matching rows, in order, joined by ' | '."""
    seen = []
    for value in values:
        text = "" if value is None or (isinstance(value, float) and np.isnan(value)) else str(value)
        if text and text not in seen:
            seen.append(text)
    return " | ".join(seen)


def side_fields(rows: pd.DataFrame, fields: list[str], prefix: str) -> dict:
    """One field per column for the rows behind a chosen rate, prefixed h_ or i_."""
    out = {f"{prefix}rows": len(rows)}
    for field in fields:
        out[f"{prefix}{field}"] = join_values(rows[field]) if field in rows else ""
    return out


def split_by_system(systems: pd.Series, seed: int = SPLIT_SEED) -> pd.Series:
    """dev/test labels, half of each system's pairs in each; odd leftovers alternate across systems.

    Stratifying by system keeps one large system from landing mostly in one half.
    """
    rng = np.random.default_rng(seed)
    labels = pd.Series("", index=systems.index)
    next_extra = "dev"
    for system in sorted(systems.unique()):
        index = rng.permutation(systems.index[systems == system].to_numpy())
        half = len(index) // 2
        labels[index[:half]] = "dev"
        labels[index[half:2 * half]] = "test"
        if len(index) % 2:
            labels[index[-1]] = next_extra
            next_extra = "test" if next_extra == "dev" else "dev"
    return labels


def rates_1341(cell: pd.DataFrame) -> str:
    """Blue Shield 1341 (HMO) dollar rates for a cell, distinct and sorted."""
    return " | ".join(f"{r:.2f}" for r in sorted(cell["rate"].round(2).unique()))


def full_hospital_rows(price_row_ids: list[str]) -> pd.DataFrame:
    """Every column of the hospital view for the given price rows."""
    con = hb.connect()
    ids = pd.DataFrame({"price_row_id": price_row_ids})
    con.register("gold_ids", ids)
    return con.sql("select h.* from hosp h join gold_ids using (price_row_id)").df()


def build() -> pd.DataFrame:
    """The gold table."""
    hospital, insurer, rate_type_only = rb.load()
    cells = rb.cells_for(hospital, insurer, rate_type_only)
    classified = cb.classify_mismatches(cells, hospital, cb.insurer_cell_facts())
    chosen = cells.set_index(["ccn", "code"])[["h_rate", "i_rate"]]
    hr1341, _ = rc.insurer_rows("1341")
    names = rc.hospital_table().set_index("ccn")["hospital_name"]
    behind = []
    for row in classified.itertuples(index=False):
        h, i = chosen.loc[(row.ccn, row.code)]
        behind.append(cb.rows_of_rate(hospital, row.ccn, row.code, h)["price_row_id"].tolist())
    full = full_hospital_rows([p for ids in behind for p in ids]).set_index("price_row_id")
    records = []
    for row, ids in zip(classified.itertuples(index=False), behind):
        h, i = chosen.loc[(row.ccn, row.code)]
        ins = insurer[(insurer["ccn"] == row.ccn) & (insurer["code"] == row.code)]
        ins = ins[ins["rate"].round(2) == round(i, 2)]
        cell1341 = hr1341[(hr1341["ccn"] == row.ccn) & (hr1341["code"] == row.code)]
        records.append({
            "ccn": row.ccn, "hospital_name": names.get(row.ccn, ""), "system_name": row.system_name,
            "code": row.code, "service_group": row.service_group, "category": row.category,
            "h_rate": round(h, 2), "i_rate": round(i, 2), "ratio_h_over_i": round(h / i, 4),
            "rules_v1_cause": row.cause,
            **side_fields(full.loc[ids].reset_index(), HOSPITAL_FIELDS, "h_"),
            **side_fields(ins, INSURER_FIELDS, "i_"),
            "i_1341_rates": rates_1341(cell1341),
            "i_1341_has_i_rate": bool((cell1341["rate"].round(2) == round(i, 2)).any()),
        })
    gold = pd.DataFrame(records)
    # The dev/test assignment is fixed by the saved file's split column (logged 2026-12-30); it is drawn
    # only when no gold file exists yet.
    gold["split"] = saved_split(gold, OUT) if OUT.exists() else split_by_system(gold["system_name"])
    gold["true_cause"] = ""
    gold["note"] = ""
    return gold.sort_values(["split", "system_name", "ccn", "code"]).reset_index(drop=True)


def saved_split(gold: pd.DataFrame, path: Path) -> pd.Series:
    """The split of each (ccn, code) as recorded in the saved gold file; every pair must be found."""
    saved = pd.read_csv(path, dtype=str, keep_default_na=False).set_index(["ccn", "code"])["split"]
    keys = list(zip(gold["ccn"].astype(str), gold["code"].astype(str)))
    missing = [k for k in keys if k not in saved.index]
    if missing:
        raise ValueError(f"{len(missing)} pairs are not in the saved gold file; the split cannot be taken from it")
    return pd.Series([saved[k] for k in keys], index=gold.index)


def main() -> None:
    """Write the gold file once; never overwrite it (it holds the fixed split and the hand labels)."""
    if OUT.exists():
        sys.exit(f"{OUT.relative_to(ROOT)} exists: it fixes the dev/test split and holds the hand labels, "
                 "so it is not overwritten. Move it aside to rebuild.")
    gold = build()
    gold.to_csv(OUT, index=False)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(gold)} pairs")
    print(pd.crosstab(gold["system_name"], gold["split"], margins=True).to_string())


if __name__ == "__main__":
    main()
