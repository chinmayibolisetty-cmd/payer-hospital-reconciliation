"""Blue Shield of California results, computed as analysis/PLAN.md at tag preregistration-v1.

Post-tag deviations, all decided before any result was computed (docs/decision_log.md, 2026-12-29):
  * by hospital system, the bootstrap resamples the system's hospitals; an interval is given
    only for systems with 5 or more hospitals in the pairs;
  * any group with fewer than 50 scored pairs is flagged, and n is shown next to every share;
  * file-age gap of a cell = mean gap across all hospital price files supplying its rates;
  * an exploratory primary model with ownership nonprofit vs. for-profit (not pre-registered).

Usage:
  python analysis/results_blue_shield.py      # writes analysis/RESULTS_blue_shield.md
"""

from __future__ import annotations

import math
import re
import sys
import warnings
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crosschecks as cc  # noqa: E402
import reconcile as rc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# Untracked: the report names hospitals and systems with agreement figures. The tracked
# analysis/RESULTS_blue_shield.md is the version pushed before the privacy rule (2026-12-29).
OUT = ROOT / "reports" / "private" / "RESULTS_blue_shield.md"
# Tracked, aggregate-only version (my decision 2026-12-29): no system or hospital names, no CCNs.
PUBLIC_OUT = ROOT / "analysis" / "RESULTS_blue_shield.md"
# Names used as analysis targets live in an untracked file (decided 2026-12-30), not in tracked code.
TARGETS = ROOT / "reports" / "private" / "targets.json"
WITHHELD = ("Withheld from the public repository until the notice period ends (decided 2026-12-29); "
            "kept in reports/private/RESULTS_blue_shield.md.")
REPS = 2000  # PLAN.md 7.3 / decision 14: 2,000 replicates, percentile intervals
SEED = rc.SEED  # the tagged fixed seed
SMALL_GROUP = 50  # post-tag deviation (2026-12-29): flag groups with fewer than 50 scored pairs
MIN_HOSPITALS_FOR_INTERVAL = 5  # post-tag deviation (2026-12-29): by-system intervals need >= 5 hospitals
COVERAGE = ["both sides", "hospital only", "insurer only", "rate-type mismatch"]
GOVERNMENT_EMPTY = "not estimable (no government-owned hospitals among the {n})"


# ---------------------------------------------------------------- cell attributes

def coverage_label(category: str) -> str:
    """Coverage class of a scored or unscored cell."""
    return "both sides" if category in rc.SCORED else category


def file_gap(hospital: pd.DataFrame) -> pd.Series:
    """Mean file-age gap (months) per cell over the distinct price files supplying its rates.

    Post-tag deviation (2026-12-29): a cell with rates from several files gets the mean gap.
    """
    files = hospital[["ccn", "code", "price_list_id", "mrf_effective_date"]].drop_duplicates(
        ["ccn", "code", "price_list_id"])
    gap = (pd.to_datetime(files["mrf_effective_date"]) - rc.TOC_DATE).dt.days.abs() / rc.DAYS_PER_MONTH
    return files.assign(gap=gap).groupby(["ccn", "code"])["gap"].mean()


def distinct_rates(rows: pd.DataFrame) -> pd.Series:
    """Number of distinct rates per cell."""
    return rows.groupby(["ccn", "code"])["rate"].nunique()


def attach(cells: pd.DataFrame, hospital: pd.DataFrame, insurer: pd.DataFrame,
           hospitals: pd.DataFrame) -> pd.DataFrame:
    """Add service group, hospital attributes, file-age gap and the multiple-rates flag to cells."""
    key = list(zip(cells["ccn"], cells["code"]))
    h_n, i_n, gaps = distinct_rates(hospital), distinct_rates(insurer), file_gap(hospital)
    out = cells.assign(
        service_group=cells["code"].map(rc.SERVICE_GROUP),
        coverage=cells["category"].map(coverage_label),
        file_gap=[gaps.get(k, np.nan) for k in key],
        multi_rate=[(h_n.get(k, 0) > 1) or (i_n.get(k, 0) > 1) for k in key],
    )
    out = out.merge(hospitals, on="ccn", how="left")
    # PLAN.md 7.3: an independent hospital is its own system.
    out["system"] = out["system_cluster_id"].fillna(out["ccn"]).astype(str)
    return out


def hospital_attributes() -> pd.DataFrame:
    """Sample hospitals: name, system, ownership, system membership, safety-net, rural, Kaiser."""
    frame = pd.read_parquet(rc.hb.EXPORTS / "analysis_hospitals.parquet",
                            columns=["ccn", "hospital_name", "system_cluster_id", "system_cluster_source",
                                     "health_sys_name", "corp_parent_name", "ownership_group",
                                     "is_safety_net", "is_rural", "is_kaiser"])
    frame["in_system"] = frame["system_cluster_source"].isin(["ahrq_system", "corporate_parent"])
    names = frame["health_sys_name"].replace({"N/A": None}).fillna(frame["corp_parent_name"].replace({"N/A": None}))
    frame["system_name"] = names.fillna(frame["hospital_name"])  # unnamed or independent: the hospital's name
    return frame


# ---------------------------------------------------------------- bootstrap

def cluster_draws(frame: pd.DataFrame, cluster: str, stat: Callable[[pd.DataFrame], pd.Series],
                  reps: int = REPS, seed: int = SEED) -> pd.DataFrame:
    """Statistic on `reps` resamples of whole clusters (with replacement); one row per replicate."""
    groups = [g for _, g in frame.groupby(cluster)]
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(reps):
        picks = rng.integers(0, len(groups), size=len(groups))
        draws.append(stat(pd.concat([groups[p] for p in picks], ignore_index=True)))
    return pd.DataFrame(draws)


