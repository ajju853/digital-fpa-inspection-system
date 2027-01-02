"""Bulk import + QR label endpoints.

RBAC matrix: Bulk No/No/View/Yes and QR No/No/View/Yes
(Inspector/QE/QM/Administrator). Bulk history + import-template
download need bulk_import:read (QM view, Admin); preview/commit need
bulk_import:manage (Admin only, every entity — checkpoint imports land
in a DRAFT template version that only QM can publish, so Admin bulk
import never publishes a standard). QR list/history need
qr_labels:read (QM view, Admin); generating/regenerating labels needs
qr_labels:manage (Admin only). A job can only be committed /
error-downloaded by its uploader.
"""
import re
import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import bulk_import, models, qr_labels
from .bulk_import_models import ImportJob, QrLabelDownload
from .database import get_db
from .deps import ApiError, get_current_user, require_permission, user_permissions
from .schemas import RequestModel, utc_iso

router = APIRouter(tags=["bulk-import-qr"])

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _require_entity_permission(entity: str, user,
                               permission: str = "bulk_import:manage") -> None:
    if entity not in bulk_import.ENTITY_PERMISSION:
        raise ApiError(404, "NOT_FOUND", f"Unknown import entity '{entity}'")
    if permission not in user_permissions(user):
        raise ApiError(403, "FORBIDDEN", f"Missing permission: {permission}")


def _job_out(job: ImportJob) -> dict:
    return {
        "id": str(job.id), "job_id": str(job.id),
        "entity_type": job.entity_type, "file_name": job.file_name,
        "file_sha256": job.file_sha256, "uploaded_by": str(job.uploaded_by),
        "status": job.status, "mode": job.mode, "counts": job.counts or {},
        "errors": job.errors or [],
        "created_at": utc_iso(job.created_at),
        "committed_at": utc_iso(job.committed_at) if job.committed_at else None,
    }


def _get_own_job(db, job_id, user) -> ImportJob:
    job = db.query(ImportJob).filter_by(id=job_id).first()
    # Owner-scoped 404: a non-uploader (with or without the entity
    # permission) must not be able to distinguish "job exists but is
    # someone else's" from "no such job" — same anti-enumeration rule
    # as other-inspector inspection/photo access.
    if job is None or job.uploaded_by != user.id:
        raise ApiError(404, "NOT_FOUND", "Import job not found")
    _require_entity_permission(job.entity_type, user)
    return job



# ---------------- response schemas (API contract) ----------------
class ImportJobOut(BaseModel):
    id: str
    job_id: str
    entity_type: str
    file_name: str
    file_sha256: str
    uploaded_by: str
    uploaded_by_username: str | None = None
    status: str
    mode: str
    counts: dict = {}
    errors: list = []
    created_at: str | None = None
    committed_at: str | None = None
    preview_token: str | None = None
    rows: list | None = None
    summary: dict | None = None


class ImportHistoryOut(BaseModel):
    data: list[ImportJobOut]
    total: int


class QrMachineOut(BaseModel):
    id: str
    code: str
    name: str
    is_active: bool
    area: dict | None = None
    area_name: str | None = None
    qr_status: str
    has_active_qr: bool
    qr_payload: str | None = None


class QrMachinesOut(BaseModel):
    data: list[QrMachineOut]
    total: int


class QrHistoryItemOut(BaseModel):
    id: str
    generated_by: str
    generated_by_username: str | None = None
    machine_ids: list = []
    count: int
    regenerated: bool
    created_at: str | None = None


class QrHistoryOut(BaseModel):
    data: list[QrHistoryItemOut]
    total: int


def _binary_response(media_type: str, description: str) -> dict:
    return {200: {"description": description,
                  "content": {media_type: {
                      "schema": {"type": "string", "format": "binary"}}}}}


# ---------------- bulk import ----------------
@router.get("/imports/templates/{entity}",
            responses=_binary_response(XLSX_MEDIA, "Excel import template"))
