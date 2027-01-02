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

from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, joinedload

from . import models
from . import patrol_models as pm
from .deps import ApiError
from .gauge_service import PLANT_TZ, today_ist
from .intelligence.common import aware
from .schemas import utc_iso
from .services import audit, notify
from .services import notify_role as _notify_role_querying


def notify_role(db: Session, role_code: str, type_: str, title: str,
                body: str, entity_type=None, entity_id=None,
                dedupe_prefix=None, recipients=None):
    """services.notify_role, optionally with preloaded recipient
    user ids (dispatch_outbox loads them once per batch instead
    of re-querying the role's users for every outbox row).
    Dedupe keys are identical either way:
    f"{dedupe_prefix}:{user_id}"."""
    if recipients is None:
        return _notify_role_querying(
            db, role_code, type_, title, body,
            entity_type=entity_type, entity_id=entity_id,
            dedupe_prefix=dedupe_prefix)
    for user_id in recipients:
        notify(db, user_id, type_, title, body, entity_type,
               entity_id,
               dedupe_key=(f"{dedupe_prefix}:{user_id}"
                           if dedupe_prefix else None))

LAZY_SYNC_THROTTLE_SECONDS = 60
# Outbox poison guard: a row that keeps failing (or whose target role
# has no active recipient) is terminally FAILED after this many
# dispatch attempts instead of being retried forever / head-of-line
# blocking newer alerts.
MAX_OUTBOX_ATTEMPTS = 5
MAX_DISPATCH_BATCH = 200
# Sync / read bounds: transitions and reconciliation only scan a
# bounded date window (never the whole patrol history), oldest
# first, capped per run so a huge backlog drains over successive
# syncs instead of one unbounded query.
SYNC_LOOKBACK_DAYS = 7
SYNC_LOOKAHEAD_DAYS = 2
SYNC_SLOT_LIMIT = 1000
MY_DUE_DEFAULT_LIMIT = 200
MY_DUE_MAX_LIMIT = 500
# Bounded scan behind the capped item list (one shift/day scope;
# generous enough that counts stay exact at the 15-min minimum
# interval for a plant-sized machine count).
MY_DUE_SCAN_LIMIT = 5000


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
    # Minute-of-day intervals on a 24h clock; overnight shifts wrap
    # and are split so overlap with early-morning shifts is caught.
    # Adjacent shifts (end == next start, the demo A/B/C roster) are
    # not an overlap.
    occupied: list[tuple[int, int, str]] = []
    for raw in shifts:
        if not isinstance(raw, dict):
            raise ApiError(422, "VALIDATION_ERROR", "Invalid shift",
                           {"fields": {"shifts": ["invalid"]}})
        name = str(raw.get("name") or "").strip()
        start = str(raw.get("start") or "").strip()
        end = str(raw.get("end") or "").strip()
        try:
            start_t = _parse_hhmm(start)
            end_t = _parse_hhmm(end)
        except Exception:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Shift start/end must be HH:MM (IST)",
                {"fields": {"shifts": ["start/end must be HH:MM"]}})
        if not name or len(name) > 64 or name in names \
                or start_t == end_t:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Shift names must be unique and start != end",
                           {"fields": {"shifts": ["invalid shift"]}})
        start_min = start_t.hour * 60 + start_t.minute
        end_min = end_t.hour * 60 + end_t.minute
        spans = ([(start_min, end_min)] if end_min > start_min
                 else [(start_min, 1440), (0, end_min)])
        for span_start, span_end in spans:
            if span_start == span_end:
                continue
            for other_start, other_end, other_name in occupied:
                if span_start < other_end and other_start < span_end:
                    raise ApiError(
                        422, "VALIDATION_ERROR",
                        f"Shift {name!r} overlaps shift "
                        f"{other_name!r}",
                        {"fields": {"shifts": [
                            f"overlaps {other_name}"]}})
        occupied.extend((s, e, name) for s, e in spans if s != e)
        names.add(name)
        out.append({"name": name,
                    "start": start_t.strftime("%H:%M"),
                    "end": end_t.strftime("%H:%M")})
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
    # Dedupe (order-preserving) and verify every referenced area /
    # machine actually exists — a typo'd UUID must not silently
    # disable patrol for a whole area or exclude nothing.
    enabled = list(dict.fromkeys(enabled))
    excluded = list(dict.fromkeys(excluded))
    if enabled:
        found = {str(row_id) for (row_id,) in db.query(
            models.ProductionArea.id).filter(
                models.ProductionArea.id.in_(
                    [uuid.UUID(x) for x in enabled])).all()}
        missing = [x for x in enabled if x not in found]
        if missing:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "enabled_area_ids contains unknown production area(s)",
                {"fields": {"enabled_area_ids": [
                    f"unknown area: {x}" for x in missing]}})
    if excluded:
        found = {str(row_id) for (row_id,) in db.query(
            models.Machine.id).filter(
                models.Machine.id.in_(
                    [uuid.UUID(x) for x in excluded]),
                models.Machine.deleted_at.is_(None)).all()}
        missing = [x for x in excluded if x not in found]
        if missing:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "excluded_machine_ids contains unknown machine(s)",
                {"fields": {"excluded_machine_ids": [
                    f"unknown machine: {x}" for x in missing]}})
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


def _role_recipient_count(db: Session, role_code: str) -> int:
    return (db.query(models.User.id)
            .join(models.UserRole,
                  models.UserRole.user_id == models.User.id)
            .join(models.Role, models.Role.id == models.UserRole.role_id)
            .filter(models.Role.code == role_code,
                    models.User.is_active.is_(True)).count())


