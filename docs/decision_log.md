# Decision log

One line per work session.

| Date | Task | Claude Code suggested | What I chose and why |
| --- | --- | --- | --- |
| 2026-12-20 | Project setup and export from the hospital project | Repeatable export script that checks each Parquet file against its source table; `analysis_hospitals` (378 California hospitals) as "the hospitals table", since no table has that name and `stg_cms_hospitals` covers all states without system, bed or market columns | Same conventions as the hospital project, plus pre-registration before results; exports are `stg_prices`, `int_facility_ccn` and the hospitals table. Hospitals table = `analysis_hospitals`, confirmed (closed) |