def shares(frame: pd.DataFrame, column: str, levels: list[str]) -> pd.Series:
    """Share of each level of `column` in frame."""
    return frame[column].value_counts(normalize=True).reindex(levels, fill_value=0.0)


def share_table(frame: pd.DataFrame, column: str, levels: list[str], cluster: str | None,
                reps: int = REPS, seed: int = SEED) -> pd.DataFrame:
    """n, share and 95% percentile interval for each level (no interval if cluster is None)."""
    point = shares(frame, column, levels)
    table = pd.DataFrame({"n": frame[column].value_counts().reindex(levels, fill_value=0), "share": point})
    if cluster is not None and len(frame):
        draws = cluster_draws(frame, cluster, lambda d: shares(d, column, levels), reps, seed)
        table["low"], table["high"] = draws.quantile(0.025), draws.quantile(0.975)
    return table


def agreement(frame: pd.DataFrame) -> pd.Series:
    """Exact + close share among scored cells."""
    return pd.Series({"exact + close": float(frame["category"].isin(["exact", "close"]).mean())})


def direction(frame: pd.DataFrame) -> pd.Series:
    """Median log(H / I) of the chosen pairs and the share with H > I (PLAN.md 7.2)."""
    ratio = np.log(frame["h_rate"].astype(float) / frame["i_rate"].astype(float))
    return pd.Series({"median log(H/I)": float(ratio.median()), "share H > I": float((ratio > 0).mean())})


def stat_with_interval(frame: pd.DataFrame, stat: Callable[[pd.DataFrame], pd.Series], cluster: str,
                       reps: int = REPS, seed: int = SEED) -> pd.DataFrame:
    """Point value and 95% percentile interval of a statistic, resampling clusters."""
    draws = cluster_draws(frame, cluster, stat, reps, seed)
    return pd.DataFrame({"value": stat(frame), "low": draws.quantile(0.025), "high": draws.quantile(0.975)})


# ---------------------------------------------------------------- one match

def scored(cells: pd.DataFrame) -> pd.DataFrame:
    """Cells on both sides with a scored category."""
    return cells[cells["category"].isin(rc.SCORED)]


def summarize(cells: pd.DataFrame, reps: int = REPS) -> dict:
    """Coverage shares, category shares, exact + close, all with system-bootstrap intervals."""
    both = scored(cells)
    return {
        "coverage": share_table(cells, "coverage", COVERAGE, "system", reps),
        "categories": share_table(both, "category", rc.SCORED, "system", reps),
        "agreement": stat_with_interval(both, agreement, "system", reps) if len(both) else None,
        "n_scored": len(both),
        "hospitals": both["ccn"].nunique(),
        "systems": both["system"].nunique(),
    }


def group_table(cells: pd.DataFrame, by: str, cluster: str | None, reps: int = REPS,
                min_hospitals: int = 0) -> pd.DataFrame:
    """Per group: n scored, hospitals, exact + close and the four category shares, with intervals.

    cluster: column resampled for the interval (None: no interval). Groups with fewer than
    min_hospitals hospitals get no interval; groups under SMALL_GROUP scored pairs are flagged.
    """
    rows = []
    for name, group in scored(cells).groupby(by):
        n_hosp = group["ccn"].nunique()
        row = {by: name, "n": len(group), "hospitals": n_hosp}
        row |= {c: float((group["category"] == c).mean()) for c in rc.SCORED}
        row["exact + close"] = float(group["category"].isin(["exact", "close"]).mean())
        if cluster is not None and n_hosp >= min_hospitals:
            draws = cluster_draws(group, cluster, agreement, reps)["exact + close"]
            row["low"], row["high"] = draws.quantile(0.025), draws.quantile(0.975)
        row["flag"] = f"small (n < {SMALL_GROUP})" if len(group) < SMALL_GROUP else ""
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- model

def design(cells: pd.DataFrame, ownership: list[str], merge_labs: bool) -> pd.DataFrame:
    """Model frame: outcome and the five pre-registered predictors (PLAN.md 7.4)."""
    frame = scored(cells).copy()
    frame["agree"] = frame["category"].isin(["exact", "close"]).astype(int)
    frame["group"] = frame["service_group"].replace({"labs": "imaging"}) if merge_labs else frame["service_group"]
    frame["own"] = frame["ownership_group"]
    frame = frame[frame["own"].isin(ownership)]
    return frame


def empty_category(frame: pd.DataFrame, ownership: list[str], merge_labs: bool) -> str | None:
    """Name of the first empty category among the predictors, or None."""
    groups = ["procedures", "imaging", "inpatient"] + ([] if merge_labs else ["labs"])
    for column, levels in (("group", groups), ("own", ownership), ("in_system", [True, False]),
                           ("multi_rate", [True, False])):
        present = set(frame[column])
        for level in levels:
            if level not in present:
                return f"{column} = {level}"
    return None


