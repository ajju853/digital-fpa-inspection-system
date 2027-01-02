"""Dashboard analytics for Quality Intelligence — every figure derived
from real DB records (cross-checked against SQL in tests)."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from . import models as im
from ..schemas import utc_iso
from .common import aware
from .defect_detection import NG_CONDITION, _superseded_inspection_ids

# Plant calendar timezone, same rule as the main dashboard
# (routers_platform): trend buckets are IST calendar days, instants
# stay UTC. Bucketing by UTC day mislabelled every inspection
# submitted 18:30-24:00 UTC (00:00-05:30 IST next day).
IST = ZoneInfo("Asia/Kolkata")


def _ist_day_expr(db: Session, column):
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        return func.date(func.timezone("Asia/Kolkata", column))
    # SQLite stores naive UTC; IST is UTC+05:30 year-round.
    return func.date(column, "+5 hours", "+30 minutes")


def intelligence_dashboard(db: Session, days: int = 7) -> dict:
    now = datetime.now(timezone.utc)
    # Window = last `days` IST calendar days including today (IST),
    # matching the trend buckets below and the main dashboard.
    today_ist = now.astimezone(IST).date()
    first_day = today_ist - timedelta(days=days - 1)
    since = datetime.combine(first_day, time.min, tzinfo=IST).astimezone(
        timezone.utc)
    window_end = since + timedelta(days=days)
    # SQL GROUP BY instead of loading every open alert ORM row just
    # to count severities (unbounded as alerts accumulate).
    by_severity = {}
    active_alerts = 0
    escalated_alerts = 0
    for severity, status, n in (
            db.query(im.RepeatDefectAlert.severity,
                     im.RepeatDefectAlert.status,
                     func.count(im.RepeatDefectAlert.id))
            .filter(im.RepeatDefectAlert.status.in_(im.OPEN_ALERT_STATUSES))
            .group_by(im.RepeatDefectAlert.severity,
                      im.RepeatDefectAlert.status).all()):
        n = int(n)
        by_severity[severity] = by_severity.get(severity, 0) + n
        active_alerts += n
        if status == "ESCALATED":
            escalated_alerts += n
    machine_repeats = (db.query(models.Machine.code,
                                func.count(im.RepeatDefectAlert.id).label("n"),
                                func.sum(im.RepeatDefectAlert.repeat_count).label("ng"))
                       .join(im.RepeatDefectAlert,
                             im.RepeatDefectAlert.machine_id == models.Machine.id)
                       .filter(im.RepeatDefectAlert.status.in_(im.OPEN_ALERT_STATUSES))
                       .group_by(models.Machine.code)
                       .order_by(func.count(im.RepeatDefectAlert.id).desc()).all())
    frequent_ng = (db.query(models.Checkpoint.code,
                            func.count(func.distinct(models.Inspection.id)).label("n"))
                   .join(models.InspectionCheckpoint,
                         models.InspectionCheckpoint.checkpoint_id == models.Checkpoint.id)
                   .join(models.Inspection,
                         models.InspectionCheckpoint.inspection_id == models.Inspection.id)
                   .filter(NG_CONDITION,
                           models.Inspection.submitted_at.isnot(None),
                           models.Inspection.submitted_at >= since,
                           models.Inspection.submitted_at < window_end,
                           models.Inspection.status != "DRAFT",
                           models.Inspection.inspection_kind == "FPA",
                           ~models.Inspection.id.in_(_superseded_inspection_ids(db)))
                   .group_by(models.Checkpoint.code)
                   .order_by(func.count(func.distinct(models.Inspection.id)).desc())
                   .limit(10).all())
    # One grouped query per series for the whole window. The old
    # per-day loop issued 2 queries/day (plus a superseded-ids
    # subquery each) — 180+ queries at days=90 — and bucketed by UTC
    # day while the UI renders the bucket as an IST date.
    ng_day = _ist_day_expr(db, models.Inspection.submitted_at)
    ng_by_day = {str(k): v for k, v in (
        db.query(ng_day, func.count(func.distinct(models.Inspection.id)))
        .join(models.InspectionCheckpoint,
              models.InspectionCheckpoint.inspection_id == models.Inspection.id)
        .filter(NG_CONDITION,
                models.Inspection.submitted_at.isnot(None),
                models.Inspection.submitted_at >= since,
                models.Inspection.submitted_at < window_end,
                models.Inspection.status != "DRAFT",
                models.Inspection.inspection_kind == "FPA",
                ~models.Inspection.id.in_(_superseded_inspection_ids(db)))
        .group_by(ng_day).all())}
    alert_day = _ist_day_expr(db, im.RepeatDefectAlert.created_at)
    alerts_by_day = {str(k): v for k, v in (
        db.query(alert_day, func.count(im.RepeatDefectAlert.id))
        .filter(im.RepeatDefectAlert.created_at >= since,
                im.RepeatDefectAlert.created_at < window_end)
        .group_by(alert_day).all())}
    trends = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        key = day.isoformat()
        trends.append({"date": key,
                       "inspections_with_ng": int(ng_by_day.get(key, 0)),
                       "alerts_raised": int(alerts_by_day.get(key, 0))})
    unresolved_patterns = (db.query(im.DefectPattern)
                           .filter_by(status="ACTIVE")
                           .order_by(im.DefectPattern.last_seen_at.desc()).limit(20).all())
    return {
        "active_alerts": active_alerts,
        "alerts_by_severity": by_severity,
        "escalated_alerts": escalated_alerts,
        "machine_wise_repeated_defects": [
            {"machine_code": r.code, "open_alerts": int(r.n),
             "repeat_ng_count": int(r.ng or 0)} for r in machine_repeats],
        "most_frequent_ng_checkpoints": [
            {"checkpoint_code": r.code, "ng_count": int(r.n)} for r in frequent_ng],
        "unresolved_patterns": [
            {"id": str(p.id), "scope": p.scope,
             "machine_code": p.machine.code if p.machine else None,
             "area_code": p.area.code if p.area else None,
             "area_name": p.area.name if p.area else None,
             "checkpoint_code": p.checkpoint.code if p.checkpoint else None,
             "total_ng_count": p.total_ng_count,
             "last_seen_at": utc_iso(p.last_seen_at)}
            for p in unresolved_patterns],
        "historical_trends": trends,
        "window_days": days,
    }
