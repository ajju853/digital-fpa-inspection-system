"""Repeat-defect WARNING at inspection start (read-only).

Builds on the existing Quality Intelligence repeat-defect alerts
(intelligence/defect_detection.py + RepeatDefectAlert): this module does
NOT raise alerts, does NOT duplicate detection, and never mutates an
inspection. It answers, at the moment an inspector starts an FPA for a
machine (+ part): "which checkpoints were NG before, how often, when last,
by whom, with what remarks, and is that pattern resolved or under review?"

Invariants:
- WARNING ONLY. The response is explicitly `blocking: false`; no code path
  here marks a new checkpoint NG or blocks inspection creation/submit.
- Only submitted inspections count (submitted_at set, status != DRAFT),
  superseded-by-completed-revision inspections are excluded — the same
  counting rules as defect_detection (incl. legacy UNSET+NG results).
- Thresholds/window are QE-configurable (ApplicationSetting
  `repeat_defect_warning.config`); shipped defaults are proposed/DEMO
  values, never official factory limits.
- Photo metadata is returned only to users authorized for the source
  inspection (reviewer/dashboard/owner); everyone else gets a count.
"""
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session, joinedload

from . import models
from .deps import user_permissions
from .intelligence import models as im
from .intelligence.common import aware
from .intelligence.defect_detection import _superseded_inspection_ids
from .schemas import utc_iso
from .serializers import get_setting

SETTING_KEY = "repeat_defect_warning.config"

# Proposed defaults — Quality must configure official values. A warning is
# shown for any previous NG in scope; `min_repeat_count` only controls the
# "repeat" highlight, it never hides a single previous NG.
DEFAULT_CONFIG = {
    "window_hours": 168,          # 7 days look-back window
    "min_repeat_count": 2,        # >= this many NGs = flagged as repeat
    "lookback_inspections": 5,    # last-N inspections considered per scope
    "is_demo": True,
    "note": "DEMO proposed warning window/threshold — Quality must configure official values.",
}

MAX_WINDOW_HOURS = 24 * 90
MAX_LOOKBACK = 50


def warning_config(db: Session) -> dict:
    stored = get_setting(db, SETTING_KEY, None)
    cfg = dict(DEFAULT_CONFIG)
    if isinstance(stored, dict):
        for key in ("window_hours", "min_repeat_count", "lookback_inspections",
                    "is_demo", "note"):
            if key in stored and stored[key] is not None:
                cfg[key] = stored[key]
    cfg["window_hours"] = max(1, min(int(cfg["window_hours"]), MAX_WINDOW_HOURS))
    cfg["min_repeat_count"] = max(1, int(cfg["min_repeat_count"]))
    cfg["lookback_inspections"] = max(1, min(int(cfg["lookback_inspections"]), MAX_LOOKBACK))
    return cfg


def save_warning_config(db: Session, user, values: dict) -> dict:
    current = warning_config(db)
    merged = {**current, **{k: v for k, v in values.items() if v is not None}}
    # is_demo preservation (same rule as intelligence configs): saving the
    # unchanged DEMO values must not relabel them as official.
    core = ("window_hours", "min_repeat_count", "lookback_inspections")
    if all(merged[k] == current[k] for k in core):
        merged["is_demo"] = bool(current["is_demo"])
    elif all(merged[k] == DEFAULT_CONFIG[k] for k in core):
        merged["is_demo"] = True
    else:
        merged["is_demo"] = False
    row = db.query(models.ApplicationSetting).filter_by(key=SETTING_KEY).first()
    if row:
        row.value = merged
        row.updated_by = user.id
    else:
        db.add(models.ApplicationSetting(
            key=SETTING_KEY, value=merged, value_type="JSON",
            description="Repeat-defect warning window/threshold (QE-configurable)",
            updated_by=user.id))
    db.flush()
    return warning_config(db)


def _scope_inspections(db: Session, *, machine_id=None, part_id=None,
                       window_start: datetime, exclude_inspection_id=None,
                       limit: int):
    """Most recent submitted inspections in scope, newest first."""
    q = (db.query(models.Inspection)
         .options(joinedload(models.Inspection.machine),
                  joinedload(models.Inspection.inspector),
                  joinedload(models.Inspection.part_revision)
                  .joinedload(models.PartRevision.part),
                  joinedload(models.Inspection.checkpoint_results)
                  .joinedload(models.InspectionCheckpoint.checkpoint),
                  joinedload(models.Inspection.photos))
         .filter(models.Inspection.submitted_at.isnot(None),
                 models.Inspection.submitted_at >= window_start,
                 models.Inspection.status != "DRAFT",
                 models.Inspection.inspection_kind == "FPA",
                 ~models.Inspection.id.in_(_superseded_inspection_ids(db))))
    if machine_id:
        q = q.filter(models.Inspection.machine_id == machine_id)
    if part_id:
        q = q.join(models.PartRevision,
                   models.PartRevision.id == models.Inspection.part_revision_id) \
             .filter(models.PartRevision.part_id == part_id)
    if exclude_inspection_id:
        q = q.filter(models.Inspection.id != exclude_inspection_id)
    return (q.order_by(models.Inspection.submitted_at.desc(),
                       models.Inspection.id.desc()).limit(limit).all())


