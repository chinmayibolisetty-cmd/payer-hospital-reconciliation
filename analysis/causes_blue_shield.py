"""Step 5 for Blue Shield: rule-based causes of disagreement (rules fixed in docs/decision_log.md,
2026-12-29, before any cause was counted). No cause says either party is wrong.

Usage:
  python analysis/causes_blue_shield.py      # writes analysis/CAUSES_blue_shield.md
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reconcile as rc  # noqa: E402
import results_blue_shield as rb  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "reports" / "private"  # untracked: names hospitals with mismatch details
OUT = PRIVATE / "CAUSES_blue_shield.md"
MISMATCH = ["different", "very different"]
# Guide Step 5 order; the first flag that fires is the cause.
ORDER = ["rate type", "professional vs. facility", "plan or network", "timing", "units or bundling",
         "hospital data issue"]
TIMING_MONTHS = 6  # the S4 tighter window
ESCALATOR_MIN_PAIRS = 5
ESCALATOR_SHARE = 0.60
ESCALATOR_BAND = 0.02  # abs(log r - log median) for "near the system's common ratio"
ESCALATOR_RANGES = ((0.80, 0.98), (1.02, 1.25))  # one to a few years of 2-8% yearly changes
UNIT_TOLERANCE = 0.03
UNIT_MULTIPLES = range(2, 11)
DATA_FLAGS = ["is_over_50x_median", "is_under_50th_median", "is_under_1_dollar", "is_duplicate"]


# ---------------------------------------------------------------- insurer cell facts

def insurer_cell_facts(network: str = "1344") -> pd.DataFrame:
    """Per insurer cell: lists non-dollar institutional rates; had 26/TC rows (both after the other rules)."""
    frame = pd.read_parquet(rc.extract_path(network))
    frame = frame[frame["billing_class"] == "institutional"].rename(columns={"billing_code": "code"})
    setting_ok = [rc.setting_allowed(c, st) for c, st in zip(frame["code"], frame["setting"])]
    expires = pd.to_datetime(frame["expiration_date"], errors="coerce")
    not_expired = expires.isna() | (expires >= rc.TOC_DATE) | frame["expiration_date"].eq("9999-12-31")
    frame = frame[np.array(setting_ok, dtype=bool) & not_expired]
    component = frame["billing_code_modifier"].fillna("").str.split(",").apply(
        lambda m: bool(rc.COMPONENT_MODIFIERS & set(m)))
    nondollar = ~frame["negotiated_type"].isin(rc.hb.DOLLAR_TYPES) & ~component
    facts = frame.assign(nondollar=nondollar, component=component).groupby(["ccn", "code"])[
        ["nondollar", "component"]].any()
    return facts


# ---------------------------------------------------------------- flags

def rows_of_rate(hospital: pd.DataFrame, ccn: str, code: str, rate: float) -> pd.DataFrame:
    """The cell's hospital rows whose rate equals the chosen H to the cent."""
    cell = hospital[(hospital["ccn"] == ccn) & (hospital["code"] == code)]
    return cell[cell["rate"].round(2) == round(rate, 2)]


def units_flag(h: float, i: float) -> bool:
    """H/I or I/H within 3% of a whole number from 2 to 10."""
    for ratio in (h / i, i / h):
        if any(abs(ratio / k - 1) <= UNIT_TOLERANCE for k in UNIT_MULTIPLES):
            return True
    return False


def escalator_pairs(cells: pd.DataFrame) -> set[tuple[str, str]]:
    """Scored pairs that sit at their system's common ratio, where that ratio looks like a yearly change."""
    both = rb.scored(cells).assign(logr=lambda d: np.log(d["h_rate"].astype(float) / d["i_rate"].astype(float)))
    out = set()
    for _, group in both.groupby("system"):
        if len(group) < ESCALATOR_MIN_PAIRS:
            continue
        center = group["logr"].median()
        near = (group["logr"] - center).abs() <= ESCALATOR_BAND
        ratio = math.exp(center)
        if near.mean() >= ESCALATOR_SHARE and any(lo <= ratio <= hi for lo, hi in ESCALATOR_RANGES):
            out |= set(zip(group.loc[near, "ccn"], group.loc[near, "code"]))
    return out


