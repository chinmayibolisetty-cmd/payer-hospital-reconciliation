# Insurer vs. Hospital Price Reconciliation: Step-by-Step Build Guide

Dec 20, 2026 · Chinmayi Bolisetty

## Project overview

This project checks whether California hospitals and their insurers publish the same negotiated price for the same service, and, where they disagree, explains why. It takes about 8 weeks at 8–12 hours a week, reuses most of your hospital pipeline, and ends with a follow-up re-run after the new federal insurer-file rules apply in 2027.

**Working title:** *Two Sides of the Same Price: Reconciling Hospital and Insurer Price Disclosures in California*

**Research questions**

1. For the same hospital, service and insurer, how often do the hospital’s posted rate and the insurer’s posted rate agree exactly, within 10%, or not at all?
2. What explains the disagreements? Classify every mismatch into a defined set of causes (wrong rate type, professional vs. facility fee, different plan or network, outdated contract, unit or per-diem differences, “zombie” rates, true conflicts).
3. Do agreement rates differ by insurer, service type (procedures vs. imaging and labs) or hospital system?
4. (Follow-up, 2027) Does agreement improve once insurers report under the October 2026 federal rule?

**Why this is new.** Earlier studies measured *how often* the two sources disagree, but not *why*. A 2026 Trilliant Health study of 450 hospitals found most rates differ by more than 10% but did not classify the causes; a Mississippi study found high agreement for one insurer’s maternity services and only suggested reasons. Your contribution is the cause analysis, done carefully in California, with a pre-registered plan and a before-and-after test of the new rule.

**What you will ship**

| Deliverable | Shows |
| --- | --- |
| A streaming pipeline that extracts California hospital rates from multi-gigabyte insurer files in the cloud | Big-data engineering, cost and storage discipline |
| A reconciliation model linking insurer rates to your hospital data by NPI, tax ID, service and plan | Entity resolution, data modeling |
| Agreement rates with confidence intervals, pre-registered in Git | Statistics, research rigor |
| A mismatch-cause classifier, rules plus an LLM, validated on hand-labeled cases | Applied AI with honest evaluation |
| An offline audit dashboard and a two-page brief | Communication |

**Who would use it:** insurers and hospitals checking their own disclosures, employers and price-comparison companies relying on either source, and regulators enforcing both rules.

## Step 0: Scope and setup (week 1)

Keep the scope narrow enough to finish: two insurers, the same California hospitals and the same services you already cleaned.

| Choice | Recommendation | Why |
| --- | --- | --- |
| Insurer 1 | Blue Shield of California | The largest insurer in your hospital data (5,679 rates), and it publishes its files |
| Insurer 2 | Aetna | Second-largest national insurer in your data, and also in the Trilliant study, so you can compare results |
| Hospitals | Your 200 acute care hospitals with a CMS ID | The crosswalk (license, NPI, CCN) is already built |
| Services | Your 10 quality-model services plus MS-DRG 807 and 788 | Already standardized; mixes procedures, imaging, labs and inpatient stays |
| Snapshot | One month of insurer files, matched to the closest hospital file date | Keeps storage and run time small |

1. **Create a new GitHub repo** named `payer-hospital-reconciliation`, with the same layout as your hospital project (`ingest/`, `dbt/`, `analysis/`, `llm/`, `dashboard/`, `docs/`) and a new `CLAUDE.md` that copies your rules on storage, testing, ethics and pre-registration.
2. **Reuse, don’t copy, the hospital project.** From the hospital repo, export three small Parquet files and treat them as inputs: the cleaned hospital rates (`stg_prices`, the 10 services plus the 2 DRGs), the facility crosswalk (`int_facility_ccn` with NPIs and license numbers) and the hospital table. Record their commit hash in `data/MANIFEST.md`, so it’s clear exactly which version you used.
3. **Reuse the Python environment** (`~/venvs/hpt`) and add one package: `ijson`, for reading huge JSON files piece by piece.
4. **Start the decision log** on day one, exactly as before.
5. **Ask Claude Code first** to read `CLAUDE.md` and this guide, then propose the repo structure before writing code.

