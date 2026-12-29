# Blue Shield of California: causes of disagreement (Step 5, rule-based)

## Rules v1 (as written before running)

Everything below is rules v1, run unchanged as fixed in docs/decision_log.md before any cause was counted. Its limits, seen after running (2026-12-29):

- **Plan or network** fires on 110 of 142 mismatched pairs because the hospital row is labeled "PPO/EPO". That contradicts the primary match, which already counts PPO/EPO rows as the 1344 PPO network (Blue Shield's EPO uses its Full PPO Network, PLAN.md section 4). So this flag does not show a plan difference; it shows a label the match accepted.

- **Timing, file-date test** fires on 142 of 142 pairs: most hospital files are more than 6 months from the insurer file, so the test does not separate pairs.

- **Timing, annual-increase test** fires on 0 of 142 pairs.

- So timing is **not supported yet** as a cause: the only test that fires fires on everything. "True conflict" is 0 by construction, because every pair carries the file-date flag. A timing test that re-pairs hospital rates with earlier insurer files is designed in docs/decision_log.md.

Rules fixed in docs/decision_log.md (2026-12-29) before any cause was counted. A cause is a possible benign explanation found in the fields of the two files, not a finding that either side is wrong. "True conflict" means none of the rules applies: same rate type, PPO product, hospital file within 6 months of the insurer file, no flag; the two disclosures still differ. The LLM step and the hand-labeled test set (guide Step 5, items 2–4) come later.

Scope: 142 mismatched pairs (different or very different) of the 254 primary pairs; 3 rate-type mismatch cells (routed directly); 616 insurer-only cells for the zombie test.

## All mismatched pairs (n = 142)

| cause | pairs (first cause) | share | pairs with this flag (any order) |
|---|---|---|---|
| rate type | 11 | 7.7% | 11 |
| professional vs. facility | 10 | 7.0% | 10 |
| plan or network | 99 | 69.7% | 110 |
| timing | 22 | 15.5% | 142 |
| units or bundling | 0 | 0.0% | 0 |
| hospital data issue | 0 | 0.0% | 0 |
| true conflict | 0 | 0.0% |  |
| unknown | 0 | 0.0% |  |

## Providence (n = 86)

| cause | pairs (first cause) | share | pairs with this flag (any order) |
|---|---|---|---|
| rate type | 10 | 11.6% | 10 |
| professional vs. facility | 0 | 0.0% | 0 |
| plan or network | 60 | 69.8% | 70 |
| timing | 16 | 18.6% | 86 |
| units or bundling | 0 | 0.0% | 0 |
| hospital data issue | 0 | 0.0% | 0 |
| true conflict | 0 | 0.0% |  |
| unknown | 0 | 0.0% |  |

## Emanate Health (n = 22)

| cause | pairs (first cause) | share | pairs with this flag (any order) |
|---|---|---|---|
| rate type | 0 | 0.0% | 0 |
| professional vs. facility | 0 | 0.0% | 0 |
| plan or network | 22 | 100.0% | 22 |
| timing | 0 | 0.0% | 22 |
| units or bundling | 0 | 0.0% | 0 |
| hospital data issue | 0 | 0.0% | 0 |
| true conflict | 0 | 0.0% |  |
| unknown | 0 | 0.0% |  |

## Timing, its two tests separately

| group | n | hospital file > 6 months from insurer file | system escalator pattern | both |
|---|---|---|---|---|
| All mismatched pairs | 142 | 142 | 0 | 0 |
| Providence | 86 | 86 | 0 | 0 |
| Emanate Health | 22 | 22 | 0 | 0 |

Systems with 5 or more scored pairs (all pairs, not only mismatches):

| system | scored pairs | median H/I | share within ±2% of it | escalator pattern |
|---|---|---|---|---|
| AHMC HEALTHCARE INC | 32 | 1.014 | 65.6% | no |
| AHMC SETON MEDICAL CENTER | 6 | 0.916 | 100.0% | yes |
| CommonSpirit Health | 6 | 0.765 | 0.0% | no |
| Eisenhower Health | 6 | 0.974 | 100.0% | yes |
| Emanate Health | 22 | 79.429 | 9.1% | no |
| Hoag Memorial Hospital Presbyterian | 5 | 0.971 | 60.0% | yes |
| MemorialCare Health System | 33 | 0.961 | 72.7% | yes |
| Pomona Valley Hospital Medical Center | 7 | 0.966 | 100.0% | yes |
| Prospect Medical Holdings | 8 | 0.013 | 25.0% | no |
| Providence | 90 | 0.813 | 23.3% | no |
| Stanford Health Care | 9 | 0.962 | 100.0% | yes |
| University of California Health | 6 | 10.559 | 0.0% | no |
| WATSONVILLE COMMUNITY HOSPITAL | 5 | 1.000 | 80.0% | no |
| WHITTIER HOSPITAL MEDICAL CENTER | 9 | 1.015 | 100.0% | no |

The file-date test fires for most pairs because about 70% of hospital files in the primary match are more than 6 months from the insurer's TOC date (PLAN.md section 12: 30% within 6 months). It marks timing as possible, not shown; the escalator pattern is the stronger test.

## By category

| category | plan or network | professional vs. facility | rate type | timing |
|---|---|---|---|---|
| different | 66 | 6 | 11 | 22 |
| very different | 33 | 4 | 0 | 0 |

## Zombie test (insurer-only cells)

75 of 616 insurer-only cells are at hospitals whose files list no row for that code for any payer (possible zombie rate: the insurer lists a service the hospital may not provide). The other 541 have hospital rows for the code, but none that is a comparable Blue Shield PPO/EPO dollar rate.

## Thresholds used (from the decision log)

- Timing: hospital file more than 6 months from 2026-12-01, or the system escalator pattern (system with 5+ pairs, 60%+ within ±2% of the system's median H/I, median in 0.80–0.98 or 1.02–1.25).
- Units or bundling: H/I or I/H within 3% of a whole number from 2 to 10.
- Hospital data issue: the hospital pipeline's outlier, under-$1 or duplicate flags.
