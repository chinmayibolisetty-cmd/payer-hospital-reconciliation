# Step 5 rules v2 on the dev half (aggregates only; exploratory, not pre-registered)

Rules and order in docs/decision_log.md (2026-12-29), written before running. Scored against the hand labels of the 71 dev pairs; pairs labeled unsure are left out of the agreement. The test half has not been run. A cause is a possible benign explanation, not a finding that either side is wrong.

## How often each rule fires (dev, 71 pairs; a pair can carry several)

| rule | fires on dev pairs |
|---|---|
| insurer_not_price | 13 |
| hospital_not_price | 4 |
| drg_single_rate | 8 |
| uniform_gap | 37 |
| plan_network | 0 |

## First cause vs. your label

| true_cause | pairs | matched | share |
|---|---|---|---|
| drg_single_rate | 4 | 4 | 100.0% |
| hospital_not_price | 4 | 4 | 100.0% |
| insurer_not_price | 14 | 13 | 92.9% |
| uniform_gap | 45 | 36 | 80.0% |
| all labeled | 67 | 57 | 85.1% |

## Confusion (rows: your label, columns: rules v2)

| true_cause | drg_single_rate | hospital_not_price | insurer_not_price | no rule | uniform_gap |
|---|---|---|---|---|---|
| drg_single_rate | 4 | 0 | 0 | 0 | 0 |
| hospital_not_price | 0 | 4 | 0 | 0 | 0 |
| insurer_not_price | 0 | 0 | 13 | 1 | 0 |
| uniform_gap | 0 | 0 | 0 | 9 | 36 |
| unsure | 3 | 0 | 0 | 0 | 1 |
