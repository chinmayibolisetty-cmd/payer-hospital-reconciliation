"""Score Step 5 rules v1 and frozen rules v2 on the test half of the gold set.

Definitions fixed in docs/decision_log.md (2026-12-29) before scoring: unsure labels left out;
accuracy = share of labeled pairs whose first cause equals the label; per-cause precision, recall
and F1 over every label and prediction ("no rule" counts as wrong); confusion matrix. v1's causes
map to the labels only where they mean the same ("plan or network" -> plan_network).

Rules v2 are imported unchanged from analysis/causes_v2.py (frozen at commit 1b7ace5).

Outputs: analysis/CAUSES_test_scores.md (aggregates), reports/private/causes_test_rows.csv.
Also: `python analysis/score_causes_test.py blind` writes 20 random test rows (fixed seed) without
labels or rule outputs for a second labeler.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import causes_v2 as c2  # noqa: E402
import results_blue_shield as rb  # noqa: E402
import rules_v2 as r2  # noqa: E402

PRIVATE = ROOT / "reports" / "private"
OUT = ROOT / "analysis" / "CAUSES_test_scores.md"
BLIND = PRIVATE / "gold_blind_second_labeler.csv"
BLIND_N = 20
BLIND_SEED = 20261230  # fixed before drawing (docs/decision_log.md, 2026-12-29)
V1_TO_LABEL = {"plan or network": "plan_network"}  # every other v1 cause has no counterpart
V1_TEXT = ("Rules v1 were causes written before any rate was compared (rate type, professional vs. facility, plan "
           "or network, timing, units or bundling, hospital data issue). They were pre-written causes that didn't "
           "fit the data: the patterns found in the labeled pairs are not among them, and the two v1 tests that "
           "fired most (a PPO/EPO plan label the primary match already accepts, and a file-date gap present for "
           "nearly every pair) did not separate pairs. The table below only shows where v1 put the labeled pairs; "
           "it is not a performance comparison with rules v2.")
LIMITS = ["- **Single labeler.** One person labeled every pair, after seeing how rules v2 behaved on the dev half, "
          "and the uniform_gap label and rule describe nearly the same pattern. The agreement below shows that rules "
          "v2 reproduce that person's judgement consistently, not that they are independently correct. A second, "
          "blind labeler is labeling 20 test pairs with a codebook that does not mention the rules; agreement "
          "between labelers (Cohen's kappa) is pending.",
          "- **Known limit of rules v2.** insurer_not_price needs one amount repeated on 5 or more codes at one NPI; "
          "an amount repeated on fewer codes is missed (the 2 test misses and the 1 dev miss are of this kind).",
          "- **Out-of-sample test pre-registered.** Frozen rules v2 will be applied unchanged to other insurers' "
          "mismatches, with a fresh blind-labeled sample per insurer (docs/decision_log.md, 2026-12-29)."]


def v1_prediction(cause: str) -> str:
    """A v1 cause in the label vocabulary, or the v1 name itself (which never equals a label)."""
    return V1_TO_LABEL.get(cause, f"v1: {cause}")


def per_cause(truth: pd.Series, predicted: pd.Series) -> pd.DataFrame:
    """Precision, recall and F1 for every class among labels and predictions."""
    rows = []
    for cls in sorted(set(truth) | set(predicted)):
        tp = int(((truth == cls) & (predicted == cls)).sum())
        fp = int(((truth != cls) & (predicted == cls)).sum())
        fn = int(((truth == cls) & (predicted != cls)).sum())
        precision = tp / (tp + fp) if tp + fp else np.nan
        recall = tp / (tp + fn) if tp + fn else np.nan
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else (0.0 if tp + fp and tp + fn else np.nan)
        rows.append({"cause": cls, "labeled": int((truth == cls).sum()), "predicted": int((predicted == cls).sum()),
                     "precision": precision, "recall": recall, "F1": f1})
    return pd.DataFrame(rows)


def formatted(table: pd.DataFrame) -> pd.DataFrame:
    """Shares as percentages, missing as a dash."""
    out = table.copy()
    for col in ("precision", "recall", "F1"):
        out[col] = [("–" if pd.isna(v) else f"{v:.2f}") for v in out[col]]
    return out


def macro_f1(table: pd.DataFrame) -> float:
    """Mean F1 over the labeled classes (classes nobody labeled are left out)."""
    return float(table.loc[table["labeled"] > 0, "F1"].fillna(0).mean())


def blind_sample(test: pd.DataFrame, n: int = BLIND_N, seed: int = BLIND_SEED) -> pd.DataFrame:
    """n random test rows without labels, notes or rule outputs, keyed by their test row number."""
    hidden = [c for c in ("true_cause", "note", "rules_v1_cause", "split") if c in test]
    pick = test.sample(n=n, random_state=seed).sort_values("row")
    out = pick.drop(columns=hidden)
    out["second_label"], out["second_note"] = "", ""
    return out


def main() -> None:
    """Run both rule sets on the test half and write the scores."""
    gold = pd.read_csv(c2.GOLD, dtype=str, keep_default_na=False)
    test = gold[gold["split"] == "test"].copy()
    test.insert(0, "row", range(1, len(test) + 1))
    hospital, insurer, rate_type_only = rb.load()
    pairs = rb.scored(rb.cells_for(hospital, insurer, rate_type_only))
    flags = c2.flag_pairs(test[["ccn", "code"]], pairs, hospital, insurer, r2.hospital_comparable())
    test = test.merge(flags, on=["ccn", "code"], how="left")
    test["v1_prediction"] = test["rules_v1_cause"].map(v1_prediction)
    labeled = test[test["true_cause"] != "unsure"]
    out = ["# Step 5 causes on the test half: frozen rules v2, and what rules v1 did (aggregates only)\n",
           "Exploratory, not pre-registered. Rules v2 frozen at commit 1b7ace5 before this scoring; definitions in "
           "docs/decision_log.md (2026-12-29). Test half: 71 mismatched Blue Shield pairs, hand-labeled by one "
           f"labeler; pairs labeled unsure ({int((test['true_cause'] == 'unsure').sum())}) are left out, leaving "
           f"{len(labeled)}. A cause is a possible benign explanation, not a finding that either side is wrong. "
           "\n", "## Limitations\n", "\n".join(LIMITS) + "\n"]
    table = per_cause(labeled["true_cause"], labeled["v2_cause"])
    accuracy = float((labeled["true_cause"] == labeled["v2_cause"]).mean())
    out += ["## Rules v2 (frozen)\n",
            f"Agreement with the labels: {rb.pct(accuracy)} ({int((labeled['true_cause'] == labeled['v2_cause']).sum())}"
            f" of {len(labeled)}); macro F1 over labeled causes: {macro_f1(table):.2f}.\n",
            rb.md_table(formatted(table)) + "\n", "Confusion (rows: label, columns: rules v2):\n",
            rb.md_table(pd.crosstab(labeled["true_cause"], labeled["v2_cause"]).reset_index()) + "\n",
            "## Rules v1: pre-written causes that didn't fit the data\n", V1_TEXT + "\n",
            "Where v1 put the labeled pairs (rows: label, columns: v1 cause):\n",
            rb.md_table(pd.crosstab(labeled["true_cause"], labeled["rules_v1_cause"]).reset_index()) + "\n"]
    OUT.write_text("\n".join(out))
    keep = ["row", "system_name", "ccn", "code", "true_cause", "rules_v1_cause", "v1_prediction", "v2_cause",
            *c2.ORDER, "note"]
    test[keep].to_csv(PRIVATE / "causes_test_rows.csv", index=False)
    print("\n".join(out))


if __name__ == "__main__":
    if sys.argv[1:] == ["blind"]:
        labeled = pd.read_csv(PRIVATE / "gold_test_for_labeling.csv", dtype=str, keep_default_na=False)
        blind = blind_sample(labeled)
        blind.to_csv(BLIND, index=False)
        print(f"wrote {BLIND.relative_to(ROOT)}: {len(blind)} rows; columns hidden: true_cause, note")
    else:
        main()
