"""Patrol scheduler + service (Phase 4).

Zero-broker, DB-backed scheduling (SQLite + PostgreSQL safe):
sync_patrol_slots() computes the active IST shift from the versioned
patrol config, generates 2-hourly slots ONLY for machines confirmed
RUNNING (idle/off/maintenance/unknown excluded) inside that active
shift, transitions UPCOMING -> DUE -> MISSED (and derives
COMPLETED_OK/NG from the linked PATROL inspection), and persists
due/reminder/missed alerts in patrol_notification_outbox with UNIQUE
dedupe keys before dispatching them as notifications. The outbox and
the lazy-sync throttle (patrol_sync_state) live in the DB, so a
restart loses nothing and replays send nothing twice.

Triggered lazily on GET /patrol/board, /patrol/my-due and the
shop-floor TV feed (DB-throttled to one sync per 60s), and by an
optional background sweep thread when ENABLE_BACKGROUND_SWEEP=1
(see start_background_sweep, wired in main startup).

Denied attempts (skip RBAC, invalid start/skip state, config RBAC)
are audit-logged as PATROL_DENIED and committed BEFORE the
403/409/422 is raised, mirroring NCR/containment.
"""
import os
import threading
import uuid
from datetime import datetime, time, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from . import models
from . import patrol_models as pm
from .deps import ApiError
from .gauge_service import PLANT_TZ, today_ist
from .intelligence.common import aware
from .schemas import utc_iso
from .services import audit, notify_role

LAZY_SYNC_THROTTLE_SECONDS = 60


def deny(db: Session, user, action: str, slot_id, reason: str,
         status: int, code: str, message: str, details=None):
    """Audit-log a denied patrol attempt, commit, then raise."""
    audit(db, user, "PATROL_DENIED", "patrol_schedule", slot_id,
          after={"action": action, "reason": reason})
    db.commit()
    raise ApiError(status, code, message, details or {})


# ---------------- config ----------------

def ensure_config(db: Session) -> pm.PatrolConfig:
    config = (db.query(pm.PatrolConfig).filter_by(is_active=True)
              .order_by(pm.PatrolConfig.version.desc()).first())
    if config:
        return config
    demo = dict(pm.DEMO_PATROL_CONFIG)
    demo["shifts_json"] = [dict(s) for s in pm.DEMO_SHIFTS]
    config = pm.PatrolConfig(version=1, is_active=True, is_demo=True,
                             **demo)
    db.add(config)
    db.flush()
    return config


def config_out(config: pm.PatrolConfig) -> dict:
    return {
        "version": config.version, "is_demo": bool(config.is_demo),
        "interval_minutes": config.interval_minutes,
        "grace_minutes": config.grace_minutes,
        "reminder_before_minutes": config.reminder_before_minutes,
        "shifts": config.shifts_json or [],
        "enabled_area_ids": config.enabled_area_ids or [],
        "excluded_machine_ids": config.excluded_machine_ids or [],
        "note": config.note, "disclaimer": pm.DISCLAIMER,
    }


def _validate_shifts(shifts) -> list[dict]:
    if not isinstance(shifts, list) or not shifts:
        raise ApiError(422, "VALIDATION_ERROR",
                       "At least one shift is required",
                       {"fields": {"shifts": ["required"]}})
    out = []
    names = set()
    for raw in shifts:
        if not isinstance(raw, dict):
            raise ApiError(422, "VALIDATION_ERROR", "Invalid shift",
                           {"fields": {"shifts": ["invalid"]}})
        name = str(raw.get("name") or "").strip()
        start = str(raw.get("start") or "").strip()
        end = str(raw.get("end") or "").strip()
        try:
            _parse_hhmm(start)
            _parse_hhmm(end)
        except Exception:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Shift start/end must be HH:MM (IST)",
                {"fields": {"shifts": ["start/end must be HH:MM"]}})
        if not name or name in names or start == end:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Shift names must be unique and start != end",
                           {"fields": {"shifts": ["invalid shift"]}})
        names.add(name)
        out.append({"name": name[:64], "start": start, "end": end})
    return out


