"""Build the framework catalogues in app/data/frameworks/.

    python scripts/build_frameworks.py app/data/frameworks csf2.json

``csf2.json`` is the NIST CSF 2.0 Core export from the NIST Cybersecurity and
Privacy Reference Tool:
https://csrc.nist.gov/extensions/nudp/services/json/nudp/framework/version/csf_2_0_0/export/json?element=all
(first reduced to active functions, categories and subcategories, see ``reduce_csf``).

ISO/IEC 27001, CIS Controls and SOC 2 texts are copyrighted (ISO, CIS under
CC BY-NC-ND, AICPA). The catalogues therefore hold the official identifiers with
short descriptions written for this project, not the standards' own wording.
"""

import json
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

ISO_THEMES = {"5": "Organisational", "6": "People", "7": "Physical", "8": "Technological"}
ISO = [
    ("5.1", "Information security policies"),
    ("5.2", "Security roles and responsibilities"),
    ("5.3", "Separating conflicting duties"),
    ("5.4", "Management responsibilities for security"),
    ("5.5", "Contact with authorities"),
    ("5.6", "Contact with special interest groups"),
    ("5.7", "Threat intelligence"),
    ("5.8", "Security in project management"),
    ("5.9", "Inventory of information and assets"),
    ("5.10", "Acceptable use of information and assets"),
    ("5.11", "Return of assets"),
    ("5.12", "Classifying information"),
    ("5.13", "Labelling information"),
    ("5.14", "Transferring information"),
    ("5.15", "Access control rules"),
    ("5.16", "Identity management"),
    ("5.17", "Managing authentication information"),
    ("5.18", "Granting, reviewing and removing access rights"),
    ("5.19", "Security in supplier relationships"),
    ("5.20", "Security requirements in supplier agreements"),
    ("5.21", "Security in the ICT supply chain"),
    ("5.22", "Monitoring and reviewing supplier services"),
    ("5.23", "Security for cloud services"),
    ("5.24", "Planning and preparing incident management"),
    ("5.25", "Assessing and deciding on security events"),
    ("5.26", "Responding to incidents"),
    ("5.27", "Learning from incidents"),
    ("5.28", "Collecting evidence"),
    ("5.29", "Security during disruption"),
    ("5.30", "ICT readiness for business continuity"),
    ("5.31", "Legal, regulatory and contractual requirements"),
    ("5.32", "Intellectual property rights"),
    ("5.33", "Protecting records"),
    ("5.34", "Privacy and protection of personal data"),
    ("5.35", "Independent review of information security"),
    ("5.36", "Compliance with security policies and standards"),
    ("5.37", "Documented operating procedures"),
    ("6.1", "Screening of personnel"),
    ("6.2", "Terms and conditions of employment"),
    ("6.3", "Security awareness, education and training"),
    ("6.4", "Disciplinary process"),
    ("6.5", "Responsibilities after termination or change of employment"),
    ("6.6", "Confidentiality or non-disclosure agreements"),
    ("6.7", "Remote working"),
    ("6.8", "Reporting security events"),
    ("7.1", "Physical security perimeters"),
    ("7.2", "Physical entry controls"),
    ("7.3", "Securing offices, rooms and facilities"),
    ("7.4", "Physical security monitoring"),
    ("7.5", "Protection against physical and environmental threats"),
    ("7.6", "Working in secure areas"),
    ("7.7", "Clear desk and clear screen"),
    ("7.8", "Siting and protecting equipment"),
    ("7.9", "Security of assets off-premises"),
    ("7.10", "Storage media"),
    ("7.11", "Supporting utilities"),
    ("7.12", "Cabling security"),
    ("7.13", "Equipment maintenance"),
    ("7.14", "Secure disposal or reuse of equipment"),
    ("8.1", "User endpoint devices"),
    ("8.2", "Privileged access rights"),
    ("8.3", "Restricting access to information"),
    ("8.4", "Access to source code"),
    ("8.5", "Secure authentication"),
    ("8.6", "Capacity management"),
    ("8.7", "Protection against malware"),
    ("8.8", "Managing technical vulnerabilities"),
    ("8.9", "Configuration management"),
    ("8.10", "Deleting information"),
    ("8.11", "Data masking"),
    ("8.12", "Data leakage prevention"),
    ("8.13", "Information backup"),
    ("8.14", "Redundancy of processing facilities"),
    ("8.15", "Logging"),
    ("8.16", "Monitoring activities"),
    ("8.17", "Clock synchronisation"),
    ("8.18", "Use of privileged utility programs"),
    ("8.19", "Installing software on operational systems"),
    ("8.20", "Network security"),
    ("8.21", "Security of network services"),
    ("8.22", "Segregating networks"),
    ("8.23", "Web filtering"),
    ("8.24", "Use of cryptography"),
    ("8.25", "Secure development life cycle"),
    ("8.26", "Application security requirements"),
    ("8.27", "Secure system architecture and engineering"),
    ("8.28", "Secure coding"),
    ("8.29", "Security testing in development and acceptance"),
    ("8.30", "Outsourced development"),
    ("8.31", "Separating development, test and production"),
    ("8.32", "Change management"),
    ("8.33", "Test information"),
    ("8.34", "Protecting systems during audit testing"),
]

