"""Export tables from the hospital price transparency project to Parquet.

Reads that project's DuckDB file read-only, writes one Parquet file per table to
data/from_hospital_project/, checks each file against its source table, and prints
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

# Table -> SELECT list. Parquet has no 128-bit integer, so DuckDB would silently write
# the HUGEINT county_hhi_hospitals as a float; cast it to keep it an integer.
TABLES: dict[str, str] = {
    "stg_prices": "*",
    "int_facility_ccn": "*",
    "analysis_hospitals": (
        "* replace (county_hhi_hospitals::bigint as county_hhi_hospitals)"
    ),
}


def git(*args: str) -> str:
    """Return the output of a read-only git command in the hospital repo."""
    return subprocess.run(
        ["git", "-C", str(HOSPITAL_REPO), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def export_table(con: duckdb.DuckDBPyConnection, table: str, columns: str) -> int:
    """Write one table to Parquet, verify it matches the source, return its row count."""
    path = OUT_DIR / f"{table}.parquet"
    query = f"select {columns} from {table}"
    con.execute(f"copy ({query}) to '{path}' (format parquet, compression zstd)")
    # EXCEPT ALL in both directions: same rows, same values, same number of copies.
    parquet = f"select * from read_parquet('{path}')"
    for left, right in ((query, parquet), (parquet, query)):
        diff = con.execute(
            f"select count(*) from (({left}) except all ({right}))"
        ).fetchone()[0]
        if diff:
            raise ValueError(f"{table}: {diff} rows differ between source and Parquet")
    return con.execute(f"select count(*) from ({parquet})").fetchone()[0]


def main() -> None:
    """Export every table and print what the manifest needs."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dirty = "yes" if git("status", "--porcelain") else "no"
    print(f"hospital repo commit {git('rev-parse', 'HEAD')} (uncommitted changes: {dirty})")
    with duckdb.connect(str(SOURCE_DB), read_only=True) as con:
        for table, columns in TABLES.items():
            rows = export_table(con, table, columns)
            digest = hashlib.sha256((OUT_DIR / f"{table}.parquet").read_bytes()).hexdigest()
            print(f"{table}.parquet\t{rows} rows\t{digest}")


if __name__ == "__main__":
    main()
