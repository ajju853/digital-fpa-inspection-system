"""Change-Trigger FPA entities (production change events, FPA requirements,
versioned trigger configuration).

Kept in their own module (like intelligence/models.py and
bulk_import_models.py) so the feature is disjoint from core models.py.
UUID PKs, TimestampMixin, portable types for PostgreSQL + SQLite tests.

Safety invariants enforced by the service layer + schema:
- one FPA requirement per production change event (unique FK) — the same
  event can never create two requirements;
- client_event_id is unique — a retried submission of the same event is a
  replay, never a second event;
- requirements are never deleted by the API and never auto-approve an
  inspection; an approved FPA is never modified by this feature.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Enum, ForeignKey, Index,
                        Integer, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


CHANGE_TYPES = ("MOULD", "MATERIAL", "OPERATOR", "SHIFT", "PROCESS", "OTHER")
REQUIREMENT_STATUSES = ("PENDING", "CONFIRMED", "FULFILLED", "WAIVED")
OPEN_REQUIREMENT_STATUSES = ("PENDING", "CONFIRMED")


class ChangeTriggerConfig(Base, TimestampMixin):
    """Versioned trigger rules. Exactly one row is active; updating creates
    a new version (history preserved), mirroring QualityAlertConfig.

    `rules` shape: {"MOULD": {"enabled": bool}, "MATERIAL": {...},
    "OPERATOR": {...}, "SHIFT": {...}, "OTHER": {...}}
    `exclusions` shape: {"machine_ids": [uuid...], "part_ids": [...],
    "area_ids": [...]} — an excluded machine/part/area never raises a
    requirement (the event is still recorded + audited).
    `minimum_conditions` shape: {"require_reason": bool,
    "suppress_duplicate_pending": bool,
    "suppress_if_approved_fpa_after_change": bool}
    """
    __tablename__ = "change_trigger_configs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    version: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rules: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    exclusions: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    minimum_conditions: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class ProductionChangeEvent(Base, TimestampMixin):
    """A recorded production change on one machine (and optionally one part).

    Mould/material/operator/shift are free-text identifiers: the system has
    no mould/material/operator master tables, so inventing master data here
    would be fabrication — Quality can add masters later without changing
    this record shape. `changed_by` is the authenticated user recording the
    change; `operator_name` is the production operator involved, if known.
    """
    __tablename__ = "production_change_events"
    __table_args__ = (
        UniqueConstraint("client_event_id", name="uq_change_event_client_id"),
        Index("ix_change_event_machine_occurred", "machine_id", "occurred_at"),
        Index("ix_change_event_changed_by", "changed_by", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    # Client-generated idempotency identity (mobile generates a UUID per
    # form instance). Unique: the same event submitted twice = one row.
    client_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("machines.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    part_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parts.id"), nullable=True)
    part_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    change_types: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    previous_mould: Mapped[str | None] = mapped_column(String(128), nullable=True)
    new_mould: Mapped[str | None] = mapped_column(String(128), nullable=True)
    previous_material: Mapped[str | None] = mapped_column(String(128), nullable=True)
    new_material: Mapped[str | None] = mapped_column(String(128), nullable=True)
    previous_operator: Mapped[str | None] = mapped_column(String(128), nullable=True)
    new_operator: Mapped[str | None] = mapped_column(String(128), nullable=True)
    previous_shift: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_shift: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_process: Mapped[str | None] = mapped_column(String(128), nullable=True)
    new_process: Mapped[str | None] = mapped_column(String(128), nullable=True)
    operator_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    shift_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    # Evaluation outcome, frozen at recording time against the config
    # version that produced it (later config changes never rewrite history).
    fpa_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    evaluation: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    config_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    part = relationship("Part")
    part_revision = relationship("PartRevision")
    changed_by_user = relationship("User", foreign_keys=[changed_by])
    requirement: Mapped["FpaRequirement | None"] = relationship(
        back_populates="change_event", uselist=False)


class FpaRequirement(Base, TimestampMixin):
    """A PENDING First Piece Approval requirement raised by one change event.

    Lifecycle: PENDING -> CONFIRMED (QE review confirms it stands)
    -> FULFILLED (a submitted FPA inspection for the machine/part is linked)
    or PENDING/CONFIRMED -> WAIVED (QE review, remarks required).
    Linking an inspection never changes that inspection's status — this
    feature never auto-approves and never touches an approved FPA.
    """
    __tablename__ = "fpa_requirements"
    __table_args__ = (
        UniqueConstraint("change_event_id", name="uq_fpa_req_change_event"),
        Index("ix_fpa_req_status_machine", "status", "machine_id"),
        Index("ix_fpa_req_machine_part_status", "machine_id", "part_id", "status"),
        # Work-queue read filters status ORDER BY created_at DESC
        # LIMIT n; status_machine cannot serve the ordering (single-
        # status filter verified index-ordered, no temp B-tree).
        Index("ix_fpa_req_status_created", "status", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    change_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("production_change_events.id"), nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("machines.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    part_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("parts.id"), nullable=True)
    part_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(*REQUIREMENT_STATUSES, name="fpa_requirement_status"),
        default="PENDING", nullable=False)
    reasons: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    config_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    linked_inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    fulfilled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fulfilled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_action: Mapped[str | None] = mapped_column(String(32), nullable=True)
    review_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    change_event: Mapped[ProductionChangeEvent] = relationship(back_populates="requirement")
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    part = relationship("Part")
    part_revision = relationship("PartRevision")
    linked_inspection = relationship("Inspection", foreign_keys=[linked_inspection_id])


class FpaValidityPolicy(Base, TimestampMixin):
    """Versioned FPA validity + release-gate policy (Phase 1).

    Exactly one row is active; updating creates a new version (history
    preserved), mirroring ChangeTriggerConfig. Shipped defaults are
    proposed/DEMO (is_demo=True) until Quality confirms official values:
    24h validity, 60min expiring-soon window, no expiry on shift change.
    """
    __tablename__ = "fpa_validity_policies"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    version: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    validity_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    expiring_soon_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    expire_on_shift_change: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    block_on_expired: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    block_on_missing_fpa: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    block_on_open_requirement: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    block_on_quarantine: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    block_on_changeover: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
