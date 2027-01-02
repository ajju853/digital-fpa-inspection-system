"""Shared helpers: DEMO/proposed default configuration (clearly marked,
never official factory limits), timezone handling, serializers."""
import threading
import uuid
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models
from ..schemas import utc_iso
from . import models as im

# Proposed defaults from the development prompt. These are starting points
# for Quality to configure — NOT official factory defect limits/standards.
DEMO_ALERT_CONFIG = dict(
    min_repeat_count=3, window_hours=8,
    severity_thresholds={"LOW": 3, "MEDIUM": 4, "HIGH": 6, "CRITICAL": 9},
    escalation_hours=4, surge_multiplier=2.0, surge_min_count=3,
    area_detection_enabled=True, responsible_role="QUALITY_ENGINEER",
    note="DEMO proposed thresholds — Quality must configure official values.")
DEMO_HEALTH_WEIGHTS = {"rejection_rate": 0.40, "repeat_defect_frequency": 0.30,
                       "ng_checkpoint_severity": 0.20, "unresolved_alerts": 0.10}
DEMO_HEALTH_BANDS = [
    {"min": 90, "max": 100, "category": "EXCELLENT"},
    {"min": 75, "max": 89.999, "category": "GOOD"},
    {"min": 60, "max": 74.999, "category": "NEEDS_ATTENTION"},
    {"min": 40, "max": 59.999, "category": "POOR"},
    {"min": 0, "max": 39.999, "category": "CRITICAL"},
]
# DEMO shift timings only — plant must confirm real shift timings per area.
DEMO_SHIFTS = [("Shift A (DEMO)", "06:00", "14:00"),
               ("Shift B (DEMO)", "14:00", "22:00"),
               ("Shift C (DEMO)", "22:00", "06:00")]

HEALTH_DISCLAIMER = ("Quality-health indicator based on available inspection "
                     "records. Proposed bands/weights, not official company "
                     "quality standards and not a certified predictive-"
                     "maintenance result.")


# Process-level memo for ensure_defaults, keyed by bind identity+URL.
# A bare boolean would go stale when the DB under the same engine is
# dropped/recreated (test isolation does exactly that per module) or
# a new area appears (its DEMO shifts must seed). So the memo stores
# a fingerprint and each call validates it with ONE aggregate query
# (config existence + area count + DEMO-shift count) instead of the
# ~12 existence queries the full path runs; any mismatch falls
# through to the full idempotent seeding below.
_defaults_lock = threading.RLock()
_defaults_memo: dict = {}


def _defaults_fingerprint(db: Session):
    """(alert_cfg?, health_cfg?, area_count, demo_shift_count) in one
    query. Demo shifts are counted by their DEMO names; a renamed /
    deleted demo shift drops the count and re-triggers seeding,
    exactly as the old per-request existence checks behaved."""
    demo_names = [name for name, _s, _e in DEMO_SHIFTS]
    row = db.execute(select(
        select(func.count()).select_from(im.QualityAlertConfig)
        .scalar_subquery(),
        select(func.count()).select_from(im.HealthScoreConfig)
        .scalar_subquery(),
        select(func.count()).select_from(models.ProductionArea)
        .scalar_subquery(),
        select(func.count()).select_from(im.ProductionShift)
        .where(im.ProductionShift.name.in_(demo_names))
        .scalar_subquery(),
    )).one()
    return tuple(int(v or 0) for v in row)


def _defaults_memo_key(db: Session):
    bind = db.bind
    return (id(bind), str(bind.url) if bind is not None else None)


def ensure_defaults(db: Session) -> None:
    """Idempotently create DEMO config v1 + DEMO shifts per area.

    Perf: called from active_*_config on every intelligence request.
    Once seeded in this process, later calls (any session) validate
    with a single aggregate query and skip the ~12 existence
    queries; a fresh/reset DB or a new area changes the fingerprint
    and re-seeds. First call for a bind always runs the full path."""
    if db.info.get("_intelligence_defaults_ensured"):
        return
    key = _defaults_memo_key(db)
    with _defaults_lock:
        memo = _defaults_memo.get(key)
        if memo is not None and _defaults_fingerprint(db) == memo:
            db.info["_intelligence_defaults_ensured"] = True
            return
        if not db.query(im.QualityAlertConfig).first():
            db.add(im.QualityAlertConfig(version=1, is_active=True,
                                         is_demo=True, **DEMO_ALERT_CONFIG))
        if not db.query(im.HealthScoreConfig).first():
            db.add(im.HealthScoreConfig(
                version=1, is_active=True, is_demo=True,
                weights=dict(DEMO_HEALTH_WEIGHTS),
                bands=list(DEMO_HEALTH_BANDS), min_inspections=5,
                note="DEMO proposed model — " + HEALTH_DISCLAIMER))
        # One query for existing (area, name) shift pairs instead of
        # one existence query per area x shift.
        existing_shifts = set(db.query(
            im.ProductionShift.area_id, im.ProductionShift.name).all())
        areas = db.query(models.ProductionArea).all()
        for area in areas:
            for name, start, end in DEMO_SHIFTS:
                if (area.id, name) not in existing_shifts:
                    db.add(im.ProductionShift(
                        area_id=area.id, name=name, start_time=start,
                        end_time=end, timezone="Asia/Kolkata",
                        is_demo=True))
        db.flush()
        # Record the post-seed fingerprint without another query:
        # both configs now exist and every area has its DEMO shifts
        # (pre-existing extra shifts with DEMO names only ever add
        # to the count, so recount cheaply via the one-query path
        # only when such extras could exist).
        fingerprint = _defaults_fingerprint(db)
        _defaults_memo[key] = fingerprint
        db.info["_intelligence_defaults_ensured"] = True


