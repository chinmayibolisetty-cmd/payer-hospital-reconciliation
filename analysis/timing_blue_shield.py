"""Timing step 2 for Blue Shield (docs/decision_log.md, 2026-12-29; exploratory, not pre-registered).

Re-pairs each of the 254 primary pairs with the 1344 file whose month is closest to the
hospital file's date, and compares agreement with the December pairing on the same pairs.

Conditions, as logged before any file was read:
  * a month is used only if its TOC lists a 1344 file (ingest/bsc_monthly.py);
  * the hospital date of a pair is its cell's hospital file date (median of the cell's distinct
    file dates when it has several); the closest available month wins, ties to the earlier;
  * primary comparison: months May-Dec 2026; Jan-Apr (regenerated 2026-05-14) only in a separate
    analysis allowing Jan-Dec;
  * a pair whose date-matched file has no dollar rate for its cell is dropped from both pairings;
  * closest-pair rule and the same insurer row rules, with that month's date for expiry;
  * exact + close for both pairings, the difference with a paired system bootstrap (2,000 reps,
    seed 20261221), and category moves; overall here, the largest system only in reports/private/.

Usage:
  python analysis/timing_blue_shield.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import reconcile as rc  # noqa: E402
import rules_v2 as r2  # noqa: E402
import results_blue_shield as rb  # noqa: E402

MONTHLY = rc.TIC_DIR / "bsc_1344_monthly"
OUT = ROOT / "analysis" / "TIMING_blue_shield.md"
PRIVATE_OUT = ROOT / "reports" / "private" / "timing_blue_shield_largest_system.md"
ONSET_OUT = ROOT / "reports" / "private" / "timing_identical_onset.md"

DECEMBER = pd.Timestamp("2026-12-01")
PRIMARY_FROM = pd.Timestamp("2026-05-01")  # Jan-Apr files were regenerated on 2026-05-14
AGREE = {"exact", "close"}


def available_months() -> list[pd.Timestamp]:
    """Months whose TOC listed 1344 and whose file was extracted, plus December."""
    report = json.loads((MONTHLY / "report.json").read_text())
    months = [pd.Timestamp(r["date"]) for r in report
              if r.get("listed_1344") and r["status"] in ("extracted", "already extracted")]
    return sorted(set(months) | {DECEMBER})


def closest_month(date: pd.Timestamp, months: list[pd.Timestamp]) -> pd.Timestamp:
    """The month closest to a date; ties go to the earlier month."""
    return min(sorted(months), key=lambda m: abs((m - date).total_seconds()))


def cell_dates(hospital: pd.DataFrame) -> pd.DataFrame:
    """Per cell: the hospital date (median of distinct file dates) and how many dates it had."""
    dates = hospital.assign(d=pd.to_datetime(hospital["mrf_effective_date"]))
    grouped = dates.groupby(["ccn", "code"])["d"]
    return pd.DataFrame({"hospital_date": grouped.apply(lambda s: pd.Series(s.unique()).median()),
                         "file_dates": grouped.nunique()}).reset_index()


def month_rows(month: pd.Timestamp) -> pd.DataFrame:
    """Pair-eligible insurer dollar rows of one month's 1344 file."""
    if month == DECEMBER:
        rows, _ = rc.insurer_rows("1344")
    else:
        path = MONTHLY / f"{month.date().isoformat()}_1344.parquet"
        rows, _ = rc.insurer_rows(path=path, toc_date=month)
    return rows


def repair(pairs: pd.DataFrame, hospital: pd.DataFrame, insurer_by_month: dict[pd.Timestamp, pd.DataFrame],
           months: list[pd.Timestamp]) -> pd.DataFrame:
    """Date-matched category for each pair (None if the matched file lacks the cell)."""
    h_rates = hospital.groupby(["ccn", "code"])["rate"].apply(list)
    index = {m: rows.groupby(["ccn", "code"])["rate"].apply(list) for m, rows in insurer_by_month.items()}
    out = []
    for row in pairs.itertuples(index=False):
        month = closest_month(row.hospital_date, months)
        rates = index[month].get((row.ccn, row.code))
        if rates is None:
            out.append({"month": month, "matched_category": None})
            continue
        h, i = rc.closest_pair(h_rates[(row.ccn, row.code)], rates)
        out.append({"month": month, "matched_category": rc.classify(h, i)})
    return pd.concat([pairs.reset_index(drop=True), pd.DataFrame(out)], axis=1)


def difference(frame: pd.DataFrame) -> pd.Series:
    """Exact + close with the date-matched file, with December, and their difference."""
    matched = frame["matched_category"].isin(AGREE).mean()
    december = frame["category"].isin(AGREE).mean()
    return pd.Series({"date-matched": matched, "December": december, "difference": matched - december})


def compare(frame: pd.DataFrame, cluster: str = "system") -> dict:
    """Agreement both ways on the same pairs, paired system-bootstrap interval, category moves."""
    same = frame[frame["matched_category"].notna()]
    stats = rb.stat_with_interval(same, difference, cluster)
    moves = pd.crosstab(same["category"], same["matched_category"])
    return {"pairs": len(same), "dropped": int(frame["matched_category"].isna().sum()),
            "hospitals": same["ccn"].nunique(), "systems": same["system"].nunique(),
            "moved to another month": int((same["month"] != DECEMBER).sum()),
            "stats": stats, "moves": moves,
            "into agreement": int((~same["category"].isin(AGREE) & same["matched_category"].isin(AGREE)).sum()),
            "out of agreement": int((same["category"].isin(AGREE) & ~same["matched_category"].isin(AGREE)).sum()),
            "by month": same["month"].dt.strftime("%Y-%m").value_counts().sort_index()}


