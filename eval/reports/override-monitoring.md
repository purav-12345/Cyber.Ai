# Reviewer-override monitoring (feature 29)

Replay of the 118 hand-written held-out answers: every grade reviewed by a reviewer who knows the true label. The override rate read from `/metrics` should equal the error rate measured directly.

| Arm | Model | Grades | Error rate (direct) | Override rate (/metrics) |
|---|---|---|---|---|
| rules grader | `injection_guard` | 5 | 100.0% | 100.0% |
| rules grader | `rules` | 113 | 23.0% | 23.0% |
| cascade (production) | `injection_guard` | 5 | 100.0% | 100.0% |
| cascade (production) | `qwen2.5-1.5b-instruct-q4_k_m.gguf` | 61 | 6.6% | 6.6% |
| cascade (production) | `rules` | 52 | 13.5% | 13.5% |

| Arm | Overall accuracy | Median `POST /review` | Median `POST /answer` |
|---|---|---|---|
| rules grader | 73.7% | 12.45 ms | 76.2 ms |
| cascade (production) | 86.4% | 12.5 ms | 2380.4 ms |