def _is_ng(result: models.InspectionCheckpoint) -> bool:
    if result.verdict == "NG":
        return True
    return result.verdict == "UNSET" and (result.result_value or "").strip().upper() == "NG"


def _alert_states(db: Session, machine_id) -> dict:
    """Latest repeat-defect alert per checkpoint for this machine.

    Reuses the intelligence alerts instead of inventing a parallel state:
    an OPEN/ACKNOWLEDGED/ESCALATED alert means unresolved; RESOLVED/CLOSED
    means Quality has dealt with the pattern.
    """
    if not machine_id:
        return {}
    rows = (db.query(im.RepeatDefectAlert)
            .filter(im.RepeatDefectAlert.machine_id == machine_id)
            .order_by(im.RepeatDefectAlert.created_at.desc()).all())
    states = {}
    for alert in rows:
        states.setdefault(alert.checkpoint_id, alert)  # newest first wins
    return states


def _resolution_state(alert, latest_inspection_status: str | None,
                      last_ng_at: datetime | None) -> str:
    if alert is not None and alert.status in im.OPEN_ALERT_STATUSES:
        return "UNRESOLVED"
    if latest_inspection_status == "UNDER_REVIEW":
        return "UNDER_REVIEW"
    if alert is not None and alert.status in ("RESOLVED", "CLOSED"):
        resolved_at = aware(alert.resolved_at or alert.closed_at)
        if resolved_at and last_ng_at and aware(last_ng_at) <= resolved_at:
            return "RESOLVED"
        if resolved_at and not last_ng_at:
            return "RESOLVED"
        return "RECORDED"  # NG recurred after the alert was resolved
    if latest_inspection_status in ("APPROVED", "CLOSED"):
        return "RESOLVED"
    return "RECORDED"


def _can_see_photos(user, inspection: models.Inspection) -> bool:
    perms = user_permissions(user)
    return ("inspections:review" in perms or "review_queue:read" in perms
            or inspection.inspector_id == user.id)


def _summarize_scope(db: Session, user, inspections: list, cfg: dict,
                     alert_states: dict) -> dict:
    """Aggregate NG history for one scope over its last-N inspections."""
    considered = len(inspections)
    by_checkpoint: dict[uuid.UUID, dict] = {}
    # Per-checkpoint verdict sequence, newest inspection first, for the
    # consecutive-NG streak.
    sequences: dict[uuid.UUID, list[bool]] = defaultdict(list)
    last_inspections = []
    for insp in inspections:
        ng_codes = []
        results = {r.checkpoint_id: r for r in insp.checkpoint_results}
        for result in insp.checkpoint_results:
            sequences[result.checkpoint_id].append(_is_ng(result))
            if not _is_ng(result):
                continue
            code = result.checkpoint.code if result.checkpoint else None
            ng_codes.append(code)
            entry = by_checkpoint.setdefault(result.checkpoint_id, {
                "checkpoint_id": result.checkpoint_id,
                "checkpoint_code": code,
                "label": (result.snapshot or {}).get("label"),
                "occurrences": [],  # newest first (inspections are newest first)
            })
            photos = [p for p in insp.photos
                      if p.checkpoint_id == result.checkpoint_id
                      and p.upload_status == "READY"]
            entry["occurrences"].append({
                "inspection_id": str(insp.id),
                "inspection_number": insp.inspection_number,
                "inspection_status": insp.status,
                "machine_id": str(insp.machine_id),
                "machine_code": insp.machine.code if insp.machine else None,
                "part_number": (insp.part_revision.part.part_number
                                if insp.part_revision and insp.part_revision.part else None),
                "submitted_at": utc_iso(aware(insp.submitted_at)),
                "inspector_id": str(insp.inspector_id),
                "inspector_name": insp.inspector.full_name if insp.inspector else None,
                "remark": result.remark,
                "result_value": result.result_value,
                "photo_count": len(photos),
                # Photo identity only when authorized for that inspection;
                # never leak object keys.
                "photos": ([{"id": str(p.id), "caption": p.caption,
                             "content_type": p.content_type} for p in photos]
                           if _can_see_photos(user, insp) else []),
                "photos_redacted": not _can_see_photos(user, insp) and bool(photos),
            })
        last_inspections.append({
            "inspection_id": str(insp.id),
            "inspection_number": insp.inspection_number,
            "status": insp.status,
            "machine_id": str(insp.machine_id),
            "machine_code": insp.machine.code if insp.machine else None,
            "part_number": (insp.part_revision.part.part_number
                            if insp.part_revision and insp.part_revision.part else None),
            "inspector_name": insp.inspector.full_name if insp.inspector else None,
            "submitted_at": utc_iso(aware(insp.submitted_at)),
            "ng_checkpoint_codes": sorted(c for c in ng_codes if c),
        })

    checkpoints = []
    for checkpoint_id, entry in by_checkpoint.items():
        occurrences = entry["occurrences"]
        latest = occurrences[0]
        streak = 0
        for was_ng in sequences.get(checkpoint_id, []):
            if was_ng:
                streak += 1
            else:
                break
        alert = alert_states.get(checkpoint_id)
        last_ng_at = None
        if latest["submitted_at"]:
            last_ng_at = datetime.fromisoformat(
                latest["submitted_at"].replace("Z", "+00:00"))
        checkpoints.append({
            "checkpoint_id": str(checkpoint_id),
            "checkpoint_code": entry["checkpoint_code"],
            "label": entry["label"],
            "ng_count": len(occurrences),
            "is_repeat": len(occurrences) >= cfg["min_repeat_count"],
            "consecutive_ng": streak,
            "frequency": (round(len(occurrences) / considered, 4)
                          if considered else 0),
            "last_ng_at": latest["submitted_at"],
            "last_inspector_name": latest["inspector_name"],
            "last_remark": latest["remark"],
            "latest_inspection_status": latest["inspection_status"],
            "alert_status": alert.status if alert else None,
            "alert_id": str(alert.id) if alert else None,
            "resolution_state": _resolution_state(
                alert, latest["inspection_status"], last_ng_at),
            "occurrences": occurrences,
        })
    checkpoints.sort(key=lambda c: (-c["ng_count"], c["checkpoint_code"] or ""))
    return {
        "inspections_considered": considered,
        "has_previous_ng": bool(checkpoints),
        "repeat_checkpoint_count": sum(1 for c in checkpoints if c["is_repeat"]),
        "checkpoints": checkpoints,
        "last_inspections": last_inspections,
    }


