"""Mold Life & Shot-Count PM service (Module 5).

Rules enforced here (single backend point):
- total_shots NULL = UNINITIALIZED/No Data, never 0. Shot logs always
  increment shots_since_pm; total_shots increments only after a
  QM/Admin initializes the lifetime baseline.
- Shot logging is atomic + idempotent: the log row (UNIQUE
  client_event_id) and a conditional counter UPDATE land in one
  transaction; a replayed client_event_id returns the original log
  with duplicate=True and never double-counts.
- PM verification (4-eyes, in router) resets shots_since_pm=0 ONLY;
  total_shots is never reset.
- Threshold alerts at 80% (WARN), 95% (PLAN PM), 100% (PM OVERDUE)
  of pm_interval_shots, deduped per mold+threshold+PM cycle via the
  notification dedupe_key (cycle = shots_since_pm bucket epoch is
  approximated by the PM record count, so a new cycle re-alerts).
- PLC webhook HMAC: hex HMAC-SHA256 over the canonical string
  "<mold_id>:<client_event_id>:<delta_shots>:<shift_date>:<shift_code>"
  with env MOLD_PLC_HMAC_KEY (separate from JWT). Fail closed when
  the key is unset.
"""
import hashlib
import hmac
import os
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import case, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models
from .deps import ApiError
from .mold_models import (Mold, MoldMachineAssignment, MoldPmRecord,
                          MoldShotLog)
from .schemas import utc_iso
from .services import audit, notify_role

ALERT_THRESHOLDS = ((100, "PM_OVERDUE", "PM OVERDUE"),
                    (95, "PLAN_PM", "PLAN PM"),
                    (80, "WARN", "WARN"))


def pct(part, whole):
    if part is None or not whole:
        return None
    return round(100.0 * part / whole, 1)


def mounted_assignment(db: Session, mold_id):
    return (db.query(MoldMachineAssignment)
            .filter(MoldMachineAssignment.mold_id == mold_id,
                    MoldMachineAssignment.unmounted_at.is_(None))
            .order_by(MoldMachineAssignment.mounted_at.desc()).first())


def mold_out(db: Session, mold: Mold) -> dict:
    assignment = mounted_assignment(db, mold.id)
    machine = (db.query(models.Machine)
               .filter_by(id=assignment.machine_id).first()
               if assignment else None)
    part = (db.query(models.Part).filter_by(id=mold.part_id).first()
            if mold.part_id else None)
    return {
        "id": str(mold.id), "mold_code": mold.mold_code,
        "name": mold.name,
        "part_id": str(mold.part_id) if mold.part_id else None,
        "part_number": part.part_number if part else None,
        "cavity_count": mold.cavity_count,
        "pm_interval_shots": mold.pm_interval_shots,
        "rated_life_shots": mold.rated_life_shots,
        "total_shots": mold.total_shots,
        "total_shots_state": ("UNINITIALIZED" if mold.total_shots is None
                              else "INITIALIZED"),
        "shots_since_pm": mold.shots_since_pm,
        "pm_percent": pct(mold.shots_since_pm, mold.pm_interval_shots),
        "life_percent": pct(mold.total_shots, mold.rated_life_shots),
        "pm_lock_mode": mold.pm_lock_mode, "status": mold.status,
        "is_demo": bool(mold.is_demo), "notes": mold.notes,
        "mounted_machine_id": str(machine.id) if machine else None,
        "mounted_machine_code": machine.code if machine else None,
        "version": mold.version,
        "created_at": utc_iso(mold.created_at),
        "updated_at": utc_iso(mold.updated_at),
    }


def shot_log_out(log: MoldShotLog, mold: Mold, duplicate=False) -> dict:
    return {
        "id": str(log.id), "mold_id": str(log.mold_id),
        "mold_code": mold.mold_code,
        "machine_id": str(log.machine_id) if log.machine_id else None,
        "shift_date": log.shift_date.isoformat() if log.shift_date else None,
        "shift_code": log.shift_code, "delta_shots": log.delta_shots,
        "parts_produced": log.delta_shots * mold.cavity_count,
        "source": log.source, "client_event_id": log.client_event_id,
        "observation_tag": log.observation_tag,
        "photo_storage_key": log.photo_storage_key,
        "logged_by": str(log.logged_by) if log.logged_by else None,
        "duplicate": duplicate, "created_at": utc_iso(log.created_at),
    }


