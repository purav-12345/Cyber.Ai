"""Control bank used to generate labelled synthetic policy documents and answers.

Each control belongs to one of the 12 domains in ``knowledge_base.json`` and has:

* ``question``  – the assessment question asked about it
* ``practice``  – a noun phrase used in answer templates
* ``subset``    – a narrower scope used for partial answers
* ``full``      – policy statements that fully implement the control
* ``partial``   – statements that implement it weakly or for part of the estate
* ``absent``    – statements that *mention* the topic but say it is not in place
                  (a keyword match would wrongly count these as coverage)
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Control:
    id: str
    domain: str
    question: str
    practice: str
    subset: str
    full: tuple[str, ...]
    partial: tuple[str, ...]
    absent: tuple[str, ...]


DOMAIN_TITLES: dict[str, tuple[str, ...]] = {
    "authentication": ("Authentication", "Authentication Standard", "User Authentication and Passwords"),
    "network_security": ("Network Security", "Network Protection", "Perimeter and Network Controls"),
    "compliance": ("Compliance", "Regulatory Compliance", "Governance, Risk and Compliance"),
    "application_security": ("Application Security", "Secure Development", "Software Development Security"),
    "cloud_security": ("Cloud Security", "Use of Cloud Services", "Cloud Computing Standard"),
    "identity_and_access_management": ("Access Control", "Identity and Access Management", "User Access Management"),
    "data_security": ("Data Protection", "Data Security and Classification", "Information Handling"),
    "incident_response": ("Incident Response", "Security Incident Management", "Incident Handling Procedure"),
    "security_monitoring_and_logging": ("Logging and Monitoring", "Security Monitoring", "Audit Logging"),
    "disaster_recovery_and_business_continuity": (
        "Business Continuity and Disaster Recovery",
        "Backup and Recovery",
        "Continuity Planning",
    ),
    "physical_security": ("Physical Security", "Physical and Environmental Security", "Facility Access"),
    "vulnerability_management": ("Vulnerability Management", "Patch Management", "Vulnerability and Patch Standard"),
}

DOMAINS: tuple[str, ...] = tuple(DOMAIN_TITLES)


def _c(id, domain, question, practice, subset, full, partial, absent) -> Control:
    return Control(id, domain, question, practice, subset, tuple(full), tuple(partial), tuple(absent))


CONTROLS: tuple[Control, ...] = (
    # ------------------------------------------------------------------ authentication
    _c(
        "AUTH-01",
        "authentication",
        "Is multi-factor authentication required for remote and privileged access?",
        "multi-factor authentication for remote and privileged access",
        "administrator accounts",
        [
            "Multi-factor authentication (MFA) is mandatory for all remote access, VPN connections and privileged accounts.",
            "All users must authenticate with a second factor, such as an authenticator app or hardware token, when accessing company systems remotely or with elevated rights.",
            "Access to email, VPN and administrative consoles requires two-factor authentication without exception.",
        ],
        [
            "MFA is enabled for administrator accounts; standard users and contractors currently sign in with a password only.",
            "Two-factor authentication should be used where the application supports it.",
        ],
        [
            "Multi-factor authentication is not currently enforced; a rollout is being considered for a future budget cycle.",
        ],
    ),
    _c(
        "AUTH-02",
        "authentication",
        "Is there a password policy defining length, complexity and storage requirements?",
        "a password policy with minimum length and secure storage",
        "new accounts",
        [
            "Passwords must be at least 14 characters long, must not appear in known breach lists and are stored only as salted hashes using an approved algorithm.",
            "The password standard requires passphrases of 12 or more characters, blocks commonly used passwords and prohibits storing credentials in plain text.",
            "Credentials are hashed with a modern, salted algorithm, and passwords must meet minimum length requirements checked against compromised-password lists.",
        ],
        [
            "Users are encouraged to choose strong passwords; length requirements apply to new accounts only.",
            "Passwords should be changed regularly, although no minimum length is enforced by all systems.",
        ],
        [
            "There is no formal password standard at present and individual teams decide their own rules.",
        ],
    ),
    _c(
        "AUTH-03",
        "authentication",
        "Are shared or generic accounts prohibited and service account credentials managed?",
        "a ban on shared accounts with managed service credentials",
        "production systems",
        [
            "Shared and generic user accounts are prohibited; every person uses an individually assigned account.",
            "Service account credentials are stored in an approved secrets vault, rotated automatically and never embedded in source code.",
            "Each account is uniquely attributable to one individual, and non-human credentials are managed through a central vault with rotation.",
        ],
        [
            "Shared accounts are discouraged but still used by some operations teams for legacy systems.",
            "Service account passwords for production systems are kept in a vault; other environments manage them informally.",
        ],
        [
            "Several teams currently share login credentials for convenience; no vault or rotation process exists yet.",
        ],
    ),
    _c(
        "AUTH-04",
        "authentication",
        "Are single sign-on and session timeouts used for business applications?",
        "single sign-on with enforced session timeouts",
        "the main business applications",
        [
            "All business applications are integrated with the corporate single sign-on (SSO) provider, and idle sessions are terminated after 15 minutes.",
            "Employees access SaaS and internal applications through SSO; sessions expire after a defined period of inactivity.",
            "Centralised SSO is required for every new application, with session lifetimes and re-authentication defined by the identity team.",
        ],
        [
            "Single sign-on covers the main business applications, while several departmental tools keep local logins.",
            "Session timeouts are configured on some systems at the discretion of the system owner.",
        ],
        [
            "Applications each maintain separate logins; single sign-on has not been implemented.",
        ],
    ),
    # ------------------------------------------------------------------ network security
    _c(
        "NET-01",
        "network_security",
        "Does the network security policy require firewalls with a default-deny rule base?",
        "firewalls with a default-deny rule base",
        "the internet perimeter",
        [
            "Firewalls are deployed at all network boundaries with a default-deny rule base; every rule requires a documented business justification and is reviewed semi-annually.",
            "All inbound and outbound traffic is filtered by stateful firewalls that deny traffic unless it is explicitly allowed by an approved rule.",
            "Firewall rule sets follow least privilege, are change-controlled and are reviewed at least twice a year to remove unused rules.",
        ],
        [
            "A firewall protects the internet perimeter; internal traffic between offices is not filtered.",
            "Firewall rules are added on request and have not been reviewed since the initial installation.",
        ],
        [
            "The office network connects directly to the internet router; a dedicated firewall is not currently in place.",
        ],
    ),
    _c(
        "NET-02",
        "network_security",
        "Is the network segmented to separate sensitive systems from general user networks?",
        "network segmentation separating sensitive systems",
        "the payment environment",
        [
            "The network is segmented into security zones; production, corporate, guest and management networks are isolated with access controlled between them.",
            "Systems processing sensitive data are placed in dedicated segments, and traffic between segments is restricted to approved flows.",
            "Network segmentation and micro-segmentation are used to limit lateral movement between workloads of different sensitivity.",
        ],
        [
            "The payment environment is separated from the rest of the network; all other systems share a flat network.",
            "Guest Wi-Fi is isolated, but servers and workstations are on the same network segment.",
        ],
        [
            "All devices currently share a single flat network; segmentation has been identified as future work.",
        ],
    ),
    _c(
        "NET-03",
        "network_security",
        "Are intrusion detection or prevention systems used to monitor network traffic?",
        "intrusion detection and prevention monitoring",
        "the data centre uplink",
        [
            "Intrusion detection and prevention systems (IDS/IPS) inspect traffic at network boundaries, and alerts are triaged by the security team around the clock.",
            "Network traffic is monitored by an intrusion prevention system with signatures updated daily and alerts forwarded to the security operations team.",
            "Network detection and response sensors analyse east-west and north-south traffic for malicious activity.",
        ],
        [
            "An intrusion detection system monitors the data centre uplink, but alerts are reviewed only when time permits.",
            "IDS is enabled in monitor-only mode at the perimeter; branch offices are not covered.",
        ],
        [
            "The organisation does not currently operate an intrusion detection system; this is planned for next year.",
        ],
    ),
    _c(
        "NET-04",
        "network_security",
        "Is encryption required for data transmitted over networks and for remote access?",
        "encryption of data in transit and secure remote access",
        "external websites",
        [
            "All data transmitted over public or untrusted networks must be encrypted using TLS 1.2 or higher; remote access is permitted only through the corporate VPN or zero-trust gateway.",
            "Network connections carrying company data are encrypted end to end, and legacy protocols such as Telnet and FTP are disabled.",
            "Encryption in transit is mandatory for internal and external services, with certificates managed centrally.",
        ],
        [
            "External websites use HTTPS; internal applications may still use unencrypted HTTP.",
            "Remote access is available through a VPN, though some vendors connect using direct remote desktop.",
        ],
        [
            "Internal traffic is not encrypted, and remote staff connect through remote desktop exposed to the internet.",
        ],
    ),
    # ------------------------------------------------------------------ compliance
    _c(
        "COMP-01",
        "compliance",
        "Does the organisation follow a recognised security framework such as NIST CSF or ISO 27001?",
        "alignment with a recognised framework such as NIST CSF or ISO 27001",
        "the cloud platform",
        [
            "The information security programme is aligned with ISO/IEC 27001 and the NIST Cybersecurity Framework, and conformity is assessed annually.",
            "Security controls are mapped to the NIST Cybersecurity Framework 2.0 and reviewed against it each year.",
            "The organisation maintains an ISO 27001-certified information security management system.",
        ],
        [
            "Controls for the cloud platform reference ISO 27001; the rest of the organisation has no formal framework.",
            "NIST guidance is used informally as a reference when writing policies.",
        ],
        [
            "No recognised security framework has been adopted; adopting one is under discussion.",
        ],
    ),
    _c(
        "COMP-02",
        "compliance",
        "Are applicable regulations such as GDPR, HIPAA or PCI DSS identified and tracked?",
        "a register of applicable regulations such as GDPR, HIPAA or PCI DSS",
        "card payment processing",
        [
            "Legal and compliance maintain a register of applicable laws and regulations, including GDPR, HIPAA and PCI DSS, with an owner for each obligation.",
            "Regulatory requirements are identified for each line of business, tracked in a compliance register and reviewed when laws change.",
            "Obligations under data protection and industry regulations are assessed annually and mapped to internal controls.",
        ],
        [
            "PCI DSS requirements are tracked for card payment processing; other regulations are handled case by case.",
            "Regulatory obligations are known to the legal team but not formally documented.",
        ],
        [
            "Applicable regulations have not been formally identified.",
        ],
    ),
    _c(
        "COMP-03",
        "compliance",
        "Are regular internal or external compliance audits performed?",
        "regular internal and external compliance audits",
        "the finance systems",
        [
            "Internal audit performs an annual review of security controls, and an independent external audit is completed every year.",
            "Compliance with this policy is audited at least annually, and findings are tracked to closure by the risk committee.",
            "Independent assessors audit the security programme annually and report results to the board.",
        ],
        [
            "The finance systems are audited annually; other systems have not been audited.",
            "Audits are performed when required by a customer contract.",
        ],
        [
            "No compliance audit has been carried out to date.",
        ],
    ),
    _c(
        "COMP-04",
        "compliance",
        "Is security awareness training mandatory for all staff?",
        "mandatory security awareness training for all staff",
        "new starters",
        [
            "All employees and contractors complete security awareness training at onboarding and annually, including phishing simulations; completion is tracked.",
            "Security and privacy training is mandatory every year, and staff who do not complete it lose system access.",
            "Role-based security training is delivered annually, with additional phishing exercises each quarter.",
        ],
        [
            "New starters receive a security briefing; there is no refresher training.",
            "Security awareness material is available on the intranet for staff who wish to read it.",
        ],
        [
            "Security awareness training is not provided at present.",
        ],
    ),
    # ------------------------------------------------------------------ application security
    _c(
        "APP-01",
        "application_security",
        "Is a secure software development lifecycle with security requirements followed?",
        "a secure software development lifecycle",
        "customer-facing applications",
        [
            "All software is developed under a secure development lifecycle that includes threat modelling, security requirements and security sign-off before release.",
            "Development teams follow the OWASP-based secure coding standard, and security requirements are defined for every new feature.",
            "Security activities are embedded in each phase of the development lifecycle, from design reviews to pre-release testing.",
        ],
        [
            "Customer-facing applications follow secure coding guidelines; internal tools do not.",
            "Developers are encouraged to consider security, although no formal process is defined.",
        ],
        [
            "There is no secure development process; applications are released once functional testing passes.",
        ],
    ),
    _c(
        "APP-02",
        "application_security",
        "Is code reviewed and scanned for security issues before deployment?",
        "security code review and automated scanning before deployment",
        "the main product repository",
        [
            "Every change requires peer code review, and static application security testing (SAST) and dependency scanning run in the CI pipeline and block high-severity findings.",
            "Automated security scanning of source code and third-party libraries is performed on every build before deployment.",
            "Code is reviewed by a second engineer and scanned for vulnerabilities; critical findings prevent the release.",
        ],
        [
            "Static analysis runs on the main product repository, but its findings do not block releases.",
            "Peer review is recommended for larger changes.",
        ],
        [
            "Code is deployed without review or security scanning.",
        ],
    ),
    _c(
        "APP-03",
        "application_security",
        "Are applications penetration tested before major releases or at least annually?",
        "penetration testing of applications",
        "the public website",
        [
            "Internet-facing applications are penetration tested by an independent firm at least annually and before major releases; findings are remediated within defined timelines.",
            "Annual third-party penetration tests cover all customer-facing applications and APIs.",
            "Penetration testing is performed on every major release, and critical findings must be fixed before go-live.",
        ],
        [
            "The public website was penetration tested once, two years ago.",
            "Penetration tests are performed when a customer requests one.",
        ],
        [
            "Applications have never been penetration tested.",
        ],
    ),
    _c(
        "APP-04",
        "application_security",
        "Are APIs and web applications protected with input validation and a web application firewall?",
        "input validation and a web application firewall",
        "the login page",
        [
            "All external input is validated server-side, and internet-facing web applications and APIs sit behind a web application firewall (WAF).",
            "APIs enforce authentication, schema validation and rate limiting, and a WAF blocks common injection attacks.",
            "Web applications are protected by a managed WAF and validate all inputs against allow-lists.",
        ],
        [
            "Input validation is implemented on the login page; other forms rely on client-side checks.",
            "A WAF is deployed in detection mode only.",
        ],
        [
            "No web application firewall is used and input validation is left to individual developers.",
        ],
    ),
    # ------------------------------------------------------------------ cloud security
    _c(
        "CLOUD-01",
        "cloud_security",
        "Are cloud resources configured against a security baseline and continuously checked?",
        "cloud security baselines with continuous posture monitoring",
        "the production account",
        [
            "Cloud accounts are configured according to CIS benchmarks, and a cloud security posture management tool continuously checks for misconfigurations.",
            "Infrastructure is defined as code, reviewed before deployment and scanned for insecure cloud configurations.",
            "Misconfigurations such as public storage buckets or open security groups are detected automatically and remediated within 48 hours.",
        ],
        [
            "The production account follows a hardening checklist; development accounts are unmanaged.",
            "Cloud settings are reviewed manually when time allows.",
        ],
        [
            "Cloud resources are created ad hoc by engineers without a security baseline or monitoring.",
        ],
    ),
    _c(
        "CLOUD-02",
        "cloud_security",
        "Is the shared responsibility model documented for each cloud provider?",
        "a documented shared responsibility model for each provider",
        "the main infrastructure provider",
        [
            "The shared responsibility model is documented for each cloud provider, specifying which controls the provider and the organisation operate.",
            "Responsibilities between the organisation and its cloud and SaaS providers are defined in contracts and reviewed annually.",
            "For every cloud service, the division of security responsibilities is recorded in the service register.",
        ],
        [
            "Responsibilities are understood for the main infrastructure provider; SaaS tools are not assessed.",
            "Teams are expected to read their provider's documentation.",
        ],
        [
            "The division of security responsibilities with cloud providers has not been defined.",
        ],
    ),
    _c(
        "CLOUD-03",
        "cloud_security",
        "Is data stored in the cloud encrypted with managed keys?",
        "encryption of cloud data with managed keys",
        "databases",
        [
            "All cloud storage, databases and backups are encrypted at rest using keys managed in the provider's key management service with rotation enabled.",
            "Customer data in the cloud is encrypted with customer-managed keys whose access is restricted and logged.",
            "Encryption at rest is enforced by policy for every cloud storage service.",
        ],
        [
            "Databases are encrypted; object storage buckets use default settings.",
            "Encryption is enabled where the provider turns it on by default.",
        ],
        [
            "Encryption of cloud storage has not been configured.",
        ],
    ),
    _c(
        "CLOUD-04",
        "cloud_security",
        "Are cloud administrative accounts restricted and the root account protected?",
        "restricted cloud administration with a protected root account",
        "the billing account",
        [
            "Cloud root accounts are protected with hardware MFA and used only in emergencies; day-to-day administration uses role-based federated access.",
            "Administrative access to cloud platforms is granted through single sign-on roles with least privilege and is reviewed quarterly.",
            "Cloud administrator privileges are time-bound and approved through a privileged access workflow.",
        ],
        [
            "The billing account has MFA; engineers share an administrator role.",
            "Cloud administrator access is granted to most engineers to avoid delays.",
        ],
        [
            "The cloud root account is used for daily administration.",
        ],
    ),
    # ------------------------------------------------------------------ identity & access management
    _c(
        "IAM-01",
        "identity_and_access_management",
        "Is access granted on the principle of least privilege using defined roles?",
        "least-privilege access based on defined roles",
        "the finance system",
        [
            "Access to systems is granted on a least-privilege, need-to-know basis using role-based access control, and requires approval from the data owner.",
            "User permissions are assigned through defined roles; access beyond a role requires documented approval.",
            "Role-based access control is enforced across all systems so that users receive only the access their job requires.",
        ],
        [
            "Roles are defined for the finance system; other systems grant broad access by default.",
            "Managers decide what access their staff need, without formal roles.",
        ],
        [
            "Most staff currently have the same broad access to shared drives and systems.",
        ],
    ),
    _c(
        "IAM-02",
        "identity_and_access_management",
        "Are user access rights reviewed periodically?",
        "periodic user access reviews",
        "privileged accounts",
        [
            "System owners review user access rights every quarter, and access that is no longer needed is removed within five working days.",
            "Access recertification is performed at least every six months for all systems containing confidential data.",
            "Periodic access reviews are completed and evidenced for every application in the access control register.",
        ],
        [
            "Privileged accounts are reviewed annually; standard user access is not reviewed.",
            "Access is reviewed when an audit requires it.",
        ],
        [
            "User access rights have never been formally reviewed.",
        ],
    ),
    _c(
        "IAM-03",
        "identity_and_access_management",
        "Is access removed promptly when staff leave or change roles?",
        "prompt removal of access for leavers and movers",
        "email accounts",
        [
            "Accounts are disabled on the employee's last working day through an automated HR-driven process, and access is adjusted when staff change roles.",
            "Joiner, mover and leaver processes are automated so that access is provisioned and revoked in line with HR records.",
            "Leavers' access to all systems is revoked within 24 hours of departure.",
        ],
        [
            "Email accounts are disabled when staff leave; application access is removed when noticed.",
            "Line managers are asked to notify IT about leavers.",
        ],
        [
            "There is no defined process for removing access when employees leave.",
        ],
    ),
    _c(
        "IAM-04",
        "identity_and_access_management",
        "Is privileged access managed through a dedicated privileged access management process?",
        "privileged access management",
        "domain administrators",
        [
            "Privileged access is managed through a privileged access management (PAM) solution with just-in-time elevation, session recording and approval workflows.",
            "Administrators use separate privileged accounts, and privileged sessions are brokered and recorded.",
            "Standing administrative rights are removed; elevation is granted for a limited time and logged.",
        ],
        [
            "Domain administrators use separate accounts; other administrators use their normal accounts.",
            "A list of administrators is kept in a spreadsheet.",
        ],
        [
            "Many staff have local administrator rights on their workstations and servers.",
        ],
    ),
    # ------------------------------------------------------------------ data security
    _c(
        "DATA-01",
        "data_security",
        "Is there a data classification scheme with handling rules for each level?",
        "a data classification scheme with handling rules",
        "customer records",
        [
            "All information is classified as Public, Internal, Confidential or Restricted, and each level has defined handling, storage and sharing rules.",
            "Data owners classify information assets, and labelling and handling requirements apply according to the classification.",
            "The data classification standard defines four sensitivity levels and the controls required for each.",
        ],
        [
            "Customer records are treated as confidential; other data is not classified.",
            "Staff are asked to use judgement about how sensitive information is.",
        ],
        [
            "Information is not currently classified by sensitivity.",
        ],
    ),
    _c(
        "DATA-02",
        "data_security",
        "Is sensitive data encrypted at rest on servers, laptops and removable media?",
        "encryption of sensitive data at rest",
        "laptops",
        [
            "Confidential and restricted data must be encrypted at rest on servers, databases, laptops and removable media using AES-256 or equivalent.",
            "Full-disk encryption is enforced on all laptops and mobile devices, and databases holding personal data are encrypted.",
            "Encryption at rest is mandatory for all storage containing sensitive information, with keys managed centrally.",
        ],
        [
            "Laptops use full-disk encryption; file servers and backups are not encrypted.",
            "Encryption is used for sensitive files when staff remember to apply it.",
        ],
        [
            "Data at rest is not encrypted on servers or laptops.",
        ],
    ),
    _c(
        "DATA-03",
        "data_security",
        "Are data loss prevention controls used to stop sensitive data leaving the organisation?",
        "data loss prevention controls",
        "email",
        [
            "Data loss prevention (DLP) controls monitor email, web uploads and endpoints and block unauthorised transfer of restricted data.",
            "Outbound transfers of classified information are inspected and blocked when they breach policy.",
            "DLP policies cover email, cloud storage and removable media, with alerts reviewed by the security team.",
        ],
        [
            "Email is scanned for card numbers; other channels are not monitored.",
            "USB storage is discouraged but not technically blocked.",
        ],
        [
            "No data loss prevention controls are in place.",
        ],
    ),
    _c(
        "DATA-04",
        "data_security",
        "Are data retention and secure disposal requirements defined?",
        "defined data retention periods and secure disposal",
        "paper records",
        [
            "Retention periods are defined for each record type, and data is securely deleted or destroyed at the end of its retention period with certificates of destruction.",
            "Media containing confidential data is wiped or physically destroyed before disposal, in line with NIST SP 800-88.",
            "The records retention schedule defines how long data is kept and how it is securely disposed of.",
        ],
        [
            "Paper records are shredded; electronic data is kept indefinitely.",
            "Old hard drives are stored until someone arranges disposal.",
        ],
        [
            "Retention periods and disposal methods have not been defined.",
        ],
    ),
    # ------------------------------------------------------------------ incident response
    _c(
        "IR-01",
        "incident_response",
        "Is there a documented incident response plan with defined roles?",
        "a documented incident response plan with defined roles",
        "ransomware incidents",
        [
            "A documented incident response plan defines the incident response team, roles, escalation paths and contact details, and is approved by senior management.",
            "The incident response plan assigns an incident commander and named responders, and is reviewed every year.",
            "Roles and responsibilities for handling security incidents are documented in the incident response plan.",
        ],
        [
            "A playbook exists for ransomware incidents; other incident types are handled ad hoc.",
            "The IT manager handles incidents as they arise.",
        ],
        [
            "There is no documented incident response plan.",
        ],
    ),
    _c(
        "IR-02",
        "incident_response",
        "Does the plan define phases for detection, containment, eradication and recovery?",
        "defined phases for detection, containment, eradication and recovery",
        "malware infections",
        [
            "The incident response process follows defined phases: preparation, detection and analysis, containment, eradication, recovery and post-incident review.",
            "Each incident is triaged by severity, contained, eradicated and recovered according to documented procedures, followed by a lessons-learned review.",
            "Procedures cover identification, containment, eradication, recovery and post-incident activity in line with NIST SP 800-61.",
        ],
        [
            "Containment steps are documented for malware infections; recovery and review are not.",
            "Staff isolate affected machines when an incident is suspected.",
        ],
        [
            "Incident handling phases have not been defined.",
        ],
    ),
    _c(
        "IR-03",
        "incident_response",
        "Are incidents reported to regulators and affected parties within required timelines?",
        "breach notification to regulators and affected parties",
        "personal data breaches",
        [
            "Personal data breaches are reported to the relevant regulator within 72 hours and affected individuals are notified without undue delay where required.",
            "The plan defines notification obligations and timelines for regulators, customers and law enforcement.",
            "Legal counsel is engaged in every significant incident to meet regulatory and contractual notification deadlines.",
        ],
        [
            "Notification requirements are documented for personal data breaches only.",
            "Customers are informed of incidents at management's discretion.",
        ],
        [
            "Notification obligations for security incidents have not been determined.",
        ],
    ),
    _c(
        "IR-04",
        "incident_response",
        "Is the incident response plan tested through exercises?",
        "regular incident response exercises",
        "the IT team",
        [
            "The incident response plan is tested at least annually through tabletop exercises involving technical teams and executives, and the plan is updated with the lessons learned.",
            "Simulated incidents are run twice a year to test detection, escalation and communication.",
            "Annual tabletop and technical exercises validate the incident response plan.",
        ],
        [
            "The IT team walked through the plan once when it was written.",
            "Exercises are planned but have not yet taken place.",
        ],
        [
            "The incident response process has never been tested.",
        ],
    ),
    # ------------------------------------------------------------------ monitoring & logging
    _c(
        "LOG-01",
        "security_monitoring_and_logging",
        "Are security logs collected centrally from critical systems?",
        "central collection of security logs",
        "domain controllers",
        [
            "Security logs from servers, network devices, cloud services and applications are forwarded to a central SIEM.",
            "Authentication, administrative and security events from all critical systems are collected centrally and protected from tampering.",
            "Centralised logging is mandatory for every production system.",
        ],
        [
            "Domain controller logs are collected centrally; other systems keep logs locally.",
            "Logging is enabled with default settings on most servers.",
        ],
        [
            "Logs are not collected centrally and are overwritten locally.",
        ],
    ),
    _c(
        "LOG-02",
        "security_monitoring_and_logging",
        "Are logs monitored and alerts reviewed by a security team?",
        "continuous monitoring of logs with alert triage",
        "business hours",
        [
            "A security operations centre monitors alerts 24 hours a day, seven days a week, and investigates them according to defined playbooks.",
            "Correlation rules in the SIEM generate alerts that are triaged by the security team within defined response times.",
            "Security events are monitored continuously, and suspicious activity is escalated to the incident response team.",
        ],
        [
            "Alerts are reviewed during business hours only.",
            "Logs are reviewed after an incident has been reported.",
        ],
        [
            "Nobody currently reviews security logs or alerts.",
        ],
    ),
    _c(
        "LOG-03",
        "security_monitoring_and_logging",
        "Are log retention periods defined and logs protected from tampering?",
        "defined log retention with tamper protection",
        "firewall logs",
        [
            "Security logs are retained for at least 12 months, with 90 days immediately searchable, and are stored in write-once storage to prevent tampering.",
            "Log integrity is protected and access to logs is restricted to authorised security staff.",
            "Retention periods for audit logs are defined to meet legal and investigative requirements.",
        ],
        [
            "Firewall logs are kept for 30 days; other logs have no retention period.",
            "Logs are retained until the disk is full.",
        ],
        [
            "No log retention requirements exist.",
        ],
    ),
    _c(
        "LOG-04",
        "security_monitoring_and_logging",
        "Is endpoint detection and response deployed on workstations and servers?",
        "endpoint detection and response on workstations and servers",
        "servers",
        [
            "Endpoint detection and response (EDR) software is installed on all workstations and servers, with alerts monitored centrally.",
            "All endpoints run managed anti-malware and EDR agents that report to the security console.",
            "EDR coverage is tracked, and devices without an active agent are blocked from the network.",
        ],
        [
            "Servers run antivirus software; workstations rely on the built-in operating system protection.",
            "EDR is being piloted on a small number of devices.",
        ],
        [
            "Endpoints have no anti-malware or detection software installed.",
        ],
    ),
    # ------------------------------------------------------------------ DR & BC
    _c(
        "BCDR-01",
        "disaster_recovery_and_business_continuity",
        "Are backups performed regularly and stored offline or immutably?",
        "regular backups stored offline or immutably",
        "the file server",
        [
            "Critical systems are backed up daily, with copies stored offsite in immutable storage that ransomware cannot alter.",
            "Backups follow the 3-2-1 rule and include an offline or immutable copy.",
            "Daily encrypted backups are retained for 90 days, and one copy is kept off the production network.",
        ],
        [
            "The file server is backed up weekly to a disk in the same room.",
            "Backups are taken when administrators remember to run them.",
        ],
        [
            "Systems are not backed up.",
        ],
    ),
    _c(
        "BCDR-02",
        "disaster_recovery_and_business_continuity",
        "Are backup restores tested regularly?",
        "regular testing of backup restoration",
        "the database",
        [
            "Restoration of backups is tested quarterly and the results are recorded, including the time taken to restore.",
            "Recovery tests confirm that critical systems can be restored from backup at least twice a year.",
            "Backup restores are tested regularly to verify integrity and recovery times.",
        ],
        [
            "The database restore was tested once after installation.",
            "Restores are performed only when files are lost.",
        ],
        [
            "Backup restoration has never been tested.",
        ],
    ),
    _c(
        "BCDR-03",
        "disaster_recovery_and_business_continuity",
        "Are recovery time and recovery point objectives defined for critical systems?",
        "recovery time and recovery point objectives",
        "the ERP system",
        [
            "A business impact analysis defines recovery time objectives (RTO) and recovery point objectives (RPO) for every critical service.",
            "Each critical system has an approved RTO and RPO, and disaster recovery arrangements are designed to meet them.",
            "RTOs and RPOs are agreed with business owners and reviewed annually.",
        ],
        [
            "An RTO is defined for the ERP system; other systems have none.",
            "The aim is to restore systems as quickly as possible.",
        ],
        [
            "Recovery objectives have not been defined.",
        ],
    ),
    _c(
        "BCDR-04",
        "disaster_recovery_and_business_continuity",
        "Is there a business continuity plan that is exercised?",
        "an exercised business continuity plan",
        "the head office",
        [
            "A business continuity plan covers loss of sites, staff, suppliers and systems, and is exercised annually with senior management.",
            "Continuity plans are maintained for each critical business process and tested every year.",
            "The business continuity programme includes crisis communications, alternate sites and annual exercises.",
        ],
        [
            "A continuity plan exists for the head office but has not been tested.",
            "Teams would work from home if the office became unavailable.",
        ],
        [
            "There is no business continuity plan.",
        ],
    ),
    # ------------------------------------------------------------------ physical security
    _c(
        "PHY-01",
        "physical_security",
        "Is physical access to offices and server rooms controlled and logged?",
        "controlled and logged physical access",
        "the server room",
        [
            "Access to offices and server rooms is controlled by badge readers, restricted to authorised staff and logged; access lists are reviewed quarterly.",
            "Data centre and server room access requires a badge and PIN, and all entries are recorded.",
            "Physical access rights are granted by role and removed when no longer required.",
        ],
        [
            "The server room has a key lock; office doors are open during working hours.",
            "Reception monitors the main entrance when staffed.",
        ],
        [
            "Server equipment is kept in an unlocked storage room.",
        ],
    ),
    _c(
        "PHY-02",
        "physical_security",
        "Are visitors registered and escorted in secure areas?",
        "visitor registration and escort",
        "the data centre",
        [
            "All visitors sign in, wear a visible badge and are escorted at all times in secure areas.",
            "Visitor access is pre-approved, logged and limited to the areas required for the visit.",
            "A visitor management system records arrivals and departures, and visitors are always accompanied.",
        ],
        [
            "Visitors to the data centre are escorted; office visitors are not registered.",
            "Visitors are asked to sign a paper book at reception.",
        ],
        [
            "Visitors are not registered or escorted.",
        ],
    ),
    _c(
        "PHY-03",
        "physical_security",
        "Are environmental controls such as fire suppression and power protection in place?",
        "environmental protection such as fire suppression and backup power",
        "the main office",
        [
            "Server rooms are equipped with fire detection and suppression, temperature monitoring and uninterruptible power supplies with generator backup.",
            "Environmental controls protect critical equipment against fire, flooding, overheating and power loss.",
            "Equipment rooms have monitored climate control, UPS units and a gas-based fire suppression system.",
        ],
        [
            "The main office has smoke detectors; the equipment cupboard has no cooling or UPS.",
            "A UPS protects the main switch only.",
        ],
        [
            "No environmental protection is installed for IT equipment.",
        ],
    ),
    _c(
        "PHY-04",
        "physical_security",
        "Is CCTV or other surveillance used for sensitive areas?",
        "CCTV surveillance of sensitive areas",
        "the main entrance",
        [
            "CCTV covers entrances, server rooms and other sensitive areas, with recordings retained for 30 days.",
            "Sensitive areas are monitored by video surveillance and intrusion alarms connected to a monitoring service.",
            "Surveillance cameras record access to secure areas and footage is reviewed after incidents.",
        ],
        [
            "A camera covers the main entrance; the server room is not monitored.",
            "CCTV was installed but recordings are not kept.",
        ],
        [
            "There is no surveillance of the premises.",
        ],
    ),
    # ------------------------------------------------------------------ vulnerability management
    _c(
        "VULN-01",
        "vulnerability_management",
        "Are systems scanned for vulnerabilities on a regular schedule?",
        "regular vulnerability scanning",
        "internet-facing servers",
        [
            "All systems are scanned for vulnerabilities at least monthly with authenticated scans, and internet-facing systems are scanned weekly.",
            "Continuous vulnerability scanning covers servers, endpoints, containers and cloud resources.",
            "Vulnerability scans run automatically on a defined schedule and results are tracked in a central register.",
        ],
        [
            "Internet-facing servers are scanned quarterly; internal systems are not scanned.",
            "Scans are run before audits.",
        ],
        [
            "Vulnerability scanning is not performed.",
        ],
    ),
    _c(
        "VULN-02",
        "vulnerability_management",
        "Are patches applied within defined timeframes based on severity?",
        "patching within defined timeframes based on severity",
        "workstations",
        [
            "Security patches are applied within 14 days for critical vulnerabilities and 30 days for high-severity vulnerabilities; exceptions require risk acceptance.",
            "Patch management timelines are defined by severity, and compliance with them is reported monthly.",
            "Critical and actively exploited vulnerabilities are patched within 72 hours.",
        ],
        [
            "Workstations update automatically; servers are patched when downtime can be arranged.",
            "Patches are installed periodically without defined timelines.",
        ],
        [
            "There is no patch management process and several systems run unsupported software.",
        ],
    ),
    _c(
        "VULN-03",
        "vulnerability_management",
        "Are vulnerabilities prioritised using severity and threat intelligence such as known exploitation?",
        "risk-based prioritisation using severity and known exploitation",
        "critical findings",
        [
            "Vulnerabilities are prioritised using CVSS severity, exploit availability and the CISA Known Exploited Vulnerabilities catalogue, together with asset criticality.",
            "Threat intelligence about active exploitation is used to prioritise remediation.",
            "Remediation priority combines severity scores, exploit prediction and business impact.",
        ],
        [
            "Only findings rated critical by the scanner are addressed.",
            "Vulnerabilities are fixed in the order they are found.",
        ],
        [
            "Vulnerabilities are not prioritised or tracked.",
        ],
    ),
    _c(
        "VULN-04",
        "vulnerability_management",
        "Is an up-to-date asset inventory maintained?",
        "an up-to-date hardware and software asset inventory",
        "laptops",
        [
            "An asset inventory of all hardware, software and cloud resources is maintained automatically and reconciled monthly.",
            "Every asset has a recorded owner, location and criticality in the configuration management database.",
            "Asset discovery tools keep the inventory current, and unknown devices are investigated.",
        ],
        [
            "Laptops are tracked in a spreadsheet; servers and software are not inventoried.",
            "The inventory was compiled during the last audit.",
        ],
        [
            "No asset inventory is maintained.",
        ],
    ),
)

CONTROLS_BY_ID: dict[str, Control] = {c.id: c for c in CONTROLS}


def controls_for(domain: str) -> list[Control]:
    return [c for c in CONTROLS if c.domain == domain]