def section(title: str, result: dict) -> list[str]:
    """Markdown for one comparison."""
    s = result["stats"]
    table = pd.DataFrame([(k, rb.pct(s.loc[k, "value"]) if k != "difference" else f"{100 * s.loc[k, 'value']:+.1f} points",
                           rb.interval(s.loc[k, "low"], s.loc[k, "high"]) if k != "difference"
                           else f"{100 * s.loc[k, 'low']:+.1f} to {100 * s.loc[k, 'high']:+.1f} points")
                          for k in ("date-matched", "December", "difference")], columns=["exact + close", "value", "95% CI"])
    moves = result["moves"].reset_index().rename(columns={"category": "December \\ date-matched"})
    months = result["by month"].rename_axis("matched month").reset_index(name="pairs")
    return [f"## {title}\n",
            f"{result['pairs']} pairs ({result['hospitals']} hospitals, {result['systems']} systems); "
            f"{result['dropped']} dropped because the date-matched file has no dollar rate for the cell; "
            f"{result['moved to another month']} pairs matched to a month other than December.\n",
            rb.md_table(table) + "\n",
            f"Pairs moving into exact or close: {result['into agreement']}; out of exact or close: "
            f"{result['out of agreement']}.\n",
            "Category moves (rows December, columns date-matched):\n", rb.md_table(moves) + "\n",
            "Pairs by matched month:\n", rb.md_table(months) + "\n"]


def identical_onset(primary: pd.DataFrame, by_month: dict[pd.Timestamp, pd.DataFrame]) -> pd.DataFrame:
    """For pairs 'very different' in December but exact against an earlier file: is December's I an
    identical amount (one amount on >= 5 codes at one NPI), and in which month did it first appear?"""
    moved = primary[(primary["category"] == "very different") & (primary["matched_category"] == "exact")]
    december = by_month[DECEMBER]
    dec_keys = r2.insurer_flagged(december)
    rows = []
    for ccn, group in moved.groupby("ccn"):
        amounts = set()
        flagged_pairs = 0
        for p in group.itertuples(index=False):
            ins = december[(december["ccn"] == ccn) & (december["code"] == p.code)]
            hits = {(n, round(float(r), 2)) for n, r in zip(ins["npi"], ins["rate"])
                    if round(float(r), 2) == round(float(p.i_rate), 2)} & dec_keys
            flagged_pairs += bool(hits)
            amounts |= {a for _, a in hits}
        present = [m.strftime("%Y-%m") for m in sorted(by_month)
                   if amounts & {a for _, a in r2.insurer_flagged(by_month[m][by_month[m]["ccn"] == ccn])}]
        rows.append({"ccn": ccn, "system_name": group["system_name"].iloc[0], "pairs": len(group),
                     "identical amount in December": flagged_pairs, "amount": " | ".join(f"{a:.2f}" for a in sorted(amounts)),
                     "first month with it": present[0] if present else "", "months with it": ", ".join(present)})
    return pd.DataFrame(rows)


def main() -> None:
    """Run the primary (May-Dec) and separate (Jan-Dec) comparisons."""
    hospital, insurer, rate_type_only = rb.load()
    cells = rb.cells_for(hospital, insurer, rate_type_only)
    pairs = rb.scored(cells).merge(cell_dates(hospital), on=["ccn", "code"])
    months = available_months()
    by_month = {m: month_rows(m) for m in months}
    primary_months = [m for m in months if m >= PRIMARY_FROM]
    primary = repair(pairs, hospital, by_month, primary_months)
    all_months = repair(pairs, hospital, by_month, months)
    listed = ", ".join(m.strftime("%Y-%m") for m in months)
    out = ["# Blue Shield timing test, step 2 (exploratory, not pre-registered; aggregates only)\n",
           "Conditions in docs/decision_log.md (2026-12-29), written before any file was read. Generated by "
           "analysis/timing_blue_shield.py. Each primary pair's hospital rate is re-paired with the 1344 file "
           "closest to its hospital file's date and compared with the December pairing on the same pairs. "
           "A change in agreement is consistent with timing; it does not show that either file is wrong.\n",
           f"Months with a 1344 file listed in the TOC and extracted: {listed}. "
           f"Cells with more than one hospital file date: {int((pairs['file_dates'] > 1).sum())}.\n"]
    out += section("Primary: May–Dec 2026 files", compare(primary))
    out += section("Separate: Jan–Dec 2026 files (Jan–Apr regenerated 2026-05-14)", compare(all_months))
    OUT.write_text("\n".join(out))
    name = pairs["system_name"].value_counts().idxmax()  # the system with the most pairs; named only privately
    largest = primary[primary["system_name"] == name]
    largest_all = all_months[all_months["system_name"] == name]
    PRIVATE_OUT.parent.mkdir(parents=True, exist_ok=True)
    # One system cannot be resampled as a cluster; as in the by-system results, resample its hospitals.
    PRIVATE_OUT.write_text("\n".join(
        [f"# Timing step 2, {name} (private)\n",
         "Intervals resample the system's hospitals (decided 2026-12-30), as in the by-system results.\n"]
        + section(f"Primary: May–Dec 2026 files, {name}", compare(largest, "ccn"))
        + section(f"Separate: Jan–Dec, {name}", compare(largest_all, "ccn"))))
    onset = identical_onset(primary, by_month)
    ONSET_OUT.write_text("# Very different in December, exact against an earlier file (private, exploratory)\n\n"
                         + rb.md_table(onset) + "\n")
    print(onset.to_string(index=False))
    print("\n".join(out))


if __name__ == "__main__":
    main()
