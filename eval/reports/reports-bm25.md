# Generated reports

40 held-out synthetic organisations, search mode `bm25`. Time is build (scores, loss simulation, plan, evidence search) plus rendering, as in `GET /reports/download/{fmt}`.

| Format | Median time | p95 time | Sections | Median size |
|---|---|---|---|---|
| pdf | 1.32 s | 1.76 s | 4.0 | 17 KB |
| docx | 1.13 s | 1.72 s | 4.0 | 81 KB |
| xlsx | 0.98 s | 1.62 s | 3.0 | 14 KB |

Charts per report: 1 (domain radar). PDF pages (median): 8. Files that re-open with their own library: 100%. Building the report content takes 1.02 s (median) of the total.

Evidence: 1059 controls answered yes or partial; 99.7% have a citation, and for 75.8% a cited passage overlaps the passage written for that control.
