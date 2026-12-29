"""2-hourly Patrol Inspection entities (Phase 4).

Invariants:
- patrol_configs is versioned (exactly one active row); shipped
  defaults (120min interval / 20min grace / 15min reminder, demo
  shifts) are DEMO/proposed (is_demo=True + disclaimer) until plant
  Quality confirms the official patrol SOP. Saving unchanged demo
  values keeps is_demo=True.
- patrol_schedules UNIQUE(machine_id, window_start): concurrent
  lazy-on-read syncs / background sweeps can never duplicate a slot.
- Slots are generated ONLY for machines confirmed RUNNING
  (machine_running_states) inside the currently active IST shift
  (patrol_configs.shifts_json). Idle/off/maintenance/unknown machines
  and inactive shifts generate nothing — no fabricated due work.
- patrol_notification_outbox is the durable, restart-safe scheduler
  outbox: due/reminder/missed notifications are first persisted with
  a UNIQUE dedupe_key, then dispatched; a restart re-dispatches
  PENDING rows and the dedupe key makes replays no-ops. Nothing is
  in-memory only. patrol_sync_state persists the lazy-sync throttle.
- A patrol runs as an Inspection with inspection_kind='PATROL', so
  FPA first-pass KPIs and the release gate (FPA-kind only) are never
  polluted or satisfied by a patrol.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, DateTime, Enum,
                        ForeignKey, Index, Integer, JSON, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from .database import Base
from .models import TimestampMixin


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


SLOT_STATUSES = ("UPCOMING", "DUE", "IN_PROGRESS", "COMPLETED_OK",
                 "COMPLETED_NG", "MISSED", "SKIPPED")
OPEN_SLOT_STATUSES = ("UPCOMING", "DUE", "IN_PROGRESS")
RUNNING_STATUSES = ("RUNNING", "IDLE", "OFF", "MAINTENANCE")
OUTBOX_KINDS = ("DUE", "REMINDER", "MISSED")
OUTBOX_STATUSES = ("PENDING", "SENT", "FAILED")

DISCLAIMER = ("Patrol policy — the 2-hour interval, 20-minute grace, "
              "15-minute reminder and shift timings are DEMO/proposed "
              "defaults only, not an official plant SOP, until Quality "
              "confirms them.")

DEMO_SHIFTS = [
    {"name": "Shift A", "start": "06:00", "end": "14:00"},
    {"name": "Shift B", "start": "14:00", "end": "22:00"},
    {"name": "Shift C", "start": "22:00", "end": "06:00"},
]

DEMO_PATROL_CONFIG = {
    "interval_minutes": 120,
    "grace_minutes": 20,
    "reminder_before_minutes": 15,
    "shifts_json": DEMO_SHIFTS,
    "enabled_area_ids": [],
    "excluded_machine_ids": [],
    "note": ("DEMO proposed patrol policy — Quality must confirm the "
             "official interval, grace, reminder and shift timings."),
}


class PatrolConfig(Base, TimestampMixin):
    __tablename__ = "patrol_configs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    version: Mapped[int] = mapped_column(Integer, unique=True,
                                         nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True,
                                            nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True,
                                          nullable=False)
    interval_minutes: Mapped[int] = mapped_column(Integer, default=120,
                                                  nullable=False)
    grace_minutes: Mapped[int] = mapped_column(Integer, default=20,
                                               nullable=False)
    reminder_before_minutes: Mapped[int] = mapped_column(
        Integer, default=15, nullable=False)
    # [{"name": "Shift A", "start": "06:00", "end": "14:00"}, ...]
    # IST wall-clock; end <= start means overnight (Shift C).
    shifts_json: Mapped[list] = mapped_column(JSON, default=list,
                                              nullable=False)
    enabled_area_ids: Mapped[list] = mapped_column(JSON, default=list,
                                                   nullable=False)
    excluded_machine_ids: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)


class MachineRunningState(Base, TimestampMixin):
    """Operator/Quality-confirmed machine running status.

    No row = status unknown = NOT running (fail-closed: patrol due
    work is never fabricated for a machine nobody confirmed is
    running). running_since is stamped on the transition into
    RUNNING so windows that ended before the machine started are
    never retroactively MISSED.
    """
    __tablename__ = "machine_running_states"
    __table_args__ = (
        UniqueConstraint("machine_id", name="uq_machine_running_state"),
        Index("ix_machine_running_status", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*RUNNING_STATUSES, name="machine_running_status"),
        default="IDLE", nullable=False)
    running_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    machine = relationship("Machine")


class PatrolSchedule(Base, TimestampMixin):
    __tablename__ = "patrol_schedules"
    __table_args__ = (
        UniqueConstraint("machine_id", "window_start",
                         name="uq_patrol_machine_window"),
        Index("ix_patrol_status_window", "status", "window_start"),
        Index("ix_patrol_machine_status", "machine_id", "status"),
        Index("ix_patrol_area_window", "area_id", "window_start"),
        Index("ix_patrol_inspection", "inspection_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("machines.id"), nullable=False)
    area_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("production_areas.id"), nullable=False)
    shift_name: Mapped[str] = mapped_column(String(64), nullable=False)
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    grace_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*SLOT_STATUSES, name="patrol_slot_status"),
        default="UPCOMING", nullable=False)
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inspections.id"), nullable=True)
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    skip_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    skipped_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    skipped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    missed_alerted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    config_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1,
                                         nullable=False)
    machine = relationship("Machine")
    area = relationship("ProductionArea")
    inspection = relationship("Inspection", foreign_keys=[inspection_id])


class PatrolNotificationOutbox(Base, TimestampMixin):
    """Durable scheduler outbox (due / reminder / missed).

    Rows are inserted with a UNIQUE dedupe_key BEFORE dispatch, so a
    process restart, a concurrent sweep or a repeated lazy-on-read
    sync can never send the same alert twice; PENDING rows left by a
    crash are dispatched by the next sync.
    """
    __tablename__ = "patrol_notification_outbox"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_patrol_outbox_dedupe"),
        Index("ix_patrol_outbox_status", "status", "created_at"),
        Index("ix_patrol_outbox_slot", "slot_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True,
                                          default=_uuid)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    slot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("patrol_schedules.id"), nullable=False)
    kind: Mapped[str] = mapped_column(
        Enum(*OUTBOX_KINDS, name="patrol_outbox_kind"), nullable=False)
    target_role: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(*OUTBOX_STATUSES, name="patrol_outbox_status"),
        default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0,
                                          nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    slot = relationship("PatrolSchedule")


class PatrolSyncState(Base):
    """Single-row DB-backed lazy-sync throttle (restart-safe)."""
    __tablename__ = "patrol_sync_state"
    __table_args__ = (CheckConstraint("id = 1",
                                      name="ck_patrol_sync_singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    last_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    last_sync_source: Mapped[str | None] = mapped_column(
        String(32), nullable=True)
