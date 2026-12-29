# Blue Shield of California: insurer vs. hospital negotiated rates (results)

Computed exactly as analysis/PLAN.md at tag `preregistration-v1`, with the post-tag deviations listed at the end (all decided before any result was computed; docs/decision_log.md, 2026-12-29). Insurer file: network 1344 PPO SG DMHC, TOC 2026-12-01. Hospital side: the 200-hospital model sample, 12 services. Every share shows its n; 95% intervals come from 2,000 bootstrap replicates resampling hospital systems (seed 20261221). A negotiated rate is not what a patient pays.

## 1. Headline (primary match, closest pair)

| Measure | Value | 95% CI (system bootstrap) |
|---|---|---|
| Coverage (hospital x code cells) | 929 cells: 254 both sides, 56 hospital only, 616 insurer only, 3 rate-type mismatch | section 2 |
| Pairs on both sides (scored) | 254 | 37 hospitals, 17 systems |
| Exact | 4.7% (n = 12) | 0.9%–14.4% |
| Close | 39.4% (n = 100) | 15.7%–75.4% |
| Different | 41.3% (n = 105) | 3.9%–69.8% |
| Very different | 14.6% (n = 37) | 1.3%–45.5% |
| Agreement (exact + close) | 44.1% (n = 112 of 254) | 20.7%–81.4% |
| Chance baseline (200 shuffles) | 13.7% | 95% range 9.8%–17.7% |
| Agreement above chance | 30.4 points | real share minus baseline mean |
| Median log(H/I) | -0.079 (H/I = 0.924) | -0.143 to 0.014 |

## 2. Coverage, all cells (hospital x code)

| coverage | n | share | 95% CI |
|---|---|---|---|
| both sides | 254 | 27.3% | 12.9%–40.1% |
| hospital only | 56 | 6.0% | 2.1%–12.2% |
| insurer only | 616 | 66.3% | 53.7%–80.6% |
| rate-type mismatch | 3 | 0.3% | 0.0%–1.2% |

Cells in all: 929. "Hospital only" and "insurer only" are cells with a qualifying dollar rate in one source; "rate-type mismatch" cells have a hospital dollar rate but only per diem or percentage insurer rates. Neither enters the agreement shares (PLAN.md section 5).

## 3. Agreement categories, pairs on both sides

| category | n | share | 95% CI |
|---|---|---|---|
| exact | 12 | 4.7% | 0.9%–14.4% |
| close | 100 | 39.4% | 15.7%–75.4% |
| different | 105 | 41.3% | 3.9%–69.8% |
| very different | 37 | 14.6% | 1.3%–45.5% |

## 4. Direction

| measure | value | 95% CI | n |
|---|---|---|---|
| median log(H/I) | -0.079 | -0.143 to 0.014 | 254 |
| share of pairs with H > I | 24.0% | 5.3%–56.4% | 254 |

## 5. By service group

| service group | n pairs | hospitals | exact | close | different | very different | exact + close | 95% CI | flag |
|---|---|---|---|---|---|---|---|---|---|
| imaging | 89 | 24 | 0.0% | 53.9% | 30.3% | 15.7% | 53.9% | 22.0%–90.6% |  |
| inpatient | 45 | 18 | 17.8% | 6.7% | 66.7% | 8.9% | 24.4% | 10.8%–72.2% | small (n < 50) |
| labs | 44 | 22 | 9.1% | 54.5% | 27.3% | 9.1% | 63.6% | 28.0%–100.0% | small (n < 50) |
| procedures | 76 | 29 | 0.0% | 32.9% | 47.4% | 19.7% | 32.9% | 12.2%–68.4% |  |

## 6. By hospital system (descriptive, not a ranking)

This view is descriptive, not a ranking: it shows where the two disclosures agree, not which system prices better or worse, and it does not say either party is wrong. Systems are listed by name. Intervals resample the system's hospitals and are given only for systems with 5 or more hospitals in the pairs (post-tag deviation); every system here has fewer than 50 pairs unless shown otherwise.

