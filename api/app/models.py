"""ORM models."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class AuditEvent(Base):
    """Append-only record of every authenticated API request."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(128), index=True)
    user_id: Mapped[str | None] = mapped_column(String(128))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(255))
    status_code: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[float] = mapped_column(Float)
    client_ip: Mapped[str | None] = mapped_column(String(64))


class Document(Base):
    """An uploaded document (the encrypted file lives on disk under the tenant directory)."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    extension: Mapped[str] = mapped_column(String(10))
    size_bytes: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    characters: Mapped[int] = mapped_column(Integer)
    parser: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class IndexVersion(Base):
    """A tenant's search-index version, bumped with every upload and delete (feature 31).

    Each API instance keeps its own in-memory index per tenant; before searching it compares the
    version it loaded with this row, so a document added or removed through another instance is seen
    on the next search instead of never (the cache used to be invalidated only in the process that
    handled the change).
    """

    __tablename__ = "index_versions"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)


class Chunk(Base):
    """A retrievable passage of a document, with its embedding (float32 bytes).

    The passage text and its section heading are Fernet-encrypted, like the
    uploaded file itself, so the database never holds document content in clear.
    """

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(32), ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    text_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class Framework(Base):
    """A compliance framework (NIST CSF 2.0, ISO/IEC 27001:2022, CIS Controls v8, SOC 2)."""

    __tablename__ = "frameworks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    unit: Mapped[str] = mapped_column(String(32))
    url: Mapped[str] = mapped_column(String(300))
    source_note: Mapped[str] = mapped_column(String(500))


class FrameworkRequirement(Base):
    """One requirement of a framework (a CSF subcategory, an Annex A control, a CIS safeguard, a SOC 2 criterion)."""

    __tablename__ = "framework_requirements"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # "<framework>:<ref>"
    framework_id: Mapped[str] = mapped_column(String(32), ForeignKey("frameworks.id"), index=True)
    ref: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(500))
    group: Mapped[str] = mapped_column(String(200))
    ordinal: Mapped[int] = mapped_column(Integer)


class Control(Base):
    """A Cyber.AI control: one question that can satisfy requirements in several frameworks."""

    __tablename__ = "controls"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    domain: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(300))
    question: Mapped[str] = mapped_column(String(500))
    ordinal: Mapped[int] = mapped_column(Integer)


class ControlMapping(Base):
    __tablename__ = "control_mappings"

    control_id: Mapped[str] = mapped_column(String(32), ForeignKey("controls.id"), primary_key=True)
    requirement_id: Mapped[str] = mapped_column(String(64), ForeignKey("framework_requirements.id"), primary_key=True)


class ControlResponse(Base):
    """A graded questionnaire answer for one control. The latest per tenant and control counts."""

    __tablename__ = "control_responses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    control_id: Mapped[str] = mapped_column(String(32), ForeignKey("controls.id"), index=True)
    answer_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    label: Mapped[str] = mapped_column(String(16))
    maturity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confidence: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class PlanExport(Base):
    """A remediation action exported as a ticket (feature 9), to measure how many become tickets."""

    __tablename__ = "plan_exports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    control_id: Mapped[str] = mapped_column(String(32), ForeignKey("controls.id"))
    target: Mapped[str] = mapped_column(String(16))  # jira-csv | github
    reference: Mapped[str | None] = mapped_column(String(500), nullable=True)  # issue URL when known
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class GeneratedDocument(Base):
    """A generated policy or tabletop exercise (feature 11) and its optional expert review."""

    __tablename__ = "generated_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # policy | tabletop
    domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    words: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)  # reviewer's 1-5 rating
    hours_to_draft: Mapped[float | None] = mapped_column(Float, nullable=True)  # reviewer's estimate
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VerificationRun(Base):
    """A comparison of answers with live configuration evidence (feature 12)."""

    __tablename__ = "verification_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    source: Mapped[str] = mapped_column(String(16))  # prowler | aws
    checks: Mapped[int] = mapped_column(Integer)
    controls: Mapped[int] = mapped_column(Integer)
    answers_verified: Mapped[int] = mapped_column(Integer)
    mismatches: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    report_encrypted: Mapped[bytes] = mapped_column(LargeBinary)  # per-control evidence (resource ids), encrypted


class StackItem(Base):
    """A product in the organisation's technology stack (feature 13)."""

    __tablename__ = "stack_items"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    product_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source: Mapped[str] = mapped_column(String(16))  # document | manual
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ThreatAlert(Base):
    """A feed item matched to the organisation's stack, kept so relevance and timeliness can be measured."""

    __tablename__ = "threat_alerts"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    key: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(16))  # kev | nvd | advisory
    item_id: Mapped[str] = mapped_column(String(255))
    product_id: Mapped[str] = mapped_column(String(64))
    published: Mapped[str] = mapped_column(String(32))
    kev_date_added: Mapped[str | None] = mapped_column(String(10), nullable=True)
    first_shown_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    relevant: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # the user's mark
    marked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Vendor(Base):
    """A third party the organisation assesses (feature 14)."""

    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    name: Mapped[str] = mapped_column(String(200))
    criticality: Mapped[str] = mapped_column(String(8))  # low | medium | high
    contact_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class VendorAssessment(Base):
    """One questionnaire sent to (or imported from) a vendor."""

    __tablename__ = "vendor_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    questionnaire: Mapped[str] = mapped_column(String(16))  # full | lite | import
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # sha256 of the link token
    status: Mapped[str] = mapped_column(String(16))  # sent | in_progress | submitted | revoked
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    draft_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class VendorAnswer(Base):
    """A graded vendor answer; ``auto`` = graded with enough confidence to need no review."""

    __tablename__ = "vendor_answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("vendor_assessments.id"), index=True)
    control_id: Mapped[str] = mapped_column(String(32))
    answer_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    source_question_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    label: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(16))
    auto: Mapped[bool] = mapped_column(Boolean)
    reviewer_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReportRun(Base):
    """One generated report: format, time to generate, and its size in sections and charts."""

    __tablename__ = "report_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    format: Mapped[str] = mapped_column(String(8))
    seconds: Mapped[float] = mapped_column(Float)
    sections: Mapped[int] = mapped_column(Integer)
    charts: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ReportFeedback(Base):
    """A user's 0-10 "would you recommend this report" rating, for NPS."""

    __tablename__ = "report_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    score: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class OrgProfile(Base):
    """Industry and size for benchmarks; ``share_benchmark`` = include this organisation in peer averages."""

    __tablename__ = "org_profiles"

    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    industry: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size: Mapped[str | None] = mapped_column(String(16), nullable=True)
    share_benchmark: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class AssessmentSnapshot(Base):
    """A saved assessment: the label per control and the scores computed from them."""

    __tablename__ = "assessment_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    labels_json: Mapped[str] = mapped_column(String)
    answered: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    domains_json: Mapped[str] = mapped_column(String)
    frameworks_json: Mapped[str] = mapped_column(String)


