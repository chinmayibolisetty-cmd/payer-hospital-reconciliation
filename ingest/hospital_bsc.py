"""Hospital-side Blue Shield of California rows and insurer-vs-hospital coverage (counts only).

Reads the hospital project's exports, keeps the 200 sample hospitals and our 12 codes
(joining stg_prices to int_facility_ccn on price_list_id, per CLAUDE.md), finds the rows
that name Blue Shield of California and proposes a product type for each payer/plan name.
Nothing here reads or prints a rate value.

Usage:
  python ingest/hospital_bsc.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))
from tic_extract import SERVICE_CODES  # noqa: E402
from validate_npis import sample_query  # noqa: E402

EXPORTS = ROOT / "data" / "from_hospital_project"
TIC_DIR = ROOT / "data" / "interim" / "tic"
MAPPING_FILE = ROOT / "ingest" / "bsc_plan_mapping_proposed.csv"

# Lines of business the hospital project counts as commercial (its PLAN.md, section 3).
COMMERCIAL = {"Commercial", "Exchange/individual"}

BLUE_SHIELD = re.compile(r"blue ?shield|blue_shield|\bbsc\b|california physician|\bbs of ca|\bbsca\b")
# Other Blue plans: Anthem Blue Cross (Elevance) and BlueCard / "Blue Cross Blue Shield"
# out-of-state plans. Their rates are not Blue Shield of California's.
OTHER_BLUES = re.compile(r"blue ?cross|anthem|\bbcbs\b|blue ?card")
# "mcr" is matched as a prefix: hospital files write MCRPPO, MCRHMO for Medicare Advantage.
GOVERNMENT = re.compile(r"medicare|\bmcr|mcare|medi-?cal|\bmc blue shield\b|promise|tricare|triwest"
                        r"|65 ?plus|\bdsnp\b|\bmapd?\b")
OUT_OF_SCOPE = re.compile(r"behav")  # behavioral health carve-outs
# Individual market: Covered California / IFP plans use their own networks (e.g. the
# Exclusive PPO Network, EPN), not the small-group networks in files 1344 and 1341.
# "exchang" (stem) also catches names cut short, e.g. "BLUE SHIELD VALUE EXCHANG".
INDIVIDUAL = re.compile(r"exchang|covered ?ca|\bifp\b|\bqhp\b|individual|(?<!non )(?<!non-)\bepn\b")
# Product matches per file (decision log 2026-12-21). Blue Shield's EPO uses its Full PPO
# Network, so EPO and PPO/EPO rows match the PPO file in the primary analysis.
MATCHES: dict[str, set[str]] = {
    "1344 primary": {"PPO", "EPO", "PPO/EPO"},
    "1344 S2 broader": {"PPO", "EPO", "PPO/EPO", "HMO/PPO mix", "no product named"},
    "1344 S3 strict PPO": {"PPO"},
    "1341 R1 HMO": {"HMO"},
}
# Insurer rates scored for agreement: dollar amounts only. Per diem and percentage rows
# are routed to the mismatch-cause step as rate-type mismatches.
DOLLAR_TYPES = {"negotiated", "fee schedule"}
HMO = re.compile(r"hmo|access ?\+|\btrio\b|\bpos\b|hmopos")
EPO = re.compile(r"\bepo|eppo|high performance")
PPO = re.compile(r"(?<!e)ppo|tandem|shared advantage")


def label_text(payer_name: str | None, payer_name_raw: str | None, plan_name: str | None) -> str:
    """Lower-case text of the three name fields, used by every rule."""
    return " ".join(str(x) for x in (payer_name, payer_name_raw, plan_name) if x is not None).lower()


def is_blue_shield(text: str) -> bool:
    """Names Blue Shield of California, not another Blue plan."""
    return bool(BLUE_SHIELD.search(text)) and not OTHER_BLUES.search(text)


def classify(text: str, line_of_business: str | None) -> tuple[str, str]:
    """Proposed product type (PPO, HMO, EPO, other, unclear) and the reason.

    Rules apply in order: government or carve-out -> other; individual market -> other;
    exactly one product word -> that product; several product words or none -> unclear.
    """
    if line_of_business not in COMMERCIAL or GOVERNMENT.search(text):
        return "other", "government program"
    if OUT_OF_SCOPE.search(text):
        return "other", "behavioral health carve-out"
    if INDIVIDUAL.search(text) or line_of_business == "Exchange/individual":
        return "other", "individual market (Covered California / IFP / EPN)"
    found = [name for name, pattern in (("HMO", HMO), ("EPO", EPO), ("PPO", PPO)) if pattern.search(text)]
    if len(found) == 1:
        return found[0], "one product named"
    if found:
        return "unclear", "several products named: " + "/".join(found)
    return "unclear", "no product named"


def connect() -> duckdb.DuckDBPyConnection:
    """DuckDB with views: sample (200 hospitals) and hosp (their rows for our 12 codes)."""
    con = duckdb.connect()
    con.sql(f"create view sample as {sample_query(EXPORTS)}")
    codes = pd.DataFrame([{"code_type": t, "code": c} for t, c in SERVICE_CODES])
    con.register("codes", codes)
    # Distinct (ccn, price_list_id) pairs first, so a list covering several facilities of
    # one hospital does not repeat its rates (CLAUDE.md join rule).
    con.sql(f"""
        create view hosp as
        with pairs as (
            select distinct ccn, price_list_id from '{EXPORTS}/int_facility_ccn.parquet'
            where is_usable and ccn in (select ccn from sample)
        )
        select p.ccn, s.* exclude (price_list_id), s.price_list_id
        from pairs p
        join '{EXPORTS}/stg_prices.parquet' s using (price_list_id)
        join codes k on s.code = k.code and s.code_type = k.code_type
    """)
    return con


def blue_shield_rows(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Hospital rows naming Blue Shield of California, with the proposed product (no rate columns)."""
    frame = con.sql("""
        select ccn, code, payer_parent, payer_name, payer_name_raw, plan_name, line_of_business,
               billing_class, setting, is_comparable_dollar
        from hosp
    """).df()
    text = [label_text(*row) for row in frame[["payer_name", "payer_name_raw", "plan_name"]].itertuples(index=False)]
    frame["text"] = text
    frame["names_blue_shield"] = [bool(BLUE_SHIELD.search(t)) for t in text]
    frame = frame[frame["names_blue_shield"]].copy()
    frame["other_blues"] = [bool(OTHER_BLUES.search(t)) for t in frame["text"]]
    labels = [classify(t, lob) for t, lob in zip(frame["text"], frame["line_of_business"])]
    frame["product"] = [p for p, _ in labels]
    frame["reason"] = [r for _, r in labels]
    frame.loc[frame["other_blues"], ["product", "reason"]] = ["excluded", "other Blue plan"]
    return frame