## Step 1: Understand the insurer files (week 1)

Insurers publish their negotiated rates under the federal Transparency in Coverage (TiC) rule as huge JSON files. One insurer’s monthly release can run to hundreds of gigabytes, and the whole national dataset is over 100 terabytes, so understanding the structure first saves weeks.

**How the files are organized**

| File | What it holds | How you use it |
| --- | --- | --- |
| Table of contents (index) | Lists plans and points to the in-network rate files they share | Find the few files that cover California hospitals |
| In-network rate files | Every negotiated rate: service code, provider and price | The core data |
| Provider reference files (sometimes separate) | Groups of providers (NPI lists and tax ID) referenced by number | Resolve which hospital each rate belongs to |
| Allowed-amount files | Out-of-network payments | Not needed here |

**Fields you’ll use** (confirm the exact names against CMS’s schema in its `price-transparency-guide` GitHub repository during week 1):

- **Service:** `billing_code_type` (CPT, HCPCS, MS-DRG) and `billing_code`.
- **Provider:** a list of NPIs plus a tax ID (TIN), either inline or through a provider reference ID.
- **Price:** `negotiated_type` (negotiated, derived, fee schedule, percentage, per diem), `negotiated_rate`, `billing_class` (professional or institutional), `service_code` (place of service), `billing_code_modifier` and `expiration_date`.

**Known traps to plan for**

- **Zombie rates:** prices for services a provider would never perform. They can make up a large share of a raw file, so restrict to hospital NPIs and plausible services early.
- **Rate types that aren’t dollars:** percentage and per-diem rates can’t be compared directly, just like in your hospital data.
- **Duplicates:** the same rate repeated across many plans.
- **Professional vs. institutional:** your hospital project compares facility (institutional) prices, so keep only institutional rates as the main measure.

**The 2026 rule change.** The October 2026 Transparency in Coverage final rules move insurer files to one file per provider network, add product type (such as HMO or PPO) and network names, and require insurers to drop rates for services a provider would be unlikely to be paid for. The changes to the in-network files apply about five months after the rules’ October 2026 publication, so roughly from spring 2027. Your first snapshot is a clean “before” measurement.

## Step 2: Get the data without filling your laptop (weeks 1–3)

No insurer file ever lands on your laptop. Each one is streamed in Google Colab, filtered to your hospitals and services as it’s read, and only a small Parquet extract comes home.

1. **Find the files.** Start at each insurer’s transparency page (Blue Shield of California links its machine-readable files from its “Access to files and compliance” page). The free catalog at AccessMRF.com lists file locations by insurer and network, which can save hours. Save the table-of-contents URLs and dates in `data/MANIFEST.md`.
2. **Pick the right files.** Read the table of contents (small) and list the in-network files for commercial California plans. Record file sizes before downloading anything. If one insurer’s California files total more than about 50 GB, start with one network.
3. **Build your filter list first.** From the hospital project, export every NPI and tax ID (TIN) for your 200 hospitals, plus your 12 service codes. Insurers list hospitals by NPI and TIN, not by CMS ID.
4. **Stream and filter in Colab.** Write `ingest/colab_extract_tic.ipynb`, which:
   - reads each file in pieces with `ijson` (never loading it whole), decompressing on the fly if it’s gzipped;
   - keeps only items whose billing code is in your list;
   - resolves provider references and keeps only rates that include one of your hospital NPIs or TINs;
   - writes one flat row per insurer × network × provider group × code × price to Parquet, with the source file name and date.
5. **Check the run cost.** Colab’s free tier has time and disk limits, so process one file at a time, delete each download once it’s filtered, and log rows kept per file. If a single file is too large for Colab’s disk, stream it directly from its URL instead of downloading it.
6. **Bring home only the extract**, and record its row count and checksum in the manifest. A few hundred megabytes at most is the target.

**Tests to write (with Claude Code):** the filter keeps a known rate from a small sample file and drops others; provider references resolve correctly; a gzipped and an uncompressed sample give the same rows.

