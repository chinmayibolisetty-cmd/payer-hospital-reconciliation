"""Cross-checks of the hospital key before the tag (no rate values).

A. CMS Hospital Enrollments: is each kept NPI enrolled under the same CCN?
B. Insurer TINs vs. the hospital EINs in the hospital price-file names, per pair.

Usage:
  python analysis/crosschecks.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
sys.path.insert(0, str(ROOT / "ingest"))
import hospital_bsc as hb  # noqa: E402

ENROLLMENTS = ROOT / "data" / "raw" / "cms_hospital_enrollments_2026-11-12.csv"
NPI_FILE = ROOT / "data" / "interim" / "npi_validated.parquet"
REVIEW_FILE = ROOT / "ingest" / "npi_enrollment_review.csv"
EIN_PREFIX = re.compile(r"^(\d{2}-?\d{7})(?=[_-])")  # CMS file-name convention: <EIN>_<name>_standardcharges


# ---------------------------------------------------------------- A. enrollments

def enrollment_links(path: Path = ENROLLMENTS) -> pd.DataFrame:
    """(npi, ccn) pairs from the enrollment file. A unit enrollment also counts for its parent
    hospital's CCN ("CAH OR HOSPITAL CCN"), since units bill under the hospital."""
    frame = pd.read_csv(path, dtype=str, usecols=["NPI", "CCN", "CAH OR HOSPITAL CCN", "ORGANIZATION NAME"])
    own = frame[["NPI", "CCN", "ORGANIZATION NAME"]].rename(columns={"CCN": "ccn"})
    parent = frame[["NPI", "CAH OR HOSPITAL CCN", "ORGANIZATION NAME"]].rename(columns={"CAH OR HOSPITAL CCN": "ccn"})
    links = pd.concat([own, parent]).dropna(subset=["NPI", "ccn"])
    links = links.rename(columns={"NPI": "npi", "ORGANIZATION NAME": "enrolled_name"})
    links["ccn"] = links["ccn"].str.strip()
    return links.drop_duplicates(["npi", "ccn"])


def enrollment_status(kept: pd.DataFrame, enrolled: pd.DataFrame) -> pd.DataFrame:
    """For each kept (ccn, npi): confirmed / enrolled under a different CCN / not in the file."""
    by_npi = enrolled.groupby("npi").agg(ccns=("ccn", lambda c: sorted(set(c))),
                                         names=("enrolled_name", lambda n: sorted(set(n.dropna()))))
    rows = []
    for link in kept.itertuples(index=False):
        if link.npi not in by_npi.index:
            status, ccns, names = "not in file", [], []
        else:
            ccns, names = by_npi.loc[link.npi, "ccns"], by_npi.loc[link.npi, "names"]
            status = "confirmed" if link.ccn in ccns else "different CCN"
        rows.append({"ccn": link.ccn, "npi": link.npi, "status": status,
                     "enrolled_ccns": "; ".join(ccns), "enrolled_names": "; ".join(names)})
    return pd.DataFrame(rows)


def kept_links() -> pd.DataFrame:
    """Kept (ccn, npi) links with NPPES name and source."""
    links = pd.read_parquet(NPI_FILE, columns=["ccn", "npi", "org_name", "source", "keep_flag"])
    return links[links["keep_flag"]].drop(columns="keep_flag")


def write_review(status: pd.DataFrame, kept: pd.DataFrame, path: Path = REVIEW_FILE) -> pd.DataFrame:
    """'Different CCN' links go to review, with an empty my_decision column (keep / reject)."""
    names = pd.read_parquet(hb.EXPORTS / "analysis_hospitals.parquet", columns=["ccn", "hospital_name"])
    review = (status[status["status"] == "different CCN"]
              .merge(kept, on=["ccn", "npi"]).merge(names, on="ccn", how="left"))
    review = review[["ccn", "hospital_name", "npi", "org_name", "source", "enrolled_ccns", "enrolled_names"]]
    review = review.assign(my_decision="", decision_reason="")
    review.to_csv(path, index=False)
    return review


# ---------------------------------------------------------------- B. TIN vs EIN

def ein_from_url(url: str | None, license_number: str | None) -> str | None:
    """EIN (9 digits) at the start of the price-file name, unless it is the state license number."""
    name = unquote(urlsplit(url or "").path.split("/")[-1])
    match = EIN_PREFIX.match(name)
    if not match:
        return None
    digits = match.group(1).replace("-", "")
    return None if digits == str(license_number or "") else digits


def price_list_eins() -> dict[str, str]:
    """price_list_id -> EIN from the price-file name."""
    facilities = pd.read_parquet(hb.EXPORTS / "stg_facilities.parquet", columns=["price_list_id", "mrf_url", "license_number"])
    eins = {}
    for pid, url, license_number in facilities.drop_duplicates("price_list_id").itertuples(index=False):
        ein = ein_from_url(url, license_number)
        if ein:
            eins[pid] = ein
    return eins


def tin_digits(tin: str | None) -> str | None:
    """A TIN as 9 digits, or None."""
    digits = re.sub(r"\D", "", str(tin or ""))
    return digits if len(digits) == 9 else None


def tin_check(insurer: pd.DataFrame, hospital: pd.DataFrame, eins: dict[str, str]) -> pd.DataFrame:
    """Per pair (cell on both sides): match / mismatch / no EIN."""
    ins = insurer.assign(tin9=insurer["tin"].map(tin_digits)).groupby(["ccn", "code"])["tin9"].apply(lambda s: set(s.dropna()))
    hos = hospital.assign(ein=hospital["price_list_id"].map(eins)).groupby(["ccn", "code"])["ein"].apply(lambda s: set(s.dropna()))
    rows = []
    for cell in sorted(set(ins.index) & set(hos.index)):
        tins, eins_cell = ins[cell], hos[cell]
        result = "no EIN" if not eins_cell else ("match" if tins & eins_cell else "mismatch")
        rows.append({"ccn": cell[0], "code": cell[1], "result": result,
                     "insurer_tins": "; ".join(sorted(tins)), "hospital_eins": "; ".join(sorted(eins_cell))})
    return pd.DataFrame(rows)


def main() -> None:
    """Print both cross-checks (counts only) and write the enrollment review file."""
    import reconcile as rc
    kept = kept_links()
    status = enrollment_status(kept, enrollment_links())
    print("Cross-check A, kept NPI links (660):", status["status"].value_counts().to_dict())
    review = write_review(status, kept)
    print(f"  'different CCN' links sent to review: {len(review)} -> {REVIEW_FILE.relative_to(ROOT)}")

    insurer, _ = rc.insurer_rows("1344")
    hospital = rc.hospital_rows("1344 primary")
    cells = set(zip(insurer["ccn"], insurer["code"])) & set(zip(hospital["ccn"], hospital["code"]))
    used = insurer[[c in cells for c in zip(insurer["ccn"], insurer["code"])]][["ccn", "npi"]].drop_duplicates()
    used = used.merge(status, on=["ccn", "npi"], how="left")
    print("  NPI links supplying primary pairs:", used["status"].value_counts().to_dict())
    print(f"  S9 pairs (all insurer NPIs confirmed for the CCN): {len(rc.s9_cells(insurer, hospital, status))}")

    tins = tin_check(insurer, hospital, price_list_eins())
    print("Cross-check B, primary pairs:", tins["result"].value_counts().to_dict(),
          f"(hospitals: {tins.groupby('result')['ccn'].nunique().to_dict()})")


if __name__ == "__main__":
    main()
