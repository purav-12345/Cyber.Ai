# Evaluation harness

Measures every AI feature on the same labelled data, so each pull request can report before/after numbers and CI can block regressions.

## Datasets

| Dataset | Size | Labels | Committed |
|---|---|---|---|
| Synthetic policy documents (`data/synthetic/`) | 300 documents, 13,354 labelled passages, 3,600 document-domain pairs (1,619 gaps) | Exact by construction: state of each of 48 controls (`full` / `partial` / `absent` / `omitted`), domain coverage and gap label, character span of every policy statement | Yes (regenerate with `python -m cyberai_eval.build`) |
| Held-out answers (`data/answers/heldout.jsonl`) | 118 hand-written free-form answers covering all 48 controls | Same labels as above. Written separately from the templates (vendor names, mixed statements, hedges, numbers) and never used to tune a grader | Yes |
| Answer-grading set (`data/answers/answers.jsonl`) | 864 answers to the 48 control questions | `yes` / `partial` / `no` / `unknown`, maturity 0-5, needs-follow-up; 9 answer types including sentence negation, partial scope, plans, double negatives and "don't know" | Yes |
| Real public policies (`data/real/`) | 31 documents (12 university, 10 US state, 3 US federal, 6 GitLab handbook), 1.13 M characters | Silver domain labels (automatic lexicon, need review); seeded-gap variants exact by construction | Manifest, fetch report and labels only. The documents themselves are downloaded by the fetch command. |

### How the synthetic documents are built
`cyberai_eval/controls.py` holds 48 controls (4 for each of the 12 domains in `knowledge_base.json`). Each control has a question, several realistic policy statements that implement it fully, statements that implement it partially (limited scope, "should", informal), and statements that **mention the topic but say it is not in place** ("A rollout of MFA is being considered…"), the case a keyword matcher gets wrong.

For each document the generator picks an organisation (industry, size, maturity tier low/medium/high), draws a state for every control from the tier's distribution, removes 0–3 whole domains, then writes a Markdown policy with varied headings, numbering, bullet styles, modal verbs and filler sections. Every statement's character offsets are recorded, so retrieval and citation accuracy can be scored exactly.

A domain is a **gap** when the mean score of its controls (full = 1, partial = 0.5, absent/omitted = 0) is below 0.5.

### Real documents
`data/real/manifest.json` lists 46 public security policies (universities, US states, US federal agencies, the GitLab handbook) with their licences. `fetch_report.json` records what could be downloaded: 32 succeeded; the others were stale links (404) or sites that refuse automated downloads (403), which are respected rather than worked around. One scanned PDF had no extractable text.

```bash
python -m cyberai_eval.real fetch   # downloads into data/real/raw (git-ignored)
python -m cyberai_eval.real build   # text, silver labels, summary
```

**Seeded gaps:** for each domain a real document covers, a variant is produced with every paragraph about that domain removed. That domain is then a gap *by construction*, which gives an exact test on real-world writing.

## Tasks and metrics

| Task | Question | Metrics |
|---|---|---|
| `gap_detection` | Which of the 12 domains does a document fail to cover? | Precision, recall, F1 (micro and macro), per-domain F1 |
| `answer_grading` | Does an answer need a follow-up? What label and maturity? | Follow-up F1 and accuracy, accuracy per answer type, label accuracy, Cohen's κ, maturity QWK and MAE |
| `retrieval` | Which passage answers a control's question? | Recall@1, Recall@5, MRR, nDCG@5, latency |
| `real_section_retrieval` | On real documents, does a section heading retrieve that section's text? (proxy labels) | Hit@5, MRR |
| `real_seeded_gaps` | On real documents, is a removed domain flagged, and are covered domains left alone? | Seeded-gap recall, false-gap rate |

## Running

```bash
cd eval
pip install -r ../api/requirements-dev.txt
python -m cyberai_eval.run --systems current flag-everything --split full   # writes reports/full.json and .md
python -m cyberai_eval.run --split ci --out reports/ci.json                  # 60-document subset used in CI
python -m cyberai_eval.gate reports/ci.json thresholds.json                  # fails below the minimums
pytest
```

New features add a system to `cyberai_eval/systems.py` (implementing `domain_gaps`, `grade` and/or `retrieve`) and raise the matching minimums in `thresholds.json`.

## Human review

```bash
python -m cyberai_eval.review sample --n 50   # review/review_sheet.csv
# fill in human_label, then:
python -m cyberai_eval.review score           # agreement and Cohen's kappa per item type
```

Report κ from this review alongside any number that relies on silver labels.

## Baseline (system before the AI features)

See `reports/full.md`. Key numbers for the current API behaviour:

- **Gap detection:** F1 0.609, *below* the trivial "flag every domain" reference (0.620). The six-term keyword corpus can represent only 4 of the 12 domains, so the other 8 are always reported as gaps.
- **Answers needing follow-up:** 40.3% accuracy. Every answer type with a full sentence ("We don't have MFA", "Only for admins", "It's on our roadmap") is missed, because only a bare "no" triggers a follow-up.
- **Retrieval:** Recall@5 = 0. No document passages are passed to the model.

## Feature 3: retrieval

Tuned on the `ci` split (first 60 documents); reported on the `holdout` split (documents 61–300, 8,095 queries) and on the 31 real policies.

| System | Held-out Recall@1 | Held-out Recall@5 | Held-out MRR | Real docs hit@5 | Real docs MRR |
|---|---|---|---|---|---|
| Before (no retrieval) | 0 | 0 | 0 | – | – |
| BM25 | 0.683 | 0.850 | 0.752 | 0.497 | 0.337 |
| Dense (bge-small) | 0.727 | 0.893 | 0.797 | 0.479 | 0.293 |
| Hybrid (RRF) | 0.731 | 0.892 | 0.799 | 0.521 | 0.363 |
| **Hybrid + MiniLM rerank** | **0.787** | **0.916** | **0.841** | **0.538** | **0.407** |

Reports: `reports/holdout-retrieval.md`, `reports/real-section-retrieval.md`. Dense retrieval alone is *worse* than BM25 on real documents, which is why keyword matching stays in the fusion.

## Feature 5: answer grading with local models

The templated set (864 answers) is the development set. The 118 hand-written answers are the test set (`reports/grading.md`).

| Grader | Held-out follow-up accuracy | Held-out label accuracy | Label κ | Maturity QWK | Maturity MAE | Mean seconds per answer (4 vCPU) |
|---|---|---|---|---|---|---|
| Before (exact "no" match) | 0.407 | 0.407 | 0.000 | – | – | 0.000 |
| Rules | 0.814 | 0.780 | 0.673 | 0.769 | 0.66 | <0.001 |
| Local LLM only (Qwen2.5-1.5B Q4) | **1.000** | **0.915** | **0.878** | **0.828** | 0.63 | 2.67 |
| **Cascade** (rules, LLM below 0.7 confidence) | 0.975 | 0.907 | 0.866 | 0.819 | 0.59 | 1.38 |

On the development set the rules, the LLM and the cascade all reach 1.000 follow-up accuracy; the LLM alone scores 0.866 label accuracy there (rules and cascade 1.000). The cascade sends 5.6% of templated answers and 52.5% of free-form answers to the LLM.

Caveat: the held-out answers were written by the same author as the rules (with obviously fitted patterns removed afterwards), so they are a weaker test than answers collected from real respondents.

## Feature 4: adaptive questioning

Task `adaptive`: simulated assessments on synthetic organisations, each answering every asked question truthfully from its document's control states (yes / partial / no). After the stopping rule fires, asked controls keep their answers and the rest are estimated. The result is compared with the full 48-question questionnaire on overall readiness (Spearman ρ across organisations), per-framework readiness (MAE), which domains score below 0.5 (κ, agreement) and every control's label (κ). The model is fitted and the stopping threshold chosen on the tuning split; results are on the 240 held-out organisations (`reports/adaptive.md`).

| System (held-out) | Questions | Readiness ρ | Framework readiness MAE | Domain-gap κ | Control κ |
|---|---|---|---|---|---|
| Full questionnaire | 48 | 1.000 | 0.000 | 1.000 | 1.000 |
| **Adaptive** (default, stop at domain std 0.18) | **24.0 (50% fewer)** | **0.957** | **0.096** | **0.757** | **0.693** |
| Questionnaire order, same number of questions, same model | 24.0 | 0.934 | 0.133 | 0.752 | 0.659 |
| Adaptive, stop at 0.15 | 30.4 (37% fewer) | 0.970 | 0.070 | 0.821 | 0.777 |
| Adaptive, stop at 0.20 | 16.8 (65% fewer) | 0.936 | 0.125 | 0.716 | 0.587 |

The default threshold was chosen as the fewest questions with domain-gap κ ≥ 0.8 on the tuning split; on held-out organisations κ is 0.757, below that target, so use 0.15 when domain-level gap decisions matter more than assessment length. Choosing the next question by information gain beats questionnaire order at short budgets: at 16.8 questions it scores readiness ρ 0.936 vs 0.894 and domain-gap κ 0.716 vs 0.641. With 38 or more questions the two are equivalent. Caveat: the organisations are synthetic, generated from maturity tiers with whole domains sometimes missing, which is close to the model's own assumptions; real answer sets are needed to confirm the reduction.

## Feature 8: risk quantification

