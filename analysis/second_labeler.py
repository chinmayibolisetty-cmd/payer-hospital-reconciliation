"""Materials and agreement statistics for checking the Step 5 hand labels (docs/decision_log.md, 2026-12-29).

  python analysis/second_labeler.py context   # context sheet for the 20 blind rows' hospitals
  python analysis/second_labeler.py kappa     # Cohen's kappa for whichever second label files exist

Inputs and outputs live in reports/private/ (they name hospitals). Kappa results are aggregate
and go to analysis/LABEL_AGREEMENT.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
import causes_blue_shield as cb  # noqa: E402
import results_blue_shield as rb  # noqa: E402

PRIVATE = ROOT / "reports" / "private"
BLIND = PRIVATE / "gold_blind_second_labeler.csv"
CONTEXT = PRIVATE / "context_second_labeler.csv"
GOLD_TEST = PRIVATE / "gold_test_for_labeling.csv"
SECOND = {"agreement with an independent model labeler": PRIVATE / "second_labels_model.csv",
          "intra-rater agreement (same labeler, blind relabel after 7 or more days)": PRIVATE / "second_labels_self.csv"}
OUT = ROOT / "analysis" / "LABEL_AGREEMENT.md"
CAUSES = ["uniform_gap", "insurer_not_price", "hospital_not_price", "drg_single_rate", "unsure"]


def join(values: pd.Series) -> str:
    """Distinct non-empty values joined by ' | '."""
    return " | ".join(dict.fromkeys(str(v) for v in values if pd.notna(v) and str(v)))


def context_sheet() -> pd.DataFrame:
    """Every primary pair at the blind rows' hospitals: rates, ratio, code, setting, plan label."""
    ccns = set(pd.read_csv(BLIND, dtype=str)["ccn"])
    hospital, insurer, rate_type_only = rb.load()
    pairs = rb.scored(rb.cells_for(hospital, insurer, rate_type_only))
    pairs = pairs[pairs["ccn"].isin(ccns)]
    names = rb.hospital_attributes().set_index("ccn")["hospital_name"]
    rows = []
    for p in pairs.itertuples(index=False):
        behind = cb.rows_of_rate(hospital, p.ccn, p.code, p.h_rate)
        rows.append({"ccn": p.ccn, "hospital_name": names.get(p.ccn, ""), "code": p.code,
                     "h_setting": join(behind["setting"]), "h_plan_name": join(behind["plan_name"]),
                     "h_rate": round(float(p.h_rate), 2), "i_rate": round(float(p.i_rate), 2),
                     "ratio_h_over_i": round(float(p.h_rate) / float(p.i_rate), 4)})
    return pd.DataFrame(rows).sort_values(["ccn", "code"]).reset_index(drop=True)


def cohen_kappa(a: pd.Series, b: pd.Series) -> float:
    """Cohen's kappa for two labelings of the same items: (observed - chance) / (1 - chance)."""
    # Kappa, not raw agreement: with one cause covering half the rows, raw agreement is high by chance.
    a, b = a.reset_index(drop=True), b.reset_index(drop=True)
    observed = float((a == b).mean())
    classes = set(a) | set(b)
    chance = sum(float((a == c).mean()) * float((b == c).mean()) for c in classes)
    return float("nan") if chance == 1 else (observed - chance) / (1 - chance)


def kappa_report() -> str:
    """Kappa against the first labeler's test labels for each second label file present."""
    first = pd.read_csv(GOLD_TEST, dtype=str, keep_default_na=False)[["row", "true_cause"]]
    lines = ["# Agreement on the Step 5 hand labels (aggregates only)\n",
             "20 test rows drawn with seed 20261230, labeled blind to rule output with the same codebook. "
             "Cohen's kappa corrects raw agreement for chance.\n"]
    for title, path in SECOND.items():
        if not path.exists():
            lines.append(f"- **{title}:** pending.")
            continue
        second = pd.read_csv(path, dtype=str, keep_default_na=False)
        label = "second_label" if "second_label" in second else second.columns[-1]
        both = first.merge(second[["row", label]], on="row")
        both[label] = both[label].str.strip()
        agree = float((both["true_cause"] == both[label]).mean())
        lines.append(f"- **{title}:** {len(both)} rows, raw agreement {agree:.0%}, "
                     f"Cohen's kappa {cohen_kappa(both['true_cause'], both[label]):.2f}.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["context"]:
        sheet = context_sheet()
        sheet.to_csv(CONTEXT, index=False)
        print(f"wrote {CONTEXT.relative_to(ROOT)}: {len(sheet)} pairs at {sheet['ccn'].nunique()} hospitals")
    elif sys.argv[1:] == ["kappa"]:
        OUT.write_text(kappa_report())
        print(OUT.read_text())