## Step 3: Match insurer rates to hospital rates (weeks 3–4)

A match is a pair of rates (one from the hospital’s file, one from the insurer’s file) for the same hospital, insurer, service and type of rate. Getting each of those four keys right is most of the work.

| Key | Hospital side | Insurer side | How to link |
| --- | --- | --- | --- |
| Hospital | CCN from your crosswalk | NPI list and TIN | NPI first, then TIN; keep a review file for ambiguous system-wide TINs |
| Insurer | `payer_name` / `payer_parent` | Insurer of the file | Map hospital payer names (“blue shield”, “BSC PPO”) to the insurer; reuse your payer cleanup |
| Plan or network | `plan_name` (free text) | Plan or network names in the table of contents | Map to product type (PPO, HMO, EPO); exact plan matching is a stretch goal |
| Service and rate type | Code, setting, `rate_basis`, billing class | Code, `negotiated_type`, `billing_class`, place of service | Same code; institutional only; compare dollar rates with dollar rates |

1. **Stage the insurer extract in dbt** (`stg_tic_rates`): standardize codes (strip leading zeros on DRGs), flag non-dollar rate types and drop expired rates.
2. **Build `int_tic_hospital`**, which links each insurer provider group to a CCN through your NPI crosswalk, with the match method recorded.
3. **Build the pair table `fct_rate_pairs`**: for each hospital × insurer × product type × code, compare the set of hospital rates with the set of insurer rates. Where either side lists several rates, record the closest pair and the full spread, so you never hide disagreement.
4. **Measure coverage before agreement:** how many hospital-code combinations appear on both sides, hospital only, or insurer only. Low overlap was the first finding of the Mississippi study, so report it the same way.
5. **Hand-check 50 pairs** across insurers and services, and save them as gold labels for Step 5.

**Tests:** each insurer provider group maps to at most one CCN, or is flagged as system-wide; no professional rates enter the main pairs; every pair has both sides from dates within a set window.

## Step 4: Measure agreement, pre-registered (weeks 4–5)

Write and tag the analysis plan before computing any agreement rate, exactly as in the hospital project.

**Agreement categories** (defined in `analysis/PLAN.md` before looking):

| Category | Rule (ratio = hospital rate ÷ insurer rate) |
| --- | --- |
| Exact | Within $1 or 0.5% |
| Close | Ratio 0.9 to 1.1 |
| Different | Ratio 0.5 to 0.9 or 1.1 to 1.5 |
| Very different | Ratio below 0.5 or above 1.5 |
| One side only | The rate appears in only one source |

These bands match the ones the Trilliant study used (exact, within 10%, outside 0.5–1.5), so your California numbers can be compared with its national ones.

**Analyses**

1. Share of pairs in each category, overall and by insurer, service group (procedures, imaging, labs, inpatient) and hospital system, with bootstrap 95% confidence intervals that resample hospitals.
2. Direction: is the insurer’s rate usually higher or lower? Report the median log ratio with a confidence interval.
3. A model of what predicts agreement: logistic regression with clustered standard errors by health system, using insurer, service group, rate type, hospital ownership and file age as predictors.
4. Sensitivity checks named in advance: closest pair vs. median pair, product-type matching on vs. off, excluding system-wide TIN matches, tighter and looser date windows.
5. **Dry run on shuffled data first:** randomly re-pair insurer rates across hospitals and confirm that agreement collapses. That proves the pipeline isn’t matching by accident.
6. **Tag `preregistration-v1`** before the real run, and record any amendment as before.

## Step 5: Explain the mismatches (weeks 5–6)

This step is the project’s original contribution: every disagreement gets a cause, and the cause classifier is tested against cases you labeled by hand.

**Mismatch causes** (finalize the list in `PLAN.md` before labeling):

