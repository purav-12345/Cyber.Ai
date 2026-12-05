# Knowledge graph: graph answers vs plain retrieval

64 questions about 32 controls; on average 62.2 ATT&CK techniques per answer. The graph resolved the intended control first in 100.0% of questions.

| System | Precision | Recall | F1 | ms / question |
|---|---|---|---|---|
| graph | 0.997 | 1.000 | 0.999 | 13.4 |
| retrieval-k10 | 0.416 | 0.142 | 0.174 | 9379.4 |
| retrieval-k-oracle | 0.303 | 0.303 | 0.303 | 26969.3 |

Graph: 1041 nodes, 6947 edges. 442 of 706 ATT&CK techniques (62.6%) have at least one mitigation implemented by a library control (74.3% of the 595 techniques ATT&CK gives any mitigation). ATT&CK data modified 2026-07-31T18:48:31.315Z.
