"""Dispatch & Label Verification Gate entities (Module 1).

A dispatch session is one shipment picklist (customer + dock +
expected part/revision/qty). Every physical box scan is an
idempotent dispatch_scans row (client_event_id UNIQUE — a replay
returns the prior verdict, never double-counts shipped qty) with a
fail-closed verdict OK / BLOCK / WAIVED and structured
blocking_reasons JSON. A QM waiver is unique per scan and carries a
denormalized scanned_by so the four-eyes rule (approver != scanner)
is a DB CHECK, not only service logic.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, Enum,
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


DISPATCH_SESSION_STATUSES = ("OPEN", "VERIFIED", "BLOCKED", "CLOSED")
DISPATCH_VERDICTS = ("OK", "BLOCK", "WAIVED")


class DispatchSession(Base, TimestampMixin):
    __tablename__ = "dispatch_sessions"
    __table_args__ = (
        UniqueConstraint("dispatch_no", name="uq_dispatch_no"),
        CheckConstraint("expected_qty > 0",
                        name="ck_dispatch_expected_qty"),
        Index("ix_dispatch_status_created", "status", "created_at"),
        Index("ix_dispatch_dock_created", "dock_code", "created_at"),
        Index("ix_dispatch_part_created", "expected_part_id",
              "created_at"),
        Index("ix_dispatch_revision", "expected_revision_id"),
        Index("ix_dispatch_created_by", "created_by"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    # DSP-YYYY-NNNN, allocated server-side in dispatch_service.
    dispatch_no: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(255),
                                               nullable=False)
    dock_code: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    expected_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("part_revisions.id"), nullable=False)
    expected_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*DISPATCH_SESSION_STATUSES, name="dispatch_session_status"),
        default="OPEN", nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    # Demo seeds are labelled, never presented as real shipments.
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False,
                                          server_default="0",
                                          nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    expected_part = relationship("Part")
    expected_revision = relationship("PartRevision")
    created_by_user = relationship("User", foreign_keys=[created_by])
    closed_by_user = relationship("User", foreign_keys=[closed_by])
    scans: Mapped[list["DispatchScan"]] = relationship(
        back_populates="session",
        order_by="DispatchScan.scanned_at, DispatchScan.id")


class DispatchScan(Base):
    __tablename__ = "dispatch_scans"
    __table_args__ = (
        UniqueConstraint("client_event_id",
                         name="uq_dispatch_scan_client_event"),
        CheckConstraint(
            "parsed_qty IS NULL OR parsed_qty > 0",
            name="ck_dispatch_scan_parsed_qty"),
        Index("ix_dispatch_scan_session", "session_id", "scanned_at"),
        Index("ix_dispatch_scan_verdict", "verdict", "scanned_at"),
        Index("ix_dispatch_scan_material_batch", "material_batch_id"),
        Index("ix_dispatch_scan_scanned_by", "scanned_by"),
        Index("ix_dispatch_scan_lot", "internal_lot_code"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dispatch_sessions.id"), nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128),
                                                 nullable=False)
    internal_lot_code: Mapped[str] = mapped_column(String(128),
                                                   nullable=False)
    customer_label_raw: Mapped[str] = mapped_column(Text,
                                                    nullable=False)
    parsed_part_no: Mapped[str | None] = mapped_column(String(64),
                                                       nullable=True)
    parsed_rev: Mapped[str | None] = mapped_column(String(32),
                                                   nullable=True)
    parsed_qty: Mapped[int | None] = mapped_column(Integer,
                                                   nullable=True)
    verdict: Mapped[str] = mapped_column(
        Enum(*DISPATCH_VERDICTS, name="dispatch_scan_verdict"),
        nullable=False)
    # Structured [{code, message, ...}] — exact failing reasons,
    # never a vague "invalid".
    blocking_reasons: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False)
    material_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("material_batches.id"), nullable=True)
    scanned_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    scanned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    session: Mapped[DispatchSession] = relationship(
        back_populates="scans")
    scanned_by_user = relationship("User", foreign_keys=[scanned_by])
    waiver: Mapped["DispatchWaiver | None"] = relationship(
        back_populates="scan", uselist=False)


class DispatchWaiver(Base, TimestampMixin):
    __tablename__ = "dispatch_waivers"
    __table_args__ = (
        UniqueConstraint("scan_id", name="uq_dispatch_waiver_scan"),
        # Four-eyes at the DB layer: scanned_by is denormalized from
        # the scan at waiver time so this CHECK is enforceable.
        CheckConstraint("approved_by <> scanned_by",
                        name="ck_dispatch_waiver_four_eyes"),
        CheckConstraint("length(reason) >= 15",
                        name="ck_dispatch_waiver_reason_len"),
        Index("ix_dispatch_waiver_approved_by", "approved_by"),
        Index("ix_dispatch_waiver_scanned_by", "scanned_by"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    scan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dispatch_scans.id"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    scanned_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    scan: Mapped[DispatchScan] = relationship(back_populates="waiver")
    approved_by_user = relationship("User",
                                    foreign_keys=[approved_by])