def fit_logit(frame: pd.DataFrame, ownership: list[str]):
    """Logistic regression with errors clustered by hospital system (PLAN.md 7.4)."""
    import statsmodels.formula.api as smf

    reference = {"procedures": "procedures", "nonprofit": "nonprofit"}
    formula = (f"agree ~ C(group, Treatment('{reference['procedures']}')) "
               f"+ C(own, Treatment('{reference['nonprofit']}')) + C(in_system) + file_gap + C(multi_rate)")
    codes = pd.factorize(frame["system"])[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = smf.logit(formula, data=frame.assign(in_system=frame["in_system"].astype(bool),
                                                     multi_rate=frame["multi_rate"].astype(bool)))
        return model.fit(disp=False, maxiter=200, cov_type="cluster", cov_kwds={"groups": codes})


def model_result(cells: pd.DataFrame, ownership: list[str] = ("nonprofit", "for-profit", "government")) -> dict:
    """Fit the predictors model with the pre-registered fallback (decision 9).

    Empty category or no convergence: merge labs into imaging; still failing: not estimable.
    """
    ownership = list(ownership)
    reasons = []
    for merge_labs in (False, True):
        frame = design(cells, ownership, merge_labs)
        empty = empty_category(frame, ownership, merge_labs)
        if empty:
            reasons.append(f"empty category {empty}" + (" (labs merged into imaging)" if merge_labs else ""))
            continue
        try:
            fit = fit_logit(frame, ownership)
        except Exception as error:  # perfect separation, singular matrix
            reasons.append(f"{type(error).__name__}" + (" (labs merged into imaging)" if merge_labs else ""))
            continue
        if not fit.mle_retvals.get("converged", False) or not np.all(np.isfinite(fit.bse)):
            reasons.append("did not converge" + (" with labs merged into imaging" if merge_labs else " with labs as their own group"))
            continue
        ci = fit.conf_int()
        table = pd.DataFrame({"odds ratio": np.exp(fit.params), "low": np.exp(ci[0]), "high": np.exp(ci[1])})
        return {"estimable": True, "merged_labs": merge_labs, "table": table.drop(index="Intercept"),
                "n": int(fit.nobs), "systems": frame["system"].nunique(), "reasons": reasons}
    return {"estimable": False, "reasons": reasons}


# ---------------------------------------------------------------- matches and checks

def load(match: str = "1344 primary", network: str = "1344", keep_unknown: bool = True,
         window: float = rc.WINDOW_MONTHS, multi_site: bool = False, tolerance: int = 0,
         drop_kaiser_stale: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, set]:
    """Hospital and insurer rows for one match under the primary rules, with the given changes."""
    hospital = rc.hospital_rows(match, keep_unknown_billing=keep_unknown, window_months=window)
    insurer, rate_type_only = rc.insurer_rows(network, exclude_multi_site=multi_site, site_tolerance=tolerance)
    if drop_kaiser_stale:  # S6: Kaiser hospitals (both sides) and stale hospital files
        kaiser = set(hospital_attributes().query("is_kaiser == True")["ccn"])
        hospital = hospital[~hospital["ccn"].isin(kaiser) & ~hospital["is_stale_file"].astype(bool)]
        insurer = insurer[~insurer["ccn"].isin(kaiser)]
        rate_type_only = {c for c in rate_type_only if c[0] not in kaiser}
    return hospital, insurer, rate_type_only


def cells_for(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set,
              pair_rule=rc.closest_pair) -> pd.DataFrame:
    """Scored cells with attributes."""
    cells = rc.score_cells(hospital[["ccn", "code", "rate"]], insurer[["ccn", "code", "rate"]], rate_type_only,
                           pair_rule)
    return attach(cells, hospital, insurer, hospital_attributes())


def keep_pairs(cells: pd.DataFrame, keep: set[tuple[str, str]]) -> pd.DataFrame:
    """Drop cells on both sides that are not in `keep` (pair-level checks S5, S9)."""
    both = cells["category"].isin(rc.SCORED)
    inside = pd.Series([k in keep for k in zip(cells["ccn"], cells["code"])], index=cells.index)
    return cells[~both | inside]


def s5_keep(insurer: pd.DataFrame) -> set[tuple[str, str]]:
    """S5: cells with at least one insurer NPI that is not Trilliant-only."""
    links = cc.kept_links()
    trilliant_only = set(zip(*[links.loc[links["source"] == "Trilliant", c] for c in ("ccn", "npi")]))
    npis = insurer.groupby(["ccn", "code"])["npi"].apply(set)
    return {cell for cell, ns in npis.items() if not all((cell[0], n) in trilliant_only for n in ns)}


def baseline(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set,
             pair_rule=rc.closest_pair) -> pd.DataFrame:
    """200-shuffle chance baseline (seeds 1-200) of exact + close and the tolerance curve."""
    return rc.shuffle_stats(hospital[["ccn", "code", "rate"]], insurer[["ccn", "code", "rate"]], rate_type_only,
                            pair_rule)


# ---------------------------------------------------------------- formatting

def pct(x: float) -> str:
    """A share as a percentage with one decimal."""
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}%"


def interval(low: float, high: float) -> str:
    """A 95% interval as percentages."""
    return "–" if low is None or pd.isna(low) else f"{pct(low)}–{pct(high)}"


def md_table(frame: pd.DataFrame) -> str:
    """A DataFrame as a Markdown table (no index)."""
    head = "| " + " | ".join(map(str, frame.columns)) + " |"
    sep = "|" + "|".join("---" for _ in frame.columns) + "|"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join([head, sep, *body])


def share_rows(table: pd.DataFrame, label: str) -> pd.DataFrame:
    """Rows 'level | n | share | 95% CI' from a share_table."""
    return pd.DataFrame({label: table.index, "n": table["n"].astype(int), "share": table["share"].map(pct),
                         "95% CI": [interval(lo, hi) for lo, hi in zip(table.get("low", [None] * len(table)),
                                                                       table.get("high", [None] * len(table)))]})