| system | n pairs | hospitals | exact | close | different | very different | exact + close | 95% CI | flag |
|---|---|---|---|---|---|---|---|---|---|
| AHMC HEALTHCARE INC | 32 | 5 | 0.0% | 90.6% | 9.4% | 0.0% | 90.6% | 75.0%–100.0% | small (n < 50) |
| AHMC SETON MEDICAL CENTER | 6 | 1 | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| CommonSpirit Health | 6 | 2 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | – | small (n < 50) |
| Eisenhower Health | 6 | 1 | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| Emanate Health | 22 | 2 | 0.0% | 0.0% | 0.0% | 100.0% | 0.0% | – | small (n < 50) |
| Hoag Memorial Hospital Presbyterian | 5 | 1 | 0.0% | 80.0% | 20.0% | 0.0% | 80.0% | – | small (n < 50) |
| John Muir Health | 4 | 2 | 0.0% | 0.0% | 0.0% | 100.0% | 0.0% | – | small (n < 50) |
| KPC HEALTHCARE INC | 4 | 2 | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| MemorialCare Health System | 33 | 3 | 0.0% | 72.7% | 27.3% | 0.0% | 72.7% | – | small (n < 50) |
| Pomona Valley Hospital Medical Center | 7 | 1 | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| Prospect Medical Holdings | 8 | 2 | 0.0% | 0.0% | 0.0% | 100.0% | 0.0% | – | small (n < 50) |
| Providence | 90 | 9 | 2.2% | 2.2% | 95.6% | 0.0% | 4.4% | 1.0%–8.3% |  |
| Stanford Health Care | 9 | 1 | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| University of California Health | 6 | 2 | 0.0% | 50.0% | 0.0% | 50.0% | 50.0% | – | small (n < 50) |
| University of Southern California | 2 | 1 | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| WATSONVILLE COMMUNITY HOSPITAL | 5 | 1 | 80.0% | 20.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |
| WHITTIER HOSPITAL MEDICAL CENTER | 9 | 1 | 0.0% | 100.0% | 0.0% | 0.0% | 100.0% | – | small (n < 50) |

## 7. Safety-net, rural and Kaiser hospitals (reported separately)

| safety-net status | n pairs | hospitals | exact | close | different | very different | exact + close | 95% CI | flag |
|---|---|---|---|---|---|---|---|---|---|
| not safety-net | 200 | 27 | 2.0% | 30.5% | 51.0% | 16.5% | 32.5% | 12.0%–74.8% |  |
| safety-net | 54 | 10 | 14.8% | 72.2% | 5.6% | 7.4% | 87.0% | 62.5%–100.0% |  |

| rural status | n pairs | hospitals | exact | close | different | very different | exact + close | 95% CI | flag |
|---|---|---|---|---|---|---|---|---|---|
| urban | 254 | 37 | 4.7% | 39.4% | 41.3% | 14.6% | 44.1% | 20.7%–81.4% |  |

No rural hospital has a primary pair, so rural hospitals cannot be reported separately here.

Kaiser hospitals: 0 pairs on both sides (none expected; PLAN.md section 12).

## 8. Tolerance curve (secondary)

| within | share of pairs | 95% CI | chance baseline (mean) | baseline 95% range | n |
|---|---|---|---|---|---|
| 0.5% | 3.9% | 0.9%–12.1% | 1.0% | 0.0%–2.4% | 254 |
| 1.0% | 4.7% | 0.9%–14.4% | 1.8% | 0.4%–3.5% | 254 |
| 2.0% | 16.5% | 3.1%–42.6% | 3.5% | 1.6%–6.3% | 254 |
| 5.0% | 37.8% | 16.7%–71.4% | 7.6% | 4.7%–10.6% | 254 |
| 10.0% | 44.1% | 20.7%–81.4% | 13.7% | 9.8%–17.7% | 254 |
| 25.0% | 78.3% | 50.0%–91.3% | 30.8% | 25.6%–36.6% | 254 |