class ResponseExplanation(Base):
    """Why the grader gave a response its label: the cues it matched (feature 17)."""

    __tablename__ = "response_explanations"

    response_id: Mapped[int] = mapped_column(ForeignKey("control_responses.id"), primary_key=True)
    cues_json: Mapped[str] = mapped_column(String)


class ReviewDecision(Base):
    """An analyst accepting or overriding an AI grade; overrides are labelled examples for evaluation."""

    __tablename__ = "review_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    control_id: Mapped[str] = mapped_column(String(32), index=True)
    response_id: Mapped[int] = mapped_column(ForeignKey("control_responses.id"), index=True)
    reviewer: Mapped[str] = mapped_column(String(128))
    decision: Mapped[str] = mapped_column(String(16))  # accepted | overridden
    ai_label: Mapped[str] = mapped_column(String(16))
    ai_confidence: Mapped[float] = mapped_column(Float)
    final_label: Mapped[str] = mapped_column(String(16))
    comment_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class GradeProvenance(Base):
    """Which model produced an AI grade (feature 29), so reviewer overrides can be counted per model."""

    __tablename__ = "grade_provenance"

    response_id: Mapped[int] = mapped_column(ForeignKey("control_responses.id"), primary_key=True)
    model: Mapped[str] = mapped_column(String(200))


class ShadowGrade(Base):
    """A challenger model's grade of a stored answer (feature 30): compared, never shown or scored."""

    __tablename__ = "shadow_grades"

    response_id: Mapped[int] = mapped_column(ForeignKey("control_responses.id"), primary_key=True)
    model: Mapped[str] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(16))
    maturity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seconds: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ResponseAuthor(Base):
    """Who recorded an answer (feature 18: people per assessment)."""

    __tablename__ = "response_authors"

    response_id: Mapped[int] = mapped_column(ForeignKey("control_responses.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)


class TeamMember(Base):
    """A member of an organisation's workspace and their role."""

    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    user_id: Mapped[str] = mapped_column(String(128))
    display_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(16))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Assignment(Base):
    """A question assigned to a member, optionally with a due date; closed when superseded."""

    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    control_id: Mapped[str] = mapped_column(String(32), index=True)
    assignee: Mapped[str] = mapped_column(String(128), index=True)
    assigned_by: Mapped[str] = mapped_column(String(128))
    due: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ParseJob(Base):
    """A document parsed in the background (feature 19), with its progress."""

    __tablename__ = "parse_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    filename: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(16))  # queued | parsing | indexing | done | failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(String(200), default="")
    document_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser: Mapped[str | None] = mapped_column(String(32), nullable=True)
    extension: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChatSession(Base):
    """A saved chat conversation; private to the user who started it."""

    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class ChatMessage(Base):
    """One chat message (text encrypted at rest) with its citations and timing."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    citations_json: Mapped[str] = mapped_column(String, default="[]")
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True)  # llm | extractive | none
    first_token_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class DocumentRedaction(Base):
    """How many values of each type were redacted from a document before indexing (feature 21).

    Only counts are kept; the redacted values themselves are never stored.
    """

    __tablename__ = "document_redactions"

    document_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    counts_json: Mapped[str] = mapped_column(String, default="{}")