CIS_SAFEGUARDS = {
    "1.1": "Detailed enterprise asset inventory",
    "1.2": "Address unauthorised assets",
    "1.3": "Active discovery tool for assets",
    "1.4": "DHCP logging to update the asset inventory",
    "1.5": "Passive asset discovery tool",
    "2.1": "Software inventory",
    "2.2": "Only currently supported software is authorised",
    "2.3": "Address unauthorised software",
    "2.4": "Automated software inventory tools",
    "2.5": "Allowlist authorised software",
    "2.6": "Allowlist authorised libraries",
    "2.7": "Allowlist authorised scripts",
    "3.1": "Data management process",
    "3.2": "Data inventory",
    "3.3": "Data access control lists",
    "3.4": "Data retention",
    "3.5": "Secure data disposal",
    "3.6": "Encrypt data on end-user devices",
    "3.7": "Data classification scheme",
    "3.8": "Document data flows",
    "3.9": "Encrypt data on removable media",
    "3.10": "Encrypt sensitive data in transit",
    "3.11": "Encrypt sensitive data at rest",
    "3.12": "Segment data processing and storage by sensitivity",
    "3.13": "Data loss prevention",
    "3.14": "Log sensitive data access",
    "4.1": "Secure configuration process",
    "4.2": "Secure configuration process for network infrastructure",
    "4.3": "Automatic session locking on enterprise assets",
    "4.4": "Firewalls on servers",
    "4.5": "Firewalls on end-user devices",
    "4.6": "Securely manage assets and software",
    "4.7": "Manage default accounts",
    "4.8": "Uninstall or disable unnecessary services",
    "4.9": "Trusted DNS servers on assets",
    "4.10": "Automatic device lockout on portable devices",
    "4.11": "Remote wipe for portable devices",
    "4.12": "Separate enterprise workspaces on mobile devices",
    "5.1": "Inventory of accounts",
    "5.2": "Unique passwords",
    "5.3": "Disable dormant accounts",
    "5.4": "Restrict administrator privileges to dedicated admin accounts",
    "5.5": "Inventory of service accounts",
    "5.6": "Centralise account management",
    "6.1": "Access granting process",
    "6.2": "Access revoking process",
    "6.3": "MFA for externally exposed applications",
    "6.4": "MFA for remote network access",
    "6.5": "MFA for administrative access",
    "6.6": "Inventory of authentication and authorisation systems",
    "6.7": "Centralise access control",
    "6.8": "Role-based access control",
    "7.1": "Vulnerability management process",
    "7.2": "Remediation process",
    "7.3": "Automated operating system patch management",
    "7.4": "Automated application patch management",
    "7.5": "Automated vulnerability scans of internal assets",
    "7.6": "Automated vulnerability scans of externally exposed assets",
    "7.7": "Remediate detected vulnerabilities",
    "8.1": "Audit log management process",
    "8.2": "Collect audit logs",
    "8.3": "Adequate audit log storage",
    "8.4": "Standardise time synchronisation",
    "8.5": "Collect detailed audit logs",
    "8.6": "Collect DNS query audit logs",
    "8.7": "Collect URL request audit logs",
    "8.8": "Collect command-line audit logs",
    "8.9": "Centralise audit logs",
    "8.10": "Retain audit logs",
    "8.11": "Conduct audit log reviews",
    "8.12": "Collect service provider logs",
    "9.1": "Only fully supported browsers and email clients",
    "9.2": "DNS filtering services",
    "9.3": "Network-based URL filters",
    "9.4": "Restrict unnecessary browser and email extensions",
    "9.5": "DMARC",
    "9.6": "Block unnecessary file types",
    "9.7": "Email server anti-malware protections",
    "10.1": "Anti-malware software",
    "10.2": "Automatic anti-malware signature updates",
    "10.3": "Disable autorun for removable media",
    "10.4": "Automatic anti-malware scanning of removable media",
    "10.5": "Anti-exploitation features",
    "10.6": "Centrally manage anti-malware",
    "10.7": "Behaviour-based anti-malware",
    "11.1": "Data recovery process",
    "11.2": "Automated backups",
    "11.3": "Protect recovery data",
    "11.4": "Isolated instance of recovery data",
    "11.5": "Test data recovery",
    "12.1": "Network infrastructure kept up to date",
    "12.2": "Secure network architecture",
    "12.3": "Securely manage network infrastructure",
    "12.4": "Architecture diagrams",
    "12.5": "Centralise network authentication, authorisation and auditing",
    "12.6": "Secure network management and communication protocols",
    "12.7": "Remote devices connect via VPN and AAA",
    "12.8": "Dedicated computing resources for administrative work",
    "13.1": "Centralise security event alerting",
    "13.2": "Host-based intrusion detection",
    "13.3": "Network intrusion detection",
    "13.4": "Traffic filtering between network segments",
    "13.5": "Access control for remote assets",
    "13.6": "Collect network traffic flow logs",
    "13.7": "Host-based intrusion prevention",
    "13.8": "Network intrusion prevention",
    "13.9": "Port-level access control",
    "13.10": "Application-layer filtering",
    "13.11": "Tune security event alerting thresholds",
    "14.1": "Security awareness programme",
    "14.2": "Train staff to recognise social engineering",
    "14.3": "Train staff on authentication best practices",
    "14.4": "Train staff on data handling",
    "14.5": "Train staff on causes of unintentional data exposure",
    "14.6": "Train staff to recognise and report incidents",
    "14.7": "Train staff to spot missing security updates",
    "14.8": "Train staff on insecure networks",
    "14.9": "Role-specific security training",
    "15.1": "Inventory of service providers",
    "15.2": "Service provider management policy",
    "15.3": "Classify service providers",
    "15.4": "Security requirements in service provider contracts",
    "15.5": "Assess service providers",
    "15.6": "Monitor service providers",
    "15.7": "Securely decommission service providers",
    "16.1": "Secure application development process",
    "16.2": "Process to accept and address software vulnerabilities",
    "16.3": "Root cause analysis of security flaws",
    "16.4": "Inventory of third-party software components",
    "16.5": "Up-to-date, trusted third-party components",
    "16.6": "Severity rating for application vulnerabilities",
    "16.7": "Standard hardening templates for application infrastructure",
    "16.8": "Separate production and non-production systems",
    "16.9": "Train developers in secure coding",
    "16.10": "Secure design principles in application architecture",
    "16.11": "Vetted modules for security components",
    "16.12": "Code-level security checks",
    "16.13": "Application penetration testing",
    "16.14": "Threat modelling",
    "17.1": "Personnel to manage incident handling",
    "17.2": "Contact information for reporting incidents",
    "17.3": "Process for reporting incidents",
    "17.4": "Incident response process",
    "17.5": "Key roles and responsibilities",
    "17.6": "Communication during incident response",
    "17.7": "Routine incident response exercises",
    "17.8": "Post-incident reviews",
    "17.9": "Security incident thresholds",
    "18.1": "Penetration testing programme",
    "18.2": "Periodic external penetration tests",
    "18.3": "Remediate penetration test findings",
    "18.4": "Validate security measures after testing",
    "18.5": "Periodic internal penetration tests",
}

