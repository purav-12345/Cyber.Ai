"""Redaction of personal data and secrets before indexing and before models (feature 21)."""

from __future__ import annotations

import pytest

from app.services import redaction

SAMPLE = (
    "Access reviews are approved by John Smith, the IT manager. Email jane.doe@acme.com for exceptions.\n"
    "The bastion host is 10.20.30.40. aws_access_key_id = AKIAIOSFODNN7EXAMPLE\n"
    "The default admin password is Tr0ub4dor&3 until first login. Passwords must be at least 12 characters.\n"
    "Deploys use token ghp_abcdefghijklmnopqrstuvwxyz0123456789 and postgres://app:S3cr3tpw!@db.internal/prod.\n"
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAx\n-----END RSA PRIVATE KEY-----\n"
    "John Smith also reviews firewall rules. TLS 1.2 and AES-256 are required; port 443 is open."
)
SECRETS = (
    "John Smith",
    "jane.doe@acme.com",
    "10.20.30.40",
    "AKIAIOSFODNN7EXAMPLE",
    "Tr0ub4dor&3",
    "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "S3cr3tpw!",
    "MIIEowIBAAKCAQEAx",
)


def test_redacts_personal_data_and_secrets_with_stable_placeholders():
    red = redaction.redact(SAMPLE)
    for value in SECRETS:
        assert value not in red.text, value
    # the same person gets the same placeholder; policy wording is untouched
    assert red.text.count("<PERSON_1>") == 2
    for kept in ("Passwords must be at least 12 characters", "TLS 1.2 and AES-256", "port 443"):
        assert kept in red.text
    counts = red.counts()
    assert {"PERSON", "EMAIL", "IP_ADDRESS", "AWS_KEY", "PASSWORD", "API_TOKEN", "PRIVATE_KEY"} <= set(counts)
    assert len(redaction.entity_types()) >= 15


def test_offsets_map_into_the_redacted_text():
    text = "Owner: John Smith.\fPage two starts here."
    red = redaction.redact(text)
    page2 = text.index("Page two")
    assert red.text[red.map_offset(page2) :].startswith("Page two")
    assert red.map_offset(0) == 0


def test_uploaded_documents_are_indexed_redacted(client, pdf_bytes):
    body = client.post(
        "/upload", files={"file": ("p.pdf", pdf_bytes("Escalate incidents to jane.doe@acme.com at once."), "x")}
    ).json()
    assert body["redactions"] == {"EMAIL": 1}
    docs = client.get("/documents").json()["documents"]
    assert docs[0]["redactions"] == {"EMAIL": 1}
    answer = client.post("/ask", json={"question": "Where are incidents escalated?"}).json()
    quotes = " ".join(c["quote"] for c in answer["citations"]) + answer["answer"]
    assert "jane.doe@acme.com" not in quotes and "<EMAIL_1>" in quotes


def test_grader_prompt_is_redacted():
    from app.services.grading import local_llm

    msgs = local_llm._messages("Is MFA enforced?", "Yes, ask John Smith; the shared password is Hunter22!x")
    assert "John Smith" not in msgs[-1]["content"] and "Hunter22!x" not in msgs[-1]["content"]


def test_redaction_can_be_switched_off(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("ENABLE_REDACTION", "0")
    get_settings.cache_clear()
    try:
        assert redaction.redact(SAMPLE).text == SAMPLE
    finally:
        get_settings.cache_clear()


def test_secrets_are_redacted_without_presidio(monkeypatch):
    """The serverless demo has no spaCy model: keys and secrets must still go, without calling Presidio."""
    from app.config import get_settings

    monkeypatch.setenv("REDACTION_PRESIDIO", "0")
    get_settings.cache_clear()
    monkeypatch.setattr(redaction, "_presidio", lambda *a, **k: pytest.fail("Presidio must not run"))
    try:
        text = "The shipping API uses access key AKIAIOSFODNN7EXAMPLE. Ask Jane Doe."
        out = redaction.redact(text).text
        assert "AKIAIOSFODNN7EXAMPLE" not in out and "<AWS_KEY_1>" in out
        assert "Jane Doe" in out  # names need Presidio
    finally:
        get_settings.cache_clear()
