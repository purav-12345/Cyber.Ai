# Cedarpoint Law Partners Cybersecurity Policy

Version 4.8 | Owner: Head of IT | Classification: Internal

## Purpose

This policy defines how Cedarpoint Law Partners protects its information assets, systems and people from security threats. It applies to all legal services operations of Cedarpoint Law Partners.

## Scope

This policy applies to all employees, contractors, consultants and third parties with access to Cedarpoint Law Partners information or systems, regardless of location.

## 3. Authentication

This section sets out the requirements that apply to Cedarpoint Law Partners systems and information.

- Each account is uniquely attributable to one individual, and non-human credentials are managed through a central vault with rotation.
- Credentials are hashed with a modern, salted algorithm, and passwords must meet minimum length requirements checked against compromised-password lists.
- Centralised SSO is required for every new application, with session lifetimes and re-authentication defined by the identity team.
- All users must authenticate with a second factor, such as an authenticator app or hardware token, when accessing company systems remotely or with elevated rights.

## 4. Perimeter and Network Controls

The following requirements support the confidentiality, integrity and availability of Cedarpoint Law Partners information.

- Network connections carrying company data are encrypted end to end, and legacy protocols such as Telnet and FTP are disabled.
- Network traffic is monitored by an intrusion prevention system with signatures updated daily and alerts forwarded to the security operations team.
- Network segmentation and micro-segmentation are used to limit lateral movement between workloads of different sensitivity.
- Firewalls are deployed at all network boundaries with a default-deny rule base; every rule requires a documented business justification and is reviewed semi-annually.

Any deviation from these requirements requires a documented risk acceptance.

## 5. Compliance

The controls below apply to all employees, contractors and third parties who use Cedarpoint Law Partners systems.

- All employees and contractors complete security awareness training at onboarding and annually, including phishing simulations; completion is tracked.
- Compliance with this policy is audited at least annually, and findings are tracked to closure by the risk committee.
- Security controls are mapped to the NIST Cybersecurity Framework 2.0 and reviewed against it each year.
- Legal and compliance maintain a register of applicable laws and regulations, including GDPR, HIPAA and PCI DSS, with an owner for each obligation.

## 6. Application Security

The following requirements support the confidentiality, integrity and availability of Cedarpoint Law Partners information.

- Development teams follow the OWASP-based secure coding standard, and security requirements are defined for every new feature.
- Code is reviewed by a second engineer and scanned for vulnerabilities; critical findings prevent the release.
- Internet-facing applications are penetration tested by an independent firm at least annually and before major releases; findings are remediated within defined timelines.
- Web applications are protected by a managed WAF and validate all inputs against allow-lists.

## 7. Use of Cloud Services

System owners are responsible for ensuring that the requirements in this section are met.

- Administrative access to cloud platforms is granted through single sign-on roles with least privilege and is reviewed quarterly.
- Responsibilities between the organisation and its cloud and SaaS providers are defined in contracts and reviewed annually.
- Cloud accounts are configured according to CIS benchmarks, and a cloud security posture management tool continuously checks for misconfigurations.
- Customer data in the cloud is encrypted with customer-managed keys whose access is restricted and logged.

Any deviation from these requirements requires a documented risk acceptance.

## 8. Identity and Access Management

The controls below apply to all employees, contractors and third parties who use Cedarpoint Law Partners systems.

- Administrators use separate privileged accounts, and privileged sessions are brokered and recorded.
- User permissions are assigned through defined roles; access beyond a role requires documented approval.
- Accounts are disabled on the employee's last working day through an automated HR-driven process, and access is adjusted when staff change roles.
- Access recertification is performed at least every six months for all systems containing confidential data.

## 9. Data Protection

System owners are responsible for ensuring that the requirements in this section are met.

- All information is classified as Public, Internal, Confidential or Restricted, and each level has defined handling, storage and sharing rules.
- Media containing confidential data is wiped or physically destroyed before disposal, in line with NIST SP 800-88.
- Encryption at rest is mandatory for all storage containing sensitive information, with keys managed centrally.
- Data loss prevention (DLP) controls monitor email, web uploads and endpoints and block unauthorised transfer of restricted data.

## 10. Incident Handling Procedure

This section sets out the requirements that apply to Cedarpoint Law Partners systems and information.

- Each incident is triaged by severity, contained, eradicated and recovered according to documented procedures, followed by a lessons-learned review.
- The incident response plan is tested at least annually through tabletop exercises involving technical teams and executives, and the plan is updated with the lessons learned.
- Personal data breaches are reported to the relevant regulator within 72 hours and affected individuals are notified without undue delay where required.
- Roles and responsibilities for handling security incidents are documented in the incident response plan.

Any deviation from these requirements requires a documented risk acceptance.

## 11. Security Monitoring

The controls below apply to all employees, contractors and third parties who use Cedarpoint Law Partners systems.

- A security operations centre monitors alerts 24 hours a day, seven days a week, and investigates them according to defined playbooks.
- Endpoint detection and response (EDR) software is installed on all workstations and servers, with alerts monitored centrally.
- Authentication, administrative and security events from all critical systems are collected centrally and protected from tampering.
- Retention periods for audit logs are defined to meet legal and investigative requirements.

## 12. Business Continuity and Disaster Recovery

The controls below apply to all employees, contractors and third parties who use Cedarpoint Law Partners systems.

- The file server is backed up weekly to a disk in the same room.
- A business impact analysis defines recovery time objectives (RTO) and recovery point objectives (RPO) for every critical service.
- Continuity plans are maintained for each critical business process and tested every year.
- Recovery tests confirm that critical systems can be restored from backup at least twice a year.

## 13. Facility Access

The following requirements support the confidentiality, integrity and availability of Cedarpoint Law Partners information.

- All visitors sign in, wear a visible badge and are escorted at all times in secure areas.
- Physical access rights are granted by role and removed when no longer required.
- Surveillance cameras record access to secure areas and footage is reviewed after incidents.
- Equipment rooms have monitored climate control, UPS units and a gas-based fire suppression system.

## Enforcement

Violations of this policy may result in disciplinary action. This policy is reviewed annually by the policy owner.
