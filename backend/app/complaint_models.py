"""Module 4 — Customer Complaints & Debit Notes.

A complaint atomically owns a linked internal NcrRecord (the 8D
engine is reused, never duplicated). Debit notes are a quality
claim calculation + QM 4-eyes sign-off only: GST/IRN/GL posting
stays in the ERP/Tally (erp_ref_no links the two). Money is
Decimal Numeric, server-computed; approved notes are immutable
(service-enforced 409, CHECK mirrors the 4-eyes rule).
"""
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (CheckConstraint, DateTime, Enum, ForeignKey,
                        Index, Integer, JSON, Numeric, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


SEVERITIES = ("LOW", "MED", "HIGH", "CRITICAL")
# Complaint severity -> linked NCR severity. HIGH/CRITICAL map to
# MAJOR/CRITICAL, which is exactly the NCR engine's FULL_8D set;
# LOW/MED map to MINOR (correction/containment + verification).
NCR_SEVERITY = {"LOW": "MINOR", "MED": "MINOR",
                "HIGH": "MAJOR", "CRITICAL": "CRITICAL"}
COMPLAINT_STATUSES = ("OPEN", "CONTAINED", "CAPA", "CLOSED")
DEBIT_STATUSES = ("DRAFT", "REVIEW", "APPROVED", "REJECTED")
CHARGE_TYPES = ("SORTING", "FREIGHT", "REPLACEMENT", "REWORK",
                "PENALTY")
# SLA offsets from complaint creation (IST wall-clock deadlines).
SLA_OFFSETS_HOURS = {"D3": 24, "D4": 7 * 24, "D6": 14 * 24,
                     "D8": 30 * 24}


class CustomerComplaint(Base, TimestampMixin):
    __tablename__ = "customer_complaints"
    __table_args__ = (
        UniqueConstraint("complaint_no", name="uq_complaint_no"),
        CheckConstraint("reported_qty >= 0",
                        name="ck_complaint_reported_qty"),
        Index("ix_complaint_status_created", "status", "created_at"),
        Index("ix_complaint_customer", "customer_name"),
        Index("ix_complaint_part_status", "part_id", "status"),
        Index("ix_complaint_ncr", "ncr_id"),
        Index("ix_complaint_assigned_status", "assigned_to", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    complaint_no: Mapped[str] = mapped_column(String(32),
                                              nullable=False)
    customer_name: Mapped[str] = mapped_column(String(255),
                                               nullable=False)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    affected_lot_code: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    reported_qty: Mapped[int] = mapped_column(Integer, default=0,
                                              nullable=False)
    severity: Mapped[str] = mapped_column(
        Enum(*SEVERITIES, name="complaint_severity"),
        default="MED", nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    d3_due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    d4_due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    d6_due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    d8_due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*COMPLAINT_STATUSES, name="complaint_status"),
        default="OPEN", nullable=False)
    ncr_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ncr_records.id"), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    # Evidence metadata list [{key, content_type, sha256,
    # size_bytes, uploaded_by, uploaded_at, client_event_id}];
    # bytes live under storage_dir/complaint-evidence/<id>/ and the
    # key is never a public URL. client_event_id makes the mobile
    # offline-vault replay idempotent.
    evidence_files: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    closure_note: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    part = relationship("Part")
    ncr = relationship("NcrRecord")
    creator = relationship("User", foreign_keys=[created_by])
    assignee = relationship("User", foreign_keys=[assigned_to])
    debit_notes: Mapped[list["DebitNote"]] = relationship(
        back_populates="complaint",
        order_by="DebitNote.created_at, DebitNote.id")

    @property
    def requires_full_8d(self) -> bool:
        return self.severity in ("HIGH", "CRITICAL")


class DebitNote(Base, TimestampMixin):
    __tablename__ = "debit_notes"
    __table_args__ = (
        UniqueConstraint("dn_number", name="uq_debit_note_number"),
        CheckConstraint(
            "approved_by IS NULL OR approved_by <> created_by",
            name="ck_debit_note_four_eyes"),
        CheckConstraint("currency = 'INR'",
                        name="ck_debit_note_currency"),
        CheckConstraint("subtotal_inr >= 0 AND total_inr >= 0",
                        name="ck_debit_note_amounts"),
        Index("ix_debit_complaint_status", "complaint_id", "status"),
        Index("ix_debit_status_created", "status", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    dn_number: Mapped[str] = mapped_column(String(32), nullable=False)
    complaint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customer_complaints.id"), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*DEBIT_STATUSES, name="debit_note_status"),
        default="DRAFT", nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default="INR",
        nullable=False)
    subtotal_inr: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0"), nullable=False)
    # Free-text tax boundary note (e.g. "GST as applicable in ERP");
    # no tax amount is computed here — ERP owns GST/IRN/GL.
    tax_note: Mapped[str | None] = mapped_column(
        String(512), nullable=True)
    total_inr: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), default=Decimal("0"), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    rejected_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    rejection_note: Mapped[str | None] = mapped_column(
        Text, nullable=True)
    erp_ref_no: Mapped[str | None] = mapped_column(
        String(128), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    complaint: Mapped[CustomerComplaint] = relationship(
        back_populates="debit_notes")
    creator = relationship("User", foreign_keys=[created_by])
    approver = relationship("User", foreign_keys=[approved_by])
    lines: Mapped[list["DebitNoteLine"]] = relationship(
        back_populates="debit_note", cascade="all, delete-orphan",
        order_by="DebitNoteLine.created_at, DebitNoteLine.id")


class DebitNoteLine(Base, TimestampMixin):
    __tablename__ = "debit_note_lines"
    __table_args__ = (
        CheckConstraint("qty > 0 AND rate_inr >= 0 AND amount_inr >= 0",
                        name="ck_debit_line_amounts"),
        Index("ix_debit_line_note", "debit_note_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    debit_note_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("debit_notes.id", ondelete="CASCADE"),
        nullable=False)
    charge_type: Mapped[str] = mapped_column(
        Enum(*CHARGE_TYPES, name="debit_charge_type"),
        nullable=False)
    description: Mapped[str] = mapped_column(String(512),
                                             nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3),
                                         nullable=False)
    rate_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2),
                                              nullable=False)
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2),
                                                nullable=False)
    debit_note: Mapped[DebitNote] = relationship(
        back_populates="lines")