| Cause | How you’d recognize it |
| --- | --- |
| Rate-type mismatch | One side is a fixed dollar amount, the other a percentage, per diem or derived estimate |
| Professional vs. facility | One side includes the physician fee |
| Plan or network mismatch | The rates belong to different products (e.g., HMO vs. PPO) |
| Timing | One file is older, or a rate has expired |
| Units or bundling | Per-unit vs. per-case pricing, or a bundle on one side only |
| Zombie rate | The insurer lists a service the hospital doesn’t provide |
| Hospital data issue | A value flagged in your hospital pipeline (placeholder, multiplier) |
| True conflict | Same type, plan and date, still different: the disclosures genuinely disagree |
| Unknown | None of the above can be shown |

1. **Rules first.** Most causes can be detected from fields you already have (rate type, billing class, dates, flags). Write them as dbt models with tests.
2. **LLM for the free text.** Use Claude (Haiku for cost) only on what rules can’t settle: the hospital’s plan names, rate notes and algorithm text. Use structured outputs, a fixed label set and an “unknown” option, as in your original guide’s Step 4.
3. **Gold labels:** hand-label about 300 mismatched pairs, split into a development set and a held-out test set.
4. **Evaluation:** accuracy and per-class F1 on the test set, compared against rules alone. Report how much the LLM adds, and its cost per 1,000 pairs.
5. **Result:** a waterfall chart of how the mismatches break down by cause. “Only X% are true conflicts” or “Most disagreement comes from rate-type differences” is the headline no one has published.

## Step 6: Dashboard and audit report (week 7)

Reuse your offline Plotly dashboard template (`build_dashboard.py` and `template.html`): same look, new pages.

| Page | Shows |
| --- | --- |
| Overview | Agreement categories for each insurer, with confidence intervals; coverage on both sides |
| Why they disagree | The cause waterfall, by insurer and service group |
| Hospital audit | Pick a hospital: every service, both rates side by side, the category and the cause |
| Service view | Agreement by service; procedures vs. imaging and labs |
| Data & methods | Matching rules, pre-registration tags, limits |

Also write a **two-page audit brief** for a non-technical reader (a hospital revenue-cycle lead, or a compliance officer at an insurer): what share of rates agree, the top three causes of disagreement, and three specific fixes either side could make.

**Handle names carefully.** The hospital audit page names real hospitals and insurers. State plainly that a mismatch is a difference between two public disclosures, not proof of error or wrongdoing by either party, and show the cause next to every mismatch.

## Step 7: Package it (week 8), then re-run in 2027

1. **README** with key findings first, the dashboard screenshots, data sources with dates, and links to `PLAN.md`, `RESULTS.md` and the tags.
2. **Resume bullets**, filled in only with measured numbers. Templates:
   - *Built a streaming pipeline extracting \[N\] California hospital rates from \[X\] GB of insurer price files in Colab, with no local storage.*
   - *Reconciled \[N\] hospital–insurer rate pairs; \[X\]% agreed within 10% (95% CI ...), and \[Y\]% of disagreements traced to \[top cause\].*
   - *Classified mismatch causes with rules plus an LLM, reaching \[X\]% accuracy on hand-labeled cases vs. \[Y\]% for rules alone.*
3. **LinkedIn project and media folder**, built the same way as the hospital project’s.
4. **Link the two projects** in both READMEs: the hospital study analyzes what prices are, and this one checks whether the public disclosures can be trusted.
5. **The 2027 follow-up:** once insurers post files under the new rules (around spring 2027), re-run the same pipeline on one new snapshot with the plan unchanged, and report before-vs-after agreement. Tag the follow-up plan before running it.

**On your resume,** this project and the hospital one are both healthcare. As you planned, your next project should come from a different industry, such as finance (the financial-statement red-flag model) or the public sector (government contract overruns), so your projects cover several fields.

## Making it useful to Californians

The goal is a public resource people can actually use: a clear answer to “can I trust the prices hospitals and insurers post?”, with the evidence open for anyone to check.

**Who it serves, and what each gets**