def _outbox_still_relevant(db: Session, row,
                           slot_statuses: dict | None = None
                           ) -> str | None:
    """Reason string when the alert no longer applies (slot was
    auto-cancelled / completed / already started), else None.
    slot_statuses is dispatch_outbox's one-query preload of
    {slot_id: status} for the batch; without it the slot is
    fetched per row (single-row callers)."""
    if slot_statuses is not None:
        status = slot_statuses.get(row.slot_id)
        if status is None:
            return "slot_missing"
    else:
        slot = db.get(pm.PatrolSchedule, row.slot_id)
        if slot is None:
            return "slot_missing"
        status = slot.status
    if row.kind in ("DUE", "REMINDER"):
        if status not in ("UPCOMING", "DUE"):
            return f"slot_no_longer_open:{status}"
    elif row.kind == "MISSED" and status != "MISSED":
        return f"slot_no_longer_missed:{status}"
    return None


def _preload_recipients(db: Session, roles) -> tuple[dict, dict]:
    """({role: [user_id, ...]}, {role: exception}) for a dispatch
    batch: recipient counts via _role_recipient_count once per
    DISTINCT role (not per row) plus one query for all roles'
    active user ids. A role whose count lookup raises is not
    fatal to the batch: the exception is returned and re-raised
    inside that role's rows' savepoints, so it counts as a
    capped attempt per row exactly as the old per-row pre-check
    did, and never blocks other roles' rows."""
    recipients: dict = {role: [] for role in roles}
    errors: dict = {}
    for role in roles:
        try:
            with db.begin_nested():
                _role_recipient_count(db, role)
        except Exception as exc:  # poison pre-check, per role
            errors[role] = exc
    live_roles = [r for r in roles if r not in errors]
    if live_roles:
        try:
            with db.begin_nested():
                pairs = (db.query(models.Role.code, models.User.id)
                         .join(models.UserRole,
                               models.UserRole.user_id
                               == models.User.id)
                         .join(models.Role,
                               models.Role.id
                               == models.UserRole.role_id)
                         .filter(models.Role.code.in_(live_roles),
                                 models.User.is_active.is_(True))
                         .all())
            for role, user_id in pairs:
                # Duplicate UserRole rows would notify twice in
                # services.notify_role, but the dedupe key makes
                # the second a no-op; dedupe ids up front.
                if user_id not in recipients[role]:
                    recipients[role].append(user_id)
        except Exception as exc:
            for role in live_roles:
                errors[role] = exc
    return recipients, errors


def dispatch_outbox(db: Session, limit: int = 200) -> int:
    """Dispatch PENDING outbox rows as role notifications.

    Rows are processed oldest-first (created_at, id) and each in its
    own SAVEPOINT: a poison row rolls back only its own partial
    notifications, never earlier rows or the caller's transaction,
    and never blocks later rows in the same batch. A row is marked
    SENT only when its target role has at least one active
    recipient; failures / no-recipient rows stay PENDING for retry
    until MAX_OUTBOX_ATTEMPTS, then terminally FAILED.
    notify_role dedupes per user on the outbox key, so a crash
    between notify and marking SENT still cannot double-send.
    """
    limit = max(1, min(int(limit or MAX_DISPATCH_BATCH),
                       MAX_DISPATCH_BATCH))
    rows = (db.query(pm.PatrolNotificationOutbox)
            .filter_by(status="PENDING")
            .order_by(pm.PatrolNotificationOutbox.created_at,
                      pm.PatrolNotificationOutbox.id)
            .limit(limit).all())
    # Batch preloads (was: recipient-count + slot fetch + role
    # user query PER ROW): slot statuses in one query, recipient
    # counts/users once per distinct target role. Notification
    # creation itself stays per row/recipient (dedupe-checked).
    slot_statuses = {}
    recipients: dict = {}
    recipient_errors: dict = {}
    if rows:
        slot_statuses = dict(
            db.query(pm.PatrolSchedule.id, pm.PatrolSchedule.status)
            .filter(pm.PatrolSchedule.id.in_(
                {row.slot_id for row in rows})).all())
        recipients, recipient_errors = _preload_recipients(
            db, sorted({row.target_role for row in rows}))
    sent = 0
    for row in rows:
        row_id = row.id
        # EVERY per-row step (relevance/recipient pre-checks too, not
        # just notify) runs inside the row's SAVEPOINT + try: a
        # poison row whose pre-check raises must count as one failed
        # attempt and move on, never abort the batch / caller's
        # transaction and head-of-line block every later alert on
        # every subsequent sweep.
        try:
            with db.begin_nested():
                if (row.attempts or 0) >= MAX_OUTBOX_ATTEMPTS:
                    row.status = "FAILED"
                    row.last_error = (row.last_error
                                      or "max_attempts_exceeded")[:500]
                    db.flush()
                    continue
                stale = _outbox_still_relevant(
                    db, row, slot_statuses=slot_statuses)
                if stale is not None:
                    row.status = "FAILED"
                    row.attempts = (row.attempts or 0) + 1
                    row.last_error = stale[:500]
                    db.flush()
                    continue
                if row.target_role in recipient_errors:
                    # Pre-check poison for this role: raise inside
                    # the row savepoint so it is one capped
                    # attempt, never a batch abort.
                    raise recipient_errors[row.target_role]
                if not recipients.get(row.target_role):
                    # Nobody to alert: never claim SENT. Retry on
                    # later sweeps (a user may be activated) up to
                    # the cap.
                    row.attempts = (row.attempts or 0) + 1
                    row.last_error = \
                        f"no_recipients:{row.target_role}"[:500]
                    if row.attempts >= MAX_OUTBOX_ATTEMPTS:
                        row.status = "FAILED"
                    db.flush()
                    continue
                notify_role(db, row.target_role, f"PATROL_{row.kind}",
                            row.title, row.body,
                            entity_type="patrol_schedule",
                            entity_id=row.slot_id,
                            dedupe_prefix=row.dedupe_key,
                            recipients=recipients[row.target_role])
                row.status = "SENT"
                row.attempts = (row.attempts or 0) + 1
                row.sent_at = datetime.now(timezone.utc)
                row.last_error = None
                db.flush()
            sent += 1
        except Exception as exc:
            # The savepoint rollback undid any partial notifications
            # from this row and expired ORM state; re-fetch the row
            # before recording the failed attempt in the outer
            # transaction.
            row = db.get(pm.PatrolNotificationOutbox, row_id)
            if row is None or row.status != "PENDING":
                continue
            row.attempts = (row.attempts or 0) + 1
            row.last_error = str(exc)[:500]
            if row.attempts >= MAX_OUTBOX_ATTEMPTS:
                row.status = "FAILED"
            db.flush()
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


