"""Insurer-vs-hospital rate pairs, agreement categories, hand-check keys and dry runs.

Implements analysis/PLAN.md. Before the `preregistration-v1` tag this module is used only to
  * write the hand-check file (matching keys only, no rate columns),
  * run the synthetic dry run (made-up rates with a known mix of categories),
  * run the shuffled dry run (insurer rates moved to other hospitals within each code).
No function here prints real agreement; after the tag, analysis/results_blue_shield.py uses it.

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
INSTITUTIONAL_CLASSES = {"institutional", "both"}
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

# NPI-to-CCN rule (amendment after hand check round 2): an insurer NPI is dropped for a CCN if
# (a) its primary taxonomy is a different hospital type than the CCN, or (b) one of its NPPES
# other names names another hospital that has its own CCN (and fits it better than the CCN).
TAXONOMY_TYPE = {
    "282N00000X": "general acute", "282NR1301X": "general acute",  # rural acute care is general acute
    "282NC2000X": "children's", "282NC0060X": "critical access", "282NW0100X": "women's",
    "283X00000X": "rehabilitation", "284300000X": "special",
}


def ccn_type(hospital_type: str, hospital_name: str) -> str:
    """Hospital type of a CCN, in the same classes as TAXONOMY_TYPE.

    A name with "CHILDREN" counts as children's even where CMS types it as acute care
    (e.g. Loma Linda University Children's Hospital, 050778).
    """
    if hospital_type == "Childrens" or "CHILDREN" in hospital_name.upper():
        return "children's"
    if hospital_type == "Critical Access Hospitals":
        return "critical access"
    return "general acute"


# Address normalization for site comparisons (S8 and the name-test guard).
STREET_SUFFIXES = {
    "DRIVE": "DR", "AVENUE": "AVE", "AV": "AVE", "STREET": "ST", "BOULEVARD": "BLVD", "ROAD": "RD",
    "HIGHWAY": "HWY", "EXPRESSWAY": "EXPY", "PLAZA": "PLZ", "CIRCLE": "CIR", "LANE": "LN",
    "PARKWAY": "PKWY", "COURT": "CT", "PLACE": "PL", "TERRACE": "TER", "WAY": "WAY", "BL": "BLVD",
}
ORDINALS = {"FIRST": "1ST", "SECOND": "2ND", "THIRD": "3RD", "FOURTH": "4TH", "FIFTH": "5TH", "SIXTH": "6TH",
            "SEVENTH": "7TH", "EIGHTH": "8TH", "NINTH": "9TH", "TENTH": "10TH", "ELEVENTH": "11TH",
            "TWELFTH": "12TH"}
ROUTE_PREFIXES = {"US", "STATE", "SR", "CA"}  # "US HIGHWAY 18" = "HIGHWAY 18"
SUFFIX_TOKENS = set(STREET_SUFFIXES.values())
DIRECTION_WORDS = {"N", "S", "E", "W", "NORTH", "SOUTH", "EAST", "WEST"}
SPELLED_NUMBERS = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5"}
UNIT_WORDS = r"\b(?:STE|SUITE|BLDG|BUILDING|APT|UNIT|FL|FLOOR|RM|ROOM|DEPT)\b|#"
# Two normalized addresses are one site only if house number and street name are identical
# (my decision, 2026-12-21: S8 and the name-test guard use exact normalized addresses).
# S8b repeats S8 counting the same street within 100 house numbers as one site, because
# campuses span several numbers (505 and 513 Parnassus Ave); it shows how much the choice matters.
HOUSE_NUMBER_TOLERANCE = 0
S8B_HOUSE_NUMBER_TOLERANCE = 100
SITE_FILES = {HOUSE_NUMBER_TOLERANCE: ROOT / "analysis" / "s8_multi_site_npis.csv",
              S8B_HOUSE_NUMBER_TOLERANCE: ROOT / "analysis" / "s8b_multi_site_npis.csv"}


def normalize_address(address: str | None) -> tuple[int | None, str]:
    """(house number, street name) with building, suite and unit text removed.

    Text before the first house number (a building name) is dropped, spelled numbers become
    digits, the address is cut at a comma or a unit word, and suffixes and directions are
    removed from the street name, so "757 WESTWOOD BLVD." and "757 WESTWOOD PLZ" agree.
    """
    text = str(address or "").upper().replace(".", " ")
    for word, digit in SPELLED_NUMBERS.items():
        text = re.sub(rf"\b{word}\b", digit, text)
    match = re.search(r"\b(\d+)\b(.*)", text)
    if not match:
        return None, ""
    number = int(match.group(1))
    rest = re.split(UNIT_WORDS + r"|,", match.group(2))[0]
    words = [STREET_SUFFIXES.get(w, ORDINALS.get(w, w)) for w in re.findall(r"[A-Z0-9]+", rest)]
    if words and words[0].isdigit() and len(words) > 1:  # "403 1700 4TH STREET": a suite number came first
        number, words = int(words[0]), words[1:]
    cut = next((i for i, w in enumerate(words) if w in SUFFIX_TOKENS), len(words))
    before = [w for w in words[:cut] if w not in ROUTE_PREFIXES]
    named = [w for w in before if w not in DIRECTION_WORDS]
    if not named:
        after = words[cut + 1:cut + 2]
        # "W AVENUE J", "HIGHWAY 18": the name follows the suffix word; "EAST ST": EAST is the name
        named = after if after else before
    return number, " ".join(named)


def same_site(a: tuple[int | None, str], b: tuple[int | None, str],
              tolerance: int = HOUSE_NUMBER_TOLERANCE) -> bool:
    """Same street name and house numbers at most `tolerance` apart (0: identical)."""
    return (a[0] is not None and b[0] is not None and a[1] != "" and a[1] == b[1]
            and abs(a[0] - b[0]) <= tolerance)


def distinct_sites(addresses: list[tuple[int | None, str]],
                   tolerance: int = HOUSE_NUMBER_TOLERANCE) -> list[tuple[int | None, str]]:
    """Addresses collapsed to one representative per site."""
    out: list[tuple[int | None, str]] = []
    for address in addresses:
        if not any(same_site(address, seen, tolerance) for seen in out):
            out.append(address)
    return out


def site_keys() -> dict[str, list[tuple[int | None, str]]]:
    """Normalized addresses of every state-listed site, by CCN."""
    sites = pd.read_parquet(hb.EXPORTS / "state_facility_sites.parquet", columns=["ccn", "address"]).dropna()
    keys: dict[str, list[tuple[int | None, str]]] = {}
    for ccn, address in sites.itertuples(index=False):
        keys.setdefault(ccn, []).append(normalize_address(address))
    return keys


def at_own_site(ccn: str, address: str | None, zip5: str | None, keys: dict,
                tolerance: int = HOUSE_NUMBER_TOLERANCE) -> bool | None:
    """Is the NPI registered at one of its CCN's state-listed sites? None if the CCN has no site.

    zip5 is kept in the signature for callers but not compared: ZIP variants of one address
    (91325 / 91328) are common.
    """
    if ccn not in keys:
        return None
    npi_site = normalize_address(address)
    return any(same_site(npi_site, site, tolerance) for site in keys[ccn])


def full_name_similarity(left: set[str], right: set[str]) -> float:
    """Symmetric token-sort similarity (0-1) of two word sets.

    Unlike the token-set score used for ownership, a name that is only a subset of another
    ("LOS ANGELES COUNTY ..." vs "LOS ANGELES COMMUNITY") does not score 1, so a shared place
    or brand word alone cannot make an NPI name "another hospital".
    """
    from rapidfuzz import fuzz
    if not left or not right:
        return 0.0
    return fuzz.token_sort_ratio(" ".join(sorted(left)), " ".join(sorted(right))) / 100


def npi_exclusions() -> pd.DataFrame:
    """Kept (ccn, npi) links dropped by the NPI-to-CCN rule, with the reason."""
    import validate_npis as vn
    links = pd.read_parquet(NPI_FILE)
    links = links[links["keep_flag"]]
    hospitals = pd.read_parquet(hb.EXPORTS / "analysis_hospitals.parquet", columns=["ccn", "hospital_name", "hospital_type"])
    info = hospitals.set_index("ccn")
    hospital_words = {c: vn.words(n) for c, n in zip(hospitals["ccn"], hospitals["hospital_name"])}
    keys = site_keys()
    import crosschecks as cc
    reviewed = {(c, n): r for c, n, r in cc.review_drops().itertuples(index=False)}
    rows = []
    for link in links.itertuples(index=False):
        own = info.loc[link.ccn] if link.ccn in info.index else None
        own_type = ccn_type(own["hospital_type"], own["hospital_name"]) if own is not None else "general acute"
        npi_type = TAXONOMY_TYPE.get(link.taxonomy_code, "other")
        if npi_type != own_type:
            rows.append({"ccn": link.ccn, "npi": link.npi, "rule": "type",
                         "reason": f"taxonomy {link.taxonomy_code} ({npi_type}) vs CCN type {own_type}"})
            continue
        if (link.ccn, link.npi) in reviewed:  # my decision in ingest/npi_enrollment_review.csv
            rows.append({"ccn": link.ccn, "npi": link.npi, "rule": "enrollment review",
                         "reason": reviewed[(link.ccn, link.npi)]})
            continue
        for name in str(link.other_names or "").split("; "):
            name_words = vn.words(name)
            if not name_words:
                continue
            own_score = full_name_similarity(name_words, hospital_words.get(link.ccn, set()))
            best_other, other_ccn = max(((full_name_similarity(name_words, w), c) for c, w in hospital_words.items()
                                         if c != link.ccn), default=(0.0, None))
            # Guard: a name match alone is not enough if the NPI is registered at its own CCN's site
            # (St. Mary, Mission, Sierra Vista share only a saint, brand or place word).
            if (best_other >= vn.NAME_THRESHOLD and best_other > own_score
                    and at_own_site(link.ccn, link.address, link.zip5, keys) is False):
                rows.append({"ccn": link.ccn, "npi": link.npi, "rule": "other name",
                             "reason": f"other name '{name}' fits {other_ccn} {info.loc[other_ccn, 'hospital_name']} "
                                       f"({best_other:.2f} vs own {own_score:.2f})"})
                break
    return pd.DataFrame(rows, columns=["ccn", "npi", "rule", "reason"])


def multi_site_npis(tolerance: int = HOUSE_NUMBER_TOLERANCE) -> pd.DataFrame:
    """Kept (ccn, npi) links whose NPI is registered to several sites, for S8 (exact addresses)
    and S8b (tolerance=S8B_HOUSE_NUMBER_TOLERANCE).

    Flagged if (1) the state files tie the NPI to more than one distinct site, or (2) its
    NPPES address is not any state-listed site of its CCN. Addresses are normalized first.
    """
    links = pd.read_parquet(NPI_FILE)
    links = links[links["keep_flag"]]
    pairs = pd.read_parquet(hb.EXPORTS / "state_ccn_npi_pairs.parquet", columns=["npi", "state_facility_id"]).dropna()
    sites = pd.read_parquet(hb.EXPORTS / "state_facility_sites.parquet", columns=["state_facility_id", "address", "city"])
    tied = pairs.merge(sites, on="state_facility_id").drop_duplicates(["npi", "address"])
    state_sites = {npi: distinct_sites([normalize_address(a) for a in g["address"]], tolerance)
                   for npi, g in tied.groupby("npi")}
    state_text = {npi: sorted(set(f"{a}, {c}" for a, c in zip(g["address"], g["city"]))) for npi, g in tied.groupby("npi")}
    keys = site_keys()
    ccn_sites = sites.merge(pd.read_parquet(hb.EXPORTS / "state_facility_sites.parquet", columns=["state_facility_id", "ccn"]),
                            on="state_facility_id").drop_duplicates(["ccn", "address"])
    ccn_text = {c: sorted(set(f"{a}, {t}" for a, t in zip(g["address"], g["city"]))) for c, g in ccn_sites.groupby("ccn")}
    rows = []
    for link in links.itertuples(index=False):
        reasons, where = [], []
        if len(state_sites.get(link.npi, [])) > 1:
            reasons.append(f"state files tie it to {len(state_sites[link.npi])} sites")
            where += state_text[link.npi]
        if at_own_site(link.ccn, link.address, link.zip5, keys, tolerance) is False:
            reasons.append("NPPES address is not a state-listed site of the CCN")
            where += [f"NPI: {link.address}, {link.city}"] + [f"CCN site: {x}" for x in ccn_text.get(link.ccn, [])]
        if reasons:
            rows.append({"ccn": link.ccn, "npi": link.npi, "reason": "; ".join(reasons), "sites": " | ".join(where)})
    return pd.DataFrame(rows, columns=["ccn", "npi", "reason", "sites"])


def write_site_flags() -> dict[int, pd.DataFrame]:
    """Write the S8 and S8b flag lists (analysis/s8_*.csv, s8b_*.csv) and return them by tolerance."""
    flags = {}
    for tolerance, path in SITE_FILES.items():
        flags[tolerance] = multi_site_npis(tolerance)
        flags[tolerance].to_csv(path, index=False)
    return flags


def site_flag_report() -> None:
    """Links and primary pairs flagged by S8 and S8b, and the links that differ (no rates)."""
    flags = write_site_flags()
    insurer, _ = insurer_rows("1344")
    hospital = hospital_rows("1344 primary")
    pairs = set(zip(insurer["ccn"], insurer["code"])) & set(zip(hospital["ccn"], hospital["code"]))
    in_pairs = insurer[[cell in pairs for cell in zip(insurer["ccn"], insurer["code"])]]
    primary_links = set(zip(in_pairs["ccn"], in_pairs["npi"]))
    npis = in_pairs.groupby(["ccn", "code"])["npi"].apply(set)
    for tolerance, frame in flags.items():
        links = set(zip(frame["ccn"], frame["npi"]))
        # A pair is lost only if every insurer NPI supplying it is flagged.
        lost = {cell for cell in pairs if all((cell[0], n) in links for n in npis[cell])}
        left = pairs - lost
        name = "S8 " if tolerance == HOUSE_NUMBER_TOLERANCE else "S8b"
        print(f"{name} (tolerance {tolerance}): {len(links)} links flagged, {len(links & primary_links)} supply rows to "
              f"primary pairs; {len(left)} of {len(pairs)} pairs left ({len({c for c, _ in left})} hospitals)")
        print("     supplying primary pairs: " + ", ".join(f"{n} ({c})" for c, n in sorted(links & primary_links)))
    exact, near = (flags[t].set_index(["ccn", "npi"]) for t in SITE_FILES)
    only = exact.loc[exact.index.difference(near.index)]
    print(f"\nflagged by S8 but not S8b ({len(only)}):")
    for (ccn, npi), row in only.iterrows():
        print(f"  {ccn} {npi} {'(primary pairs)' if (ccn, npi) in primary_links else ''}: {row['reason']} | {row['sites']}")
    print(f"flagged by S8b but not S8: {len(near.index.difference(exact.index))}")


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
        gap = h_rate = i_rate = None
        if hs is not None and ins is not None:
            h_rate, i_rate = pair_rule(hs, ins)
            category = classify(h_rate, i_rate)
            gap = abs(h_rate - i_rate) / i_rate
        elif hs is not None and cell in rate_type_only:
            category = "rate-type mismatch"
        else:
            category = "hospital only" if hs is not None else "insurer only"
        rows.append({"ccn": cell[0], "code": cell[1], "category": category, "rel_gap": gap,
                     "h_rate": h_rate, "i_rate": i_rate,
                     "n_hospital": len(hs or []), "n_insurer": len(ins or [])})
    return pd.DataFrame(rows)


def agreement_shares(cells: pd.DataFrame) -> pd.Series:
    """Shares of the four scored categories among cells on both sides."""
    scored = cells[cells["category"].isin(SCORED)]
    return scored["category"].value_counts(normalize=True).reindex(SCORED, fill_value=0.0)


# Tolerance curve (secondary, amendment before the tag): share of scored pairs whose chosen
# pair is within each tolerance of the insurer rate, abs(H - I) / I <= t.
TOLERANCES = (0.005, 0.01, 0.02, 0.05, 0.10, 0.25)


def tolerance_curve(cells: pd.DataFrame, tolerances: tuple[float, ...] = TOLERANCES) -> pd.Series:
    """Share of scored cells within each tolerance."""
    scored = cells[cells["category"].isin(SCORED)]
    return pd.Series({t: float((scored["rel_gap"] <= t).mean()) if len(scored) else 0.0 for t in tolerances})


def bootstrap_curve(cells: pd.DataFrame, systems: dict[str, str], reps: int = 2000, seed: int = SEED) -> pd.DataFrame:
    """95% percentile intervals of the tolerance curve, resampling hospital systems."""
    scored = cells[cells["category"].isin(SCORED)].assign(system=lambda d: d["ccn"].map(systems).fillna(d["ccn"]))
    groups = {k: g for k, g in scored.groupby("system")}
    keys = list(groups)
    rng = np.random.default_rng(seed)
    draws = pd.DataFrame([tolerance_curve(pd.concat([groups[k] for k in rng.choice(keys, size=len(keys))]))
                          for _ in range(reps)])
    return pd.DataFrame({"low": draws.quantile(0.025), "high": draws.quantile(0.975)})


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


def insurer_rows(network: str = "1344", exclude_multi_site: bool = False,
                 site_tolerance: int = HOUSE_NUMBER_TOLERANCE, path: Path | None = None,
                 toc_date: pd.Timestamp = TOC_DATE, rows: pd.DataFrame | None = None) -> tuple[pd.DataFrame, set[tuple[str, str]]]:
    """Insurer rows passing the primary rules, and the rate-type-only cells.

    Rules: institutional; setting by code type; no 26/TC modifier; not expired.
    Scored rows are dollar rates (negotiated, fee schedule); per diem and percentage
    cells are returned separately as rate-type mismatches. `path` (or already-read `rows`) and
    `toc_date` let another insurer's pooled extract be read under the same rules
    (analysis/gates_insurers.py).
    """
    frame = rows.copy() if rows is not None else pd.read_parquet(path or extract_path(network))
    # Billing class "both" (professional and institutional) is eligible as institutional and
    # flagged (post-tag decision 2026-12-29, docs/decision_log.md; Kaiser labels every rate "both").
    frame = frame[frame["billing_class"].isin(INSTITUTIONAL_CLASSES)].copy()
    frame["billing_class_both"] = frame["billing_class"].eq("both")
    drg = frame["billing_code"].isin(DRGS)
    setting_ok = (drg & frame["setting"].isin(["inpatient", "both"])) | (~drg & frame["setting"].isin(["outpatient", "both"]))
    modifiers = frame["billing_code_modifier"].fillna("").str.split(",")
    no_component = ~modifiers.apply(lambda m: bool(COMPONENT_MODIFIERS & set(m)))
    expires = pd.to_datetime(frame["expiration_date"], errors="coerce")
    not_expired = expires.isna() | (expires >= toc_date) | frame["expiration_date"].eq("9999-12-31")
    other_campus = frame.apply(lambda r: r["npi"] in CAMPUS_RULES.get(r["ccn"], {}).get("drop_npis", set()), axis=1)
    excluded = set(zip(*[npi_exclusions()[c] for c in ("ccn", "npi")]))
    if exclude_multi_site:  # S8 (exact addresses) or S8b (site_tolerance=100)
        excluded |= set(zip(*[multi_site_npis(site_tolerance)[c] for c in ("ccn", "npi")]))
    other_campus |= pd.Series([(c, n) in excluded for c, n in zip(frame["ccn"], frame["npi"])], index=frame.index)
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


def hospital_rows(match: str = "1344 primary", keep_unknown_billing: bool = True,
                  window_months: float = WINDOW_MONTHS) -> pd.DataFrame:
    """Hospital Blue Shield rows passing the primary rules, with keys and the dollar rate.

    Rules: Blue Shield of California; product in the match set; is_comparable_dollar; not
    professional (unknown kept unless S7); file within the date window.
    """
    con = hb.connect()
    frame = con.sql("""
        select ccn, code, payer_name, payer_name_raw, plan_name, line_of_business, billing_class,
               setting, methodology, mrf_effective_date, is_comparable_dollar, is_stale_file,
               negotiated_dollar as rate, price_list_id, billing_class_unknown, is_over_50x_median,
               is_under_50th_median, is_under_1_dollar, is_duplicate, price_row_id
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
            & (frame["billing_class"] != "professional") & (gap <= window_months))
    keep &= np.array([setting_allowed(c, st) for c, st in zip(frame["code"], frame["setting"])], dtype=bool)
    keep &= np.array([not campus_dropped(c, pn) for c, pn in zip(frame["ccn"], frame["plan_name"])], dtype=bool)
    if not keep_unknown_billing:
        keep &= frame["billing_class"].notna()
    return frame[keep]


