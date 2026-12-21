# Data manifest

Data files are never committed. This file records what was used so the work stays reproducible.

## From the hospital project

Exported 2026-12-20 by `ingest/export_from_hospital_project.py` into `data/from_hospital_project/`.

- **Hospital repo commit:** `b3c58e40156d0410da6a629784d3174c9ed6a6c2` ([hospital-price-transparency](https://github.com/chinmayibolisetty-cmd/hospital-price-transparency), `main`, no uncommitted changes)
- **Source database:** `data/processed/hpt.duckdb` in that repo, last built 2026-12-20 15:30, SHA-256 `39ce63410ebb130504679921140fd9fd85b648c1e05d2b49809ae4cbf24231a8`. The dbt code has not changed since commit `e7709ae` (2026-12-20 15:32), which committed the switch to the 2026-12-20 price file.
- **Check:** every Parquet file was compared with its source table in both directions; no rows differ.

| File | Source table | One row per | Rows | SHA-256 |
| --- | --- | --- | --- | --- |
| stg_prices.parquet | `stg_prices` | published hospital rate | 281087 | 65ad7112a904f6a1aca7126e3ca3f6d91c52ce139dc90d980b3455d3cc12a5f1 |
| int_facility_ccn.parquet | `int_facility_ccn` | hospital facility in the price data | 419 | 97d899301ca1081dae27e0dfa5648700a7bb3e549be60822f4801ac0729c924f |
| analysis_hospitals.parquet | `analysis_hospitals` | California CMS hospital (CCN) | 378 | 812c2e45ec66bfff35a0d29759256a20d7fe8cf562a1f96c714c6b67c7bca2cb |

Notes for using these files:

- `stg_prices` keeps flagged rows. 100,112 of its 281,087 rows have `is_comparable_dollar = true` (fixed dollar prices that pass every quality flag). Rates come from 305 price lists covering 15 services, crawled 2026-10-02 to 2026-10-27.
- Join `stg_prices` to `int_facility_ccn` on `price_list_id`, not `facility_id`. A price list can cover several facilities, and `stg_prices.facility_id` names only one of them. The join repeats a rate for each facility on the list.
- In `int_facility_ccn`, 379 of 419 facilities have `is_usable = true`. They map to 283 CCNs, all present in `analysis_hospitals`.
- `analysis_hospitals.county_hhi_hospitals` was cast from HUGEINT to BIGINT because Parquet has no 128-bit integer. Everything else is unchanged.

## Insurer files

None yet.
