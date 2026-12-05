# Parsing across file types and chat latency

## Parsing (20 held-out synthetic policies per format)

| Format | Parsed | Word recall (mean) | Word recall (worst) | Median time |
|---|---|---|---|---|
| .txt | 100.0% | 100.0% | 100.0% | 0.00 s |
| .md | 100.0% | 100.0% | 100.0% | 0.00 s |
| .pdf | 100.0% | 99.3% | 92.5% | 0.01 s |
| .docx | 100.0% | 100.0% | 100.0% | 0.08 s |
| .xlsx | 100.0% | 100.0% | 100.0% | 0.00 s |
| .csv | 100.0% | 100.0% | 100.0% | 0.00 s |
| scanned .pdf | 100.0% | 98.3% | 87.3% | 5.09 s |
| degraded scan .pdf | 100.0% | 83.9% | 80.5% | 5.74 s |
| .png | 100.0% | 99.7% | 99.0% | 1.11 s |

Real policy PDFs: 22 files, 100.0% parsed, median 23,204 characters, median 0.43 s (slowest 5.9 s); parsers used: {'pypdf': 21, 'pypdf+tesseract': 1}.

## Chat

| Answer | Questions | Time to first token (median) | p95 | Total time (median) | p95 |
|---|---|---|---|---|---|
| extractive (extractive 30) | 30 | 24 ms | 37 ms | 24 ms | 37 ms |
| local LLM, streamed (llm 30) | 30 | 9266 ms | 12640 ms | 12600 ms | 18239 ms |
