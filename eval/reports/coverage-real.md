# Evaluation report (holdout split, commit 8d39a82)

Dataset: 240 synthetic documents, 864 labelled answers, 31 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| current | – | – | – | – | – | – | – | – | 0.818 | 0.803 |
| flag-everything | – | – | – | – | – | – | – | – | 1.000 | 1.000 |
| coverage-keyword | – | – | – | – | – | – | – | – | 0.280 | 0.136 |
| coverage-semantic | – | – | – | – | – | – | – | – | 0.136 | 0.076 |
| coverage-semantic-graded | – | – | – | – | – | – | – | – | 0.227 | 0.129 |
| coverage-hybrid | – | – | – | – | – | – | – | – | 0.227 | 0.114 |
