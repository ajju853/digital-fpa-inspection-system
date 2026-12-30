"""Quality Intelligence API routes (prefix /api/v1/intelligence).

RBAC matrix QI No/Yes/Yes/View (Inspector/QE/QM/Admin): reads need the
feature :read permission (QE/QM/Admin); alert transitions, handover
generation/ack need :manage and configuration (thresholds, weights,
shift timings) needs intelligence:configure (QE/QM only — Admin is
view-only, Inspector has no QI hub access; the operational
repeat-defect warning is a separate permission). Ack validity (order,
different user) is enforced in the service.
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..database import get_db
from ..deps import ApiError, get_current_user, require_permission, user_permissions
from ..schemas import utc_iso
from ..services import audit
from . import models as im
from . import schemas as isch
from .analytics import intelligence_dashboard
from .common import (HEALTH_DISCLAIMER, active_alert_config,
                     active_health_config, alert_config_is_demo, alert_out,
                     ensure_defaults, handover_out, health_config_is_demo,
                     health_out, latest_completed_shift_period, shift_is_demo,
                     shift_out, shift_period)
from .defect_detection import (NG_CONDITION, _superseded_inspection_ids,
                               run_detection)
from .machine_health import compute_all_health, compute_machine_health
from .quality_alerts import escalate_overdue, transition_alert
from .shift_handover import (acknowledge_handover, generate_due_handovers,
                             generate_handover, handover_pdf)

router = APIRouter(tags=["quality-intelligence"])


def _alert_query(db):
    return (db.query(im.RepeatDefectAlert)
            .options(joinedload(im.RepeatDefectAlert.machine),
                     joinedload(im.RepeatDefectAlert.area),
                     joinedload(im.RepeatDefectAlert.checkpoint),
                     joinedload(im.RepeatDefectAlert.pattern)))


def _get_alert(db, alert_id):
    alert = _alert_query(db).filter(im.RepeatDefectAlert.id == alert_id).first()
    if not alert:
        raise ApiError(404, "NOT_FOUND", "Repeat-defect alert not found")
    return alert


def _handover_query(db):
    return (db.query(im.ShiftHandoverRecord)
            .options(joinedload(im.ShiftHandoverRecord.shift),
                     joinedload(im.ShiftHandoverRecord.area),
                     joinedload(im.ShiftHandoverRecord.items),
                     joinedload(im.ShiftHandoverRecord.acknowledgements)
                     .joinedload(im.HandoverAcknowledgement.user)))


def _get_handover(db, handover_id):
    record = _handover_query(db).filter(im.ShiftHandoverRecord.id == handover_id).first()
    if not record:
        raise ApiError(404, "NOT_FOUND", "Shift handover not found")
    return record


# ---------------- Dashboard / analytics ----------------
@router.get("/intelligence/dashboard", response_model=dict)
def dashboard(days: int = Query(7, ge=1, le=90),
              user: models.User = Depends(require_permission("quality_alerts:read")),
              db: Session = Depends(get_db)):
    ensure_defaults(db)
    return intelligence_dashboard(db, days=days)


@router.get("/intelligence/defect-history", response_model=list[dict])
def defect_history(machine_id: uuid.UUID | None = None,
                   checkpoint_code: str | None = None,
                   limit: int = Query(50, ge=1, le=200),
                   user: models.User = Depends(require_permission("quality_alerts:read")),
                   db: Session = Depends(get_db)):
    q = (db.query(models.Inspection, models.InspectionCheckpoint)
         .join(models.InspectionCheckpoint,
               models.InspectionCheckpoint.inspection_id == models.Inspection.id)
         .join(models.Checkpoint,
               models.Checkpoint.id == models.InspectionCheckpoint.checkpoint_id)
         .options(joinedload(models.Inspection.machine),
                  joinedload(models.Inspection.area))
         .filter(NG_CONDITION,
                 models.Inspection.submitted_at.isnot(None),
                 models.Inspection.status != "DRAFT",
                 models.Inspection.inspection_kind == "FPA",
                 # Same rule as every other QI query (analytics,
                 # detection, health, handover): an inspection superseded
                 # by a completed revision must not double-count its NGs.
                 ~models.Inspection.id.in_(_superseded_inspection_ids(db))))
    if machine_id:
        q = q.filter(models.Inspection.machine_id == machine_id)
    if checkpoint_code:
        q = q.filter(models.Checkpoint.code == checkpoint_code)
    rows = q.order_by(models.Inspection.submitted_at.desc()).limit(limit).all()
    codes = {c.id: c.code for c in db.query(models.Checkpoint).all()}
    return [{"inspection_id": str(insp.id),
             "inspection_number": insp.inspection_number, "status": insp.status,
             "machine_code": insp.machine.code if insp.machine else None,
             "area_code": insp.area.code if insp.area else None,
             "checkpoint_code": codes.get(result.checkpoint_id),
             "remark": result.remark,
             "submitted_at": utc_iso(insp.submitted_at)}
            for insp, result in rows]


# ---------------- Repeat-defect alerts ----------------
@router.get("/intelligence/alerts", response_model=list[dict])
def list_alerts(status: str | None = None, severity: str | None = None,
                machine_id: uuid.UUID | None = None, area_id: uuid.UUID | None = None,
                limit: int = Query(100, ge=1, le=500),
                user: models.User = Depends(require_permission("quality_alerts:read")),
                db: Session = Depends(get_db)):
    ensure_defaults(db)
    q = _alert_query(db)
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in im.ALERT_STATUSES]
        if invalid:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown status: {invalid}",
                           {"fields": {"status": ["unknown value"]}})
        q = q.filter(im.RepeatDefectAlert.status.in_(statuses))
    if severity:
        if severity not in im.SEVERITIES:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown severity: {severity}",
                           {"fields": {"severity": ["unknown value"]}})
        q = q.filter(im.RepeatDefectAlert.severity == severity)
    if machine_id:
        q = q.filter(im.RepeatDefectAlert.machine_id == machine_id)
    if area_id:
        q = q.filter(im.RepeatDefectAlert.area_id == area_id)
    rows = q.order_by(im.RepeatDefectAlert.created_at.desc()).limit(limit).all()
    return [alert_out(a) for a in rows]


@router.post("/intelligence/alerts/run-detection", response_model=dict)
def run_detection_route(user: models.User = Depends(require_permission("quality_alerts:manage")),
                        db: Session = Depends(get_db)):
    result = run_detection(db, actor=user)
    escalated = escalate_overdue(db)
    db.commit()
    return {"config_version": result["config_version"],
            "window_hours": result["window_hours"],
            "alerts_created": [alert_out(a) for a in result["alerts_created"]],
            "alerts_updated": [alert_out(a) for a in result["alerts_updated"]],
            "auto_escalated": len(escalated)}


@router.post("/intelligence/alerts/escalate-overdue", response_model=dict)
def escalate_overdue_route(user: models.User = Depends(require_permission("quality_alerts:manage")),
                           db: Session = Depends(get_db)):
    escalated = escalate_overdue(db)
    db.commit()
    return {"auto_escalated": [alert_out(a) for a in escalated]}


@router.get("/intelligence/alerts/{alert_id}", response_model=dict)
def get_alert(alert_id: uuid.UUID,
              user: models.User = Depends(require_permission("quality_alerts:read")),
              db: Session = Depends(get_db)):
    alert = _get_alert(db, alert_id)
    out = alert_out(alert)
    out["acknowledgements"] = [
        {"id": str(a.id), "user_id": str(a.user_id),
         "user_name": a.user.full_name if a.user else None,
         "action": a.action, "remarks": a.remarks,
         "created_at": utc_iso(a.created_at)}
        for a in sorted(alert.acknowledgements, key=lambda x: x.created_at)]
    return out


def _alert_action(action):
    def handler(alert_id: uuid.UUID, body: isch.AlertActionRequest,
                user: models.User = Depends(require_permission("quality_alerts:manage")),
                db: Session = Depends(get_db)):
        alert = _get_alert(db, alert_id)
        transition_alert(db, alert, action, user, remarks=body.remarks,
                         responsible_user_id=body.responsible_user_id)
        db.commit()
        return alert_out(_get_alert(db, alert_id))
    return handler


router.post("/intelligence/alerts/{alert_id}/acknowledge", response_model=dict)(
    _alert_action("ACKNOWLEDGE"))
router.post("/intelligence/alerts/{alert_id}/escalate", response_model=dict)(
    _alert_action("ESCALATE"))
router.post("/intelligence/alerts/{alert_id}/resolve", response_model=dict)(
    _alert_action("RESOLVE"))
router.post("/intelligence/alerts/{alert_id}/close", response_model=dict)(
    _alert_action("CLOSE"))
router.post("/intelligence/alerts/{alert_id}/assign", response_model=dict)(
    _alert_action("ASSIGN"))


@router.get("/intelligence/alert-config", response_model=dict)
def get_alert_config(user: models.User = Depends(require_permission("quality_alerts:read")),
                     db: Session = Depends(get_db)):
    cfg = active_alert_config(db)
    db.commit()
    return {"version": cfg.version, "is_demo": cfg.is_demo,
            "min_repeat_count": cfg.min_repeat_count, "window_hours": cfg.window_hours,
            "severity_thresholds": cfg.severity_thresholds,
            "escalation_hours": cfg.escalation_hours,
            "surge_multiplier": cfg.surge_multiplier,
            "surge_min_count": cfg.surge_min_count,
            "area_detection_enabled": cfg.area_detection_enabled,
            "responsible_role": cfg.responsible_role, "note": cfg.note,
            "disclaimer": "Configured thresholds — not official factory defect limits."}


@router.put("/intelligence/alert-config", response_model=dict)
def put_alert_config(body: isch.AlertConfigUpdate,
                     user: models.User = Depends(require_permission("intelligence:configure")),
                     db: Session = Depends(get_db)):
    current = active_alert_config(db)
    current.is_active = False
    values = body.model_dump()
    cfg = im.QualityAlertConfig(
        version=current.version + 1, is_active=True,
        is_demo=alert_config_is_demo(values, current),
        created_by=user.id, **values)
    db.add(cfg)
    audit(db, user, "ALERT_CONFIG_UPDATED", "quality_alert_config", None,
          after={"version": cfg.version, "min_repeat_count": cfg.min_repeat_count,
                 "window_hours": cfg.window_hours})
    db.commit()
    return get_alert_config(user=user, db=db)


# ---------------- Machine health ----------------
@router.get("/intelligence/machine-health", response_model=dict)
def machine_health_ranking(period_type: str = Query("WEEKLY", pattern="^(DAILY|WEEKLY|MONTHLY)$"),
                           area_id: uuid.UUID | None = None,
                           user: models.User = Depends(require_permission("machine_health:read")),
                           db: Session = Depends(get_db)):
    rows = compute_all_health(db, period_type, actor=user, area_id=area_id)
    db.commit()
    ranked = sorted(rows, key=lambda r: (r.score is None, -(r.score or 0)))
    return {"period_type": period_type, "disclaimer": HEALTH_DISCLAIMER,
            "ranking": [health_out(r) for r in ranked]}


@router.get("/intelligence/machine-health/areas/comparison", response_model=dict)
def area_comparison(period_type: str = Query("WEEKLY", pattern="^(DAILY|WEEKLY|MONTHLY)$"),
                    user: models.User = Depends(require_permission("machine_health:read")),
                    db: Session = Depends(get_db)):
    rows = compute_all_health(db, period_type, actor=user)
    db.commit()
    areas: dict[str, dict] = {}
    score_sums: dict[str, float] = {}
    for r in rows:
        key = r.area.code if r.area else str(r.area_id)
        bucket = areas.setdefault(key, {"area_code": key,
                                        "area_name": r.area.name if r.area else None,
                                        "machines": 0, "scored": 0, "insufficient_data": 0,
                                        "categories": {}})
        bucket["machines"] += 1
        bucket["categories"][r.category] = bucket["categories"].get(r.category, 0) + 1
        if r.score is None:
            bucket["insufficient_data"] += 1
        else:
            bucket["scored"] += 1
            score_sums[key] = score_sums.get(key, 0.0) + r.score
    for key, bucket in areas.items():
        bucket["average_score"] = (round(score_sums[key] / bucket["scored"], 2)
                                   if bucket["scored"] else None)
    return {"period_type": period_type, "disclaimer": HEALTH_DISCLAIMER,
            "areas": list(areas.values())}


@router.get("/intelligence/machine-health/{machine_id}", response_model=dict)
def machine_health_detail(machine_id: uuid.UUID,
                          period_type: str = Query("WEEKLY", pattern="^(DAILY|WEEKLY|MONTHLY)$"),
                          user: models.User = Depends(require_permission("machine_health:read")),
                          db: Session = Depends(get_db)):
    # Soft-deleted machines are 404 everywhere else (detail, QR label);
    # health must not keep computing/writing scores for them either.
    # Inactive-but-not-deleted machines keep readable health history.
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if not machine:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    row = compute_machine_health(db, machine, period_type, actor=user)
    db.commit()
    return health_out(row)


@router.get("/intelligence/machine-health/{machine_id}/history", response_model=list[dict])
def machine_health_history(machine_id: uuid.UUID,
                           limit: int = Query(50, ge=1, le=500),
                           user: models.User = Depends(require_permission("machine_health:read")),
                           db: Session = Depends(get_db)):
    # Unknown/soft-deleted machine is a 404 like the detail route, not
    # an empty history that looks like "machine exists, never scored".
    if not (db.query(models.Machine)
            .filter(models.Machine.id == machine_id,
                    models.Machine.deleted_at.is_(None)).first()):
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    rows = (db.query(im.MachineHealthScoreHistory)
            .filter_by(machine_id=machine_id)
            .order_by(im.MachineHealthScoreHistory.recorded_at.desc())
            .limit(limit).all())
    return [{"id": str(r.id), "period_type": r.period_type,
             "period_start": utc_iso(r.period_start),
             "score": r.score, "category": r.category,
             "components": r.components or {}, "config_version": r.config_version,
             "recorded_at": utc_iso(r.recorded_at)}
            for r in rows]


@router.get("/intelligence/health-config", response_model=dict)
def get_health_config(user: models.User = Depends(require_permission("machine_health:read")),
                      db: Session = Depends(get_db)):
    cfg = active_health_config(db)
    db.commit()
    return {"version": cfg.version, "is_demo": cfg.is_demo, "weights": cfg.weights,
            "bands": cfg.bands, "min_inspections": cfg.min_inspections,
            "note": cfg.note, "disclaimer": HEALTH_DISCLAIMER}


@router.put("/intelligence/health-config", response_model=dict)
def put_health_config(body: isch.HealthConfigUpdate,
                      user: models.User = Depends(require_permission("intelligence:configure")),
                      db: Session = Depends(get_db)):
    current = active_health_config(db)
    current.is_active = False
    values = body.model_dump()
    cfg = im.HealthScoreConfig(version=current.version + 1, is_active=True,
                               is_demo=health_config_is_demo(values, current),
                               created_by=user.id, **values)
    db.add(cfg)
    audit(db, user, "HEALTH_CONFIG_UPDATED", "health_score_configuration", None,
          after={"version": cfg.version, "weights": cfg.weights})
    db.commit()
    return get_health_config(user=user, db=db)


# ---------------- Shifts & handover ----------------
@router.get("/intelligence/shifts", response_model=list[dict])
def list_shifts(area_id: uuid.UUID | None = None,
                user: models.User = Depends(require_permission("shift_handover:read")),
                db: Session = Depends(get_db)):
    ensure_defaults(db)
    db.commit()
    q = (db.query(im.ProductionShift)
         .options(joinedload(im.ProductionShift.area))
         .filter(im.ProductionShift.is_active.is_(True)))
    if area_id:
        q = q.filter(im.ProductionShift.area_id == area_id)
    return [shift_out(s) for s in q.order_by(im.ProductionShift.area_id,
                                             im.ProductionShift.start_time).all()]


@router.post("/intelligence/shifts", response_model=dict, status_code=201)
def create_shift(body: isch.ShiftCreate, response: Response,
                 user: models.User = Depends(require_permission("intelligence:configure")),
                 db: Session = Depends(get_db)):
    if not db.query(models.ProductionArea).filter_by(id=body.area_id).first():
        raise ApiError(404, "NOT_FOUND", "Production area not found")
    if db.query(im.ProductionShift).filter_by(area_id=body.area_id, name=body.name).first():
        raise ApiError(409, "CONFLICT", "Shift with this name already exists for the area")
    shift = im.ProductionShift(
        is_demo=shift_is_demo(body.name, body.start_time, body.end_time,
                              body.timezone), **body.model_dump())
    db.add(shift)
    db.flush()
    audit(db, user, "PRODUCTION_SHIFT_CREATED", "production_shift", shift.id,
          after={"name": shift.name, "start_time": shift.start_time,
                 "end_time": shift.end_time})
    db.commit()
    response.headers["Location"] = f"/api/v1/intelligence/shifts/{shift.id}"
    db.refresh(shift)
    return shift_out(shift)


@router.patch("/intelligence/shifts/{shift_id}", response_model=dict)
def patch_shift(shift_id: uuid.UUID, body: isch.ShiftPatch,
                user: models.User = Depends(require_permission("intelligence:configure")),
                db: Session = Depends(get_db)):
    shift = (db.query(im.ProductionShift)
             .options(joinedload(im.ProductionShift.area))
             .filter(im.ProductionShift.id == shift_id).first())
    if not shift:
        raise ApiError(404, "NOT_FOUND", "Shift not found")
    # Same duplicate-name guard as create: without it the unique
    # constraint surfaces as a generic concurrent-write 409.
    if body.name and body.name != shift.name and db.query(
            im.ProductionShift).filter_by(area_id=shift.area_id,
                                          name=body.name).first():
        raise ApiError(409, "CONFLICT",
                       "Shift with this name already exists for the area")
    # Effective zero-length check (patching only one end onto the
    # other): start == end would silently become a 24-hour period.
    if (body.start_time or shift.start_time) == \
            (body.end_time or shift.end_time):
        raise ApiError(422, "VALIDATION_ERROR",
                       "Shift end_time must differ from start_time",
                       {"fields": {"end_time": ["equals start_time"]}})
    before = (shift.name, shift.start_time, shift.end_time, shift.timezone)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(shift, field, value)
    after = (shift.name, shift.start_time, shift.end_time, shift.timezone)
    if after != before:
        shift.is_demo = shift_is_demo(*after)
    # Unchanged values: is_demo stays exactly as it was.
    audit(db, user, "PRODUCTION_SHIFT_UPDATED", "production_shift", shift.id,
          after=body.model_dump(exclude_unset=True, mode="json"))
    db.commit()
    return shift_out(shift)


@router.get("/intelligence/handovers", response_model=list[dict])
def list_handovers(area_id: uuid.UUID | None = None, status: str | None = None,
                   limit: int = Query(50, ge=1, le=200),
                   user: models.User = Depends(require_permission("shift_handover:read")),
                   db: Session = Depends(get_db)):
    ensure_defaults(db)
    q = _handover_query(db)
    if area_id:
        q = q.filter(im.ShiftHandoverRecord.area_id == area_id)
    if status:
        if status not in ("GENERATED", "OUTGOING_REVIEWED",
                          "ACKNOWLEDGED", "COMPLETED"):
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown status: {status}",
                           {"fields": {"status": ["unknown value"]}})
        q = q.filter(im.ShiftHandoverRecord.status == status)
    rows = q.order_by(im.ShiftHandoverRecord.period_end.desc()).limit(limit).all()
    return [handover_out(h) for h in rows]


@router.post("/intelligence/handovers/generate", response_model=dict)
def generate_handover_route(body: isch.HandoverGenerateRequest,
                            user: models.User = Depends(require_permission("shift_handover:manage")),
                            db: Session = Depends(get_db)):
    shift = (db.query(im.ProductionShift)
             .options(joinedload(im.ProductionShift.area))
             .filter(im.ProductionShift.id == body.shift_id).first())
    if not shift:
        raise ApiError(404, "NOT_FOUND", "Shift not found")
    if body.shift_date:
        start, end = shift_period(shift, body.shift_date)
    else:
        start, end = latest_completed_shift_period(shift, datetime.now(timezone.utc))
    if end > datetime.now(timezone.utc):
        # A handover is the completed shift's snapshot: generating one
        # for an in-progress/future instance would freeze an empty or
        # partial summary, let it be acknowledged to COMPLETED, and
        # idempotent regeneration would then return that record
        # forever instead of the real end-of-shift summary.
        raise ApiError(422, "VALIDATION_ERROR",
                       "Shift instance has not completed yet; handovers "
                       "can only be generated for a completed shift",
                       {"fields": {"shift_date": ["shift_not_completed"]}})
    record, created = generate_handover(db, shift, start, end, actor=user,
                                        generation="MANUAL")
    db.commit()
    out = handover_out(_get_handover(db, record.id), include_items=True)
    out["created"] = created
    return out


@router.post("/intelligence/handovers/generate-due", response_model=dict)
def generate_due_route(user: models.User = Depends(require_permission("shift_handover:manage")),
                       db: Session = Depends(get_db)):
    ensure_defaults(db)
    results = generate_due_handovers(db, actor=user)
    db.commit()
    return {"generated": results}


@router.get("/intelligence/handovers/{handover_id}", response_model=dict)
def get_handover(handover_id: uuid.UUID,
                 user: models.User = Depends(require_permission("shift_handover:read")),
                 db: Session = Depends(get_db)):
    return handover_out(_get_handover(db, handover_id), include_items=True)


@router.post("/intelligence/handovers/{handover_id}/acknowledge", response_model=dict)
def acknowledge_route(handover_id: uuid.UUID, body: isch.HandoverAckRequest,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    if "shift_handover:manage" not in user_permissions(user):
        raise ApiError(403, "FORBIDDEN", "Missing permission: shift_handover:manage")
    record = _get_handover(db, handover_id)
    acknowledge_handover(db, record, user, body.ack_role, remarks=body.remarks)
    db.commit()
    return handover_out(_get_handover(db, handover_id), include_items=True)


@router.get("/intelligence/handovers/{handover_id}/pdf",
            responses={200: {"content": {"application/pdf": {
                "schema": {"type": "string", "format": "binary"}}}}})
def handover_pdf_route(handover_id: uuid.UUID,
                       user: models.User = Depends(require_permission("shift_handover:read")),
                       db: Session = Depends(get_db)):
    record = _get_handover(db, handover_id)
    audit(db, user, "SHIFT_HANDOVER_PDF_EXPORTED", "shift_handover_record", record.id)
    db.commit()
    return Response(content=handover_pdf(record), media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'attachment; filename="shift-handover-{record.id}.pdf"'})
