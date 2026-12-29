"""Containment / Quarantine entities (Phase 2).

NG material is placed on HOLD with a unique Hold Tag, a mandatory
lot/batch traceability key, and an append-only custody ledger
(quarantine_movements). Safety invariants:
- hold_tag_no unique, HLD-YYYY-XXXX; client_event_id unique
  (idempotent create replay, never a second hold);
- CHECK 0 <= qty_remaining <= qty_initial and qty_initial > 0;
- batch_lot is mandatory (lot/batch traceability correction): a hold
  without a lot/batch key cannot be scoped by the release gate;
- movements are append-only: ORM update/delete raise, and no API
  route edits or deletes a movement or a record;
- ncr_id is a real FK to ncr_records (Phase 3): an open linked
  NCR blocks quarantine RELEASE / PARTIAL_RELEASE disposition.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (CheckConstraint, DateTime, Enum, ForeignKey, Index,
                        Integer, Numeric, String, Text, UniqueConstraint,
                        event)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


QUARANTINE_STATUSES = ("HOLD", "PARTIAL_RELEASE", "RELEASED",
                       "REWORKED", "SCRAPPED")
OPEN_QUARANTINE_STATUSES = ("HOLD", "PARTIAL_RELEASE")
QTY_UNITS = ("PCS", "KG", "BIN")
MOVEMENT_TYPES = ("HOLD_IN", "MOVE_LOCATION", "SORT_OK", "SORT_NG",
                  "REWORK_OUT", "SCRAP_OUT", "RELEASE_OUT")
DISPOSITIONS = ("RELEASE", "PARTIAL_RELEASE", "REWORK", "SCRAP")
# SQM-2: IQC_REJECT / IQC_HOLD holds are pre-production (no machine/
# area yet — those columns are nullable for exactly this source;
# manual containment creation still requires machine+area).
QUARANTINE_SOURCE_TYPES = ("MANUAL", "IQC_REJECT", "IQC_HOLD")


class QuarantineRecord(Base, TimestampMixin):
    __tablename__ = "quarantine_records"
    __table_args__ = (
        UniqueConstraint("hold_tag_no", name="uq_quarantine_hold_tag"),
        UniqueConstraint("client_event_id",
                         name="uq_quarantine_client_event"),
        CheckConstraint("qty_initial > 0", name="ck_quarantine_qty_initial"),
        CheckConstraint(
            "qty_remaining >= 0 AND qty_remaining <= qty_initial",
            name="ck_quarantine_qty_remaining"),
        Index("ix_quarantine_status_machine", "status", "machine_id"),
        Index("ix_quarantine_machine_part_batch", "machine_id", "part_id",
              "batch_lot"),
        Index("ix_quarantine_status_created", "status", "created_at"),
        Index("ix_quarantine_inspection", "inspection_id"),
        Index("ix_quarantine_material_batch", "material_batch_id"),
        # part_id list filter (containment_service.list_records);
        # ix_quarantine_machine_part_batch leads with machine_id.
        Index("ix_quarantine_part_created", "part_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    hold_tag_no: Mapped[str] = mapped_column(String(32), nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128),
                                                 nullable=False)
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    # Phase 3 (NCR) link: real FK; open linked NCR blocks release.
    # use_alter: ncr_records.quarantine_id points back here, so
    # the pair forms an FK cycle Alembic/SQLAlchemy must break.
    ncr_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ncr_records.id",
                   name="fk_quarantine_records_ncr_id",
                   use_alter=True), nullable=True)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    area_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("production_areas.id"), nullable=True)
    # SQM-2 lot traceability: the exact material lot on hold.
    material_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("material_batches.id"), nullable=True)
    source_type: Mapped[str] = mapped_column(
        Enum(*QUARANTINE_SOURCE_TYPES, name="quarantine_source_type"),
        default="MANUAL", server_default="MANUAL", nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    part_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    # Lot/batch traceability (mandatory where applicable — correction):
    # batch_lot always; barcode trio when the source inspection has them.
    batch_lot: Mapped[str] = mapped_column(String(128), nullable=False)
    material_lot: Mapped[str | None] = mapped_column(String(128),
                                                     nullable=True)
    supplier_lot: Mapped[str | None] = mapped_column(String(128),
                                                     nullable=True)
    internal_barcode: Mapped[str | None] = mapped_column(String(128),
                                                         nullable=True)
    external_barcode: Mapped[str | None] = mapped_column(String(128),
                                                         nullable=True)
    bin_card_barcode: Mapped[str | None] = mapped_column(String(128),
                                                         nullable=True)
    qty_initial: Mapped[object] = mapped_column(Numeric(14, 3),
                                                nullable=False)
    qty_remaining: Mapped[object] = mapped_column(Numeric(14, 3),
                                                  nullable=False)
    qty_unit: Mapped[str] = mapped_column(
        Enum(*QTY_UNITS, name="quarantine_qty_unit"),
        default="PCS", nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*QUARANTINE_STATUSES, name="quarantine_status"),
        default="HOLD", nullable=False)
    current_location: Mapped[str] = mapped_column(String(255),
                                                  nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    held_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"),
                                               nullable=False)
    released_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    release_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    disposition: Mapped[str | None] = mapped_column(String(32),
                                                    nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    part = relationship("Part")
    part_revision = relationship("PartRevision")
    inspection = relationship("Inspection")
    held_by_user = relationship("User", foreign_keys=[held_by])
    released_by_user = relationship("User", foreign_keys=[released_by])
    movements: Mapped[list["QuarantineMovement"]] = relationship(
        back_populates="quarantine",
        order_by="QuarantineMovement.created_at, QuarantineMovement.id")


class QuarantineMovement(Base):
    """Append-only custody ledger row. Never edited or deleted."""
    __tablename__ = "quarantine_movements"
    __table_args__ = (
        UniqueConstraint("client_event_id",
                         name="uq_quarantine_movement_client_event"),
        Index("ix_quarantine_movement_record_created", "quarantine_id",
              "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    quarantine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("quarantine_records.id"), nullable=False)
    movement_type: Mapped[str] = mapped_column(
        Enum(*MOVEMENT_TYPES, name="quarantine_movement_type"),
        nullable=False)
    # Signed delta applied to qty_remaining (HOLD_IN = +qty_initial,
    # *_OUT = -qty, MOVE_LOCATION/SORT_* = 0). Sum of deltas must
    # reconcile with qty_remaining.
    qty_delta: Mapped[object] = mapped_column(Numeric(14, 3),
                                              nullable=False)
    qty_after: Mapped[object] = mapped_column(Numeric(14, 3),
                                              nullable=False)
    from_location: Mapped[str | None] = mapped_column(String(255),
                                                      nullable=True)
    to_location: Mapped[str | None] = mapped_column(String(255),
                                                    nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo_key: Mapped[str | None] = mapped_column(String(512),
                                                  nullable=True)
    client_event_id: Mapped[str | None] = mapped_column(String(128),
                                                        nullable=True)
    performed_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    quarantine: Mapped[QuarantineRecord] = relationship(
        back_populates="movements")
    performed_by_user = relationship("User", foreign_keys=[performed_by])


def _append_only(mapper, connection, target):  # noqa: ARG001
    raise ValueError(
        "quarantine_movements is an append-only custody ledger: "
        "rows are never updated or deleted")


event.listen(QuarantineMovement, "before_update", _append_only)
event.listen(QuarantineMovement, "before_delete", _append_only)
