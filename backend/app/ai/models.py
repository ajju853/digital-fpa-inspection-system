"""AI RAG tables (additive only; zero changes to core tables).

ai_documents   one row per indexed revision of a source entity;
               is_current=True is the only retrievable revision
               (atomic swap on template publish / supersession).
ai_chunks      chunk text + embedding (JSON vector; dev SQLite /
               prod swappable to pgvector/Qdrant via vector_ref).
ai_index_outbox durable indexing events written in the same DB
               transaction as the source change (no lost events).
ai_interactions audit: query HASH + length only, never raw query,
               tokens, passwords or PDF contents.

role_scope is a comma-delimited role list (",INSPECTOR,...") so the
retriever can hard-prefilter in portable SQL (LIKE '%,ROLE,%') on
both SQLite and PostgreSQL before any BM25/vector scoring runs.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime,
                        Float, ForeignKey, Index, Integer, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from ..database import Base
from ..models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


ALL_ROLES = ("INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER",
             "ADMINISTRATOR", "STORE_RECEIVER")
QUALITY_ROLES = ("INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER",
                 "ADMINISTRATOR")
QE_QM = ("QUALITY_ENGINEER", "QUALITY_MANAGER")
QE_QM_ADMIN = ("QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR")

# Blueprint p.3 5-role knowledge matrix, encoded per source type.
# Draft/unpublished templates, audit logs, users/secrets are NEVER
# indexed (extractors allowlist), so they have no entry here.
ROLE_SCOPE_BY_SOURCE = {
    # Published checklist/template: store blocked.
    "TEMPLATE": QUALITY_ROLES,
    # Golden sample notes: store blocked.
    "GOLDEN": QUALITY_ROLES,
    # Gauge certs/status: store blocked.
    "GAUGE": QUALITY_ROLES,
    # Own inspections: inspector owner-only (SQL owner filter),
    # QE/QM all, Admin view, store blocked.
    "INSPECTION": QUALITY_ROLES,
    # Closed NCR/8D lessons: inspector summary, QE/QM/Admin, store blocked.
    "NCR": QUALITY_ROLES,
    # Supplier SCAR: QE/QM (+Admin view), inspector/store blocked.
    "SCAR": QE_QM_ADMIN,
    # GRN / material receiving: store's only corpus (+QE/QM/Admin).
    "GRN": ("STORE_RECEIVER",) + QE_QM_ADMIN,
    # SOP Vault (V2): default quality roles; each SopDocument carries
    # its own role_scope which the extractor stamps verbatim, so a
    # store-scoped SOP is possible only by explicit QM/QE choice.
    "SOP": QUALITY_ROLES,
    # Module 1 dispatch scans: Store/QE/QM/Admin (dock register).
    # Inspector is blocked in SQL prefilter — a blocked shipment's
    # reasons are a dock/quality surface, not inspector corpus.
    "DISPATCH_SCAN": ("STORE_RECEIVER",) + QE_QM_ADMIN,
    # Operator skill certification (Module 2 ILUO): quality roles;
    # inspector owner-only via the retriever SQL owner clause
    # (own certs only), QE/QM/Admin all, store blocked.
    "SKILL_CERT": QUALITY_ROLES,
    # Module 4: customer complaints QE/QM/Admin (Inspector/Store
    # blocked); debit notes are financial — QM/Admin ONLY, never
    # Inspector/Store/QE retrieval.
    "CUSTOMER_COMPLAINT": QE_QM_ADMIN,
    "DEBIT_NOTE": ("QUALITY_MANAGER", "ADMINISTRATOR"),
    # Module 5 mold life/PM: quality roles, store blocked. Retrieval
    # SQL-prefilters on the stamped role_scope before ranking.
    "MOLD_PM": QUALITY_ROLES,
}

SOURCE_TYPES = tuple(ROLE_SCOPE_BY_SOURCE)


def role_scope_str(roles) -> str:
    return "," + ",".join(roles) + ","


class AiDocument(Base, TimestampMixin):
    __tablename__ = "ai_documents"
    __table_args__ = (
        UniqueConstraint("source_type", "source_id", "sha256",
                         name="uq_ai_doc_source_sha"),
        Index("ix_ai_doc_current_source", "is_current", "source_type"),
        Index("ix_ai_doc_current_source_updated", "is_current",
              "source_type", "updated_at"),
        Index("ix_ai_doc_source_current", "source_type", "source_id",
              "is_current"),
        Index("ix_ai_doc_machine_part", "machine_id", "part_id"),
        CheckConstraint(
            "source_type IN ('TEMPLATE','GOLDEN','GAUGE','INSPECTION',"
            "'NCR','SCAR','GRN','SOP','DISPATCH_SCAN','SKILL_CERT',"
            "'CUSTOMER_COMPLAINT','DEBIT_NOTE','MOLD_PM')",
            name="ck_ai_doc_source_type"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # Stringified source entity id (template id for TEMPLATE so a new
    # published version swaps the same logical document).
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    rev_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    role_scope: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    # Internal UI route only (e.g. /ncr, /inspections/<id> — must match
    # a route registered in web/src/App.tsx); never an external URL.
    internal_route: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    is_current: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False)
    chunks: Mapped[list["AiChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan",
        order_by="AiChunk.chunk_idx")


class AiChunk(Base, TimestampMixin):
    __tablename__ = "ai_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_idx",
                         name="uq_ai_chunk_doc_idx"),
        Index("ix_ai_chunk_document", "document_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_documents.id", ondelete="CASCADE"), nullable=False)
    chunk_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    section_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    token_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    embed_model: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    # Dev vector store: JSON float list. Prod may move vectors to
    # pgvector/Qdrant and keep only vector_ref here.
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    vector_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    document: Mapped[AiDocument] = relationship(back_populates="chunks")


OUTBOX_STATUSES = ("PENDING", "PROCESSING", "DONE", "FAILED")


class AiIndexOutbox(Base, TimestampMixin):
    __tablename__ = "ai_index_outbox"
    __table_args__ = (
        Index("ix_ai_outbox_status_locked", "status", "locked_until"),
        Index("ix_ai_outbox_entity", "entity_type", "entity_id"),
        CheckConstraint(
            "status IN ('PENDING','PROCESSING','DONE','FAILED')",
            name="ck_ai_outbox_status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict,
                                          nullable=False)


INTERACTION_MODES = ("CHAT", "DRAFT_NCR_5WHY", "DRAFT_SHIFT_BRIEF",
                     "DRAFT_SCAR_TRIAGE")


class AiInteraction(Base):
    __tablename__ = "ai_interactions"
    __table_args__ = (
        Index("ix_ai_interaction_user_created", "user_id", "created_at"),
        Index("ix_ai_interaction_mode_created", "mode", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    # SHA-256 of the query + its length; raw text is never stored.
    query_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    query_len: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    cited_doc_ids: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    refused: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    latency_ms: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    feedback: Mapped[str | None] = mapped_column(
        String(8), nullable=True)  # UP / DOWN
    # LLMOps observability (no raw query/answer stored): latency
    # decomposition + cache/prompt provenance for p50/p95 tuning.
    ttft_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    retrieval_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    retrieved_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    cache_hit: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(
        String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


SOP_VERSION_STATUSES = ("DRAFT", "OCR_CHECK", "PENDING", "APPROVED",
                        "ARCHIVED")
SOP_PARSERS = ("PYPDF", "OCR")
FEEDBACK_REASONS = ("MISSING_SOP", "OUTDATED_REV", "LANGUAGE",
                    "UNHELPFUL")
FEEDBACK_STATUSES = ("OPEN", "RESOLVED")


class SopDocument(Base, TimestampMixin):
    """SOP Vault logical document; versions carry the PDF + status."""
    __tablename__ = "sop_documents"
    __table_args__ = (
        UniqueConstraint("doc_code", name="uq_sop_doc_code"),
        Index("ix_sop_doc_machine_part", "machine_id", "part_id"),
        Index("ix_sop_doc_active_category", "is_active", "category"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    doc_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    category: Mapped[str | None] = mapped_column(String(128),
                                                 nullable=True)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    # Comma-delimited ",ROLE,..." like AiDocument.role_scope.
    role_scope: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True,
                                            nullable=False)
    versions: Mapped[list["SopVersion"]] = relationship(
        back_populates="document", cascade="all, delete-orphan",
        order_by="SopVersion.created_at")


class SopVersion(Base, TimestampMixin):
    """One uploaded revision. Only APPROVED is ever indexed/citable;
    DRAFT/OCR_CHECK/PENDING/ARCHIVED never enter the RAG corpus."""
    __tablename__ = "sop_versions"
    __table_args__ = (
        UniqueConstraint("sop_document_id", "rev_code",
                         name="uq_sop_version_doc_rev"),
        Index("ix_sop_version_doc_status", "sop_document_id", "status"),
        CheckConstraint(
            "status IN ('DRAFT','OCR_CHECK','PENDING','APPROVED',"
            "'ARCHIVED','REJECTED')", name="ck_sop_version_status"),
        CheckConstraint("parser IN ('PYPDF','OCR','FALLBACK')",
                        name="ck_sop_version_parser"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    sop_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sop_documents.id", ondelete="CASCADE"),
        nullable=False)
    rev_code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PENDING",
                                        nullable=False)
    # Server-generated relative key under STORAGE_DIR/sop_vault/.
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, default=0,
                                            nullable=False)
    parser: Mapped[str] = mapped_column(String(16), default="PYPDF",
                                        nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text,
                                                       nullable=True)
    # Staged routing metadata (H1): an upload must not widen/change
    # the live approved revision's title/category/scope/machine/part
    # before QM approval. These are applied to SopDocument only in
    # the approve transaction. NULL on pre-fix rows = keep live doc.
    staged_title: Mapped[str | None] = mapped_column(
        String(512), nullable=True)
    staged_category: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    staged_machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    staged_part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    staged_role_scope: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    document: Mapped[SopDocument] = relationship(
        back_populates="versions")


class AiFeedbackTicket(Base, TimestampMixin):
    """Down-vote triage ticket. ZERO raw prompt / PII by design:
    only reason code + role + optional machine/part context."""
    __tablename__ = "ai_feedback_tickets"
    __table_args__ = (
        Index("ix_ai_feedback_status_created", "status", "created_at"),
        Index("ix_ai_feedback_interaction", "interaction_id"),
        CheckConstraint(
            "reason_code IN ('MISSING_SOP','OUTDATED_REV','LANGUAGE',"
            "'UNHELPFUL')", name="ck_ai_feedback_reason"),
        CheckConstraint("status IN ('OPEN','RESOLVED')",
                        name="ck_ai_feedback_status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    interaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_interactions.id"), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="OPEN",
                                        nullable=False)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