def update_config(db: Session, user, values: dict) -> pm.PatrolConfig:
    current = ensure_config(db)
    interval = int(values.get("interval_minutes",
                              current.interval_minutes))
    grace = int(values.get("grace_minutes", current.grace_minutes))
    reminder = int(values.get("reminder_before_minutes",
                              current.reminder_before_minutes))
    if not (15 <= interval <= 720):
        raise ApiError(422, "VALIDATION_ERROR",
                       "interval_minutes must be 15..720",
                       {"fields": {"interval_minutes": ["15..720"]}})
    if not (0 <= grace <= 240):
        raise ApiError(422, "VALIDATION_ERROR",
                       "grace_minutes must be 0..240",
                       {"fields": {"grace_minutes": ["0..240"]}})
    if not (0 <= reminder < interval):
        raise ApiError(
            422, "VALIDATION_ERROR",
            "reminder_before_minutes must be >= 0 and < interval",
            {"fields": {"reminder_before_minutes": ["< interval"]}})
    shifts = _validate_shifts(values.get("shifts", current.shifts_json))
    enabled = [str(x) for x in (values.get(
        "enabled_area_ids", current.enabled_area_ids) or [])]
    excluded = [str(x) for x in (values.get(
        "excluded_machine_ids", current.excluded_machine_ids) or [])]
    for label, ids in (("enabled_area_ids", enabled),
                       ("excluded_machine_ids", excluded)):
        for raw in ids:
            try:
                uuid.UUID(raw)
            except ValueError:
                raise ApiError(422, "VALIDATION_ERROR",
                               f"{label} must contain UUIDs",
                               {"fields": {label: ["invalid uuid"]}})
    new_values = {
        "interval_minutes": interval, "grace_minutes": grace,
        "reminder_before_minutes": reminder, "shifts_json": shifts,
        "enabled_area_ids": enabled, "excluded_machine_ids": excluded,
    }
    demo = pm.DEMO_PATROL_CONFIG
    is_demo = (
        interval == demo["interval_minutes"]
        and grace == demo["grace_minutes"]
        and reminder == demo["reminder_before_minutes"]
        and shifts == pm.DEMO_SHIFTS and not enabled and not excluded)
    # Saving unchanged values keeps the current is_demo flag.
    unchanged = all(getattr(current, k) == v
                    for k, v in new_values.items())
    current.is_active = False
    config = pm.PatrolConfig(
        version=current.version + 1, is_active=True,
        is_demo=bool(current.is_demo) if unchanged else is_demo,
        note=values.get("note", current.note), created_by=user.id,
        **new_values)
    db.add(config)
    db.flush()
    audit(db, user, "PATROL_CONFIG_UPDATED", "patrol_config", config.id,
          after={"version": config.version, "is_demo": config.is_demo,
                 "interval_minutes": interval, "grace_minutes": grace,
                 "reminder_before_minutes": reminder,
                 "shifts": shifts})
    return config


# ---------------- IST shift / window maths ----------------

def _parse_hhmm(value: str) -> time:
    hh, mm = str(value).split(":")
    return time(int(hh), int(mm))


def shift_instance(shift: dict, on_date) -> tuple[datetime, datetime]:
    """UTC (start, end) of the shift instance starting on the IST
    date `on_date`; overnight shifts (end <= start) end next day."""
    start_local = datetime.combine(on_date, _parse_hhmm(shift["start"]),
                                   tzinfo=PLANT_TZ)
    end_local = datetime.combine(on_date, _parse_hhmm(shift["end"]),
                                 tzinfo=PLANT_TZ)
    if end_local <= start_local:
        end_local += timedelta(days=1)
    return (start_local.astimezone(timezone.utc),
            end_local.astimezone(timezone.utc))


def active_shift(config: pm.PatrolConfig, now_utc: datetime):
    """(shift_dict, start_utc, end_utc) containing now, else None.

    Only the ACTIVE shift generates due slots — a gap between shifts
    (or a misconfigured roster) generates nothing.
    """
    today = today_ist(now_utc)
    for shift in (config.shifts_json or []):
        for delta in (0, -1):
            start, end = shift_instance(
                shift, today + timedelta(days=delta))
            if start <= now_utc < end:
                return shift, start, end
    return None