| Audience | What they need | What you give them |
| --- | --- | --- |
| Patients and families | Whether a posted price can be relied on before a scan or surgery | A plain-language lookup: pick your hospital and insurer, see whether the two disclosures agree for common services, and what to ask for instead (a written good-faith estimate) |
| Employers and union health funds | Whether the rates they pay match what’s disclosed | Per-hospital, per-insurer agreement tables and the open data to audit their own plans |
| Regulators and policymakers | Whether disclosure rules produce usable data | Statewide agreement rates, the causes of mismatches, and compliance problems found (broken links, missing fields, version issues) |
| Journalists and researchers | A reproducible, documented dataset | Open code, data dictionary, pre-registered plan, and every decision in the log |
| Hospitals and insurers | Where their disclosures don’t line up | A neutral, cause-labeled list they can use to fix their files |

**Deliverables**

1. **Public findings page** (on GitHub Pages, like your first dashboard): the headline in plain language at about an 8th-grade reading level, then the evidence.
2. **Hospital and insurer lookup**: every hospital with its agreement by insurer and service, and the most likely cause for each mismatch.
3. **Open data download**: the matched pairs as CSV with a data dictionary and a clear license, so others can reuse them.
4. **Two-page brief** for policymakers and employers, and a short “how to use posted prices” guide for patients.
5. **Spanish version** of the patient guide and the lookup’s labels. Have a fluent speaker review any translation before publishing.

**Safeguards (people will act on this)**

- Say on every page that negotiated rates are not what a patient pays, and point to the insurer’s cost estimator and the patient’s right to a good-faith estimate.
- Never call a mismatch an error or wrongdoing. Show the cause next to it, and include “unknown” honestly.
- Before going public, email each named hospital system and insurer a short summary of their results, give them two weeks to point out mistakes, and note any response. Provide a corrections address on the site.
- Show uncertainty everywhere: confidence intervals, the chance baseline, sample sizes, and “not enough data” instead of a guess.
- Ask a health-policy faculty member or practitioner to review the findings and limitations page before release.

**Keeping it current**

Prices change, and old data misleads. Date every number, re-run at least twice a year with the same tagged plan, and run the 2027 follow-up after the new federal file rules take effect. Show “last updated” at the top of every page, and retire pages you stop maintaining.

## Risks, costs and sources

| Risk | Fallback |
| --- | --- |
| An insurer’s California files are too large for Colab’s free tier | Use one network, or switch to one hospital system; GitHub Codespaces is a second free option |
| Few hospital NPIs appear in the insurer file | Match by TIN, then by NPPES organization records; report coverage honestly |
| Plan names can’t be matched | Compare at the insurer and product-type level; note it as a limit |
| The 2027 rule is delayed | The “before” study stands on its own |

**Costs:** $0 for data and compute. The LLM step is about $1–5 on Claude Haiku, or $0 if you have Claude Code label the cases, as in your hospital project.

**Sources**

- [Transparency in Coverage final rules (CMS-9882-F), CMS fact sheet, Oct 2026](https://www.cms.gov/newsroom/fact-sheets/transparency-coverage-final-rules-cms-9882-f)
- [Transparency in Coverage final rules, Federal Register, Oct 6, 2026](https://www.federalregister.gov/documents/2026/10/06/2026-20447/transparency-in-coverage)
- [CMS price transparency guide and schemas (GitHub)](https://github.com/CMSgov/price-transparency-guide)
- [Trilliant Health: the majority of hospital and health plan reported rates diverge by more than 10% (Apr 2026)](https://www.trillianthealth.com/market-research/studies/the-majority-of-hospital-and-health-plan-reported-rates-diverge-by-more-than-10)
- [AJMC: cross-validation of insurer and hospital price transparency data](https://ajmc.com/view/cross-validation-of-insurer-and-hospital-price-transparency-data)
- [Health Care Cost Institute: leveraging TiC data for price analysis (May 2026)](https://healthcostinstitute.org/all-hcci-reports/leveraging-transparency-in-coverage-tic-data-for-health-care-price-analysis/)
- [Health Affairs Forefront: the hidden value of TiC table-of-contents files (Dec 2026), on the AccessMRF catalog](https://www.healthaffairs.org/do/10.1377/forefront.20261209.794798)
- [Blue Shield of California: machine-readable files](https://www.blueshieldca.com/en/home/help-and-resources/machine-readable-files)
