# Highland Technologies Information Security Policy

Version 2.8 | Owner: Information Security Officer | Classification: Internal

## Purpose

This policy defines how Highland Technologies protects its information assets, systems and people from security threats. It applies to all software operations of Highland Technologies.

## Scope

This policy applies to all employees, contractors, consultants and third parties with access to Highland Technologies information or systems, regardless of location.

## 3. Access Control

The following requirements support the confidentiality, integrity and availability of Highland Technologies information.

- Access is reviewed when an audit requires it.
- Many staff have local administrator rights on their workstations and servers.
- Joiner, mover and leaver processes are automated so that access is provisioned and revoked in line with HR records.
- Access to systems is granted on a least-privilege, need-to-know basis using role-based access control, and requires approval from the data owner.

## 4. Software Development Security

System owners are responsible for ensuring that the requirements in this section are met.

- Web applications are protected by a managed WAF and validate all inputs against allow-lists.

Any deviation from these requirements requires a documented risk acceptance.

## 5. Facility Access

The following requirements support the confidentiality, integrity and availability of Highland Technologies information.

- Environmental controls protect critical equipment against fire, flooding, overheating and power loss.
- Reception monitors the main entrance when staffed.
- All visitors sign in, wear a visible badge and are escorted at all times in secure areas.
- CCTV covers entrances, server rooms and other sensitive areas, with recordings retained for 30 days.

Any deviation from these requirements requires a documented risk acceptance.

## 6. Authentication

The controls below apply to all employees, contractors and third parties who use Highland Technologies systems.

- Users are encouraged to choose strong passwords; length requirements apply to new accounts only.
- MFA is enabled for administrator accounts; standard users and contractors currently sign in with a password only.
- Single sign-on covers the main business applications, while several departmental tools keep local logins.

Any deviation from these requirements requires a documented risk acceptance.

## 7. Network Protection

The following requirements support the confidentiality, integrity and availability of Highland Technologies information.

- All devices currently share a single flat network; segmentation has been identified as future work.
- All data transmitted over public or untrusted networks must be encrypted using TLS 1.2 or higher; remote access is permitted only through the corporate VPN or zero-trust gateway.
- Firewall rule sets follow least privilege, are change-controlled and are reviewed at least twice a year to remove unused rules.
- IDS is enabled in monitor-only mode at the perimeter; branch offices are not covered.

## 8. Security Incident Management

The following requirements support the confidentiality, integrity and availability of Highland Technologies information.

- The incident response plan assigns an incident commander and named responders, and is reviewed every year.
- The incident response process follows defined phases: preparation, detection and analysis, containment, eradication, recovery and post-incident review.
- Legal counsel is engaged in every significant incident to meet regulatory and contractual notification deadlines.

## 9. Patch Management

The following requirements support the confidentiality, integrity and availability of Highland Technologies information.

- Threat intelligence about active exploitation is used to prioritise remediation.
- Patch management timelines are defined by severity, and compliance with them is reported monthly.
- Vulnerability scans run automatically on a defined schedule and results are tracked in a central register.
- The inventory was compiled during the last audit.

Exceptions to this section must be approved by the Information Security Officer and recorded.

## 10. Compliance

System owners are responsible for ensuring that the requirements in this section are met.

- Legal and compliance maintain a register of applicable laws and regulations, including GDPR, HIPAA and PCI DSS, with an owner for each obligation.
- Controls for the cloud platform reference ISO 27001; the rest of the organisation has no formal framework.
- Compliance with this policy is audited at least annually, and findings are tracked to closure by the risk committee.

## 11. Cloud Computing Standard

This section sets out the requirements that apply to Highland Technologies systems and information.

- Cloud administrator privileges are time-bound and approved through a privileged access workflow.
- Cloud accounts are configured according to CIS benchmarks, and a cloud security posture management tool continuously checks for misconfigurations.
- Customer data in the cloud is encrypted with customer-managed keys whose access is restricted and logged.
- Responsibilities are understood for the main infrastructure provider; SaaS tools are not assessed.

Exceptions to this section must be approved by the Information Security Officer and recorded.

## 12. Backup and Recovery

This section sets out the requirements that apply to Highland Technologies systems and information.

- The file server is backed up weekly to a disk in the same room.
- Backup restores are tested regularly to verify integrity and recovery times.
- Continuity plans are maintained for each critical business process and tested every year.

## 13. Data Security and Classification

The controls below apply to all employees, contractors and third parties who use Highland Technologies systems.

- Encryption is used for sensitive files when staff remember to apply it.
- Data loss prevention (DLP) controls monitor email, web uploads and endpoints and block unauthorised transfer of restricted data.
- Customer records are treated as confidential; other data is not classified.

Any deviation from these requirements requires a documented risk acceptance.

## Enforcement

Violations of this policy may result in disciplinary action. This policy is reviewed annually by the policy owner.