def active_alert_config(db: Session) -> im.QualityAlertConfig:
    ensure_defaults(db)
    cfg = (db.query(im.QualityAlertConfig).filter_by(is_active=True)
           .order_by(im.QualityAlertConfig.version.desc()).first())
    return cfg


def active_health_config(db: Session) -> im.HealthScoreConfig:
    ensure_defaults(db)
    return (db.query(im.HealthScoreConfig).filter_by(is_active=True)
            .order_by(im.HealthScoreConfig.version.desc()).first())


def aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; everything stored is UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def shift_period(shift: im.ProductionShift, on_date) -> tuple[datetime, datetime]:
    """UTC (start, end) for the shift instance starting on `on_date`
    (local date in the shift timezone). Overnight shifts end next day.
    zoneinfo handles DST transitions where applicable."""
    tz = ZoneInfo(shift.timezone)
    start_local = datetime.combine(on_date, parse_hhmm(shift.start_time), tzinfo=tz)
    end_local = datetime.combine(on_date, parse_hhmm(shift.end_time), tzinfo=tz)
    if end_local <= start_local:
        end_local += timedelta(days=1)
    return (start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc))


def latest_completed_shift_period(shift: im.ProductionShift,
                                  now: datetime) -> tuple[datetime, datetime]:
    """Most recent shift instance that has fully ended by `now`."""
    tz = ZoneInfo(shift.timezone)
    local_date = now.astimezone(tz).date()
    for delta in (0, -1, -2):
        start, end = shift_period(shift, local_date + timedelta(days=delta))
        if end <= now:
            return start, end
    start, end = shift_period(shift, local_date - timedelta(days=3))
    return start, end


# ---------------- serializers ----------------
def alert_out(a: im.RepeatDefectAlert) -> dict:
    return {
        "id": str(a.id), "pattern_id": str(a.pattern_id), "scope": a.scope,
        "machine_id": str(a.machine_id) if a.machine_id else None,
        "machine_code": a.machine.code if a.machine else None,
        "area_id": str(a.area_id), "area_code": a.area.code if a.area else None,
        "area_name": a.area.name if a.area else None,
        "checkpoint_id": str(a.checkpoint_id),
        "checkpoint_code": a.checkpoint.code if a.checkpoint else None,
        "trigger": a.trigger, "severity": a.severity, "status": a.status,
        "repeat_count": a.repeat_count, "threshold_count": a.threshold_count,
        "window_hours": a.window_hours,
        "window_start": utc_iso(aware(a.window_start)),
        "window_end": utc_iso(aware(a.window_end)),
        "config_version": a.config_version,
        "responsible_user_id": str(a.responsible_user_id) if a.responsible_user_id else None,
        "responsible_role": a.responsible_role,
        "escalation_deadline": utc_iso(aware(a.escalation_deadline)) if a.escalation_deadline else None,
        "escalated_at": utc_iso(aware(a.escalated_at)) if a.escalated_at else None,
        "acknowledged_by": str(a.acknowledged_by) if a.acknowledged_by else None,
        "acknowledged_at": utc_iso(aware(a.acknowledged_at)) if a.acknowledged_at else None,
        "resolution_remarks": a.resolution_remarks,
        "resolved_by": str(a.resolved_by) if a.resolved_by else None,
        "resolved_at": utc_iso(aware(a.resolved_at)) if a.resolved_at else None,
        "closed_at": utc_iso(aware(a.closed_at)) if a.closed_at else None,
        "evidence": a.evidence or {}, "version": a.version,
        "created_at": utc_iso(aware(a.created_at)),
        "updated_at": utc_iso(aware(a.updated_at)),
    }


_UNSET = object()


