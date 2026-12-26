"""Dashboard analytics for Quality Intelligence — every figure derived
from real DB records (cross-checked against SQL in tests)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from . import models as im
from ..schemas import utc_iso
from .common import aware
from .defect_detection import NG_CONDITION, _superseded_inspection_ids


def intelligence_dashboard(db: Session, days: int = 7) -> dict:
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    open_alerts = (db.query(im.RepeatDefectAlert)
                   .filter(im.RepeatDefectAlert.status.in_(im.OPEN_ALERT_STATUSES)).all())
    by_severity = {}
    for a in open_alerts:
        by_severity[a.severity] = by_severity.get(a.severity, 0) + 1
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
                           models.Inspection.status != "DRAFT",
                           ~models.Inspection.id.in_(_superseded_inspection_ids(db)))
                   .group_by(models.Checkpoint.code)
                   .order_by(func.count(func.distinct(models.Inspection.id)).desc())
                   .limit(10).all())
    trends = []
    for d in range(days - 1, -1, -1):
        day_start = (now - timedelta(days=d)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        ng = (db.query(func.count(func.distinct(models.Inspection.id)))
              .join(models.InspectionCheckpoint,
                    models.InspectionCheckpoint.inspection_id == models.Inspection.id)
              .filter(NG_CONDITION,
                      models.Inspection.submitted_at.isnot(None),
                      models.Inspection.submitted_at >= day_start,
                      models.Inspection.submitted_at < day_end,
                      models.Inspection.status != "DRAFT",
                      ~models.Inspection.id.in_(_superseded_inspection_ids(db)))
              .scalar() or 0)
        alerts_raised = (db.query(func.count(im.RepeatDefectAlert.id))
                         .filter(im.RepeatDefectAlert.created_at >= day_start,
                                 im.RepeatDefectAlert.created_at < day_end).scalar() or 0)
        trends.append({"date": day_start.date().isoformat(),
                       "inspections_with_ng": int(ng),
                       "alerts_raised": int(alerts_raised)})
    unresolved_patterns = (db.query(im.DefectPattern)
                           .filter_by(status="ACTIVE")
                           .order_by(im.DefectPattern.last_seen_at.desc()).limit(20).all())
    return {
        "active_alerts": len(open_alerts),
        "alerts_by_severity": by_severity,
        "escalated_alerts": sum(1 for a in open_alerts if a.status == "ESCALATED"),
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
