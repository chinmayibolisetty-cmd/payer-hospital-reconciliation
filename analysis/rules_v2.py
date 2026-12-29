"""Step 5 rules v2 candidates and an exploratory exclusion (docs/decision_log.md, 2026-12-29).

(A) Insurer amount identical across unrelated services: in one insurer extract, among
    pair-eligible rows, one NPI with one amount (to the cent) on >= 5 of the 12 codes.
(B) Hospital amount not stated as a price: a hospital row behind H whose methodology, rate basis
    or notes name a percentage, multiplier or per-unit basis; or whose payer line has amounts on
    >= 3 codes, all below 1/20 of the code's service_setting_median.

Outputs:
  analysis/RULES_V2_blue_shield.md          aggregate counts and the exploratory agreement (tracked)
  reports/private/rules_v2_by_system.md     by-system detail (untracked, names systems)

Candidates are counted on the dev half of the gold set only. Exploratory, not pre-registered.
Negotiated rates are amounts in insurer-hospital contracts, not what a patient pays.

Usage:
  python analysis/rules_v2.py
"""

from __future__ import annotations

import re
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

OUT = ROOT / "analysis" / "RULES_V2_blue_shield.md"
PRIVATE_OUT = ROOT / "reports" / "private" / "rules_v2_by_system.md"
GOLD = ROOT / "reports" / "private" / "gold_causes.csv"

MIN_IDENTICAL_CODES = 5  # A: one amount on 5 of the 12 codes cannot be a service-specific price
MIN_LINE_CODES = 3  # B(b): a pattern needs several codes, not one odd value
MEDIAN_FRACTION = 1 / 20  # B(b): every amount below 5% of the code's median looks like a non-price figure
NOT_PRICE_WORDS = re.compile(
    r"percent|%|of (?:billed )?charges|of billed|multiplier|per unit|per minute|per diem|\brvus?\b"
    r"|relative value|conversion factor", re.I)
TEXT_FIELDS = ["methodology", "rate_basis", "code_billing_note", "additional_generic_notes",
               "additional_payer_notes", "normalization_notes"]
LINE_KEYS = ["ccn", "price_list_id", "payer_name_raw", "plan_name"]


# ---------------------------------------------------------------- (A) identical amounts

def identical_amounts(rows: pd.DataFrame, key: list[str], amount: str, code: str = "code",
                      min_codes: int = MIN_IDENTICAL_CODES) -> pd.DataFrame:
    """Groups (key + amount) whose one amount appears on at least `min_codes` distinct codes."""
    frame = rows.assign(_amount=rows[amount].astype(float).round(2))
    codes = frame.groupby(key + ["_amount"], dropna=False)[code].nunique()
    return codes[codes >= min_codes].reset_index().rename(columns={"_amount": "amount", code: "codes"})


def insurer_flagged(insurer: pd.DataFrame) -> set[tuple[str, float]]:
    """(NPI, amount) pairs flagged by (A) in one extract's pair-eligible rows."""
    flagged = identical_amounts(insurer, ["npi"], "rate")
    return set(zip(flagged["npi"], flagged["amount"]))


def insurer_counts(name: str, insurer: pd.DataFrame) -> dict:
    """Aggregate (A) counts for one extract."""
    flagged = identical_amounts(insurer, ["npi"], "rate")
    keys = set(zip(flagged["npi"], flagged["amount"]))
    in_flag = [(n, round(float(r), 2)) in keys for n, r in zip(insurer["npi"], insurer["rate"])]
    npis = insurer["npi"].nunique()
    return {"extract": name, "eligible rows": len(insurer), "NPIs": npis,
            "NPIs flagged": flagged["npi"].nunique(),
            "share of NPIs": rb.pct(flagged["npi"].nunique() / npis) if npis else "–",
            "hospitals flagged": insurer.loc[in_flag, "ccn"].nunique(),
            "rows in flagged amounts": int(sum(in_flag))}


def insurer_extracts() -> list[tuple[str, Path, pd.Timestamp]]:
    """Every insurer extract present: Blue Shield networks and the other insurers' pooled files."""
    found = []
    for network in ("1344", "1341", "1009"):
        try:
            found.append((f"Blue Shield {network}", rc.extract_path(network), rc.TOC_DATE))
        except StopIteration:
            continue
    for path in sorted(rc.TIC_DIR.glob("*_primary.parquet")) + sorted(rc.TIC_DIR.glob("*_replication.parquet")):
        dates = pd.read_parquet(path, columns=["file_date"])["file_date"]
        found.append((path.stem, path, pd.Timestamp(dates.mode().iloc[0])))
    return found


# ---------------------------------------------------------------- hospital side

