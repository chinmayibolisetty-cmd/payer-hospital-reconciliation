"""Step 5 rules v2 for Blue Shield, scored on the dev half of the gold set only.

Rules (docs/decision_log.md, 2026-12-29, written before running):
  uniform_gap        v3: the pair belongs to a group of >= 3 primary pairs at its hospital whose
                     H/I are all within 2% of each other (largest / smallest <= 1.02)
  insurer_not_price  one insurer amount on >= 5 codes at one NPI (rules_v2 rule A)
  hospital_not_price B v2b (rules_v2.line_outliers)
  drg_single_rate    a 788 or 807 pair whose I is also listed for the other DRG at that hospital
  plan_network       H within 2% of a 1341 rate for the cell, and the pair is not uniform_gap
One cause per pair, first that fires in that order; otherwise "no rule".

Outputs: reports/private/causes_v2_dev.csv and reports/private/CAUSES_V2_dev.md (name hospitals);
analysis/CAUSES_V2_dev_summary.md (aggregates only). Nothing is run on the test half.

Usage:
  python analysis/causes_v2.py            # dev scoring
  python analysis/causes_v2.py export     # test half for labeling, rule outputs hidden
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import causes_blue_shield as cb  # noqa: E402
import reconcile as rc  # noqa: E402
import results_blue_shield as rb  # noqa: E402
import rules_v2 as r2  # noqa: E402

PRIVATE = ROOT / "reports" / "private"
GOLD = PRIVATE / "gold_causes.csv"
TEST_EXPORT = PRIVATE / "gold_test_for_labeling.csv"
SUMMARY = ROOT / "analysis" / "CAUSES_V2_dev_summary.md"

UNIFORM_BAND = 0.02  # +/-2% around the hospital's median H/I
UNIFORM_MIN_PAIRS = 3
NETWORK_BAND = 0.02  # H within 2% of another network's rate
DRGS_SINGLE = ("788", "807")
ORDER = ["insurer_not_price", "hospital_not_price", "drg_single_rate", "uniform_gap", "plan_network"]
HIDDEN = ["rules_v1_cause", "split"]  # rule outputs and the split are not shown to the labeler


def uniform_pairs(pairs: pd.DataFrame, band: float = UNIFORM_BAND, min_pairs: int = UNIFORM_MIN_PAIRS) -> set:
    """uniform_gap v3 (2026-12-29): pairs in a group of >= min_pairs at one hospital whose H/I are all
    within `band` of each other (largest / smallest <= 1 + band), regardless of the median."""
    out = set()
    work = pairs.assign(ratio=pairs["h_rate"].astype(float) / pairs["i_rate"].astype(float))
    for ccn, group in work.groupby("ccn"):
        ratios = group["ratio"].to_numpy()
        for start in ratios:  # every group fits in a window starting at its smallest ratio
            inside = (ratios >= start) & (ratios <= start * (1 + band))
            if inside.sum() >= min_pairs:
                out |= set(zip(group.loc[inside, "ccn"], group.loc[inside, "code"]))
    return out


def uniform_pairs_median(pairs: pd.DataFrame, band: float = UNIFORM_BAND, min_pairs: int = UNIFORM_MIN_PAIRS) -> set:
    """uniform_gap as first written (superseded by v3): within +/-band of the hospital's median H/I."""
    work = pairs.assign(ratio=pairs["h_rate"].astype(float) / pairs["i_rate"].astype(float))
    work["median"] = work.groupby("ccn")["ratio"].transform("median")
    near = (work["ratio"] / work["median"] - 1).abs() <= band
    count = near.groupby(work["ccn"]).transform("sum")
    hit = work[near & (count >= min_pairs)]
    return set(zip(hit["ccn"], hit["code"]))


def drg_single(insurer: pd.DataFrame) -> set:
    """(ccn, code, amount) for 788/807 amounts that the same hospital also lists for the other DRG."""
    drg = insurer[insurer["code"].isin(DRGS_SINGLE)].assign(amount=lambda d: d["rate"].astype(float).round(2))
    codes = drg.groupby(["ccn", "amount"])["code"].nunique()
    shared = codes[codes == 2].index
    keep = drg.set_index(["ccn", "amount"]).index.isin(shared)
    return set(zip(drg.loc[keep, "ccn"], drg.loc[keep, "code"], drg.loc[keep, "amount"]))


def near_other_network(h: float, rates: list[float], band: float = NETWORK_BAND) -> bool:
    """True if H is within `band` of any of another network's rates."""
    return any(abs(h / r - 1) <= band for r in rates if r)


def first_cause(flags: dict) -> str:
    """The first rule in ORDER that fires, else 'no rule'."""
    return next((name for name in ORDER if flags[name]), "no rule")