## 9. Predictors model

**Primary:** not estimable (no government-owned hospitals among the 37) — empty category own = government; empty category own = government (labs merged into imaging).

**S1 (median pair):** not estimable (no government-owned hospitals among the 37) — empty category own = government; empty category own = government (labs merged into imaging).

**S2 (broader product match), pre-registered** (n = 523 pairs, 31 systems; errors clustered by system).

| term | odds ratio | 95% CI (cluster-robust) |
|---|---|---|
| C(group, Treatment('procedures'))[T.imaging] | 0.97 | 0.35–2.67 |
| C(group, Treatment('procedures'))[T.inpatient] | 0.57 | 0.22–1.50 |
| C(group, Treatment('procedures'))[T.labs] | 1.67 | 0.54–5.11 |
| C(own, Treatment('nonprofit'))[T.for-profit] | 3.84 | 0.76–19.42 |
| C(own, Treatment('nonprofit'))[T.government] | 2.07 | 0.44–9.72 |
| C(in_system)[T.True] | 1.57 | 0.15–16.70 |
| C(multi_rate)[T.True] | 0.50 | 0.15–1.67 |
| file_gap | 0.80 | 0.63–1.01 |

### Exploratory, not pre-registered

Added after the tag (docs/decision_log.md, 2026-12-29), before any result was computed: the primary model with ownership coded nonprofit vs. for-profit, because no government-owned hospital has a pair. Not part of the headline.

**Exploratory primary model (nonprofit vs. for-profit):** not estimable (did not converge with labs as their own group; did not converge with labs merged into imaging).

### Exploratory, not pre-registered: without Providence, and a copy check (post-tag; docs/decision_log.md, 2026-12-29)

**Primary agreement without Providence** (all 16 Providence hospitals in the 200-hospital sample removed from both sides; 9 of them had scored pairs). Not part of the headline.

| Measure | Value | 95% CI |
|---|---|---|
| Pairs scored | 164 (28 hospitals, 16 systems) |  |
| Agreement (exact + close) | 65.9% | 40.4%–85.7% |
| Chance baseline (200 shuffles, same rule, without Providence) | 15.5% | 95% range 9.1%–21.3% |
| Agreement above chance | 50.4 points |  |

| category | n | share | 95% CI |
|---|---|---|---|
| exact | 10 | 6.1% | 0.0%–18.5% |
| close | 98 | 59.8% | 33.0%–78.9% |
| different | 19 | 11.6% | 1.3%–22.2% |
| very different | 37 | 22.6% | 2.2%–53.1% |

**Copy check, S4 6-month group** (7 hospitals whose file is within 6 months of 2026-12-01; counts only). For each hospital: codes where its Blue Shield (primary-matched) rate equals a 1344 rate to the cent, and how many of those identical values the same file also posts for another payer. An identical value posted for several payers can be a shared fee schedule or a rate copied across payer lines; this check does not say which.

| ccn | codes with a Blue Shield rate | codes identical to a 1344 rate | of those, same value posted for another payer | other payer names with an identical value | their parent companies |
|---|---|---|---|---|---|
| 050102 | 7 | 0 | 0 | 0 |  |
| 050194 | 6 | 2 | 2 | 4 | UnitedHealthcare; other / unnamed |
| 050226 | 6 | 0 | 0 | 0 |  |
| 050231 | 9 | 0 | 0 | 0 |  |
| 050238 | 3 | 2 | 0 | 0 |  |
| 050746 | 10 | 2 | 0 | 0 |  |
| 050747 | 10 | 2 | 0 | 0 |  |

## 10. Sensitivity checks and replication (each reported separately, never pooled)

