# Tracing: stage latency, errors and cost per assessment

5 held-out organisations, each: upload, coverage, pre-fill, 10 graded answers, 2 chat questions, PDF report. 85 requests.

Server error rate 0.00%; client errors 0.00%.

## Per stage (from the spans' metrics)

| Stage | Calls | p50 | p95 | Errors |
|---|---|---|---|---|
| prefill | 5 | 38462 ms | 45836 ms | 0 |
| llm.grade | 70 | 3188 ms | 8469 ms | 0 |
| grade | 362 | 68 ms | 4412 ms | 0 |
| coverage | 5 | 3814 ms | 4132 ms | 0 |
| llm.chat | 10 | 2604 ms | 3238 ms | 0 |
| embed.passages | 10 | 295 ms | 464 ms | 0 |
| retrieval.search | 300 | 125 ms | 156 ms | 0 |
| rerank | 300 | 113 ms | 142 ms | 0 |
| injection.scan | 397 | 67 ms | 132 ms | 0 |
| redact | 120 | 11 ms | 25 ms | 0 |
| retrieval.dense | 300 | 10 ms | 18 ms | 0 |
| embed.query | 300 | 10 ms | 18 ms | 0 |
| retrieval.bm25 | 300 | 0 ms | 0 ms | 0 |
| parse | 5 | 0 ms | 0 ms | 0 |

## Per request route

| Route | Requests | p50 | p95 |
|---|---|---|---|
| /prefill | 5 | 38,478 ms | 45,845 ms |
| /answer | 50 | 104 ms | 5,706 ms |
| /coverage | 5 | 3,827 ms | 4,150 ms |
| /chat/sessions/{id}/messages | 10 | 2,978 ms | 3,625 ms |
| /reports/download/{fmt} | 5 | 1,880 ms | 2,098 ms |
| /upload | 5 | 689 ms | 754 ms |
| /chat/sessions | 5 | 12 ms | 14 ms |

## Per assessment (mean)

- Wall time 74.9 s; CPU 234.4 s (all threads of the API process).
- 514 spans; 16.0 local model calls, 10060 prompt and 422 completion tokens, at most 236.9 CPU s in the model (wall time x GRADER_THREADS, an upper bound: llama.cpp's threads are not busy all the time).
- At $0.05/vCPU-hour: $0.0033 per assessment (at most $0.0033 of it in the model).

## Export to a collector and to Langfuse

- Langfuse (`/api/public/otel/v1/traces`): 5 requests, 16 spans (POST /answer, POST /upload, embed.passages, embed.query, grade, injection.scan, llm.grade, parse, redact, rerank, retrieval.bm25, retrieval.dense, retrieval.search); Basic auth header: yes.
- OTLP collector (`/v1/traces`): 5 requests, 16 spans (POST /answer, POST /upload, embed.passages, embed.query, grade, injection.scan, llm.grade, parse, redact, rerank, retrieval.bm25, retrieval.dense, retrieval.search); Basic auth header: no.
- Text planted in the uploaded document and the answer appears in an exported span: no.

## Overhead of tracing

One traced stage costs 15 µs of CPU with tracing off (metrics only) and 62 µs with tracing on: 0.02 s for the 514 spans of an assessment (0.010% of its CPU).

End to end, CPU per assessment was 240.7 s with tracing off and 234.4 s on (-2.6%); the arms ran one after the other, so this difference also contains run order and is not the cost of tracing.
