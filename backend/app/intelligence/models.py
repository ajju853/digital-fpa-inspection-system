"""Intelligence entities (suggested names from the development prompt,
adapted to existing conventions: UUID PKs, TimestampMixin, portable types
for PostgreSQL + SQLite tests)."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, Enum, Float,
                        ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from ..database import Base
from ..models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
ALERT_STATUSES = ("OPEN", "ACKNOWLEDGED", "ESCALATED", "RESOLVED", "CLOSED")
OPEN_ALERT_STATUSES = ("OPEN", "ACKNOWLEDGED", "ESCALATED")


class QualityAlertConfig(Base, TimestampMixin):
    """Versioned repeat-defect detection configuration. Exactly one row is
    active; updating creates a new version (history preserved)."""
    __tablename__ = "quality_alert_configs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    version: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_repeat_count: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    window_hours: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    # Severity ladder by repeat count within the window, e.g.
    # {"MEDIUM": 3, "HIGH": 5, "CRITICAL": 8} — counts >= key take that severity.
    severity_thresholds: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    escalation_hours: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    # Sudden-increase detection: current window NG rate vs previous window.
    surge_multiplier: Mapped[float] = mapped_column(Float, default=2.0, nullable=False)
    surge_min_count: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    area_detection_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    responsible_role: Mapped[str] = mapped_column(String(32), default="QUALITY_ENGINEER", nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class DefectPattern(Base, TimestampMixin):
    """A recurring NG pattern: one checkpoint on one machine (scope=MACHINE)
    or across one production area (scope=AREA)."""
    __tablename__ = "defect_patterns"
    __table_args__ = (
        UniqueConstraint("pattern_key", name="uq_defect_pattern_key"),
        Index("ix_defect_pattern_machine", "machine_id", "status"),
        Index("ix_defect_pattern_area", "area_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    pattern_key: Mapped[str] = mapped_column(String(160), nullable=False)
    scope: Mapped[str] = mapped_column(Enum("MACHINE", "AREA", name="defect_scope"), nullable=False)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("machines.id"), nullable=True)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("checkpoints.id"), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("ACTIVE", "RESOLVED", name="defect_pattern_status"), default="ACTIVE", nullable=False)
    total_ng_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    checkpoint = relationship("Checkpoint")


class RepeatDefectAlert(Base, TimestampMixin):
    __tablename__ = "repeat_defect_alerts"
    __table_args__ = (
        # DB-level dedupe: at most one unresolved alert per pattern.
        # open_pattern_key = pattern_key while OPEN/ACKNOWLEDGED/ESCALATED,
        # NULL once RESOLVED/CLOSED (NULLs never collide in unique indexes
        # on PostgreSQL or SQLite).
        UniqueConstraint("open_pattern_key", name="uq_open_alert_per_pattern"),
        Index("ix_alert_status_severity", "status", "severity", "created_at"),
        Index("ix_alert_machine_status", "machine_id", "status"),
        Index("ix_alert_area_status", "area_id", "status"),
        CheckConstraint("repeat_count >= 1", name="ck_alert_repeat_count"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    pattern_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("defect_patterns.id"), nullable=False)
    open_pattern_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    scope: Mapped[str] = mapped_column(Enum("MACHINE", "AREA", name="defect_scope"), nullable=False)
    machine_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("machines.id"), nullable=True)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    checkpoint_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("checkpoints.id"), nullable=False)
    trigger: Mapped[str] = mapped_column(
        Enum("REPEAT_COUNT", "SURGE", name="alert_trigger"), default="REPEAT_COUNT", nullable=False)
    severity: Mapped[str] = mapped_column(Enum(*SEVERITIES, name="alert_severity"),
                                          default="MEDIUM", nullable=False)
    status: Mapped[str] = mapped_column(Enum(*ALERT_STATUSES, name="alert_status"),
                                        default="OPEN", nullable=False)
    repeat_count: Mapped[int] = mapped_column(Integer, nullable=False)
    threshold_count: Mapped[int] = mapped_column(Integer, nullable=False)
    window_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    responsible_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    responsible_role: Mapped[str] = mapped_column(String(32), default="QUALITY_ENGINEER", nullable=False)
    escalation_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    pattern = relationship("DefectPattern")
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    checkpoint = relationship("Checkpoint")
    acknowledgements = relationship("AlertAcknowledgement", back_populates="alert")


class AlertAcknowledgement(Base, TimestampMixin):
    __tablename__ = "alert_acknowledgements"
    __table_args__ = (Index("ix_alert_ack_alert", "alert_id", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repeat_defect_alerts.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(
        Enum("ACKNOWLEDGE", "ESCALATE", "RESOLVE", "CLOSE", "ASSIGN", name="alert_ack_action"),
        nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    alert = relationship("RepeatDefectAlert", back_populates="acknowledgements")
    user = relationship("User")


class HealthScoreConfig(Base, TimestampMixin):
    """Versioned machine-health scoring model. Weights/bands are proposed
    configuration, not official company quality standards."""
    __tablename__ = "health_score_configurations"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    version: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    weights: Mapped[dict] = mapped_column(JSON, nullable=False)
    bands: Mapped[list] = mapped_column(JSON, nullable=False)
    min_inspections: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class MachineHealthScore(Base, TimestampMixin):
    __tablename__ = "machine_health_scores"
    __table_args__ = (
        UniqueConstraint("machine_id", "period_type", "period_start", "config_version",
                         name="uq_health_machine_period_config"),
        Index("ix_health_machine_period", "machine_id", "period_type", "period_start"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="ck_health_score_range"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    machine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("machines.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    period_type: Mapped[str] = mapped_column(
        Enum("DAILY", "WEEKLY", "MONTHLY", name="health_period"), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    data_sufficiency: Mapped[str] = mapped_column(
        Enum("SUFFICIENT", "INSUFFICIENT", name="health_sufficiency"), nullable=False)
    inspection_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    components: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    explanation: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    machine = relationship("Machine")
    area = relationship("ProductionArea")


class MachineHealthScoreHistory(Base):
    """Append-only snapshot of every score computation (score manipulation
    would have to rewrite history, which the audit trail also records)."""
    __tablename__ = "machine_health_score_history"
    __table_args__ = (Index("ix_health_history_machine", "machine_id", "recorded_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    score_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("machine_health_scores.id"), nullable=True)
    machine_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("machines.id"), nullable=False)
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    components: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ProductionShift(Base, TimestampMixin):
    """Configurable shift timings per production area. Seeded rows are
    clearly-marked DEMO values — the plant must confirm real timings."""
    __tablename__ = "production_shifts"
    __table_args__ = (UniqueConstraint("area_id", "name", name="uq_shift_area_name"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)  # "HH:MM" local
    end_time: Mapped[str] = mapped_column(String(5), nullable=False)    # may be next day
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    area = relationship("ProductionArea")


class ShiftHandoverRecord(Base, TimestampMixin):
    __tablename__ = "shift_handover_records"
    __table_args__ = (
        # Duplicate-handover prevention at the DB level.
        UniqueConstraint("shift_id", "period_start", name="uq_handover_shift_period"),
        Index("ix_handover_area_period", "area_id", "period_start"),
        Index("ix_handover_status", "status", "period_end"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    shift_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_shifts.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("production_areas.id"), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("GENERATED", "OUTGOING_REVIEWED", "ACKNOWLEDGED", "COMPLETED",
             name="handover_status"), default="GENERATED", nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    generated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    generation: Mapped[str] = mapped_column(
        Enum("AUTOMATIC", "MANUAL", name="handover_generation"), default="MANUAL", nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    shift = relationship("ProductionShift")
    area = relationship("ProductionArea")
    items = relationship("ShiftHandoverItem", back_populates="handover")
    acknowledgements = relationship("HandoverAcknowledgement", back_populates="handover")


class ShiftHandoverItem(Base, TimestampMixin):
    __tablename__ = "shift_handover_items"
    __table_args__ = (Index("ix_handover_item_handover", "handover_id", "item_type"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    handover_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shift_handover_records.id"), nullable=False)
    item_type: Mapped[str] = mapped_column(
        Enum("REPEAT_DEFECT_ALERT", "MACHINE_ATTENTION", "PENDING_REVIEW",
             "NG_CHECKPOINT", "UNRESOLVED_ISSUE", "OPEN_ESCALATION",
             name="handover_item_type"), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("OPEN", "RESOLVED", name="handover_item_status"), default="OPEN", nullable=False)
    handover = relationship("ShiftHandoverRecord", back_populates="items")


class HandoverAcknowledgement(Base, TimestampMixin):
    __tablename__ = "handover_acknowledgements"
    __table_args__ = (UniqueConstraint("handover_id", "ack_role", name="uq_handover_ack_role"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    handover_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shift_handover_records.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    ack_role: Mapped[str] = mapped_column(
        Enum("OUTGOING", "INCOMING", name="handover_ack_role"), nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    handover = relationship("ShiftHandoverRecord", back_populates="acknowledgements")
    user = relationship("User")
