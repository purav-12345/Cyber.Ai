# Brightwater Logistics Information Security Policy

Version 2.0 (approved) | Owner: Chief Information Security Officer | Classification: Internal

> Demo document for Cyber.AI. Brightwater Logistics is a fictional company. This is the
> revised version of the draft policy (brightwater-logistics-flawed-policy), written to show
> how the assessment changes when controls are in place. Compare the two versions.

## 1. Purpose and Scope

This policy describes how Brightwater Logistics protects its warehouse, transport and
customer systems. It applies to all staff, contractors and suppliers with access to company
systems. The Chief Information Security Officer owns this policy and reviews it every year.

## 2. Security Framework and Compliance

- Brightwater Logistics follows the NIST Cybersecurity Framework 2.0 and aligns its controls
  with ISO/IEC 27001:2022 Annex A.
- Applicable regulations are identified and tracked in a compliance register: GDPR for the
  personal data of customers in the EU, and PCI DSS for card payments at the depots.
- An external auditor performs an annual ISO 27001 audit, and internal audit reviews two
  security domains every quarter.
- Security awareness training is mandatory for all staff and contractors at induction and
  every year, with quarterly phishing simulations.

## 3. Authentication and Passwords

- Multi-factor authentication is required for all remote access, email, cloud consoles and
  every administrator and privileged account.
- The password policy requires at least 14 characters, blocks known breached passwords and
  requires passwords to be stored only in the approved password manager.
- Every user has a named account. Shared and generic accounts are prohibited.
- Service account credentials are stored in the secrets vault and rotated every 90 days.
- Business applications use single sign-on through the identity provider, with a session
  timeout of 15 minutes of inactivity.

## 4. Identity and Access Management

- Access is granted on the principle of least privilege using defined roles for each job.
- Managers review user access rights every quarter, and the review is recorded.
- Access is removed on the last working day when staff leave, and within two days when
  staff change roles, through the HR leaver and mover process.
- Privileged access is managed through a privileged access management tool with just-in-time
  elevation, session recording and approval for each request.

## 5. Network Security

- Firewalls protect every site with a default-deny rule base; every allowed rule has an owner
  and is reviewed every six months.
- The network is segmented: warehouse scanners, office computers, payment systems and
  servers are on separate network segments, and the payment segment is isolated.
- An intrusion detection and prevention system monitors network traffic at the internet edge
  and between segments.
- All data transmitted over networks is encrypted with TLS 1.2 or later, and remote access
  uses the company VPN with encryption. File transfers use SFTP.

## 6. Data Protection

- Data is classified as Public, Internal, Confidential or Restricted, with handling rules for
  each level.
- Sensitive data is encrypted at rest on servers, laptops and removable media; laptops use
  full-disk encryption.
- Data loss prevention controls monitor email, web uploads and USB devices and block
  Restricted data from leaving the organisation.
- Data retention periods are defined for each record type, and data is securely disposed of
  with certified destruction when the retention period ends.

## 7. Cloud Security

- Cloud resources are configured against the CIS benchmark baseline and continuously checked
  by a cloud security posture management tool.
- The shared responsibility model is documented for each cloud provider, listing which
  controls Brightwater operates and which the provider operates.
- Data stored in the cloud is encrypted with customer-managed keys in the cloud key
  management service.
- Cloud administrative accounts are restricted to the platform team, and the root account is
  protected with hardware-key MFA and used only for break-glass access.

## 8. Application Security

- Software is developed under a secure software development lifecycle with security
  requirements defined for every project.
- All code is peer reviewed and scanned with static analysis and dependency scanning before
  deployment.
- Applications are penetration tested by an independent firm before major releases and at
  least annually.
- APIs and web applications validate all input and are protected by a web application
  firewall.

## 9. Logging and Monitoring

- Security logs from all critical systems are collected centrally in the SIEM.
- The security operations team monitors logs around the clock and reviews every alert.
- Log retention is defined as 13 months, and logs are protected from tampering in
  write-once storage.
- Endpoint detection and response is deployed on all workstations and servers.

## 10. Vulnerability and Patch Management

- All systems are scanned for vulnerabilities every week with an authenticated scanner.
- Patches are applied within defined timeframes by severity: critical within 7 days, high
  within 14 days and others within 30 days.
- Vulnerabilities are prioritised using CVSS severity together with threat intelligence such
  as the CISA Known Exploited Vulnerabilities catalogue and EPSS scores.
- An up-to-date asset inventory of hardware, software and cloud resources is maintained
  automatically and reconciled every month.

## 11. Incident Response

- A documented incident response plan defines roles for the incident lead, communications,
  legal and technical responders.
- The plan defines phases for detection, containment, eradication and recovery, followed by a
  lessons-learned review.
- Incidents are reported to regulators within 72 hours where GDPR requires it, and affected
  customers are notified without undue delay.
- The incident response plan is tested through tabletop exercises twice a year and a
  technical simulation every year.

## 12. Backup, Recovery and Business Continuity

- Backups are performed daily and stored offline and immutably, with one copy separate from
  the production credentials.
- Backup restores are tested every quarter, and the results are recorded.
- Recovery time objectives and recovery point objectives are defined for each critical
  system: the warehouse management system has an RTO of 4 hours and an RPO of 1 hour.
- A business continuity plan covers the loss of a depot, a data centre or key staff, and it
  is exercised every year.

## 13. Physical Security

- Physical access to offices, depots and the server room is controlled with key cards, and
  every entry is logged. The data centre perimeter has locked doors and a staffed reception.
- Visitor management: visitors are registered at reception, wear a visitor badge and are
  escorted in secure areas.
- Environmental controls in the server room include fire suppression, an uninterruptible
  power supply and a generator, with temperature and humidity monitoring.
- Surveillance: CCTV covers entrances, loading bays and the server room, and recordings are
  kept for 30 days.
