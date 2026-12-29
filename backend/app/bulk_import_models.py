"""Bulk-import + QR-label tables (Phase 5).

Kept in a separate module so master-data models stay untouched; importing
this module registers the tables on the shared Base metadata (main.py and
alembic/env.py import it).

Extension tables (machine_details / part_details) hold import fields that
have no column on Machine/Part (machine_type, location, product_category,
customer_reference) instead of overloading description text.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, ForeignKey,
                        Index, Integer, String, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from .database import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('machines','parts','checkpoints')",
            name="ck_import_jobs_entity"),
        CheckConstraint(
            "status IN ('PREVIEWED','COMMITTED','FAILED')",
            name="ck_import_jobs_status"),
        CheckConstraint(
            "mode IN ('create_only','create_or_update')",
            name="ck_import_jobs_mode"),
        Index("ix_import_jobs_uploader_created", "uploaded_by", "created_at"),
        # History read filters entity_type IN (...) ORDER BY created_at
        # DESC; without this it scans rows carrying parsed_rows JSON.
        Index("ix_import_jobs_entity_created", "entity_type", "created_at"),
        Index("ix_import_jobs_sha_entity", "file_sha256", "entity_type"),
        # Atomic idempotency guard: at most one COMMITTED job per
        # (uploader, entity, exact file). The preview/commit duplicate
        # check is check-then-act, so two concurrent commits of the same
        # file both pass it; this partial unique index makes the loser
        # fail with IntegrityError at flush/commit, which commit_import
        # maps to a clean 409 instead of a 500 (or a double import in
        # create_or_update mode, where no row-level unique constraint
        # would fire). PREVIEWED/FAILED jobs are unconstrained, so
        # re-previewing / retrying stays possible. Partial indexes are
        # supported by both SQLite and Postgres.
        Index("uq_import_jobs_committed_file", "uploaded_by", "entity_type",
              "file_sha256", unique=True,
              sqlite_where=text("status = 'COMMITTED'"),
              postgresql_where=text("status = 'COMMITTED'")),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PREVIEWED",
                                        nullable=False)
    mode: Mapped[str] = mapped_column(String(32), default="create_only",
                                      nullable=False)
    counts: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    errors: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # Parsed + validated rows captured at preview; commit applies these
    # (never re-reads the uploaded file), so what was previewed is what
    # gets written.
    parsed_rows: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    committed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


class QrLabelDownload(Base):
    __tablename__ = "qr_label_downloads"
    __table_args__ = (
        Index("ix_qr_label_downloads_user_created", "generated_by", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    generated_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    machine_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    regenerated: Mapped[bool] = mapped_column(Boolean, default=False,
                                              nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class MachineDetails(Base):
    __tablename__ = "machine_details"
    # FPA-QA-014: unique constraint + plain index as migrated;
    # Column(unique=True, index=True) declares a UNIQUE index and
    # made `alembic check` report drift on a fresh DB.
    __table_args__ = (
        UniqueConstraint("machine_id"),
        Index("ix_machine_details_machine_id", "machine_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id", ondelete="CASCADE"), nullable=False)
    machine_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class PartDetails(Base):
    __tablename__ = "part_details"
    __table_args__ = (  # FPA-QA-014: see MachineDetails note above.
        UniqueConstraint("part_id"),
        Index("ix_part_details_part_id", "part_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id", ondelete="CASCADE"), nullable=False)
    product_category: Mapped[str | None] = mapped_column(String(128),
                                                         nullable=True)
    customer_reference: Mapped[str | None] = mapped_column(String(255),
                                                           nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
