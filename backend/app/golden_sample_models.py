"""Golden Sample (master reference photo) tables.

Kept in a separate module so master-data models stay untouched; importing
this module registers the tables on the shared Base metadata (main.py and
alembic/env.py import it) — same pattern as bulk_import_models.

A GoldenSample is ONE master photo for one view/angle of one part revision.
Revision history is scoped to (part, part_revision, view_label): approving a
new revision supersedes the previously approved revision of the same view.
The reference image is a visual aid only — it carries no acceptance limits
and no automated comparison result.

GoldenComparisonEvidence links a captured inspection photo (the original,
unmodified capture, stored as normal inspection evidence) to the exact
golden-sample revision that was overlaid when it was taken. Reference and
captured images are stored separately (different object-key prefixes) and
are never composited.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, BigInteger, CheckConstraint, Date, DateTime,
                        ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from .database import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


GOLDEN_STATUSES = ("DRAFT", "APPROVED", "SUPERSEDED")


class GoldenSample(Base):
    __tablename__ = "golden_samples"
    __table_args__ = (
        # One revision number per part + part revision + view/angle.
        UniqueConstraint("part_id", "part_revision_id", "view_label",
                         "revision_number", name="uq_golden_sample_revision"),
        CheckConstraint("status IN ('DRAFT','APPROVED','SUPERSEDED')",
                        name="ck_golden_sample_status"),
        CheckConstraint("size_bytes >= 0 AND size_bytes <= 10485760",
                        name="ck_golden_sample_size"),
        CheckConstraint("revision_number >= 1",
                        name="ck_golden_sample_revision_number"),
        Index("ix_golden_part_rev_status", "part_id", "part_revision_id",
              "status"),
        Index("ix_golden_effective", "part_revision_id", "status",
              "effective_date"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False, index=True)
    part_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=False, index=True)
    # Free-text view/angle label entered by Quality (e.g. the name Quality
    # uses for that view). No view names are invented by the system.
    view_label: Mapped[str] = mapped_column(String(128), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="DRAFT",
                                        nullable=False)
    effective_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    # Stored reference image (separate prefix from inspection evidence).
    object_key: Mapped[str] = mapped_column(String(512), unique=True,
                                            nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255),
                                                          nullable=True)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0,
                                            nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("golden_samples.id"), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    supersede_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class GoldenComparisonEvidence(Base):
    """Link: captured inspection photo <-> golden revision overlaid.

    part/machine/inspection ids are snapshotted alongside the photo link so
    the evidence trail stays readable even in isolation. The captured image
    itself is the untouched InspectionPhoto original.
    """
    __tablename__ = "golden_comparison_evidence"
    __table_args__ = (
        UniqueConstraint("inspection_photo_id",
                         name="uq_golden_evidence_photo"),
        Index("ix_golden_evidence_inspection", "inspection_id", "created_at"),
        Index("ix_golden_evidence_sample", "golden_sample_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspections.id"), nullable=False)
    inspection_photo_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspection_photos.id"), nullable=False)
    golden_sample_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("golden_samples.id"), nullable=False)
    # Snapshot of the golden revision used (survives later supersession).
    golden_revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    view_label: Mapped[str] = mapped_column(String(128), nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    part_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    captured_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    # Overlay alignment the inspector used (opacity/zoom/rotation/offsets).
    # Recorded for traceability only; it is not a measurement.
    overlay_settings: Mapped[dict] = mapped_column(JSON, default=dict,
                                                   nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