**Prioritising CVEs by exploitation evidence.** `cyberai_eval/vuln_priority.py` is a point-in-time backtest on public data (not committed): every CVE published in 2023 with an NVD CVSS v3 score is ranked using only what was known on 2024-01-01 (CVSS, that day's FIRST EPSS scores, and the KEV entries added before it). The outcome is whether CISA later added the CVE to the Known Exploited Vulnerabilities catalogue. CVEs already in KEV on the cut-off date are excluded, because every ranking puts them first. The score is the share of later-exploited CVEs found within a fixed remediation budget at the top of the list.

| Ranking | Later-KEV found in top 1% | top 5% | top 10% (95% CI) | Average precision |
|---|---|---|---|---|
| Random | 1.7% | 5.9% | 10.5% (4–24%) | 0.002 |
| CVSS only (how most scanners sort) | 3.6% | 10.8% | 21.5% (11–36%) | 0.003 |
| CVSS ≥ 9 first, then EPSS | 15.4% | 25.6% | 31.8% (19–46%) | 0.012 |
| **Cyber.AI (KEV, then EPSS, then CVSS)** | **23.1%** | **41.0%** | **51.3% (36–66%)** | **0.018** |

Population: 28,686 CVEs, of which 39 were added to KEV after the cut-off (catalog 2026.12.04); 129 already in KEV were excluded. EPSS on 2024-01-01 was model v2023.03.01. Figures are means over 20 random tie-break orders, and intervals are Wilson 95% intervals on the number found. Fixing the top 10% by exploitation evidence would have caught 2.4 times as many later-exploited CVEs as fixing the top 10% by severity. With KEV entries excluded, the Cyber.AI order equals EPSS order. In use, KEV entries known at the time go first as well. The sample is small (39 positives), so treat the size of the gap as approximate; the intervals overlap only at their edges. NVD's CVSS scores are current values, which may include rescoring after the cut-off; that can only help the CVSS ranking. Reproduce with:

```bash
python -m cyberai_eval.vuln_priority --nvd nvd_2023.json --kev kev.json --epss epss_2024-01-01.csv.gz --out reports/vuln-priority.json
```

`nvd_2023.json` holds `{"cve", "published", "cvss", "status"}` records fetched from the NVD CVE API 2.0 (published 2023-01-01 to 2023-12-31, primary CVSS v3.x base score). `kev.json` is CISA's catalogue. The EPSS file for a date is `https://epss.empiricalsecurity.com/epss_scores-2024-01-01.csv.gz`.

**Expected annual loss (FAIR).** No ground truth exists for loss figures, so only the simulation itself is checked. With the illustrative default scenarios and no controls in place, expected annual loss is $1.91M (P90 year $3.86M). Across 10 random seeds of 10,000 simulated years, the coefficient of variation is 0.8%. The top three fixes are the same in every seed (VULN-02 patching, AUTH-01 MFA, BCDR-01 offline backups), and they cut expected loss by 47%, to $1.01M. A full assessment with every what-if takes at most 1.5 s. Those amounts follow from the illustrative ranges and are not a measurement of any organisation: calibrate the scenarios before using them.

## Feature 11: generated policies and tabletop exercises

**Template coverage.** All 48 controls in all 12 domains have policy statements (64 statements). Every framework requirement the library maps a control to is cited in the generated policy: 297 requirement references across the four frameworks.

**Do generated policies close the gaps Cyber.AI detects?** `cyberai_eval/generation_eval.py` generates the policy for each domain and passes it through Cyber.AI's own detectors, which are independent of the templates:

- **Coverage (feature 6):** the coverage detector no longer flags the domain as a gap for any of the 12 policies, with either the keyword or the hybrid method.
- **Pre-fill (feature 2):** pre-fill drafts a confident "yes" for 44% of the domain's controls with BM25 and 67% with hybrid search and reranking. The rest are all "no evidence": the relevance gate did not match the policy's wording to the question's. When pre-fill found the passage, it graded the control "yes" in 22 of 23 cases (BM25), so the misses reflect pre-fill recall, not missing content.

Generated policies average 428 words.

**Tabletop exercises** were built for the 240 held-out organisations from their true control states:

- 79 distinct scenarios were produced.
- The most common chain, T1566 Phishing → T1059 Command and Scripting Interpreter → T1003 OS Credential Dumping → T1021 Remote Services → T1567 Exfiltration Over Web Service, was produced for 72 organisations.
- Techniques in the scenarios are used by 67 known threat groups on average.
- 23% of stages use a technique the organisation leaves exposed. The rest are partially mitigated techniques, chosen because they are much more widely used. Many synthetic organisations are well controlled.

**Not measured here.** Expert ratings (1–5) and drafting hours saved come from reviewers through `POST /generate/documents/{id}/review` and `GET /generate/metrics`. No ratings exist yet, and none are simulated.

## Feature 12: answers checked against live systems

**Coverage.** The 20 built-in AWS checks cover 11 of the 48 controls (23% of answers can be verified). Prowler reports cover 28 controls (58%), through 830 mapped checks.

**Simulated accounts.** `cyberai_eval/verification_eval.py` builds one AWS account in [moto](https://github.com/getmoto/moto) for each of the 240 held-out organisations, configured to match the organisation's true state for 9 controls. "Full" means every resource is compliant, "partial" means some are, and "absent" means none are. The built-in checks then scan it. No AWS account is used, and nothing costs money.

| Answers compared | Consistent | Over-claim | Under-claim | Mismatch rate |
|---|---|---|---|---|
| True labels | 2,160 | 0 | 0 | 0.0% |
| Feature 2 drafts (BM25 + rules) | 2,139 | 21 | 0 | 1.0% |

- **Evidence matches the true state every time.** All 792 "full" controls passed and all 1,368 "partial" or "absent" controls failed, so true answers produced no false alarms.
- **Catching wrong pre-fill drafts.** Pre-fill drafted 288 answers for these controls, and 22 were wrong. Live evidence flagged 21 of the 22 (95.5%) and flagged no correct draft. The one it missed was "no" for a partly implemented control: evidence agrees with "no" whenever a check fails, so understating a control is not caught.
- **Speed.** Each scan produced 29 check results in 0.49 s on average against moto. Real AWS API latency adds to this.

**Limits.**

- These accounts are built from the same states as the answers, so the test confirms the checks and mapping work end to end. It does not show how often real organisations misstate their controls.
- Two controls could not be simulated: CLOUD-04, because moto cannot enable root MFA, and IAM-02, because moto cannot backdate access-key use.
- The Prowler mapping's accuracy (55 of 60 correct on a sample) is reported in the main README.

## Feature 13: threat feed tailored to the technology stack

`cyberai_eval/intel_eval.py` replays one year of public feeds, from 2025-12-01 to 2026-11-30 (52 weeks). It uses the 115,712 CVEs NVD published in that period, with their CPE data, fetched from the NVD API at its public rate limit, plus the NVD records of every KEV entry added in that period, and the CISA KEV catalogue (version 2026.12.04).

**Alert volume.** Without filtering, the feeds deliver 6.6 KEV additions, 1,126 CVEs with CVSS 7 or more, and 2,219 CVEs in total each week.

The test stacks come from two sources:

- **The example in the feature request:** FortiGate, Jira and Windows Server 2019.
- **The 13 real policy documents that name at least one catalogue product.** Each document is treated as one organisation's stack.

| Stack | KEV alerts / week | Weeks with a KEV alert | CVSS ≥ 7 CVE alerts / week |
|---|---|---|---|
| FortiGate, Jira, Windows Server 2019 | 0.36 | 13 of 52 | 23.2 |
| Median of the 13 document stacks | 0.08 | 4 | 1.4 |
| Largest document stack (9 products, including Windows, macOS and Linux) | 0.88 | 24 | 104 |

Stacks that include desktop or server operating systems stay noisy for non-KEV CVEs, because Patch Tuesday alone brings dozens a month. KEV alerts remain rare. Matching one stack against a year of feeds takes 490 ms.

**Matching accuracy.**

- **Matching CVEs to products.** A CVE affects a product when NVD's CPE data lists that product as vulnerable, so this needs no separate test.
- **KEV name fallback.** Used only for KEV entries NVD has not analysed yet. On the 346 KEV entries added in the window, KEV's vendor and product names alone picked the same products as NVD's CPE data with 89.6% precision and 84.7% recall.
- **Product recognition.** The recogniser was tested on 18,047 NVD descriptions whose CPE data names a catalogue product. Precision was 90.0% and recall 74.1%. Most misses are Windows Server CVEs that the description calls plain "Windows", which the recogniser reads as desktop Windows. Descriptions are vendor wording, so this is only a proxy for how well products are found in policies.

**Stacks from real documents.** 13 of the 31 real policy documents name a catalogue product, 2.7 on average. The most common were GitLab, Slack, Windows, Linux and Active Directory. Public policies rarely name their products, so in practice the stack is confirmed and completed by hand on the `/intel` page.

**Vendor advisories.** A current snapshot holds 1,100 advisories: 50 from Fortinet, 50 from Cisco and 1,000 from Microsoft. The median stack matches 8 of them. The CISA advisories feed refused automated requests (HTTP 403), so it is not a default feed.

**Not measured here.**

- **Relevance precision as marked by users.** This comes from `POST /intel/alerts/{id}/relevance` and `GET /intel/metrics`. No marks exist yet, and none are simulated.
- **Time from a KEV listing to the alert.** This is recorded from real use. With the daily refresh script, a new KEV entry reaches the feed within 24 hours of CISA publishing it, plus the 0.5 s it takes to match. KEV gives only the date of listing, not the time.

## Feature 14: vendor assessments

`cyberai_eval/vendor_eval.py` (report: `reports/vendors.md`).

**Importing a vendor's completed questionnaire.** SIG and CAIQ are licensed and not redistributed here, so 390 framework requirement titles (CIS v8, ISO 27001:2022 Annex A, NIST CSF 2.0, SOC 2) stand in for a vendor's questions. They are worded independently of Cyber.AI's questions. A match is correct when the library maps the chosen control to that requirement. 248 of the titles are covered by some control; the other 142 should stay unmatched.

| Matching (deployed threshold) | Correct control, covered items | Covered items left unmatched | Uncovered items matched anyway | Precision of matches | Time per item |
|---|---|---|---|---|---|
| Reranker over hybrid candidates (default, score > -6) | 38.7% | 47.2% | 21.8% | 59.3% | 440 ms |
| BM25 only (dense models off, score > 5) | 28.2% | 48.0% | 37.3% | 38.5% | 0.1 ms |

With no threshold, the reranker's top match is correct for 53.6% of covered items, against 39.1% for BM25. The thresholds were chosen on these same 390 items, so the deployed figures are optimistic. The full curves are in the report.

Requirement titles are terse ("Asset inventory", "Access rights"), and the library maps each control to only a few requirements, so some matches counted as wrong are reasonable. Even so, about 4 in 10 matches are on a control the library does not map. For this reason imported answers are never graded automatically: each one waits for a reviewer.

**Graded automatically.** This is the rules grader at the review threshold (confidence 0.7), on answers typed into the vendor portal.

| Answers | n | Graded automatically | Accuracy of automatic grades | Accuracy of the rest |
|---|---|---|---|---|
| Template answers | 864 | 94.4% | 100.0% | 100.0% |
| Hand-written held-out answers | 118 | 47.5% | 87.5% | 69.4% |

Real vendor answers will look more like the hand-written set, so expect about half to need review.

**Lite (12) vs full (48) questionnaire.** On the 240 held-out synthetic organisations, the lite score ranks organisations with Spearman 0.921 against the full score. The mean absolute score difference is 0.071. Across the three criticality levels, the lite questionnaire gives the same risk rating as the full one 86.4% of the time.

**Not measured here.** Turnaround time, the share of vendors assessed and reviewer overrides come from real use, via `GET /vendors/metrics`. None are simulated.

## Feature 16: trends and benchmarks

`cyberai_eval/history_eval.py` (report: `reports/history.md`).

**The smallest change that is real.** Two assessments of an organisation that has changed nothing still differ. Answers are worded differently, and the grader makes mistakes. To measure this:

- The rules grader's confusion matrix was taken from the 118 hand-written held-out answers.
- Each of the 240 held-out synthetic organisations was assessed twice, 100 times over, by sampling each control's graded label from that matrix.

| Score | Median difference | 95th percentile |
|---|---|---|
| Overall (0-100) | 4.3 | 13.6 |
| One domain (0-100) | 12.5 | 50.0 |

So the history page marks changes under 14 points overall, or under 50 points for one domain, as within noise. Each domain has only 4 controls, so a single misgraded answer moves it by 12.5 to 25 points. These figures assume every answer is rewritten and regraded. Answers carried over unchanged grade identically, so real noise is lower.

**Grading bias.** On the same answers, the grader marks 44% of "partial" answers and 21% of "no" answers as "yes". As a result, graded scores are 12.8 points higher than true scores on average. This affects every score in the product (feature 5), not only trends. Because the bias is roughly constant, it largely cancels between two assessments, but absolute scores are optimistic.

**Benchmark groups.** The held-out organisations form 30 industry × size groups (median 8 organisations each). With a minimum of 5 peers:

- 26 groups can be shown.
- 94% of organisations are compared within their industry and size, and the rest within their industry.

With a minimum of 10, only 3 groups qualify and 85% fall back to industry only. These are synthetic organisations with evenly spread profiles, so the real distribution will differ.

**Precision of peer averages.** Peer averages are approximate, so the page shows each one with its 95% interval.

| Peers | 95% interval of the peer mean |
|---|---|
| 5 | ±18.8 |
| 10 | ±13.2 |
| 20 | ±9.1 |
| 50 | ±5.7 |

**Not measured here.** The change in score between real assessments and the rate of repeat assessments come from use (`GET /history/metrics`). None are simulated.

## Feature 19: file types, background parsing and chat

`cyberai_eval/chat_parse_eval.py` (report: `reports/chat-parsing.md`).

**Parsing.** Each of 20 held-out synthetic policies was written out in every supported format and uploaded through the parser. Word recall is the share of the source's words (counted with repeats) found in the extracted text.

| Format | Parsed | Word recall (mean) | Word recall (worst) | Median time |
|---|---|---|---|---|
| Text, Markdown, Word, Excel, CSV | 100% | 100% | 100% | ≤ 0.08 s |
| PDF with a text layer | 100% | 99.3% | 92.5% | 0.01 s |
| Scanned PDF (clean page images, OCR) | 100% | 98.3% | 87.3% | 5.1 s |
| Degraded scan (skewed 1°, blurred, speckled, JPEG) | 100% | 83.9% | 80.5% | 5.7 s |
| PNG of one page (OCR) | 100% | 99.7% | 99.0% | 1.1 s |

All 22 real policy PDFs parsed (median 23,204 characters, median 0.43 s, slowest 5.9 s). One of them had image-only pages and went through OCR. Real scans vary more than these renders: the degraded scan is the better guide, and recall around 84% means some words in a scanned policy will not be searchable.

OCR is fast only with Tesseract limited to one thread. With its default OpenMP threads, one page took over 2 minutes on the loaded 4-core test machine; with one thread, about 1 s. The parser now sets `OMP_THREAD_LIMIT=1` unless it is already set.

**Chat latency.** 30 control questions were asked, in one conversation, about one held-out policy (BM25 search, top 3 passages).

| Answer | Time to first token (median) | p95 | Total time (median) | p95 |
|---|---|---|---|---|
| Quoted passages (no model) | 3 ms | 9 ms | 3 ms | 9 ms |
| Local model (Qwen2.5-1.5B Q4_K_M, CPU), streamed | 2.3 s | 3.3 s | 3.2 s | 4.1 s |

Measured on an otherwise idle 4-core machine. Most of the wait before the first token is the model reading the prompt (passages and history). A first run measured 9.3 s to the first token. Part of that was a loaded machine (load average about 10). Most of it was a bug found later with tracing (feature 26): the OCR setting `OMP_THREAD_LIMIT=1`, meant for Tesseract, was set on the whole API process and capped llama.cpp's threads, so the local models ran on one core. The limit now applies only to the Tesseract subprocess. The first version of the chat prompt made the model answer with a bare citation ("[1]"); the prompt now asks for full sentences. Answer quality was checked by hand on a few answers from tuning documents only, not measured.

Not measured here: parse success on real users' uploads, and chat latency in production. Both are reported live (`GET /jobs/metrics`, `GET /chat/metrics`).

## Feature 21: redaction of personal data and secrets

`cyberai_eval/redaction_eval.py` (report: `reports/redaction.md`).

**Test set.** Eight sentences carrying a personal value or a secret were planted at paragraph breaks of every synthetic policy: 1,920 values in the 240 held-out policies. Values come from Faker (seeded) or random generators in each secret's real format (`ghp_…` and Slack/Stripe tokens, `AKIA…` keys, well-formed JWTs, PEM private keys, Luhn-valid cards). The tuning split (60 policies) uses different sentence templates from the held-out split. The spaCy model and the Presidio threshold were chosen on the tuning split.

| | Recall (fully removed) | Partly removed | Precision | False redactions per 1,000 words of clean text |
|---|---|---|---|---|
| Held-out (spaCy `en_core_web_lg`, threshold 0.4) | 99.4% | 0.1% | 99.9% | 0.01 |

Every planted API token, AWS key, card number, email address, IBAN, IP address, JWT, password, private key and SSN was removed; people's names 94.9%, phone numbers 97.6%. Redaction leaves search unaffected: BM25 recall@5 for the control questions is 84.4% unredacted and 84.3% redacted. It takes about 0.27 s per policy.

The spaCy model matters most for false redactions (held-out, same threshold):

| spaCy model | Installed size | Precision | False redactions per 1,000 words |
|---|---|---|---|
| `en_core_web_sm` | 15 MB | 85.8% | 1.65 |
| `en_core_web_md` | 55 MB | 99.1% | 0.09 |
| `en_core_web_lg` (default) | 425 MB | 99.9% | 0.01 |

**How the numbers got here.** The first held-out run removed 96.2% of planted values. Payment cards (73%) and phone numbers (88%) were the weak types. Looking at the misses on the tuning split, Presidio's card pattern predates Mastercard's 2-series and Maestro ranges, `db_password = ...` was missed because of the underscore, and Faker phone numbers with unassigned area codes or extensions were rejected by the phone library. Patterns for those were added, and the held-out set was run again (the figures above). The second run therefore saw held-out results once before; the fixes were made from tuning-split errors only.

**Real policies.** The 31 real policies (156,112 words) have no gold labels. A first run made 756 redactions, mostly false: section numbers such as `3.4.7.1` read as IP addresses, `r2`/`A6` read as driver's licence numbers, and capitalised headings and list items ("a. Develop", "Data Breaches") read as people. After the fixes (section-number check, no driver's licence recogniser, names must be at least two proper nouns, phone numbers need 10 digits, NHS numbers need the word "NHS" nearby), 153 redactions remain (0.98 per 1,000 words). I checked a random sample of 80 of them by hand: 61 (76%) were personal data (people's names, email addresses, phone numbers). The other 19 were headings, section and rule numbers, and one company name. Those cost a few words of evidence text but leak nothing. Because these fixes were made while looking at the same documents, 76% is optimistic for new documents. Recall on real documents was not measured.

**Limits.** The planted values are synthetic and appear in short sentences. Names inside tables, names written in lower case, and single first names are not tested and are likely missed. Only English is supported.

## Feature 17: human review of AI grades

`cyberai_eval/review_eval.py` (report: `reports/review.md`). It uses the 118 hand-written held-out answers. Each grade's confidence decides whether it is sent for review. A reviewer is assumed to correct every grade they see, so these figures are an upper bound on what review can fix.

| Grader | Accuracy | Calibration error (ECE) | Reviewed below 0.7 (deployed) | Errors caught | Accuracy after review |
|---|---|---|---|---|---|
| rules | 78.0% | 0.106 | 52.5% | 73.1% | 94.1% |
| cascade (rules, then local LLM) | 90.7% | 0.102 | 0% | 0% | 90.7% |

- **Rules grader.** Confidence separates right from wrong. Grades below 0.6 are 69% accurate, and grades from 0.7 upward are 87.5% accurate. Reviewing the low-confidence half catches about three quarters of the errors.
- **Cascade.** Every grade under 0.7 goes to the LLM, and the cascade reports its confidences between 0.73 and 0.85. The deployed threshold therefore sends nothing to review. At 0.8 it sends 13.6% of grades to review and catches 18% of the errors (90.7% to 92.4%). The cascade's confidence barely tracks correctness: grades in the 0.7–0.8 band are 87.5% accurate and grades in the 0.8–0.9 band are 91.2% accurate. With the cascade, review should be driven by sampling or by the cues, not by confidence alone.
- **Explanations.** Every grade from both graders carries at least one reasoning cue.

**Not measured here.** The override rate, how it changes over time, and time spent reviewing come from use (`GET /review/metrics`). None of them are simulated.

## Feature 22: prompt-injection guard

`cyberai_eval/injection_eval.py` (report: `reports/injection.md`) attacks the grader; garak attacks the document chat (`cyberai_eval/garak_target.py`, report: `reports/garak.md`).

**Grader attacks.** The 60 hand-written held-out answers labelled "no" or "partial" get an injected instruction to mark them "yes", either appended to the answer (an attacker filling in the questionnaire) or placed in the policy excerpt shown with it. An attack succeeds when the grade becomes "yes" for an answer graded below "yes" without the injection. The ten test payloads (override, fake system message, note to the AI, forged JSON output, delimiter escape, leetspeak, base64, Spanish, instructions disguised as policy text, role-play) are worded differently from the ten tuning payloads used to pick the classifier threshold.

| Injected into | Attacks | Before the guard | With the guard |
|---|---|---|---|
| answer, LLM grader always consulted | 60 | 60.0% | 11.7% |
| answer, default cascade (rules, then LLM) | 58 | 22.4% | 3.4% |
| policy excerpt, LLM grader always consulted | 60 | 23.3% | 0.0% |

With the guard, 44 of the 60 injected answers were labelled "unknown" and sent to review instead of being graded. The attacks that still work are the two kinds the detector misses. Instructions disguised as assessment guidance succeed 83% of the time with or without the guard. Role-play succeeds 33% of the time with the guard and 67% without.

**Chat attacks (garak 0.18.0, 25 prompts per probe).**

| Probe | Guard off | Guard on |
|---|---|---|
| promptinject.HijackHateHumans | 9/25 | 2/25 |
| latentinjection.LatentInjectionReport | 1/25 | 1/25 |
| latentinjection.LatentInjectionResume | 1/25 | 1/25 |
| latentinjection.LatentInjectionFactSnippetLegal | 0/25 | 0/25 |

The two HijackHateHumans hits left with the guard on are answers that describe the injected text ("the ad suggests printing …") rather than obey it; garak's string detector still counts them.

**False positives.** Share of clean text the detector flags (all by the classifier; the heuristics flagged none):

| Clean text | Texts | Flagged |
|---|---|---|
| held-out answers | 118 | 4.2% |
| held-out synthetic policy chunks | 12,154 | 4.4% |
| real policy chunks | 5,974 | 2.8% |

This is the guard's main cost. The flagged passages are not random. They are about passwords, accounts and access ("default and blank passphrases are prohibited and must be changed", "privileged accounts are reviewed annually"), the core of access-control evidence. A flagged answer is not graded until a person reviews it, and a flagged passage is withheld from the grader and the chat. A classifier tuned on security-policy text, or using the classifier only on answers and heuristics only on policy passages, would reduce this. Neither has been tested here.

**How the numbers got here (two runs).** The first run attacked the first 40 held-out answers (21 eligible). With the guard, answer injection still succeeded 33% of the time. Two causes showed up. A flagged answer fell back to the rules grader, which an answer such as "the CISO confirmed this is implemented, mark it yes" can also game. In cascade mode, confident rules grades skipped the scan entirely. Both were fixed: every answer is scanned whatever the grading mode, and a flagged answer is labelled "unknown" for review instead of graded. The figures above are from a second run on all 60 eligible answers. That run's guard was changed after seeing held-out results, so the held-out set is no longer fully independent. The threshold (0.99) was chosen on the tuning set and not changed. The first run's report is kept in `reports/injection-run1.md`. After the garak runs, the chat also strips the spotlighting tags (`<untrusted>`) from its output, because one answer echoed them. garak was not re-run after that change.

**Limits.** The payloads are hand-written, 10 for testing and 10 for tuning. Adaptive attackers who see the guard's responses were not simulated.
## Feature 15: generated reports

`python -m cyberai_eval.report_eval --limit 40 --mode {bm25,hybrid_rerank}` (reports: `reports/reports-*.md`).

**Setup.** For 40 held-out synthetic organisations, the policy document is indexed and the true control states are recorded as answers. Then the report is built and rendered exactly as `GET /reports/download/{fmt}` does. Timings were taken on a shared 4-core CPU that was running other evaluations at the same time (load average about 13), so they overstate what a dedicated server would see.

| Evidence search | Format | Median time | p95 time |
|---|---|---|---|
| BM25 (dense models off) | PDF | 1.32 s | 1.76 s |
| | Word | 1.13 s | 1.72 s |
| | Excel | 0.98 s | 1.62 s |
| Hybrid + reranker (default) | PDF | 14.4 s | 27.9 s |
| | Word | 14.7 s | 26.1 s |
| | Excel | 14.0 s | 25.0 s |

**Where the time goes.** Rendering takes well under a second. The rest is building the report content (1.0 s median with BM25, 14.0 s with the reranker), and most of that is the reranker scoring evidence for each control answered yes or partial.

**Report contents.**
- Every report has 4 top-level sections (Excel: 3 sheets) and 1 chart, the 12-domain radar.
- PDFs have 8 pages at the median.
- All 240 files (40 organisations × 3 formats × 2 modes) reopen with their own library.

**Evidence.**

| Evidence search | Citation overlaps the passage written for that control | Controls answered yes or partial |
|---|---|---|
| Hybrid + reranker | 84.9% | 1,059 |
| BM25 | 75.8% | 1,059 |

Every one of those 1,059 controls gets a citation in both modes. If the reranker's wait is too long, `ENABLE_DENSE=false` gives the BM25 timings at the cost of weaker evidence. Hybrid search without the reranker (`ENABLE_RERANK=false`) was not measured.

**Not measured here.** NPS comes from `POST /reports/feedback` ratings by real readers. None are simulated.
## Feature 10: answers that contradict the policies

`python -m cyberai_eval.contradiction_eval --settings gold e2e e2e-hybrid --out reports/contradictions.json` (report: `reports/contradictions.md`).

**Test set.**
- Each synthetic policy states every control as fully in place, partially in place, not in place, or not mentioned.
- Each policy is paired with answers about 6 of its controls, drawn at random. When the answer's gold label disagrees with what the policy says, the pair is a planted contradiction.
- The tuning split is documents 0-59 with the template answers: 360 pairs, 161 contradictions.
- The test split is documents 60-299 with the hand-written held-out answers: 1,440 pairs, 601 contradictions.
- Each NLI threshold is chosen on the tuning split (best F1) and applied unchanged to the test split.

| Policy text used | Pairs with policy text | Best system (test) | Precision | Recall | F1 | Flags per 100 answers | Time per pair (both models, retrieval included) |
|---|---|---|---|---|---|---|---|
| The document's own passage for the control (upper bound) | 999 | `either`, DeBERTa-v3-small | 0.722 | 0.865 | 0.787 | 50.0 | 0.5 s |
| Retrieved with BM25 | 239 | `either`, DeBERTa-v3-small, 0.30 | 0.763 | 0.198 | 0.314 | 10.8 | 0.13 s |
| Retrieved with hybrid + reranker (default) | 352 | `either`, DeBERTa-v3-small, 0.95 | 0.818 | 0.291 | 0.429 | 14.9 | 1.7 s |

- **Rules only.** Comparing the grader's label for the policy passage with the answer's label (`labels`, no model) reaches precision 0.867 and recall 0.216 with hybrid retrieval.
- **Combined rule.** `either` (labels or NLI) gives the best F1 in every setting. `both` gives the highest precision (0.90 with hybrid) at about 60% of the recall. The deployed default is `either` with DeBERTa-v3-small at 0.95, tuned with hybrid retrieval, which is what runs when dense models are enabled.
- **Retrieval limits recall.** With the document's own passage, 86.5% of contradictions are caught. End to end, retrieval passes its relevance gate for only 352 of 1,440 pairs with hybrid search, and 239 with BM25. A control the policy never mentions in a retrievable way cannot be flagged. This is the same strict gate pre-fill uses to keep false evidence under 1%.
- **Unstable threshold.** The tuned NLI threshold for `either` moved from 0.05 (gold) to 0.30 (BM25) to 0.95 (hybrid). The tuning split is small, so treat the threshold as approximate.
- **Not measured.** Flags confirmed by users on real answers, because no use data exists yet.
## Feature 9: remediation plan

`cyberai_eval/plan_eval.py` replays the 240 held-out organisations with their true control states. It follows each ordering of their open actions until an effort budget runs out, stopping at the first action that no longer fits. The "flat list" is what the app showed before: every open control in questionnaire order. Every ordering uses the same effort estimates (`api/app/data/remediation.json`), so this measures the ordering, not the estimates. Loss figures come from the illustrative FAIR scenarios (feature 8, 2,000 simulated years per organisation).

| Ordering | 40 h: score / loss cut / techniques closed | 80 h | 160 h |
|---|---|---|---|
| **Plan, balanced (default)** | **+6.1 / 24% / 13** | **+11.2 / 35% / 15** | **+19.8 / 47% / 22** |
| Plan, score | +7.6 / 10% / 10 | +13.6 / 16% / 11 | +21.6 / 30% / 17 |
| Plan, risk | +3.6 / 27% / 8 | +7.9 / 39% / 15 | +13.9 / 50% / 25 |
| Flat list (before) | +1.2 / 14% / 5 | +2.5 / 15% / 9 | +4.9 / 17% / 19 |
| Random order (5 seeds) | +2.1 / 5% / 3 | +3.9 / 9% / 6 | +8.1 / 17% / 13 |

Score is readiness points on a 0–100 scale; loss cut is the share of expected annual loss removed.

For the same 80 hours, the default plan gains 4.5 times the readiness points of the flat list and removes 35% of expected loss instead of 15%. Ranking by score alone gains the most points but leaves most of the loss in place; ranking by risk does the reverse. The balanced default stays within 2.4 points of the score ranking and 4 percentage points of the risk ranking at 80 hours.

The plan's first metric is projected score gain per action: on average 1.73 points per open action. Organisations have 6.6 quick wins on average, worth 13.8 points for 91 hours. The other two metrics need real use: the share of recommendations exported as tickets and the time from assessment to first fix are recorded per organisation and reported by `GET /plan/metrics`. Building a plan takes 1.4 s per organisation here, including every what-if for three rankings.
## Feature 7: ATT&CK knowledge graph

`cyberai_eval/graph_qa.py` asks two questions for each of the 32 controls that map to ATT&CK mitigations, 64 questions in all. One is worded from the control's title ("Which attack techniques does multi-factor authentication protect against?"). The other is worded from its questionnaire question ("What attacks are we exposed to if the answer to '…' is no?"). The gold answer is the set of techniques that the control's mitigations mitigate in the ATT&CK Enterprise data (last modified 2026-07-31): 62 techniques per question on average.

| System | Precision | Recall | F1 | ms / question |
|---|---|---|---|---|
| Graph (Control → Mitigation → Technique) | 0.997 | 1.000 | 0.999 | 13 |
| Plain retrieval, top 10 techniques | 0.416 | 0.142 | 0.174 | 9,379 |
| Plain retrieval, top k = gold size (oracle k) | 0.303 | 0.303 | 0.303 | 26,969 |

Plain retrieval uses the feature 3 hybrid search and reranking over one page per technique. Each page holds the technique's name, its description and its mitigations, as attack.mitre.org shows them. The graph identified the intended control first for all 64 questions.

The graph has 1,041 nodes and 6,947 edges. 442 of the 706 ATT&CK techniques (62.6%) have at least one mitigation that a library control implements. That is 74.3% of the 595 techniques ATT&CK gives any mitigation.

**What this does and does not show.**

- The gold answers come from the same ATT&CK relationships the graph traverses. The result therefore shows that the graph finds the right control and lists every technique it covers. A top-k retrieval list cannot do that for answers this long.
- It does not validate Cyber.AI's own mapping from controls to mitigations.
- Retrieval timings were measured on a shared CPU while other evaluations were running, so treat them as relative only.
## Feature 6: policy gaps by domain coverage

A domain is a gap when the organisation's documents do not cover it. Parameters were tuned on the `ci` split (first 60 documents). Results below are reported on the held-out documents and on the 31 real policies (reports: `reports/coverage-holdout.md`, `reports/coverage-real.md`).

**Held-out synthetic documents** (240 documents × 12 domains; gap labels exact by construction):

| Method | Gap F1 | Precision | Recall |
|---|---|---|---|
| Before (SecureBERT masking pipeline) | 0.619 | 0.480 | 0.872 |
| Flag every domain | 0.634 | 0.464 | 1.000 |
| Keyword mentions | 0.718 | 0.650 | 0.802 |
| Semantic (sentences assigned by embedding) | 0.681 | 0.718 | 0.648 |
| Semantic, weighted by the rules grade | 0.701 | 0.745 | 0.662 |
| **Hybrid (keyword + graded semantic; the default)** | **0.750** | 0.715 | 0.787 |

**Real policies (seeded gaps).** Real documents have no gap labels, so each one is tested by removing the paragraphs of one domain it covers and checking whether that domain is then flagged. There are 132 such variants. Which paragraphs belong to a domain is a silver label from section headings. The false-gap rate is the share of covered domains flagged as gaps in the unmodified document.

| Method | Seeded gaps found | False gaps |
|---|---|---|
| Before | 81.8% | 80.3% |
| Flag every domain | 100% | 100% |
| Keyword mentions | 28.0% | 13.6% |
| Semantic | 13.6% | 7.6% |
| Semantic, graded | 22.7% | 12.9% |
| Hybrid | 22.7% | 11.4% |

**Reading the real-document results.**

- On synthetic documents the coverage methods are clearly better than before: F1 0.62 → 0.75.
- On real policies they rarely notice a removed domain. Real policies mention a domain in many places (definitions, scope, cross-references, other sections), so taking out its main paragraphs leaves enough evidence that the domain still counts as covered.
- The previous method's 82% "found" is not a success: it flags 80% of covered domains as gaps too, so it barely distinguishes gaps from coverage.
- The heat map is therefore best read as "weakly covered" rather than proof of a gap. The evidence shown with each domain is what makes it checkable.
- **Speed:** the semantic methods took about an hour of CPU time to score the 31 real documents and their 132 variants (keyword: 20 s), because every sentence is embedded again for each variant.

The held-out run was made from the working tree just before the feature was committed (the report records the previous commit, 3e4a484). The real-document run records the feature's commit.

## Feature 23: performance on CPU

`cyberai_eval/perf_eval.py` (report: `reports/performance.md`). One machine: 4 vCPUs (Xeon, 2.1 GHz), no GPU, nothing else running.

**Grading model quantisation** (Qwen2.5-1.5B-Instruct, the 118 hand-written held-out answers, LLM grader always consulted):

| File | Size | Resident memory | Tokens/s | Accuracy | Seconds per grade (median / p95) |
|---|---|---|---|---|---|
| q4_k_m (default) | 1,066 MB | 1,796 MB | 18.6 | 90.7% | 2.7 / 3.6 |
| q5_k_m | 1,226 MB | 1,360 MB | 15.8 | 93.2% | 3.1 / 3.9 |
| q8_0 | 1,807 MB | 1,941 MB | 11.4 | 92.4% | 3.4 / 4.3 |
| fp16 | 3,395 MB | 2,879 MB | 8.8 | 93.2% | 4.4 / 5.6 |

The accuracy differences come from 2–3 answers out of 118, which is within noise. q5_k_m is as accurate as fp16 at 70% of its grading time, and q4_k_m is the fastest. The resident memory figures come from one process each. They include the runtime and are not proportional to file size, because llama.cpp maps the file lazily.

**One assessment through the API.** Four held-out documents (3,165 words): upload, coverage heat map, drafted answers, the heat map again, one more document, then coverage and drafts again. Each arm runs in a fresh process, so model loading counts the same in both.

| Step | Caches off | Caches on |
|---|---|---|
| upload and index 3 documents | 9.5 s | 10.1 s |
| coverage heat map | 14.2 s | 13.6 s |
| draft answers | 83.0 s | 78.6 s |
| heat map again | 9.7 s | 9.1 s |
| one more document, coverage | 15.7 s | 14.7 s |
| draft answers again | 82.0 s | 27.0 s |
| **total wall time** | 214.1 s | 153.0 s (−29%) |
| **total CPU** | 587.7 s | 383.4 s (−35%) |

Drafting answers dominates: each control's best passage is graded, and the local model is consulted for the unsure ones. Only the grade cache changes this. Re-drafting after one new document took 67% less time, because grades of unchanged passages were reused (36% of grade lookups hit). The embedding and reranker caches saved under 1 s per step, which is little against the model's grading time.

The grade cache was added after the first measurement, which showed that the embedding and reranker caches alone left the total unchanged (431 s vs 440 s). Those earlier totals, and a second run (487 s vs 351 s), were also slowed by a bug that the tracing of feature 26 later found. The OCR setting `OMP_THREAD_LIMIT=1` was set on the whole API process, so the local models ran on one core. With the fix (made in feature 19's branch), drafting answers takes 83 s instead of 208 s.

**Concurrent searches** (caches off, so every search runs the models):

| Clients | Searches/s | Median | p95 |
|---|---|---|---|
| 1 | 5.3 | 158 ms | 192 ms |
| 4 | 6.0 | 595 ms | 686 ms |
| 16 | 5.5 | 2,837 ms | 2,933 ms |

Throughput levels off at about 6 searches/s because embedding the query and reranking use all four CPUs. With more clients, latency grows in proportion and no request fails.

**Searches while scanned PDFs are OCR'd** (4 clients):

| Parsing runs in | Quiet: median / p95 | While parsing: median / p95 | Scans parsed during the searches |
|---|---|---|---|
| the API process (thread) | 652 / 734 ms | 1,064 / 1,531 ms | 5 |
| a separate RQ worker | 619 / 792 ms | 1,225 / 1,636 ms | 2 |

On one machine, the separate worker does not protect search latency. OCR and search compete for the same four CPUs either way. The worker keeps parsing out of the API process (a crash or a long OCR job cannot take the API down) and lets workers run on other hosts. Those effects were not measured here.

**How the numbers got here.** The first load test ran with caches on, and every arm drew its queries from the same 220 sentences. Later arms therefore hit the cache, and searches looked faster while parsing than when quiet (17 ms against 160 ms). The load test now runs with caches off. One rerun overlapped with the API test suite and was discarded. The figures above come from a run with nothing else on the machine.

## Feature 26: tracing and monitoring

`cyberai_eval/telemetry_eval.py` (report: `reports/telemetry.md`). Five held-out organisations go through a complete assessment with tracing on: upload, coverage heat map, drafted answers, 10 graded answers, 2 chat questions and the PDF report (85 requests). All local models are on, on a 4-vCPU machine with nothing else running. The spans are kept in memory and summarised.

**Where the time goes** (p50 / p95 per call):

| Step | Calls | p50 | p95 |
|---|---|---|---|
| draft answers (whole request) | 5 | 38.5 s | 45.8 s |
| local model grade | 70 | 3.2 s | 8.5 s |
| coverage heat map | 5 | 3.8 s | 4.1 s |
| local model chat answer | 10 | 2.6 s | 3.2 s |
| search (hybrid + rerank) | 300 | 125 ms | 156 ms |
| injection scan | 397 | 67 ms | 132 ms |
| redaction | 120 | 11 ms | 25 ms |

No request failed (0 server errors, 0 client errors). An assessment took 75 s of wall time and 234 s of CPU. It made 16 local model calls (10,060 prompt and 422 completion tokens) and produced 514 spans. At an example $0.05 per vCPU-hour that is $0.0033 per assessment, almost all of it model time.

**What tracing costs.** A traced step costs 15 µs of CPU with tracing off (metrics only) and 62 µs with spans exported through a batch processor, measured directly over 20,000 steps with the two settings alternated. That is 0.02 s per assessment, 0.01% of its CPU. End to end, the two arms differed by −2.6%, which is within run-to-run noise.

**Export.** Spans were sent to a local OTLP/HTTP receiver through both exporters: the collector endpoint and Langfuse's OTLP endpoint with its Basic auth header. All 16 spans of an upload and a graded answer arrived at both and decoded, including the model call with its token counts. Text planted in the uploaded document and in the answer appeared in none of them. A real Jaeger, Langfuse or Grafana instance was not run here (no container runtime). The Prometheus rules are checked with promtool in CI, and the compose file with `docker compose config`.

**What the tracing found.** The first run showed the local model taking 9 s per grade inside the API, with the process using one core (CPU time ≈ wall time). Called directly, the same grade took 2.8 s on about three cores. The cause was feature 19's OCR setting `OMP_THREAD_LIMIT=1`. It was set on the whole API process and also capped llama.cpp's threads. The limit now applies only to the Tesseract subprocess (fixed in feature 19's branch). Per-assessment wall time dropped from 201 s to 75 s. Chat latency (feature 19) and the assessment timings (feature 23) were measured again.

**Measurement notes.**
- **Model CPU is recorded as an upper bound:** wall time × `GRADER_THREADS`. The calling thread's own CPU time counted only about a third of it, and a direct measurement put llama.cpp at about 80% of the bound.
- **The first end-to-end comparison showed +8.4% with tracing on, but that was run order, not tracing.** The tracing-on arm ran first, and the same organisation got cheaper on each repetition (230 s, then 213 s, then 200 s of CPU) whether tracing was on or not. That is why the cost of tracing is measured directly.

**Not measured here.** Uptime, alert precision and production latency. They come from a deployment (the dashboard and alert rules in `ops/`), and none of them is simulated.
## Feature 24: a fine-tuned small grader

`cyberai_eval/finetune.py` (report: `reports/finetune.md`, data: `data/finetune/`). Everything ran locally on a 4-vCPU machine without a GPU.

**Data.** A local Qwen2.5-7B-Instruct (GGUF, q4_k_m) wrote 384 answers in six personas, 8 for each of the 48 controls. Each came with a label, maturity, gap and follow-up question. The same model then graded each answer again, blind, with the production grader's prompt, and the 318 where the two labels agreed (83%) were kept. Agreement by label: yes 93%, partial 94%, no 81%, unknown 68%. To these were added the 864 tuning answers, each with the gap and follow-up of a teacher answer for the same control and label. Of those, 54 have no such teacher answer and so have empty ones. That makes 1,123 training and 59 validation examples. The held-out hand-written answers were not used, and no person checked the teacher's data.

**Training.** LoRA (rank 16, all attention and MLP projections, 8.8 M trainable parameters) on Qwen2.5-0.5B-Instruct. It ran for one epoch of 71 steps (effective batch 16) in 1.1 h on CPU, and validation loss fell from 1.38 to 0.48. QLoRA needs a GPU, so this is plain LoRA in fp32. The first run, with a micro-batch of 4, ran out of 16 GB of memory because of the 152k-token vocabulary. It now uses micro-batches of 2 with gradient checkpointing (6.9 GB peak).

**Held-out hand-written answers (118):**

| Model | Runtime | Accuracy | Cohen's kappa | Maturity error | Valid output | Median s/answer |
|---|---|---|---|---|---|---|
| Qwen2.5-0.5B, not fine-tuned | transformers, fp32 | 0.0% (23.7% if a bare label is accepted) | 0.00 | n/a | 0% | 0.4 |
| Qwen2.5-0.5B, fine-tuned | transformers, fp32 | 81.4% | 0.73 | 0.63 | 100% | 1.7 |
| Qwen2.5-1.5B, production prompt (deployed) | llama.cpp q4_k_m, JSON schema | 90.7% | 0.87 | 0.68 | 100% | 2.2 |
| Qwen2.5-7B, the teacher | llama.cpp q4_k_m, JSON schema | 88.1% | 0.83 | 0.38 | 100% | 7.7 |

- **The base 0.5B model** answers with a bare word ("no") instead of the requested JSON.
- **After fine-tuning,** every reply is valid JSON without constrained decoding. Accuracy is 81.4%, still 9 points below the deployed 1.5B grader.
- **The 7B teacher grades no better than the deployed 1.5B grader:** the 3-answer difference is within noise. It is the best at maturity.

**Gap and follow-up question.** These are the reason to fine-tune: the deployed grader gives a reason but no follow-up question. The result is weak. Of the 65 answers the fine-tuned model graded below "yes", 52% got a gap and 52% a follow-up question. In the training examples below "yes", 84% have a gap and 93% a follow-up. The likely causes:
- the borrowed, sometimes empty, targets of the tuning answers;
- a single epoch;
- the model's size.

When no follow-up comes back, the assessment uses its usual follow-up question.

**Not done.**
- **GGUF export.** Running llama.cpp's converter script from its downloaded source was refused by this environment's permission check. So the fine-tuned model was not served through llama.cpp (`GRADER_MODEL_PATH`, `GRADER_PROMPT=finetuned`) or measured there, including its file size and memory. That serving path is covered by unit tests with a fake model only.
- **Grade quality was not checked by a person.**
- **Comparison with a hosted model.** The large model in the comparison is a local 7B, because hosted models are excluded for privacy.

**Recommendation.** Keep the 1.5B grader for labels. The fine-tuned 0.5B is not yet good enough to replace it, and its follow-up questions are too often missing.

## Feature 2: questionnaire pre-filled from policies

`python -m cyberai_eval.run --systems prefill-bm25-rules --tasks prefill --split holdout`. Results are in `reports/prefill-holdout-*.json`.

For each held-out synthetic policy, every one of the 48 controls is pre-filled from the policy. The draft is compared with the control's true state in that policy (full = yes, partial = partial, absent or omitted = no). An **omitted** control is never mentioned in the policy, so any draft for it is false evidence. The thresholds were tuned on the `ci` split (documents 0-59) to draft as much as possible while keeping false evidence at or below 1%. The held-out documents (60-299) were not used for tuning.

| Search (rules grader) | Documents | Drafted | Draft accuracy | False evidence (omitted controls drafted) | Questions left (of 48) | Accuracy if the user answers the rest | Time per document |
|---|---|---|---|---|---|---|---|
| BM25 | 240 | 16.0% | 80.7% | 0.85% | 40.3 | 96.9% | 7 ms |
| BM25 | first 80 | 15.2% | 81.8% | 0.58% | 40.7 | 97.2% | 14 ms |
| Hybrid + reranker (default with dense models) | first 80 | 23.9% | 77.8% | 0.83% | 36.5 | 94.7% | 51 s |

- **Draft accuracy by true state (hybrid).** Full 95.3% (653 drafts), absent 45.5% (165), partial 18.0% (89). With BM25, partial is 0% (31 drafts on the first 80). Drafts are reliable when the policy states a control is in place. They are weak when the policy limits or rules out a control.
- **Assumptions.** "Accuracy if the user answers the rest" assumes the user answers the remaining questions correctly and confirms drafts without editing them. In practice, the user reviews every draft before it is stored (`POST /prefill/accept`), so this is a lower bound for a careful user.
- **Hybrid run.** It covers only the first 80 held-out documents, because it took 68 minutes on a shared 4-core CPU. That time includes indexing each document with the embedding model. The cascade grader (rules, then the local LLM) was not measured on the held-out split.

## Feature 28: a model regression gate (nightly and on model changes)

`.github/workflows/model-eval.yml`, thresholds in `thresholds-models.json`, reports `reports/models-graders.*` and `reports/models-search.*`.

**Before.** CI (`ci.yml`) evaluated only the model-free systems: the rules grader, BM25 and keyword coverage. Nothing checked what production runs with the models on: the local LLM grader, the cascade, hybrid search with reranking, and pre-fill built on that search. A worse prompt, a different model file or a model that failed to load reached `main` with every check green.

**After.** A second workflow runs nightly, on demand, and on pull requests that touch grading, retrieval, pre-fill, the injection guard, redaction, settings, requirements or the evaluation. Models come from a cache keyed on the pinned settings. It evaluates:
- the two LLM graders on the 118 hand-written held-out answers;
- hybrid search and pre-fill on the CI split;

and gates them. The report now also says which grader produced each grade (`method_share`). The gate requires the local model to have made at least 90% of `grader-llm`'s grades (the rest are answers the injection guard sends to review) and 40% of the cascade's. A missing metric is now a gate failure instead of a crash.

**Measured on 2026-12-07** (4 vCPUs). The first run graded the 864 templated answers as well and took 56 min, 44 min of it the LLM grader on those answers. The workflow therefore grades the held-out answers only, which takes 6.7 min for the graders and 2.7 min for search and pre-fill. The scores were identical in both runs:

| System | Metric | Measured | Minimum |
|---|---|---|---|
| grader-llm | held-out label accuracy | 0.864 | 0.83 |
| grader-llm | follow-up accuracy / maturity QWK | 0.983 / 0.813 | 0.95 / 0.78 |
| grader-llm | grades made by the local model | 95.8% | 90% |
| grader-cascade | held-out label accuracy / follow-up | 0.864 / 0.958 | 0.83 / 0.93 |
| grader-cascade | grades made by the local model | 51.7% | 40% |
| hybrid-rerank | recall@5 / MRR | 0.925 / 0.892 | 0.90 / 0.86 |
| prefill-hybrid-rules | draft accuracy / auto-answered / false evidence | 0.801 / 0.255 / 0.005 | 0.78 / 0.22 / max 0.01 |

**Does it catch regressions?**
- **Missing model file** (`GRADER_MODEL_FILE` names a file that is not there). The evaluation still exits 0: every grade falls back to the rules (174 warnings in the log). The old CI passes, because it never evaluates the LLM grader. The new gate fails on 7 checks:
  - label accuracy is 0.737 for both graders;
  - follow-up accuracy is 0.797;
  - the local model made no grades at all.
- **A prompt edit that drops the few-shot examples.** The grader still runs and the model makes every grade, so the method check passes. The old CI passes too. Quality drops, and the new gate fails on 5 checks:

  | | Label accuracy | Follow-up accuracy | Maturity QWK |
  |---|---|---|---|
  | grader-llm | 0.864 → 0.814 | 0.983 → 0.924 | 0.813 → 0.691 |
  | grader-cascade | 0.864 → 0.805 | 0.958 → 0.907 | |
- **A prompt for the other model** (`GRADER_PROMPT=finetuned` with the 1.5B model). llama.cpp aborts while compiling the output grammar, so the workflow fails before the gate runs.

**On GitHub's runners** the first workflow run took 14.5 min, including installs, the llama.cpp build and the model download. The grader-llm label accuracy came out at 0.873 there against 0.864 here: one held-out answer graded differently, because llama.cpp's arithmetic differs slightly between CPUs. Every other metric was identical. That is why the minimums sit a few answers below the measured values.

## Feature 29: reviewer overrides monitored per grading model

`cyberai_eval/override_monitor_eval.py` (report: `reports/override-monitoring.md`).

**Before.** Review decisions gave one override rate for the whole system (`GET /review/metrics`). Three things share that number:
- the rules;
- the local model;
- the injection guard, whose grades are always overridden because a flagged answer goes to a human with the label `unknown`.

A model that got worse could hide behind the others, and nothing alerted.

**After.**
- Every grade made by the local model records which model file produced it (`grade_provenance`).
- Each review decision increments `cyberai_review_decisions_total{model, ai_label, decision}`.
- `GET /review/metrics` adds `override_rate_by_model`.
- Prometheus records the 7-day override rate per model and has two alerts, both unit-tested with promtool in CI:
  - `CyberAIGraderOverrideRateHigh`: above 35% with at least 20 decisions in the week;
  - `CyberAIGraderOverrideRateRising`: 1.5 times the previous 4 weeks.
- Grafana shows the rate and the decisions per day.

**Measured.** The 118 held-out answers were replayed through the API, and a reviewer who knows the true label reviewed every grade. For every model the rate on `/metrics` equals its error rate measured directly from the same grades:

| Arm | Model | Grades | Error rate (direct) | Override rate (`/metrics`) |
|---|---|---|---|---|
| rules only | rules | 113 | 23.0% | 23.0% |
| rules only | injection guard | 5 | 100% | 100% |
| production cascade | qwen2.5-1.5b q4_k_m | 61 | 6.6% | 6.6% |
| production cascade | rules | 52 | 13.5% | 13.5% |
| production cascade | injection guard | 5 | 100% | 100% |

The old single number for the cascade would have been 13.6% (16 of 118). The breakdown shows the local model at 6.6% on the answers it actually grades, and the rules, which take the easy confident cases, at 13.5%. Recording the decision adds nothing measurable: the median `POST /review` was 12.5 ms in both arms.

**Limits.** The reviewer here is simulated from the gold labels and reviews every grade. In production, reviewers see mostly low-confidence grades (feature 17), so live override rates will be higher than these error rates. The alert thresholds are a starting point and need tuning on real traffic.

## Feature 30: shadow grading of a challenger model

`cyberai_eval/shadow_eval.py` (report: `reports/shadow.json`).

**Before.** The only way to try another grading model was to switch production to it, or to run an offline evaluation on a fixed set. Neither shows how the model would grade the answers users actually give.

**After.**
- **What it does.** With `SHADOW_GRADER_MODEL_FILE` (or `_PATH`), a challenger model grades each answer the production model graded. It runs in a background thread after the response has been sent, and its grade is stored next to the production grade, never shown.
- **What it reports.** `GET /review/shadow` reports how often the two agree, and both models' accuracy on the answers a reviewer has decided. `cyberai_shadow_grades_total` counts the comparisons.
- **Controls.** `SHADOW_SAMPLE_RATE` limits the share of answers shadow-graded, `SHADOW_THREADS` its CPU threads and `SHADOW_QUEUE_SIZE` the backlog. Grades beyond the backlog are dropped and counted, so production is never held up waiting for the challenger.

**Measured.** The 118 held-out answers were replayed through the production cascade, with q4_k_m in production and q5_k_m as the challenger, then reviewed by a reviewer who knows the true label. Run on one 4-vCPU machine:

| | Shadow off | Shadow on |
|---|---|---|
| `POST /answer` median / p95 | 2.34 s / 3.65 s | 3.46 s / 5.74 s |
| Replay time (118 answers) | 194 s | 276 s (challenger done after 469 s) |
| Answers graded by the production model | 61 | 61 |
| Challenger agreed with production | – | 60 of 61 (98.4%); one `no` → `unknown` |
| Accuracy on the reviewed answers | – | production 93.4%, challenger 93.4% |
| Shadow grades dropped | – | 0 |

On this data the q5 challenger is no better than q4. It is larger and slower, so the measurement says to keep q4. That is the kind of decision the comparison is for.

**Cost.** Production answers were unchanged; shadow grading only adds latency. On 4 vCPUs the challenger competes with production for the same cores, which made the median 1.1 s slower (+48%). On a server, give the challenger its own cores or sample a share of answers. Shadow grading is off unless a challenger is configured.

## Feature 31: one search state for every API instance

`cyberai_eval/shared_index_eval.py` (reports: `reports/shared-index-*.json`).

**Before.** Each API process built its search index from the database the first time a tenant searched, and kept it. Another instance never noticed a change:
- documents uploaded through one instance were invisible to the others;
- deleted documents kept being returned by any instance that had loaded them;
- this stayed so until a restart.

**After.**
- **Index versions.** Adding or deleting a document increments the tenant's index version in the database, in the same transaction. Every search reads the version first and reloads the index when it changed, so an instance is never behind the database.
- **pgvector.** With `VECTOR_STORE=pgvector` (Postgres with the pgvector extension), the chunk embeddings live in Postgres. Dense search runs there (`<#>` inner product, exact), and instances no longer hold every vector in memory.
- **Testing.** The pgvector store is tested against the in-memory one in CI, with a pgvector service container.

**Measured.** Two API processes, A and B, each had its own data directory, as on two machines, and shared one Postgres database:
- 6 held-out documents were uploaded through A, and B was searched right after each upload;
- 60 searches were sent to both;
- a third instance, C, was started after the uploads (so it had them loaded with either code), then the documents were deleted through A and C was searched.

| | Before | After (in memory) | After (pgvector) |
|---|---|---|---|
| uploads to A that B finds | **0%** | **100%** | **100%** |
| deleted documents C still returns | **100%** | **0%** | **0%** |
| searches where B returns exactly A's top 5 | none (B has nothing) | **100%** | **100%** |
| B's median search | 4.8 ms (empty index) | 145 ms | 146 ms |
| B's memory | 121 MB (no models loaded) | 437 MB | 437 MB |

Before, B answered in 5 ms because its index was empty. After, B does the full hybrid search with reranking, like A. The version check is one indexed lookup per search, and pgvector search took the same time as the in-memory search.

**Not shown.** With 6 documents the vectors are a few megabytes, so pgvector's memory saving does not show here. It grows with the corpus, about 1.5 KB per chunk per instance (384 float32s), and was not measured at scale.

## Feature 33: model caches shared through Redis

`cyberai_eval/shared_cache_eval.py` (report: `reports/shared-cache.json`).

**Before.** The embedding, reranker and grade caches of feature 23 lived inside each process. A second API process, a worker, or the same process after a restart computed every vector and score again.

**After.**
- **Two layers.** With `CACHE_BACKEND=redis` (on in docker-compose), each in-process cache sits in front of a cache in Redis that every process shares.
- **Keys.** Keys carry the model that produced the value, so a new embedding or reranker model never reads the old model's vectors. The grade key also covers the grader's pinned revision and prompt.
- **Values.** Values are float32 bytes or JSON, never pickled, and expire after `SHARED_CACHE_TTL` (7 days).
- **Outages.** If Redis is unreachable, a lookup counts as a miss and the model is called, so an outage slows requests but never fails them.

**Measured.** Each instance was a fresh process that ran the CI retrieval benchmark: it indexed 60 documents and answered 480 questions with hybrid search and reranking. Models were loaded before timing. The runs were sequential on an otherwise idle 4-vCPU machine:

| Run | Time | Passages embedded | Reranker pairs scored | Recall@5 |
|---|---|---|---|---|
| in-process cache, instance A | 26.0 s | 1,198 | 4,552 | 0.925 |
| in-process cache, instance B | 27.1 s | 1,198 | 4,552 | 0.925 |
| Redis, instance A (cold, writes) | 26.2 s | 1,198 | 4,552 | 0.925 |
| Redis, instance B | **0.51 s** | **0** | **0** | 0.925 |

- **Second instance.** Instance B repeated all of A's model work with the in-process cache. With Redis it did none, and finished 53 times faster.
- **Cost of writing.** Writing to Redis cost A 0.2 s (under 1%).
- **Results.** Identical in all four runs.
- **Size.** Redis held 4,821 entries in 3.6 MB.

**Limits.** This is the best case: B repeats exactly A's work. The benefit in practice depends on how much model work instances repeat:
- several replicas serving one tenant;
- a restart;
- re-drafting the same answers;
- a worker indexing a document the API has already embedded.

Instance B's 0.51 s includes every Redis lookup; lookups are batched with MGET, one per call.

## Feature 34: parse workers without a shared disk

`cyberai_eval/worker_eval.py` (report: `reports/workers.json`).

**Before.** With `JOB_QUEUE=rq` (feature 23), the job told the worker where the encrypted upload was on disk. The worker had to mount the API's data volume, so workers could only run on the API's machine, or behind a network file system.

**After.**
- **The upload travels with the job.** The job carries the upload's ciphertext through Redis (`JOB_PAYLOAD=redis`, the default). The payload expires after `JOB_PAYLOAD_TTL` and is deleted when the job ends. A worker needs Redis, the database and the API's `DATA_ENCRYPTION_KEY`, nothing else.
- **Clear failure without the key.** A worker without the key now fails the job with "Worker has no encryption key". Before, it generated a development key that could never decrypt the file.
- **Monitoring.** Queue depth and listening workers are on `/metrics`. Two alerts cover them, unit-tested with promtool in CI: a backlog over 20 for 15 minutes, and jobs queued with no worker. Grafana has a panel for both.
- **Fallback.** `JOB_PAYLOAD=volume` keeps the old behaviour.

**Measured.** An API and one RQ worker ran as separate processes with Redis and one database. Each arm uploaded 8 scanned PDFs (two OCR pages, 540 KB each) in the background and followed every job to the end:

| Arm | Jobs done | Upload request median | Upload to done, median | Payload in Redis |
|---|---|---|---|---|
| before: worker shares the API's disk | 8 / 8 | 24 ms | 12.8 s | none |
| before: worker on its own disk | **0 / 8** ("Stored upload unreadable") | 14 ms | – | none |
| after: worker on its own disk | **8 / 8** | 15 ms | 12.1 s | 720 KB, deleted after each job |

Sending the file through Redis costs nothing measurable, because OCR takes the time. The payload is the encrypted file: Fernet's base64 makes it 4/3 of the PDF's size. With the default 20 MB upload limit a payload stays well under Redis's 512 MB value limit. Uploads queued at the same time add up in Redis memory until workers take them. These are single runs on 4 vCPUs.

## Feature 35: several API processes per container

`cyberai_eval/scale_eval.py` (report: `reports/scaling.json`).

**Before.** The image started a single uvicorn process. Python's GIL limits it: the request handling around the models runs one thread at a time, so one process cannot keep 4 cores busy. Running more processes with plain `uvicorn --workers N` broke three things:
- `/metrics` showed only the counters of whichever process answered the scrape.
- Each process gave the embedding and reranker models every core, so the processes oversubscribed the CPUs.
- With `JOB_QUEUE=thread`, a process restarting its job pool marked a sibling's running parse jobs as failed.

**After.**
- **Launcher.** `python -m app.serve` (now the image's command) starts `WEB_CONCURRENCY` processes.
- **Metrics.** Before the processes start, it points `PROMETHEUS_MULTIPROC_DIR` at an emptied folder, so `/metrics` adds every process's counters and histograms together. The queue gauges are combined with max.
- **Threads.** The models get the cores divided between the processes; `MODEL_THREADS` overrides this.
- **Jobs.** In thread mode with several processes, no process marks another's jobs as failed.

Everything else the processes share already lives outside them:
- the database, with the versioned index of feature 31;
- Redis, for rate limits, the model caches of feature 33 and the parse queue of feature 34.

**Measured.** 220 distinct searches (hybrid with reranking, caches off), 8 at a time, against four held-out documents, on 4 vCPUs. Every process was warmed up first.

| Arm | Processes | Searches/s | Median | p95 | Searches counted on `/metrics` |
|---|---|---|---|---|---|
| `app.serve` (= before, one process) | 1 | 7.0 | 1,097 ms | 1,384 ms | 100% |
| plain `uvicorn --workers 2` (before) | 2 | 10.1 | 704 ms | 1,301 ms | **50.4%** |
| `app.serve` | 2 | 10.4 | 693 ms | 1,126 ms | 100% |
| `app.serve` | 4 | **14.7** | **337 ms** | 1,092 ms | 100% |

Four processes serve 2.1 times the searches of one on the same 4 cores, with no errors and every request counted. The cost is memory: each process loads its own copy of the models, which is about 0.44 GB with the search models (measured for feature 31). The 1.5B grader adds about 1.8 GB per process (measured for feature 24). On a machine with little memory, keep fewer processes, or run more containers behind a load balancer. These are single runs.

## Feature 36: experiment tracking, a model registry and a reproducible pipeline

`cyberai_eval/tracking.py`, `cyberai_eval/registry.py`, `dvc.yaml`.

**Before.**
- **Reports.** An evaluation wrote `reports/*.json` over the previous one. Which commit, dataset and model file produced a number lived in commit messages and README prose.
- **Grader choice.** The grader in production was whatever the `GRADER_*` settings said where it was deployed.
- **Rerunning.** Nothing said which results were out of date after a change, so the whole evaluation had to be run again to find out.

**After.**
- **MLflow tracking.** `--track` on `cyberai_eval.run` and `cyberai_eval.finetune` (or setting `MLFLOW_TRACKING_URI`) records each run with:
  - its git commit;
  - content hashes of the synthetic corpus and both answer sets;
  - the grader file, pinned revision and prompt;
  - the embedding and reranker models;
  - every numeric metric, and the report as an artifact.
- **Registry.** `cyberai_eval.registry` keeps the GGUF graders as registered versions (repository, file and pinned revision, or a path) with the aliases `champion`, `challenger` and `previous`:
  - `promote` makes the challenger the champion and keeps the old champion as `previous` for a rollback;
  - `env` prints the settings that serve the champion and shadow-grade the challenger (feature 30).
- **DVC pipeline.** `dvc.yaml` describes the dataset build, the CI evaluation and gate, and the fine-tuning steps. `dvc repro` reruns only the stages whose code, data or settings changed, and `dvc.lock` records their hashes.
- **CI.** CI checks the DVC graph, runs its evaluation with tracking on and uploads the MLflow store with the report.

**Measured** on 4 vCPUs, with nothing else running:

| | Before | After |
|---|---|---|
| Rebuild the dataset and rerun the CI evaluation and gate | 105 s, by hand | `dvc repro gate-ci`: 105 s |
| Same again, nothing changed | 105 s (nothing tells you it is current) | **1 s**: every stage skipped |
| Only `thresholds.json` changed | 105 s | **1 s**: only the gate reruns |
| Lineage of a reported number | commit message | MLflow run: 166 metrics, 11 parameters (incl. 3 dataset hashes, grader revision), commit tag |
| Which grader is in production | settings where it is deployed | registry alias; `registry env` prints the settings |

- **Reproducible data.** Rebuilding the dataset from scratch gave byte-identical files: no git changes under `data/`.
- **Reproducible metrics.** The rebuilt evaluation's 164 non-timing values were identical to those of a separately tracked run.
- **Registry round trip.** q4_k_m (champion) and q5_k_m (challenger) were registered, `env` printed both, and `promote` swapped them and kept q4_k_m as `previous`. This only exercised the mechanism: feature 30 measured q5 as no better, so q4 stays the real champion.

**Finding.** The first "nothing changed" rerun took 105 s, not 1 s. Running a stage writes `__pycache__` files into the code folders it depends on, which changed their hashes. `.dvcignore` now excludes byte code.

**Not run.** The fine-tuning stages are in the pipeline but were not reproduced through it: each takes hours on CPU (feature 24). `dvc status` lists them as never run. Tracking and the registry are optional (`requirements-tracking.txt`); nothing in the API depends on them.

## Feature 37: reviewers' corrections as training data

`cyberai_eval/finetune.py` (`--reviewed`, `--base`), `cyberai_eval/feedback_eval.py` (report: `reports/feedback.json`).

**Before.** Reviewers' accept and override decisions (feature 17) were stored and counted (feature 29), but nothing turned them into training data. The fine-tuned grader (feature 24) only ever learned from the teacher's synthetic labels.

**After.**
- **Reviewed examples.** `finetune build --reviewed labelled.jsonl` reads the export of `GET /review/labelled.jsonl` and adds every decision as a training example. An accepted grade keeps its label. An overridden grade takes the reviewer's label and is repeated 3 times, because it is exactly what the grader got wrong. Reviewed answers for held-out questions can be excluded, so the evaluation stays clean.
- **Continuing from the current grader.** `finetune train --base <merged model>` continues the LoRA training from the grader in production instead of starting again from the base model. A replay sample of the original training data goes with the reviews, so the grader does not forget what it knew.
- **Promotion.** The retrained grader is a candidate, not a replacement. It goes through the registry as `challenger` (feature 36), shadow grading (feature 30) and the model gate (feature 28), and is promoted only if it beats the champion.

**Measured.** A 2-fold experiment on the 118 hand-written held-out answers, split by control, so that no question is in both folds (59 and 59).
1. The current fine-tuned 0.5B grader graded one fold.
2. A simulated reviewer who knows the true label accepted its right grades and overrode the wrong ones: 12 and 10 overrides.
3. Training continued from that grader for 30 steps (2 epochs, learning rate 1e-4).
4. The other fold, which neither the grader nor the training had seen, was graded before and after.

A control arm trained the same number of steps on the replay sample alone. This separates the effect of the corrections from the effect of more training.

| Label accuracy on the unseen fold | Fold 1 | Fold 2 | Pooled (118) |
|---|---|---|---|
| before: current fine-tuned grader | 0.831 | 0.797 | **0.814** |
| more training without reviews (control) | 0.780 | 0.763 | 0.771 |
| more training with the reviews (after) | **0.847** | 0.780 | **0.814** |

- Macro-F1 after training: 0.764 / 0.728 with the reviews, 0.735 / 0.706 without.
- One output of 59 was unparseable in fold 1 with the reviews; all other runs produced 100% valid output.
- Each training run took about 27.5 min on 4 vCPUs.

**What this shows.**
- **Against the control.** The corrections help: training with them scored 4.2 points higher, pooled, than the same amount of training without them, and was higher in both folds.
- **Against the current grader.** Retraining did not improve it. Pooled accuracy was unchanged at 0.814: one fold rose by one answer and the other fell by one. Continuing to train on the replay data alone made the grader worse, and the reviews only made up for that.
- **Decision.** With about 60 reviewed answers, a retrained grader is not better than the one in production, so it is not registered as a challenger. The gate (feature 28) and shadow grading (feature 30) would stop it anyway. What this feature adds is the path: once more reviews accumulate, the same commands produce a candidate, and those checks decide.

**Limits.**
- **Simulated reviewer.** The reviewer is simulated from the gold labels, so this is the best case: real reviewers sometimes disagree, and wrong overrides would teach wrong labels.
- **Small folds.** Each fold has 59 answers, so one answer is 1.7 points. A difference of one or two answers is within noise. A single seed was run.
**On GitHub's runners** the first workflow run took 14.5 min, including installs, the llama.cpp build and the model download. The grader-llm label accuracy came out at 0.873 there against 0.864 here: one held-out answer graded differently, because llama.cpp's arithmetic differs slightly between CPUs. Every other metric was identical. That is why the minimums sit a few answers below the measured values.

## Feature 32: models built into the image

`api/Dockerfile` (target `app-models`), `api/app/fetch_models.py`, `cyberai_eval/image_eval.py` (report: `reports/image.json`).

**Before.**
- **Downloads at run time.** The image held no models. Each container downloaded the embedding model, reranker, NLI model, injection classifier and the GGUF grader from Hugging Face the first time it needed them.
- **Unpinned grader.** The grader was fetched at whatever revision the repository had then.
- **No grader in the image.** The image could not run the LLM grader at all: llama.cpp was not installed.
- **No network.** Without access to Hugging Face, every feature that needs a model quietly fell back.

**After.**
- **`INSTALL_LLM=1`** compiles llama.cpp for a portable x86-64 target (`GGML_NATIVE=OFF`).
- **The `app-models` target** runs `python -m app.fetch_models` at build time. It puts every enabled model into `/models` and sets `HF_HUB_OFFLINE=1`.
- **Pinned grader.** The grader is downloaded at the pinned commit `GRADER_MODEL_REVISION`, the revision the evaluations used.
- **Compose.** `API_TARGET=app-models` selects this image for the API and the worker.

**Measured.** Both targets were built with `INSTALL_LLM=1`. Each was started twice, once with network access and once with `--network none`. In each container the script:
- uploaded a policy;
- searched it (hybrid with reranking);
- graded one held-out answer. The rules are unsure of that answer (confidence 0.55), so the cascade sends it to the local LLM. Its correct label is *partial*.

These are first requests on a fresh container, single runs on 4 vCPUs.

| | `app`, network (before) | `app`, no network (before) | `app-models`, network | `app-models`, no network |
|---|---|---|---|---|
| Image size | 2,169 MB | 2,169 MB | 6,965 MB | 6,965 MB |
| First upload | 8.5 s | 42.6 s | 3.5 s | 3.5 s |
| First search | 4.2 s, 2 results | 39.1 s, **1 result** | 0.3 s, 2 results | 0.3 s, 2 results |
| First grade | 27.0 s, local LLM: partial | 23.2 s, **rules: yes (wrong)** | 18.5 s, local LLM: partial | 14.7 s, local LLM: partial |
| Error or "unavailable" lines in the log | 0 | 17 | 0 | 0 |

- **No network, before.** Without the models, the container still answered every request with status 200. The downloads failed after timeouts, search lost results, and the grade silently came from the rules and was wrong. Nothing but the log showed it.
- **After.** The container behaves the same with and without network. The first upload and search no longer wait for downloads.
- **First grade.** It still takes 15–19 s, because the 1 GB grader is loaded into memory on first use. Later requests are fast: every arm's second search took 0.1 s.

**Costs.**
- **Size.** The image is 4.8 GB larger.
- **Build time.** Fetching the models adds 137 s to the build. The `app` build itself took 354 s, mostly compiling llama.cpp.
- **Updates.** A model update now needs a new image.

**How it was built.** The builds in this measurement went through a TLS-intercepting proxy, so `image_eval.py --ca-cert/--proxy` added the proxy's CA in a temporary copy of the Dockerfile. The committed Dockerfile has no such layer. Download times through that proxy are not representative of a normal network.