CIS_CONTROLS = {
    1: ("Inventory and control of enterprise assets", 5),
    2: ("Inventory and control of software assets", 7),
    3: ("Data protection", 14),
    4: ("Secure configuration of assets and software", 12),
    5: ("Account management", 6),
    6: ("Access control management", 8),
    7: ("Continuous vulnerability management", 7),
    8: ("Audit log management", 12),
    9: ("Email and web browser protections", 7),
    10: ("Malware defences", 7),
    11: ("Data recovery", 5),
    12: ("Network infrastructure management", 8),
    13: ("Network monitoring and defence", 11),
    14: ("Security awareness and skills training", 9),
    15: ("Service provider management", 7),
    16: ("Application software security", 14),
    17: ("Incident response management", 9),
    18: ("Penetration testing", 5),
}

SOC2 = [
    ("CC1.1", "Commitment to integrity and ethical values", "Control environment"),
    ("CC1.2", "Board independence and oversight", "Control environment"),
    ("CC1.3", "Structures, reporting lines and authorities", "Control environment"),
    ("CC1.4", "Attracting, developing and retaining competent people", "Control environment"),
    ("CC1.5", "Holding people accountable for control responsibilities", "Control environment"),
    ("CC2.1", "Using relevant, quality information", "Communication and information"),
    ("CC2.2", "Internal communication of objectives and responsibilities", "Communication and information"),
    ("CC2.3", "Communication with external parties", "Communication and information"),
    ("CC3.1", "Specifying objectives for risk identification", "Risk assessment"),
    ("CC3.2", "Identifying and analysing risks", "Risk assessment"),
    ("CC3.3", "Considering fraud risk", "Risk assessment"),
    ("CC3.4", "Assessing changes that affect controls", "Risk assessment"),
    ("CC4.1", "Ongoing and separate evaluations of controls", "Monitoring activities"),
    ("CC4.2", "Communicating control deficiencies", "Monitoring activities"),
    ("CC5.1", "Selecting control activities that mitigate risk", "Control activities"),
    ("CC5.2", "General controls over technology", "Control activities"),
    ("CC5.3", "Deploying controls through policies and procedures", "Control activities"),
    ("CC6.1", "Logical access security over protected assets", "Logical and physical access"),
    ("CC6.2", "Registering and authorising users", "Logical and physical access"),
    ("CC6.3", "Role-based access, least privilege and segregation of duties", "Logical and physical access"),
    ("CC6.4", "Restricting physical access", "Logical and physical access"),
    ("CC6.5", "Protecting assets on disposal", "Logical and physical access"),
    ("CC6.6", "Protection against threats from outside system boundaries", "Logical and physical access"),
    ("CC6.7", "Restricting and protecting data in transmission and on media", "Logical and physical access"),
    ("CC6.8", "Preventing and detecting unauthorised or malicious software", "Logical and physical access"),
    ("CC7.1", "Detecting configuration changes and new vulnerabilities", "System operations"),
    ("CC7.2", "Monitoring system components for anomalies", "System operations"),
    ("CC7.3", "Evaluating security events", "System operations"),
    ("CC7.4", "Responding to security incidents", "System operations"),
    ("CC7.5", "Recovering from security incidents", "System operations"),
    ("CC8.1", "Managing changes to infrastructure and software", "Change management"),
    ("CC9.1", "Mitigating risk from business disruption", "Risk mitigation"),
    ("CC9.2", "Managing vendor and business partner risk", "Risk mitigation"),
    ("A1.1", "Managing processing capacity", "Availability"),
    ("A1.2", "Environmental protections, backup and recovery infrastructure", "Availability"),
    ("A1.3", "Testing recovery plans", "Availability"),
    ("C1.1", "Identifying and maintaining confidential information", "Confidentiality"),
    ("C1.2", "Disposing of confidential information", "Confidentiality"),
]