def pm_record_out(rec: MoldPmRecord) -> dict:
    return {
        "id": str(rec.id), "mold_id": str(rec.mold_id),
        "pm_type": rec.pm_type, "shots_at_pm": rec.shots_at_pm,
        "checklist": rec.checklist_json,
        "report_storage_key": rec.report_storage_key,
        "notes": rec.notes,
        "performed_by": str(rec.performed_by) if rec.performed_by else None,
        "verified_by": str(rec.verified_by) if rec.verified_by else None,
        "completed_at": utc_iso(rec.completed_at),
        "verified_at": utc_iso(rec.verified_at),
        "status": "VERIFIED" if rec.verified_by else "PENDING_VERIFICATION",
        "created_at": utc_iso(rec.created_at),
    }


def plc_canonical(mold_id, client_event_id, delta_shots, shift_date,
                  shift_code) -> str:
    return (f"{mold_id}:{client_event_id}:{delta_shots}:"
            f"{shift_date}:{shift_code}")


def verify_plc_signature(mold_id, client_event_id, delta_shots, shift_date,
                         shift_code, signature, key=None) -> bool:
    """Fail closed: no env key configured => webhook source refused."""
    secret = key if key is not None else os.environ.get("MOLD_PLC_HMAC_KEY")
    if not secret or not signature:
        return False
    expected = hmac.new(
        secret.encode(),
        plc_canonical(mold_id, client_event_id, delta_shots, shift_date,
                      shift_code).encode(),
        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature).strip().lower())


def _pm_cycle(db: Session, mold_id) -> int:
    return (db.query(MoldPmRecord)
            .filter(MoldPmRecord.mold_id == mold_id,
                    MoldPmRecord.verified_by.isnot(None)).count())


def maybe_alert(db: Session, mold: Mold) -> str | None:
    """Deduped threshold alert to QE/QM. Returns alert code or None."""
    if mold.pm_interval_shots is None or mold.shots_since_pm is None:
        return None
    percent = 100.0 * mold.shots_since_pm / mold.pm_interval_shots
    for threshold, code, label in ALERT_THRESHOLDS:
        if percent >= threshold:
            cycle = _pm_cycle(db, mold.id)
            for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
                notify_role(
                    db, role, f"MOLD_PM_{code}",
                    f"Mold {mold.mold_code}: {label} "
                    f"({percent:.0f}% of PM interval)",
                    f"{mold.shots_since_pm:,} of "
                    f"{mold.pm_interval_shots:,} shots since PM "
                    f"(en-IN). Plan/perform mold PM.",
                    entity_type="mold", entity_id=mold.id,
                    dedupe_prefix=f"mold-pm:{mold.id}:c{cycle}:{code}")
            return code
    return None


