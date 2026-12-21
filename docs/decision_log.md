# Decision log

One line per work session.

| Date | Task | Claude Code suggested | What I chose and why |
| --- | --- | --- | --- |
| 2026-12-20 | Project setup and export from the hospital project | Repeatable export script that checks each Parquet file against its source table; `analysis_hospitals` (378 California hospitals) as "the hospitals table", since no table has that name and `stg_cms_hospitals` covers all states without system, bed or market columns | Same conventions as the hospital project, plus pre-registration before results; exports are `stg_prices`, `int_facility_ccn` and the hospitals table. Hospitals table = `analysis_hospitals`, confirmed (closed) |
| 2026-12-20 | NPI validation; matching plan (planned, before any insurer data) | Exported `stg_facilities` and the state CCN-NPI pairs; checked 1,106 NPIs in NPPES: 730 of 1,115 hospital-NPI links pass the keep rule, 199 of 200 hospitals keep at least one, Kaiser Vacaville has none. Flagged that the rule does not check whose NPI it is: 31 of 79 kept Kaiser links belong to other organizations, 27 of them at VA medical center addresses. Suggested an ownership check before matching | Keep an NPI if it is an organization with primary taxonomy 282N, 283X or 284. Match insurer files on NPI first; TIN is a cross-check only. Report Kaiser separately, because its hospitals mainly serve its own plan. Open: whether to add the ownership check |
