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
| upload document 1 | 10.8 s | 11.93 s | 9.93 s | 10.86 s |
| upload document 2 | 0.76 s | 1.78 s | 0.7 s | 1.62 s |
| upload document 3 | 0.46 s | 1.32 s | 0.37 s | 0.93 s |
| coverage heat map | 15.14 s | 20.95 s | 15.51 s | 21.16 s |
| draft answers (prefill) | 208.33 s | 231.94 s | 222.5 s | 246.89 s |
| coverage heat map again | 11.18 s | 14.81 s | 10.6 s | 10.93 s |
| upload one more document | 0.73 s | 1.81 s | 0.75 s | 1.7 s |
| coverage after the new document | 16.88 s | 22.09 s | 14.65 s | 16.82 s |
| draft answers again | 222.86 s | 247.4 s | 75.66 s | 82.5 s |
| **total** | 487.1 s | 554.0 s | 350.7 s | 393.4 s |

Cache hit rates with caches on: {'passage': 0.32, 'query': 0.5, 'rerank': 0.383, 'grade': 0.364}.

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
