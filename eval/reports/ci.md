# Evaluation report (ci split, commit 4c4852b)

Dataset: 60 synthetic documents, 864 labelled answers, 0 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| current | 0.565 | 0.416 | 0.880 | 0.189 | 0.403 | 0.104 | 0.000 | 0.000 | – | – |

**current: follow-up accuracy by answer type**

| Answer type | Accuracy |
|---|---|
| affirmative | 1.00 |
| bare_no | 0.62 |
| bare_yes | 1.00 |
| double_negative | 1.00 |
| informal | 0.00 |
| negation_sentence | 0.00 |
| partial_scope | 0.00 |
| planned | 0.00 |
| unknown | 0.00 |