def download_template(entity: str,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _require_entity_permission(entity, user, "bulk_import:read")
    content = bulk_import.build_template(db, entity)
    return Response(
        content=content, media_type=XLSX_MEDIA,
        headers={"Content-Disposition":
                 f'attachment; filename="fpa-{entity}-import-template.xlsx"'})


@router.post("/imports/{entity}/preview", response_model=ImportJobOut)
async def preview(entity: str, file: UploadFile = File(...),
                  mode: str = Form("create_only"),
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require_entity_permission(entity, user)
    # Read with a hard cap so an oversized upload is rejected without
    # buffering unbounded content.
    content = await file.read(bulk_import.MAX_FILE_BYTES + 1)
    job = bulk_import.preview_import(db, entity, mode, file.filename or "",
                                     content, user)
    out = _job_out(job)
    out["preview_token"] = str(job.id)
    out["rows"] = job.parsed_rows or []
    return out


class CommitRequest(RequestModel):  # extra=forbid: no status injection
    job_id: uuid.UUID


@router.post("/imports/{entity}/commit", response_model=ImportJobOut)
def commit(entity: str, body: CommitRequest,
           user: models.User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    # Owner-scoped lookup first (404 for another user's job, no
    # existence leak); _get_own_job then enforces bulk_import:manage.
    job = _get_own_job(db, body.job_id, user)
    if job.entity_type != entity:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Job {job.id} is for {job.entity_type}, not {entity}",
                       {"fields": {"job_id": ["entity mismatch"]}})
    summary = bulk_import.commit_import(db, job, user)
    # No db.refresh(job): it re-read parsed_rows (up to 5,000 rows of
    # JSON) from the DB; commit_import already updated status/counts/
    # committed_at in memory and expire_on_commit is off.
    out = _job_out(job)
    out["summary"] = summary
    return out


@router.get("/imports/history", response_model=ImportHistoryOut)
def import_history(entity: str | None = None,
                   limit: int = Query(50, ge=1, le=200),
                   user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    if "bulk_import:read" not in user_permissions(user):
        raise ApiError(403, "FORBIDDEN",
                       "Missing permission: bulk_import:read")
    allowed = list(bulk_import.ENTITY_PERMISSION)
    if entity is not None:
        _require_entity_permission(entity, user, "bulk_import:read")
        allowed = [entity]
    # True total before the limit truncates the page (same contract as
    # every other list endpoint: total is the full matching count,
    # not len(data)).
    total = (db.query(ImportJob.id)
             .filter(ImportJob.entity_type.in_(allowed)).count())
    # Column-only: history never returns parsed_rows, and loading up to
    # 200 full jobs would drag 200 x 5,000-row JSON blobs into memory.
    jobs = (db.query(ImportJob.id, ImportJob.entity_type,
                     ImportJob.file_name, ImportJob.file_sha256,
                     ImportJob.uploaded_by, ImportJob.status, ImportJob.mode,
                     ImportJob.counts, ImportJob.errors,
                     ImportJob.created_at, ImportJob.committed_at)
            .filter(ImportJob.entity_type.in_(allowed))
            .order_by(ImportJob.created_at.desc())
            .limit(limit).all())
    usernames = {uid: username for uid, username in
                 db.query(models.User.id, models.User.username).filter(
                     models.User.id.in_({j.uploaded_by for j in jobs})).all()
                 } if jobs else {}
    out = []
    for job in jobs:
        item = _job_out(job)
        item["uploaded_by_username"] = usernames.get(job.uploaded_by)
        out.append(item)
    return {"data": out, "total": total}


@router.get("/imports/{job_id}/errors.xlsx",
            responses=_binary_response(XLSX_MEDIA, "Import error report"))
def download_errors(job_id: uuid.UUID,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    job = _get_own_job(db, job_id, user)
    content = bulk_import.build_error_report(job)
    return Response(
        content=content, media_type=XLSX_MEDIA,
        headers={"Content-Disposition":
                 f'attachment; filename="import-{job.entity_type}-errors.xlsx"'})


# ---------------- QR labels ----------------
@router.get("/qr-labels/machines", response_model=QrMachinesOut)
def qr_label_machines(
        user: models.User = Depends(require_permission("qr_labels:read")),
        db: Session = Depends(get_db)):
    data = qr_labels.list_machines_for_labels(db)
    return {"data": data, "total": len(data)}


class QrPdfRequest(RequestModel):  # extra=forbid, like every request body
    # Bounded selection: an unbounded id list is an IN-query / PDF
    # rendering DoS vector (plant has 41 machines; 500 is generous).
    # Omitting machine_ids ("all") is capped at the same 500 in
    # qr_labels._select_machines (422), so the cap cannot be bypassed.
    machine_ids: list[uuid.UUID] | None = Field(default=None, max_length=500)
    include_inactive: bool = False
    regenerate: bool = False


@router.post("/qr-labels/pdf",
             responses=_binary_response("application/pdf", "QR label PDF"))
def qr_labels_pdf(body: QrPdfRequest | None = None,
                  user: models.User = Depends(
                      require_permission("qr_labels:manage")),
                  db: Session = Depends(get_db)):
    body = body or QrPdfRequest()
    pdf, machines = qr_labels.generate_labels_pdf(
        db, user, machine_ids=body.machine_ids,
        include_inactive=body.include_inactive, regenerate=body.regenerate)
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="fpa-qr-labels.pdf"',
                 "X-Label-Count": str(len(machines))})


@router.get("/qr-labels/machines/{machine_id}/label.pdf",
            responses=_binary_response("application/pdf", "QR label PDF"))
def qr_label_single(machine_id: uuid.UUID,
                    regenerate: bool = False,
                    user: models.User = Depends(
                        require_permission("qr_labels:manage")),
                    db: Session = Depends(get_db)):
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if machine is None:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    pdf, _machines = qr_labels.generate_labels_pdf(
        db, user, machine_ids=[machine_id], include_inactive=True,
        regenerate=regenerate)
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="qr-label-'
                 + re.sub(r"[^A-Za-z0-9._-]", "_", machine.code)
                 + '.pdf"',
                 "Cache-Control": "private, no-store",
                 "X-Label-Count": "1"})


@router.get("/qr-labels/history", response_model=QrHistoryOut)
def qr_label_history(limit: int = Query(50, ge=1, le=200),
                     user: models.User = Depends(
                         require_permission("qr_labels:read")),
                     db: Session = Depends(get_db)):
    total = db.query(QrLabelDownload.id).count()
    rows = (db.query(QrLabelDownload)
            .order_by(QrLabelDownload.created_at.desc())
            .limit(limit).all())
    usernames = {u.id: u.username for u in db.query(models.User).filter(
        models.User.id.in_({r.generated_by for r in rows})).all()} if rows else {}
    data = [{
        "id": str(r.id), "generated_by": str(r.generated_by),
        "generated_by_username": usernames.get(r.generated_by),
        "machine_ids": r.machine_ids or [], "count": r.count,
        "regenerated": r.regenerated,
        "created_at": utc_iso(r.created_at),
    } for r in rows]
    return {"data": data, "total": total}