| check | what changes | pairs | hospitals | hospital only | insurer only | exact | close | different | very different | exact + close | 95% CI | flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Primary | closest pair, 1344 vs. PPO + EPO + PPO/EPO rows | 254 | 37 | 56 | 616 | 4.7% | 39.4% | 41.3% | 14.6% | 44.1% | 20.7%–81.4% |  |
| S1 | median pair instead of closest pair | 254 | 37 | 56 | 616 | 2.8% | 30.3% | 52.0% | 15.0% | 33.1% | 13.3%–71.6% |  |
| S2 | broader product match (adds HMO/PPO mixes and no product named) | 523 | 92 | 188 | 347 | 22.9% | 41.7% | 24.7% | 10.7% | 64.6% | 47.1%–85.3% |  |
| S3 | strict PPO only | 135 | 24 | 31 | 735 | 7.4% | 46.7% | 41.5% | 4.4% | 54.1% | 23.6%–90.5% |  |
| S4 tighter | hospital file within 6 months of 2026-12-01 | 31 | 7 | 40 | 839 | 32.3% | 67.7% | 0.0% | 0.0% | 100.0% | 100.0%–100.0% | small (n < 50) |
| S4 looser | hospital file within 24 months of 2026-12-01 | 260 | 39 | 56 | 610 | 4.6% | 39.6% | 41.5% | 14.2% | 44.2% | 21.0%–80.8% |  |
| S5 | pairs resting only on Trilliant-only NPIs excluded | 248 | 36 | 56 | 616 | 4.8% | 37.9% | 42.3% | 14.9% | 42.7% | 18.1%–81.3% |  |
| S6 | Kaiser hospitals and stale hospital files excluded | 254 | 37 | 56 | 616 | 4.7% | 39.4% | 41.3% | 14.6% | 44.1% | 20.7%–81.4% |  |
| S7 | hospital rows with unknown billing class excluded | 223 | 29 | 45 | 647 | 3.6% | 37.2% | 44.4% | 14.8% | 40.8% | 15.7%–84.3% |  |
| S8 | insurer NPIs at several sites excluded (exact addresses) | 230 | 33 | 80 | 527 | 4.8% | 41.7% | 40.4% | 13.0% | 46.5% | 20.9%–84.7% |  |
| S8b | as S8, same street within 100 house numbers is one site | 242 | 34 | 68 | 530 | 5.0% | 39.7% | 43.0% | 12.4% | 44.6% | 19.9%–84.7% |  |
| S9 | only pairs whose insurer NPIs are all confirmed by CMS enrollment | 209 | 30 | 56 | 616 | 5.7% | 39.2% | 42.6% | 12.4% | 45.0% | 18.5%–80.1% |  |
| R1 | 1341 HMO network vs. hospital HMO rows (replication, never pooled) | 225 | 37 | 77 | 647 | 8.4% | 50.7% | 21.8% | 19.1% | 59.1% | 37.3%–78.5% |  |

S1 chance baseline (median pair, 200 shuffles): mean 11.2%, 95% range 7.5%–15.0%; S1 agreement above chance 21.8 points. S10 applies to Anthem only. Coverage counts in the table are cells (hospital x code).

## 11. Reading these numbers (PLAN.md sections 9 and 11)

- A negotiated rate is not a patient's cost.
- A pair outside the exact and close bands is a disagreement between two disclosures, not evidence that either side is wrong or acting in bad faith. Possible benign causes are dates, plan or product, units (per diem vs. case rate), billing class, setting, modifiers, bundling, and two insurer rate sets in one cell. Causes are classified in Step 5; until then every disagreement's cause is "not yet classified".
- The closest-pair rule leans toward agreement where a side lists many rates; S1 (median pair) and the chance baseline show how much.
- No hospital or system is ranked on agreement or price. The by-system table is descriptive.
- Intervals are 95% percentile intervals; no p-values (decision 10).

## 12. Post-tag deviations (all decided before any result was computed)

1. By hospital system: the bootstrap resamples the system's hospitals; intervals only for systems with 5 or more hospitals in the pairs.
2. Groups with fewer than 50 scored pairs are flagged; n is shown next to every share.
3. File-age gap of a cell with rates from several price files: the mean gap across those files, for every pair rule.
4. Exploratory primary model with ownership nonprofit vs. for-profit (labeled above, never in the headline).