COPYRIGHT_NOTE = (
    "Identifiers only, with short descriptions written for Cyber.AI. The official text is copyrighted by {owner} "
    "and is not reproduced; licensees can load it from their own copy."
)


def reduce_csf(export: dict) -> dict:
    """Keep the active CSF 2.0 Core: drop elements withdrawn, moved or incorporated in 2.0."""
    if "functions" in export:  # already reduced
        return export
    data = export["response"]["elements"]
    gone = {
        r["source_element_identifier"]
        for r in data["relationships"]
        if r["relationship_identifier"] in ("moved_to", "incorporated_into")
    }
    reasons = {e["element_identifier"] for e in data["elements"] if e["element_type"] == "withdraw_reason"}
    gone |= {r["source_element_identifier"] for r in data["relationships"] if r["dest_element_identifier"] in reasons}
    elements = [e for e in data["elements"] if e["element_identifier"] not in gone]

    def of(kind):
        return [e for e in elements if e["element_type"] == kind]

    return {
        "url": "https://www.nist.gov/cyberframework",
        "source": "NIST Cybersecurity Framework 2.0 Core (NIST CSWP 29), exported from the NIST Cybersecurity and "
        "Privacy Reference Tool (CPRT). U.S. Government work, not subject to copyright in the United States.",
        "functions": [
            {"id": e["element_identifier"], "title": e["title"].title(), "text": e["text"]} for e in of("function")
        ],
        "categories": sorted(
            ({"id": e["element_identifier"], "title": e["title"], "text": e["text"]} for e in of("category")),
            key=lambda x: x["id"],
        ),
        "requirements": sorted(
            ({"id": e["element_identifier"], "text": e["text"]} for e in of("subcategory")), key=lambda x: x["id"]
        ),
    }


