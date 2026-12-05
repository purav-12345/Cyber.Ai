# Evaluation report (full split, commit 24645eb)

Dataset: 300 synthetic documents, 864 labelled answers, 31 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| bm25 | – | – | – | – | – | – | – | – | – | – |
| dense | – | – | – | – | – | – | – | – | – | – |
| hybrid | – | – | – | – | – | – | – | – | – | – |
| hybrid-rerank | – | – | – | – | – | – | – | – | – | – |

**Retrieval: which chunk answers a control's question?**

| System | Recall@1 | Recall@5 | MRR | nDCG@5 | ms/query | Mean chunk chars | Real docs: section hit@5 | Real docs: section MRR | Real docs: ms/query |
|---|---|---|---|---|---|---|---|---|---|
| bm25 | – | – | – | – | 0.0 | – | 0.497 | 0.337 | 1 |
| dense | – | – | – | – | 0.0 | – | 0.479 | 0.293 | 1982 |
| hybrid | – | – | – | – | 0.0 | – | 0.521 | 0.363 | 1920 |
| hybrid-rerank | – | – | – | – | 0.0 | – | 0.538 | 0.407 | 2321 |
