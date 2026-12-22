"""Hospital-side insurer ranking for the 200 sample hospitals and 12 codes (counts only).

Groups comparable-dollar, non-professional hospital rows by insurer parent company and
market segment, and counts hospitals, hospital x code cells and rows per group. Used to
choose which insurers to inventory next. Nothing here reads or prints a rate value.

Usage:
  python ingest/hospital_insurers.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingest"))
from hospital_bsc import BLUE_SHIELD, GOVERNMENT, INDIVIDUAL, OTHER_BLUES, connect, label_text  # noqa: E402

RANKING_FILE = ROOT / "ingest" / "hospital_insurer_ranking.csv"

# Out-of-state Blue plans reached through BlueCard: "blue cross - vt", "bcbs", "blue cross blue shield".
# They are not Anthem Blue Cross of California and publish no California network file of their own.
OUT_OF_STATE_BLUE = re.compile(r"blue ?cross ?(blue ?shield|- ?[a-z]{2}\b(?! \(anthem\)))|\bbcbs\b(?! ?- ?anthem)"
                               r"|blue ?card|highmark|federal employee|out[- ]?of[- ]?state")
# Ordered rules: first match wins. Kaiser before everything (its own plan names mention
# other carriers rarely); Blue Shield before Anthem because both can say "blue".
PARENTS: list[tuple[str, re.Pattern[str]]] = [
    ("Kaiser Foundation Health Plan", re.compile(r"kaiser|\bkfhp\b")),
    ("Blue Shield of California", BLUE_SHIELD),
    ("Blue Cross Blue Shield (out of state)", OUT_OF_STATE_BLUE),
    # In California a bare "Blue Cross" is Anthem Blue Cross (Elevance Health); my decision 2026-12-21.
    # Rows naming out-of-state plans or BlueCard are caught by the rule above first.
    ("Anthem Blue Cross (Elevance)", re.compile(r"anthem|blue ?cross|elevance|\bwellpoint\b")),
    ("UnitedHealthcare", re.compile(r"united ?health|\bunited\b(?! ?here)|\buhc\b|optum|pacificare|\bumr\b|golden rule|surest"
                                    r"|all savers|secure ?horizons|harvard pilgrim")),
    ("Aetna (CVS Health)", re.compile(r"aetna")),
    ("Cigna", re.compile(r"cigna|great[- ]west")),
    ("Health Net (Centene)", re.compile(r"health ?net|centene|ambetter|wellcare|california health ?& ?wellness")),
    ("Molina", re.compile(r"molina")),
    ("Humana", re.compile(r"humana")),
    ("Sharp Health Plan", re.compile(r"sharp health plan")),
    ("Western Health Advantage", re.compile(r"western health advantage")),
    ("Oscar", re.compile(r"\boscar\b")),
    ("SCAN", re.compile(r"\bscan\b")),
    ("Alignment", re.compile(r"alignment")),
    # Rental networks lease provider contracts to many payers; their rates are not one insurer's.
    ("rental network (not an insurer)", re.compile(r"multiplan|\bphcs\b|first health|healthsmart|prime health serv"
                                                   r"|velocity|three rivers|interwest|\bfirst choice\b|\bmedcost\b")),
    # Capitated medical groups / IPAs contract downstream of the plan and publish no TiC file.
    ("medical group / IPA (not an insurer)", re.compile(r"heritage|hill physicians|monarch|prospect|healthcare partners"
                                                        r"|allied physicians|regal|lasalle|\bipa\b|medical group|\bmed grp\b"
                                                        r"|physicians network|medpoint")),
]


def parent_of(text: str) -> str:
    """Insurer parent company named in a row's lower-case name text, or 'other / unnamed'."""
    if BLUE_SHIELD.search(text) and not OTHER_BLUES.search(text):
        return "Blue Shield of California"
    for name, pattern in PARENTS:
        if name == "Blue Shield of California":
            continue
        if pattern.search(text):
            return name
    return "other / unnamed"


# "MCS" in Anthem / Blue Cross labels ("Blue Cross MCS", "Commercial|MCS", "Anthem Mcs (Indx) All Commercial
# Plans") is defined nowhere in the hospital rows or notes. Public Anthem termination notices list MCS
# next to ASO, JAA and other self-funded plans, apart from its commercial PPO/EPO/HMO/POS products, and
# one hospital labels it "MCS Commercial/Covered California". Not clearly commercial, so MCS rows are
# product "unclear": out of the primary match, in S2 only (my decision 2026-12-21). "Non-MCS" rows
# stay commercial: their labels say "all other plans" or "All Commercial Plans" (my decision 2026-12-21).
MCS = re.compile(r"(?<!non)(?<!non-)(?<!non )\bmcs\b")


