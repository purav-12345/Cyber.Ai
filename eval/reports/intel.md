# Threat feed tailored to the technology stack

Window 2025-12-01 to 2026-11-30 (52.1 weeks).

## Alert volume

Unfiltered: 6.6 KEV additions, 1126 NVD CVEs with CVSS >= 7 and 2219 NVD CVEs in total per week.

| Stack | Products | KEV alerts / week | Weeks with a KEV alert | CVSS >= 7 CVE alerts / week |
|---|---|---|---|---|
| illustrative (FortiGate, Jira, Windows Server 2019) | 3 | 0.36 | 13 | 23.2 |
| berkeley-mssnd | 4 | 0.73 | 22 | 94.0 |
| case-irp | 1 | 0.35 | 12 | 52.1 |
| epa-cio-2150 | 2 | 0.08 | 3 | 0.0 |
| gitlab-controlled-docs | 2 | 0.08 | 4 | 1.4 |
| gitlab-data-classification | 3 | 0.08 | 4 | 1.4 |
| gitlab-incident-response | 3 | 0.08 | 4 | 1.7 |
| gitlab-password-guidelines | 9 | 0.88 | 24 | 104.3 |
| gitlab-security | 2 | 0.08 | 4 | 1.4 |
| gitlab-vuln-management | 2 | 0.08 | 4 | 1.4 |
| londonmet-itsp | 1 | 0.00 | 0 | 0.2 |
| michigan-1340 | 1 | 0.00 | 0 | 0.0 |
| oregon-plan | 2 | 0.02 | 1 | 0.9 |
| wright-irp | 3 | 0.67 | 21 | 87.2 |

Median over stacks: 0.08 KEV and 1.4 CVE alerts per week. Matching one stack against a year of feeds takes 490 ms.

## Matching accuracy

* Product recognition on 18047 NVD descriptions whose CPE data names a catalogue product: precision 90.0%, recall 74.1%. Most missed: windows-server (3530), android (714), m365 (708), windows (513), rhel (260), elasticsearch (92), sharepoint (42), openssl (41).
* KEV vendor/product names vs NVD CPE data, on 346 KEV entries: precision 89.6%, recall 84.7%. Used only until NVD analyses a new KEV entry.

## Stacks from real documents

13 of 31 real policy documents name at least one catalogue product (2.7 on average). Most common: gitlab (6), slack (6), windows (5), linux (3), active-directory (3), macos (2), rdp (1), aws (1), zoom (1), android (1), google-workspace (1), okta (1).

## Vendor advisories (current snapshot)

1100 advisories (sec.cloudapps.cisco.com: 50, api.msrc.microsoft.com: 1000, filestore.fortinet.com: 50); median 8.0 matched per stack.