def group_rows(table: pd.DataFrame, by: str, label: str) -> pd.DataFrame:
    """Rows for a group_table."""
    low = table["low"] if "low" in table else pd.Series([None] * len(table))
    high = table["high"] if "high" in table else pd.Series([None] * len(table))
    return pd.DataFrame({
        label: table[by], "n pairs": table["n"], "hospitals": table["hospitals"],
        "exact": table["exact"].map(pct), "close": table["close"].map(pct),
        "different": table["different"].map(pct), "very different": table["very different"].map(pct),
        "exact + close": table["exact + close"].map(pct),
        "95% CI": [interval(lo, hi) for lo, hi in zip(low, high)], "flag": table["flag"]})


def model_text(result: dict, label: str) -> str:
    """A model result as Markdown."""
    if not result["estimable"]:
        return f"**{label}:** not estimable ({'; '.join(result['reasons'])})."
    table = result["table"].reset_index().rename(columns={"index": "term"})
    table["odds ratio"] = table["odds ratio"].map(lambda v: f"{v:.2f}")
    table["95% CI (cluster-robust)"] = [f"{lo:.2f}–{hi:.2f}" for lo, hi in zip(table.pop("low"), table.pop("high"))]
    note = " Labs merged into imaging (pre-registered fallback)." if result["merged_labs"] else ""
    return (f"**{label}** (n = {result['n']} pairs, {result['systems']} systems; errors clustered by system).{note}\n\n"
            + md_table(table))


# ---------------------------------------------------------------- exploratory (post-tag, not pre-registered)

def without_system(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set, ccns: set[str]
                   ) -> tuple[pd.DataFrame, pd.DataFrame, set]:
    """Both sides without the given hospitals (used to set one system aside)."""
    return (hospital[~hospital["ccn"].isin(ccns)], insurer[~insurer["ccn"].isin(ccns)],
            {c for c in rate_type_only if c[0] not in ccns})


def exploratory_without(name: str, hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set,
                        reps: int = REPS) -> dict:
    """Primary agreement with one system's hospitals removed, with its interval and its own baseline."""
    attributes = hospital_attributes()
    ccns = set(attributes.loc[attributes["system_name"] == name, "ccn"])
    h, i, rt = without_system(hospital, insurer, rate_type_only, ccns)
    cells = cells_for(h, i, rt)
    both = scored(cells)
    agree = stat_with_interval(both, agreement, "system", reps).loc["exact + close"]
    base = baseline(h, i, rt)["exact_close"]
    paired_before = scored(cells_for(hospital, insurer, rate_type_only))
    return {"system": name, "hospitals removed": len(ccns),
            "removed with pairs": int(paired_before["ccn"].isin(ccns).groupby(paired_before["ccn"]).any().sum()),
            "pairs": len(both), "hospitals": both["ccn"].nunique(),
            "systems": both["system"].nunique(), "agreement": agree, "baseline": base,
            "categories": share_table(both, "category", rc.SCORED, "system", reps)}


def copy_check(hospital_all: pd.DataFrame, bsc: pd.DataFrame, insurer: pd.DataFrame,
               ccns: set[str]) -> pd.DataFrame:
    """Per hospital: codes where its Blue Shield rate equals a 1344 rate to the cent, and where that
    same value is also posted for another payer (counts only).

    hospital_all: the hospital's comparable, non-professional rows for every payer (rate, parent).
    bsc: its primary Blue Shield rows; insurer: 1344 rows.
    """
    rows = []
    for ccn in sorted(ccns):
        hb_rows, ins_rows = bsc[bsc["ccn"] == ccn], insurer[insurer["ccn"] == ccn]
        others = hospital_all[(hospital_all["ccn"] == ccn) & (hospital_all["parent"] != "Blue Shield of California")]
        codes_bsc = sorted(set(hb_rows["code"]))
        identical, shared, payers, parents = 0, 0, set(), set()
        for code in codes_bsc:
            h_vals = set(hb_rows.loc[hb_rows["code"] == code, "rate"].round(2))
            i_vals = set(ins_rows.loc[ins_rows["code"] == code, "rate"].round(2))
            same = h_vals & i_vals
            identical += bool(same)
            other = others[(others["code"] == code) & others["rate"].round(2).isin(same)]
            shared += bool(len(other))
            payers |= set(other["payer"])
            parents |= set(other["parent"])
        rows.append({"ccn": ccn, "codes with a Blue Shield rate": len(codes_bsc),
                     "codes identical to a 1344 rate": identical,
                     "of those, same value posted for another payer": shared,
                     "other payer names with an identical value": len(payers),
                     "their parent companies": "; ".join(sorted(parents))})
    return pd.DataFrame(rows)


def all_payer_rows() -> pd.DataFrame:
    """Every payer's comparable, non-professional hospital rows with parent company (for copy_check)."""
    sys.path.insert(0, str(ROOT / "ingest"))
    import hospital_insurers as hi

    con = rc.hb.connect()
    frame = con.sql("""
        select ccn, code, payer_name, payer_name_raw, plan_name, negotiated_dollar as rate
        from hosp where is_comparable_dollar and coalesce(billing_class, 'unknown') <> 'professional'
    """).df()
    text = [rc.hb.label_text(*r) for r in frame[["payer_name", "payer_name_raw", "plan_name"]].itertuples(index=False)]
    frame["parent"] = [hi.parent_of(t) for t in text]
    frame["payer"] = frame["payer_name"].fillna(frame["payer_name_raw"])
    return frame


# ---------------------------------------------------------------- run

