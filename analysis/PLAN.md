# Pre-registration plan: insurer vs. hospital negotiated rates (DRAFT, not tagged)

Status: **draft for approval**. Reference: docs/guide.md, Step 4 (Step 3 for matching, Step 5 for causes).

No insurer-vs-hospital rate comparison has been computed. Seen so far are counts only: rows, hospitals, codes, billing classes, negotiated types and settings on each side; which hospital x code cells exist on each side (section 12); hospital file dates; and the share of identical rate-set hashes between files 1344 and 1341. All earlier open items were decided on 2026-12-21 (section 13). Once the plan is approved it is committed and tagged `preregistration-v1`, and only then is any rate compared.

## 1. Questions (guide, research questions 1 and 3)

- **Q1:** for the same hospital, service and insurer product, how often do the hospital's posted rate and the insurer's posted rate agree exactly, within 10%, or not at all?
- **Q2 (direction):** is the insurer's rate usually higher or lower than the hospital's?
- **Q3:** do agreement rates differ by service group (procedures, imaging, labs, inpatient), hospital ownership, system membership, file age or the number of rates listed?

Comparing insurers (guide Q3) waits for Aetna, which was deferred (decision log). Classifying the causes of mismatches (guide Q2) is Step 5. This plan fixes the cause list (section 9) but not the classifier.

The design is descriptive. No direction is hypothesized, and neither side is assumed to be right. A mismatch is a difference between two public disclosures, not evidence that either party is wrong or acting in bad faith (section 11).

## 2. Sources

| Side | Source | Version |
|---|---|---|
| Insurer, primary | Blue Shield of California network **1344 PPO SG DMHC** (small-group full PPO network) | TOC 2026-12-01; extract SHA-256 `cb0dad70…` (data/MANIFEST.md) |
| Insurer, replication (R1) | Blue Shield network **1341 SG Access+ HMO CAP** | TOC 2026-12-01; extract SHA-256 `6b593dcf…` |
| Hospital | `stg_prices` from the hospital project | commit b3c58e4, export SHA-256 `65ad7112…` |

**R1 is a replication, not a second sample.** 1341 is compared only with hospital rows mapped to HMO, and it is reported separately; it is never pooled with 1344. In 87.7% of the hospital x code x billing class x negotiated type cells present in both files, the rate sets are identical (82.8% for institutional cells). So R1 mostly re-tests the same contracts, and the report says so.

## 3. Unit of analysis and sample

- **Unit: one hospital x service code x product cell (a pair).** That is a CCN, one of the 12 codes, and the product match of section 4: 1344 with PPO/EPO, or 1341 with HMO.
- **Hospitals:** the 200 hospitals of the hospital project's primary model sample.
  - Kaiser (32 hospitals) is also reported as a separate group and excluded in S6. No Kaiser hospital has a cell on both sides in the primary match (section 12).
  - Safety-net and rural hospitals are reported as separate groups (CLAUDE.md ethics rule), defined by the hospital project's `is_safety_net` and `is_rural`.
- **Codes:** the 12 confirmed codes, in four service groups (decision log 2026-12-21):

| Service group | Codes |
|---|---|
| Procedures | CPT 29881 (knee arthroscopy), 45378 (colonoscopy), 66984 (cataract) |
| Imaging | CPT 70553 (MRI brain), 73721 (MRI knee), 74177 (CT abdomen/pelvis), 77067 (screening mammogram) |
| Labs | CPT 80053 (metabolic panel), 85025 (blood count) |
| Inpatient | MS-DRG 470 (hip/knee replacement), 788 (cesarean), 807 (vaginal delivery) |

## 4. Matching rules (guide Step 3)

