# Pre-registration plan: insurer vs. hospital negotiated rates (DRAFT, not tagged)

Status: **draft for approval**. Reference: docs/guide.md, Step 4 (Step 3 for matching, Step 5 for causes).

No insurer-vs-hospital rate comparison has been computed. Seen so far are counts only: rows, hospitals, codes, billing classes, negotiated types and settings on each side; which hospital x code cells exist on each side (section 12); hospital file dates; the share of identical rate-set hashes between files 1344 and 1341; identifier cross-checks (NPI enrollment, TIN vs. EIN; section 4); hospital-side row counts by insurer; and the insurers' file inventories (sizes and network names, no rate file read). All earlier open items were decided on 2026-12-21 (section 13). Once the plan is approved it is committed and tagged `preregistration-v1`, and only then is any rate compared.

**Summary.** For the 200 California hospitals of the hospital project's model sample and 12 services (9 CPT, 3 MS-DRG), the study compares each hospital's posted negotiated rate (H) with the insurer's posted rate (I) for the same hospital, service and product. Blue Shield of California's 1344 PPO network is the primary file and its 1341 HMO network the replication. Anthem Blue Cross, UnitedHealthcare, Aetna, Cigna, Health Net and Kaiser Foundation Health Plan (at non-Kaiser hospitals only) follow identical rules, each through every California network of the product its hospital-side rows name most (extracted part by part under a 150 GB cap, replication network last), and each enters the primary analysis only if it passes a counts-only gate on its primary match (dollar rates for at least 30 hospitals on at least 5 codes, and at least 50 pairs); an insurer that fails is described from S2 only, labeled "secondary, not primary"; Kaiser's rates at Kaiser-owned hospitals are excluded (an internal budget, not a contract between separate parties). Hospitals are matched through validated NPIs, with an NPI-to-CCN rule and two independent cross-checks (CMS enrollment; TIN vs. EIN, reported only). Each pair uses the closest rates on the two sides and falls into one category of r = H / I: exact (within $1 or 0.5%), close (0.9–1.1), different, very different, one side only, or rate-type mismatch. A tolerance curve from 0.5% to 25% is secondary. Shares carry 95% intervals from a 2,000-replicate bootstrap that resamples hospital systems, and are shown next to a 200-shuffle chance baseline. A logistic model with system-clustered errors relates agreement to service group, ownership, system membership, file age and whether either side lists several rates; a pooled secondary model adds insurer. Sensitivity checks S1–S9 (plus S8b, and S10 for Anthem) and the replications are fixed in advance. Mismatches are described with their possible benign causes, never as errors, and safety-net and rural hospitals are reported separately. No rate is compared before this plan is tagged.

**The plan applies to every insurer** (amendment before the tag, 2026-12-21). Blue Shield of California is the first insurer and the worked example throughout; section 4A states how each rule carries over to Anthem Blue Cross, UnitedHealthcare, Aetna, Cigna and Health Net.

## 1. Questions (guide, research questions 1 and 3)

- **Q1:** for the same hospital, service and insurer product, how often do the hospital's posted rate and the insurer's posted rate agree exactly, within 10%, or not at all?
- **Q2 (direction):** is the insurer's rate usually higher or lower than the hospital's?
- **Q3:** do agreement rates differ by service group (procedures, imaging, labs, inpatient), hospital ownership, system membership, file age or the number of rates listed?

- **Q4 (insurers, guide Q3):** does agreement differ between insurers? Each insurer that passes the inclusion gate (section 4A) is reported on its own; a pooled secondary model adds insurer as a predictor (section 7).

Classifying the causes of mismatches (guide Q2) is Step 5. This plan fixes the cause list (section 9) but not the classifier.

The design is descriptive. No direction is hypothesized, and neither side is assumed to be right. A mismatch is a difference between two public disclosures, not evidence that either party is wrong or acting in bad faith (section 11).

## 2. Sources

| Side | Source | Version |
|---|---|---|
| Insurer, primary | Blue Shield of California network **1344 PPO SG DMHC** (small-group full PPO network) | TOC 2026-12-01; extract SHA-256 `cb0dad70…` (data/MANIFEST.md) |
| Insurer, replication (R1) | Blue Shield network **1341 SG Access+ HMO CAP** | TOC 2026-12-01; extract SHA-256 `6b593dcf…` |
| Hospital | `stg_prices` from the hospital project | commit b3c58e4, export SHA-256 `65ad7112…` |
| Insurers, added before the tag | Anthem Blue Cross, UnitedHealthcare, Aetna, Cigna, Health Net, Kaiser Foundation Health Plan (non-Kaiser hospitals only): every California network of the product with the most hospital-side cells (primary) and one network of the other of PPO and HMO (replication), chosen and extracted by the rules in section 4A | TOCs of 2026-12 (data/MANIFEST.md); inventory in section 12 |
| Identifier cross-checks | CMS Hospital Enrollments (release 2026-11-01, file dated 2026-11-12); EINs in the hospitals' file names | data/MANIFEST.md |

**R1 is a replication, not a second sample.** 1341 is compared only with hospital rows mapped to HMO, and it is reported separately; it is never pooled with 1344. In 87.7% of the hospital x code x billing class x negotiated type cells present in both files, the rate sets are identical (82.8% for institutional cells). So R1 mostly re-tests the same contracts, and the report says so.

## 3. Unit of analysis and sample