def shift_windows(start_utc: datetime, end_utc: datetime,
                  interval_minutes: int):
    """[(window_start, window_end), ...] tiling the shift; the last
    window is clipped at shift end."""
    windows = []
    cursor = start_utc
    step = timedelta(minutes=interval_minutes)
    while cursor < end_utc:
        windows.append((cursor, min(cursor + step, end_utc)))
        cursor += step
    return windows


# ---------------- outbox ----------------

def _enqueue(db: Session, slot: pm.PatrolSchedule, kind: str,
             role: str, title: str, body: str) -> bool:
    """Persist one outbox row; False when the dedupe key already
    exists (already queued/sent — restart/replay safe)."""
    key = f"patrol:{slot.id}:{kind}:{role}"
    if db.query(pm.PatrolNotificationOutbox.id).filter_by(
            dedupe_key=key).first():
        return False
    row = pm.PatrolNotificationOutbox(
        dedupe_key=key, slot_id=slot.id, kind=kind, target_role=role,
        title=title, body=body, status="PENDING")
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        return False
    return True


def dispatch_outbox(db: Session, limit: int = 200) -> int:
    """Dispatch PENDING outbox rows as role notifications.

    notify_role dedupes per user on the outbox key, so a crash
    between notify and marking SENT still cannot double-send.
    """
    rows = (db.query(pm.PatrolNotificationOutbox)
            .filter_by(status="PENDING")
            .order_by(pm.PatrolNotificationOutbox.created_at)
            .limit(limit).all())
    sent = 0
    for row in rows:
        try:
            notify_role(db, row.target_role, f"PATROL_{row.kind}",
                        row.title, row.body,
                        entity_type="patrol_schedule",
                        entity_id=row.slot_id,
                        dedupe_prefix=row.dedupe_key)
            row.status = "SENT"
            row.attempts += 1
            row.sent_at = datetime.now(timezone.utc)
            row.last_error = None
            sent += 1
        except Exception as exc:  # keep PENDING for the next sweep
            row.attempts += 1
            row.last_error = str(exc)[:500]
    db.flush()
    return sent


# ---------------- sync ----------------

def _slot_label(slot: pm.PatrolSchedule) -> str:
    machine = slot.machine
    start_ist = aware(slot.window_start).astimezone(PLANT_TZ)
    end_ist = aware(slot.window_end).astimezone(PLANT_TZ)
    return (f"{machine.code if machine else 'machine'} "
            f"{start_ist:%H:%M}–{end_ist:%H:%M} IST "
            f"({slot.shift_name})")


def _transition(db: Session, slot: pm.PatrolSchedule, now: datetime,
                config: pm.PatrolConfig, stats: dict) -> None:
    """Advance one slot's status + enqueue due/reminder/missed."""
    if slot.status in ("SKIPPED", "COMPLETED_OK", "COMPLETED_NG"):
        return
    inspection = slot.inspection
    if inspection is not None and inspection.submitted_at is not None:
        slot.status = ("COMPLETED_OK"
                       if inspection.status in ("APPROVED", "CLOSED")
                       else "COMPLETED_NG")
        slot.completed_at = aware(inspection.submitted_at)
        slot.version += 1
        stats["completed"] += 1
        return
    window_start = aware(slot.window_start)
    window_end = aware(slot.window_end)
    grace_end = aware(slot.grace_end)
    if now >= grace_end:
        if slot.status != "MISSED":
            slot.status = "MISSED"
            slot.version += 1
            stats["missed"] += 1
        if slot.missed_alerted_at is None:
            created = False
            for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
                created = _enqueue(
                    db, slot, "MISSED", role,
                    f"Patrol missed: {_slot_label(slot)}",
                    "The 2-hourly patrol window closed with no "
                    "completed patrol inspection.") or created
            if created:
                slot.missed_alerted_at = now
                audit(db, None, "PATROL_SLOT_MISSED",
                      "patrol_schedule", slot.id,
                      after={"machine_id": str(slot.machine_id),
                             "shift_name": slot.shift_name,
                             "window_start": utc_iso(window_start)})
        return
    if now >= window_start:
        if inspection is not None:
            if slot.status != "IN_PROGRESS":
                slot.status = "IN_PROGRESS"
                slot.version += 1
        elif slot.status != "DUE":
            slot.status = "DUE"
            slot.version += 1
            stats["due"] += 1
        if _enqueue(db, slot, "DUE", "INSPECTOR",
                    f"Patrol due: {_slot_label(slot)}",
                    "A 2-hourly patrol inspection is due on this "
                    "running machine."):
            audit(db, None, "PATROL_SLOT_DUE", "patrol_schedule",
                  slot.id,
                  after={"machine_id": str(slot.machine_id),
                         "shift_name": slot.shift_name,
                         "window_start": utc_iso(window_start)})
        reminder_at = window_end - timedelta(
            minutes=config.reminder_before_minutes)
        if now >= reminder_at and slot.reminded_at is None:
            if _enqueue(db, slot, "REMINDER", "INSPECTOR",
                        f"Patrol closing soon: {_slot_label(slot)}",
                        "This patrol window closes soon; complete "
                        "the patrol before the grace period ends."):
                slot.reminded_at = now
    else:
        if slot.status != "UPCOMING":
            slot.status = "UPCOMING"
            slot.version += 1