def hospital_table() -> pd.DataFrame:
    """Sample hospitals with system cluster and name."""
    return pd.read_parquet(hb.EXPORTS / "analysis_hospitals.parquet",
                           columns=["ccn", "hospital_name", "system_cluster_id", "is_kaiser"])


def s9_cells(insurer: pd.DataFrame, hospital: pd.DataFrame, enrollment: pd.DataFrame) -> set[tuple[str, str]]:
    """S9: pairs whose insurer NPIs are all enrolled under the pair's CCN (Cross-check A 'confirmed')."""
    confirmed = set(zip(*[enrollment.loc[enrollment["status"] == "confirmed", c] for c in ("ccn", "npi")]))
    cells = set(zip(insurer["ccn"], insurer["code"])) & set(zip(hospital["ccn"], hospital["code"]))
    npis = insurer.groupby(["ccn", "code"])["npi"].apply(set)
    return {cell for cell in cells if all((cell[0], n) in confirmed for n in npis[cell])}


MATCH_NETWORK = {"1344 primary": "1344", "1344 S2 broader": "1344", "1344 S3 strict PPO": "1344", "1341 R1 HMO": "1341"}


def coverage_counts() -> pd.DataFrame:
    """Cells on both sides, hospital only, insurer only, under all matching rules (counts only)."""
    rows = []
    exact, near = HOUSE_NUMBER_TOLERANCE, S8B_HOUSE_NUMBER_TOLERANCE
    runs = [(m, n, False, True, exact) for m, n in MATCH_NETWORK.items()]
    runs += [("1344 S7 facility only", "1344", False, False, exact),
             ("1344 S8 no multi-site NPIs (exact addresses)", "1344", True, True, exact),
             ("1344 S8b no multi-site NPIs (within 100 numbers)", "1344", True, True, near)]
    for match, network, multi_site, unknown, tolerance in runs:
        insurer, rate_type_only = insurer_rows(network, exclude_multi_site=multi_site, site_tolerance=tolerance)
        hospital = hospital_rows(match if match in MATCH_NETWORK else "1344 primary", keep_unknown_billing=unknown)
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
    return shuffle_stats(hospital, insurer, rate_type_only, pair_rule, seeds)["exact_close"]


