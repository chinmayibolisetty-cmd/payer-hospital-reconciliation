# Data manifest

Data files are never committed. This file records what was used so the work stays reproducible.

## From the hospital project

Exported 2026-12-20 by `ingest/export_from_hospital_project.py` into `data/from_hospital_project/`.

- **Hospital repo commit:** `b3c58e40156d0410da6a629784d3174c9ed6a6c2` ([hospital-price-transparency](https://github.com/chinmayibolisetty-cmd/hospital-price-transparency), `main`, no uncommitted changes)
- **Source database:** `data/processed/hpt.duckdb` in that repo, last built 2026-12-20 15:30, SHA-256 `39ce63410ebb130504679921140fd9fd85b648c1e05d2b49809ae4cbf24231a8`. The dbt code has not changed since commit `e7709ae` (2026-12-20 15:32), which committed the switch to the 2026-12-20 price file.
- **Check:** every Parquet file was compared with its source query in both directions; no rows differ.

| File | Source table | One row per | Rows | SHA-256 |
| --- | --- | --- | --- | --- |
| stg_prices.parquet | `stg_prices` | published hospital rate | 281087 | 65ad7112a904f6a1aca7126e3ca3f6d91c52ce139dc90d980b3455d3cc12a5f1 |
| int_facility_ccn.parquet | `int_facility_ccn` | hospital facility in the price data | 419 | 97d899301ca1081dae27e0dfa5648700a7bb3e549be60822f4801ac0729c924f |
| analysis_hospitals.parquet | `analysis_hospitals` | California CMS hospital (CCN) | 378 | 812c2e45ec66bfff35a0d29759256a20d7fe8cf562a1f96c714c6b67c7bca2cb |
| stg_facilities.parquet | `stg_facilities` | hospital facility, with published and Trilliant directory NPIs | 419 | 4d9cd149644343b33f4c7ffd00be4fc77fd814379db74fc64246d341672f40ee |
| state_ccn_npi_pairs.parquet | the two state files below | state facility record with both a CCN and an NPI | 14691 | b160cdb87da86cbced2035de7033a971f725c8549fa2bf8af1b9672426c595af |
| state_facility_sites.parquet (added 2026-12-21, same hospital repo commit) | the state facility listing below | state facility record, with address and coordinates | 14878 | fcc44571f8115a1ca8b8f94525f34a559e0595e551f0fc0353d658c28584355b |

The two `state_` files come from Parquet files in the hospital repo's `data/raw/`, not from its database:

| Input | Rows used in `state_ccn_npi_pairs` | SHA-256 |
| --- | --- | --- |
| cdph_facility_locations_2026-12-16.parquet ([facility listing](https://data.chhs.ca.gov/dataset/healthcare-facility-locations)) | 7070 | 330baab593f9cc31746cac22dd8af3fc92748c7e76d7992908cc63fe269f36f8 |
| chhs_elms_aspen_crosswalk_2026-12-16.parquet ([facility crosswalk](https://data.chhs.ca.gov/dataset/licensed-facility-crosswalk)) | 7621 | 9d6b4033c88cb45877c700abb2a6ffc2aa93e11653f9d77160405faaff5be947 |

Notes for using these files:

- `stg_prices` keeps flagged rows. 100,112 of its 281,087 rows have `is_comparable_dollar = true` (fixed dollar prices that pass every quality flag). Rates come from 305 price lists covering 15 services, crawled 2026-10-02 to 2026-10-27.
- Join `stg_prices` to `int_facility_ccn` on `price_list_id`, not `facility_id`. A price list can cover several facilities, and `stg_prices.facility_id` names only one of them. The join repeats a rate for each facility on the list.
- In `int_facility_ccn`, 379 of 419 facilities have `is_usable = true`. They map to 283 CCNs, all present in `analysis_hospitals`.
- `analysis_hospitals.county_hhi_hospitals` was cast from HUGEINT to BIGINT because Parquet has no 128-bit integer. Everything else is unchanged.

- `state_ccn_npi_pairs` keeps both files and all facility types as published, so one CCN-NPI pair can appear several times, and some NPIs are clinics or nursing units that share a hospital's CCN.

## NPPES (CMS NPI registry)

Fetched 2026-12-20 by `ingest/validate_npis.py` from the [NPPES API](https://npiregistry.cms.hhs.gov/api-page), version 2.1: 1,106 NPIs, one cached JSON response each in `data/cache/nppes/`.

| File | One row per | Rows | SHA-256 |
| --- | --- | --- | --- |
| data/interim/npi_validated.parquet (rebuilt 2026-12-21 with the state and ownership rules) | hospital (CCN) and NPI | 1115 | 96e58a3f9198fa5f38790d4dadeaef6ccec5157e743051efd2a898399fa17600 |
| data/interim/npi_review.csv (working copy) | NPI whose owner needed a manual decision | 68 | 3febf3d5a597c0cf8a972711f595cedacb5672b50fe5db4560163faae66a5b3a |

- Covers 199 of the 200 primary-model hospitals. Kaiser Vacaville (050767) has no NPI in any source, so it has no row.
- `keep_flag` is true when an NPI passes the type rule (`type_ok`) and either belongs to the hospital (`owned`, explained in `ownership_reason`, which also covers the California rule) or was marked `keep` in review: 660 rows, down from 730 on type alone.
- Decisions come only from `ingest/npi_decisions.csv` (in git): all 68 review rows, 28 keep and 40 reject. `npi_review.csv` is rewritten on every run as a working copy, and the run stops if it holds a decision that is not in `npi_decisions.csv`.
- `tests/test_rerun_from_clean.py` rebuilds everything in an empty folder, answering NPPES requests from the cache, and checks the kept set against a pinned count (660) and checksum.
- `suggested_decision` comes from `ingest/npi_suggestions.csv` (in git) and never keeps an NPI by itself.
- `distance_km` is empty when the state listing has no facility at the NPPES address.
- 28 NPIs were not found in NPPES (`in_nppes = false`).

## Insurer files

None yet.