### Hospital key
- **Insurer side:** a provider group matches a hospital when one of its NPIs is among the 660 kept NPIs (ingest/validate_npis.py). TIN is a cross-check only.
- **Test:** each provider group maps to at most one CCN, or it is flagged as system-wide.
- **Campus rule (amendment after hand check round 1):** a CCN can cover several campuses. Where a hospital plan name carries a campus tag, or an insurer NPI is registered at another campus's address, only rows of the CCN's named campus are paired (`CAMPUS_RULES` in analysis/reconcile.py).
  - Only 050382 (Emanate Health Inter-Community) needs the rule. Its "Ich" rows (the CCN's named hospital) stay in the primary. "Qvh" (Queen of the Valley, West Covina) rows and insurer NPI 1063441293 (registered in West Covina) are dropped for this CCN, in every match.
  - No other CCN has campus-tagged plan names in any match. Scripps (SHCV, SHME, SHLJ, SHGH, SHEN), UC Davis, Salinas Valley and Dominican tags appear only on government, union, individual-market or unlabeled rows.
  - Two other paired CCNs use NPIs registered at a second address: 050025 UC San Diego (Hillcrest and La Jolla) and 050168 St. Jude (Fullerton and a Brea site). They have no campus tags, stay in the primary, and are excluded in S8.
- **NPI-to-CCN rule (amendment after hand check round 2):** an insurer NPI is dropped for a CCN, in every match, if either of these holds:
  - **(a) Type:** its primary taxonomy is a different hospital type than the CCN. Types: general acute (282N00000X, 282NR1301X), children's (282NC2000X), critical access (282NC0060X), women's (282NW0100X), rehabilitation (283X00000X), special (284300000X). A CCN is children's if CMS types it so or its name contains "CHILDREN" (e.g. Loma Linda University Children's, 050778, which CMS types as acute care), critical access if CMS types it so, and general acute otherwise.
  - **(b) Other name:** one of its NPPES other names fits another hospital with its own CCN. That means symmetric token-sort similarity of at least 0.85, better than the fit to its own CCN, and the NPI is not registered at a state-listed site of its own CCN.
    - *Why the guard:* without it, six NPIs registered at their own hospitals matched other hospitals that share only a saint, brand or place word (e.g. St. Mary Apple Valley vs. St. Mary Long Beach; Mission Viejo vs. Mission Community).
    - *Why token-sort, not token-set:* token-set similarity scores a name that is a subset of another as a perfect match, so "Los Angeles County Olive View" would have matched "Los Angeles Community".
  - **Known limit:** a separately licensed hospital at the same address as the CCN (e.g. a children's hospital inside the main building) can pass the name test, because the guard treats an NPI at the CCN's own site as the CCN's. The type test (a) and sensitivity check S8 are the safeguards.
  - **Effect:** (a) removes 40 of the 660 kept links, (b) none. In 1344, 3 NPIs lose 42 institutional rows: 1477596583 (Miller Children's) for 050485, and the rehabilitation NPIs 1942404165 (St. Jude) and 1003956913 (Mission). No pair cell is lost.

### Insurer key (hospital side)
- **Join:** `stg_prices` joins `int_facility_ccn` on `price_list_id` (distinct `ccn, price_list_id` where `is_usable`), never on `facility_id`.
- **Payer:** rows naming Blue Shield of California. Other Blue plans are excluded: Anthem Blue Cross, and "Blue Cross Blue Shield" or BlueCard out-of-state plans. Rules in ingest/hospital_bsc.py, tested.

### Product key (decided 2026-12-21)
The mapping of 396 payer/plan names is in ingest/bsc_plan_mapping_proposed.csv.

| Match | Hospital product labels matched |
|---|---|
| **1344 primary** | PPO + EPO + "unclear: PPO/EPO" (Blue Shield's EPO uses its Full PPO Network) |
| S2 broader | primary + "HMO/PPO" mixes + commercial rows with no product named |
| S3 strict | PPO only |
| R1 (1341) | HMO |

These labels never match:
- EPN, which is Blue Shield's individual-market "Exclusive PPO Network", along with Covered California, IFP and exchange rows (individual market). The stem "exchang" also catches truncated names such as "BLUE SHIELD VALUE EXCHANG" (amendment after hand check round 1);
- government programs (Medicare Advantage, Medi-Cal/Promise, TRICARE). "MCR" is matched as a prefix, so MCRPPO, MCRHMO, MCRPOS and MCRSNP count as Medicare Advantage (amendment after hand check round 1);
- behavioral health carve-outs.

### Service and rate-type key
- **Code:** the same code; DRGs are compared without leading zeros.
- **Insurer side:**
  - Institutional only. Professional rates never enter the pairs (tested).
  - **Dollar rates only:** `negotiated_type` in {negotiated, fee schedule}.
  - Per diem and percentage rows are not scored as agreement or disagreement. They go to Step 5 as **rate-type mismatch** (section 5).
- **Hospital side:**
  - `is_comparable_dollar = true`. Of 19,758 Blue Shield of California rows, 7,622 are comparable. Percent-of-charges, "other" and per-diem methodologies are not comparable dollar amounts.
  - Professional billing class excluded. Rows with unknown billing class are kept (202 of 695 primary rows, 29%); S7 excludes them.
- **Setting (both sides, every row before pairing):** DRGs `inpatient` or `both`; CPT codes `outpatient` or `both`. A CPT pair never includes an inpatient-setting row. Hospital rows were added after hand check round 1 found an inpatient row in a CPT pair.
- **Modifiers (insurer):** rows with modifier 26 or TC are excluded from the pairs and routed to Step 5.
- **Expired insurer rates:** rates whose `expiration_date` is before 2026-12-01 are dropped; 9999-12-31 (evergreen) is kept.

### Date window (guide: every pair has both sides from dates within a set window)
- The insurer date is the TOC date, 2026-12-01. The hospital date is the file's `mrf_effective_date`.
- **Primary window:** the hospital file's `mrf_effective_date` is within 12 months of 2026-12-01 (keeps 98% of primary hospital cells).
- S4 tightens and loosens it.

## 5. Agreement categories (guide Step 4)

For a pair with hospital rate H and insurer rate I, **ratio r = H / I**, as in the guide, so results can be compared with the Trilliant study. Categories are checked in this order:

| Category | Rule |
|---|---|
| **Exact** | abs(H − I) ≤ $1, or abs(H − I) ≤ 0.5% of I |
| **Close** | 0.9 ≤ r ≤ 1.1, and not exact |
| **Different** | 0.5 ≤ r < 0.9, or 1.1 < r ≤ 1.5 |
| **Very different** | r < 0.5 or r > 1.5 |
| **One side only** | a qualifying dollar rate in only one source (hospital only, insurer only, each reported) |
| **Rate-type mismatch** (not scored) | the hospital has a comparable dollar rate, but the insurer's institutional rates for the cell are all per diem or percentage. Routed to Step 5 and counted, but left out of the agreement shares |

*Why these bands:* they match the Trilliant study's bands (exact, within 10%, outside 0.5–1.5). Exact allows for rounding. Close allows for small timing differences such as an annual escalator.

**Agreement** (the model outcome) = exact or close.

## 6. Pair rule when a side lists several rates (guide Step 3.3)

`fct_rate_pairs` records, for every cell, the full set of rates on both sides, their spread (min and max on each side), and the counts. Nothing is hidden.
- **Primary: the closest pair.** Take the hospital rate and insurer rate with the smallest abs(log r), and classify that pair.
  - It answers "do the two disclosures share at least one rate?".
  - It leans toward agreement when a side lists many rates. That is why multiple rates are a model predictor and S1 exists.
- **S1: median pair.** Compare the median hospital rate with the median insurer rate.

## 7. Analyses (guide Step 4)

1. **Shares by category**, overall and by service group and hospital system, with 95% bootstrap confidence intervals. Coverage (both sides, one side only) is reported before agreement, as in the Mississippi study.
**Chance baseline (added before the tag):**
- **Shuffles:** insurer rate sets are permuted across hospitals within each code, in 200 shuffles with seeds 1–200 (`BASELINE_SEEDS` in analysis/reconcile.py).
- **Baseline:** the mean exact + close share over the shuffles, with its 95% range (2.5th to 97.5th percentiles).
- **Reporting:** real agreement (exact + close) is reported next to the baseline, and as agreement above chance = real share minus baseline mean.
- **S1:** the median-pair check is compared with its own baseline, computed the same way with the median pair rule.
- *Why:* the closest-pair rule finds some agreement even between different hospitals, for example where fee-schedule rates look alike across hospitals. Without a baseline, part of the agreement would be chance.
- **Pre-tag values on shuffled data only** (2026-12-21, after the round-1 fixes):
  - closest pair: mean 0.137, 95% range 0.098–0.177;
  - median pair: mean 0.113, 95% range 0.075–0.150.
  - Before the fixes they were 0.134 (0.094–0.176) and 0.108 (0.071–0.142).
- The single-shuffle pass rule in section 10 is unchanged.

2. **Direction:** the median log ratio log(H / I) among pairs present on both sides, with a 95% bootstrap interval. The share of pairs with H > I is reported too.
3. **Bootstrap:**
   - 2,000 replicates. Each replicate resamples **hospital systems** with replacement, and an independent hospital is its own system. All pairs of a drawn system come along. The interval is the 2.5th to 97.5th percentiles.
   - *Why systems:* hospitals in one system usually negotiate with Blue Shield together, so their pairs are not independent. The guide says to resample hospitals; resampling systems is the more conservative choice, made in the session of 2026-12-21.
   - Systems come from `system_cluster_id` in the hospital project.
4. **Predictors model:**
   - **Outcome:** agreement (exact or close) vs. not, among pairs present on both sides.
   - **Model:** logistic regression with standard errors clustered by hospital system. *Why:* the outcome is binary, and pairs within a system are correlated. Odds ratios are reported with cluster-robust 95% intervals.
   - **Five predictors (decided):**

| Predictor | Coding | Parameters |
|---|---|---|
| Service group | procedures (reference), imaging, labs, inpatient | 3 |
| Hospital ownership | nonprofit (reference), for-profit, government (`ownership_group`) | 2 |
| System vs. independent | in a system (`system_cluster_source` ahrq_system or corporate_parent) vs. independent | 1 |
| File-age gap | absolute months between the hospital file's `mrf_effective_date` and 2026-12-01, continuous, linear | 1 |
| Multiple rates on either side | more than one distinct rate on either side of the cell | 1 |

   The guide's insurer and rate-type predictors are left out, because there is one insurer and only dollar rates are scored.
   - **Limits, stated in advance:**
     - There are 8 parameters for about 273 pairs from 41 hospitals (section 12).
     - Only 15 of the 200 sample hospitals are independent, so the system term may be estimated poorly. Its interval is reported, whatever its width.
     - If the model does not converge or a category is empty: merge labs into imaging (both diagnostic); if it still fails, report the model as not estimable rather than change predictors.
5. **Significance:** 95% intervals only; no p-values.

## 8. Sensitivity checks (named in advance, decided 2026-12-21)

| | Check | Why |
|---|---|---|
| S1 | Median pair instead of closest pair | The closest pair leans toward agreement |
| S2 | Broader product match: adds HMO/PPO mixes and commercial rows with no product named | The product mapping is uncertain |
| S3 | Strict PPO only | Tests the PPO + EPO choice |
| S4 | Date window tighter and looser than the primary window | Timing is a benign cause of mismatch |
| S5 | Exclude pairs whose hospital match rests only on Trilliant-only NPIs (441 of the 660 kept NPIs are Trilliant-only) | NPIs confirmed by the hospital's own file or the state files are stronger evidence |
| S6 | Exclude Kaiser hospitals and stale hospital files (`is_stale_file`) | Kaiser mainly serves its own plan; stale files are a timing cause |
| S7 | Exclude hospital rows with unknown billing class | An unknown billing class could hide professional fees |
| S8 | Exclude insurer rows from NPIs registered to several campuses or sites: the state files tie the NPI to sites at more than one address, or its NPPES address is not a state-listed site of its CCN. Addresses are normalized first: building and suite text dropped, street suffixes, spelled numbers and ordinals standardized, ZIP not compared, and the same street within 100 house numbers counted as one site. 80 of 660 kept links are flagged (analysis/s8_multi_site_npis.csv); 7 of them supply rows to primary pairs: 1497021265 (050025, La Jolla), 1912982216 (050069), 1023010113 (050135), 1891904942 (050168, Brea), 1518951300 (050224, Irvine), 1689772592 (050454), 1992752315 (050567, Laguna Beach) | A rate from a multi-site NPI may belong to another campus |
| R1 | 1341 HMO vs. hospital HMO rows, reported separately | Replication on a second product, largely the same contracts |

Agreement shares and their intervals are rerun for every check, S1–S8 and R1 (S7 and S8 are agreement shares only). The predictors model is rerun only for S1 and S2 (S3 has too few pairs for 8 parameters).

## 9. Mismatch causes for Step 5 (guide Step 5; to be final before any labeling)

Rate-type mismatch; professional vs. facility; plan or network mismatch; timing; units or bundling; zombie rate; hospital data issue; true conflict; unknown. The definitions are the guide's.

Pairs routed here directly:
- rate-type mismatch cells (section 5);
- insurer rows with modifier 26 or TC (professional vs. facility, or units).

## 10. Dry run and tests before the tag

- **Synthetic:** hospital and insurer tables with known category shares, including multi-rate cells and rate-type mismatch cells. The comparison code must recover exactly the shares that were built in.
- **Shuffled (guide Step 4.5):** randomly re-pair insurer rates across hospitals within each code. Then confirm that agreement collapses and that coverage counts are unchanged.
  - Only the shuffled shares are looked at. They describe broken pairs, not a result.
  - **Dry-run gate (amendment before the tag, replaces the single-shuffle rule):** pass if the synthetic run recovers the built-in mix within tolerance (1 percentage point) and the 200-shuffle chance baseline (closest pair, seeds 1–200) has a mean exact + close share under 0.15.
    - *Why:* one shuffle's result depends on its seed. The baseline's 95% range reaches 0.177, so a single shuffle can land on either side of 0.15 by chance.
    - The change was made before the post-fix dry run was seen.
  - *Superseded:* the earlier rule was a single shuffle (seed 20261221) with exact + close at most half the synthetic known share and under 15%.
- **Dry-run results (2026-12-21, seed 20261221; analysis/reconcile.py):**
  - Synthetic: PASS. The built-in mix (exact 0.318, close 0.236, different 0.243, very different 0.204) was recovered exactly, along with the one-side-only and rate-type cells.
  - Shuffled: PASS. Before the round-1 fixes the exact + close share was 0.146. After them it is 0.1496 (38 of 254), against a limit of 0.277 and 0.15; coverage was unchanged. One more agreeing pair would have failed the rule. The closest-pair rule finds some agreement by chance even between different hospitals, which is why the chance baseline and S1 exist.
  - Under all primary rules, after the round-1 fixes: 254 pairs on both sides from 37 hospitals, 59 hospital-only and 616 insurer-only cells, and 3 rate-type mismatches with a hospital cell. Before the fixes: 267, 39, 71, 603.
  - Other matches after the fixes (both sides): S2 523, S3 135, R1 225.
  - After hand check round 2 (NPI-to-CCN rule; S7 and S8 added). Pairs on both sides / hospital only / insurer only / hospitals:
    - primary 254 / 59 / 616 / 37 (unchanged);
    - S2 523; S3 135; R1 225;
    - S7 223 / 48 / 647 / 29;
    - S8 242 pairs from 34 hospitals, after address normalization (230 / 33 before).
  - Dry-run gate after round 2: PASS. Synthetic recovered exactly; chance baseline (closest pair) mean 0.137, 95% range 0.098–0.177; median pair 0.113 (0.075–0.150).
- **Matching tests (guide Step 3):**
  - each provider group maps to at most one CCN, or is flagged as system-wide;
  - no professional rates in the pairs;
  - every pair is within the date window;
  - no per diem or percentage insurer rate is scored.
- **Hand check round 1** (seed 20261221; analysis/handcheck_round1.csv): 12 of 50 pairs failed, from 4 rule bugs, all fixed as amendments before the tag:
  - MCRPPO rows (Medicare Advantage) mapped as PPO: 5 pairs;
  - truncated "EXCHANG" individual-market names mapped as PPO: 2;
  - an inpatient hospital row in a CPT pair: 1;
  - two campuses of 050382 mixed: 4.

  The other 38 were correct.
- **Hand check round 2** (seed 20261222; analysis/handcheck_round2.csv): 48 yes, 1 no (row 32: insurer NPI 1477596583 is Miller Children's, a separate hospital; fixed by the NPI-to-CCN rule), 1 unsure (row 39: NPI 1023010113 covers Hollywood, Van Nuys and Culver City; kept, and excluded in S8). 50 fresh primary pairs (18 also drawn in round 1), stratified by service group and hospital system with a fixed seed, checked on matching keys only (hospital, NPI, NPPES name, network, hospital payer/plan name, product mapping, code, setting, billing class, modifier, file dates). Rates stay hidden before the tag; rate-level gold labels come after the tag, in Step 5.

## 11. Reporting and ethics

- A negotiated rate is never presented as a patient's cost.
- Every mismatch is shown with its possible benign causes: dates, plan or product, units (per diem vs. case rate), billing class, setting, modifiers, bundling. Once Step 5 is done, it is shown with its classified cause.
- No hospital is ranked on price or on agreement alone. Hospital-level results show data coverage (both sides) and quality (CMS star rating).
- Kaiser, safety-net and rural hospitals are reported separately.
- No patient-level data.

## 12. Coverage known when this was drafted (counts only)

**Insurer side:**
- **1344:** 137 of 200 hospitals in the file; 130 with institutional rows; 7 with professional rows only. Gate passed: 76 hospitals have institutional rows on 5 or more codes.
- **1341:** 135, 128 and 7 respectively.

**Hospital x code cells.** Insurer side: institutional dollar rates. Hospital side: comparable rows, excluding the professional billing class.

| Match | Both sides | Hospital only | Insurer only | Hospitals with a cell on both sides | Insurer cells with only per diem/percentage (with a hospital cell) |
|---|---:|---:|---:|---:|---:|
| **1344 primary (PPO + EPO + PPO/EPO)** | **273** | **71** | **597** | **41** | 32 (3) |
| 1344 S2 broader | 530 | 211 | 340 | 94 | 32 (6) |
| 1344 S3 strict PPO | 154 | 31 | 716 | 28 | 32 (0) |
| 1341 R1 HMO | 243 | 92 | 629 | 41 | 26 (3) |

**1344 primary, by code** (both / hospital only / insurer only):

| Service group | Code | Both / hospital only / insurer only |
|---|---|---|
| Procedures | 29881 | 29 / 5 / 71 |
| | 45378 | 29 / 5 / 71 |
| | 66984 | 24 / 3 / 76 |
| Imaging | 70553 | 23 / 4 / 46 |
| | 73721 | 23 / 4 / 46 |
| | 74177 | 23 / 5 / 46 |
| | 77067 | 23 / 5 / 46 |
| Labs | 80053 | 24 / 8 / 45 |
| | 85025 | 24 / 8 / 45 |
| Inpatient | 470 | 11 / 12 / 29 |
| | 788 | 20 / 6 / 38 |
| | 807 | 20 / 6 / 38 |

- No Kaiser hospital has a cell on both sides in any match.
- **Hospital file dates in the primary match** (344 hospital cells): 30% within 6 months of 2026-12-01, 98% within 12 months, all within 24 months. No stale files.

## 13. Decisions on the formerly open items (all accepted as written, 2026-12-21)

| # | Item | Decision | Why |
|---|---|---|---|
| 1 | Safety-net and rural definitions | The hospital project's `is_safety_net` and `is_rural` | Same definitions as the hospital study, so the two projects line up |
| 2 | Hospital rows with unknown billing class | Keep, if `is_comparable_dollar` | The hospital project already excludes professional revenue codes; dropping unknown would remove 202 of 695 comparable rows (29%) in the primary match |
| 3 | Setting | DRGs: insurer `inpatient` or `both`. CPT: `outpatient` or `both` | The 12 CPT services are outpatient facility services; DRGs are inpatient by definition |
| 4 | Insurer modifiers | Exclude rows with modifier 26 or TC from the pairs; route them to Step 5 | Hospital facility rates are normally unmodified; a component rate is not the whole service |
| 5 | Expired insurer rates | Drop rates whose `expiration_date` is before 2026-12-01; keep 9999-12-31 | The guide says drop expired rates; 9999-12-31 marks evergreen contracts |
| 6 | Primary date window | Hospital `mrf_effective_date` within 12 months of 2026-12-01. S4: 6 months (tighter) and 24 months (looser) | Keeps 98% of hospital cells; 6 months keeps 30% and 24 months all, so S4 brackets it |
| 7 | Denominator of the 0.5% exact test | I, the insurer rate | It is the denominator of the guide's ratio r = H / I, so both tests use one base |
| 8 | File-age gap coding | Absolute months, continuous, linear | A single parameter; the date range is narrow (all within 24 months) |
| 9 | Model fallback if it does not converge or a category is empty | Merge labs into imaging (both diagnostic); if still failing, report the model as not estimable rather than change predictors | A fallback fixed in advance avoids choosing a model after seeing results |
| 10 | Intervals instead of p-values | Yes: 95% intervals only | A descriptive study; matches the hospital project |
| 11 | Which checks rerun the model | S1 and S2 | They change which pairs exist and how they are classified; S3 has too few pairs for 8 parameters |
| 12 | Shuffled-run collapse criterion | Exact + close share in the shuffled data is at most half of the synthetic known share and under 15% | Gives "collapse" a number in advance |
| 13 | Hand check of 50 pairs before the tag | Keys only (hospital, NPI, TIN, code, product label, dates, billing class, negotiated type), rates hidden. Rate-level gold labels come after the tag, in Step 5 | Checks matching quality without seeing agreement |
| 14 | Bootstrap details | 2,000 replicates, percentile intervals, systems from `system_cluster_id` | Same as the hospital project |
| + | S7 (added) | Exclude hospital rows with unknown billing class; agreement shares only | Tests decision 2 |
