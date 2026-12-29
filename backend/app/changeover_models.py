"""Changeover Clearance entities (Phase 4) — anti-mix poka-yoke.

When a machine switches Old Part A -> New Part B, clearance forces a
scanned, photographed, four-eyes-verified line clearance before the
setup is released:
- verify-barcode rejects the from-part barcode (422 PART_MIXING_RISK),
  a duplicate barcode already consumed by another clearance
  (BARCODE_DUPLICATE), an unregistered barcode
  (BARCODE_UNREGISTERED) and a revision-mismatch barcode
  (BARCODE_REVISION_MISMATCH) — each audited before the 422.
- Clear requires all 5 mandatory checks, barcode_match_ok, >=2 proof
  photos including EMPTY_LINE + NEW_LABEL, and four-eyes
  (verified_by != requested_by). Inspector cannot clear; Admin is
  view-only.
- Clearing raises/links an FpaRequirement: clearance alone never
  approves the first piece — the release gate stays CHANGEOVER_OPEN
  while a clearance is open and FPA_REQUIRED after clearance until an
  approved FPA fulfils the requirement.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, DateTime, Enum,
                        ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


CHANGEOVER_STATUSES = ("DRAFT", "LINE_CLEARED", "SETUP_VERIFIED",
                       "CLEARED", "BLOCKED", "CANCELLED")
OPEN_CHANGEOVER_STATUSES = ("DRAFT", "LINE_CLEARED", "SETUP_VERIFIED",
                            "BLOCKED")
PHOTO_KINDS = ("EMPTY_LINE", "NEW_LABEL", "TOOL_SETUP")
MANDATORY_CHECKS = ("old_stock_removed", "bins_labels_purged",
                    "mould_tool_verified", "material_verified",
                    "poka_yoke_checked")
CHECK_LABELS = {
    "old_stock_removed": "Old stock removed from line",
    "bins_labels_purged": "Old bins & labels purged",
    "mould_tool_verified": "Mould / tool verified for new part",
    "material_verified": "Material verified for new part",
    "poka_yoke_checked": "Poka-yoke checked",
}


class ChangeoverClearance(Base, TimestampMixin):
    __tablename__ = "changeover_clearances"
    __table_args__ = (
        UniqueConstraint("clearance_number",
                         name="uq_changeover_number"),
        UniqueConstraint("client_event_id",
                         name="uq_changeover_client_event"),
        CheckConstraint(
            "from_part_id IS NULL OR from_part_id <> to_part_id "
            "OR from_part_rev_id IS NULL OR to_part_rev_id IS NULL "
            "OR from_part_rev_id <> to_part_rev_id",
            name="ck_changeover_from_to_differ"),
        CheckConstraint(
            "verified_by IS NULL OR verified_by <> requested_by",
            name="ck_changeover_four_eyes"),
        Index("ix_changeover_machine_status", "machine_id", "status"),
        Index("ix_changeover_status_created", "status", "created_at"),
        Index("ix_changeover_barcode", "scanned_new_barcode"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    clearance_number: Mapped[str] = mapped_column(String(32),
                                                  nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128),
                                                 nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("production_areas.id"), nullable=False)
    from_part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    from_part_rev_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=True)
    to_part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    to_part_rev_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=False)
    change_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("production_change_events.id"), nullable=True)
    fpa_requirement_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("fpa_requirements.id"), nullable=True)
    linked_fpa_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(*CHANGEOVER_STATUSES, name="changeover_status"),
        default="DRAFT", nullable=False)
    old_stock_removed: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    bins_labels_purged: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    mould_tool_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    material_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    poka_yoke_checked: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    checks_remarks: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    scanned_new_barcode: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    barcode_match_ok: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False)
    barcode_verified_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    barcode_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    clear_remarks: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    blocked_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    block_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    from_part = relationship("Part", foreign_keys=[from_part_id])
    from_part_rev = relationship("PartRevision",
                                 foreign_keys=[from_part_rev_id])
    to_part = relationship("Part", foreign_keys=[to_part_id])
    to_part_rev = relationship("PartRevision",
                               foreign_keys=[to_part_rev_id])
    requester = relationship("User", foreign_keys=[requested_by])
    verifier = relationship("User", foreign_keys=[verified_by])
    photos: Mapped[list["ChangeoverPhoto"]] = relationship(
        back_populates="changeover",
        order_by="ChangeoverPhoto.created_at, ChangeoverPhoto.id")

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_CHANGEOVER_STATUSES

    def missing_checks(self) -> list[str]:
        return [c for c in MANDATORY_CHECKS if not getattr(self, c)]


class ChangeoverPhoto(Base, TimestampMixin):
    __tablename__ = "changeover_photos"
    __table_args__ = (
        Index("ix_changeover_photo_co_kind", "changeover_id",
              "photo_kind"),
        CheckConstraint("size_bytes >= 0 AND size_bytes <= 10485760",
                        name="ck_changeover_photo_size"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    changeover_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("changeover_clearances.id"), nullable=False)
    photo_kind: Mapped[str] = mapped_column(
        Enum(*PHOTO_KINDS, name="changeover_photo_kind"),
        nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), unique=True,
                                            nullable=False)
    content_type: Mapped[str] = mapped_column(String(64),
                                              nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0,
                                            nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64),
                                               nullable=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    changeover: Mapped[ChangeoverClearance] = relationship(
        back_populates="photos")