CHECKS: list[tuple[str, str, dict, Callable | None]] = [
    # name, description, load() arguments, pair-level filter (cells, insurer) -> cells
    ("S2", "broader product match (adds HMO/PPO mixes and no product named)", {"match": "1344 S2 broader"}, None),
    ("S3", "strict PPO only", {"match": "1344 S3 strict PPO"}, None),
    ("S4 tighter", "hospital file within 6 months of 2026-12-01", {"window": 6}, None),
    ("S4 looser", "hospital file within 24 months of 2026-12-01", {"window": 24}, None),
    ("S5", "pairs resting only on Trilliant-only NPIs excluded", {}, lambda c, i: keep_pairs(c, s5_keep(i))),
    ("S6", "Kaiser hospitals and stale hospital files excluded", {"drop_kaiser_stale": True}, None),
    ("S7", "hospital rows with unknown billing class excluded", {"keep_unknown": False}, None),
    ("S8", "insurer NPIs at several sites excluded (exact addresses)", {"multi_site": True, "tolerance": 0}, None),
    ("S8b", "as S8, same street within 100 house numbers is one site", {"multi_site": True, "tolerance": 100}, None),
    ("S9", "only pairs whose insurer NPIs are all confirmed by CMS enrollment", {}, "s9"),
]


def check_cells(arguments: dict, pair_filter) -> pd.DataFrame:
    """Scored cells of one sensitivity check."""
    hospital, insurer, rate_type_only = load(**arguments)
    cells = cells_for(hospital, insurer, rate_type_only)
    if pair_filter == "s9":
        status = cc.enrollment_status(cc.kept_links(), cc.enrollment_links())
        return keep_pairs(cells, rc.s9_cells(insurer, hospital, status))
    return pair_filter(cells, insurer) if pair_filter else cells


def check_row(name: str, description: str, cells: pd.DataFrame, reps: int = REPS) -> dict:
    """One row of the sensitivity table: counts, category shares and exact + close with its interval."""
    both = scored(cells)
    agree = stat_with_interval(both, agreement, "system", reps).loc["exact + close"]
    counts = cells["coverage"].value_counts()
    return {"check": name, "what changes": description, "pairs": len(both), "hospitals": both["ccn"].nunique(),
            "hospital only": int(counts.get("hospital only", 0)), "insurer only": int(counts.get("insurer only", 0)),
            **{c: pct(float((both["category"] == c).mean())) for c in rc.SCORED},
            "exact + close": pct(agree["value"]), "95% CI": interval(agree["low"], agree["high"]),
            "flag": f"small (n < {SMALL_GROUP})" if len(both) < SMALL_GROUP else ""}


def targets() -> dict:
    """Analysis targets (system names) from reports/private/targets.json."""
    import json
    if not TARGETS.exists():
        raise FileNotFoundError(f"{TARGETS} is missing: it holds the system names used as analysis targets "
                                "(untracked; see docs/decision_log.md, 2026-12-30)")
    return json.loads(TARGETS.read_text())


def split_sections(text: str) -> list[str]:
    """Markdown split before every heading line, headings kept with their bodies."""
    parts, current = [], []
    for line in text.splitlines(keepends=True):
        if line.startswith("#") and current:
            parts.append("".join(current))
            current = []
        current.append(line)
    if current:
        parts.append("".join(current))
    return parts


def aggregate_copy_check(section: str) -> str:
    """The copy-check table reduced to totals across its hospitals."""
    rows = [line for line in section.splitlines() if re.match(r"\| 05\d{4} \|", line)]
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in rows]
    identical = sum(int(c[2]) for c in cells)
    shared = sum(int(c[3]) for c in cells)
    with_shared = sum(1 for c in cells if int(c[3]) > 0)
    return (f"**Copy check, S4 6-month group** ({len(cells)} hospitals; totals only): {identical} hospital x code "
            f"cells carry a Blue Shield rate identical to a 1344 rate to the cent, at "
            f"{sum(1 for c in cells if int(c[2]) > 0)} hospitals; for {shared} of them, at {with_shared} hospital(s), "
            "the same file posts the same value for another payer.\n\n")


STEP5_NOTE = """## Step 5: causes of mismatches (exploratory, post-tag)

Possible benign causes of the mismatched pairs are in analysis/CAUSES_test_scores.md (aggregates; rules and
labels in docs/decision_log.md, 2026-12-29). A cause is a possible explanation found in the two files, not a
finding that either side is wrong.

- **Rules v1** were pre-written causes that didn't fit the data. They are reported as such, not as a
  performance comparison.
- **Rules v2** were written on a hand-labeled dev half and frozen before being run on the test half.
- **Single labeler:** one person labeled every pair, after seeing rules v2 on the dev half, so agreement shows
  consistency with that person's judgement, not independent correctness. Two checks on 20 blind test rows are
  pending: agreement with an independent model labeler (Cohen's kappa), and the same labeler's blind relabel
  after 7 or more days (intra-rater kappa).
- **Which labels are verifiable from the data and which involve judgment:** insurer_not_price (one insurer
  amount repeated across unrelated services) and drg_single_rate (one insurer amount listed for both DRG 788
  and 807) can be checked directly in the insurer's file. hospital_not_price rests on a measurable comparison
  with the code's statewide median, using a chosen cutoff. uniform_gap (a common ratio across a hospital's
  services) and unsure involve judgment.
- **Known limit of rules v2:** an insurer amount repeated on fewer than 5 codes at one NPI is not recognized as
  a non-price amount.
- **Out-of-sample test** (pre-registered 2026-12-29): frozen rules v2 applied unchanged to each other insurer
  that passes the gate, with a fresh blind-labeled sample.

"""