def _final_patrol_verdict(db: Session, inspection) -> str | None:
    """'COMPLETED_OK' / 'COMPLETED_NG' only on a FINAL verdict.

    A submitted patrol that is UNDER_REVIEW / SUBMITTED / PENDING, or
    auto-REJECTED on an NG checkpoint but not yet QE-confirmed, has
    no final verdict yet: QE may still approve it (directly from
    REJECTED, or after ESCALATE), so marking COMPLETED_NG at submit
    time is premature. Final NG = REJECTED with a REJECT_CONFIRM
    disposition, or CLOSED whose last disposition / checkpoint
    record is NG. Final OK = APPROVED, or CLOSED after APPROVE /
    with no NG checkpoint.
    """
    if inspection is None or inspection.submitted_at is None:
        return None
    if inspection.status == "APPROVED":
        return "COMPLETED_OK"
    if inspection.status not in ("REJECTED", "CLOSED"):
        return None
    # Only the newest decisive disposition matters (COMMENT /
    # REQUEST_REVISION / CLOSE never decide): one bounded row, not
    # the inspection's whole review history, per slot per sweep.
    latest = (db.query(models.QualityReview.action)
              .filter_by(inspection_id=inspection.id)
              .filter(models.QualityReview.action.in_(
                  ("REJECT_CONFIRM", "APPROVE", "ESCALATE")))
              .order_by(models.QualityReview.created_at.desc(),
                        models.QualityReview.id.desc())
              .limit(1).scalar())
    if latest == "REJECT_CONFIRM":
        return "COMPLETED_NG"
    if latest == "APPROVE":
        return "COMPLETED_OK"
    # ESCALATE (or none): re-review opened / no disposition yet, so
    # no final verdict from history; fall through.
    if inspection.status == "REJECTED":
        return None  # auto-rejected, awaiting QE confirmation
    # CLOSED is terminal even without a disposition (closed from
    # UNDER_REVIEW / unconfirmed REJECTED): the checkpoint record
    # is the final verdict.
    has_ng = (db.query(models.InspectionCheckpoint.id)
              .filter_by(inspection_id=inspection.id, verdict="NG")
              .first())
    return "COMPLETED_NG" if has_ng else "COMPLETED_OK"


def _transition(db: Session, slot: pm.PatrolSchedule, now: datetime,
                config: pm.PatrolConfig, stats: dict,
                reminder_minutes: int | None = None) -> None:
    """Advance one slot's status + enqueue due/reminder/missed.

    reminder_minutes is the slot's own config-version snapshot (the
    grace deadline is already snapshotted in slot.grace_end at
    generation), so a later config edit never retroactively moves
    an existing slot's reminder/grace.
    """
    if slot.status == "SKIPPED":
        return
    inspection = slot.inspection
    verdict = _final_patrol_verdict(db, inspection)
    if verdict is not None:
        if slot.status != verdict:
            slot.status = verdict
            slot.completed_at = aware(inspection.submitted_at)
            slot.version += 1
            stats["completed"] += 1
        return
    if slot.status in ("COMPLETED_OK", "COMPLETED_NG"):
        # Premature completion (e.g. COMPLETED_NG stamped at submit
        # before QE review): heal back to IN_PROGRESS until a final
        # verdict exists.
        slot.status = "IN_PROGRESS"
        slot.completed_at = None
        slot.version += 1
    if inspection is not None and inspection.submitted_at is not None:
        # Submitted and awaiting final verdict: the patrol was done,
        # so it is never MISSED while review is pending, even past
        # the grace deadline.
        if slot.status != "IN_PROGRESS":
            slot.status = "IN_PROGRESS"
            slot.version += 1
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
            minutes=(config.reminder_before_minutes
                     if reminder_minutes is None
                     else reminder_minutes))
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


def _auto_cancel(db: Session, slot, reason: str, now: datetime,
                 stats: dict) -> None:
    """Cancel (SKIPPED) an unstarted slot that is no longer owed:
    machine idle/off/maintenance/excluded, or superseded by a
    config interval/shift change. Never becomes MISSED."""
    previous = slot.status
    slot.status = "SKIPPED"
    slot.skip_reason = f"auto_cancelled:{reason}"[:2000]
    slot.skipped_by = None
    slot.skipped_at = now
    slot.version += 1
    stats["cancelled"] = stats.get("cancelled", 0) + 1
    audit(db, None, "PATROL_SLOT_AUTO_CANCELLED", "patrol_schedule",
          slot.id,
          before={"status": previous},
          after={"machine_id": str(slot.machine_id),
                 "shift_name": slot.shift_name,
                 "window_start": utc_iso(aware(slot.window_start)),
                 "reason": reason})


