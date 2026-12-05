# Performance on CPU

4 CPUs (Intel(R) Xeon(R) Processor @ 2.10GHz), Python 3.11.18.

## Grading model quantisation (Qwen2.5-1.5B-Instruct)

| File | Size | Resident memory | Load | Tokens/s | Grading accuracy | Grade median | Grade p95 |
|---|---|---|---|---|---|---|---|
| qwen2.5-1.5b-instruct-q4_k_m.gguf | 1,066 MB | 1,796 MB | 3.43 s | 18.6 | 90.7% (118) | 2.7 s | 3.59 s |
| qwen2.5-1.5b-instruct-q5_k_m.gguf | 1,226 MB | 1,360 MB | 6.77 s | 15.8 | 93.2% (118) | 3.08 s | 3.94 s |
| qwen2.5-1.5b-instruct-q8_0.gguf | 1,807 MB | 1,941 MB | 9.85 s | 11.4 | 92.4% (118) | 3.41 s | 4.28 s |
| qwen2.5-1.5b-instruct-fp16.gguf | 3,395 MB | 2,879 MB | 15.17 s | 8.8 | 93.2% (118) | 4.42 s | 5.61 s |

## One assessment (4 held-out documents, 3,165 words)

| Step | Caches off: wall | CPU | Caches on: wall | CPU |
|---|---|---|---|---|
| upload document 1 | 8.32 s | 9.31 s | 9.05 s | 9.99 s |
| upload document 2 | 0.66 s | 1.6 s | 0.69 s | 1.59 s |
| upload document 3 | 0.54 s | 1.4 s | 0.35 s | 0.9 s |
| coverage heat map | 14.24 s | 19.6 s | 13.55 s | 18.71 s |
| draft answers (prefill) | 82.99 s | 249.28 s | 78.6 s | 236.13 s |
| coverage heat map again | 9.66 s | 12.8 s | 9.12 s | 9.47 s |
| upload one more document | 0.79 s | 1.91 s | 0.65 s | 1.49 s |
| coverage after the new document | 14.86 s | 19.58 s | 14.05 s | 15.71 s |
| draft answers again | 82.02 s | 272.22 s | 26.98 s | 89.39 s |
| **total** | 214.1 s | 587.7 s | 153.0 s | 383.4 s |

Cache hit rates with caches on: {'passage': 0.32, 'query': 0.5, 'rerank': 0.381, 'grade': 0.364}.

## Concurrent searches

| Clients | Requests/s | Median | p95 | Errors |
|---|---|---|---|---|
| 1 | 5.28 | 158 ms | 192 ms | 0 |
| 4 | 6.03 | 595 ms | 686 ms | 0 |
| 16 | 5.48 | 2837 ms | 2933 ms | 0 |

## Searches while scanned PDFs are parsed (4 clients)

| Parsing runs in | Quiet: median / p95 | While parsing: median / p95 | Requests/s while parsing | Scans parsed |
|---|---|---|---|---|
| the API process (thread) | 652 / 734 ms | 1064 / 1531 ms | 3.42 | 5 |
| a separate RQ worker | 619 / 792 ms | 1225 / 1636 ms | 3.1 | 2 |