def match_group(product: str, reason: str) -> str:
    """Finer product label used by MATCHES: splits 'unclear' by what it names."""
    if product != "unclear":
        return product
    if reason.endswith(": EPO/PPO"):
        return "PPO/EPO"
    if "HMO" in reason:
        return "HMO/PPO mix"
    return "no product named"


def mapping_table(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per distinct payer/plan name with row counts and the proposed product."""
    return (frame.groupby(["payer_name", "plan_name", "line_of_business", "product", "reason"], dropna=False)
            .agg(rows=("ccn", "size"), comparable_rows=("is_comparable_dollar", "sum"), hospitals=("ccn", "nunique"))
            .reset_index().sort_values("rows", ascending=False))


def insurer_cells(network: str, types: set[str] | None = DOLLAR_TYPES) -> set[tuple[str, str]]:
    """(ccn, code) pairs with at least one institutional row of the given negotiated types."""
    path = next(TIC_DIR.glob(f"2026-12-01_{network}-*.parquet"))
    frame = pd.read_parquet(path, columns=["ccn", "billing_code", "billing_class", "negotiated_type"])
    inst = frame[frame["billing_class"] == "institutional"]
    if types is not None:
        inst = inst[inst["negotiated_type"].isin(types)]
    return set(zip(inst["ccn"], inst["billing_code"]))


def coverage(hospital: set[tuple[str, str]], insurer: set[tuple[str, str]]) -> pd.DataFrame:
    """Hospital x code cells on both sides, hospital only and insurer only: by code and in total."""
    rows = [{"code": c, "side": s} for cell, s in
            [(x, "both") for x in hospital & insurer] + [(x, "hospital only") for x in hospital - insurer]
            + [(x, "insurer only") for x in insurer - hospital] for c in [cell[1]]]
    table = pd.DataFrame(rows, columns=["code", "side"]).value_counts().unstack(fill_value=0)
    table = table.reindex(columns=["both", "hospital only", "insurer only"], fill_value=0)
    table.loc["total"] = table.sum()
    return table


def main() -> None:
    """Print the name mapping counts and both coverage tables; save the proposed mapping."""
    con = connect()
    frame = blue_shield_rows(con)
    mapping = mapping_table(frame)
    mapping.to_csv(MAPPING_FILE, index=False)
    print(f"rows naming Blue Shield (sample hospitals, 12 codes): {len(frame)}; "
          f"distinct payer/plan names: {len(mapping)}; saved {MAPPING_FILE.name}")
    print(frame.groupby(["product", "reason"]).agg(rows=("ccn", "size"), comparable=("is_comparable_dollar", "sum"),
                                                   hospitals=("ccn", "nunique"), names=("text", "nunique")).to_string())
    bsc = frame[frame["product"] != "excluded"]
    print(f"\nBlue Shield of California rows: {len(bsc)}; is_comparable_dollar true: {int(bsc['is_comparable_dollar'].sum())}; "
          f"dropped: {int((~bsc['is_comparable_dollar'].astype(bool)).sum())}")
    comparable = bsc[bsc["is_comparable_dollar"].astype(bool)]
    print("comparable rows by product and hospital billing_class:\n"
          + comparable.groupby(["product", comparable["billing_class"].fillna("unknown")]).size().unstack(fill_value=0).to_string())
    comparable = comparable.assign(group=[match_group(p, r) for p, r in zip(comparable["product"], comparable["reason"])])
    kaiser = set(con.sql(f"select ccn from '{EXPORTS}/analysis_hospitals.parquet' where is_kaiser").df()["ccn"])
    for name, groups in MATCHES.items():
        network = name.split()[0]
        side = comparable[comparable["group"].isin(groups) & (comparable["billing_class"] != "professional")]
        hospital = set(zip(side["ccn"], side["code"]))
        dollar = insurer_cells(network)
        table = coverage(hospital, dollar)
        # Cells whose insurer institutional rates are all per diem or percentage: rate-type mismatches.
        rate_type_only = (insurer_cells(network, None) - dollar)
        print(f"\ncoverage, {name}: file {network} institutional dollar rates vs hospital {sorted(groups)} "
              f"comparable rows (professional billing class left out):\n{table.to_string()}")
        both = hospital & dollar
        print(f"  hospitals with a cell on both sides: {len({c for c, _ in both})}; Kaiser cells on both sides: "
              f"{sum(c in kaiser for c, _ in both)}; insurer cells with only per diem/percentage rates: "
              f"{len(rate_type_only)} (with a hospital cell: {len(rate_type_only & hospital)})")


if __name__ == "__main__":
    main()
