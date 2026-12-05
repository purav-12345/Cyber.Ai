# Evaluation report (holdout split, commit 3e4a484)

Dataset: 240 synthetic documents, 864 labelled answers, 0 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| current | 0.619 | 0.480 | 0.872 | – | – | – | – | – | – | – |
| flag-everything | 0.634 | 0.464 | 1.000 | – | – | – | – | – | – | – |
| coverage-keyword | 0.718 | 0.650 | 0.802 | – | – | – | – | – | – | – |
| coverage-semantic | 0.681 | 0.718 | 0.648 | – | – | – | – | – | – | – |
| coverage-semantic-graded | 0.701 | 0.745 | 0.662 | – | – | – | – | – | – | – |
| coverage-hybrid | 0.750 | 0.715 | 0.787 | – | – | – | – | – | – | – |