catalogues = {
    "iso_27001_2022": {
        "framework": "ISO/IEC 27001:2022 Annex A",
        "owner": "ISO/IEC",
        "unit": "control",
        "url": "https://www.iso.org/standard/27001",
        "requirements": [
            {"id": f"A.{cid}", "title": title, "group": ISO_THEMES[cid.split(".")[0]]} for cid, title in ISO
        ],
    },
    "cis_v8": {
        "framework": "CIS Critical Security Controls v8",
        "owner": "the Center for Internet Security (CC BY-NC-ND 4.0)",
        "unit": "safeguard",
        "url": "https://www.cisecurity.org/controls/v8",
        "groups": [{"id": str(n), "title": t} for n, (t, _) in CIS_CONTROLS.items()],
        "requirements": [
            {"id": f"{n}.{i}", "title": CIS_SAFEGUARDS[f"{n}.{i}"], "group": f"{n}. {t}"}
            for n, (t, count) in CIS_CONTROLS.items()
            for i in range(1, count + 1)
        ],
    },
    "soc2": {
        "framework": "SOC 2 Trust Services Criteria (security, availability, confidentiality)",
        "owner": "the AICPA",
        "unit": "criterion",
        "url": "https://www.aicpa-cima.com/resources/download/2017-trust-services-criteria-with-revised-points-of-focus-2022",
        "requirements": [{"id": cid, "title": title, "group": group} for cid, title, group in SOC2],
    },
}

assert len(catalogues["iso_27001_2022"]["requirements"]) == 93
assert len(catalogues["cis_v8"]["requirements"]) == 153
for key, cat in catalogues.items():
    cat["source_note"] = COPYRIGHT_NOTE.format(owner=cat.pop("owner"))
    (OUT / f"{key}.json").write_text(json.dumps(cat, indent=1) + "\n")

csf = reduce_csf(json.loads(Path(sys.argv[2]).read_text()))
csf_out = {
    "framework": "NIST Cybersecurity Framework 2.0",
    "unit": "subcategory",
    "url": csf["url"],
    "source_note": csf["source"],
    "groups": [{"id": f["id"], "title": f["title"], "text": f["text"]} for f in csf["functions"]]
    + [{"id": c["id"], "title": c["title"], "text": c["text"]} for c in csf["categories"]],
    "requirements": [{"id": r["id"], "title": r["text"], "group": r["id"].split("-")[0]} for r in csf["requirements"]],
}
assert len(csf_out["requirements"]) == 106
(OUT / "nist_csf_2_0.json").write_text(json.dumps(csf_out, indent=1) + "\n")
print({k: len(v["requirements"]) for k, v in catalogues.items()}, "csf", len(csf_out["requirements"]))