def pair_flags(row, hospital: pd.DataFrame, facts: pd.DataFrame, escalator: set) -> dict:
    """Every Step 5 flag for one mismatched pair."""
    rows = rows_of_rate(hospital, row.ccn, row.code, row.h_rate)
    fact = facts.loc[(row.ccn, row.code)] if (row.ccn, row.code) in facts.index else None
    gaps = (pd.to_datetime(rows["mrf_effective_date"]) - rc.TOC_DATE).dt.days.abs() / rc.DAYS_PER_MONTH
    return {
        "rate type": bool(fact is not None and fact["nondollar"]),
        "professional vs. facility": bool((len(rows) and rows["billing_class_unknown"].fillna(False).all())
                                          or (fact is not None and fact["component"])),
        "plan or network": bool(len(rows) and (rows["group"] != "PPO").all()),
        "timing": bool((len(rows) and (gaps > TIMING_MONTHS).all()) or (row.ccn, row.code) in escalator),
        "timing: file date": bool(len(rows) and (gaps > TIMING_MONTHS).all()),
        "timing: system escalator": (row.ccn, row.code) in escalator,
        "units or bundling": units_flag(float(row.h_rate), float(row.i_rate)),
        "hospital data issue": bool(len(rows) and rows[DATA_FLAGS].fillna(False).any(axis=1).all()),
        "missing field": bool(rows.empty or gaps.isna().any()),
    }


def first_cause(flags: dict) -> str:
    """The cause: first flag in the guide's order; none = true conflict; missing field = unknown."""
    for name in ORDER:
        if flags[name]:
            return name
    return "unknown" if flags["missing field"] else "true conflict"


def classify_mismatches(cells: pd.DataFrame, hospital: pd.DataFrame, facts: pd.DataFrame) -> pd.DataFrame:
    """One row per mismatched pair with its flags and cause."""
    escalator = escalator_pairs(cells)
    mism = cells[cells["category"].isin(MISMATCH)]
    rows = []
    for row in mism.itertuples(index=False):
        flags = pair_flags(row, hospital, facts, escalator)
        rows.append({"ccn": row.ccn, "code": row.code, "category": row.category, "system_name": row.system_name,
                     "service_group": row.service_group, **flags, "cause": first_cause(flags)})
    return pd.DataFrame(rows)


def zombie_cells(cells: pd.DataFrame) -> pd.DataFrame:
    """Insurer-only cells, flagged zombie where the hospital's files list no row for the code (any payer)."""
    con = rc.hb.connect()
    listed = set(map(tuple, con.sql("select distinct ccn, code from hosp").df().itertuples(index=False)))
    only = cells[cells["category"] == "insurer only"]
    return only.assign(zombie=[(c, k) not in listed for c, k in zip(only["ccn"], only["code"])])


# ---------------------------------------------------------------- report

def breakdown(classified: pd.DataFrame) -> pd.DataFrame:
    """Cause counts and shares (n shown), and how often each flag fires on its own."""
    causes = ORDER + ["true conflict", "unknown"]
    n = len(classified)
    first = classified["cause"].value_counts().reindex(causes, fill_value=0)
    any_flag = [int(classified[c].sum()) if c in classified else 0 for c in causes]
    return pd.DataFrame({"cause": causes, "pairs (first cause)": first.values,
                         "share": [rb.pct(v / n) if n else "–" for v in first.values],
                         "pairs with this flag (any order)": [a if c in ORDER else "" for a, c in zip(any_flag, causes)]})


