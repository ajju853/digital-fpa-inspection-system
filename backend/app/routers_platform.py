import os
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from . import models, reports, schemas
from .config import get_settings
from .database import get_db
from .deps import ApiError, get_current_user, require_permission, user_permissions
from .routers_master import storage_path
from .serializers import (area_out, get_setting, grade_out, machine_out,
                          part_out, template_version_out)
from .services import audit, normalize_barcode, notify, utcnow

router = APIRouter(tags=["platform"])
settings = get_settings()


# ---------------- Notifications ----------------
@router.get("/notifications", response_model=schemas.CursorPageOut)
def list_notifications(limit: int = Query(25, ge=1, le=100), unread_only: bool = False,
                       user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    query = db.query(models.Notification).filter_by(user_id=user.id)
    if unread_only:
        query = query.filter(models.Notification.is_read.is_(False))
    rows = query.order_by(models.Notification.created_at.desc()).limit(limit).all()
    return {"data": [{"id": n.id, "type": n.type, "title": n.title, "body": n.body,
                      "entity_type": n.entity_type, "entity_id": n.entity_id,
                      "is_read": n.is_read, "created_at": n.created_at} for n in rows],
            "next_cursor": None, "has_more": False}


@router.get("/notifications/unread-count", response_model=schemas.UnreadCountOut)
def unread_count(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    count = (db.query(func.count(models.Notification.id))
             .filter_by(user_id=user.id, is_read=False).scalar() or 0)
    return {"unread_count": count}


@router.post("/notifications/{notification_id}/read", response_model=schemas.MessageOut)
def mark_read(notification_id: uuid.UUID,
              user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.query(models.Notification).filter_by(id=notification_id, user_id=user.id).first()
    if not n:
        raise ApiError(404, "NOT_FOUND", "Notification not found")
    n.is_read = True
    n.read_at = utcnow()
    db.commit()
    return {"message": "Marked read"}


@router.post("/notifications/read-all", response_model=schemas.MessageOut)
def mark_all_read(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(models.Notification).filter_by(user_id=user.id, is_read=False).update(
        {"is_read": True, "read_at": utcnow()})
    db.commit()
    return {"message": "All notifications marked read"}


@router.post("/devices/push-token", response_model=schemas.MessageOut)
def register_push_token(body: schemas.PushTokenRequest,
                        user: models.User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    row = db.query(models.PushDevice).filter_by(user_id=user.id, device_id=body.device_id).first()
    if row:
        row.push_token = body.push_token
        row.platform = body.platform
    else:
        db.add(models.PushDevice(user_id=user.id, device_id=body.device_id,
                                 push_token=body.push_token, platform=body.platform))
    db.commit()
    return {"message": "Push token registered (sandbox dispatch; no paid service)"}


# ---------------- Dashboard ----------------
@router.get("/dashboard/summary", response_model=schemas.DashboardSummaryOut)
def dashboard_summary(date_from: datetime | None = None, date_to: datetime | None = None,
                      user: models.User = Depends(require_permission("dashboard:read")),
                      db: Session = Depends(get_db)):
    query = db.query(models.Inspection)
    if date_from:
        query = query.filter(models.Inspection.created_at >= date_from)
    if date_to:
        query = query.filter(models.Inspection.created_at <= date_to)
    total = query.count()
    by_status = {s: 0 for s in models.INSPECTION_STATUSES}
    for status, count in (query.with_entities(models.Inspection.status,
                                              func.count(models.Inspection.id))
                          .group_by(models.Inspection.status).all()):
        by_status[status] = count
    decided = by_status["APPROVED"] + by_status["REJECTED"]
    approval_rate = round(by_status["APPROVED"] / decided, 4) if decided else None

    ok = (db.query(func.count(models.InspectionCheckpoint.id))
          .filter(models.InspectionCheckpoint.verdict == "PASS").scalar() or 0)
    ng = (db.query(func.count(models.InspectionCheckpoint.id))
          .filter(models.InspectionCheckpoint.verdict == "NG").scalar() or 0)

    by_area = []
    for area in db.query(models.ProductionArea).order_by(models.ProductionArea.sort_order).all():
        rows = dict(db.query(models.Inspection.status, func.count(models.Inspection.id))
                    .filter(models.Inspection.area_id == area.id)
                    .group_by(models.Inspection.status).all())
        by_area.append({"area_id": str(area.id), "code": area.code, "name": area.name,
                        "total": sum(rows.values()), "by_status": rows})

    by_machine = []
    machine_rows = (db.query(models.Machine.code, models.Inspection.status,
                             func.count(models.Inspection.id))
                    .join(models.Inspection, models.Inspection.machine_id == models.Machine.id)
                    .group_by(models.Machine.code, models.Inspection.status).all())
    machine_map: dict[str, dict] = {}
    for code, status, count in machine_rows:
        entry = machine_map.setdefault(code, {"machine_code": code, "total": 0, "by_status": {}})
        entry["total"] += count
        entry["by_status"][status] = count
    by_machine = sorted(machine_map.values(), key=lambda x: -x["total"])[:41]

    by_inspector = []
    insp_rows = (db.query(models.User.full_name, models.Inspection.status,
                          func.count(models.Inspection.id))
                 .join(models.Inspection, models.Inspection.inspector_id == models.User.id)
                 .group_by(models.User.full_name, models.Inspection.status).all())
    insp_map: dict[str, dict] = {}
    for name, status, count in insp_rows:
        entry = insp_map.setdefault(name, {"inspector": name, "total": 0, "by_status": {}})
        entry["total"] += count
        entry["by_status"][status] = count
    by_inspector = sorted(insp_map.values(), key=lambda x: -x["total"])

    trend = []
    since = utcnow() - timedelta(days=30)
    day_rows = (db.query(func.date(models.Inspection.created_at), models.Inspection.status,
                         func.count(models.Inspection.id))
                .filter(models.Inspection.created_at >= since)
                .group_by(func.date(models.Inspection.created_at), models.Inspection.status)
                .all())
    trend_map: dict[str, dict] = {}
    for day, status, count in day_rows:
        entry = trend_map.setdefault(str(day), {"date": str(day), "total": 0, "by_status": {}})
        entry["total"] += count
        entry["by_status"][status] = count
    trend = [trend_map[k] for k in sorted(trend_map)]

    recent_rows = (db.query(models.Inspection)
                   .options(joinedload(models.Inspection.machine),
                            joinedload(models.Inspection.inspector))
                   .order_by(models.Inspection.created_at.desc()).limit(10).all())
    recent = [{"id": str(r.id), "inspection_number": r.inspection_number,
               "status": r.status,
               "machine_code": r.machine.code if r.machine else None,
               "inspector": r.inspector.full_name if r.inspector else None,
               "created_at": r.created_at.isoformat()} for r in recent_rows]

    return {"total": total, "by_status": by_status, "approval_rate": approval_rate,
            "ok_vs_ng": {"OK": ok, "NG": ng}, "by_area": by_area,
            "by_machine": by_machine, "by_inspector": by_inspector,
            "trend": trend, "recent": recent}


@router.get("/dashboard/ng-pareto", response_model=list[dict])
def ng_pareto(user: models.User = Depends(require_permission("dashboard:read")),
              db: Session = Depends(get_db)):
    rows = (db.query(models.Checkpoint.code, func.count(models.InspectionCheckpoint.id))
            .join(models.InspectionCheckpoint,
                  models.InspectionCheckpoint.checkpoint_id == models.Checkpoint.id)
            .filter(models.InspectionCheckpoint.verdict == "NG")
            .group_by(models.Checkpoint.code)
            .order_by(func.count(models.InspectionCheckpoint.id).desc()).all())
    total_ng = sum(c for _, c in rows) or 1
    cumulative = 0
    out = []
    for code, count in rows:
        cumulative += count
        out.append({"checkpoint_code": code, "ng_count": count,
                    "share": round(count / total_ng, 4),
                    "cumulative_share": round(cumulative / total_ng, 4)})
    return out


@router.get("/dashboard/aging", response_model=list[dict])
def aging(user: models.User = Depends(require_permission("dashboard:read")),
          db: Session = Depends(get_db)):
    now = utcnow()
    rows = (db.query(models.Inspection)
            .options(joinedload(models.Inspection.machine))
            .filter(models.Inspection.status.in_(("REJECTED", "UNDER_REVIEW", "PENDING")))
            .order_by(models.Inspection.submitted_at.asc()).limit(100).all())
    out = []
    for r in rows:
        submitted = r.submitted_at
        if submitted and submitted.tzinfo is None:
            submitted = submitted.replace(tzinfo=timezone.utc)
        age_hours = round((now - submitted).total_seconds() / 3600, 1) if submitted else None
        out.append({"id": str(r.id), "inspection_number": r.inspection_number,
                    "status": r.status,
                    "machine_code": r.machine.code if r.machine else None,
                    "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
                    "age_hours": age_hours})
    return out


# ---------------- Reports ----------------
@router.get("/reports/catalog", response_model=list[dict])
def report_catalog(user: models.User = Depends(require_permission("reports:read"))):
    return reports.REPORT_CATALOG


def _report_inspections(db: Session, code: str, params: dict, user: models.User):
    query = (db.query(models.Inspection)
             .options(joinedload(models.Inspection.machine),
                      joinedload(models.Inspection.area),
                      joinedload(models.Inspection.part_revision)
                      .joinedload(models.PartRevision.part),
                      joinedload(models.Inspection.inspector),
                      joinedload(models.Inspection.surface_grade),
                      joinedload(models.Inspection.barcodes),
                      joinedload(models.Inspection.checkpoint_results)
                      .joinedload(models.InspectionCheckpoint.checkpoint),
                      joinedload(models.Inspection.photos)))
    if code == "R1":
        insp_id = params.get("inspection_id")
        if not insp_id:
            raise ApiError(422, "VALIDATION_ERROR", "R1 requires inspection_id",
                           {"fields": {"inspection_id": ["required"]}})
        query = query.filter(models.Inspection.id == uuid.UUID(str(insp_id)))
    elif code == "R2" and params.get("machine_id"):
        query = query.filter(models.Inspection.machine_id == uuid.UUID(str(params["machine_id"])))
    elif code == "R3" and params.get("area_id"):
        query = query.filter(models.Inspection.area_id == uuid.UUID(str(params["area_id"])))
    elif code == "R4" and params.get("part_number"):
        query = (query.join(models.PartRevision)
                 .join(models.Part)
                 .filter(models.Part.part_number == params["part_number"]))
    elif code == "R5":
        if not params.get("barcode"):
            raise ApiError(422, "VALIDATION_ERROR", "R5 requires barcode",
                           {"fields": {"barcode": ["required"]}})
        query = (query.join(models.InspectionBarcode)
                 .filter(models.InspectionBarcode.normalized_value ==
                         normalize_barcode(str(params["barcode"]))))
    elif code == "R6":
        inspector_id = params.get("inspector_id") or str(user.id)
        if "reports:generate" not in user_permissions(user) and str(inspector_id) != str(user.id):
            raise ApiError(403, "FORBIDDEN", "Inspectors can only export their own activity")
        query = query.filter(models.Inspection.inspector_id == uuid.UUID(str(inspector_id)))
    elif code == "R8":
        query = query.filter(models.Inspection.status == "REJECTED")
    elif code == "R10" and params.get("month"):
        year, month = str(params["month"]).split("-")[:2]
        start = datetime(int(year), int(month), 1, tzinfo=timezone.utc)
        end = (datetime(int(year) + (int(month) == 12), int(month) % 12 + 1, 1,
                        tzinfo=timezone.utc))
        query = query.filter(models.Inspection.created_at >= start,
                             models.Inspection.created_at < end)
    for key, op in (("date_from", ">="), ("date_to", "<=")):
        if params.get(key):
            dt = datetime.fromisoformat(str(params[key]).replace("Z", "+00:00"))
            query = query.filter(models.Inspection.created_at >= dt if op == ">="
                                 else models.Inspection.created_at <= dt)
    return query.order_by(models.Inspection.created_at.desc()).limit(5000).all()


@router.post("/reports/exports", response_model=schemas.ReportExportOut, status_code=201)
def create_export(body: schemas.ReportExportRequest,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    perms = user_permissions(user)
    if body.report_code not in {r["code"] for r in reports.REPORT_CATALOG}:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown report code",
                       {"fields": {"report_code": ["must be R1..R10"]}})
    if body.format not in ("EXCEL", "PDF"):
        raise ApiError(422, "VALIDATION_ERROR", "Format must be EXCEL or PDF",
                       {"fields": {"format": ["EXCEL or PDF"]}})
    if "reports:generate" not in perms and body.report_code != "R6":
        raise ApiError(403, "FORBIDDEN", "Missing permission: reports:generate")
    title = next(r["name"] for r in reports.REPORT_CATALOG if r["code"] == body.report_code)
    export = models.ReportExport(report_code=body.report_code, format=body.format,
                                 parameters=body.parameters, status="RUNNING",
                                 requested_by=user.id)
    db.add(export)
    db.flush()
    try:
        inspections = _report_inspections(db, body.report_code, body.parameters, user)
        extra = None
        if body.report_code == "R9":
            rows = (db.query(models.Checkpoint.code, func.count(models.InspectionCheckpoint.id))
                    .join(models.InspectionCheckpoint,
                          models.InspectionCheckpoint.checkpoint_id == models.Checkpoint.id)
                    .filter(models.InspectionCheckpoint.verdict == "NG")
                    .group_by(models.Checkpoint.code).all())
            extra = {"NG by checkpoint": (["Checkpoint", "NG count"], [list(r) for r in rows])}
        if body.format == "EXCEL":
            content = reports.build_excel(title, inspections, extra_sheets=extra)
            ext = "xlsx"
        else:
            content = reports.build_pdf(title, inspections,
                                        company_name=get_setting(db, "company.name", "") or "")
            ext = "pdf"
        object_key = f"reports/{export.id}.{ext}"
        with open(storage_path(object_key), "wb") as fh:
            fh.write(content)
        export.object_key = object_key
        export.size_bytes = len(content)
        export.row_count = len(inspections)
        export.status = "COMPLETED"
        export.expires_at = utcnow() + timedelta(
            days=get_setting(db, "reports.retention_days", 90) or 90)
        notify(db, user.id, "REPORT_READY", f"Report {body.report_code} ready",
               title, entity_type="report_export", entity_id=export.id,
               dedupe_key=f"report:{export.id}")
    except ApiError:
        db.rollback()
        raise
    except Exception as exc:  # recorded, not hidden
        export.status = "FAILED"
        export.error_message = str(exc)[:500]
    audit(db, user, "REPORT_EXPORT_CREATED", "report_export", export.id,
          after={"report_code": body.report_code, "format": body.format,
                 "status": export.status})
    db.commit()
    db.refresh(export)
    return {"id": export.id, "report_code": export.report_code, "format": export.format,
            "parameters": export.parameters, "status": export.status,
            "size_bytes": export.size_bytes, "row_count": export.row_count,
            "error_message": export.error_message, "created_at": export.created_at}


@router.get("/reports/exports", response_model=list[schemas.ReportExportOut])
def list_exports(user: models.User = Depends(require_permission("reports:read")),
                 db: Session = Depends(get_db)):
    rows = (db.query(models.ReportExport).filter_by(requested_by=user.id)
            .order_by(models.ReportExport.created_at.desc()).limit(50).all())
    return [{"id": e.id, "report_code": e.report_code, "format": e.format,
             "parameters": e.parameters, "status": e.status,
             "size_bytes": e.size_bytes, "row_count": e.row_count,
             "error_message": e.error_message, "created_at": e.created_at} for e in rows]


@router.get("/reports/exports/{export_id}", response_model=schemas.ReportExportOut)
def get_export(export_id: uuid.UUID,
               user: models.User = Depends(require_permission("reports:read")),
               db: Session = Depends(get_db)):
    e = db.query(models.ReportExport).filter_by(id=export_id, requested_by=user.id).first()
    if not e:
        raise ApiError(404, "NOT_FOUND", "Report export not found")
    return {"id": e.id, "report_code": e.report_code, "format": e.format,
            "parameters": e.parameters, "status": e.status,
            "size_bytes": e.size_bytes, "row_count": e.row_count,
            "error_message": e.error_message, "created_at": e.created_at}


@router.get("/reports/exports/{export_id}/download-url", response_model=schemas.DownloadUrlOut)
def export_download_url(export_id: uuid.UUID,
                        user: models.User = Depends(require_permission("reports:read")),
                        db: Session = Depends(get_db)):
    e = db.query(models.ReportExport).filter_by(id=export_id, requested_by=user.id).first()
    if not e or e.status != "COMPLETED":
        raise ApiError(404, "NOT_FOUND", "Report export not available")
    return {"url": f"/api/v1/reports/exports/{e.id}/download", "expires_in_seconds": 900}


@router.get("/reports/exports/{export_id}/download")
def export_download(export_id: uuid.UUID,
                    user: models.User = Depends(require_permission("reports:read")),
                    db: Session = Depends(get_db)):
    e = db.query(models.ReportExport).filter_by(id=export_id, requested_by=user.id).first()
    if not e or e.status != "COMPLETED" or not e.object_key:
        raise ApiError(404, "NOT_FOUND", "Report export not available")
    path = os.path.join(settings.storage_dir, e.object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Report file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    e.download_count += 1
    e.downloaded_at = utcnow()
    audit(db, user, "REPORT_DOWNLOADED", "report_export", e.id)
    db.commit()
    media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
             if e.format == "EXCEL" else "application/pdf")
    ext = "xlsx" if e.format == "EXCEL" else "pdf"
    return Response(content=content, media_type=media,
                    headers={"Content-Disposition":
                             f'attachment; filename="fpa-{e.report_code}-{e.id}.{ext}"'})


# ---------------- Audit / settings / sync / health ----------------
@router.get("/audit-logs", response_model=schemas.CursorPageOut)
def list_audit(limit: int = Query(50, ge=1, le=200), action: str | None = None,
               entity_type: str | None = None, entity_id: uuid.UUID | None = None,
               user: models.User = Depends(require_permission("audit:read")),
               db: Session = Depends(get_db)):
    query = db.query(models.AuditLog)
    if action:
        query = query.filter(models.AuditLog.action == action)
    if entity_type:
        query = query.filter(models.AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.filter(models.AuditLog.entity_id == entity_id)
    rows = query.order_by(models.AuditLog.created_at.desc()).limit(limit).all()
    return {"data": [{"id": r.id, "actor_id": r.actor_id, "actor_role": r.actor_role,
                      "action": r.action, "entity_type": r.entity_type,
                      "entity_id": r.entity_id, "before": r.before, "after": r.after,
                      "created_at": r.created_at} for r in rows],
            "next_cursor": None, "has_more": False}


@router.get("/settings", response_model=list[schemas.SettingOut])
def list_settings(user: models.User = Depends(require_permission("settings:read")),
                  db: Session = Depends(get_db)):
    return [{"key": s.key, "value": s.value, "value_type": s.value_type,
             "description": s.description}
            for s in db.query(models.ApplicationSetting)
            .order_by(models.ApplicationSetting.key).all()]


@router.patch("/settings/{key}", response_model=schemas.SettingOut)
def patch_setting(key: str, body: schemas.SettingPatch,
                  user: models.User = Depends(require_permission("settings:manage")),
                  db: Session = Depends(get_db)):
    row = db.query(models.ApplicationSetting).filter_by(key=key).first()
    if not row:
        raise ApiError(404, "NOT_FOUND", "Setting not found")
    before = row.value
    row.value = body.value
    row.updated_by = user.id
    audit(db, user, "SETTING_UPDATED", "application_setting", None,
          before={key: before}, after={key: body.value})
    db.commit()
    db.refresh(row)
    return {"key": row.key, "value": row.value, "value_type": row.value_type,
            "description": row.description}


@router.get("/sync/reference-data", response_model=dict)
def reference_data(user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    areas = db.query(models.ProductionArea).order_by(models.ProductionArea.sort_order).all()
    counts = dict(db.query(models.Machine.area_id, func.count(models.Machine.id))
                  .group_by(models.Machine.area_id).all())
    machines = (db.query(models.Machine).options(joinedload(models.Machine.area))
                .filter(models.Machine.deleted_at.is_(None),
                        models.Machine.is_active.is_(True))
                .order_by(models.Machine.code).all())
    parts = (db.query(models.Part).options(joinedload(models.Part.revisions))
             .filter(models.Part.deleted_at.is_(None), models.Part.is_active.is_(True)).all())
    grades = db.query(models.SurfaceGrade).order_by(models.SurfaceGrade.sort_order).all()
    templates = []
    for t in db.query(models.InspectionTemplate).filter_by(is_active=True).all():
        tv = (db.query(models.InspectionTemplateVersion)
              .filter_by(template_id=t.id, status="PUBLISHED").first())
        if tv:
            templates.append({"id": str(t.id), "code": t.code, "name": t.name,
                              "area_id": str(t.area_id) if t.area_id else None,
                              "part_id": str(t.part_id) if t.part_id else None,
                              "published_version": template_version_out(tv)})
    return {"synced_at": utcnow().isoformat(),
            "areas": [area_out(a, counts.get(a.id, 0)) for a in areas],
            "machines": [machine_out(db, m, include_qr=True) for m in machines],
            "parts": [part_out(p) for p in parts],
            "grades": [grade_out(db, g) for g in grades],
            "templates": templates}


@router.post("/sync/sessions", response_model=schemas.MessageOut)
def sync_session(body: schemas.SyncSessionRequest,
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    db.add(models.DeviceSyncRecord(
        user_id=user.id, device_id=body.device_id, app_version=body.app_version,
        platform=body.platform, finished_at=utcnow(),
        operations_applied=body.operations_applied,
        operations_failed=body.operations_failed, conflicts=body.conflicts))
    audit(db, user, "SYNC_SESSION", "device", None,
          after={"device_id": body.device_id, "applied": body.operations_applied,
                 "failed": body.operations_failed, "conflicts": body.conflicts})
    db.commit()
    return {"message": "Sync session recorded"}


@router.get("/health", response_model=schemas.HealthOut)
def health():
    return {"status": "ok", "service": "digital-fpa-api", "version": "1.0.0"}


@router.get("/ready", response_model=schemas.HealthOut)
def ready(db: Session = Depends(get_db)):
    try:
        db.execute(func.now())
        db.query(models.ProductionArea).first()
    except Exception:
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Database unavailable")
    return {"status": "ready", "service": "digital-fpa-api", "version": "1.0.0"}