def repeat_defect_warning(db: Session, user, *, machine: models.Machine,
                          part: models.Part | None = None,
                          exclude_inspection_id=None,
                          window_hours: int | None = None,
                          lookback: int | None = None,
                          now: datetime | None = None) -> dict:
    """Warning payload for starting an inspection on `machine` (+ `part`).

    Three separately-labelled scopes so machine-level history is never
    confused with part-level history:
    - machine_history: this machine, any part (same machine+checkpoint)
    - machine_part_history: this machine + this part (same machine+part)
    - part_history: this part on any machine
    Part scopes are null when no part is selected yet.
    """
    cfg = warning_config(db)
    effective_window = (max(1, min(int(window_hours), MAX_WINDOW_HOURS))
                        if window_hours else cfg["window_hours"])
    effective_lookback = (max(1, min(int(lookback), MAX_LOOKBACK))
                          if lookback else cfg["lookback_inspections"])
    now = aware(now) or datetime.now(timezone.utc)
    window_start = now - timedelta(hours=effective_window)
    alert_states = _alert_states(db, machine.id)

    machine_inspections = _scope_inspections(
        db, machine_id=machine.id, window_start=window_start,
        exclude_inspection_id=exclude_inspection_id, limit=effective_lookback)
    result = {
        "machine_id": str(machine.id),
        "machine_code": machine.code,
        "machine_name": machine.name,
        "area_id": str(machine.area_id),
        "part_id": str(part.id) if part else None,
        "part_number": part.part_number if part else None,
        # Warning only — starting/submitting is never blocked by this
        # payload and no checkpoint is pre-marked NG.
        "warning_only": True,
        "blocking": False,
        "window_hours": effective_window,
        "window_start": utc_iso(window_start),
        "window_end": utc_iso(now),
        "min_repeat_count": cfg["min_repeat_count"],
        "lookback_inspections": effective_lookback,
        "config_is_demo": bool(cfg["is_demo"]),
        "config_note": cfg.get("note"),
        "machine_history": _summarize_scope(db, user, machine_inspections,
                                            cfg, alert_states),
        "machine_part_history": None,
        "part_history": None,
    }
    if part is not None:
        machine_part = _scope_inspections(
            db, machine_id=machine.id, part_id=part.id,
            window_start=window_start,
            exclude_inspection_id=exclude_inspection_id,
            limit=effective_lookback)
        result["machine_part_history"] = _summarize_scope(
            db, user, machine_part, cfg, alert_states)
        part_any_machine = _scope_inspections(
            db, part_id=part.id, window_start=window_start,
            exclude_inspection_id=exclude_inspection_id,
            limit=effective_lookback)
        # Part-level alerts are machine-scoped in intelligence; do not
        # attribute another machine's alert state to the part scope.
        result["part_history"] = _summarize_scope(
            db, user, part_any_machine, cfg, {})
    result["has_warning"] = bool(
        result["machine_history"]["has_previous_ng"]
        or (result["machine_part_history"] or {}).get("has_previous_ng")
        or (result["part_history"] or {}).get("has_previous_ng"))
    return result
