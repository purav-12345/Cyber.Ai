# Evaluation report (holdout split, commit 07faa01)

Dataset: 240 synthetic documents, 864 labelled answers, 0 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| current | – | – | – | – | – | – | 0.000 | 0.000 | – | – |
| bm25 | – | – | – | – | – | – | 0.850 | 0.752 | – | – |
| dense | – | – | – | – | – | – | 0.893 | 0.797 | – | – |
| hybrid | – | – | – | – | – | – | 0.892 | 0.799 | – | – |
| hybrid-rerank | – | – | – | – | – | – | 0.916 | 0.841 | – | – |

**Retrieval: which chunk answers a control's question?**

| System | Recall@1 | Recall@5 | MRR | nDCG@5 | ms/query | Mean chunk chars |
|---|---|---|---|---|---|---|
| current | 0.000 | 0.000 | 0.000 | 0.000 | 0.0 | – |
| bm25 | 0.683 | 0.850 | 0.752 | 0.777 | 0.1 | 101 |
| dense | 0.727 | 0.893 | 0.797 | 0.821 | 20.3 | 101 |
| hybrid | 0.731 | 0.892 | 0.799 | 0.822 | 15.8 | 101 |
| hybrid-rerank | 0.787 | 0.916 | 0.841 | 0.860 | 132.3 | 101 |
