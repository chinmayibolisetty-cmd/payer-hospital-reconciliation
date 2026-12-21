# Pre-registration plan: insurer vs. hospital negotiated rates (DRAFT, not tagged)

Status: **draft for approval**. No insurer-vs-hospital rate comparison has been computed. Seen so far are counts only: rows, hospitals, codes, billing classes, negotiated types and settings on each side, and which hospital x code cells exist on each side (section 11). Every item marked **[OPEN]** is a choice still to make. Once the plan is approved, it is committed and tagged `preregistration-v1`, and only then is any rate compared.

## 1. Questions

- **Q1 (how often):** for the same hospital, service code and Blue Shield of California product, how often does the rate the insurer publishes agree with the rate the hospital publishes?
- **Q2 (by how much):** where they disagree, how large is the gap? Measured as the ratio insurer / hospital, and its log.
- **Q3 (what goes with disagreement):** which features of the service, the hospital and the two files go with disagreement (section 7)?

The design is descriptive. No hypothesis about direction is tested, and neither side is assumed to be right. A mismatch is not evidence that either party is wrong or acting in bad faith (section 10).

## 2. Sources

| Side | Source | Version |
|---|---|---|
| Insurer, primary | Blue Shield of California network **1344 PPO SG DMHC** (small-group full PPO network) | TOC 2026-12-01; extract SHA-256 `cb0dad70…` (data/MANIFEST.md) |
| Insurer, replication | Blue Shield network **1341 SG Access+ HMO CAP** | TOC 2026-12-01; extract SHA-256 `6b593dcf…` |
| Hospital | `stg_prices` from the hospital project | commit b3c58e4, export SHA-256 `65ad7112…` |

**Replication rule:** 1341 is compared only with hospital rows mapped to HMO, and it is reported separately. It is never pooled with 1344. Of hospital x code x billing class x negotiated type cells present in both files, 87.7% have identical rate sets (82.8% of institutional cells). So 1341 is largely the same contracts, not independent evidence, and the report says so.

## 3. Unit of analysis and sample

- **Unit: one hospital x service code cell** (CCN x one of 12 codes), separately for each file/product pair (1344 with PPO, 1341 with HMO).
- **Hospitals:** the 200 hospitals of the hospital project's primary model sample.
  - Kaiser hospitals are reported separately, because they mainly serve Kaiser's own plan (decision log).
  - Safety-net and rural hospitals are reported as separate groups. **[OPEN]** Which definitions to use: the hospital project's DSH and RUCA fields are the proposal.
- **Codes:** the 12 confirmed codes, CPT 70553, 73721, 74177, 77067, 80053, 85025, 45378, 66984, 29881 and MS-DRG 470, 788, 807 (decision log 2026-12-21).

## 4. Matching rules

### Insurer side (1344, and 1341 for replication)
- **Hospital:** an NPI in the provider group must be one of the 660 kept NPIs (ingest/validate_npis.py). TIN is a cross-check only and never decides a match.
- **Billing class:** `billing_class = institutional` only. Professional rates are a different bill.
- **Negotiated type:**
  - `negotiated` and `fee schedule` are dollar amounts and are kept.
  - `percentage` is excluded, because it is not a dollar amount.
  - **[OPEN]** Whether `per diem` is kept for DRGs: proposed exclude, because a per diem cannot be compared with a case rate without a length of stay.
- **Setting:**
  - DRGs: `inpatient` or `both`.
  - CPT codes: `outpatient` or `both`.
  - **[OPEN]** Confirm.
- **Modifiers:** **[OPEN]** Proposed to exclude institutional rows with modifier 26 (professional component) or TC (technical component) from the primary analysis, since a hospital's facility rate is usually unmodified.
- **Expiration date:** **[OPEN]** Proposed to keep `9999-12-31` (evergreen) and any date on or after the TOC date, and to exclude rates that expired before the TOC date.

