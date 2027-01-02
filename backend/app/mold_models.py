"""Mold Life & Shot-Count PM tables (Module 5).

Honest-data rule: ``total_shots`` is NULLABLE. NULL means the lifetime
counter was never initialized from plant records (UNINITIALIZED / No
Data) — it is never rendered or treated as a fake 0. Shot logging
increments ``shots_since_pm`` (known from tracking start) and only
increments ``total_shots`` once a QM/Admin has initialized the
baseline; PM verification resets ``shots_since_pm`` to 0 and NEVER
touches ``total_shots``.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, CheckConstraint, Date,
                        DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base

PM_LOCK_MODES = ("WARN", "BLOCK")
MOLD_STATUSES = ("ACTIVE", "PM_DUE", "IN_PM", "RETIRED")
SHOT_SOURCES = ("MANUAL_SHIFT", "CSV_IMPORT", "PLC_WEBHOOK")
PM_TYPES = ("CLEANING", "VENTING", "REPAIR", "OVERHAUL")
OBSERVATION_TAGS = ("VENTING", "FLASH", "OK")


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class Mold(Base):
    __tablename__ = "molds"
    __table_args__ = (
        UniqueConstraint("mold_code", name="uq_molds_mold_code"),
        Index("ix_molds_code", "mold_code"),
        Index("ix_molds_status", "status"),
        Index("ix_molds_part", "part_id"),
        CheckConstraint("cavity_count > 0", name="ck_mold_cavity"),
        CheckConstraint("pm_interval_shots IS NULL OR pm_interval_shots > 0",
                        name="ck_mold_pm_interval"),
        CheckConstraint("rated_life_shots IS NULL OR rated_life_shots > 0",
                        name="ck_mold_rated_life"),
        CheckConstraint("total_shots IS NULL OR total_shots >= 0",
                        name="ck_mold_total_shots"),
        CheckConstraint("shots_since_pm IS NULL OR shots_since_pm >= 0",
                        name="ck_mold_shots_since_pm"),
        CheckConstraint("pm_lock_mode IN ('WARN','BLOCK')",
                        name="ck_mold_lock_mode"),
        CheckConstraint(
            "status IN ('ACTIVE','PM_DUE','IN_PM','RETIRED')",
            name="ck_mold_status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    mold_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id"), nullable=True)
    cavity_count: Mapped[int] = mapped_column(Integer, nullable=False)
    pm_interval_shots: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True)
    rated_life_shots: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True)
    # NULL = UNINITIALIZED (No Data), never a fake 0.
    total_shots: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shots_since_pm: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True)
    pm_lock_mode: Mapped[str] = mapped_column(
        String(8), default="WARN", server_default="WARN", nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="ACTIVE", server_default="ACTIVE", nullable=False)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False)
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
    assignments: Mapped[list["MoldMachineAssignment"]] = relationship(
        back_populates="mold")


class MoldMachineAssignment(Base):
    __tablename__ = "mold_machine_assignments"
    __table_args__ = (
        Index("ix_mold_assign_mold_open", "mold_id", "unmounted_at"),
        Index("ix_mold_assign_machine_open", "machine_id", "unmounted_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    mold_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("molds.id"), nullable=False)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    mounted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    unmounted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    mold: Mapped[Mold] = relationship(back_populates="assignments")


class MoldShotLog(Base):
    __tablename__ = "mold_shot_logs"
    __table_args__ = (
        UniqueConstraint("client_event_id", name="uq_mold_shot_client_event"),
        Index("ix_mold_shot_mold_date", "mold_id", "shift_date"),
        Index("ix_mold_shot_machine_date", "machine_id", "shift_date"),
        CheckConstraint("delta_shots > 0", name="ck_mold_shot_delta"),
        CheckConstraint(
            "source IN ('MANUAL_SHIFT','CSV_IMPORT','PLC_WEBHOOK')",
            name="ck_mold_shot_source"),
        CheckConstraint(
            "observation_tag IS NULL OR observation_tag IN "
            "('VENTING','FLASH','OK')", name="ck_mold_shot_tag"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    mold_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("molds.id"), nullable=False)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("machines.id"), nullable=True)
    shift_date: Mapped[object] = mapped_column(Date, nullable=False)
    shift_code: Mapped[str] = mapped_column(String(16), nullable=False)
    delta_shots: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source: Mapped[str] = mapped_column(
        String(16), default="MANUAL_SHIFT", nullable=False)
    client_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    observation_tag: Mapped[str | None] = mapped_column(
        String(16), nullable=True)
    photo_storage_key: Mapped[str | None] = mapped_column(
        String(512), nullable=True)
    logged_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)


class MoldPmRecord(Base):
    __tablename__ = "mold_pm_records"
    __table_args__ = (
        Index("ix_mold_pm_mold", "mold_id", "created_at"),
        CheckConstraint(
            "pm_type IN ('CLEANING','VENTING','REPAIR','OVERHAUL')",
            name="ck_mold_pm_type"),
        CheckConstraint("shots_at_pm IS NULL OR shots_at_pm >= 0",
                        name="ck_mold_pm_shots"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    mold_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("molds.id"), nullable=False)
    pm_type: Mapped[str] = mapped_column(String(16), nullable=False)
    shots_at_pm: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    checklist_json: Mapped[dict | list | None] = mapped_column(
        JSON, nullable=True)
    report_storage_key: Mapped[str | None] = mapped_column(
        String(512), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    performed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
