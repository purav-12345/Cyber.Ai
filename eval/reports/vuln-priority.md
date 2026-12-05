# CVE prioritisation backtest

28,686 CVEs published in 2023 with a CVSS v3 score, ranked with what was known on 2024-01-01 (EPSS model_version:v2023.03.01,score_date:2024-01-01T00:00:00+0000). 39 of them were added to CISA KEV after that date (catalog 2026.12.04); 129 already in KEV were excluded. 1 had no EPSS score on the cut-off date (scored 0).

| Ranking | Later-KEV found in top 1% | top 5% | top 10% (95% CI) | Precision @10% | Average precision |
|---|---|---|---|---|---|
| random | 1.7% | 5.9% | 10.5% (4%-24%) | 0.14% | 0.002 |
| cvss | 3.6% | 10.8% | 21.5% (11%-36%) | 0.29% | 0.003 |
| critical-first | 15.4% | 25.6% | 31.8% (19%-46%) | 0.43% | 0.012 |
| epss | 23.1% | 41.0% | 51.3% (36%-66%) | 0.70% | 0.018 |
| cyberai | 23.1% | 41.0% | 51.3% (36%-66%) | 0.70% | 0.018 |

16.0% of the population is CVSS 9.0 or higher. Ties (common in CVSS) are broken at random; figures are means over 20 tie-break seeds, intervals are Wilson 95% intervals on the number found. CVSS scores are NVD's current ones, which may include rescoring after the cut-off; that can only favour the CVSS ranking.