### Hospital side
- **Join:** `stg_prices` joins `int_facility_ccn` on `price_list_id` (distinct `ccn, price_list_id` where `is_usable`), never on `facility_id`.
- **Payer:** rows naming Blue Shield of California. Other Blue plans are excluded: Anthem Blue Cross, and "Blue Cross Blue Shield" or BlueCard out-of-state plans. Rules are in ingest/hospital_bsc.py.
- **Product mapping:** proposed in ingest/bsc_plan_mapping_proposed.csv (396 payer/plan names).
  - PPO, HMO, EPO: exactly one product named.
  - other: government programs (Medicare Advantage, Medi-Cal/Promise, TRICARE), behavioral health carve-outs, and the individual market (Covered California, IFP, EPN).
  - unclear: several products or none named.
  - **[OPEN]** Approve the mapping, and decide whether to include `unclear` rows that name PPO together with EPO, and `unclear` "no product named" rows. Proposed: neither in the primary analysis, both in sensitivity check S2.
- **Comparability:** `is_comparable_dollar = true` only. Of 19,758 Blue Shield of California rows, 7,622 are kept and 12,136 dropped. Most dropped rows are percent of charges, "other" or per-diem methodology, then professional revenue codes, missing dollars and duplicates.
- **Billing class:** professional excluded. **[OPEN]** Whether `unknown` billing class is kept. Proposed: keep it in the primary analysis, and keep facility only in S3.

## 5. Agreement categories

For one hospital x code cell with insurer rate I and hospital rate H, the ratio is r = I / H. The categories are checked in this order:

| Category | Rule |
|---|---|
| **exact** | abs(I − H) ≤ $1, or abs(I − H) / H ≤ 0.5% |
| **close** | 0.9 ≤ r ≤ 1.1 (and not exact) |
| **different** | 0.5 ≤ r < 0.9, or 1.1 < r ≤ 1.5 |
| **very different** | r < 0.5 or r > 1.5 |
| **one side only** | the cell has a qualifying rate on one side only (insurer only, or hospital only, reported separately) |

**[OPEN]** Denominator of the 0.5% test: proposed H, the hospital's published rate. The alternative is the mean of I and H, which treats both sides alike.

*Why these bands:* exact allows for rounding and cents. Close (±10%) allows for small timing differences such as an annual escalator. Bands beyond 1.5 or under 0.5 are too large to explain by rounding or escalators alone.

## 6. Pair rule when a side has several rates

A cell can hold several rates on either side (several price lists, plans, settings or negotiated types).
- **Primary: the closest pair.** Take the pair (one insurer rate, one hospital rate) with the smallest abs(log r), and classify that pair. This answers "do the two files share at least one rate?". It leans toward agreement when a side has many rates, so the number of rates on each side is reported with every result, and it enters the model (section 7).
- **Sensitivity S1: median to median.** Classify the median insurer rate against the median hospital rate.

## 7. Statistics

- **Q1:** the share of cells in each category, with 95% confidence intervals.
- **Q2:** the distribution of log r (median, interquartile range) among cells on both sides.
- **Bootstrap by hospital system:** 2,000 replicates.
  - Each replicate resamples systems with replacement; an independent hospital is its own system. All cells of a drawn system come along, and the shares are recomputed. The interval is the 2.5th to 97.5th percentiles.
  - *Why:* hospitals in one system usually negotiate with Blue Shield together, so their cells are not independent. Resampling hospitals or cells would understate the uncertainty.
  - The number of systems and hospitals is reported with each interval.