def _cancel_still_justified(slot, now: datetime, effective_at) -> bool:
    """Cancel if the slot has not reached its missed deadline yet,
    or it provably became un-owed before that deadline (so a late
    sync must not retroactively mark it MISSED). A slot whose
    deadline passed while it was still owed stays MISSED."""
    grace_end = aware(slot.grace_end)
    if grace_end > now:
        return True
    return bool(effective_at and aware(effective_at) < grace_end)


def sync_patrol_slots(db: Session, now_utc: datetime | None = None,
                      force: bool = False, source: str = "lazy",
                      dispatch: bool = True) -> dict:
    """Generate + transition slots; enqueue + dispatch alerts.

    Caller commits. Lazy callers are throttled via the DB sync-state
    row (one sync per LAZY_SYNC_THROTTLE_SECONDS across processes /
    restarts); force=True (running-status change, start/skip,
    background sweep, tests) always syncs.

    Reconciliation, before generation: unstarted slots for machines
    that are no longer RUNNING / eligible (idle, off, maintenance,
    unknown, excluded, area disabled, inactive) and slots superseded
    by an interval/shift config change (window no longer in the
    active shift tiling) are auto-cancelled (SKIPPED), never MISSED.
    IN_PROGRESS slots are never auto-cancelled. The slot scan is
    date-bounded (SYNC_LOOKBACK_DAYS..SYNC_LOOKAHEAD_DAYS) and
    row-capped, oldest first.
    """
    now = aware(now_utc) or datetime.now(timezone.utc)
    config = ensure_config(db)
    state = db.get(pm.PatrolSyncState, 1)
    if state is None:
        state = pm.PatrolSyncState(id=1)
        db.add(state)
        db.flush()
    stats = {"generated": 0, "due": 0, "missed": 0, "completed": 0,
             "cancelled": 0, "dispatched": 0, "throttled": False,
             "active_shift": None, "running_machines": 0}
    if (not force and state.last_sync_at is not None
            and now - aware(state.last_sync_at)
            < timedelta(seconds=LAZY_SYNC_THROTTLE_SECONDS)):
        stats["throttled"] = True
        if dispatch:
            stats["dispatched"] = dispatch_outbox(db)
        return stats

    active = active_shift(config, now)
    windows = []
    shift = shift_start = shift_end = None
    if active is not None:
        shift, shift_start, shift_end = active
        stats["active_shift"] = shift["name"]
        windows = shift_windows(shift_start, shift_end,
                                config.interval_minutes)
    window_set = set(windows)
    enabled_areas = {str(x) for x in (config.enabled_area_ids or [])}
    excluded = {str(x) for x in (config.excluded_machine_ids or [])}

    # Bounded candidate scans (reconcile + transition), in TWO
    # separately-capped sets so neither starvation mode returns:
    # - OPEN slots (UPCOMING/DUE, IN_PROGRESS unsubmitted) have
    #   their own cap that terminal history can never consume
    #   (load fix: 5000 old alerted MISSED filled the old single
    #   oldest-1000 scan and current DUE slots never
    #   transitioned), ordered recent-first within the cap (407:
    #   current/recent slots before old open backlog, so a stale
    #   backlog cannot starve today's DUE either), then oldest.
    # - HEAL slots (terminal/review-pending rows where a heal is
    #   still possible) have their own cap, healable rows first,
    #   then oldest, so the backlog drains over successive syncs:
    #   IN_PROGRESS with a submitted inspection (awaiting final
    #   verdict; kept out of the open set so a review backlog
    #   cannot starve DUE transitions), MISSED unalerted or with
    #   a submitted inspection, and COMPLETED_OK/NG whose
    #   inspection is not already the matching final verdict
    #   (premature-completion heal; COMPLETED_OK + APPROVED is
    #   provably final and excluded; recent COMPLETED with no
    #   inspection at all also heals, per 407's recent-completed
    #   fill, bounded to the last day so ancient rows cannot
    #   mass-heal). Remaining already-alerted MISSED rows fill
    #   only leftover heal-cap space (407 kept MISSED scannable
    #   for late reconcile auto-cancel when the machine provably
    #   became un-owed before its deadline); they can never
    #   displace a healable row or an open slot.
    lower = now - timedelta(days=SYNC_LOOKBACK_DAYS)
    upper = now + timedelta(days=SYNC_LOOKAHEAD_DAYS)
    recent = now - timedelta(days=1)
    insp = aliased(models.Inspection)

    def _candidates(condition, order):
        return (db.query(pm.PatrolSchedule)
                .options(joinedload(pm.PatrolSchedule.machine),
                         joinedload(pm.PatrolSchedule.inspection))
                .outerjoin(insp,
                           insp.id == pm.PatrolSchedule.inspection_id)
                .filter(condition,
                        pm.PatrolSchedule.window_start >= lower,
                        pm.PatrolSchedule.window_start <= upper)
                .order_by(*order)
                .limit(SYNC_SLOT_LIMIT).all())

    open_candidates = _candidates(
        or_(pm.PatrolSchedule.status.in_(("UPCOMING", "DUE")),
            and_(pm.PatrolSchedule.status == "IN_PROGRESS",
                 or_(pm.PatrolSchedule.inspection_id.is_(None),
                     insp.submitted_at.is_(None)))),
        (case((pm.PatrolSchedule.window_start >= recent, 0),
              else_=1),
         pm.PatrolSchedule.window_start,
         pm.PatrolSchedule.id))
    healable = or_(
        and_(pm.PatrolSchedule.status == "IN_PROGRESS",
             insp.submitted_at.isnot(None)),
        and_(pm.PatrolSchedule.status == "MISSED",
             or_(pm.PatrolSchedule.missed_alerted_at.is_(None),
                 insp.submitted_at.isnot(None))),
        and_(pm.PatrolSchedule.status.in_(
                 ("COMPLETED_OK", "COMPLETED_NG")),
             or_(and_(pm.PatrolSchedule.inspection_id.is_(None),
                      pm.PatrolSchedule.window_start >= recent),
                 and_(pm.PatrolSchedule.inspection_id.isnot(None),
                      or_(pm.PatrolSchedule.status
                          != "COMPLETED_OK",
                          insp.status != "APPROVED")))))
    heal_candidates = _candidates(
        or_(healable, pm.PatrolSchedule.status == "MISSED"),
        (case((healable, 0), else_=1),
         pm.PatrolSchedule.window_start,
         pm.PatrolSchedule.id))
    candidates = list({slot.id: slot for slot in
                       open_candidates + heal_candidates}.values())

    run_states = {row.machine_id: row for row in
                  db.query(pm.MachineRunningState)
                  .options(joinedload(
                      pm.MachineRunningState.machine)).all()}

    def ineligibility(machine):
        """(reason, effective_at) or None when patrol is owed."""
        if machine is None or machine.deleted_at is not None \
                or not machine.is_active:
            return ("machine_inactive",
                    aware(machine.updated_at) if machine else None)
        if str(machine.id) in excluded:
            return ("machine_excluded", aware(config.created_at))
        if enabled_areas and str(machine.area_id) not in enabled_areas:
            return ("area_not_enabled", aware(config.created_at))
        run_state = run_states.get(machine.id)
        if run_state is None:
            return ("running_unknown", None)
        if run_state.status != "RUNNING":
            return (f"machine_not_running:{run_state.status}",
                    aware(run_state.updated_at))
        return None

    # --- reconcile: cancel unstarted slots no longer owed ---
    for slot in candidates:
        if slot.inspection_id is not None or slot.status not in (
                "UPCOMING", "DUE", "MISSED"):
            continue
        machine = slot.machine
        reason = None
        effective_at = None
        ineligible = ineligibility(machine)
        if ineligible is not None:
            reason, effective_at = ineligible
        elif slot.config_version is not None \
                and slot.config_version != config.version:
            # Superseded tiling: interval/shift changed since this
            # slot was generated. (Manual slots with no config
            # version are left alone.)
            window = (aware(slot.window_start),
                      aware(slot.window_end))
            if active is not None:
                overlaps_shift = (window[0] < shift_end
                                  and window[1] > shift_start)
                if overlaps_shift and window not in window_set:
                    reason = "config_interval_or_shift_changed"
                    effective_at = aware(config.created_at)
                elif window in window_set \
                        and slot.shift_name != shift["name"]:
                    slot.shift_name = shift["name"]
            elif slot.status == "UPCOMING" and window[0] > now:
                # No active shift and a future slot from a previous
                # policy: its shift no longer exists as configured.
                reason = "no_active_shift"
                effective_at = aware(config.created_at)
        if reason and _cancel_still_justified(slot, now, effective_at):
            _auto_cancel(db, slot, reason, now, stats)
        elif machine is not None and slot.area_id != machine.area_id \
                and slot.status in ("UPCOMING", "DUE"):
            slot.area_id = machine.area_id  # machine moved area
    db.flush()

    # --- generation: RUNNING + eligible machines, active shift ---
    generated_slots = []
    if active is not None:
        # Slice F scale probe: generation used to run 2 queries per
        # (running machine x window) — overlap probe + existing-slot
        # lookup — i.e. ~1600 queries for 200 running machines x 4
        # windows on every unthrottled sync (TV/board/my-due trigger
        # it). Preload both sets in 2 queries total; semantics below
        # are unchanged (unique key + IntegrityError still guard a
        # concurrent sync).
        eligible = []
        for run_state in run_states.values():
            if run_state.status != "RUNNING":
                continue
            machine = run_state.machine
            if ineligibility(machine) is not None:
                continue
            eligible.append((run_state, machine))
        existing_by_key = {}
        overlap_by_machine: dict = {}
        if eligible and windows:
            eligible_ids = [m.id for _rs, m in eligible]
            for slot in (db.query(pm.PatrolSchedule)
                         .filter(pm.PatrolSchedule.machine_id.in_(
                                     eligible_ids),
                                 pm.PatrolSchedule.window_start.in_(
                                     [w[0] for w in windows]))
                         .all()):
                existing_by_key[(slot.machine_id,
                                 aware(slot.window_start))] = slot
            for machine_id, w_start, w_end in (
                    db.query(pm.PatrolSchedule.machine_id,
                             pm.PatrolSchedule.window_start,
                             pm.PatrolSchedule.window_end)
                    .filter(pm.PatrolSchedule.machine_id.in_(eligible_ids),
                            pm.PatrolSchedule.status.in_(
                                ("IN_PROGRESS", "COMPLETED_OK",
                                 "COMPLETED_NG")),
                            pm.PatrolSchedule.window_start < shift_end,
                            pm.PatrolSchedule.window_end > shift_start)
                    .all()):
                overlap_by_machine.setdefault(machine_id, []).append(
                    (aware(w_start), aware(w_end)))
        for run_state, machine in eligible:
            stats["running_machines"] += 1
            # running_since NULL (legacy/corrupt RUNNING row) is
            # fail-closed: treat the machine as confirmed running
            # only from now, so past windows are never retroactively
            # generated/MISSED; the current window is still due.
            running_since = aware(run_state.running_since) or now
            for window_start, window_end in windows:
                if window_end <= running_since:
                    continue
                # No overlapping duplicate work: a window already
                # covered by an in-progress/completed patrol (e.g.
                # started under the previous interval tiling) is
                # not generated again.
                if any(o_start < window_end and o_end > window_start
                       for o_start, o_end in
                       overlap_by_machine.get(machine.id, ())):
                    continue
                existing = existing_by_key.get(
                    (machine.id, aware(window_start)))
                if existing is not None:
                    # Revive an auto-cancelled slot when the machine
                    # is running/eligible again under this tiling;
                    # a manual QE/QM skip is never revived.
                    if (existing.status == "SKIPPED"
                            and existing.inspection_id is None
                            and (existing.skip_reason or "")
                            .startswith("auto_cancelled:")
                            and aware(existing.grace_end) > now):
                        existing.status = "UPCOMING"
                        existing.window_end = window_end
                        existing.grace_end = window_end + timedelta(
                            minutes=config.grace_minutes)
                        existing.shift_name = shift["name"]
                        existing.area_id = machine.area_id
                        existing.config_version = config.version
                        existing.skip_reason = None
                        existing.skipped_by = None
                        existing.skipped_at = None
                        existing.version += 1
                        generated_slots.append(existing)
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
                    generated_slots.append(slot)
                    existing_by_key[(machine.id,
                                     aware(window_start))] = slot
                except IntegrityError:
                    continue  # concurrent sync won the unique key

    # --- transition (reminder from each slot's config snapshot) ---
    to_transition = {slot.id: slot for slot in candidates
                     if slot.status != "SKIPPED"}
    for slot in generated_slots:
        to_transition[slot.id] = slot
    versions = {slot.config_version for slot in to_transition.values()
                if slot.config_version is not None}
    reminder_by_version = {}
    if versions:
        reminder_by_version = {
            row.version: row.reminder_before_minutes
            for row in db.query(pm.PatrolConfig).filter(
                pm.PatrolConfig.version.in_(versions)).all()}
    for slot in sorted(to_transition.values(),
                       key=lambda s: (aware(s.window_start),
                                      str(s.id))):
        _transition(db, slot, now, config, stats,
                    reminder_minutes=reminder_by_version.get(
                        slot.config_version))
    db.flush()
    if dispatch:
        stats["dispatched"] = dispatch_outbox(db)
    state.last_sync_at = now
    state.last_sync_source = source
    db.flush()
    return stats