def sync_patrol_slots(db: Session, now_utc: datetime | None = None,
                      force: bool = False, source: str = "lazy",
                      dispatch: bool = True) -> dict:
    """Generate + transition slots; enqueue + dispatch alerts.

    Caller commits. Lazy callers are throttled via the DB sync-state
    row (one sync per LAZY_SYNC_THROTTLE_SECONDS across processes /
    restarts); force=True (running-status change, start/skip,
    background sweep, tests) always syncs.
    """
    now = aware(now_utc) or datetime.now(timezone.utc)
    config = ensure_config(db)
    state = db.get(pm.PatrolSyncState, 1)
    if state is None:
        state = pm.PatrolSyncState(id=1)
        db.add(state)
        db.flush()
    stats = {"generated": 0, "due": 0, "missed": 0, "completed": 0,
             "dispatched": 0, "throttled": False,
             "active_shift": None, "running_machines": 0}
    if (not force and state.last_sync_at is not None
            and now - aware(state.last_sync_at)
            < timedelta(seconds=LAZY_SYNC_THROTTLE_SECONDS)):
        stats["throttled"] = True
        if dispatch:
            stats["dispatched"] = dispatch_outbox(db)
        return stats

    active = active_shift(config, now)
    if active is not None:
        shift, shift_start, shift_end = active
        stats["active_shift"] = shift["name"]
        windows = shift_windows(shift_start, shift_end,
                                config.interval_minutes)
        enabled_areas = {str(x) for x in
                         (config.enabled_area_ids or [])}
        excluded = {str(x) for x in
                    (config.excluded_machine_ids or [])}
        running = (db.query(pm.MachineRunningState)
                   .options(joinedload(pm.MachineRunningState.machine))
                   .filter_by(status="RUNNING").all())
        for run_state in running:
            machine = run_state.machine
            if (machine is None or not machine.is_active
                    or machine.deleted_at is not None
                    or str(machine.id) in excluded
                    or (enabled_areas
                        and str(machine.area_id) not in enabled_areas)):
                continue
            stats["running_machines"] += 1
            running_since = aware(run_state.running_since)
            for window_start, window_end in windows:
                # Windows that ended before the machine was confirmed
                # running are never retroactively due/missed.
                if running_since and window_end <= running_since:
                    continue
                exists = (db.query(pm.PatrolSchedule.id)
                          .filter_by(machine_id=machine.id,
                                     window_start=window_start)
                          .first())
                if exists:
                    continue
                slot = pm.PatrolSchedule(
                    machine_id=machine.id, area_id=machine.area_id,
                    shift_name=shift["name"],
                    window_start=window_start, window_end=window_end,
                    grace_end=window_end + timedelta(
                        minutes=config.grace_minutes),
                    status="UPCOMING",
                    config_version=config.version)
                try:
                    with db.begin_nested():
                        db.add(slot)
                        db.flush()
                    stats["generated"] += 1
                except IntegrityError:
                    continue  # concurrent sync won the unique key

    open_slots = (db.query(pm.PatrolSchedule)
                  .options(joinedload(pm.PatrolSchedule.machine),
                           joinedload(pm.PatrolSchedule.inspection))
                  .filter(pm.PatrolSchedule.status.in_(
                      ("UPCOMING", "DUE", "IN_PROGRESS", "MISSED")))
                  .all())
    for slot in open_slots:
        _transition(db, slot, now, config, stats)
    db.flush()
    if dispatch:
        stats["dispatched"] = dispatch_outbox(db)
    state.last_sync_at = now
    state.last_sync_source = source
    db.flush()
    return stats