- **Q3, the predictors model:**
  - **Outcome:** disagreement (different or very different vs. exact or close) among cells present on both sides.
  - **Model:** logistic regression with standard errors clustered by hospital system. **[OPEN]** Use a GEE with an exchangeable correlation instead.
  - *Why logistic:* the outcome is binary, and odds ratios are reported with cluster-robust intervals.
  - **[OPEN] Predictors** (proposed; your guide's list was not available when this was drafted):
    - code type (DRG vs CPT);
    - more than one rate on either side;
    - months between the hospital file's `mrf_effective_date` and the TOC date;
    - hospital rate methodology (case rate vs fee schedule);
    - system membership (in a system of 2 or more hospitals);
    - safety-net;
    - rural.
  - *Limit:* about 154 cells on both sides (section 11) from a few dozen hospitals. With roughly 10 events per parameter, at most about 5–7 predictors fit, depending on how many cells disagree. **[OPEN]** Priority order if the list must be cut.
- **Significance:** intervals are reported rather than p-values. **[OPEN]** Confirm.

## 8. Sensitivity checks

| | Check | Why |
|---|---|---|
| S1 | Median-to-median pair rule | The closest pair leans toward agreement |
| S2 | Include unclear-mapped hospital rows (PPO/EPO; no product named) | Product mapping is uncertain |
| S3 | Hospital billing class facility only (drop unknown) | An unknown billing class could hide professional rates |
| S4 | Keep insurer rows with modifiers 26 or TC | Tests the modifier exclusion |
| S5 | Only hospital files effective within 6 months of the TOC date | Timing differences are a benign cause of mismatch |
| S6 | Keep insurer per diem and percentage rows, labeled as such | Tests the negotiated-type exclusion |
| R1 | 1341 HMO vs hospital HMO rows (replication, separate) | Same question, second product |

**[OPEN]** Replace or extend with the checks named in your guide, which I could not see.

## 9. Dry run before the tag

- **Synthetic:** build hospital and insurer tables with known agreement (e.g. 40% exact, 20% close, 20% different, 10% very different, 10% one side only, with known multi-rate cells). Check that the comparison code recovers exactly those shares and that the bootstrap runs.
- **Shuffled:** shuffle the hospital rates across hospitals within each code, which breaks any true match, and run the whole pipeline once to check that it runs end to end on the real file structure. **[OPEN]** Whether the shuffled category shares may be looked at, as an agreement-by-chance baseline, or only the fact that the pipeline ran. Proposed: only that it ran, until the tag.

## 10. Reporting and ethics

- A negotiated rate is never presented as a patient's cost.
- A mismatch is reported with its possible benign causes: file dates (`mrf_effective_date` vs TOC date), plan or product mapping, units (per diem vs case rate), billing class, setting, modifiers, and bundling (DRG case rate vs itemized).
- No hospital is ranked on price or on agreement alone. Hospital-level results show data coverage (both sides) and quality (CMS star rating).
- Kaiser, safety-net and rural hospitals are reported separately.
- No patient-level data.

## 11. Coverage known when this was drafted (counts only)

**Insurer side:**
- **1344:** 137 of 200 hospitals in the file; 130 with institutional rows; 7 professional only. Gate: 76 hospitals with institutional rows on 5 or more codes (passed).
- **1341:** 135, 128 and 7 respectively.

**Hospital x code cells**, comparable hospital rows excluding the professional billing class:

| | Both sides | Hospital only | Insurer only |
|---|---:|---:|---:|
| 1344 vs hospital PPO-mapped | 154 | 31 | 748 |
| 1341 vs hospital HMO-mapped | 246 | 89 | 652 |

Most insurer-only cells come from hospitals whose own file has no comparable Blue Shield PPO (or HMO) row for that code. The S2 mapping choice changes these counts.

## 12. Open decisions (summary)

1. Safety-net and rural definitions (3).
2. Insurer per diem; settings; modifiers 26/TC; expiration rule (4).
3. Hospital product mapping approval; unclear rows; unknown billing class (4).
4. Denominator of the 0.5% exact test (5).
5. GEE vs clustered logistic; predictor list and priority; intervals instead of p-values (7).
6. Sensitivity list against your guide (8).
7. Whether the shuffled baseline may be looked at before the tag (9).
