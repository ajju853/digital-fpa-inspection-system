"""COPQ Cockpit entities (Module 3).

Cost of Poor Quality ledger: every priced failure event snapshots the
unit cost that was effective on its event date, so a later Cost Master
change never rewrites priced history. An event with no configured cost
is recorded UNPRICED with total_inr NULL — never a fake Rs.0. Demo /
seeded costs carry is_demo so every surface can badge DEMO COSTS.

AI boundary: NO copq extractor is registered with the AI Copilot.
Financial rows (part costs, rates, ledger totals) must not leak into
the retrieval corpus; the cockpit is read through copq:read only
(QE/QM/Admin view, Inspector/Store 403) and configured by QM only.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, Enum,
                        ForeignKey, Index, Numeric, String,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


RATE_TYPES = ("REWORK_HR", "SORT_HR", "MACHINE_HR")
FAILURE_BUCKETS = ("INTERNAL", "EXTERNAL")
COST_CATEGORIES = ("SCRAP", "REWORK", "DOWNTIME", "RTV", "DEBIT_NOTE",
                   "SORTING")
COST_STATUSES = ("PRICED", "UNPRICED")


class PartCostMaster(Base, TimestampMixin):
    """Effective-dated standard cost per part. A new row supersedes
    older rows from its effective_from; rows are never edited in
    place, so the cost that priced a historical event stays auditable."""
    __tablename__ = "part_cost_masters"
    __table_args__ = (
        CheckConstraint("standard_cost_inr > 0",
                        name="ck_part_cost_std_positive"),
        CheckConstraint(
            "salvage_value_inr >= 0 AND "
            "salvage_value_inr <= standard_cost_inr",
            name="ck_part_cost_salvage_range"),
        Index("ix_part_cost_part_effective", "part_id", "effective_from"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    part_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("parts.id"), nullable=False)
    standard_cost_inr: Mapped[object] = mapped_column(
        Numeric(12, 2), nullable=False)
    salvage_value_inr: Mapped[object] = mapped_column(
        Numeric(12, 2), default=0, server_default="0", nullable=False)
    effective_from: Mapped[object] = mapped_column(Date, nullable=False)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    part = relationship("Part")
    updated_by_user = relationship("User", foreign_keys=[updated_by])


class CopqCostRate(Base, TimestampMixin):
    """Effective-dated hourly rate (rework / sorting / machine).
    area_id NULL = plant-wide default; an area-specific row wins."""
    __tablename__ = "copq_cost_rates"
    __table_args__ = (
        CheckConstraint("rate_inr_per_hr > 0",
                        name="ck_copq_rate_positive"),
        Index("ix_copq_rate_type_area_effective", "rate_type", "area_id",
              "effective_from"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    rate_type: Mapped[str] = mapped_column(
        Enum(*RATE_TYPES, name="copq_rate_type"), nullable=False)
    area_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("production_areas.id"), nullable=True)
    rate_inr_per_hr: Mapped[object] = mapped_column(
        Numeric(12, 2), nullable=False)
    effective_from: Mapped[object] = mapped_column(Date, nullable=False)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    area = relationship("ProductionArea")
    updated_by_user = relationship("User", foreign_keys=[updated_by])


class CopqLedgerEntry(Base, TimestampMixin):
    """One failure-cost event. UNIQUE(source_type, source_id,
    cost_category) makes source hooks idempotent: replaying a
    containment disposition can never double-count its cost."""
    __tablename__ = "copq_ledger_entries"
    __table_args__ = (
        UniqueConstraint("source_type", "source_id", "cost_category",
                         name="uq_copq_ledger_source"),
        CheckConstraint("qty >= 0", name="ck_copq_ledger_qty"),
        CheckConstraint(
            "(cost_status = 'PRICED' AND total_inr IS NOT NULL) OR "
            "(cost_status = 'UNPRICED' AND total_inr IS NULL)",
            name="ck_copq_ledger_priced_total"),
        Index("ix_copq_ledger_date_bucket_status", "event_date",
              "failure_bucket", "cost_status"),
        Index("ix_copq_ledger_part_date", "part_id", "event_date"),
        Index("ix_copq_ledger_machine_date", "machine_id", "event_date"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    failure_bucket: Mapped[str] = mapped_column(
        Enum(*FAILURE_BUCKETS, name="copq_failure_bucket"),
        nullable=False)
    cost_category: Mapped[str] = mapped_column(
        Enum(*COST_CATEGORIES, name="copq_cost_category"),
        nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    area_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("production_areas.id"), nullable=True)
    defect_label: Mapped[str | None] = mapped_column(String(255),
                                                     nullable=True)
    qty: Mapped[object] = mapped_column(Numeric(14, 3), nullable=False)
    # Labour/machine hours behind a REWORK/SORTING/DOWNTIME total
    # (total = hours x rate snapshot); NULL when hours were not
    # recorded, which is exactly why such an entry stays UNPRICED.
    hours: Mapped[object | None] = mapped_column(Numeric(10, 2),
                                                 nullable=True)
    unit_cost_snapshot: Mapped[object | None] = mapped_column(
        Numeric(12, 2), nullable=True)
    total_inr: Mapped[object | None] = mapped_column(Numeric(14, 2),
                                                      nullable=True)
    cost_status: Mapped[str] = mapped_column(
        Enum(*COST_STATUSES, name="copq_cost_status"), nullable=False)
    # Snapshot of the demo flag of the cost that priced this entry.
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    event_date: Mapped[object] = mapped_column(Date, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    part = relationship("Part")
    machine = relationship("Machine")
    area = relationship("ProductionArea")