def maybe_sync(db: Session, source: str = "lazy") -> dict:
    return sync_patrol_slots(db, force=False, source=source)


def start_background_sweep(interval_seconds: int = 60) -> bool:
    """Optional daemon sweep (ENABLE_BACKGROUND_SWEEP=1).

    The DB outbox + unique slot key make this safe alongside
    lazy-on-read syncs and across restarts; default OFF.
    """
    if os.environ.get("ENABLE_BACKGROUND_SWEEP") != "1":
        return False

    def _loop():
        from .database import SessionLocal
        while True:
            try:
                db = SessionLocal()
                try:
                    sync_patrol_slots(db, force=True,
                                      source="background")
                    db.commit()
                finally:
                    db.close()
            except Exception:
                pass
            threading.Event().wait(interval_seconds)

    thread = threading.Thread(target=_loop, daemon=True,
                              name="patrol-sweep")
    thread.start()
    return True


# ---------------- serializers / reads ----------------

def slot_out(slot: pm.PatrolSchedule, running_status=None) -> dict:
    machine = slot.machine
    area = slot.area
    return {
        "id": str(slot.id), "machine_id": str(slot.machine_id),
        "machine_code": machine.code if machine else None,
        "machine_name": machine.name if machine else None,
        "area_id": str(slot.area_id),
        "area_code": area.code if area else None,
        "shift_name": slot.shift_name,
        "window_start": utc_iso(aware(slot.window_start)),
        "window_end": utc_iso(aware(slot.window_end)),
        "grace_end": utc_iso(aware(slot.grace_end)),
        "window_label_ist": (
            f"{aware(slot.window_start).astimezone(PLANT_TZ):%H:%M}–"
            f"{aware(slot.window_end).astimezone(PLANT_TZ):%H:%M}"),
        "status": slot.status,
        "inspection_id": (str(slot.inspection_id)
                          if slot.inspection_id else None),
        "started_by": str(slot.started_by) if slot.started_by else None,
        "started_at": utc_iso(aware(slot.started_at)),
        "completed_at": utc_iso(aware(slot.completed_at)),
        "skip_reason": slot.skip_reason,
        "skipped_by": str(slot.skipped_by) if slot.skipped_by else None,
        "running_status": running_status,
        "version": slot.version,
        "created_at": utc_iso(aware(slot.created_at)),
        "updated_at": utc_iso(aware(slot.updated_at)),
    }


def running_status_map(db: Session) -> dict:
    return {row.machine_id: row.status
            for row in db.query(pm.MachineRunningState).all()}


def _refresh_completions(db: Session) -> None:
    """Derive COMPLETED_OK/NG from linked inspections even when the
    lazy sync is throttled, so the board reflects a just-submitted
    patrol immediately (generation/alerts stay throttled)."""
    config = ensure_config(db)
    now = datetime.now(timezone.utc)
    stats = {"generated": 0, "due": 0, "missed": 0, "completed": 0}
    slots = (db.query(pm.PatrolSchedule)
             .options(joinedload(pm.PatrolSchedule.machine),
                      joinedload(pm.PatrolSchedule.inspection))
             .filter(pm.PatrolSchedule.status.in_(
                 ("IN_PROGRESS", "MISSED")),
                 pm.PatrolSchedule.inspection_id.isnot(None))
             .all())
    for slot in slots:
        if (slot.inspection is not None
                and slot.inspection.submitted_at is not None):
            _transition(db, slot, now, config, stats)
    db.flush()