def health_out(s: im.MachineHealthScore, machine=_UNSET, area=_UNSET) -> dict:
    """Serialize a score row. Callers with the machine/area already
    loaded (ranking) may pass them to avoid per-row lazy loads;
    compute_all_health also populates the relationships, so the
    default path is query-free there too."""
    if machine is _UNSET:
        machine = s.machine
    if area is _UNSET:
        area = s.area
    return {
        "id": str(s.id), "machine_id": str(s.machine_id),
        "machine_code": machine.code if machine else None,
        "machine_name": machine.name if machine else None,
        "area_id": str(s.area_id), "area_code": area.code if area else None,
        "area_name": area.name if area else None,
        "period_type": s.period_type,
        "period_start": utc_iso(aware(s.period_start)),
        "period_end": utc_iso(aware(s.period_end)),
        "score": s.score, "category": s.category,
        "data_sufficiency": s.data_sufficiency,
        "inspection_count": s.inspection_count,
        "components": s.components or {}, "explanation": s.explanation or [],
        "config_version": s.config_version,
        "computed_at": utc_iso(aware(s.computed_at)),
        "disclaimer": HEALTH_DISCLAIMER,
    }


def shift_out(sh: im.ProductionShift) -> dict:
    return {"id": str(sh.id), "area_id": str(sh.area_id),
            "area_code": sh.area.code if sh.area else None,
            "area_name": sh.area.name if sh.area else None,
            "name": sh.name, "start_time": sh.start_time, "end_time": sh.end_time,
            "timezone": sh.timezone, "is_active": sh.is_active, "is_demo": sh.is_demo}


def handover_out(h: im.ShiftHandoverRecord, include_items: bool = False) -> dict:
    out = {
        "id": str(h.id), "shift_id": str(h.shift_id),
        "shift_name": h.shift.name if h.shift else None,
        "shift_is_demo": h.shift.is_demo if h.shift else None,
        "area_id": str(h.area_id), "area_code": h.area.code if h.area else None,
        "area_name": h.area.name if h.area else None,
        "period_start": utc_iso(aware(h.period_start)),
        "period_end": utc_iso(aware(h.period_end)),
        "status": h.status, "summary": h.summary or {},
        "generated_by": str(h.generated_by) if h.generated_by else None,
        "generation": h.generation,
        "generated_at": utc_iso(aware(h.generated_at)),
        "acknowledgements": [
            {"id": str(a.id), "user_id": str(a.user_id),
             "user_name": a.user.full_name if a.user else None,
             "ack_role": a.ack_role, "remarks": a.remarks,
             "acknowledged_at": utc_iso(aware(a.acknowledged_at))}
            for a in sorted(h.acknowledgements, key=lambda x: x.acknowledged_at)],
    }
    if include_items:
        out["items"] = [
            {"id": str(i.id), "item_type": i.item_type, "entity_type": i.entity_type,
             "entity_id": str(i.entity_id) if i.entity_id else None,
             "title": i.title, "details": i.details or {}, "status": i.status}
            for i in h.items]
    return out


# ---------------- is_demo preservation ----------------
# Saving a configuration whose values are unchanged (or still exactly the
# DEMO defaults) must keep is_demo=True: relabelling demo thresholds as
# official because someone pressed save would misrepresent them.
_ALERT_CORE_FIELDS = ("min_repeat_count", "window_hours", "severity_thresholds",
                      "escalation_hours", "surge_multiplier", "surge_min_count",
                      "area_detection_enabled", "responsible_role")


def alert_config_is_demo(values: dict, current: im.QualityAlertConfig) -> bool:
    if all(values.get(f) == getattr(current, f) for f in _ALERT_CORE_FIELDS):
        return bool(current.is_demo)
    return all(values.get(f) == DEMO_ALERT_CONFIG[f] for f in _ALERT_CORE_FIELDS)


def health_config_is_demo(values: dict, current: im.HealthScoreConfig) -> bool:
    def _norm_bands(bands):
        return [{**b, "min": float(b["min"]), "max": float(b["max"])}
                for b in (bands or [])]
    unchanged = (values.get("weights") == current.weights
                 and _norm_bands(values.get("bands")) == _norm_bands(current.bands)
                 and values.get("min_inspections") == current.min_inspections)
    if unchanged:
        return bool(current.is_demo)
    return (values.get("weights") == DEMO_HEALTH_WEIGHTS
            and _norm_bands(values.get("bands")) == _norm_bands(DEMO_HEALTH_BANDS)
            and values.get("min_inspections") == 5)


def shift_is_demo(name: str, start_time: str, end_time: str,
                  timezone_name: str) -> bool:
    return timezone_name == "Asia/Kolkata" and (name, start_time, end_time) in DEMO_SHIFTS
