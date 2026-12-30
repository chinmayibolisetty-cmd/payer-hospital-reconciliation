# Project rules for Claude Code

## Goal
Compare the negotiated rates that insurers publish with the rates that hospitals publish for the same California hospitals, services and payers, and measure how often and by how much they disagree. Portfolio project for data analyst / data scientist roles. Builds on `~/Projects/hospital-price-transparency` (the "hospital project").

## Layout
Folders marked (planned) do not exist yet.
- `ingest/` Python scripts that bring sources into `data/` and log row counts
- `data/from_hospital_project/` Parquet exports from the hospital project, written by `ingest/export_from_hospital_project.py`
- `data/cache/nppes/` cached NPPES API responses, one JSON file per NPI; `data/cache/tic_*.parquet` cached HEAD results and network names for insurer files; `data/interim/` intermediate files such as `npi_validated.parquet`, `tic_inventory.parquet`, `tic_inventory_insurers/` (inventories of other insurers' TOCs, by `ingest/inventory_insurers.py`) `tic_screen/` (pass-1 screens of network parts by `ingest/network_extract.py`) and `tic/` (rows extracted from insurer files by `ingest/tic_extract.py`, or by `ingest/colab_extract_tic.ipynb` in Colab)
- `data/raw/` downloaded reference files with the date in the name (e.g. `cms_hospital_enrollments_2026-11-12.csv`); `data/processed/` (planned) derived data
- `ingest/npi_suggestions.csv`, `ingest/npi_decisions.csv` suggested and final decisions on NPIs sent to manual review; decisions are made only in `npi_decisions.csv`
- `data/MANIFEST.md` source, date, row count and SHA-256 of every data file used
- `dbt/` (planned) models: staging -> intermediate -> marts
- `analysis/` `PLAN.md` (pre-registration, draft until tagged), then statistics and results; `reconcile.py` (pairs, categories, dry runs) and `handcheck_keys.csv` (current 50-pair hand check, matching keys only, filled in by me), `handcheck_round1.csv` and `handcheck_round2.csv` (rounds with my results), `s8_multi_site_npis.csv` and `s8b_multi_site_npis.csv` (NPIs excluded in S8, exact addresses, and S8b, within 100 house numbers), `crosschecks.py` (Cross-check A, NPI enrollment; Cross-check B, TIN vs. EIN), `results_blue_shield.py` and `RESULTS_blue_shield.md` (Blue Shield results under the tagged plan: full report in reports/private/, the tracked file is the aggregate-only version from `write_public`), `causes_blue_shield.py` (Step 5 rules v1; CAUSES_blue_shield.md and causes_blue_shield_pairs.csv in reports/private/), `rules_v2.py` and `RULES_V2_blue_shield.md` (rules v2 candidates, aggregates), `causes_v2.py` and `CAUSES_V2_dev_summary.md` (Step 5 rules v2 scored on the dev half, aggregates; `export` writes the test half for labeling to reports/private/), `score_causes_test.py` and `CAUSES_test_scores.md` (rules v1 vs. frozen v2 on the test half, aggregates; `blind` writes 20 rows for a second labeler to reports/private/), `second_labeler.py` (context sheet for the blind rows; Cohen's kappa into `LABEL_AGREEMENT.md`), `timing_blue_shield.py` and `TIMING_blue_shield.md` (timing step 2, aggregates; the single-system result in reports/private/), `gates_insurers.py` and `GATES_insurers.md` (inclusion gate per other insurer, counts only), `gold_causes.py` (Step 5 gold set builder; writes reports/private/gold_causes.csv, `true_cause` and `note` filled in by me)
- `ingest/bsc_plan_mapping_proposed.csv` hospital-side Blue Shield payer/plan names with row counts and proposed product type, written by `ingest/hospital_bsc.py`
- `ingest/hospital_insurer_ranking.csv` hospital-side counts by insurer parent and segment, written by `ingest/hospital_insurers.py`
- `ingest/hospital_insurer_products.csv` hospital-side commercial counts by insurer and product type, written by `ingest/hospital_insurers.py`; it picks each insurer's representative product (`python ingest/network_extract.py representatives`)
- `ingest/npi_enrollment_review.csv` kept NPIs enrolled with CMS under a different CCN (Cross-check A); decisions are made in its `my_decision` column
- `ingest/disk_guard.py` pauses a running extraction while free disk is under 1 GB
- `ingest/bsc_monthly.py` earlier-month Blue Shield 1344 files for the timing test (one month at a time)
- `reports/private/` (untracked) every file that names hospitals or systems with mismatch details: gold set, per-hospital and per-system tables, CAUSES_*, full RESULTS
- `tests/` pytest
- `docs/guide.md` the build guide (Markdown export); reference for the plan
- `docs/decision_log.md` one line per session: what Claude suggested vs. what I chose
- `docs/compliance_issues.md` problems in how insurer and hospital files are published, for the audit report

## Rules
- Never commit data. In `data/`, only `MANIFEST.md` is tracked. Never commit any `.parquet` or `.duckdb` file, or `.env`.
- Secrets live only in `.env`. Never print them or put them in code, logs, docs or commit messages.
- Record every data file in `data/MANIFEST.md` when it is added or replaced.
- Treat the hospital project as read-only from here: open its DuckDB file with `read_only=True` and change nothing in that repo. To refresh the exports, rerun the export script and update the manifest, including the hospital repo's commit hash.
- Join `stg_prices` to `int_facility_ccn` on `price_list_id`, never on `facility_id`. A price list can cover several facilities, and `stg_prices.facility_id` names only one of them. The join repeats a rate for each facility on the list, so for hospital-level work first take distinct `ccn, price_list_id` pairs where `is_usable`.
- The laptop has little free disk space. Never download full insurer files locally; filtering happens in Colab or Codespaces, and only small Parquet files come back.
- Prefer Parquet over CSV. Keep only needed columns.
- Python: type hints, docstrings, small functions. Write a pytest for every transform.
- Explain every statistical choice in a comment (why this model, test or threshold).
- Before installing a new package, ask me first and add it to `requirements.txt`.
- The Python environment lives under `~/venvs/`, outside the project.
- Show me each command before running anything that deletes files or uses the network.

## Privacy until the notice period ends (my decision, 2026-12-29)
- Files naming hospitals or systems with mismatch details go only to `reports/private/` (gitignored). Push aggregate results only until the two-week notice period is complete.
- Do not rewrite git history; already-pushed files that name hospitals are listed in `docs/decision_log.md` for my decision.

## Decision log
- Add one line to `docs/decision_log.md` per work session: date, task, what Claude suggested, what I chose and why.
- Never record a choice I did not make. If something is still open, say so.

## Pre-registration before results
- Write `analysis/PLAN.md` before computing any insurer-vs-hospital comparison: questions, sample, matching rules, what counts as agreement, exclusions, models, sensitivity checks.
- I approve the plan, then it is committed and tagged `preregistration-v1`. No result is computed before that tag exists.
- Before the tag, only look at each source on its own (coverage, formats, data quality). Test the comparison code on shuffled or synthetic data only.
- Amendments get a decision log entry saying what had been seen at the time, and a new tag (`preregistration-v2`, ...).
- Anything not in the plan needs a decision log entry and is labeled exploratory.

## Ethics
- Never present a negotiated rate as a patient's cost.
- A mismatch between two files is not proof that either party is wrong or acting in bad faith. Report possible benign causes (dates, plan, units, billing class, bundling).
- Never rank hospitals on price alone; always show quality and data coverage.
- Report safety-net and rural hospitals separately.
- No patient-level data, ever.