def board(db: Session, now_utc: datetime | None = None) -> dict:
    """Machine x window matrix for the active IST shift."""
    now = aware(now_utc) or datetime.now(timezone.utc)
    sync_patrol_slots(db, now_utc=now, source="board")
    _refresh_completions(db)
    db.commit()
    config = ensure_config(db)
    active = active_shift(config, now)
    machines = (db.query(models.Machine)
                .options(joinedload(models.Machine.area))
                .filter(models.Machine.deleted_at.is_(None))
                .order_by(models.Machine.code).all())
    running = running_status_map(db)
    columns = []
    slots_by_machine: dict = {}
    summary = {status: 0 for status in pm.SLOT_STATUSES}
    if active is not None:
        shift, shift_start, shift_end = active
        windows = shift_windows(shift_start, shift_end,
                                config.interval_minutes)
        columns = [{
            "window_start": utc_iso(w_start),
            "window_end": utc_iso(w_end),
            "label_ist": (
                f"{w_start.astimezone(PLANT_TZ):%H:%M}–"
                f"{w_end.astimezone(PLANT_TZ):%H:%M}"),
        } for w_start, w_end in windows]
        slots = (db.query(pm.PatrolSchedule)
                 .options(joinedload(pm.PatrolSchedule.machine),
                          joinedload(pm.PatrolSchedule.area))
                 .filter(pm.PatrolSchedule.window_start >= shift_start,
                         pm.PatrolSchedule.window_start < shift_end)
                 .order_by(pm.PatrolSchedule.window_start).all())
        for slot in slots:
            slots_by_machine.setdefault(slot.machine_id, []).append(slot)
            summary[slot.status] = summary.get(slot.status, 0) + 1
    decided = (summary["COMPLETED_OK"] + summary["COMPLETED_NG"]
               + summary["MISSED"])
    compliance = (round((summary["COMPLETED_OK"]
                         + summary["COMPLETED_NG"]) / decided, 4)
                  if decided else None)
    rows = []
    for machine in machines:
        machine_slots = slots_by_machine.get(machine.id, [])
        rows.append({
            "machine_id": str(machine.id),
            "machine_code": machine.code,
            "machine_name": machine.name,
            "area_id": str(machine.area_id),
            "area_code": machine.area.code if machine.area else None,
            "is_active": bool(machine.is_active),
            "running_status": running.get(machine.id, "UNKNOWN"),
            "slots": [slot_out(s, running.get(machine.id, "UNKNOWN"))
                      for s in machine_slots],
        })
    return {
        "config": config_out(config),
        "active_shift": ({"name": active[0]["name"],
                          "start": utc_iso(active[1]),
                          "end": utc_iso(active[2])}
                         if active else None),
        "columns": columns, "machines": rows, "summary": summary,
        "due_count": summary["DUE"] + summary["IN_PROGRESS"],
        "missed_count": summary["MISSED"],
        "compliance_rate": compliance,
        "disclaimer": pm.DISCLAIMER,
        "generated_at": utc_iso(now),
    }


def my_due(db: Session, user) -> dict:
    """Inspector due/overdue/upcoming list for the active shift."""
    now = datetime.now(timezone.utc)
    sync_patrol_slots(db, now_utc=now, source="my-due")
    _refresh_completions(db)
    db.commit()
    config = ensure_config(db)
    active = active_shift(config, now)
    query = (db.query(pm.PatrolSchedule)
             .options(joinedload(pm.PatrolSchedule.machine),
                      joinedload(pm.PatrolSchedule.area))
             .filter(pm.PatrolSchedule.status.in_(
                 ("DUE", "IN_PROGRESS", "MISSED", "UPCOMING"))))
    if active is not None:
        query = query.filter(
            pm.PatrolSchedule.window_start >= active[1],
            pm.PatrolSchedule.window_start < active[2])
    slots = query.order_by(pm.PatrolSchedule.window_start,
                           pm.PatrolSchedule.machine_id).all()
    running = running_status_map(db)
    items = [slot_out(s, running.get(s.machine_id, "UNKNOWN"))
             for s in slots]
    return {
        "items": items,
        "due_count": sum(1 for s in slots
                         if s.status in ("DUE", "IN_PROGRESS")),
        "missed_count": sum(1 for s in slots if s.status == "MISSED"),
        "upcoming_count": sum(1 for s in slots
                              if s.status == "UPCOMING"),
        "active_shift": active[0]["name"] if active else None,
        "config": config_out(config),
        "disclaimer": pm.DISCLAIMER,
    }


