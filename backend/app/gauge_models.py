"""Gauge Calibration Tracker tables.

Kept in a separate module (like bulk_import_models / intelligence) so the
core master-data models stay untouched; importing this module registers
the tables on the shared Base metadata (main.py and alembic/env.py do).

Design notes:
- ``gauges`` is the master row. Its certificate_number /
  last_calibration_date / calibration_due_date columns are a denormalised
  copy of the LATEST calibration record for fast list/report queries;
  they are only ever written by the calibration-record flow, never by a
  plain gauge PATCH, so history cannot be silently rewritten.
- ``gauge_calibration_records`` is append-only history (renewals). Each
  record keeps its own certificate number, dates and certificate
  attachment; old records are never mutated by a renewal (the only
  later write allowed is attaching that record's certificate file).
- ``gauge_usages`` links a gauge to one inspection checkpoint result and
  freezes a calibration-validity snapshot (JSON) taken at measurement
  time, so a later renewal / expiry never changes what was true when
  the measurement was accepted.
- Calibration status is DERIVED (see gauge_service.calibration_status),
  never stored, so it cannot go stale. A gauge is valid through its due
  date inclusive and EXPIRED from the next day. No calibration interval
  is assumed anywhere: due dates are company/QM input.
"""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, Date,
                        DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class Gauge(Base):
    __tablename__ = "gauges"
    __table_args__ = (
        CheckConstraint(
            "range_min IS NULL OR range_max IS NULL OR range_min <= range_max",
            name="ck_gauge_range"),
        CheckConstraint("resolution IS NULL OR resolution > 0",
                        name="ck_gauge_resolution"),
        CheckConstraint(
            "last_calibration_date IS NULL OR calibration_due_date IS NULL"
            " OR calibration_due_date >= last_calibration_date",
            name="ck_gauge_cal_dates"),
        Index("ix_gauges_active_due", "is_active", "calibration_due_date"),
        Index("ix_gauges_type_active", "gauge_type", "is_active"),
        # FPA-QA-014: unique constraint + plain index, exactly as the
        # migration created them. Column(unique=True, index=True)
        # instead declares a UNIQUE index, which made `alembic check`
        # report drift on a fresh DB.
        UniqueConstraint("code"),
        Index("ix_gauges_code", "code"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    # Company gauge ID/code (label on the instrument; also the scan value).
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    gauge_type: Mapped[str] = mapped_column(String(128), nullable=False)
    serial_number: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True)
    # Measurement range / resolution exactly as configured by Quality;
    # units are free text (mm, µm, bar, ...) — never assumed.
    range_min: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    range_max: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    range_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolution: Mapped[float | None] = mapped_column(Numeric(14, 6), nullable=True)
    resolution_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Denormalised latest-calibration copy (see module docstring).
    certificate_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_calibration_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    calibration_due_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    calibrations: Mapped[list["GaugeCalibrationRecord"]] = relationship(
        back_populates="gauge",
        order_by="GaugeCalibrationRecord.calibration_date.desc()")


class GaugeCalibrationRecord(Base):
    __tablename__ = "gauge_calibration_records"
    __table_args__ = (
        CheckConstraint("due_date >= calibration_date",
                        name="ck_gauge_cal_record_dates"),
        Index("ix_gauge_cal_gauge_date", "gauge_id", "calibration_date"),
        Index("ix_gauge_cal_due", "due_date"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    gauge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gauges.id"), nullable=False, index=True)
    certificate_number: Mapped[str] = mapped_column(String(128), nullable=False)
    calibration_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Calibration agency / lab name as entered by QM (company input).
    calibrated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Certificate attachment (secure-upload pattern shared with photos:
    # magic-byte validated, server-generated object key, sha256 kept).
    certificate_object_key: Mapped[str | None] = mapped_column(
        String(512), unique=True, nullable=True)
    certificate_file_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    certificate_content_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True)
    certificate_size_bytes: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True)
    certificate_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # SEC-FPA-029: certificate attachment version. 0 = none attached;
    # each accepted (re-)upload increments it, prior files are retained
    # in storage and the audit log carries before/after sha256, so a
    # certificate can never be silently swapped.
    certificate_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    gauge: Mapped[Gauge] = relationship(back_populates="calibrations")


class GaugeUsage(Base):
    __tablename__ = "gauge_usages"
    __table_args__ = (
        # One gauge per checkpoint result; re-selecting in a DRAFT
        # replaces the row, submitted inspections are immutable anyway.
        UniqueConstraint("inspection_checkpoint_id",
                         name="uq_gauge_usage_insp_cp"),
        Index("ix_gauge_usage_gauge_used", "gauge_id", "used_at"),
        Index("ix_gauge_usage_inspection", "inspection_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    gauge_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gauges.id"), nullable=False)
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspections.id"), nullable=False)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("checkpoints.id"), nullable=False)
    inspection_checkpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inspection_checkpoints.id"), nullable=False)
    # The calibration record that was current when the measurement was
    # accepted (null only if a gauge somehow had dates without a record).
    calibration_record_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("gauge_calibration_records.id"), nullable=True)
    measurement_value: Mapped[float | None] = mapped_column(
        Numeric(14, 4), nullable=True)
    measurement_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Frozen validity snapshot at inspection time — never rewritten by a
    # later renewal, expiry or gauge edit.
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    used_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    gauge: Mapped[Gauge] = relationship()