def hospital_comparable() -> pd.DataFrame:
    """All comparable-dollar, non-professional hospital rows with the fields (A) and (B) need."""
    con = hb.connect()
    frame = con.sql("""
        select ccn, code, price_list_id, price_row_id, payer_name, payer_name_raw, plan_name,
               negotiated_dollar, service_setting_median, methodology, rate_basis, code_billing_note,
               additional_generic_notes, additional_payer_notes, normalization_notes
        from hosp
        where is_comparable_dollar and coalesce(billing_class, 'unknown') <> 'professional'
    """).df()
    text = [hb.label_text(*r) for r in frame[["payer_name", "payer_name_raw", "plan_name"]].itertuples(index=False)]
    frame["is_blue_shield"] = [hb.is_blue_shield(t) for t in text]
    for key in ("payer_name_raw", "plan_name"):
        frame[key] = frame[key].fillna("")
    return frame


def hospital_identical_counts(frame: pd.DataFrame, label: str) -> dict:
    """Aggregate counts of the hospital analogue of (A): one amount on >= 5 codes in one payer line."""
    flagged = identical_amounts(frame, LINE_KEYS, "negotiated_dollar")
    lines = frame[LINE_KEYS].drop_duplicates()
    return {"hospital rows": label, "payer lines": len(lines),
            "lines flagged": len(flagged[LINE_KEYS].drop_duplicates()),
            "price lists flagged": flagged["price_list_id"].nunique(),
            "hospitals flagged": flagged["ccn"].nunique(),
            "hospitals with rows": frame["ccn"].nunique()}


def text_not_price(row: pd.Series) -> bool:
    """(B)(a): a text field names a percentage, multiplier or per-unit basis."""
    return any(isinstance(row.get(f), str) and NOT_PRICE_WORDS.search(row[f]) for f in TEXT_FIELDS)


def low_lines(frame: pd.DataFrame) -> set[tuple]:
    """(B)(b): payer lines with amounts on >= 3 codes, every one below 1/20 of the code's median."""
    work = frame[frame["service_setting_median"].notna()].assign(
        low=lambda d: d["negotiated_dollar"] < MEDIAN_FRACTION * d["service_setting_median"])
    grouped = work.groupby(LINE_KEYS).agg(codes=("code", "nunique"), all_low=("low", "all"))
    hit = grouped[(grouped["codes"] >= MIN_LINE_CODES) & grouped["all_low"]]
    return set(hit.index)


def line_outliers(frame: pd.DataFrame, fraction: float = MEDIAN_FRACTION,
                  min_codes: int = MIN_LINE_CODES) -> set[str]:
    """B v2b: price rows far from the code's statewide median, on lines where >= 3 codes are.

    Low: below `fraction` x median; high: above median / `fraction` (20x). Each side is judged
    on its own: a line needs 3 or more codes low (or high) before its low (or high) rows are flagged.
    """
    work = frame[frame["service_setting_median"].notna() & (frame["service_setting_median"] > 0)]
    flagged: set[str] = set()
    for side, test in (("low", work["negotiated_dollar"] < fraction * work["service_setting_median"]),
                       ("high", work["negotiated_dollar"] > work["service_setting_median"] / fraction)):
        hits = work[test]
        codes = hits.groupby(LINE_KEYS)["code"].transform("nunique")
        flagged |= set(hits.loc[codes >= min_codes, "price_row_id"])
    return flagged


# ---------------------------------------------------------------- pair flags

def pair_flags(cells: pd.DataFrame, hospital: pd.DataFrame, insurer: pd.DataFrame,
               full: pd.DataFrame) -> pd.DataFrame:
    """A and B for every scored pair, from the rows behind its chosen H and I."""
    a_keys = insurer_flagged(insurer)
    lines = low_lines(full)
    v2b = line_outliers(full)
    by_id = full.set_index("price_row_id")
    out = []
    for row in rb.scored(cells).itertuples(index=False):
        ins = insurer[(insurer["ccn"] == row.ccn) & (insurer["code"] == row.code)]
        ins = ins[ins["rate"].round(2) == round(row.i_rate, 2)]
        a = any((n, round(float(r), 2)) in a_keys for n, r in zip(ins["npi"], ins["rate"]))
        ids = [i for i in cb.rows_of_rate(hospital, row.ccn, row.code, row.h_rate)["price_row_id"] if i in by_id.index]
        behind = by_id.loc[ids].reset_index()
        b_text = bool(len(behind)) and any(text_not_price(r) for _, r in behind.iterrows())
        b_line = any(tuple(r[k] for k in LINE_KEYS) in lines for _, r in behind.iterrows())
        out.append({"ccn": row.ccn, "code": row.code, "category": row.category, "system_name": row.system_name,
                    "A": a, "B text": b_text, "B low line": b_line, "B": b_text or b_line,
                    "B v2b": any(i in v2b for i in ids)})
    flags = pd.DataFrame(out)
    flags["A or B"] = flags["A"] | flags["B"]
    flags["A or B v2b"] = flags["A"] | flags["B v2b"]
    return flags


def dev_counts(flags: pd.DataFrame, gold: pd.DataFrame) -> pd.DataFrame:
    """How often each candidate fires on the dev half of the gold set (test half not read)."""
    dev = gold.loc[gold["split"] == "dev", ["ccn", "code"]].astype(str)
    sub = flags.merge(dev, on=["ccn", "code"])
    return pd.DataFrame([{"candidate": c, "dev pairs": len(sub), "fires": int(sub[c].sum()),
                          "share": rb.pct(sub[c].mean())} for c in ["A", "B text", "B low line", "B", "A or B", "B v2b", "A or B v2b"]])