TIMING_NOTE = """## Timing: date-matched insurer files (exploratory, post-tag)

Each primary pair's hospital rate was re-paired with the Blue Shield 1344 file closest to the hospital file's
date (May–Dec 2026 files; conditions logged before any file was read; analysis/TIMING_blue_shield.md).

- **Date-matched files raise exact matches from 12 to 69 pairs**, so timing explains many of the small gaps.
- **76 of the 77 "different" pairs are unchanged**, so the uniform gaps are not explained by 2026 timing.
- **The overall difference in exact + close is inconclusive:** +4.3 points, 95% CI −9.9 to +29.1.
- Exploratory, not pre-registered.

"""


def public_version(text: str) -> str:
    """RESULTS without system or hospital names: by-system section and named exploratory items withheld."""
    out = []
    for section in split_sections(text):
        heading = section.splitlines()[0]
        if heading.startswith("## 6. By hospital system"):
            out.append(heading + "\n\n" + WITHHELD + " Descriptive only, never a ranking.\n\n")
        elif heading.startswith("### Exploratory, not pre-registered: without "):
            out.append("### Exploratory, not pre-registered: agreement without one system, and a copy check "
                       "(post-tag; docs/decision_log.md, 2026-12-29)\n\n"
                       "**Agreement without one system:** " + WITHHELD + "\n\n" + aggregate_copy_check(section))
        elif heading.startswith("## 11. Reading these numbers"):
            out.append(STEP5_NOTE + TIMING_NOTE + section)
        else:
            out.append(section)
    return "".join(out)


def named_entities() -> list[str]:
    """Hospital and system names of the sample, for the public-file check."""
    attributes = hospital_attributes()
    names = set(attributes["hospital_name"].dropna()) | set(attributes["system_name"].dropna())
    return sorted(n for n in names if len(n) > 4)


def check_public(text: str, names: list[str]) -> list[str]:
    """Names or CCNs left in a public text (empty list when clean)."""
    upper = text.upper()
    found = [n for n in names if n.upper() in upper]
    found += sorted(set(re.findall(r"\b05\d{4}\b", text)))
    return found


def write_public(private: Path = OUT, public: Path = PUBLIC_OUT) -> None:
    """Write the aggregate-only RESULTS; refuse if any name or CCN is left."""
    text = public_version(private.read_text())
    left = check_public(text, named_entities())
    if left:
        raise ValueError(f"public RESULTS would name {len(left)} hospitals, systems or CCNs; not written")
    public.write_text(text)


