"""Export tables from the hospital price transparency project to Parquet.

Reads that project's DuckDB file (read-only) and its two California state facility
files, writes one Parquet file per query to data/from_hospital_project/, checks each
file against its source query, and prints
the row counts and checksums to record in data/MANIFEST.md.

Usage: python ingest/export_from_hospital_project.py
"""

import hashlib
import subprocess
from pathlib import Path

import duckdb

HOSPITAL_REPO = Path.home() / "Projects" / "hospital-price-transparency"
SOURCE_DB = HOSPITAL_REPO / "data" / "processed" / "hpt.duckdb"
OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "from_hospital_project"

RAW_DIR = HOSPITAL_REPO / "data" / "raw"
STATE_LOCATIONS = RAW_DIR / "cdph_facility_locations_2026-12-16.parquet"
STATE_CROSSWALK = RAW_DIR / "chhs_elms_aspen_crosswalk_2026-12-16.parquet"

# One row per state facility record that has both a CCN and an NPI, as published. Both
# files and all facility types are kept: nothing is judged here. A campus flagged
# USE PARENT MATCH carries its parent hospital's CCN.
STATE_PAIRS = f"""
    select 'cdph_locations' as state_file, FACID as state_facility_id,
           FACNAME as facility_name, FAC_FDR as facility_type,
           LICENSE_NUMBER as license_number, CCN as ccn, NPI as npi,
           coalesce(FLAG = 'USE PARENT MATCH', false) as uses_parent_ccn
    from read_parquet('{STATE_LOCATIONS}')
    where CCN is not null and NPI is not null
    union all
    select 'chhs_crosswalk', ELMS_FACID, FACNAME, FAC_FDR, LICENSE_NUMBER, CCN, NPI, null
    from read_parquet('{STATE_CROSSWALK}')
    where CCN is not null and NPI is not null
"""

# Address and coordinates of every facility in the state listing. Used to place hospitals
# and NPPES addresses on a map without sending anything to an online geocoder.
STATE_SITES = f"""
    select FACID as state_facility_id, FACNAME as facility_name, FAC_FDR as facility_type,
           CCN as ccn, ADDRESS as address, CITY as city, ZIP as zip_code,
           LATITUDE::double as latitude, LONGITUDE::double as longitude
    from read_parquet('{STATE_LOCATIONS}')
"""

# File name -> query. Parquet has no 128-bit integer, so DuckDB would silently write
# the HUGEINT county_hhi_hospitals as a float; cast it to keep it an integer.
EXPORTS: dict[str, str] = {
    "stg_prices": "select * from stg_prices",
    "int_facility_ccn": "select * from int_facility_ccn",
    "analysis_hospitals": (
        "select * replace (county_hhi_hospitals::bigint as county_hhi_hospitals)"
        " from analysis_hospitals"
    ),
    "stg_facilities": "select * from stg_facilities",
    "state_ccn_npi_pairs": STATE_PAIRS,
    "state_facility_sites": STATE_SITES,
}


def git(*args: str) -> str:
    """Return the output of a read-only git command in the hospital repo."""
    return subprocess.run(
        ["git", "-C", str(HOSPITAL_REPO), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def export_query(con: duckdb.DuckDBPyConnection, name: str, query: str, out_dir: Path) -> int:
    """Write one query to Parquet, verify it matches the source, return its row count."""
    path = out_dir / f"{name}.parquet"
    con.execute(f"copy ({query}) to '{path}' (format parquet, compression zstd)")
    # EXCEPT ALL in both directions: same rows, same values, same number of copies.
    parquet = f"select * from read_parquet('{path}')"
    for left, right in ((query, parquet), (parquet, query)):
        diff = con.execute(
            f"select count(*) from (({left}) except all ({right}))"
        ).fetchone()[0]
        if diff:
            raise ValueError(f"{name}: {diff} rows differ between source and Parquet")
    return con.execute(f"select count(*) from ({parquet})").fetchone()[0]


def main(out_dir: Path = OUT_DIR) -> None:
    """Export every query and print what the manifest needs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    dirty = "yes" if git("status", "--porcelain") else "no"
    print(f"hospital repo commit {git('rev-parse', 'HEAD')} (uncommitted changes: {dirty})")
    with duckdb.connect(str(SOURCE_DB), read_only=True) as con:
        for name, query in EXPORTS.items():
            rows = export_query(con, name, query, out_dir)
            digest = hashlib.sha256((out_dir / f"{name}.parquet").read_bytes()).hexdigest()
            print(f"{name}.parquet\t{rows} rows\t{digest}")


if __name__ == "__main__":
    main()