def shuffle_stats(hospital: pd.DataFrame, insurer: pd.DataFrame, rate_type_only: set[tuple[str, str]],
                  pair_rule=closest_pair, seeds: range = BASELINE_SEEDS) -> pd.DataFrame:
    """Per shuffle: exact + close share and the tolerance curve (the chance baselines)."""
    rows = {}
    for seed in seeds:
        cells = score_cells(hospital, shuffle_insurer(insurer, seed), rate_type_only, pair_rule)
        rows[seed] = {"exact_close": agree_share(cells), **tolerance_curve(cells).to_dict()}
    return pd.DataFrame.from_dict(rows, orient="index")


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

    stats = shuffle_stats(hospital, insurer, rate_type_only, closest_pair)
    baselines = {"primary, closest pair": stats["exact_close"],
                 "S1, median pair": chance_baseline(hospital, insurer, rate_type_only, median_pair)}
    for label, values in baselines.items():
        print(f"chance baseline, {label}: {describe_baseline(values)}")
    curve = pd.DataFrame({"baseline mean": stats[list(TOLERANCES)].mean(),
                          "2.5%": stats[list(TOLERANCES)].quantile(0.025),
                          "97.5%": stats[list(TOLERANCES)].quantile(0.975)})
    curve.index = [f"within {t:.1%}" for t in TOLERANCES]
    print("tolerance curve, chance baseline (closest pair, 200 shuffles):\n" + curve.round(3).to_string())
    syn_h, syn_i, syn_rt, _, syn_systems = synthetic_data()
    syn_cells = score_cells(syn_h, syn_i, syn_rt)
    syn_ci = bootstrap_curve(syn_cells, syn_systems, reps=200)
    syn_curve = tolerance_curve(syn_cells)
    curve_ok = bool(((syn_ci["low"] <= syn_curve) & (syn_curve <= syn_ci["high"])).all() and syn_curve.is_monotonic_increasing)
    print(f"tolerance-curve code check on synthetic data (monotone, inside its bootstrap CI): {'PASS' if curve_ok else 'FAIL'}")
    gate = dry_run_gate(ok, baselines["primary, closest pair"])
    print(f"\nDRY-RUN GATE (synthetic within tolerance and closest-pair baseline mean < {BASELINE_GATE}): "
          f"{'PASS' if gate else 'FAIL'}")


if __name__ == "__main__":
    {"handcheck": lambda: print(f"wrote {HANDCHECK_FILE} ({len(handcheck())} pairs)"), "dryrun": dry_run,
     "coverage": lambda: print(coverage_counts().to_string()), "sites": site_flag_report}[sys.argv[1]]()