def maybe_sync(db: Session, source: str = "lazy") -> dict:
    return sync_patrol_slots(db, force=False, source=source)


_sweep_lock = threading.Lock()
_sweep_thread: threading.Thread | None = None
# Floor for the sweep cadence: a zero/negative/tiny interval would
# turn Event.wait() into a busy loop hammering the DB (retry storm
# against a failing database included).
MIN_SWEEP_INTERVAL_SECONDS = 10
MAX_SWEEP_BACKOFF_SECONDS = 900


def start_background_sweep(interval_seconds: int = 60) -> bool:
    """Optional daemon sweep (ENABLE_BACKGROUND_SWEEP=1).

    The DB outbox + unique slot key make this safe alongside
    lazy-on-read syncs and across restarts; default OFF. At most
    one sweep thread per process (repeat startup calls are no-ops,
    not duplicate sweepers contending on the same rows), the
    interval is clamped to a sane floor, and consecutive failures
    back off exponentially (capped) instead of retrying at full
    cadence forever against a broken DB.
    """
    global _sweep_thread
    if os.environ.get("ENABLE_BACKGROUND_SWEEP") != "1":
        return False
    try:
        interval = int(interval_seconds)
    except (TypeError, ValueError):
        interval = 60
    interval = max(MIN_SWEEP_INTERVAL_SECONDS, interval)
    with _sweep_lock:
        if _sweep_thread is not None and _sweep_thread.is_alive():
            return False

        def _loop():
            import logging
            from .database import SessionLocal
            log = logging.getLogger("fpa.patrol_sweep")
            failures = 0
            while True:
                try:
                    db = SessionLocal()
                    try:
                        sync_patrol_slots(db, force=True,
                                          source="background")
                        db.commit()
                    finally:
                        db.close()
                    failures = 0
                    delay = interval
                except Exception:
                    failures += 1
                    delay = min(
                        interval * (2 ** min(failures, 4)),
                        MAX_SWEEP_BACKOFF_SECONDS)
                    log.exception(
                        "patrol background sweep failed "
                        "(consecutive=%d); retrying in %ds",
                        failures, delay)
                threading.Event().wait(delay)

        _sweep_thread = threading.Thread(target=_loop, daemon=True,
                                         name="patrol-sweep")
        _sweep_thread.start()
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
        "config_version": slot.config_version,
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
    patrol immediately (generation/alerts stay throttled). Bounded
    to the same date window as sync; also heals premature
    COMPLETED_NG slots whose inspection has no final verdict yet."""
    config = ensure_config(db)
    now = datetime.now(timezone.utc)
    stats = {"generated": 0, "due": 0, "missed": 0, "completed": 0,
             "cancelled": 0}
    insp = aliased(models.Inspection)
    slots = (db.query(pm.PatrolSchedule)
             .options(joinedload(pm.PatrolSchedule.machine),
                      joinedload(pm.PatrolSchedule.inspection))
             .outerjoin(insp,
                        insp.id == pm.PatrolSchedule.inspection_id)
             .filter(pm.PatrolSchedule.status.in_(
                 ("IN_PROGRESS", "MISSED", "COMPLETED_OK",
                  "COMPLETED_NG")),
                 pm.PatrolSchedule.inspection_id.isnot(None),
                 # Provably-final completions need no refresh and
                 # must not fill the cap ahead of heal cases.
                 or_(pm.PatrolSchedule.status != "COMPLETED_OK",
                     insp.status != "APPROVED"),
                 pm.PatrolSchedule.window_start
                 >= now - timedelta(days=SYNC_LOOKBACK_DAYS),
                 pm.PatrolSchedule.window_start
                 <= now + timedelta(days=SYNC_LOOKAHEAD_DAYS))
             .order_by(pm.PatrolSchedule.window_start,
                       pm.PatrolSchedule.id)
             .limit(SYNC_SLOT_LIMIT).all())
    for slot in slots:
        if (slot.inspection is not None
                and slot.inspection.submitted_at is not None):
            _transition(db, slot, now, config, stats)
    db.flush()


def _patrol_scope(config: pm.PatrolConfig, now: datetime):
    """The ONE scope every missed/due count uses: the active shift
    instance when a shift is active, otherwise the current IST
    calendar day. Board summary, my-due and the TV missed counts
    (total and per-machine) all derive from this, so they can never
    disagree (previously per-machine was all-time and my-due was
    unbounded when no shift was active)."""
    active = active_shift(config, now)
    if active is not None:
        return active[1], active[2], active
    day_start = datetime.combine(today_ist(now), time.min,
                                 tzinfo=PLANT_TZ)
    return (day_start.astimezone(timezone.utc),
            (day_start + timedelta(days=1)).astimezone(timezone.utc),
            None)


def board(db: Session, now_utc: datetime | None = None) -> dict:
    """Machine x window matrix for the active IST shift."""
    now = aware(now_utc) or datetime.now(timezone.utc)
    sync_patrol_slots(db, now_utc=now, source="board")
    _refresh_completions(db)
    db.commit()
    config = ensure_config(db)
    scope_start, scope_end, active = _patrol_scope(config, now)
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
    # Slot-list bound sized to the matrix itself (machines x
    # windows in the active shift) instead of a flat 1000 that
    # silently dropped cells at 200 machines / short intervals.
    # One extra row is fetched so any remaining overflow (stale
    # tiling slots, no-active-shift day scope) is reported via
    # the additive truncated/slots_total/slots_returned keys —
    # existing web/mobile consumers ignore unknown keys, and
    # summary counts below were already exact aggregates.
    slot_limit = SYNC_SLOT_LIMIT
    if active is not None:
        slot_limit = max(slot_limit, len(machines) * len(columns))
    slots = (db.query(pm.PatrolSchedule)
             .options(joinedload(pm.PatrolSchedule.machine),
                      joinedload(pm.PatrolSchedule.area))
             .filter(pm.PatrolSchedule.window_start >= scope_start,
                     pm.PatrolSchedule.window_start < scope_end)
             .order_by(pm.PatrolSchedule.window_start,
                       pm.PatrolSchedule.id)
             .limit(slot_limit + 1).all())
    truncated = len(slots) > slot_limit
    slots = slots[:slot_limit]
    for slot in slots:
        slots_by_machine.setdefault(slot.machine_id, []).append(slot)
    # Summary from an aggregate over the whole scope, not the
    # (capped) slot list, so missed/due counts stay exact and
    # consistent with TV/my-due even at short intervals.
    for status, count in (db.query(pm.PatrolSchedule.status,
                                   func.count())
                          .filter(
                              pm.PatrolSchedule.window_start
                              >= scope_start,
                              pm.PatrolSchedule.window_start
                              < scope_end)
                          .group_by(pm.PatrolSchedule.status).all()):
        summary[status] = int(count)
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
        "scope_start": utc_iso(scope_start),
        "scope_end": utc_iso(scope_end),
        "columns": columns, "machines": rows, "summary": summary,
        "truncated": truncated,
        "slots_total": sum(summary.values()),
        "slots_returned": len(slots),
        "due_count": summary["DUE"] + summary["IN_PROGRESS"],
        "missed_count": summary["MISSED"],
        "compliance_rate": compliance,
        "disclaimer": pm.DISCLAIMER,
        "generated_at": utc_iso(now),
    }


def my_due(db: Session, user, limit: int = MY_DUE_DEFAULT_LIMIT,
           now_utc: datetime | None = None) -> dict:
    """Inspector due/overdue/upcoming list, bounded.

    Scope is _patrol_scope (active shift, else current IST day) —
    never all history. Items are capped at `limit` (clamped to
    MY_DUE_MAX_LIMIT) while counts are computed over the full scope
    and `truncated` flags a capped list. Unstarted DUE/UPCOMING
    slots for machines no longer running/eligible are excluded even
    if the lazy sync was throttled; IN_PROGRESS (finish it) and
    MISSED (history) slots stay visible.
    """
    now = aware(now_utc) or datetime.now(timezone.utc)
    limit = max(1, min(int(limit or MY_DUE_DEFAULT_LIMIT),
                       MY_DUE_MAX_LIMIT))
    sync_patrol_slots(db, now_utc=now, source="my-due")
    _refresh_completions(db)
    db.commit()
    config = ensure_config(db)
    scope_start, scope_end, active = _patrol_scope(config, now)
    enabled_areas = {str(x) for x in (config.enabled_area_ids or [])}
    excluded = {str(x) for x in (config.excluded_machine_ids or [])}
    running = running_status_map(db)
    machines = {m.id: m for m in db.query(models.Machine).filter(
        models.Machine.deleted_at.is_(None)).all()}

    def visible(slot) -> bool:
        if slot.status in ("IN_PROGRESS", "MISSED"):
            return True
        machine = machines.get(slot.machine_id)
        return bool(
            machine is not None and machine.is_active
            and running.get(slot.machine_id) == "RUNNING"
            and str(slot.machine_id) not in excluded
            and (not enabled_areas
                 or str(machine.area_id) in enabled_areas))

    scoped = (db.query(pm.PatrolSchedule)
              .options(joinedload(pm.PatrolSchedule.machine),
                       joinedload(pm.PatrolSchedule.area))
              .filter(pm.PatrolSchedule.status.in_(
                  ("DUE", "IN_PROGRESS", "MISSED", "UPCOMING")),
                  pm.PatrolSchedule.window_start >= scope_start,
                  pm.PatrolSchedule.window_start < scope_end)
              .order_by(pm.PatrolSchedule.window_start,
                        pm.PatrolSchedule.machine_id,
                        pm.PatrolSchedule.id)
              .limit(MY_DUE_SCAN_LIMIT).all())
    visible_slots = [s for s in scoped if visible(s)]
    items = [slot_out(s, running.get(s.machine_id, "UNKNOWN"))
             for s in visible_slots[:limit]]
    return {
        "items": items,
        "due_count": sum(1 for s in visible_slots
                         if s.status in ("DUE", "IN_PROGRESS")),
        "missed_count": sum(1 for s in visible_slots
                            if s.status == "MISSED"),
        "upcoming_count": sum(1 for s in visible_slots
                              if s.status == "UPCOMING"),
        "total_count": len(visible_slots),
        "limit": limit,
        "truncated": len(visible_slots) > len(items),
        "scope_start": utc_iso(scope_start),
        "scope_end": utc_iso(scope_end),
        "active_shift": active[0]["name"] if active else None,
        "config": config_out(config),
        "disclaimer": pm.DISCLAIMER,
    }


def _missed_query(db: Session, now: datetime):
    config = ensure_config(db)
    scope_start, scope_end, _active = _patrol_scope(config, now)
    return (db.query(pm.PatrolSchedule)
            .filter_by(status="MISSED")
            .filter(pm.PatrolSchedule.window_start >= scope_start,
                    pm.PatrolSchedule.window_start < scope_end))


def patrol_missed_count(db: Session,
                        now_utc: datetime | None = None) -> int:
    """PII-free missed count for the TV wallboard, in _patrol_scope
    (active shift, else current IST day) — same scope as board,
    my-due and patrol_missed_by_machine."""
    try:
        sync_patrol_slots(db, now_utc=now_utc, source="tv")
        db.commit()
    except Exception:
        db.rollback()
    now = aware(now_utc) or datetime.now(timezone.utc)
    return _missed_query(db, now).count()


def patrol_missed_by_machine(db: Session,
                             now_utc: datetime | None = None) -> dict:
    """Per-machine missed counts in the same _patrol_scope as
    patrol_missed_count (previously all-time, so the TV total and
    per-machine badges disagreed)."""
    now = aware(now_utc) or datetime.now(timezone.utc)
    # Aggregate in SQL: one row per machine, never every missed
    # slot in scope loaded into Python on each TV refresh.
    rows = (_missed_query(db, now)
            .with_entities(pm.PatrolSchedule.machine_id, func.count())
            .group_by(pm.PatrolSchedule.machine_id).all())
    return {machine_id: int(count) for machine_id, count in rows}


def patrol_missed_snapshot(db: Session,
                           now_utc: datetime | None = None) -> tuple:
    """(total, by_machine) for the TV wallboard in one grouped query.

    shop_floor used to call patrol_missed_count (sync + COUNT) and
    patrol_missed_by_machine (grouped query) back to back on every
    15s poll; the total is exactly sum(by_machine) in the same
    scope. The lazy sync side effect of patrol_missed_count is
    preserved here."""
    try:
        sync_patrol_slots(db, now_utc=now_utc, source="tv")
        db.commit()
    except Exception:
        db.rollback()
    by_machine = patrol_missed_by_machine(db, now_utc=now_utc)
    return sum(by_machine.values()), by_machine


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
    # A newly-running machine gets its due slots immediately; a
    # machine leaving RUNNING has its unstarted slots auto-cancelled
    # by the same sync (never MISSED).
    stats = sync_patrol_slots(db, force=True, source="running-status")
    return {"machine_id": str(machine.id),
            "machine_code": machine.code, "status": row.status,
            "running_since": utc_iso(aware(row.running_since)),
            "cancelled_slots": stats.get("cancelled", 0),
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
        if revision is None or revision.part.deleted_at is not None \
                or not revision.part.is_active:
            # Same identity rule as inspection create / changeover:
            # a deleted or inactive part cannot start new work.
            deny(db, user, "START", slot.id,
                 "part_revision_not_found", 422, "VALIDATION_ERROR",
                 "Part revision not found or part inactive",
                 {"fields": {"part_revision_id": [
                     "not found or inactive"]}})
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
        if revision is None or revision.part.deleted_at is not None \
                or not revision.part.is_active:
            deny(db, user, "START", slot.id,
                 "patrol_context_required", 422,
                 "PATROL_CONTEXT_REQUIRED",
                 "Latest FPA part on this machine is deleted or "
                 "inactive; supply part_revision_id to start the "
                 "patrol",
                 {"fields": {"part_revision_id": ["required"]}})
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