# ---------------------------------------------------------------- exploratory agreement

def without_cells(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set,
                  cells: set[tuple[str, str]]) -> tuple[pd.DataFrame, pd.DataFrame, set]:
    """Both sides without the given hospital x code cells."""
    def keep(frame: pd.DataFrame) -> pd.Series:
        return pd.Series([k not in cells for k in zip(frame["ccn"], frame["code"])], index=frame.index)
    return hospital[keep(hospital)], insurer[keep(insurer)], rate_type_only - cells


def main() -> None:
    """Counts across files, dev counts, exploratory agreement; aggregate and private reports."""
    hospital, insurer, rate_type_only = rb.load()
    cells = rb.cells_for(hospital, insurer, rate_type_only)
    full = hospital_comparable()
    flags = pair_flags(cells, hospital, insurer, full)

    extracts = []
    for name, path, toc in insurer_extracts():
        rows, _ = rc.insurer_rows(path=path, toc_date=toc)
        extracts.append(insurer_counts(name, rows))
    hosp_counts = [hospital_identical_counts(full, "all payers"),
                   hospital_identical_counts(full[full["is_blue_shield"]], "Blue Shield lines")]

    gold = pd.read_csv(GOLD, dtype=str)
    dev = dev_counts(flags, gold)

    excluded = set(zip(flags.loc[flags["A or B"], "ccn"], flags.loc[flags["A or B"], "code"]))
    h, i, rt = without_cells(hospital, insurer, rate_type_only, excluded)
    kept = rb.cells_for(h, i, rt)
    both = rb.scored(kept)
    agree = rb.stat_with_interval(both, rb.agreement, "system").loc["exact + close"]
    base = rb.baseline(h, i, rt)["exact_close"]
    full_agree = rb.agreement(rb.scored(cells))["exact + close"]

    out = ["# Blue Shield Step 5: rules v2 candidates and an exploratory exclusion (aggregates only)\n",
           "Exploratory, not pre-registered; defined in docs/decision_log.md (2026-12-29) before running. "
           "Generated by analysis/rules_v2.py. No hospital or system is named here; by-system detail is kept "
           "untracked until the notice period ends. A flagged amount is a data-format pattern, not a finding that "
           "either party is wrong.\n",
           "## (A) One insurer amount on 5 or more of the 12 codes at one NPI, by extract (pair-eligible rows)\n",
           rb.md_table(pd.DataFrame(extracts)) + "\n",
           "## Hospital analogue: one amount on 5 or more codes in one payer line of one price list\n",
           "Comparable-dollar, non-professional rows of the 200 hospitals' files.\n",
           rb.md_table(pd.DataFrame(hosp_counts)) + "\n",
           "## Candidates on the dev half of the gold set (71 mismatched pairs; the test half was not read)\n",
           "B v2b (your decision, 2026-12-29): amounts below 1/20 or above 20x the code's statewide median, "
           "flagged when 3 or more codes on the same payer line are on that side. B (v1 candidate, all amounts "
           "on the line low) is kept for comparison.\n",
           rb.md_table(dev) + "\n",
           "## Exploratory: primary agreement without pairs carrying either pattern\n",
           "Not the headline. Cells whose primary pair carries A or B are removed from both sides; the chance "
           "baseline is recomputed on what is left.\n",
           rb.md_table(pd.DataFrame([
               ("Primary pairs (headline)", f"{len(rb.scored(cells))}", rb.pct(full_agree), ""),
               ("Pairs carrying A or B, removed", f"{len(excluded)} (A {int(flags['A'].sum())}, "
                f"B {int(flags['B'].sum())})", "", ""),
               ("Pairs scored after removal", f"{len(both)} ({both['ccn'].nunique()} hospitals, "
                f"{both['system'].nunique()} systems)", rb.pct(agree["value"]),
                rb.interval(agree["low"], agree["high"])),
               ("Chance baseline (200 shuffles, after removal)", "", rb.pct(base.mean()),
                f"95% range {rb.interval(base.quantile(0.025), base.quantile(0.975))}"),
               ("Above chance", "", f"{100 * (agree['value'] - base.mean()):.1f} points", ""),
           ], columns=["measure", "n", "exact + close", "95% CI"])) + "\n"]
    OUT.write_text("\n".join(out))

    by_system = (flags.groupby("system_name")
                 .agg(pairs=("ccn", "size"), A=("A", "sum"), B=("B", "sum"), removed=("A or B", "sum"))
                 .reset_index().sort_values("pairs", ascending=False))
    PRIVATE_OUT.parent.mkdir(parents=True, exist_ok=True)
    PRIVATE_OUT.write_text("# Rules v2 candidates by system (private)\n\n" + rb.md_table(by_system) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
