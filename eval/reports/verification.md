# Live system verification (simulated AWS accounts)

240 organisations; one moto AWS account each, configured to match the organisation's true state for 9 controls (AUTH-01, AUTH-02, NET-01, CLOUD-03, LOG-01, LOG-03, NET-03, CLOUD-01, BCDR-01).

## Coverage

* Built-in AWS checks: 20 checks covering 11 of 48 controls (22.9% of answers verifiable).
* Prowler reports: 830 checks mapped to 28 controls (58.3% of answers verifiable).
* 29.0 automated check results per simulated account; scan 0.49 s on average (max 3.35 s) against moto. Real AWS API latency adds to this.

## Evidence vs answers

| Answers | Consistent | Over-claim | Under-claim | Mismatch rate |
|---|---|---|---|---|
| true labels | 2160 | 0 | 0 | 0.0% |
| feature 2 drafts (BM25 + rules) | 2139 | 21 | 0 | 1.0% |

Pre-fill drafted 288 answers for these controls; 22 were wrong. Live evidence flagged 21 of them (recall 95.5%) and 0 correct drafts (flag precision 100.0%).

Wrong drafts not flagged: no for partial (1). Evidence agrees with any `partial` answer and with `no` when a check fails, so understating a partly implemented control is not caught.

Not simulated: CLOUD-04 (moto cannot enable root MFA); IAM-02 (moto cannot backdate access-key use).
