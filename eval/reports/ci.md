# Evaluation report (ci split, commit 7120f6d)

Dataset: 60 synthetic documents, 864 labelled answers, 0 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| current | 0.565 | 0.416 | 0.880 | 0.189 | 0.403 | 0.104 | 0.000 | 0.000 | – | – |
| bm25 | – | – | – | – | – | – | 0.869 | 0.769 | – | – |
| grader-rules | – | – | – | 0.997 | 0.997 | 0.984 | – | – | – | – |
| prefill-bm25-rules | – | – | – | – | – | – | – | – | – | – |
| coverage-keyword | 0.675 | 0.580 | 0.806 | – | – | – | – | – | – | – |

**Retrieval: which chunk answers a control's question?**

| System | Recall@1 | Recall@5 | MRR | nDCG@5 | ms/query | Mean chunk chars | Real docs: section hit@5 | Real docs: section MRR | Real docs: ms/query |
|---|---|---|---|---|---|---|---|---|---|
| current | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 | – | – | – | – |
| bm25 | 0.698 | 0.869 | 0.769 | 0.794 | 0.4 | 102 | – | – | – |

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

**grader-rules: follow-up accuracy by answer type**

| Answer type | Accuracy |
|---|---|
| affirmative | 0.98 |
| bare_no | 1.00 |
| bare_yes | 1.00 |
| double_negative | 0.99 |
| informal | 1.00 |
| negation_sentence | 1.00 |
| partial_scope | 1.00 |
| planned | 1.00 |
| unknown | 1.00 |