def is_mcs(text: str) -> bool:
    """True for an MCS label, not a non-MCS one."""
    return bool(MCS.search(text))


ANTHEM_NAMED = re.compile(r"anthem|elevance|\bwellpoint\b")


def anthem_by_bare_blue_cross(text: str) -> bool:
    """True if a row is Anthem only through the bare-"Blue Cross" rule (no Anthem name in it)."""
    return parent_of(text) == "Anthem Blue Cross (Elevance)" and not ANTHEM_NAMED.search(text)


def segment_of(text: str, line_of_business: str | None) -> str:
    """Market segment: commercial, Medicare, Medi-Cal, exchange/individual or other.

    The hospital project's line of business is used first; the name rules shared with the
    Blue Shield mapping then move government and individual-market names out of commercial.
    """
    lob = line_of_business or "unclassified"
    if lob in {"Medicare", "Medicare Advantage"} or re.search(r"medicare|\bmcr|mcare|65 ?plus|\bdsnp\b|\bmapd?\b", text):
        return "Medicare"
    if lob == "Medicaid/CHIP" or re.search(r"medi-?cal|\bmcal\b|promise", text):
        return "Medi-Cal"
    if lob == "Exchange/individual" or INDIVIDUAL.search(text):
        return "exchange/individual"
    if GOVERNMENT.search(text) or lob in {"Military/VA", "Workers comp / liability", "Self-pay"}:
        return "other"
    if lob == "Commercial":
        return "commercial"
    return "unclassified"


def rows(con) -> pd.DataFrame:
    """Comparable-dollar, non-professional hospital rows with parent and segment (no rate columns)."""
    frame = con.sql("""
        select ccn, code, payer_name, payer_name_raw, plan_name, line_of_business
        from hosp
        where is_comparable_dollar and coalesce(billing_class, 'unknown') <> 'professional'
    """).df()
    text = [label_text(*r) for r in frame[["payer_name", "payer_name_raw", "plan_name"]].itertuples(index=False)]
    frame["parent"] = [parent_of(t) for t in text]
    frame["segment"] = [segment_of(t, lob) for t, lob in zip(text, frame["line_of_business"])]
    frame["name"] = text
    frame["bare_blue_cross"] = [anthem_by_bare_blue_cross(t) for t in text]
    frame["mcs_unclear"] = [is_mcs(t) for t in text]
    return frame


def ranking(frame: pd.DataFrame) -> pd.DataFrame:
    """Hospitals, hospital x code cells and rows per parent and segment, by commercial cells."""
    table = (frame.assign(cell=frame["ccn"] + "|" + frame["code"])
             .groupby(["parent", "segment"])
             .agg(hospitals=("ccn", "nunique"), cells=("cell", "nunique"), rows=("ccn", "size"))
             .reset_index())
    order = (table[table["segment"] == "commercial"].set_index("parent")["cells"]
             .reindex(table["parent"].unique(), fill_value=0).sort_values(ascending=False).index)
    table["parent"] = pd.Categorical(table["parent"], categories=list(order), ordered=True)
    return table.sort_values(["parent", "cells"], ascending=[True, False]).reset_index(drop=True)


def main() -> None:
    """Print and save the ranking; list the largest unnamed commercial names."""
    frame = rows(connect())
    table = ranking(frame)
    table.to_csv(RANKING_FILE, index=False)
    commercial = table[table["segment"] == "commercial"]
    print("commercial segment, by hospital x code cells:\n" + commercial.to_string(index=False))
    print("\nall segments:\n" + table.pivot_table(index="parent", columns="segment", values="cells",
                                                  fill_value=0, observed=True).astype(int).to_string())
    anthem = frame[(frame["parent"] == "Anthem Blue Cross (Elevance)") & (frame["segment"] == "commercial")]
    bare = anthem[anthem["bare_blue_cross"]]
    print(f"\nAnthem commercial rows relying on the bare-'Blue Cross' rule: {len(bare)} of {len(anthem)} "
          f"({len(bare) / len(anthem):.1%}); hospitals {bare['ccn'].nunique()}, cells "
          f"{(bare['ccn'] + '|' + bare['code']).nunique()}")
    unnamed = frame[(frame["parent"] == "other / unnamed") & (frame["segment"] == "commercial")]
    print("\nlargest unnamed commercial names (hospitals):\n"
          + unnamed.groupby("name")["ccn"].nunique().sort_values(ascending=False).head(15).to_string())
    print(f"\nsaved {RANKING_FILE.name}")


if __name__ == "__main__":
    main()
