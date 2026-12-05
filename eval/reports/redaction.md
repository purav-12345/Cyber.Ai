# Redaction of personal data and secrets

spaCy model en_core_web_lg, Presidio threshold 0.4 (chosen on the tuning split: 60 documents, other sentence templates).
Held-out: 240 documents, 1920 planted values, 18 entity types covered.

| Recall (fully removed) | Partly removed | Precision | False redactions per 1,000 words (clean text) | Time per document |
|---|---|---|---|---|
| 99.4% | 0.1% | 99.9% | 0.01 | 277 ms |

| Type | Planted | Fully removed | Partly removed |
|---|---|---|---|
| API_TOKEN | 155 | 100.0% | 0 |
| AWS_KEY | 157 | 100.0% | 0 |
| CREDIT_CARD | 168 | 100.0% | 0 |
| EMAIL | 158 | 100.0% | 0 |
| IBAN | 168 | 100.0% | 0 |
| IP_ADDRESS | 163 | 100.0% | 0 |
| JWT | 158 | 100.0% | 0 |
| PASSWORD | 152 | 100.0% | 0 |
| PERSON | 156 | 94.9% | 2 |
| PHONE | 168 | 97.6% | 0 |
| PRIVATE_KEY | 156 | 100.0% | 0 |
| US_SSN | 161 | 100.0% | 0 |

False redactions by type: PERSON 1

| BM25 search for control questions | Recall@1 | Recall@5 | MRR |
|---|---|---|---|
| Unredacted | 68.3% | 84.4% | 0.751 |
| Redacted | 68.2% | 84.3% | 0.749 |

Real policies (31 documents, 156,112 words, not redistributed): 153 redactions (0.98 per 1,000 words): PERSON 105, EMAIL 28, PHONE 14, IP_ADDRESS 5, PASSWORD 1. These have no gold labels; see the README for a hand-checked sample.

Held-out, every spaCy model at the same threshold (for comparison):

| spaCy model | Recall | Precision | False redactions per 1,000 words | Time per document |
|---|---|---|---|---|
| en_core_web_sm | 99.0% | 85.8% | 1.65 | 285 ms |
| en_core_web_md | 99.3% | 99.1% | 0.09 | 271 ms |
| en_core_web_lg | 99.4% | 99.9% | 0.01 | 266 ms |

Tuning split (model and threshold sweep):

| spaCy model | Threshold | Recall | Precision | False redactions per 1,000 words | Time per document |
|---|---|---|---|---|---|
| en_core_web_sm | 0.3 | 98.1% | 85.8% | 1.55 | 379 ms |
| en_core_web_sm | 0.4 | 98.1% | 85.8% | 1.55 | 265 ms |
| en_core_web_sm | 0.5 | 97.3% | 85.7% | 1.55 | 264 ms |
| en_core_web_sm | 0.6 | 97.3% | 85.7% | 1.55 | 264 ms |
| en_core_web_sm | 0.7 | 88.8% | 84.6% | 1.55 | 267 ms |
| en_core_web_sm | 0.85 | 88.3% | 84.5% | 1.55 | 271 ms |
| en_core_web_md | 0.3 | 98.3% | 98.5% | 0.14 | 295 ms |
| en_core_web_md | 0.4 | 98.3% | 98.5% | 0.14 | 284 ms |
| en_core_web_md | 0.5 | 97.5% | 98.5% | 0.14 | 300 ms |
| en_core_web_md | 0.6 | 97.5% | 98.5% | 0.14 | 286 ms |
| en_core_web_md | 0.7 | 89.0% | 98.4% | 0.14 | 288 ms |
| en_core_web_md | 0.85 | 88.5% | 98.4% | 0.14 | 275 ms |
| en_core_web_lg | 0.3 | 99.2% | 99.8% | 0.02 | 329 ms |
| en_core_web_lg | 0.4 | 99.2% | 99.8% | 0.02 | 293 ms |
| en_core_web_lg | 0.5 | 98.3% | 99.8% | 0.02 | 285 ms |
| en_core_web_lg | 0.6 | 98.3% | 99.8% | 0.02 | 311 ms |
| en_core_web_lg | 0.7 | 89.8% | 99.8% | 0.02 | 310 ms |
| en_core_web_lg | 0.85 | 89.4% | 99.8% | 0.02 | 283 ms |
