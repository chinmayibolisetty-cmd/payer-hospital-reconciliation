"""Insurer-vs-hospital rate pairs, agreement categories, hand-check keys and dry runs.

Implements analysis/PLAN.md. Before the `preregistration-v1` tag this module is used only to
  * write the hand-check file (matching keys only, no rate columns),
  * run the synthetic dry run (made-up rates with a known mix of categories),
  * run the shuffled dry run (insurer rates moved to other hospitals within each code).
No function here prints real agreement.

Usage:
  python analysis/reconcile.py handcheck
  python analysis/reconcile.py dryrun
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))
import hospital_bsc as hb  # noqa: E402

TIC_DIR = ROOT / "data" / "interim" / "tic"
INVENTORY = ROOT / "data" / "interim" / "tic_inventory.parquet"
NPI_FILE = ROOT / "data" / "interim" / "npi_validated.parquet"
HANDCHECK_FILE = ROOT / "analysis" / "handcheck_keys.csv"

TOC_DATE = pd.Timestamp("2026-12-01")  # insurer file date (Blue Shield TOC)
WINDOW_MONTHS = 12  # PLAN.md decision 6: hospital file within 12 months of the TOC date
DAYS_PER_MONTH = 30.44
EXACT_DOLLARS = 1.0  # PLAN.md section 5: exact = within $1 ...
EXACT_SHARE = 0.005  # ... or within 0.5% of the insurer rate (decision 7)
SEED = 20261221  # fixed seed for every random draw before the tag
HANDCHECK_N = 50
# Hand-check draws: round 1 used SEED (analysis/handcheck_round1.csv); round 2 uses a new seed.
HANDCHECK_SEED = 20261222
COMPONENT_MODIFIERS = {"26", "TC"}  # decision 4: professional / technical component rows leave the pairs

# Campus rules (hand check round 1). A CCN can cover several campuses; hospital plan names may
# carry a campus tag and insurer NPIs may be registered at another campus. Only rows of the
# CCN's named campus are paired: untagged rows and rows tagged keep_tag stay; rows tagged with
# a drop tag and insurer rows for drop_npis leave the pairs.
CAMPUS_RULES: dict[str, dict] = {
    # Emanate Health Inter-Community Hospital (ICH, Covina). QVH = Queen of the Valley campus,
    # West Covina; NPI 1063441293 is registered at 1115 S Sunset Ave, West Covina.
    "050382": {"keep_tag": "ich", "drop_tags": {"qvh"}, "drop_npis": {"1063441293"}},
}

SERVICE_GROUP = {
    "29881": "procedures", "45378": "procedures", "66984": "procedures",
    "70553": "imaging", "73721": "imaging", "74177": "imaging", "77067": "imaging",
    "80053": "labs", "85025": "labs",
    "470": "inpatient", "788": "inpatient", "807": "inpatient",
}
DRGS = {"470", "788", "807"}
SCORED = ["exact", "close", "different", "very different"]


# ---------------------------------------------------------------- categories

def classify(h: float, i: float) -> str:
    """Agreement category of one hospital rate H and one insurer rate I (ratio r = H / I)."""
    if abs(h - i) <= EXACT_DOLLARS or abs(h - i) <= EXACT_SHARE * i:
        return "exact"
    r = h / i
    if 0.9 <= r <= 1.1:
        return "close"
    if 0.5 <= r <= 1.5:
        return "different"
    return "very different"


def closest_pair(hospital: list[float], insurer: list[float]) -> tuple[float, float]:
    """The (H, I) pair with the smallest abs(log H/I): the primary pair rule."""
    return min(((h, i) for h in hospital for i in insurer), key=lambda p: abs(math.log(p[0] / p[1])))


def median_pair(hospital: list[float], insurer: list[float]) -> tuple[float, float]:
    """Median hospital rate vs. median insurer rate: sensitivity check S1."""
    return float(np.median(hospital)), float(np.median(insurer))


def score_cells(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set[tuple[str, str]],
                pair_rule=closest_pair) -> pd.DataFrame:
    """One row per hospital x code cell with its category.

    hospital, insurer: columns ccn, code, rate (dollar rates that passed the matching rules).
    rate_type_only: insurer cells whose institutional rates are all per diem or percentage.
    """
    h = hospital.groupby(["ccn", "code"])["rate"].apply(list)
    i = insurer.groupby(["ccn", "code"])["rate"].apply(list)
    rows = []
    for cell in sorted(set(h.index) | set(i.index) | (rate_type_only & set(h.index))):
        hs, ins = h.get(cell), i.get(cell)
        if hs is not None and ins is not None:
            category = classify(*pair_rule(hs, ins))
        elif hs is not None and cell in rate_type_only:
            category = "rate-type mismatch"
        else:
            category = "hospital only" if hs is not None else "insurer only"
        rows.append({"ccn": cell[0], "code": cell[1], "category": category,
                     "n_hospital": len(hs or []), "n_insurer": len(ins or [])})
    return pd.DataFrame(rows)


def agreement_shares(cells: pd.DataFrame) -> pd.Series:
    """Shares of the four scored categories among cells on both sides."""
    scored = cells[cells["category"].isin(SCORED)]
    return scored["category"].value_counts(normalize=True).reindex(SCORED, fill_value=0.0)


def bootstrap_shares(cells: pd.DataFrame, systems: dict[str, str], reps: int = 2000,
                     seed: int = SEED) -> pd.DataFrame:
    """95% percentile intervals of the scored shares, resampling hospital systems (PLAN.md 7.3)."""
    scored = cells[cells["category"].isin(SCORED)].assign(system=lambda d: d["ccn"].map(systems).fillna(d["ccn"]))
    groups = {s: g for s, g in scored.groupby("system")}
    keys = list(groups)
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(reps):
        sample = pd.concat([groups[k] for k in rng.choice(keys, size=len(keys), replace=True)])
        draws.append(agreement_shares(sample))
    draws = pd.DataFrame(draws)
    return pd.DataFrame({"low": draws.quantile(0.025), "high": draws.quantile(0.975)})


# ---------------------------------------------------------------- real inputs (keys and rates)

def extract_path(network: str) -> Path:
    """The extracted Parquet for a network (the file named in data/MANIFEST.md)."""
    return next(TIC_DIR.glob(f"2026-12-01_{network}-*.parquet"))


def insurer_rows(network: str = "1344") -> tuple[pd.DataFrame, set[tuple[str, str]]]:
    """Insurer rows passing the primary rules, and the rate-type-only cells.

    Rules: institutional; setting by code type; no 26/TC modifier; not expired.
    Scored rows are dollar rates (negotiated, fee schedule); per diem and percentage
    cells are returned separately as rate-type mismatches.
    """
    frame = pd.read_parquet(extract_path(network))
    frame = frame[frame["billing_class"] == "institutional"].copy()
    drg = frame["billing_code"].isin(DRGS)
    setting_ok = (drg & frame["setting"].isin(["inpatient", "both"])) | (~drg & frame["setting"].isin(["outpatient", "both"]))
    modifiers = frame["billing_code_modifier"].fillna("").str.split(",")
    no_component = ~modifiers.apply(lambda m: bool(COMPONENT_MODIFIERS & set(m)))
    expires = pd.to_datetime(frame["expiration_date"], errors="coerce")
    not_expired = expires.isna() | (expires >= TOC_DATE) | frame["expiration_date"].eq("9999-12-31")
    other_campus = frame.apply(lambda r: r["npi"] in CAMPUS_RULES.get(r["ccn"], {}).get("drop_npis", set()), axis=1)
    frame = frame[setting_ok & no_component & not_expired & ~other_campus].rename(
        columns={"billing_code": "code", "negotiated_rate": "rate"})
    dollar = frame[frame["negotiated_type"].isin(hb.DOLLAR_TYPES)]
    other = frame[~frame["negotiated_type"].isin(hb.DOLLAR_TYPES)]
    rate_type_only = set(zip(other["ccn"], other["code"])) - set(zip(dollar["ccn"], dollar["code"]))
    return dollar, rate_type_only


def setting_allowed(code: str, setting: str | None) -> bool:
    """Decision 3, applied to every row on both sides: DRGs inpatient or both, CPT outpatient or both."""
    return setting in (("inpatient", "both") if code in DRGS else ("outpatient", "both"))


def campus_dropped(ccn: str, plan_name: str | None) -> bool:
    """True if a hospital row is tagged with another campus of its CCN (CAMPUS_RULES)."""
    rule = CAMPUS_RULES.get(ccn)
    if rule is None or plan_name is None:
        return False
    words = set(re.findall(r"[a-z]+", str(plan_name).lower()))
    return bool(words & rule["drop_tags"])


def hospital_rows(match: str = "1344 primary", keep_unknown_billing: bool = True) -> pd.DataFrame:
    """Hospital Blue Shield rows passing the primary rules, with keys and the dollar rate.

    Rules: Blue Shield of California; product in the match set; is_comparable_dollar; not
    professional (unknown kept unless S7); file within the date window.
    """
    con = hb.connect()
    frame = con.sql("""
        select ccn, code, payer_name, payer_name_raw, plan_name, line_of_business, billing_class,
               setting, methodology, mrf_effective_date, is_comparable_dollar, is_stale_file,
               negotiated_dollar as rate
        from hosp
    """).df()
    text = [hb.label_text(*r) for r in frame[["payer_name", "payer_name_raw", "plan_name"]].itertuples(index=False)]
    frame = frame[[hb.is_blue_shield(t) for t in text]].copy()
    labels = [hb.classify(hb.label_text(a, b, c), lob) for a, b, c, lob in
              frame[["payer_name", "payer_name_raw", "plan_name", "line_of_business"]].itertuples(index=False)]
    frame["product"] = [p for p, _ in labels]
    frame["group"] = [hb.match_group(p, r) for p, r in labels]
    gap = (pd.to_datetime(frame["mrf_effective_date"]) - TOC_DATE).dt.days.abs() / DAYS_PER_MONTH
    keep = (frame["group"].isin(hb.MATCHES[match]) & frame["is_comparable_dollar"].astype(bool)
            & (frame["billing_class"] != "professional") & (gap <= WINDOW_MONTHS))
    keep &= np.array([setting_allowed(c, st) for c, st in zip(frame["code"], frame["setting"])], dtype=bool)
    keep &= np.array([not campus_dropped(c, pn) for c, pn in zip(frame["ccn"], frame["plan_name"])], dtype=bool)
    if not keep_unknown_billing:
        keep &= frame["billing_class"].notna()
    return frame[keep]


def hospital_table() -> pd.DataFrame:
    """Sample hospitals with system cluster and name."""
    return pd.read_parquet(hb.EXPORTS / "analysis_hospitals.parquet",
                           columns=["ccn", "hospital_name", "system_cluster_id", "is_kaiser"])


MATCH_NETWORK = {"1344 primary": "1344", "1344 S2 broader": "1344", "1344 S3 strict PPO": "1344", "1341 R1 HMO": "1341"}


def coverage_counts() -> pd.DataFrame:
    """Cells on both sides, hospital only, insurer only, under all matching rules (counts only)."""
    rows = []
    for match, network in MATCH_NETWORK.items():
        insurer, rate_type_only = insurer_rows(network)
        hospital = hospital_rows(match)
        i, h = set(zip(insurer["ccn"], insurer["code"])), set(zip(hospital["ccn"], hospital["code"]))
        rows.append({"match": match, "both": len(i & h), "hospital only": len(h - i), "insurer only": len(i - h),
                     "hospitals on both": len({c for c, _ in i & h}),
                     "rate-type mismatch": len((rate_type_only & h) - i)})
    return pd.DataFrame(rows).set_index("match")


# ---------------------------------------------------------------- hand check (keys only)

def stratified_draw(cells: pd.DataFrame, n: int = HANDCHECK_N, seed: int = SEED) -> pd.DataFrame:
    """n cells, allocated to service groups in proportion to their size, spread over systems.

    Within a service group, systems are visited in a random order (fixed seed) and one cell
    is taken from each in turn, so no single system dominates the draw.
    """
    rng = np.random.default_rng(seed)
    sizes = cells["service_group"].value_counts().sort_index()
    quota = (sizes / sizes.sum() * n).round().astype(int)
    quota[quota.idxmax()] += n - quota.sum()  # rounding remainder to the largest group
    picked = []
    for group, k in quota.items():
        pool = cells[cells["service_group"] == group].sample(frac=1, random_state=int(rng.integers(1 << 31)))
        by_system = [g for _, g in pool.groupby("system", sort=False)]
        order = rng.permutation(len(by_system))
        queues = [list(by_system[j].index) for j in order]
        chosen: list = []
        while len(chosen) < k and any(queues):
            for q in queues:
                if q and len(chosen) < k:
                    chosen.append(q.pop(0))
        picked += chosen
    return cells.loc[picked]


def join_distinct(values: pd.Series) -> str:
    """Distinct non-empty values as one '; '-joined string."""
    return "; ".join(sorted({str(v) for v in values if pd.notna(v) and str(v) != ""}))


def handcheck(out: Path = HANDCHECK_FILE, seed: int = HANDCHECK_SEED) -> pd.DataFrame:
    """Write 50 primary pairs with matching keys only. No rate column is selected."""
    insurer, _ = insurer_rows("1344")
    hospital = hospital_rows("1344 primary")
    both = set(zip(insurer["ccn"], insurer["code"])) & set(zip(hospital["ccn"], hospital["code"]))
    hospitals = hospital_table().set_index("ccn")
    cells = pd.DataFrame(sorted(both), columns=["ccn", "code"])
    cells["service_group"] = cells["code"].map(SERVICE_GROUP)
    cells["system"] = cells["ccn"].map(hospitals["system_cluster_id"]).fillna(cells["ccn"])
    draw = stratified_draw(cells, seed=seed)

    npi_names = pd.read_parquet(NPI_FILE, columns=["npi", "org_name"]).drop_duplicates("npi").set_index("npi")["org_name"]
    inventory = pd.read_parquet(INVENTORY, columns=["network_id", "network_name"]).dropna().drop_duplicates("network_id")
    network_name = dict(zip(inventory["network_id"], inventory["network_name"]))
    ins = insurer.drop(columns=["rate"])
    hos = hospital.drop(columns=["rate"])
    rows = []
    for cell in draw.itertuples(index=False):
        i = ins[(ins["ccn"] == cell.ccn) & (ins["code"] == cell.code)]
        h = hos[(hos["ccn"] == cell.ccn) & (hos["code"] == cell.code)]
        rows.append({
            "ccn": cell.ccn,
            "hospital_name": hospitals.loc[cell.ccn, "hospital_name"],
            "system": cell.system,
            "service_group": cell.service_group,
            "code": cell.code,
            "insurer_network": network_name.get("1344", "1344"),
            "insurer_npi": join_distinct(i["npi"]),
            "nppes_name": join_distinct(i["npi"].map(npi_names)),
            "insurer_tin": join_distinct(i["tin"]),
            "insurer_negotiated_type": join_distinct(i["negotiated_type"]),
            "insurer_setting": join_distinct(i["setting"]),
            "insurer_billing_class": join_distinct(i["billing_class"]),
            "insurer_modifier": join_distinct(i["billing_code_modifier"]),
            "insurer_file_date": join_distinct(i["file_date"]),
            "insurer_expiration": join_distinct(i["expiration_date"]),
            "hospital_payer_name": join_distinct(h["payer_name"]),
            "hospital_plan_name": join_distinct(h["plan_name"]),
            "hospital_product_mapping": join_distinct(h["group"]),
            "hospital_setting": join_distinct(h["setting"]),
            "hospital_billing_class": join_distinct(h["billing_class"].fillna("unknown")),
            "hospital_methodology": join_distinct(h["methodology"]),
            "hospital_file_date": join_distinct(pd.to_datetime(h["mrf_effective_date"]).dt.date),
            "n_insurer_rows": len(i),
            "n_hospital_rows": len(h),
            "key_ok": "",
            "note": "",
        })
    frame = pd.DataFrame(rows)
    assert not any("rate" == c or c.endswith("_rate") or "dollar" in c for c in frame.columns)
    frame.to_csv(out, index=False)
    return frame


# ---------------------------------------------------------------- dry runs

SYNTHETIC_MIX = {"exact": 0.30, "close": 0.25, "different": 0.25, "very different": 0.20}
SYNTHETIC_TOLERANCE = 0.01  # recovered shares must be within 1 percentage point of the mix
SYNTHETIC_CELLS = 2000


def synthetic_rate(category: str, i: float, rng: np.random.Generator) -> float:
    """A hospital rate H that falls in `category` against insurer rate I, away from band edges."""
    ranges = {"exact": (0.999, 1.001), "close": (0.93, 1.07), "different": (0.6, 0.85),
              "very different": (0.2, 0.4)}
    low, high = ranges[category]
    ratio = rng.uniform(low, high)
    if category == "close":  # keep clear of the exact band (within 0.5%)
        ratio = rng.uniform(0.93, 0.99) if rng.random() < 0.5 else rng.uniform(1.01, 1.07)
    if category in ("different", "very different") and rng.random() < 0.5:
        ratio = {"different": rng.uniform(1.15, 1.45), "very different": rng.uniform(1.7, 3.0)}[category]
    return i * ratio


def synthetic_data(seed: int = SEED) -> tuple[pd.DataFrame, pd.DataFrame, set, pd.Series, dict]:
    """Synthetic hospital and insurer tables with a known category mix.

    Every scored cell has one 'true' pair; a third also get decoy rates far from both sides
    (ratio > 3 from the true pair), so the closest-pair rule must find the true pair. Cells on
    one side only and rate-type-only cells are added and must not enter the shares.
    """
    rng = np.random.default_rng(seed)
    categories = rng.choice(list(SYNTHETIC_MIX), size=SYNTHETIC_CELLS, p=list(SYNTHETIC_MIX.values()))
    hospital, insurer = [], []
    for n, category in enumerate(categories):
        ccn, code = f"S{n // 12:04d}", list(SERVICE_GROUP)[n % 12]
        i = float(rng.uniform(50, 40000))
        h = synthetic_rate(category, i, rng)
        hospital.append((ccn, code, h))
        insurer.append((ccn, code, i))
        if rng.random() < 1 / 3:  # decoys: far from both true rates
            hospital.append((ccn, code, max(h, i) * rng.uniform(8, 12)))
            insurer.append((ccn, code, min(h, i) / rng.uniform(8, 12)))
    for n in range(100):
        hospital.append((f"H{n:03d}", "85025", 20.0))
        insurer.append((f"I{n:03d}", "85025", 20.0))
    rate_type_only = {(f"R{n:03d}", "470") for n in range(50)}
    hospital += [(c, k, 30000.0) for c, k in rate_type_only]
    expected = pd.Series(categories).value_counts(normalize=True).reindex(SCORED, fill_value=0.0)
    systems = {f"S{n:04d}": f"SYS{n % 40}" for n in range(SYNTHETIC_CELLS // 12 + 1)}
    cols = ["ccn", "code", "rate"]
    return pd.DataFrame(hospital, columns=cols), pd.DataFrame(insurer, columns=cols), rate_type_only, expected, systems


def synthetic_dry_run() -> tuple[bool, pd.Series, pd.Series]:
    """Score the synthetic data; pass if every share is within tolerance and side counts are right."""
    hospital, insurer, rate_type_only, expected, systems = synthetic_data()
    cells = score_cells(hospital, insurer, rate_type_only)
    recovered = agreement_shares(cells)
    counts = cells["category"].value_counts()
    ok = ((recovered - expected).abs() <= SYNTHETIC_TOLERANCE).all()
    ok &= counts.get("hospital only", 0) == 100 and counts.get("insurer only", 0) == 100
    ok &= counts.get("rate-type mismatch", 0) == 50
    intervals = bootstrap_shares(cells, systems, reps=200)
    ok &= bool(((intervals["low"] <= recovered) & (recovered <= intervals["high"])).all())
    return bool(ok), expected, recovered


def shuffle_insurer(insurer: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    """Move each insurer cell's whole rate set to another hospital's cell within the same code.

    The set of insurer (ccn, code) cells is unchanged, so coverage counts stay the same;
    only which hospital's rates sit in each cell changes.
    """
    rng = np.random.default_rng(seed)
    out = []
    for code, group in insurer.groupby("code"):
        ccns = sorted(group["ccn"].unique())
        mapping = dict(zip(ccns, rng.permutation(ccns)))
        out.append(group.assign(ccn=group["ccn"].map(mapping)))
    return pd.concat(out, ignore_index=True)


def shuffled_dry_run(synthetic_known: float) -> tuple[bool, float, bool]:
    """Shuffled dry run on the real file structure. Returns pass, the shuffled exact + close share,
    and whether coverage counts were unchanged. Real (unshuffled) agreement is never computed."""
    hospital, insurer, rate_type_only = dry_run_inputs()
    shuffled = shuffle_insurer(insurer)
    before = {"both": len(set(zip(insurer.ccn, insurer.code)) & set(zip(hospital.ccn, hospital.code)))}
    after = {"both": len(set(zip(shuffled.ccn, shuffled.code)) & set(zip(hospital.ccn, hospital.code)))}
    cells = score_cells(hospital, shuffled, rate_type_only)
    shares = agreement_shares(cells)
    agree = float(shares["exact"] + shares["close"])
    ok = agree <= synthetic_known / 2 and agree < 0.15
    return bool(ok and before == after), agree, before == after


BASELINE_SEEDS = range(1, 201)  # PLAN.md section 7: chance baseline from shuffles with seeds 1-200


def agree_share(cells: pd.DataFrame) -> float:
    """Exact + close share among scored cells."""
    shares = agreement_shares(cells)
    return float(shares["exact"] + shares["close"])


def chance_baseline(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set[tuple[str, str]],
                    pair_rule=closest_pair, seeds: range = BASELINE_SEEDS) -> pd.Series:
    """Exact + close share in each shuffle (insurer rate sets permuted across hospitals within code).

    The mean is the chance baseline; the 2.5th-97.5th percentiles are its 95% range.
    """
    return pd.Series({seed: agree_share(score_cells(hospital, shuffle_insurer(insurer, seed), rate_type_only, pair_rule))
                      for seed in seeds}, name="exact_close")


def describe_baseline(values: pd.Series) -> str:
    """Mean and 95% range of a baseline distribution."""
    return (f"mean {values.mean():.3f}, 95% range {values.quantile(0.025):.3f}-{values.quantile(0.975):.3f} "
            f"(min {values.min():.3f}, max {values.max():.3f}, {len(values)} shuffles)")


def dry_run_inputs() -> tuple[pd.DataFrame, pd.DataFrame, set[tuple[str, str]]]:
    """Primary hospital and insurer rows (ccn, code, rate) for the shuffled runs."""
    insurer, rate_type_only = insurer_rows("1344")
    hospital = hospital_rows("1344 primary")[["ccn", "code", "rate"]]
    return hospital, insurer[["ccn", "code", "rate"]], rate_type_only


BASELINE_GATE = 0.15  # dry-run gate (amendment before the tag): 200-shuffle baseline mean must be under this


def dry_run_gate(synthetic_ok: bool, baseline: pd.Series) -> bool:
    """The dry-run gate: synthetic recovery within tolerance and chance-baseline mean < 0.15.

    Replaces the single-shuffle rule, whose result depends on one seed.
    """
    return bool(synthetic_ok and baseline.mean() < BASELINE_GATE)


def dry_run() -> None:
    """Print the gate result, the synthetic shares and the chance-baseline distributions only."""
    ok, expected, recovered = synthetic_dry_run()
    print(f"synthetic recovery within tolerance: {'PASS' if ok else 'FAIL'}")
    print(pd.DataFrame({"built in": expected, "recovered": recovered}).round(3).to_string())
    known = float(expected["exact"] + expected["close"])

    # Code checks (not part of the gate): a shuffle keeps coverage; the baseline is low on synthetic data.
    hospital, insurer, rate_type_only = dry_run_inputs()
    cells = lambda frame: set(zip(frame["ccn"], frame["code"]))  # noqa: E731
    assert cells(shuffle_insurer(insurer)) == cells(insurer), "shuffle changed insurer coverage"
    syn_h, syn_i, syn_rt, _, _ = synthetic_data()
    syn_base = chance_baseline(syn_h, syn_i, syn_rt, seeds=range(1, 21))
    print(f"\nbaseline code check on synthetic data (20 shuffles): {'PASS' if syn_base.mean() < known / 2 else 'FAIL'} "
          f"(baseline mean {syn_base.mean():.3f} vs built-in exact + close {known:.3f})")

    baselines = {label: chance_baseline(hospital, insurer, rate_type_only, rule)
                 for label, rule in [("primary, closest pair", closest_pair), ("S1, median pair", median_pair)]}
    for label, values in baselines.items():
        print(f"chance baseline, {label}: {describe_baseline(values)}")
    gate = dry_run_gate(ok, baselines["primary, closest pair"])
    print(f"\nDRY-RUN GATE (synthetic within tolerance and closest-pair baseline mean < {BASELINE_GATE}): "
          f"{'PASS' if gate else 'FAIL'}")


if __name__ == "__main__":
    {"handcheck": lambda: print(f"wrote {HANDCHECK_FILE} ({len(handcheck())} pairs)"), "dryrun": dry_run}[sys.argv[1]]()
