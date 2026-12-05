# Vendor assessments

## Importing a vendor's completed questionnaire

390 framework requirement titles used as questionnaire items; 248 are covered by a library control. The importer uses the document-search mode: the reranker when dense models are enabled (the default), BM25 otherwise.

### bm25 (0.1 ms per item)

| Minimum match score | Correct control (covered items) | Covered items left unmatched | Uncovered items matched anyway | Precision of matches |
|---|---|---|---|---|
| 0.0 | 39.1% | 6.0% | 81.7% | 27.8% |
| 2.5 | 39.1% | 6.9% | 81.7% | 28.0% |
| 5.0 (deployed) | 28.2% | 48.0% | 37.3% | 38.5% |
| 7.5 | 20.6% | 72.2% | 16.9% | 54.8% |
| 10.0 | 9.7% | 88.3% | 5.6% | 64.9% |

By framework (deployed threshold): cis_v8 33.3% of 93, iso_27001_2022 25.4% of 67, nist_csf_2_0 31.0% of 58, soc2 13.3% of 30.

### hybrid (42.0 ms per item)

| Minimum match score | Correct control (covered items) | Covered items left unmatched | Uncovered items matched anyway | Precision of matches |
|---|---|---|---|---|
| 0.0 | 49.6% | 0.0% | 100.0% | 31.5% |
| 0.01 | 49.6% | 0.0% | 100.0% | 31.5% |
| 0.02 (deployed) | 46.8% | 7.3% | 81.0% | 33.6% |
| 0.03 | 0.0% | 100.0% | 0.0% | n/a |

By framework (deployed threshold): cis_v8 54.8% of 93, iso_27001_2022 44.8% of 67, nist_csf_2_0 39.7% of 58, soc2 40.0% of 30.

### hybrid_rerank (439.8 ms per item)

| Minimum match score | Correct control (covered items) | Covered items left unmatched | Uncovered items matched anyway | Precision of matches |
|---|---|---|---|---|
| -100.0 | 53.6% | 0.0% | 100.0% | 34.1% |
| -8.0 | 45.2% | 32.7% | 37.3% | 50.9% |
| -6.0 (deployed) | 38.7% | 47.2% | 21.8% | 59.3% |
| -4.0 | 32.7% | 58.5% | 9.2% | 69.8% |
| -2.0 | 24.2% | 72.6% | 3.5% | 82.2% |

By framework (deployed threshold): cis_v8 44.1% of 93, iso_27001_2022 43.3% of 67, nist_csf_2_0 34.5% of 58, soc2 20.0% of 30.

## Graded automatically

Rules grader, review threshold 0.7.

| Answers | n | Graded automatically | Accuracy of automatic grades | Accuracy of the rest |
|---|---|---|---|---|
| template | 864 | 94.4% | 100.0% | 100.0% |
| handwritten_heldout | 118 | 47.5% | 87.5% | 69.4% |

## Lite (12) vs full (48) questionnaire

On 240 held-out synthetic organisations: Spearman 0.921, mean absolute score difference 0.071, same risk rating 86.4% (over all three criticality levels).