def log_shots(db: Session, mold: Mold, *, machine_id, shift_date: date,
              shift_code: str, delta_shots: int, source: str,
              client_event_id: str, observation_tag=None,
              photo_storage_key=None, actor=None) -> tuple[MoldShotLog, bool]:
    """Atomic idempotent increment. Returns (log, duplicate)."""
    existing = (db.query(MoldShotLog)
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        if existing.mold_id != mold.id:
            raise ApiError(409, "CONFLICT",
                           "client_event_id already used for another mold")
        return existing, True
    if mold.status == "RETIRED":
        raise ApiError(409, "CONFLICT",
                       f"Mold {mold.mold_code} is RETIRED; shots refused")
    log = MoldShotLog(
        mold_id=mold.id, machine_id=machine_id, shift_date=shift_date,
        shift_code=shift_code, delta_shots=delta_shots, source=source,
        client_event_id=client_event_id, observation_tag=observation_tag,
        photo_storage_key=photo_storage_key,
        logged_by=actor.id if actor else None)
    try:
        with db.begin_nested():
            db.add(log)
            db.flush()  # UNIQUE client_event_id arbitrates races
            # Conditional atomic increment (no read-modify-write race).
            # total_shots stays NULL while UNINITIALIZED — never fake 0.
            db.execute(
                update(Mold).where(Mold.id == mold.id).values(
                    shots_since_pm=case(
                        (Mold.shots_since_pm.is_(None), delta_shots),
                        else_=Mold.shots_since_pm + delta_shots),
                    total_shots=case(
                        (Mold.total_shots.is_(None), None),
                        else_=Mold.total_shots + delta_shots),
                    version=Mold.version + 1,
                    updated_at=datetime.now(timezone.utc)))
    except IntegrityError:
        db.rollback()
        existing = (db.query(MoldShotLog)
                    .filter_by(client_event_id=client_event_id).first())
        if existing is not None and existing.mold_id == mold.id:
            return existing, True
        raise ApiError(409, "CONFLICT",
                       "client_event_id already used for another mold")
    db.refresh(mold)
    # Status follows the counter (IN_PM/RETIRED are human states).
    if mold.status in ("ACTIVE", "PM_DUE") and mold.pm_interval_shots \
            and mold.shots_since_pm is not None:
        mold.status = ("PM_DUE" if mold.shots_since_pm
                       >= mold.pm_interval_shots else "ACTIVE")
    audit(db, actor, "MOLD_SHOTS_LOGGED", "mold", mold.id, after={
        "mold_code": mold.mold_code, "delta_shots": delta_shots,
        "parts_produced": delta_shots * mold.cavity_count,
        "source": source, "client_event_id": client_event_id,
        "shots_since_pm": mold.shots_since_pm,
        "total_shots": mold.total_shots})
    alert = maybe_alert(db, mold)
    try:
        from .ai.outbox_worker import enqueue_ai_event
        enqueue_ai_event(db, "MOLD_SHOTS_LOGGED", "mold_pm", mold.id)
    except Exception:
        pass
    db.commit()
    db.refresh(log)
    db.refresh(mold)
    log._alert = alert  # transient, for the response envelope
    return log, False


def overdue_blocked_molds(db: Session, machine_id):
    """Mounted molds whose BLOCK lock + overdue PM block release."""
    return (db.query(Mold)
            .join(MoldMachineAssignment,
                  MoldMachineAssignment.mold_id == Mold.id)
            .filter(MoldMachineAssignment.machine_id == machine_id,
                    MoldMachineAssignment.unmounted_at.is_(None),
                    Mold.pm_lock_mode == "BLOCK",
                    Mold.pm_interval_shots.isnot(None),
                    Mold.shots_since_pm.isnot(None),
                    Mold.shots_since_pm >= Mold.pm_interval_shots,
                    Mold.status != "RETIRED")
            .all())


def unlogged_mld_machines(db: Session, area_id, period_start, period_end):
    """Active MLD- machines in the area with a mounted mold but no shot
    log inside the handover period (shift-handover reminder). Guarded:
    missing mold tables (standalone/partial schema) => no reminder."""
    try:
        with db.begin_nested():
            machines = (db.query(models.Machine)
                        .filter(models.Machine.area_id == area_id,
                                models.Machine.is_active.is_(True),
                                models.Machine.deleted_at.is_(None),
                                models.Machine.code.like("MLD-%"))
                        .all())
            out = []
            for machine in machines:
                assignment = (db.query(MoldMachineAssignment)
                              .filter_by(machine_id=machine.id,
                                         unmounted_at=None).first())
                if assignment is None:
                    continue
                logged = (db.query(MoldShotLog)
                          .filter(MoldShotLog.machine_id == machine.id,
                                  MoldShotLog.created_at >= period_start,
                                  MoldShotLog.created_at < period_end)
                          .first())
                if logged is None:
                    mold = db.query(Mold).filter_by(
                        id=assignment.mold_id).first()
                    out.append({"machine_id": machine.id,
                                "machine_code": machine.code,
                                "mold_id": assignment.mold_id,
                                "mold_code": mold.mold_code if mold else None})
            return out
    except Exception:
        return []