def patrol_missed_count(db: Session) -> int:
    """PII-free missed count for the TV wallboard (today IST)."""
    try:
        sync_patrol_slots(db, source="tv")
        db.commit()
    except Exception:
        db.rollback()
    config = ensure_config(db)
    now = datetime.now(timezone.utc)
    active = active_shift(config, now)
    query = db.query(pm.PatrolSchedule).filter_by(status="MISSED")
    if active is not None:
        query = query.filter(
            pm.PatrolSchedule.window_start >= active[1],
            pm.PatrolSchedule.window_start < active[2])
    else:
        day_start = datetime.combine(today_ist(now), time.min,
                                     tzinfo=PLANT_TZ)
        query = query.filter(
            pm.PatrolSchedule.window_start
            >= day_start.astimezone(timezone.utc))
    return query.count()


def patrol_missed_by_machine(db: Session) -> dict:
    rows = (db.query(pm.PatrolSchedule.machine_id)
            .filter_by(status="MISSED").all())
    out: dict = {}
    for (machine_id,) in rows:
        out[machine_id] = out.get(machine_id, 0) + 1
    return out


# ---------------- actions ----------------

def set_running_status(db: Session, user, machine_id, status: str,
                       note=None) -> dict:
    if status not in pm.RUNNING_STATUSES:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"status must be one of {pm.RUNNING_STATUSES}",
                       {"fields": {"status": ["invalid"]}})
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if machine is None:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    if status == "RUNNING" and not machine.is_active:
        deny(db, user, "RUNNING_STATUS", None,
             "machine_inactive", 409, "CONFLICT",
             "An inactive machine cannot be marked RUNNING")
    row = (db.query(pm.MachineRunningState)
           .filter_by(machine_id=machine.id).first())
    now = datetime.now(timezone.utc)
    if row is None:
        row = pm.MachineRunningState(machine_id=machine.id,
                                     status="IDLE", version=1)
        db.add(row)
    previous = row.status
    if status == "RUNNING" and previous != "RUNNING":
        row.running_since = now
    if status != "RUNNING":
        row.running_since = None
    row.status = status
    row.note = note
    row.updated_by = user.id
    row.version += 1
    db.flush()
    audit(db, user, "MACHINE_RUNNING_STATUS_UPDATED",
          "machine_running_state", row.id,
          before={"status": previous},
          after={"machine_id": str(machine.id),
                 "machine_code": machine.code, "status": status})
    # A newly-running machine gets its due slots immediately.
    sync_patrol_slots(db, force=True, source="running-status")
    return {"machine_id": str(machine.id),
            "machine_code": machine.code, "status": row.status,
            "running_since": utc_iso(aware(row.running_since)),
            "version": row.version}


def _snapshot(cv) -> dict:
    return {"label": cv.label, "instruction": cv.instruction,
            "acceptance_criteria": cv.acceptance_criteria,
            "result_type": cv.result_type,
            "is_required": cv.is_required,
            "is_enabled": cv.is_enabled, "sort_order": cv.sort_order,
            "numeric_min": (float(cv.numeric_min)
                            if cv.numeric_min is not None else None),
            "numeric_max": (float(cv.numeric_max)
                            if cv.numeric_max is not None else None),
            "unit": cv.unit, "select_options": cv.select_options,
            "ng_values": cv.ng_values,
            "photo_required": cv.photo_required,
            "config": cv.config or {}}


