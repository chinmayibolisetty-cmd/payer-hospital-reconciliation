"""Check every NPI linked to the 200 primary-model hospitals against NPPES.

NPPES is the CMS registry of NPIs. The hospital project's NPI lists mix hospitals with
clinics, physician groups and other units, so each NPI is looked up and kept only if
NPPES says it is an organization whose primary taxonomy is a hospital.

Responses are cached in data/cache/nppes/, one JSON file per NPI, and a cached NPI is
never requested again. Delete a cache file to refresh it.

Usage: python ingest/validate_npis.py
"""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
EXPORTS = ROOT / "data" / "from_hospital_project"
CACHE_DIR = ROOT / "data" / "cache" / "nppes"
OUT_FILE = ROOT / "data" / "interim" / "npi_validated.parquet"

API_URL = "https://npiregistry.cms.hhs.gov/api/?version=2.1&number={npi}"
SECONDS_BETWEEN_REQUESTS = 0.3
MAX_ATTEMPTS = 4

ORGANIZATION = "NPI-2"  # NPI-1 is an individual person.
# 282N general acute care (including critical access and children's), 283X
# rehabilitation hospital, 284 special hospital. Leaves out psychiatric (283Q) and
# long-term care (282E) hospitals and hospital units (273), which are not the acute care
# hospital whose prices we compare.
HOSPITAL_TAXONOMIES = ("282N", "283X", "284")

EXPECTED_HOSPITALS = 200

# The hospital project's primary model 6.1 sample: acute care hospitals with a comparable
# commercial rate for a quality-model service, a star rating, beds and county income.
SAMPLE_QUERY = f"""
    select distinct h.ccn
    from read_parquet('{EXPORTS}/analysis_hospitals.parquet') as h
    join read_parquet('{EXPORTS}/int_facility_ccn.parquet') as l
        on l.ccn = h.ccn and l.is_usable
    join read_parquet('{EXPORTS}/stg_prices.parquet') as p using (price_list_id)
    where h.hospital_type = 'Acute Care Hospitals'
      and h.has_rating and h.beds > 0 and h.county_income is not null
      and p.in_quality_model and p.is_comparable_dollar
      and p.line_of_business in ('Commercial', 'Exchange/individual')
"""

# One row per hospital and NPI. An NPI found in several sources lists all of them.
LINKS_QUERY = f"""
    with sample as ({SAMPLE_QUERY}),
    facilities as (
        select l.ccn, f.npi_published, f.npi_directory
        from read_parquet('{EXPORTS}/int_facility_ccn.parquet') as l
        join read_parquet('{EXPORTS}/stg_facilities.parquet') as f using (facility_id)
        where l.is_usable
    ),
    links as (
        select ccn, unnest(npi_published) as npi, 'hospital file' as source from facilities
        union
        select ccn, unnest(npi_directory), 'Trilliant' from facilities
        union
        select ccn, npi, 'state'
        from read_parquet('{EXPORTS}/state_ccn_npi_pairs.parquet')
    )
    select ccn, trim(npi) as npi, string_agg(distinct source, '; ' order by source) as source
    from links
    join sample using (ccn)
    group by 1, 2
    order by 1, 2
"""


def keep_npi(enumeration_type: str | None, taxonomy_code: str | None) -> bool:
    """True for an organization whose primary taxonomy is a hospital type we compare."""
    return enumeration_type == ORGANIZATION and (taxonomy_code or "").startswith(
        HOSPITAL_TAXONOMIES
    )


def request_json(url: str) -> dict:
    """GET a URL as JSON, waiting longer after each busy or failed response."""
    request = urllib.request.Request(url, headers={"User-Agent": "npi-validation/1.0"})
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError) as error:
            code = getattr(error, "code", None)
            # Other 4xx codes will not change on a retry.
            permanent = code is not None and code < 500 and code != 429
            if permanent or attempt == MAX_ATTEMPTS:
                raise
            time.sleep(5 * 2**attempt)
    raise AssertionError("unreachable")


def fetch_npi(
    npi: str,
    cache_dir: Path = CACHE_DIR,
    get: Callable[[str], dict] = request_json,
    delay: float = SECONDS_BETWEEN_REQUESTS,
) -> dict:
    """Return the NPPES response for one NPI, from the cache if it is there."""
    path = cache_dir / f"{npi}.json"
    if path.exists():
        return json.loads(path.read_text())
    response = get(API_URL.format(npi=npi))
    # NPPES reports errors with HTTP 200, so check the body before caching it.
    if "results" not in response:
        raise ValueError(f"NPPES error for {npi}: {response}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    # Write then rename, so an interrupted run never leaves half a cache file.
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(response))
    partial.rename(path)
    time.sleep(delay)
    return response


def parse_response(npi: str, response: dict) -> dict:
    """Pull the fields we keep out of one NPPES response.

    An NPI that NPPES does not return (deactivated or never issued) gets empty fields,
    so the keep rule flags it. Individuals' names are not stored.
    """
    record = next((r for r in response["results"] if str(r["number"]) == npi), {})
    basic = record.get("basic", {})
    primary = next((t for t in record.get("taxonomies", []) if t.get("primary")), {})
    location = next(
        (a for a in record.get("addresses", []) if a.get("address_purpose") == "LOCATION"), {}
    )
    enumeration_type = record.get("enumeration_type")
    return {
        "npi": npi,
        "enumeration_type": enumeration_type,
        "org_name": basic.get("organization_name"),
        "taxonomy_code": primary.get("code"),
        "taxonomy_description": primary.get("desc"),
        "state": location.get("state"),
        "in_nppes": bool(record),
        "keep_flag": keep_npi(enumeration_type, primary.get("code")),
    }


def load_links() -> pd.DataFrame:
    """Every hospital-NPI link for the sample, after checking the sample is complete."""
    with duckdb.connect() as con:
        n_hospitals = con.execute(f"select count(*) from ({SAMPLE_QUERY})").fetchone()[0]
        if n_hospitals != EXPECTED_HOSPITALS:
            raise ValueError(f"Expected {EXPECTED_HOSPITALS} hospitals, found {n_hospitals}")
        return con.execute(LINKS_QUERY).df()


def main() -> None:
    """Look up every linked NPI and save the result."""
    links = load_links()
    npis = sorted(links["npi"].unique())
    print(f"{len(links)} links, {len(npis)} NPIs, {links['ccn'].nunique()} hospitals")
    records = []
    for i, npi in enumerate(npis, start=1):
        records.append(parse_response(npi, fetch_npi(npi)))
        if i % 100 == 0:
            print(f"{i}/{len(npis)}", flush=True)
    validated = links.merge(pd.DataFrame(records), on="npi", validate="many_to_one")
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    validated.to_parquet(OUT_FILE, index=False)
    print(f"{OUT_FILE.name}: {len(validated)} rows, {validated['keep_flag'].sum()} kept")


if __name__ == "__main__":
    main()