def main() -> None:
    """Classify Blue Shield's mismatches and write CAUSES_blue_shield.md."""
    hospital, insurer, rate_type_only = rb.load()
    cells = rb.cells_for(hospital, insurer, rate_type_only)
    classified = classify_mismatches(cells, hospital, insurer_cell_facts())
    zombies = zombie_cells(cells)
    rate_type = int((cells["category"] == "rate-type mismatch").sum())
    n = len(classified)
    plan_any = int(classified["plan or network"].sum())
    date_any = int(classified["timing: file date"].sum())
    escalator_any = int(classified["timing: system escalator"].sum())
    out = ["# Blue Shield of California: causes of disagreement (Step 5, rule-based)\n",
           "## Rules v1 (as written before running)\n",
           "Everything below is rules v1, run unchanged as fixed in docs/decision_log.md before any cause was "
           "counted. Its limits, seen after running (2026-12-29):\n",
           f"- **Plan or network** fires on {plan_any} of {n} mismatched pairs because the hospital row is labeled "
           "\"PPO/EPO\". That contradicts the primary match, which already counts PPO/EPO rows as the 1344 PPO "
           "network (Blue Shield's EPO uses its Full PPO Network, PLAN.md section 4). So this flag does not show "
           "a plan difference; it shows a label the match accepted.\n",
           f"- **Timing, file-date test** fires on {date_any} of {n} pairs: most hospital files are more than 6 "
           "months from the insurer file, so the test does not separate pairs.\n",
           f"- **Timing, annual-increase test** fires on {escalator_any} of {n} pairs.\n",
           "- So timing is **not supported yet** as a cause: the only test that fires fires on everything. "
           "\"True conflict\" is 0 by construction, because every pair carries the file-date flag. A timing test "
           "that re-pairs hospital rates with earlier insurer files is designed in docs/decision_log.md.\n",
           "Rules fixed in docs/decision_log.md (2026-12-29) before any cause was counted. A cause is a possible "
           "benign explanation found in the fields of the two files, not a finding that either side is wrong. "
           "\"True conflict\" means none of the rules applies: same rate type, PPO product, hospital file within 6 "
           "months of the insurer file, no flag; the two disclosures still differ. The LLM step and the "
           "hand-labeled test set (guide Step 5, items 2–4) come later.\n",
           f"Scope: {len(classified)} mismatched pairs (different or very different) of the 254 primary pairs; "
           f"{rate_type} rate-type mismatch cells (routed directly); {len(zombies)} insurer-only cells for the "
           "zombie test.\n"]
    for label, frame in [("All mismatched pairs", classified),
                         ("Providence", classified[classified["system_name"] == "Providence"]),
                         ("Emanate Health", classified[classified["system_name"] == "Emanate Health"])]:
        out.append(f"## {label} (n = {len(frame)})\n")
        out.append(rb.md_table(breakdown(frame)) + "\n")
    out.append("## Timing, its two tests separately\n")
    escalator = escalator_pairs(cells)
    timing_rows = []
    for label, frame in [("All mismatched pairs", classified),
                         ("Providence", classified[classified["system_name"] == "Providence"]),
                         ("Emanate Health", classified[classified["system_name"] == "Emanate Health"])]:
        timing_rows.append({"group": label, "n": len(frame),
                            "hospital file > 6 months from insurer file": int(frame["timing: file date"].sum()),
                            "system escalator pattern": int(frame["timing: system escalator"].sum()),
                            "both": int((frame["timing: file date"] & frame["timing: system escalator"]).sum())})
    out.append(rb.md_table(pd.DataFrame(timing_rows)) + "\n")
    systems = rb.scored(cells).assign(logr=lambda d: np.log(d["h_rate"].astype(float) / d["i_rate"].astype(float)))
    pattern = []
    for name, group in systems.groupby("system_name"):
        if len(group) >= ESCALATOR_MIN_PAIRS:
            center = group["logr"].median()
            near = ((group["logr"] - center).abs() <= ESCALATOR_BAND).mean()
            pattern.append({"system": name, "scored pairs": len(group), "median H/I": f"{math.exp(center):.3f}",
                            "share within ±2% of it": rb.pct(near),
                            "escalator pattern": "yes" if any((c, k) in escalator for c, k in zip(group["ccn"], group["code"])) else "no"})
    out.append("Systems with 5 or more scored pairs (all pairs, not only mismatches):\n")
    out.append(rb.md_table(pd.DataFrame(pattern)) + "\n")
    out.append("The file-date test fires for most pairs because about 70% of hospital files in the primary match are "
               "more than 6 months from the insurer's TOC date (PLAN.md section 12: 30% within 6 months). It marks "
               "timing as possible, not shown; the escalator pattern is the stronger test.\n")
    by_cat = classified.groupby(["category", "cause"]).size().unstack(fill_value=0)
    out.append("## By category\n")
    out.append(rb.md_table(by_cat.reset_index()) + "\n")
    out.append("## Zombie test (insurer-only cells)\n")
    out.append(f"{int(zombies['zombie'].sum())} of {len(zombies)} insurer-only cells are at hospitals whose files list "
               "no row for that code for any payer (possible zombie rate: the insurer lists a service the hospital "
               f"may not provide). The other {int((~zombies['zombie']).sum())} have hospital rows for the code, but "
               "none that is a comparable Blue Shield PPO/EPO dollar rate.\n")
    out.append("## Thresholds used (from the decision log)\n")
    out.append(f"- Timing: hospital file more than {TIMING_MONTHS} months from 2026-12-01, or the system escalator "
               f"pattern (system with {ESCALATOR_MIN_PAIRS}+ pairs, {ESCALATOR_SHARE:.0%}+ within ±{ESCALATOR_BAND:.0%} "
               f"of the system's median H/I, median in 0.80–0.98 or 1.02–1.25).\n"
               f"- Units or bundling: H/I or I/H within {UNIT_TOLERANCE:.0%} of a whole number from 2 to 10.\n"
               "- Hospital data issue: the hospital pipeline's outlier, under-$1 or duplicate flags.\n")
    OUT.write_text("\n".join(out))
    classified.to_csv(PRIVATE / "causes_blue_shield_pairs.csv", index=False)
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
