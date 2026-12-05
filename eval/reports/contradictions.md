# Policy-practice contradiction detection

## Setting: gold

Test: 1440 policy/answer pairs, 601 planted contradictions; 999 with policy text found. Tuning: 360 pairs (161 contradictions). 504 ms per pair (all models).

| System | Threshold | Precision | Recall | F1 | Shortfall recall | Flags / 100 answers |
|---|---|---|---|---|---|---|
| labels | - | 0.833 | 0.549 | 0.662 | 0.633 | 27.5 |
| nli-xsmall | 0.05 | 0.717 | 0.730 | 0.724 | 0.808 | 42.5 |
| either-xsmall | 0.90 | 0.779 | 0.762 | 0.770 | 0.819 | 40.8 |
| both-xsmall | 0.05 | 0.862 | 0.428 | 0.572 | 0.544 | 20.7 |
| nli-small | 0.05 | 0.728 | 0.767 | 0.747 | 0.840 | 44.0 |
| either-small | 0.05 | 0.722 | 0.865 | 0.787 | 0.897 | 50.0 |
| both-small | 0.15 | 0.882 | 0.436 | 0.584 | 0.562 | 20.6 |

## Setting: e2e

Test: 1440 policy/answer pairs, 601 planted contradictions; 239 with policy text found. Tuning: 360 pairs (161 contradictions). 129 ms per pair (all models).

| System | Threshold | Precision | Recall | F1 | Shortfall recall | Flags / 100 answers |
|---|---|---|---|---|---|---|
| labels | - | 0.891 | 0.150 | 0.256 | 0.189 | 7.0 |
| nli-xsmall | 0.05 | 0.657 | 0.153 | 0.248 | 0.206 | 9.7 |
| either-xsmall | 0.95 | 0.833 | 0.191 | 0.311 | 0.241 | 9.6 |
| both-xsmall | 0.05 | 0.880 | 0.110 | 0.195 | 0.152 | 5.2 |
| nli-small | 0.15 | 0.755 | 0.175 | 0.284 | 0.238 | 9.7 |
| either-small | 0.30 | 0.763 | 0.198 | 0.314 | 0.255 | 10.8 |
| both-small | 0.15 | 0.916 | 0.126 | 0.222 | 0.172 | 5.8 |

## Setting: e2e-hybrid

Test: 1440 policy/answer pairs, 601 planted contradictions; 352 with policy text found. Tuning: 360 pairs (161 contradictions). 1654 ms per pair (all models).

| System | Threshold | Precision | Recall | F1 | Shortfall recall | Flags / 100 answers |
|---|---|---|---|---|---|---|
| labels | - | 0.867 | 0.216 | 0.346 | 0.261 | 10.4 |
| nli-xsmall | 0.05 | 0.676 | 0.240 | 0.354 | 0.312 | 14.8 |
| either-xsmall | 0.75 | 0.811 | 0.278 | 0.414 | 0.335 | 14.3 |
| both-xsmall | 0.05 | 0.870 | 0.166 | 0.279 | 0.221 | 8.0 |
| nli-small | 0.15 | 0.763 | 0.263 | 0.391 | 0.347 | 14.4 |
| either-small | 0.95 | 0.818 | 0.291 | 0.429 | 0.361 | 14.9 |
| both-small | 0.15 | 0.902 | 0.183 | 0.304 | 0.241 | 8.5 |