def flag_pairs(targets: pd.DataFrame, pairs: pd.DataFrame, hospital: pd.DataFrame, insurer: pd.DataFrame,
               full: pd.DataFrame) -> pd.DataFrame:
    """Rules v2 flags and cause for the target pairs (ccn, code), with every primary pair as context."""
    uniform = uniform_pairs(pairs)
    a_keys = r2.insurer_flagged(insurer)
    v2b = r2.line_outliers(full)
    single = drg_single(insurer)
    other, _ = rc.insurer_rows("1341")
    other_rates = other.groupby(["ccn", "code"])["rate"].apply(list)
    chosen = pairs.set_index(["ccn", "code"])
    out = []
    for ccn, code in zip(targets["ccn"], targets["code"]):
        h, i = float(chosen.loc[(ccn, code), "h_rate"]), float(chosen.loc[(ccn, code), "i_rate"])
        ins = insurer[(insurer["ccn"] == ccn) & (insurer["code"] == code)]
        ins = ins[ins["rate"].round(2) == round(i, 2)]
        ids = cb.rows_of_rate(hospital, ccn, code, h)["price_row_id"]
        flags = {
            "insurer_not_price": any((n, round(float(r), 2)) in a_keys for n, r in zip(ins["npi"], ins["rate"])),
            "hospital_not_price": any(x in v2b for x in ids),
            "drg_single_rate": (ccn, code, round(i, 2)) in single,
            "uniform_gap": (ccn, code) in uniform,
        }
        flags["plan_network"] = (not flags["uniform_gap"]) and near_other_network(h, other_rates.get((ccn, code), []))
        out.append({"ccn": ccn, "code": code, **flags, "v2_cause": first_cause(flags)})
    return pd.DataFrame(out)


def score(dev: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Agreement with the labels (unsure excluded) by label, and the confusion table."""
    labeled = dev[dev["true_cause"] != "unsure"]
    by_label = (labeled.assign(hit=labeled["true_cause"] == labeled["v2_cause"])
                .groupby("true_cause").agg(pairs=("hit", "size"), matched=("hit", "sum")).reset_index())
    by_label.loc[len(by_label)] = ["all labeled", len(labeled), int((labeled["true_cause"] == labeled["v2_cause"]).sum())]
    by_label["share"] = [rb.pct(m / n) for m, n in zip(by_label["matched"], by_label["pairs"])]
    confusion = pd.crosstab(dev["true_cause"], dev["v2_cause"]).reset_index()
    return by_label, confusion


def export_test(gold: pd.DataFrame, out: Path = TEST_EXPORT) -> pd.DataFrame:
    """The test half for labeling: rates and fields visible, rule outputs and the split hidden."""
    test = gold[gold["split"] == "test"].drop(columns=HIDDEN).reset_index(drop=True)
    test.insert(0, "row", range(1, len(test) + 1))
    test["true_cause"], test["note"] = "", ""
    test.to_csv(out, index=False)
    return test


def main() -> None:
    """Flag and score the dev half; write private detail and an aggregate summary."""
    gold = pd.read_csv(GOLD, dtype=str, keep_default_na=False)
    dev = gold[gold["split"] == "dev"].copy()
    dev.insert(0, "row", range(1, len(dev) + 1))
    hospital, insurer, rate_type_only = rb.load()
    pairs = rb.scored(rb.cells_for(hospital, insurer, rate_type_only))
    flags = flag_pairs(dev[["ccn", "code"]], pairs, hospital, insurer, r2.hospital_comparable())
    dev = dev.merge(flags, on=["ccn", "code"], how="left")
    by_label, confusion = score(dev)
    keep = ["row", "system_name", "ccn", "code", "true_cause", "v2_cause", *ORDER, "note"]
    dev[keep].to_csv(PRIVATE / "causes_v2_dev.csv", index=False)
    misses = dev[(dev["true_cause"] != dev["v2_cause"])][["row", "system_name", "ccn", "code", "true_cause", "v2_cause"]]
    (PRIVATE / "CAUSES_V2_dev.md").write_text("# Rules v2 on the dev half (private)\n\nRows where v2 differs "
                                              "from your label:\n\n" + rb.md_table(misses) + "\n")
    fired = pd.DataFrame([{"rule": n, "fires on dev pairs": int(dev[n].sum())} for n in ORDER])
    SUMMARY.write_text("\n".join([
        "# Step 5 rules v2 on the dev half (aggregates only; exploratory, not pre-registered)\n",
        "Rules and order in docs/decision_log.md (2026-12-29), written before running. Scored against the "
        "hand labels of the 71 dev pairs; pairs labeled unsure are left out of the agreement. The test half "
        "has not been run. A cause is a possible benign explanation, not a finding that either side is wrong.\n",
        "## How often each rule fires (dev, 71 pairs; a pair can carry several)\n", rb.md_table(fired) + "\n",
        "## First cause vs. your label\n", rb.md_table(by_label) + "\n",
        "## Confusion (rows: your label, columns: rules v2)\n", rb.md_table(confusion) + "\n"]))
    print(SUMMARY.read_text())


if __name__ == "__main__":
    if sys.argv[1:] == ["export"]:
        gold = pd.read_csv(GOLD, dtype=str, keep_default_na=False)
        print(f"wrote {TEST_EXPORT.relative_to(ROOT)}: {len(export_test(gold))} rows")
    else:
        main()