def start_slot(db: Session, user, slot_id, payload: dict):
    """Create/link the PATROL-kind draft inspection for a due slot.

    Idempotent: starting an IN_PROGRESS slot returns its existing
    inspection. The inspection_kind='PATROL' record reuses the whole
    checklist/photo/offline engine but never counts in FPA KPIs and
    never satisfies the release gate.
    """
    sync_patrol_slots(db, force=True, source="start")
    slot = (db.query(pm.PatrolSchedule)
            .options(joinedload(pm.PatrolSchedule.machine),
                     joinedload(pm.PatrolSchedule.area),
                     joinedload(pm.PatrolSchedule.inspection))
            .filter(pm.PatrolSchedule.id == slot_id).first())
    if slot is None:
        raise ApiError(404, "NOT_FOUND", "Patrol slot not found")
    if slot.status == "IN_PROGRESS" and slot.inspection_id:
        return slot, True
    if slot.status != "DUE":
        deny(db, user, "START", slot.id,
             f"slot_status:{slot.status}", 409, "CONFLICT",
             f"Patrol slot is {slot.status}; only a DUE slot can "
             "be started")
    machine = slot.machine
    part_revision_id = payload.get("part_revision_id")
    if part_revision_id:
        revision = (db.query(models.PartRevision)
                    .options(joinedload(models.PartRevision.part))
                    .filter_by(id=part_revision_id).first())
        if revision is None or revision.part.deleted_at is not None:
            deny(db, user, "START", slot.id,
                 "part_revision_not_found", 422, "VALIDATION_ERROR",
                 "Part revision not found",
                 {"fields": {"part_revision_id": ["not found"]}})
    else:
        # Default to the part/revision of the latest FPA on this
        # machine (the part currently running); never invent one.
        latest = (db.query(models.Inspection)
                  .filter(models.Inspection.machine_id == machine.id,
                          models.Inspection.inspection_kind == "FPA")
                  .order_by(models.Inspection.created_at.desc())
                  .first())
        if latest is None:
            deny(db, user, "START", slot.id,
                 "patrol_context_required", 422,
                 "PATROL_CONTEXT_REQUIRED",
                 "No FPA history on this machine; supply "
                 "part_revision_id to start the patrol",
                 {"fields": {"part_revision_id": ["required"]}})
        revision = (db.query(models.PartRevision)
                    .options(joinedload(models.PartRevision.part))
                    .filter_by(id=latest.part_revision_id).first())
    from .serializers import resolve_template_version
    template_version = resolve_template_version(
        db, machine, part_id=revision.part_id)
    if template_version is None:
        deny(db, user, "START", slot.id, "no_template", 422,
             "VALIDATION_ERROR",
             "No published inspection template applies",
             {"fields": {"machine_id": ["no applicable template"]}})
    inspection = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id,
        template_version_id=template_version.id,
        inspector_id=user.id, status="DRAFT",
        inspection_kind="PATROL",
        batch_lot=payload.get("batch_lot"))
    db.add(inspection)
    db.flush()
    for cv in template_version.checkpoint_versions:
        db.add(models.InspectionCheckpoint(
            inspection_id=inspection.id, checkpoint_id=cv.checkpoint_id,
            checkpoint_version_id=cv.id, snapshot=_snapshot(cv),
            verdict="UNSET"))
    slot.inspection_id = inspection.id
    slot.started_by = user.id
    slot.started_at = datetime.now(timezone.utc)
    slot.status = "IN_PROGRESS"
    slot.version += 1
    db.flush()
    audit(db, user, "PATROL_STARTED", "patrol_schedule", slot.id,
          after={"machine_id": str(machine.id),
                 "machine_code": machine.code,
                 "inspection_id": str(inspection.id),
                 "inspection_kind": "PATROL",
                 "shift_name": slot.shift_name})
    return slot, False


def skip_slot(db: Session, user, slot_id, reason: str):
    """QE/QM skip with mandatory reason (RBAC in the router)."""
    reason = str(reason or "").strip()
    if not reason:
        deny(db, user, "SKIP", slot_id, "reason_required", 422,
             "VALIDATION_ERROR", "Skip reason is required",
             {"fields": {"reason": ["required"]}})
    sync_patrol_slots(db, force=True, source="skip")
    slot = (db.query(pm.PatrolSchedule)
            .options(joinedload(pm.PatrolSchedule.machine),
                     joinedload(pm.PatrolSchedule.area))
            .filter(pm.PatrolSchedule.id == slot_id).first())
    if slot is None:
        raise ApiError(404, "NOT_FOUND", "Patrol slot not found")
    if slot.status not in ("UPCOMING", "DUE"):
        deny(db, user, "SKIP", slot.id,
             f"slot_status:{slot.status}", 409, "CONFLICT",
             f"Patrol slot is {slot.status}; only UPCOMING/DUE "
             "slots can be skipped")
    slot.status = "SKIPPED"
    slot.skip_reason = reason[:2000]
    slot.skipped_by = user.id
    slot.skipped_at = datetime.now(timezone.utc)
    slot.version += 1
    db.flush()
    audit(db, user, "PATROL_SKIPPED", "patrol_schedule", slot.id,
          after={"machine_id": str(slot.machine_id),
                 "shift_name": slot.shift_name, "reason": reason})
    return slot
