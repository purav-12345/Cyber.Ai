# Evaluation report (ci split, commit d8467fe)

Dataset: 60 synthetic documents, 864 labelled answers, 0 real documents.

| System | Gap F1 (micro) | Gap precision | Gap recall | Follow-up F1 | Follow-up accuracy | Label κ | Recall@5 | MRR | Real: seeded-gap recall | Real: false-gap rate |
|---|---|---|---|---|---|---|---|---|---|---|
| hybrid-rerank | – | – | – | – | – | – | 0.925 | 0.892 | – | – |
| prefill-hybrid-rules | – | – | – | – | – | – | – | – | – | – |

**Retrieval: which chunk answers a control's question?**

| System | Recall@1 | Recall@5 | MRR | nDCG@5 | ms/query | Mean chunk chars | Real docs: section hit@5 | Real docs: section MRR | Real docs: ms/query |
|---|---|---|---|---|---|---|---|---|---|
| hybrid-rerank | 0.867 | 0.925 | 0.892 | 0.900 | 56.8 | 102 | – | – | – |
