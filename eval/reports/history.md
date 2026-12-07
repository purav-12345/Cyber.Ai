# Trends and benchmarks

## Smallest change that is not measurement noise

240 held-out synthetic organisations, each assessed twice 100 times with nothing changed; graded labels sampled from the rules grader's confusion matrix on hand-written answers.

| Score | Median difference | 90th percentile | 95th percentile |
|---|---|---|---|
| Overall (0-100) | 4.3 | 11.2 | 13.6 |
| One domain (0-100) | 12.5 | 37.5 | 50.0 |

Grading errors move the overall score by +12.8 points on average (graded minus true).

Confusion matrix (rows: true label, columns: graded label):

| True | yes | partial | no | unknown |
|---|---|---|---|---|
| yes | 0.98 | 0.02 | 0.00 | 0.00 |
| partial | 0.44 | 0.47 | 0.03 | 0.06 |
| no | 0.21 | 0.04 | 0.75 | 0.00 |

## Benchmark groups

240 organisations in 30 industry x size groups (median 8.0 each); 26 groups give every member at least 5 peers. Comparison level: industry and size 94%, industry 6%, size 0%, all organisations 0%.

## Precision of peer averages

| Peers | 95% interval of the peer mean (±points) |
|---|---|
| 5 | 18.8 |
| 10 | 13.2 |
| 20 | 9.1 |
| 50 | 5.7 |
