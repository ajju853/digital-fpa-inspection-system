"""Phase 1 — rule-based repeat-defect detection engine.

Counts NG checkpoint verdicts on *submitted* inspections only. Duplicate
submissions cannot inflate counts: (inspection, checkpoint) is unique in
the schema, counting is by DISTINCT inspection, idempotent submit replays
never create new rows, and inspections superseded by a completed revision
are excluded so one logical inspection counts once.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from .. import models
from ..schemas import utc_iso
from ..services import audit, notify_role
from . import models as im
from .common import active_alert_config, aware

SEVERITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}

# NG predicate: verdict is authoritative (set by the status engine on
# submit). Rows whose verdict was never persisted (verdict=UNSET, e.g.
# legacy/demo-seeded records) still count when the recorded result is
# explicitly NG — an NG result must never be invisible to detection.
NG_CONDITION = or_(
    models.InspectionCheckpoint.verdict == "NG",
    and_(models.InspectionCheckpoint.verdict == "UNSET",
         func.upper(models.InspectionCheckpoint.result_value) == "NG"))


def _superseded_inspection_ids(db: Session):
    return (db.query(models.InspectionRevision.inspection_id)
            .filter(models.InspectionRevision.superseding_inspection_id.isnot(None),
                    models.InspectionRevision.status == "COMPLETED"))


def ng_counts(db: Session, window_start: datetime, window_end: datetime,
              machine_id: uuid.UUID | None = None):
    """NG counts grouped by (machine, area, checkpoint) in [start, end)."""
    q = (db.query(models.Inspection.machine_id, models.Inspection.area_id,
                  models.InspectionCheckpoint.checkpoint_id,
                  func.count(func.distinct(models.Inspection.id)).label("ng_count"),
                  func.min(models.Inspection.submitted_at).label("first_at"),
                  func.max(models.Inspection.submitted_at).label("last_at"))
         .join(models.InspectionCheckpoint,
               models.InspectionCheckpoint.inspection_id == models.Inspection.id)
         .filter(NG_CONDITION,
                 models.Inspection.submitted_at.isnot(None),
                 models.Inspection.submitted_at >= window_start,
                 models.Inspection.submitted_at < window_end,
                 models.Inspection.status != "DRAFT",
                 models.Inspection.inspection_kind == "FPA",
                 ~models.Inspection.id.in_(_superseded_inspection_ids(db))))
    if machine_id:
        q = q.filter(models.Inspection.machine_id == machine_id)
    return q.group_by(models.Inspection.machine_id, models.Inspection.area_id,
                      models.InspectionCheckpoint.checkpoint_id).all()


def severity_for_count(cfg: im.QualityAlertConfig, count: int) -> str:
    severity = "LOW"
    for sev, threshold in sorted((cfg.severity_thresholds or {}).items(),
                                 key=lambda kv: kv[1]):
        if count >= int(threshold):
            severity = sev
    return severity


def _pattern_key(scope: str, machine_id, area_id, checkpoint_id) -> str:
    owner = machine_id if scope == "MACHINE" else area_id
    return f"{scope}:{owner}:{checkpoint_id}"


def _get_or_create_pattern(db, scope, machine_id, area_id, checkpoint_id,
                           first_at, last_at, total_count):
    key = _pattern_key(scope, machine_id, area_id, checkpoint_id)
    pattern = db.query(im.DefectPattern).filter_by(pattern_key=key).first()
    if not pattern:
        pattern = im.DefectPattern(
            pattern_key=key, scope=scope, machine_id=machine_id, area_id=area_id,
            checkpoint_id=checkpoint_id, status="ACTIVE",
            total_ng_count=total_count, first_seen_at=aware(first_at),
            last_seen_at=aware(last_at))
        db.add(pattern)
        db.flush()
    else:
        pattern.status = "ACTIVE"
        pattern.total_ng_count = max(pattern.total_ng_count, total_count)
        if first_at and (not pattern.first_seen_at or aware(first_at) < aware(pattern.first_seen_at)):
            pattern.first_seen_at = aware(first_at)
        if last_at and (not pattern.last_seen_at or aware(last_at) > aware(pattern.last_seen_at)):
            pattern.last_seen_at = aware(last_at)
    return pattern


def _raise_or_update_alert(db, *, pattern, scope, machine_id, area_id, checkpoint_id,
                           trigger, count, cfg, window_start, window_end,
                           evidence, actor=None):
    """Create an alert, or update the existing unresolved one (dedupe).
    Returns (alert, created)."""
    existing = (db.query(im.RepeatDefectAlert)
                .filter_by(open_pattern_key=pattern.pattern_key).first())
    severity = severity_for_count(cfg, count)
    if trigger == "SURGE" and SEVERITY_RANK[severity] < SEVERITY_RANK["HIGH"]:
        severity = "HIGH"
    if existing:
        changed = False
        if count > existing.repeat_count:
            existing.repeat_count = count
            existing.window_start, existing.window_end = window_start, window_end
            changed = True
        severity_escalated = (
            SEVERITY_RANK[severity]
            > SEVERITY_RANK[existing.severity])
        if severity_escalated:
            existing.severity = severity
            changed = True
        existing.evidence = {**(existing.evidence or {}), **evidence}
        if changed:
            existing.version += 1
            audit(db, actor, "REPEAT_DEFECT_ALERT_UPDATED", "repeat_defect_alert",
                  existing.id, after={"repeat_count": existing.repeat_count,
                                     "severity": existing.severity})
        if severity_escalated:
            # A severity rise on an existing alert previously
            # notified nobody. Dedupe prefix carries the new
            # severity (not the role), so a dual-role QM+responsible
            # user still gets exactly one notification per rise.
            machine = (db.get(models.Machine, machine_id)
                       if machine_id else None)
            checkpoint = db.get(models.Checkpoint, checkpoint_id)
            where = machine.code if machine else "production area"
            for role in {cfg.responsible_role, "QUALITY_MANAGER"}:
                notify_role(
                    db, role, "REPEAT_DEFECT_SEVERITY_ESCALATED",
                    f"Repeat defect escalated to {severity}: "
                    f"{where} "
                    f"{checkpoint.code if checkpoint else ''} "
                    f"NG x{existing.repeat_count}",
                    f"Severity rose to {severity} "
                    f"({existing.repeat_count} NG within "
                    f"{cfg.window_hours}h, {scope.lower()} scope).",
                    entity_type="repeat_defect_alert",
                    entity_id=existing.id,
                    dedupe_prefix=(
                        f"repeat-defect-severity:{existing.id}:"
                        f"{severity}"))
        return existing, False

    alert = im.RepeatDefectAlert(
        pattern_id=pattern.id, open_pattern_key=pattern.pattern_key, scope=scope,
        machine_id=machine_id, area_id=area_id, checkpoint_id=checkpoint_id,
        trigger=trigger, severity=severity, status="OPEN",
        repeat_count=count, threshold_count=cfg.min_repeat_count,
        window_hours=cfg.window_hours, window_start=window_start,
        window_end=window_end, config_version=cfg.version,
        responsible_role=cfg.responsible_role,
        escalation_deadline=window_end + timedelta(hours=cfg.escalation_hours),
        evidence=evidence)
    db.add(alert)
    db.flush()
    audit(db, actor, "REPEAT_DEFECT_ALERT_RAISED", "repeat_defect_alert", alert.id,
          after={"scope": scope, "severity": severity, "repeat_count": count,
                 "trigger": trigger, "config_version": cfg.version})
    machine = db.get(models.Machine, machine_id) if machine_id else None
    checkpoint = db.get(models.Checkpoint, checkpoint_id)
    where = machine.code if machine else "production area"
    title = f"Repeat defect: {where} {checkpoint.code if checkpoint else ''} NG x{count}"
    body = (f"Checkpoint {checkpoint.code if checkpoint else ''} was NG {count} times "
            f"within {cfg.window_hours}h ({scope.lower()} scope, severity {severity}). "
            f"Thresholds are configured values, not official factory limits.")
    for role in {cfg.responsible_role, "QUALITY_MANAGER"}:
        notify_role(db, role, "REPEAT_DEFECT_ALERT", title, body,
                    entity_type="repeat_defect_alert", entity_id=alert.id,
                    dedupe_prefix=f"repeat-defect:{alert.id}")
    return alert, True


def run_detection(db: Session, now: datetime | None = None,
                  machine_id: uuid.UUID | None = None, actor=None) -> dict:
    """Evaluate machine-wise and area-wise patterns over the configured
    rolling window ending at `now`; also detect sudden increases versus
    the previous window. Idempotent: re-running creates no duplicates."""
    now = aware(now) or datetime.now(timezone.utc)
    cfg = active_alert_config(db)
    window_start = now - timedelta(hours=cfg.window_hours)
    prev_start = window_start - timedelta(hours=cfg.window_hours)
    created, updated = [], []

    current = ng_counts(db, window_start, now + timedelta(seconds=1), machine_id)
    previous = {(r.machine_id, r.checkpoint_id): r.ng_count
                for r in ng_counts(db, prev_start, window_start, machine_id)}

    # Machine-wise patterns.
    for row in current:
        count = int(row.ng_count)
        prev_count = int(previous.get((row.machine_id, row.checkpoint_id), 0))
        surge = (count >= cfg.surge_min_count and prev_count >= 1
                 and count >= cfg.surge_multiplier * prev_count)
        if count < cfg.min_repeat_count and not surge:
            continue
        pattern = _get_or_create_pattern(db, "MACHINE", row.machine_id, row.area_id,
                                         row.checkpoint_id, row.first_at, row.last_at, count)
        alert, was_created = _raise_or_update_alert(
            db, pattern=pattern, scope="MACHINE", machine_id=row.machine_id,
            area_id=row.area_id, checkpoint_id=row.checkpoint_id,
            trigger="SURGE" if surge and count < cfg.min_repeat_count else "REPEAT_COUNT",
            count=count, cfg=cfg, window_start=window_start, window_end=now,
            evidence={"previous_window_ng_count": prev_count, "surge": surge,
                      "first_ng_at": utc_iso(row.first_at),
                      "last_ng_at": utc_iso(row.last_at)}, actor=actor)
        (created if was_created else updated).append(alert)

    # Area-wise patterns (same checkpoint NG across machines in one area).
    if cfg.area_detection_enabled and not machine_id:
        area_rows = (db.query(models.Inspection.area_id,
                              models.InspectionCheckpoint.checkpoint_id,
                              func.count(func.distinct(models.Inspection.id)).label("ng_count"),
                              func.count(func.distinct(models.Inspection.machine_id)).label("machines"),
                              func.min(models.Inspection.submitted_at).label("first_at"),
                              func.max(models.Inspection.submitted_at).label("last_at"))
                     .join(models.InspectionCheckpoint,
                           models.InspectionCheckpoint.inspection_id == models.Inspection.id)
                     .filter(NG_CONDITION,
                             models.Inspection.submitted_at.isnot(None),
                             models.Inspection.submitted_at >= window_start,
                             models.Inspection.submitted_at < now + timedelta(seconds=1),
                             models.Inspection.status != "DRAFT",
                             models.Inspection.inspection_kind == "FPA",
                             ~models.Inspection.id.in_(_superseded_inspection_ids(db)))
                     .group_by(models.Inspection.area_id,
                               models.InspectionCheckpoint.checkpoint_id).all())
        for row in area_rows:
            count = int(row.ng_count)
            # Area pattern only when spread across >=2 machines; a single
            # machine is already covered by the machine-wise alert.
            if count < cfg.min_repeat_count or int(row.machines) < 2:
                continue
            pattern = _get_or_create_pattern(db, "AREA", None, row.area_id,
                                             row.checkpoint_id, row.first_at, row.last_at, count)
            alert, was_created = _raise_or_update_alert(
                db, pattern=pattern, scope="AREA", machine_id=None, area_id=row.area_id,
                checkpoint_id=row.checkpoint_id, trigger="REPEAT_COUNT", count=count,
                cfg=cfg, window_start=window_start, window_end=now,
                evidence={"machines_affected": int(row.machines)}, actor=actor)
            (created if was_created else updated).append(alert)

    db.flush()
    return {"config_version": cfg.version, "window_hours": cfg.window_hours,
            "window_start": window_start, "window_end": now,
            "alerts_created": created, "alerts_updated": updated}
