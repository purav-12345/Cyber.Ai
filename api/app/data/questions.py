"""Static assessment questions (to be replaced by the control library)."""

# Example densities for each domain (hard-coded for now).
DENSITIES: dict[str, float] = {
    "Network Security": 0.7,
    "Data Protection": 0.3,
    "Incident Response": 0.2,
    "Compliance": 0.3,
}

QUESTIONS: list[dict[str, str]] = [
    # Network Security
    {"topic": "Network Security", "question": "Is there a documented network security policy for the organization?"},
    {"topic": "Network Security", "question": "Does the network security policy address the use of firewalls?"},
    {
        "topic": "Network Security",
        "question": "Is the use of intrusion detection and prevention systems (IDPS) mandated by the network security policy?",
    },
    {
        "topic": "Network Security",
        "question": "Does the network security policy require the use of encryption for data transmitted over networks?",
    },
    # Data Protection
    {"topic": "Data Protection", "question": "Is there a documented data protection policy for the organization?"},
    {
        "topic": "Data Protection",
        "question": "Does the data protection policy address compliance with relevant regulations (e.g., GDPR, CCPA)?",
    },
    {
        "topic": "Data Protection",
        "question": "Does the data protection policy require measures to ensure data confidentiality, integrity, and availability?",
    },
    {"topic": "Data Protection", "question": "Does the data protection policy require data classification?"},
    # Incident Response
    {"topic": "Incident Response", "question": "Is there a documented incident response plan for the organization?"},
    {
        "topic": "Incident Response",
        "question": "Does the incident response plan define the key phases of the incident response process?",
    },
    {
        "topic": "Incident Response",
        "question": "Does the incident response plan address the identification and containment of security incidents?",
    },
    {"topic": "Incident Response", "question": "Does the incident response plan require the use of digital forensics?"},
    # Compliance
    {"topic": "Compliance", "question": "Is there a documented compliance policy for the organization?"},
    {
        "topic": "Compliance",
        "question": "Does the compliance policy address compliance with relevant cybersecurity frameworks (e.g., NIST, ISO 27001)?",
    },
    {
        "topic": "Compliance",
        "question": "Does the compliance policy address compliance with industry-specific regulations (e.g., HIPAA, PCI DSS)?",
    },
    {"topic": "Compliance", "question": "Does the compliance policy require regular compliance audits?"},
]


def sorted_questions() -> list[dict[str, str]]:
    """Questions ordered by domain density (highest first)."""
    domains = sorted(DENSITIES.items(), key=lambda item: item[1], reverse=True)
    return [q for domain, _ in domains for q in QUESTIONS if q["topic"] == domain]
