# Step 5 causes on the test half: frozen rules v2, and what rules v1 did (aggregates only)

Exploratory, not pre-registered. Rules v2 frozen at commit 1b7ace5 before this scoring; definitions in docs/decision_log.md (2026-12-29). Test half: 71 mismatched Blue Shield pairs, hand-labeled by one labeler; pairs labeled unsure (1) are left out, leaving 70. A cause is a possible benign explanation, not a finding that either side is wrong. 

## Limitations

- **Single labeler.** One person labeled every pair, after seeing how rules v2 behaved on the dev half, and the uniform_gap label and rule describe nearly the same pattern. The agreement below shows that rules v2 reproduce that person's judgement consistently, not that they are independently correct. A second, blind labeler is labeling 20 test pairs with a codebook that does not mention the rules; agreement between labelers (Cohen's kappa) is pending.
- **Known limit of rules v2.** insurer_not_price needs one amount repeated on 5 or more codes at one NPI; an amount repeated on fewer codes is missed (the 2 test misses and the 1 dev miss are of this kind).
- **Out-of-sample test pre-registered.** Frozen rules v2 will be applied unchanged to other insurers' mismatches, with a fresh blind-labeled sample per insurer (docs/decision_log.md, 2026-12-29).

## Rules v2 (frozen)

Agreement with the labels: 97.1% (68 of 70); macro F1 over labeled causes: 0.98.

| cause | labeled | predicted | precision | recall | F1 |
|---|---|---|---|---|---|
| drg_single_rate | 13 | 13 | 1.00 | 1.00 | 1.00 |
| hospital_not_price | 4 | 4 | 1.00 | 1.00 | 1.00 |
| insurer_not_price | 15 | 13 | 1.00 | 0.87 | 0.93 |
| no rule | 0 | 2 | 0.00 | – | – |
| uniform_gap | 38 | 38 | 1.00 | 1.00 | 1.00 |

Confusion (rows: label, columns: rules v2):

| true_cause | drg_single_rate | hospital_not_price | insurer_not_price | no rule | uniform_gap |
|---|---|---|---|---|---|
| drg_single_rate | 13 | 0 | 0 | 0 | 0 |
| hospital_not_price | 0 | 4 | 0 | 0 | 0 |
| insurer_not_price | 0 | 0 | 13 | 2 | 0 |
| uniform_gap | 0 | 0 | 0 | 0 | 38 |

## Rules v1: pre-written causes that didn't fit the data

Rules v1 were causes written before any rate was compared (rate type, professional vs. facility, plan or network, timing, units or bundling, hospital data issue). They were pre-written causes that didn't fit the data: the patterns found in the labeled pairs are not among them, and the two v1 tests that fired most (a PPO/EPO plan label the primary match already accepts, and a file-date gap present for nearly every pair) did not separate pairs. The table below only shows where v1 put the labeled pairs; it is not a performance comparison with rules v2.

Where v1 put the labeled pairs (rows: label, columns: v1 cause):

| true_cause | plan or network | professional vs. facility | rate type | timing |
|---|---|---|---|---|
| drg_single_rate | 3 | 0 | 8 | 2 |
| hospital_not_price | 4 | 0 | 0 | 0 |
| insurer_not_price | 13 | 2 | 0 | 0 |
| uniform_gap | 28 | 3 | 0 | 7 |
