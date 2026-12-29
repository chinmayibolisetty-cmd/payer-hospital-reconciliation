# Step 5 causes on the test half: rules v1 vs. frozen rules v2 (aggregates only)

Exploratory, not pre-registered. Rules v2 frozen at commit 1b7ace5 before this scoring; definitions in docs/decision_log.md (2026-12-29). Test half: 71 mismatched Blue Shield pairs, hand-labeled by one labeler; 1 labeled unsure are left out, leaving 70. A cause is a possible benign explanation, not a finding that either side is wrong. Rules v1's vocabulary has no counterpart for most labels, so its low score is by construction.

## Rules v1 (as written before running)

Accuracy: 0.0% (0 of 70); macro F1 over labeled causes: 0.00.

| cause | labeled | predicted | precision | recall | F1 |
|---|---|---|---|---|---|
| drg_single_rate | 13 | 0 | – | 0.00 | – |
| hospital_not_price | 4 | 0 | – | 0.00 | – |
| insurer_not_price | 15 | 0 | – | 0.00 | – |
| plan_network | 0 | 48 | 0.00 | – | – |
| uniform_gap | 38 | 0 | – | 0.00 | – |
| v1: professional vs. facility | 0 | 5 | 0.00 | – | – |
| v1: rate type | 0 | 8 | 0.00 | – | – |
| v1: timing | 0 | 9 | 0.00 | – | – |

Confusion (rows: label, columns: rules):

| true_cause | plan_network | v1: professional vs. facility | v1: rate type | v1: timing |
|---|---|---|---|---|
| drg_single_rate | 3 | 0 | 8 | 2 |
| hospital_not_price | 4 | 0 | 0 | 0 |
| insurer_not_price | 13 | 2 | 0 | 0 |
| uniform_gap | 28 | 3 | 0 | 7 |

## Rules v2 (frozen)

Accuracy: 97.1% (68 of 70); macro F1 over labeled causes: 0.98.

| cause | labeled | predicted | precision | recall | F1 |
|---|---|---|---|---|---|
| drg_single_rate | 13 | 13 | 1.00 | 1.00 | 1.00 |
| hospital_not_price | 4 | 4 | 1.00 | 1.00 | 1.00 |
| insurer_not_price | 15 | 13 | 1.00 | 0.87 | 0.93 |
| no rule | 0 | 2 | 0.00 | – | – |
| uniform_gap | 38 | 38 | 1.00 | 1.00 | 1.00 |

Confusion (rows: label, columns: rules):

| true_cause | drg_single_rate | hospital_not_price | insurer_not_price | no rule | uniform_gap |
|---|---|---|---|---|---|
| drg_single_rate | 13 | 0 | 0 | 0 | 0 |
| hospital_not_price | 0 | 4 | 0 | 0 | 0 |
| insurer_not_price | 0 | 0 | 13 | 2 | 0 |
| uniform_gap | 0 | 0 | 0 | 0 | 38 |