def main() -> None:
    """Compute every pre-registered Blue Shield result and write RESULTS_blue_shield.md."""
    out: list[str] = []
    hospital, insurer, rate_type_only = load()
    cells = cells_for(hospital, insurer, rate_type_only)
    primary = summarize(cells)
    both = scored(cells)
    systems = dict(zip(cells["ccn"], cells["system"]))
    print(f"primary: {primary['n_scored']} pairs, {primary['hospitals']} hospitals", flush=True)

    base = baseline(hospital, insurer, rate_type_only)
    real = float(primary["agreement"].loc["exact + close", "value"])
    dir_table = stat_with_interval(both, direction, "system")
    curve = rc.tolerance_curve(cells)
    curve_ci = rc.bootstrap_curve(cells, systems, reps=REPS)
    print("baseline, direction and curve done", flush=True)

    s1_cells = cells_for(hospital, insurer, rate_type_only, rc.median_pair)
    s1 = summarize(s1_cells)
    s1_base = baseline(hospital, insurer, rate_type_only, rc.median_pair)["exact_close"]

    by_group = group_table(cells, "service_group", "system")
    by_system = group_table(cells, "system_name", "ccn", min_hospitals=MIN_HOSPITALS_FOR_INTERVAL)
    safety = group_table(cells.assign(group=cells["is_safety_net"].map({True: "safety-net", False: "not safety-net"})
                                      .fillna("unknown")), "group", "system")
    rural = group_table(cells.assign(group=cells["is_rural"].map({True: "rural", False: "urban"})
                                     .fillna("unknown")), "group", "system")
    kaiser_pairs = int(both["is_kaiser"].fillna(False).astype(bool).sum())
    print("groups done", flush=True)

    n_hosp = primary["hospitals"]
    gov_reason = GOVERNMENT_EMPTY.format(n=n_hosp)
    primary_model = model_result(cells)
    s1_model = model_result(s1_cells)
    exploratory = model_result(cells, ownership=["nonprofit", "for-profit"])

    check_rows = [check_row("Primary", "closest pair, 1344 vs. PPO + EPO + PPO/EPO rows", cells),
                  check_row("S1", "median pair instead of closest pair", s1_cells)]
    check_cells_by_name = {}
    for name, description, arguments, pair_filter in CHECKS:
        check_cells_by_name[name] = check_cells(arguments, pair_filter)
        check_rows.append(check_row(name, description, check_cells_by_name[name]))
        print(f"{name} done", flush=True)
    s2_model = model_result(check_cells_by_name["S2"])
    r1_h, r1_i, r1_rt = load(match="1341 R1 HMO", network="1341")
    r1_cells = cells_for(r1_h, r1_i, r1_rt)
    r1_row = check_row("R1", "1341 HMO network vs. hospital HMO rows (replication, never pooled)", r1_cells)

    # ------------------------------------------------------------ exploratory (post-tag)
    largest = targets()["largest_system"]
    no_largest = exploratory_without(largest, hospital, insurer, rate_type_only)
    s4_hospitals = set(scored(check_cells_by_name["S4 tighter"])["ccn"])
    s4_h, _, _ = load(window=6)
    copies = copy_check(all_payer_rows(), s4_h, insurer, s4_hospitals)
    print("exploratory done", flush=True)

    # ------------------------------------------------------------ write
    agree = primary["agreement"].loc["exact + close"]
    cov = primary["coverage"]
    cat = primary["categories"]
    headline = pd.DataFrame([
        ("Coverage (hospital x code cells)", f"{int(cov['n'].sum())} cells: {cov.loc['both sides', 'n']} both sides, "
         f"{cov.loc['hospital only', 'n']} hospital only, {cov.loc['insurer only', 'n']} insurer only, "
         f"{cov.loc['rate-type mismatch', 'n']} rate-type mismatch", "section 2"),
        ("Pairs on both sides (scored)", f"{primary['n_scored']}", f"{n_hosp} hospitals, {primary['systems']} systems"),
        ("Exact", f"{pct(cat.loc['exact', 'share'])} (n = {cat.loc['exact', 'n']})", interval(cat.loc['exact', 'low'], cat.loc['exact', 'high'])),
        ("Close", f"{pct(cat.loc['close', 'share'])} (n = {cat.loc['close', 'n']})", interval(cat.loc['close', 'low'], cat.loc['close', 'high'])),
        ("Different", f"{pct(cat.loc['different', 'share'])} (n = {cat.loc['different', 'n']})", interval(cat.loc['different', 'low'], cat.loc['different', 'high'])),
        ("Very different", f"{pct(cat.loc['very different', 'share'])} (n = {cat.loc['very different', 'n']})", interval(cat.loc['very different', 'low'], cat.loc['very different', 'high'])),
        ("Agreement (exact + close)", f"{pct(agree['value'])} (n = {int(both['category'].isin(['exact', 'close']).sum())} of {len(both)})", interval(agree['low'], agree['high'])),
        ("Chance baseline (200 shuffles)", f"{pct(base['exact_close'].mean())}", f"95% range {interval(base['exact_close'].quantile(0.025), base['exact_close'].quantile(0.975))}"),
        ("Agreement above chance", f"{100 * (real - base['exact_close'].mean()):.1f} points", "real share minus baseline mean"),
        ("Median log(H/I)", f"{dir_table.loc['median log(H/I)', 'value']:.3f} (H/I = {math.exp(dir_table.loc['median log(H/I)', 'value']):.3f})",
         f"{dir_table.loc['median log(H/I)', 'low']:.3f} to {dir_table.loc['median log(H/I)', 'high']:.3f}"),
    ], columns=["Measure", "Value", "95% CI (system bootstrap)"])

    out.append("# Blue Shield of California: insurer vs. hospital negotiated rates (results)\n")
    out.append("Computed exactly as analysis/PLAN.md at tag `preregistration-v1`, with the post-tag deviations listed "
               "at the end (all decided before any result was computed; docs/decision_log.md, 2026-12-29). "
               "Insurer file: network 1344 PPO SG DMHC, TOC 2026-12-01. Hospital side: the 200-hospital model sample, "
               "12 services. Every share shows its n; 95% intervals come from 2,000 bootstrap replicates resampling "
               "hospital systems (seed 20261221). A negotiated rate is not what a patient pays.\n")
    out.append("## 1. Headline (primary match, closest pair)\n")
    out.append(md_table(headline) + "\n")
    out.append("## 2. Coverage, all cells (hospital x code)\n")
    out.append(md_table(share_rows(cov, "coverage")) + "\n")
    out.append(f"Cells in all: {int(cov['n'].sum())}. \"Hospital only\" and \"insurer only\" are cells with a qualifying "
               "dollar rate in one source; \"rate-type mismatch\" cells have a hospital dollar rate but only per diem or "
               "percentage insurer rates. Neither enters the agreement shares (PLAN.md section 5).\n")
    out.append("## 3. Agreement categories, pairs on both sides\n")
    out.append(md_table(share_rows(cat, "category")) + "\n")
    out.append("## 4. Direction\n")
    out.append(md_table(pd.DataFrame({
        "measure": ["median log(H/I)", "share of pairs with H > I"],
        "value": [f"{dir_table.loc['median log(H/I)', 'value']:.3f}", pct(dir_table.loc['share H > I', 'value'])],
        "95% CI": [f"{dir_table.loc['median log(H/I)', 'low']:.3f} to {dir_table.loc['median log(H/I)', 'high']:.3f}",
                   interval(dir_table.loc['share H > I', 'low'], dir_table.loc['share H > I', 'high'])],
        "n": [len(both), len(both)]})) + "\n")
    out.append("## 5. By service group\n")
    out.append(md_table(group_rows(by_group, "service_group", "service group")) + "\n")
    out.append("## 6. By hospital system (descriptive, not a ranking)\n")
    out.append("This view is descriptive, not a ranking: it shows where the two disclosures agree, not which system "
               "prices better or worse, and it does not say either party is wrong. Systems are listed by name. "
               f"Intervals resample the system's hospitals and are given only for systems with "
               f"{MIN_HOSPITALS_FOR_INTERVAL} or more hospitals in the pairs (post-tag deviation); every system "
               f"here has fewer than {SMALL_GROUP} pairs unless shown otherwise.\n")
    out.append(md_table(group_rows(by_system.sort_values("system_name"), "system_name", "system")) + "\n")
    out.append("## 7. Safety-net, rural and Kaiser hospitals (reported separately)\n")
    out.append(md_table(group_rows(safety, "group", "safety-net status")) + "\n")
    out.append(md_table(group_rows(rural, "group", "rural status")) + "\n")
    if set(rural["group"]) == {"urban"}:
        out.append("No rural hospital has a primary pair, so rural hospitals cannot be reported separately here.\n")
    out.append(f"Kaiser hospitals: {kaiser_pairs} pairs on both sides (none expected; PLAN.md section 12).\n")
    out.append("## 8. Tolerance curve (secondary)\n")
    tc = pd.DataFrame({
        "within": [f"{t:.1%}" for t in rc.TOLERANCES],
        "share of pairs": [pct(curve[t]) for t in rc.TOLERANCES],
        "95% CI": [interval(curve_ci.loc[t, "low"], curve_ci.loc[t, "high"]) for t in rc.TOLERANCES],
        "chance baseline (mean)": [pct(base[t].mean()) for t in rc.TOLERANCES],
        "baseline 95% range": [interval(base[t].quantile(0.025), base[t].quantile(0.975)) for t in rc.TOLERANCES],
        "n": [len(both)] * len(rc.TOLERANCES)})
    out.append(md_table(tc) + "\n")
    out.append("## 9. Predictors model\n")
    out.append(f"**Primary:** {gov_reason}" + (f" — {'; '.join(primary_model['reasons'])}." if not primary_model["estimable"] else "") + "\n")
    if primary_model["estimable"]:
        out.append("Note: the primary model was estimable; see the table below.\n\n" + model_text(primary_model, "Primary") + "\n")
    out.append(f"**S1 (median pair):** {gov_reason}" + (f" — {'; '.join(s1_model['reasons'])}." if not s1_model["estimable"] else "") + "\n")
    out.append(model_text(s2_model, "S2 (broader product match), pre-registered") + "\n")
    out.append("### Exploratory, not pre-registered\n")
    out.append("Added after the tag (docs/decision_log.md, 2026-12-29), before any result was computed: the primary "
               "model with ownership coded nonprofit vs. for-profit, because no government-owned hospital has a pair. "
               "Not part of the headline.\n")
    out.append(model_text(exploratory, "Exploratory primary model (nonprofit vs. for-profit)") + "\n")
    out.append(f"### Exploratory, not pre-registered: without {largest}, and a copy check (post-tag; docs/decision_log.md, 2026-12-29)\n")
    np_agree, np_base = no_largest["agreement"], no_largest["baseline"]
    out.append(f"**Primary agreement without {largest}** (all {no_largest['hospitals removed']} {largest} hospitals in the "
               f"200-hospital sample removed from both sides; {no_largest['removed with pairs']} of them had scored pairs). Not part of the headline.\n")
    out.append(md_table(pd.DataFrame([
        ("Pairs scored", f"{no_largest['pairs']} ({no_largest['hospitals']} hospitals, {no_largest['systems']} systems)", ""),
        ("Agreement (exact + close)", pct(np_agree["value"]), interval(np_agree["low"], np_agree["high"])),
        (f"Chance baseline (200 shuffles, same rule, without {largest})", pct(np_base.mean()),
         f"95% range {interval(np_base.quantile(0.025), np_base.quantile(0.975))}"),
        ("Agreement above chance", f"{100 * (np_agree['value'] - np_base.mean()):.1f} points", ""),
    ], columns=["Measure", "Value", "95% CI"])) + "\n")
    out.append(md_table(share_rows(no_largest["categories"], "category")) + "\n")
    out.append(f"**Copy check, S4 6-month group** ({len(s4_hospitals)} hospitals whose file is within 6 months of "
               "2026-12-01; counts only). For each hospital: codes where its Blue Shield (primary-matched) rate equals "
               "a 1344 rate to the cent, and how many of those identical values the same file also posts for another "
               "payer. An identical value posted for several payers can be a shared fee schedule or a rate copied "
               "across payer lines; this check does not say which.\n")
    out.append(md_table(copies) + "\n")
    out.append("## 10. Sensitivity checks and replication (each reported separately, never pooled)\n")
    out.append(md_table(pd.DataFrame(check_rows + [r1_row])) + "\n")
    out.append(f"S1 chance baseline (median pair, 200 shuffles): mean {pct(s1_base.mean())}, 95% range "
               f"{interval(s1_base.quantile(0.025), s1_base.quantile(0.975))}; S1 agreement above chance "
               f"{100 * (float(s1['agreement'].loc['exact + close', 'value']) - s1_base.mean()):.1f} points. "
               "S10 applies to Anthem only. Coverage counts in the table are cells (hospital x code).\n")
    out.append("## 11. Reading these numbers (PLAN.md sections 9 and 11)\n")
    out.append("- A negotiated rate is not a patient's cost.\n"
               "- A pair outside the exact and close bands is a disagreement between two disclosures, not evidence that "
               "either side is wrong or acting in bad faith. Possible benign causes are dates, plan or product, units "
               "(per diem vs. case rate), billing class, setting, modifiers, bundling, and two insurer rate sets in one "
               "cell. Causes are classified in Step 5; until then every disagreement's cause is \"not yet classified\".\n"
               "- The closest-pair rule leans toward agreement where a side lists many rates; S1 (median pair) and the "
               "chance baseline show how much.\n"
               "- No hospital or system is ranked on agreement or price. The by-system table is descriptive.\n"
               "- Intervals are 95% percentile intervals; no p-values (decision 10).\n")
    out.append("## 12. Post-tag deviations (all decided before any result was computed)\n")
    out.append("1. By hospital system: the bootstrap resamples the system's hospitals; intervals only for systems with 5 "
               "or more hospitals in the pairs.\n2. Groups with fewer than 50 scored pairs are flagged; n is shown "
               "next to every share.\n3. File-age gap of a cell with rates from several price files: the mean gap "
               "across those files, for every pair rule.\n4. Exploratory primary model with ownership nonprofit vs. "
               "for-profit (labeled above, never in the headline).\n")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(out))
    write_public()
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    if sys.argv[1:] == ["public"]:
        write_public()
    else:
        main()