- **Unit: one hospital x service code x product cell (a pair).** That is a CCN, one of the 12 codes, and the product match of section 4: 1344 with PPO/EPO, or 1341 with HMO.
- **Hospitals:** the 200 hospitals of the hospital project's primary model sample.
  - Kaiser (32 hospitals) is also reported as a separate group and excluded in S6. Kaiser Foundation Health Plan's own rates are never compared at these 32 hospitals (section 4A). No Kaiser hospital has a cell on both sides in the primary match (section 12).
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
  - **(c) Enrollment review:** links I drop in ingest/npi_enrollment_review.csv (Cross-check A) are removed too.
  - **Effect:** (a) removes 40 of the 660 kept links, (b) none, (c) one more (1346554631 for 050599; the other three review drops are already removed by (a)). Checked with exact normalized addresses in the guard. In 1344, 3 NPIs lose 42 institutional rows: 1477596583 (Miller Children's) for 050485, and the rehabilitation NPIs 1942404165 (St. Jude) and 1003956913 (Mission). No pair cell is lost.
- **Cross-check A, NPI enrollment (amendment before the tag; analysis/crosschecks.py):** each kept NPI is looked up in the CMS Hospital Enrollments file (data.cms.gov, provider characteristics, hospital enrollments; release 2026-11-01, file dated 2026-11-12, 9,120 enrollments, 551 in California).
  - **Confirmed:** the NPI is enrolled under the same CCN. **Unit rule (decided 2026-12-21):** an enrollment of a hospital unit counts for its parent hospital, except rehabilitation units (T, e.g. 05T168), children's hospitals (xx33xx, e.g. 053309) and special programs (xx98xx, e.g. 059808), which are separately certified services. The parent is the file's `CAH OR HOSPITAL CCN` when filled; it is empty for every California row, so it is read from the unit CCN (05S058 psychiatric unit → 050058; 05U042 swing beds → 050042).
  - **Enrolled under a different CCN:** sent to manual review in ingest/npi_enrollment_review.csv (decisions are made there, as in npi_decisions.csv). A review decision may drop the link; it never adds one.
  - **Not in the file:** the file lists one NPI per enrollment (the `MULTIPLE NPI FLAG` is Y on 1,034 enrollments), so a missing NPI is not evidence of a wrong link.
  - **Pre-tag result (counts only):** of 660 kept links, 191 confirmed, 5 enrolled under a different CCN, 464 not in the file. Of the NPIs supplying primary pairs, 36 are confirmed and 7 not in the file. The unit rule changes none of these counts (no kept NPI is confirmed only through a unit).
  - **Review decisions (mine, 2026-12-21):** drop 1942404165 (050168; 05T168 rehabilitation unit), 1477596583 (050485; 053309 Miller Children's), 1003956913 (050567; 05T567 rehabilitation unit) and 1346554631 (050599; 059808, a special-program CCN, not the general hospital); keep 1336156363 (050717; 05T717 is Rancho Los Amigos's own unit). The drops remove no primary pair.
  - Used for S9 (section 8).
- **Cross-check B, TIN vs. EIN (amendment before the tag):** for each pair, the insurer provider group's TIN is compared with the hospital's EIN, read from the hospital file name (CMS's naming convention starts the name with the EIN). A 9-digit prefix equal to the hospital's state license number is not an EIN and is ignored (decided 2026-12-21).
  - **Match / mismatch / no EIN** per pair. Reported only, never used to drop pairs (decided 2026-12-21): a hospital is often paid under its system's TIN while its file carries its own EIN, a benign cause.
  - **Pre-tag result (counts only), primary pairs:** 199 match (26 hospitals), 15 mismatch (4 hospitals), 40 no EIN (7 hospitals). Two of the mismatching hospitals (050414 Mercy Folsom, 050516 Mercy San Juan) are paid under one Dignity Health TIN, consistent with a system TIN. EIN-shaped prefixes appear in 242 of 342 price-list file names; 15 equal the license number and are excluded.
  - Both cross-checks are rerun for every insurer.

### Insurer key (hospital side)
- **Join:** `stg_prices` joins `int_facility_ccn` on `price_list_id` (distinct `ccn, price_list_id` where `is_usable`), never on `facility_id`.
- **Payer:** rows naming Blue Shield of California. Other Blue plans are excluded: Anthem Blue Cross, and "Blue Cross Blue Shield" or BlueCard out-of-state plans. Rules in ingest/hospital_bsc.py, tested.
- **Other insurers:** rows are assigned to a parent company by ordered name rules (ingest/hospital_insurers.py, tested; section 4A). A bare "Blue Cross" is Anthem Blue Cross of California (decided 2026-12-21), except rows naming an out-of-state plan or BlueCard: a state suffix, "BCBS", "out of state" or BlueCard marks an out-of-state Blue plan, which is excluded. Pre-tag count: 1,929 of 4,568 Anthem commercial hospital rows (42.2%; 51 hospitals, 297 hospital x code cells) are Anthem only through the bare-"Blue Cross" rule, mostly hospital labels such as "Blue Cross MCS" and "Blue Cross non-MCS – all other plans". After the MCS rule (section 4A) it is 1,369 of the 3,702 commercial rows left (37.0%). Because this is over 10%, S10 excludes them (section 8).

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

## 4A. Every insurer under the same rules (amendment before the tag, 2026-12-21)

**Same rules everywhere.** For every insurer, the matching rules (section 4), agreement categories (section 5), pair rule (section 6), tolerance curve, chance baseline and bootstrap (section 7), sensitivity checks S1–S9 and the replication logic (section 8), and both cross-checks are the ones written for Blue Shield. Only the name rules that find the insurer's rows and the choice of its file differ, and both are fixed below.

**Insurers considered** (hospital-side ranking, section 12): the five with the most hospital x code cells in commercial rows after Blue Shield, namely UnitedHealthcare, Anthem Blue Cross (Elevance), Aetna (CVS Health), Health Net (Centene) and Cigna, and, as the seventh insurer, Kaiser Foundation Health Plan at non-Kaiser hospitals.
- **Kaiser Foundation Health Plan (revised 2026-12-29, replacing its full exclusion of 2026-12-21):**
  - **At Kaiser-owned hospitals, excluded.** 288 of its 553 commercial hospital-side cells are at its own 32 hospitals, where payment is an internal budget, not a contract between separate parties. Its rows there are left out on both sides (hospital rows by `is_kaiser`; insurer rows by the CCN their NPI maps to).
  - **At non-Kaiser hospitals, the seventh insurer,** under the same rules, gate and gate-failure rule as the others: 48 hospitals, 265 cells, 616 commercial rows (counts only). By product (hospitals / cells): HMO 3 / 13, EPO 1 / 4, combined 29 / 167 (mostly "Commercial|All Plans" and "All Commercial Plans"), unclear 17 / 90; no PPO, POS or open-access rows. Its chosen product is therefore HMO. Some unclear labels at one hospital name other Kaiser regions (Colorado, Georgia, Hawaii, Mid-Atlantic, Northwest, out of area); they name no product and do not affect the choice.
  - **Expected gate result from the hospital side:** at most 13 primary cells, so fewer than 50 primary pairs. Unless that changes, Kaiser is reported descriptively from S2 only, labeled "secondary, not primary", and is not in the pooled model.
  - Kaiser hospitals stay in the sample for other insurers and are reported separately (S6).
- **Also not pursued, with the reason (accepted 2026-12-21):**
  - rental networks (MultiPlan, First Health, HealthSmart, Prime Health Services and others): they lease one contract to many payers, so a rate is not one insurer's, and their rates appear in the files of the plans that rent them;
  - medical groups and IPAs (Heritage, Hill Physicians, Monarch and others): they are paid by capitation downstream of a health plan and publish no Transparency in Coverage file;
  - out-of-state Blue plans (BlueCard): claims are priced by the California host plan, whose file already holds those rates;
  - Humana, SCAN and Alignment: their few commercial-labelled rows (147, 63 and 58 cells) most likely belong to Medicare Advantage, where these plans operate; Humana no longer sells employer group medical plans;
  - Molina (62 commercial cells), Sharp Health Plan (7) and Oscar and Western Health Advantage (none): too few commercial cells to pass the gate.

**Inclusion gate, per insurer, decided on counts only before any of its rates is compared:**
1. the networks of its chosen product (see below) have institutional dollar rates for at least 30 of the 200 hospitals on at least 5 of the 12 codes; and
2. its primary match has at least 50 pairs present on both sides.

**The gate is evaluated on the primary match** (decided 2026-12-21): condition 1 on the institutional dollar rates of the chosen product's networks, condition 2 on primary pairs; S2, S3 and replication pairs never count toward it. **An insurer that fails** is reported descriptively from S2 only (coverage counts and agreement shares, no model), every number labeled **"secondary, not primary"**, and it is excluded from the pooled secondary model. *Why 30 and 50 (decided 2026-12-21):* with fewer pairs, the 95% interval of a share near 0.5 is wider than about ±0.14 (1.96 × √(0.25 / 50)), too wide to compare insurers; 30 hospitals gives the system bootstrap enough clusters. That ±0.14 assumes independent pairs; clustering by hospital system widens the interval, so 50 pairs is a floor, not a target. Blue Shield passed the stricter first gate (50 hospitals; 76 had 5 or more codes) and has 254 primary pairs.

**Reporting:** every insurer is reported separately, with its own chance baseline. A **pooled secondary model** adds insurer as a sixth predictor (Blue Shield as reference) to the model in section 7. Only insurers that pass the gate enter it (never a "products combined" insurer, rule 4 below), and the bootstrap still resamples hospital systems, so all of a system's pairs with every insurer move together. Per-insurer results stay primary; the pooled model is secondary.

**Insurer networks per product, chosen and extracted by these rules** (network-level rules decided 2026-12-21, replacing "up to 3 largest PPO files"):
1. **Candidates:** in-network files for California commercial group plans of the insurer's own network, with a product word in the file name, network name or TOC plan names. Out: capitation, dental, vision, behavioral health, Medicare, Medi-Cal, individual-market and other states' files (ingest/inventory_insurers.py, `scope`).
2. **Primary product: the product type with the most hospital-side cells** (decided 2026-12-21, replacing "PPO, then HMO"). For each insurer, its commercial hospital rows are mapped to a product type (product mapping below; `product_of` in ingest/hospital_insurers.py), and the product with the most hospital x code cells is chosen. **Every California commercial network of that product** is extracted, largest first by total compressed size of its candidate files (network label as in section 12), up to the cap (rule 5); rates are de-duplicated across networks, a pair may use a rate from any network of the chosen product, and the chance baseline shuffles the same pooled rows (decided 2026-12-21; `representatives`, `choose_across_networks` and `pool_networks` in ingest/network_extract.py). An insurer that publishes no California network of that product but national ones (Cigna) uses its national networks of that product as California's stand-in under the same rule, and only if it passes the inclusion gate (accepted 2026-12-21). **Blue Shield stays 1344 PPO** (chosen earlier) and **Health Net stays "products combined"** (rule 4).
   - **Combined, unclear and ties (decided 2026-12-21):** "combined" and "unclear" rows do not count when choosing the product, because they name no single network product; ties in cells go to PPO, then HMO, EPO, POS, open access.
   - **Hospital-side commercial rows by product** (counts only, 2026-12-21; ingest/hospital_insurer_products.csv; hospitals / cells):

| Insurer | PPO | HMO | EPO | POS | Open access | Combined | Unclear | Chosen |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| UnitedHealthcare | 46 / 288 | **95 / 769** | 1 / 2 | 0 | 0 | 83 / 651 | 57 / 397 | HMO |
| Anthem Blue Cross (Elevance) | 14 / 71 | **26 / 158** | 6 / 38 | 0 | 0 | 69 / 466 | 87 / 650 | HMO |
| Aetna (CVS Health) | 35 / 214 | **40 / 243** | 2 / 10 | 1 / 1 | 0 | 76 / 523 | 38 / 265 | HMO |
| Cigna | **43 / 262** | 27 / 192 | 0 | 1 / 7 | 1 / 2 | 72 / 384 | 34 / 164 | PPO |
| Health Net (Centene) | 28 / 169 | 16 / 109 | 11 / 31 | 1 / 4 | 0 | 56 / 292 | 73 / 411 | combined (fixed) |
| Blue Shield of California | 26 / 161 | 29 / 182 | 1 / 3 | 1 / 3 | 0 | 72 / 461 | 50 / 319 | 1344 PPO (fixed) |
| Kaiser Foundation Health Plan (non-Kaiser hospitals) | 0 | **3 / 13** | 1 / 4 | 0 | 0 | 29 / 167 | 17 / 90 | HMO |

   A cell can count under several products. Aetna's lead is narrow (243 vs. 214 cells); it holds if "gatekeeper" labels are read as HMO and "non-gatekeeper" as PPO (321 vs. 304). Anthem's unclear column includes its MCS rows.
   - **Networks per insurer and expected downloads** (if every part matched; pass 1 removes parts without kept NPIs; `python ingest/network_extract.py representatives`):

| Insurer | Role | Product | Networks, largest first (parts, size compressed) | Total | Under the 150 GB cap |
|---|---|---|---|---:|---|
| UnitedHealthcare | primary | HMO | Choice-Plus (1, 9.33 GB); CA-VEBA-ALLIANCE-HMO, SignatureValue-Harmony, FULL-OR-HMO-NETWORK, CALPERS-SV-ALLIANCE, VEBA-DIRECT, VEBA-Perform-HMO-Network-1, VALUE-NETWORK, Signature-Value-Alliance (1 each, 10.2–10.4 MB) | 9.42 GB | full |
| | replication | PPO | PPO-00 (2, 31.1 GB; the two copies flagged as possible duplicates in section 12) | 31.1 GB | full (40.6 GB used) |
| Anthem Blue Cross | primary | HMO | CA HMO SELECT PLUS CC99 (80, 113.6 GB) | 113.6 GB | full |
| | replication | PPO | CA PPO SELECT (49, 41.3 GB) | 41.3 GB | **partial**: 36.4 GB left |
| Aetna | primary | HMO | AHF HMO (2, 1.75 GB); HMO (1, 0.90 GB) | 2.65 GB | full |
| | replication | PPO | AHF PPO (106, 108.1 GB) | 108.1 GB | full (110.8 GB used) |
| Cigna | primary | PPO | national stand-ins: NATIONAL PPO, PATHWELL PPO, NATIONAL PPO SAR 1, NATIONAL PPO SAR II (1 each, 1.58–1.59 GB) | 6.35 GB | full |
| | replication | HMO | SOUTHERN CA HMO (1, 35.7 MB) | 0.04 GB | full |
| Health Net | primary (fixed) | combined | healthnet-ca (1, 0.20 GB) | 0.20 GB | full |
| Blue Shield | primary (fixed) | PPO | 1344, already extracted; R1 1341 HMO | – | – |
| Kaiser Foundation Health Plan | primary | HMO | KFHP SC (1, 194.5 MB); KFHP NC (1, 192.2 MB) | 0.39 GB | full |
| | replication | PPO | KPIC NC (Kaiser Permanente Insurance Company, 1, 196.9 MB) | 0.20 GB | full (0.58 GB used) |

   **Kaiser's networks** (2026-12-29): each California region has one file per entity, a single-member zip that the extractor streams (`ZipMemberReader` in ingest/tic_extract.py, tested). Kaiser writes the same network name, "COMMERCIAL (HMO,DHMO)", into the files of different entities, including the PPO insurer's, so a Kaiser network is named by entity and region from the file name, and its product comes from the plan names in that entity's TOC: Kaiser Foundation Health Plan (KFHP) lists HMO plans (per region 62 HMO and 3 POS group plans, plus 24 individual HMO plans in the same file), Kaiser Permanente Insurance Company (KPIC, a Kaiser subsidiary) only PPO plans, and the self-funded files (287 and 315 employer plans, issuer KPIC) name no product, so they are "unclear" and not chosen (`kaiser_network`, `kaiser_product` in ingest/network_extract.py). The extraction keeps rates for kept NPIs of non-Kaiser hospitals only.

   **UnitedHealthcare's California HMO files** (decided 2026-12-21: all of them): every medical file published by its California HMO licensee, UnitedHealthcare of California, under its two TOCs ("UnitedHealthcare of California"; "UHC of California", whose 9,985 plan entries are all named "UHC-HMO-Gated-INN-Only" and point to the Choice-Plus file). The behavioral (OBH-California) and physical-therapy (OHPH, OPH) vendor files are out, as behavioral and non-medical files are for every insurer (`uhc_products`). Blue Shield's and Health Net's files were fixed earlier and are not re-chosen. Pass 1 also reads each part up to the end of its provider references (about half of each part in the Anthem test), reported separately. Small HMO files may hold few hospital rates, which the inclusion gate checks.
3. **Replication product (decided 2026-12-21):** the other of PPO and HMO, its largest California commercial network by the same size rule, compared only with hospital rows of that product, reported separately and never pooled, as R1 is for Blue Shield (1341 HMO, unchanged). Health Net has none. The cap is per insurer: the primary networks are extracted first and the replication gets what is left of the 150 GB, and is reported as "partial coverage" if cut (Anthem: 36.4 GB left for CA PPO Select's 41.3 GB). Networks and sizes are in the table under rule 2.
4. **Combined files:** an insurer that publishes one file for all its California commercial products (Health Net) has no product split on the insurer side. Its primary match uses all its commercial products and is reported as "products combined"; S3 does not apply. It is never pooled with other insurers' product-specific primaries, so it does not enter the pooled secondary model (accepted 2026-12-21).
5. **Multi-part networks (decided 2026-12-21; ingest/network_extract.py, tested):**
   - **Pass-1 screening:** pass 1 of the extractor (provider references only; it stops where they end) runs on every part of each chosen network, to find the parts that reference at least one of the kept NPIs. Only those parts are extracted (pass 2).
   - **Download cap: 150 GB compressed per insurer,** fixed now, counting the parts extracted in pass 2 (pass-1 reads stop early and are reported separately). Networks are taken in order (primary networks largest first, then the replication), each with what is left of the cap. If a network's matching parts exceed what is left, its parts are extracted in descending order of matched kept NPIs until the next part would pass the cap; later networks are left out, and the insurer is reported as **"partial coverage"**, listing the parts and the hospitals left out (hospitals referenced only in parts left out).
   - **Ties and remote references (decided 2026-12-21):** ties in matched NPIs go to the smaller part, then the file name, so more parts fit under the cap and the order is fixed in advance. A part whose pass 1 meets remote provider references it cannot resolve counts as matching, so it is never silently skipped; it ranks by the NPIs pass 1 did find, and the number of such parts is reported per insurer (`remote_reference_parts`). Known so far: 0 of the 2 Anthem parts screened; every other part is counted when pass 1 runs on its network.
   - **De-duplication:** rate rows identical across parts and across networks of the chosen product (same hospital NPI, TIN, code, arrangement, negotiated type, rate, billing class, setting, service codes, modifiers and expiration date; provider-group IDs are ignored because they are numbered within each file) are kept once before pairing.
   - **Pass-1 test (2026-12-21, keys only):** on the two smallest parts of Anthem CA PPO Select (21 MB each), pass 1 found 15 kept NPIs at 10 hospitals in each, no remote references, and read 10.5 MB of each file (provider references fill the first half of these parts).
   - **Expected downloads:** see rule 2.
6. **Duplicates (decided 2026-12-21):** candidate files are first flagged when their network label matches and their sizes agree within one part per million (section 12). This is only a pre-filter; hashing decides: a flagged pair is a duplicate only if the hashes of their extracted rate sets are identical, as was done for 1344 and 1341; a duplicate is dropped, and the share of identical rate sets between an insurer's PPO and HMO files is reported with its replication.

**Product mapping, generalized from Blue Shield:**
- **Out for every insurer:** Medicare and Medicare Advantage ("MCR" as a prefix, "65 plus", D-SNP, MAPD), Medi-Cal (including Blue Shield Promise and "MCAL"), individual market (Covered California, exchange or the stem "exchang", IFP, QHP, Ambetter, Blue Shield's EPN), TRICARE and VA, workers' compensation, and behavioral health carve-outs.
- **Products** (decided 2026-12-21 for every insurer; `product_of` in ingest/hospital_insurers.py): PPO, HMO, EPO, POS and open access by generic product words ("open access", "OA", "OAP", "Managed Choice" for open access; "EPPO" is EPO). A row with exactly one product word is that product; several product words, or a label covering all (other) plans ("all commercial plans", "all other plans"), is **combined**; no product word is **unclear**. Brand names (Vivity, LocalPlus, Navigate, Trio) and "gatekeeper" are not read as products, because what they map to differs by insurer and year. Combined and unclear rows enter S2 only. Blue Shield keeps its own mapping (ingest/hospital_bsc.py).
- **Anthem "MCS" labels are "unclear" (decided 2026-12-21, before the tag):** 866 Anthem commercial rows at 44 hospitals carry labels such as "Blue Cross MCS", "Commercial|MCS" or "Anthem Mcs (Indx) All Commercial Plans", nearly always next to a "non-MCS" line ("all other plans"). The term is not defined in the hospital rows, their notes columns or the hospital project; the raw hospital files were not read. Public Anthem termination notices list "MCS" with ASO, JAA and other self-funded plans, apart from its commercial PPO/EPO/HMO/POS products, and one hospital labels the line "MCS Commercial/Covered California". The same 51 hospital files list separate Anthem lines for Medi-Cal (33), Medicare or Medicare Advantage, and the exchange (27), so MCS is not the government line, but it is not clearly commercial group either. MCS rows are therefore product "unclear": out of the primary match, in S2 only. "Non-MCS" rows stay commercial (decided 2026-12-21): their labels say "all other plans" or "All Commercial Plans". Effect on Anthem's commercial hospital side: 127 hospitals (unchanged), 904 hospital x code cells (906 before), 3,702 rows (4,568); 97 hospitals with 5 or more codes (unchanged). The gate itself needs Anthem's insurer extract (both its parts count insurer-side rates and pairs), so it is decided then; the hospital side does not prevent it (S10: 89 hospitals, 686 cells, 75 hospitals with 5 or more codes). `is_mcs` in ingest/hospital_insurers.py, tested.
- **Same-network products:** an EPO or POS row joins the PPO primary match only where the insurer documents that the product uses the PPO file's network (as Blue Shield's EPO uses its Full PPO Network). The document's URL and date go in the decision log before that insurer's comparison. Without such a document, EPO and POS rows enter S2 only.
- **S2 broader** adds rows naming several products or none; **S3 strict** is the primary product only (PPO for Blue Shield and Cigna, HMO for the HMO-primary insurers; decided 2026-12-21).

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
- The dry-run gate in section 10 uses this baseline.

**Tolerance curve (secondary; amendment before the tag):**
- For pairs present on both sides, the share whose chosen pair has abs(H − I) / I within 0.5%, 1%, 2%, 5%, 10% and 25% of the insurer rate (`TOLERANCES` in analysis/reconcile.py). The pair is the one chosen by the pair rule.
- Each point is reported with its own 200-shuffle chance baseline (same seeds) and a system-bootstrap 95% interval (2,000 replicates).
- The four categories of section 5 stay primary; the curve shows where agreement sits between them, so no single band decides the story.
- *Why:* the 0.5% and 10% cut-offs are conventions from earlier studies; a curve lets readers see agreement at the tolerance they care about.
- **Pre-tag baseline on shuffled data only** (closest pair, 200 shuffles), mean (95% range): 0.5% 0.010 (0.000–0.024); 1% 0.018 (0.004–0.035); 2% 0.035 (0.016–0.063); 5% 0.076 (0.047–0.106); 10% 0.137 (0.098–0.177); 25% 0.308 (0.256–0.366). The code check on synthetic data passes (curve rises with the tolerance and lies inside its bootstrap interval).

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
| S3 | Strict primary product only (PPO for Blue Shield and Cigna; HMO for the HMO-primary insurers; decided 2026-12-21) | Tests the PPO + EPO choice (for HMO, the same-network products) |
| S4 | Date window tighter and looser than the primary window | Timing is a benign cause of mismatch |
| S5 | Exclude pairs whose hospital match rests only on Trilliant-only NPIs (441 of the 660 kept NPIs are Trilliant-only) | NPIs confirmed by the hospital's own file or the state files are stronger evidence |
| S6 | Exclude Kaiser hospitals and stale hospital files (`is_stale_file`) | Kaiser mainly serves its own plan; stale files are a timing cause |
| S7 | Exclude hospital rows with unknown billing class | An unknown billing class could hide professional fees |
| S8 | Exclude insurer rows from NPIs registered to several campuses or sites: the state files tie the NPI to sites at more than one address, or its NPPES address is not a state-listed site of its CCN. Addresses are normalized first (building and suite text dropped, street suffixes, spelled numbers and ordinals standardized, ZIP not compared), then compared **exactly**: same house number and street name (decided 2026-12-21). 89 of 660 kept links are flagged (analysis/s8_multi_site_npis.csv); 8 of them supply rows to primary pairs: 1497021265 (050025, La Jolla), 1912982216 (050069), 1942247291 (050078), 1023010113 (050135), 1891904942 (050168, Brea), 1518951300 (050224, Irvine), 1689772592 (050454), 1992752315 (050567, Laguna Beach). Pre-tag count: 230 of 254 primary pairs left (33 hospitals) | A rate from a multi-site NPI may belong to another campus |
| S8b | As S8, but the same street within 100 house numbers counts as one site (campuses span several numbers, e.g. 505 and 513 Parnassus Ave). 80 links flagged (analysis/s8b_multi_site_npis.csv); 7 supply rows to primary pairs (S8's list without 1942247291). Pre-tag count: 242 of 254 primary pairs left (34 hospitals). The 9 links flagged by S8 but not S8b are all same-street addresses 8–200 numbers apart: 1083732853 (050042, 2450/2550 Sister Mary Columba Dr), 1124281100 (050071, 710/700 Lawrence Expy), 1427123132 (050075, 280/275 MacArthur Blvd), 1942247291 (050078, 1300/1386 W 7th St; supplies primary pairs), 1841277704 (050324, 9888/9896 Genesee Ave), 1235212465 (050348, 100/101 The City Dr S), 1124225743, 1184950529 and 1982939914 (050454, 513/505 Parnassus Ave). None is flagged by S8b only | Shows how much the exact-address choice in S8 matters |
| S9 | Keep only pairs whose insurer NPIs are all confirmed by Cross-check A for that CCN (section 4). Pre-tag count: 209 of 254 primary pairs | Tests the NPI-to-CCN links against an independent CMS source |
| S10 | Anthem only: exclude hospital rows assigned to Anthem only through the bare-"Blue Cross" rule (no Anthem, Elevance or WellPoint in the name; `anthem_by_bare_blue_cross` in ingest/hospital_insurers.py). Added because 42.2% of Anthem commercial rows rely on it (37.0% after the MCS rule; section 4) | Tests the assumption that a bare "Blue Cross" in California is Anthem |
| R1 | 1341 HMO vs. hospital HMO rows, reported separately | Replication on a second product, largely the same contracts |

For other insurers, R1 is the replication of section 4A, rule 3.

Agreement shares and their intervals are rerun for every check, S1–S9 (with S8b), S10 for Anthem, and R1 (S7, S8, S8b, S9 and S10 are agreement shares only). The predictors model is rerun only for S1 and S2 (S3 has too few pairs for 8 parameters).

## 9. Mismatch causes for Step 5 (guide Step 5; to be final before any labeling)

Rate-type mismatch; professional vs. facility; plan or network mismatch; timing; units or bundling; zombie rate; hospital data issue; two insurer rate sets (e.g., Anthem MCS vs. non-MCS); true conflict; unknown. The definitions are the guide's, except the added one:
- **Two insurer rate sets (added before the tag, 2026-12-21):** for a cell where the insurer file lists several rates, the hospital rate may match a different rate set of the same insurer (for example Anthem's MCS vs. non-MCS contract lines), not the one chosen by the pair rule. A benign cause, not an error by either side.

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
    - After the decisions of 2026-12-21 (exact addresses in S8, S8b added, enrollment review drops, unit rule): primary 254 / 59 / 616 / 37 (unchanged); S8 230 / 83 / 527 / 33; S8b 242 / 71 / 530 / 34; S9 209; Cross-check A 191 / 5 / 464 (unchanged). Dry-run gate: PASS, with the same values as below.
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

**Hospital side by insurer (counts only, 2026-12-21; ingest/hospital_insurers.py, ingest/hospital_insurer_ranking.csv).** The 200 hospitals, 12 codes, comparable-dollar rows, professional billing class left out, commercial segment:

| Insurer parent | Hospitals | Hospital x code cells | Rows |
|---|---:|---:|---:|
| UnitedHealthcare | 125 | 1,023 | 5,440 |
| Anthem Blue Cross (Elevance) | 127 | 906 | 4,568 |
| Aetna (CVS Health) | 124 | 852 | 3,185 |
| Blue Shield of California | 119 | 763 | 3,473 |
| Health Net (Centene) | 115 | 733 | 1,912 |
| Cigna | 108 | 606 | 2,475 |
| Kaiser Foundation Health Plan (all hospitals; 48 non-Kaiser hospitals, 265 cells, 616 rows are analysed) | 80 | 553 | 1,045 |
| Medical groups / IPAs (not insurers) | 61 | 401 | 899 |
| Rental networks (not insurers) | 54 | 337 | 1,235 |
| Humana / SCAN / Molina / Alignment | 17 / 11 / 9 / 11 | 147 / 63 / 62 / 58 | 196 / 106 / 125 / 138 |
| Out-of-state Blue plans | 10 | 38 | 578 |
| Other or unnamed | 128 | 1,029 | 4,772 |

Counts by segment, before product rules. For Anthem, 866 of its commercial rows (44 hospitals, 330 cells) are MCS lines that section 4A makes "unclear" (S2 only); without them, Anthem has 127 hospitals, 904 cells and 3,702 rows.

The "other or unnamed" group is many small names (hospital employee plans, self-funded employer platforms, regional plans), none with more than 13 hospitals. Medicare, Medi-Cal and exchange rows are counted separately in the CSV and never matched.

**Insurer file inventory (no rate file read; 2026-12 TOCs; ingest/inventory_insurers.py, ingest/inventory_tic.py).** Candidate in-network files that could cover California commercial products:

| Insurer | TOCs read | Candidate files | Total, GB compressed | Largest file | Network names (examples) |
|---|---|---:|---:|---|---|
| Anthem Blue Cross (Elevance) | 1 national (2026-12-01, 11.65 GB, streamed 2026-12-21) | 157 | 194.7 | CA_HXCVMED0000, 2.26 GB (CA HMO Select Plus CC99) | California networks are the files named CA_<code>: CA PPO Select (49 files, 41.3 GB), CA PPO Prudent Buyer (16 + 1, 27.8 GB), CA PPO Advantage (7 + 1, 12.1 GB), CA HMO Select Plus CC99 (80 files, 113.6 GB); 2 POS/PPO-labelled files and 3 telehealth vendor files (K Health, Lark, LiveHealth Online; under 0.1 GB) are product "unclear". Files of one network differ in size; none flagged as possible duplicates. Of 11,636 files, 10,948 are BlueCard files named <yyyy-mm>_<plan code>_… (out): the 510 that list California plans are other states' host-plan files used by California members out of state, and the 322 with plan code 040 list no California plan; 527 are other states' Anthem networks |
| UnitedHealthcare | 4 California entities (2026-12-01) | 41 | 324.1 | Benefits Plan of California PP1-00, 15.57 GB | Plan-design networks of UnitedHealthcare Benefits Plan of California (PPO-00, EPO-00, POS-00, EP1-50, PS1-63; Choice Plus, Select Plus, Options PPO, Core); HMO networks of UnitedHealthcare of California (Signature Value, Signature Value Alliance and Harmony, Full HMO; about 10 MB each). 8 networks appear twice, under "Benefits Plan of California" and "Benefits Plan of CA", at sizes within 1 ppm: flagged as possible duplicates |
| Aetna (CVS Health) | 2 California fully insured (2026-12-05) | 1,969 | 1,575.3 | AHF OA MC, 1.40 GB | AHF OA MC (1,452 per-plan files of 0.98–1.40 GB, likely one network repeated), AHF PPO (106), AHF HMO (2), Aetna Open Access Managed Choice (404 small files), Open Access Health Network Only. One dental network in the older inventory is left out |
| Cigna | 1 national, AccessMRF mirror (2026-12-01) | 14 | 16.4 | LocalPlus SAR, 1.78 GB | Southern CA HMO, Southern CA Select and Value networks (California); National OAP, National PPO (and SAR variants), LocalPlus, PathWell (national, may include California) |
| Health Net (Centene) | 1 (2026-12-03) | 1 | 0.2 | healthnet-ca, 0.20 GB (plain JSON) | One combined file for all California group plans, PPO and HMO together (1,309 plan entries) |
| Kaiser Foundation Health Plan | 6 California (2026-12-01; Northern and Southern California regions; read 2026-12-29) | 6 | 1.10 | KPIC NC, 0.20 GB (zip) | Per region: KFHP (HMO; NC 192.2 MB, SC 194.5 MB), KPIC (PPO; NC 196.9 MB, SC 132.8 MB), self-funded (NC 191.9 MB, SC 192.1 MB). Every file's own network name is "COMMERCIAL (HMO,DHMO)" except the Northern California self-funded file ("SELF-FUNDED") |

Sizes are from HEAD requests; network names are read from the first 64 KB of a file, or from the file name where the file does not carry one (UnitedHealthcare, Health Net).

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
| + | Tolerance curve, Cross-checks A and B, S9 (added before the tag) | As in sections 4, 7 and 8 | Show agreement at every tolerance, and test the identifier links against independent sources |
| + | Unit-enrollment rule and the five review rows (Cross-check A) | A unit counts for its parent except children's, rehabilitation (T) units and 98xx special programs; drop 1942404165, 1477596583, 1003956913, 1346554631; keep 1336156363 | Separately certified services are not the general hospital; Rancho's 05T717 is its own unit |
| + | S8 address comparison | Exact normalized addresses; S8b repeats S8 with a 100-house-number tolerance | Exact is the stricter, simpler rule; S8b shows how much it matters |
| + | TIN vs. EIN | Reported only, never used to drop pairs | A system TIN against a hospital EIN is a benign cause |
| + | Four remaining proposals (accepted 2026-12-21) | Bare "Blue Cross" = Anthem except out-of-state or BlueCard names, with S10 because 42.2% of Anthem rows rely on it; the gate rationale, with 50 pairs as a floor because system clustering widens the interval; the 1 ppm size pre-filter, with hashing deciding duplicates; a license number is not read as an EIN | As given in sections 4, 4A and 8 |
| + | Anthem "MCS" labels (decided before the tag) | Product "unclear": out of the primary, S2 only; non-MCS rows stay commercial ("all other plans" / "All Commercial Plans"); "two insurer rate sets" added to the Step 5 causes | MCS is defined nowhere in the data and public notices group it with self-funded plans; not clearly commercial |
| + | Every insurer (added before the tag) | Section 4A: same rules, gate per insurer, separate reports, pooled secondary model, file-choice and product rules | Q4 compares insurers without changing any rule written for Blue Shield |
| + | Representative network and multi-part extraction (decided 2026-12-21, replaces "up to 3 largest PPO files") | The representative is a network (largest California commercial PPO network by total size, then HMO); pass 1 on every part, extract only parts with kept NPIs; 150 GB compressed cap per insurer, parts by matched NPIs, "partial coverage" reported with parts and hospitals left out; identical rate rows across parts kept once | Networks are split over many files; screening keeps the download small and the cap bounds cost in advance |
| + | Representative product by hospital-side cells (decided 2026-12-21, replaces "PPO, then HMO") | For each insurer the product type with the most hospital-side commercial cells, then that product's largest California commercial network; Blue Shield stays 1344 PPO, Health Net "combined". Result: UnitedHealthcare, Anthem and Aetna HMO; Cigna PPO. Ties in matched NPIs go to the smaller part, then the file name; parts with unreadable remote references count as matching and are counted per insurer | The representative should be the product the hospital side reports most, so the most pairs can be formed |
| + | Kaiser Foundation Health Plan (decided 2026-12-29, revises its exclusion) | Excluded at Kaiser-owned hospitals (internal budget, not a contract between separate parties); the seventh insurer at non-Kaiser hospitals under the same rules, gate and gate-failure rule. Chosen product HMO (13 hospital-side cells); networks KFHP SC and KFHP NC (0.39 GB), replication KPIC NC (0.20 GB) | Kaiser's contracts with outside hospitals are real negotiated rates; its own hospitals' are not |
| + | Product choice details, replication, cap order, S3, every network of the product, gate failure (decided 2026-12-21) | Combined and unclear rows do not choose the product, ties PPO > HMO > EPO > POS > open access; replication = the other of PPO and HMO, largest network; primary extracted first, replication gets the rest of the 150 GB and is reported as partial if cut; S3 = primary product only; every California network of the chosen product extracted largest first up to the cap, rates de-duplicated across networks, pairs and the chance baseline use any of them (UnitedHealthcare: all its California HMO files); the gate is evaluated on the primary match, and an insurer that fails is reported descriptively from S2 only, labeled "secondary, not primary", and left out of the pooled model | Uses the product hospitals report most and all of the insurer's rates for it, within a fixed download budget |
| + | Section 4A details proposed by Claude (accepted 2026-12-21) | Not pursued: rental networks, medical groups/IPAs, out-of-state Blues, Humana/SCAN/Alignment, Molina/Sharp. Health Net reported as "products combined", never pooled. Cigna's national PPO file as California's stand-in, subject to the inclusion gate | As given in section 4A |

## 14. Public use and safeguards (added before the tag, 2026-12-21; follows docs/guide.md, "Making it useful to Californians")

**These commitments change no analysis rule.** They govern how results are published, not how they are computed; every rule in sections 1–13 stands as written.

**Audiences:** patients and families; employers and union health funds; regulators and policymakers; journalists and researchers; hospitals and insurers.

**Deliverables:**
1. A public findings page (GitHub Pages) in plain language at about an 8th-grade reading level, then the evidence.
2. A hospital and insurer lookup: agreement by insurer and service for each hospital, with the most likely cause of each mismatch.
3. Open data: the matched pairs as CSV, with a data dictionary and a clear license.
4. A two-page brief for policymakers and employers, and a short patient guide on using posted prices.
5. A Spanish version of the patient guide and the lookup's labels, reviewed by a fluent speaker before publishing.

**Safeguards:**
- Every page says that a negotiated rate is not what a patient pays, and points to the insurer's cost estimator and the patient's right to a good-faith estimate.
- A mismatch is never called an error or wrongdoing. Its cause is shown next to it, including "unknown".
- Before publishing, each named hospital system and insurer gets a short summary of its results by email and two weeks to point out mistakes; any response is noted. The site gives a corrections address.
- Uncertainty is shown everywhere: confidence intervals, the chance baseline, sample sizes, and "not enough data" instead of a guess.
- A health-policy faculty member or practitioner reviews the findings and limitations before release.

**Update cadence:** every number carries its data date, and every page shows "last updated". The analysis is re-run at least twice a year under the tagged plan (a changed plan needs a new tag first), including the 2027 follow-up after the new federal file rules take effect. Pages that are no longer maintained are retired.
