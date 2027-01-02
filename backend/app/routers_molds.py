"""Mold Life & Shot-Count PM routes (Module 5), /api/v1/molds.

RBAC (backend-enforced):
- molds:read       Inspector/QE/QM/Admin (registry + counters)
- molds:log_shots  Inspector/QE/QM (manual shift logs, photo)
- molds:manage     QE (PM work) + QM/Admin (master data); lock mode
                   (pm_lock_mode) is QM-only; PM verify is QE/QM
                   4-eyes (verifier != performer). Admin never does
                   PM work/verify (quality decision).
- PLC_WEBHOOK shot source: HMAC header instead of JWT (env key
  MOLD_PLC_HMAC_KEY, separate from JWT; fail closed if unset).
"""
import csv
import hashlib
import io
import os
import uuid
from datetime import date, datetime, timezone

from fastapi import (APIRouter, Depends, File, Header, Query, Request,
                     UploadFile)
from pydantic import Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import (ApiError, get_current_user_optional, require_permission,
                   user_permissions)
from .mold_models import (MOLD_STATUSES, OBSERVATION_TAGS, PM_LOCK_MODES,
                          PM_TYPES, SHOT_SOURCES, Mold,
                          MoldMachineAssignment, MoldPmRecord, MoldShotLog)
from .mold_service import (log_shots, mold_out, mounted_assignment,
                           pm_record_out, shot_log_out,
                           verify_plc_signature)
from .routers_master import storage_path
from .services import audit
from .upload_validation import InvalidUploadError, sanitize_image_bytes

router = APIRouter(tags=["molds"])
settings = get_settings()


def _roles(user) -> set[str]:
    return {r.code for r in user.roles} if user else set()


class MoldCreate(schemas.RequestModel):
    mold_code: str = Field(max_length=64)
    name: str | None = Field(default=None, max_length=255)
    part_id: uuid.UUID | None = None
    cavity_count: int = Field(gt=0, le=10000)
    pm_interval_shots: int | None = Field(default=None, gt=0)
    rated_life_shots: int | None = Field(default=None, gt=0)
    # Optional lifetime baseline; omit = UNINITIALIZED (null), never 0.
    total_shots: int | None = Field(default=None, ge=0)
    shots_since_pm: int | None = Field(default=None, ge=0)
    pm_lock_mode: str = "WARN"
    is_demo: bool = False
    notes: str | None = None
    machine_id: uuid.UUID | None = None  # mount on create

    @field_validator("mold_code", mode="before")
    @classmethod
    def _code(cls, v):
        v = str(v or "").strip()
        if not v:
            raise ValueError("mold_code must not be empty")
        return v

    @field_validator("pm_lock_mode")
    @classmethod
    def _lock(cls, v):
        if v not in PM_LOCK_MODES:
            raise ValueError("pm_lock_mode must be WARN or BLOCK")
        return v


class MoldUpdate(schemas.RequestModel):
    name: str | None = Field(default=None, max_length=255)
    part_id: uuid.UUID | None = None
    cavity_count: int | None = Field(default=None, gt=0, le=10000)
    pm_interval_shots: int | None = Field(default=None, gt=0)
    rated_life_shots: int | None = Field(default=None, gt=0)
    total_shots: int | None = Field(default=None, ge=0)
    shots_since_pm: int | None = Field(default=None, ge=0)
    pm_lock_mode: str | None = None
    status: str | None = None
    is_demo: bool | None = None
    notes: str | None = None
    expected_version: int | None = None

    @field_validator("pm_lock_mode")
    @classmethod
    def _lock(cls, v):
        if v is not None and v not in PM_LOCK_MODES:
            raise ValueError("pm_lock_mode must be WARN or BLOCK")
        return v

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        if v is not None and v not in MOLD_STATUSES:
            raise ValueError(f"status must be one of {MOLD_STATUSES}")
        return v


class ShotLogCreate(schemas.RequestModel):
    machine_id: uuid.UUID | None = None
    shift_date: date
    shift_code: str = Field(min_length=1, max_length=16)
    delta_shots: int = Field(gt=0)
    source: str = "MANUAL_SHIFT"
    client_event_id: str = Field(min_length=1, max_length=128)
    observation_tag: str | None = None
    photo_storage_key: str | None = Field(default=None, max_length=512)

    @field_validator("source")
    @classmethod
    def _source(cls, v):
        if v not in SHOT_SOURCES:
            raise ValueError(f"source must be one of {SHOT_SOURCES}")
        return v

    @field_validator("observation_tag")
    @classmethod
    def _tag(cls, v):
        if v is not None:
            v = str(v).strip().upper() or None
        if v is not None and v not in OBSERVATION_TAGS:
            raise ValueError(f"observation_tag must be one of "
                             f"{OBSERVATION_TAGS}")
        return v


class AssignCreate(schemas.RequestModel):
    machine_id: uuid.UUID


class PmCreate(schemas.RequestModel):
    pm_type: str
    checklist: dict | list | None = None
    report_storage_key: str | None = Field(default=None, max_length=512)
    notes: str | None = None

    @field_validator("pm_type")
    @classmethod
    def _type(cls, v):
        if v not in PM_TYPES:
            raise ValueError(f"pm_type must be one of {PM_TYPES}")
        return v


def _get_mold(db: Session, mold_id: uuid.UUID) -> Mold:
    mold = db.query(Mold).filter_by(id=mold_id).first()
    if not mold:
        raise ApiError(404, "NOT_FOUND", "Mold not found")
    return mold


def _check_part_machine(db, part_id, machine_id):
    if part_id and not db.query(models.Part).filter_by(id=part_id).first():
        raise ApiError(422, "VALIDATION_ERROR", "part_id not found",
                       {"fields": {"part_id": ["not found"]}})
    if machine_id and not db.query(models.Machine).filter_by(
            id=machine_id).first():
        raise ApiError(422, "VALIDATION_ERROR", "machine_id not found",
                       {"fields": {"machine_id": ["not found"]}})


def _mount(db, mold, machine_id, user):
    now = datetime.now(timezone.utc)
    for open_row in (db.query(MoldMachineAssignment)
                     .filter(MoldMachineAssignment.unmounted_at.is_(None),
                             or_(MoldMachineAssignment.mold_id == mold.id,
                                 MoldMachineAssignment.machine_id
                                 == machine_id)).all()):
        open_row.unmounted_at = now
    db.add(MoldMachineAssignment(mold_id=mold.id, machine_id=machine_id,
                                 mounted_at=now, assigned_by=user.id))


@router.get("/molds", response_model=dict)
def list_molds(q: str | None = Query(default=None),
               status: str | None = Query(default=None),
               machine_id: uuid.UUID | None = Query(default=None),
               page: int = Query(default=1, ge=1),
               page_size: int = Query(default=100, ge=1, le=500),
               user: models.User = Depends(require_permission("molds:read")),
               db: Session = Depends(get_db)):
    query = db.query(Mold)
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(func.lower(Mold.mold_code).like(like))
    if status:
        query = query.filter(Mold.status == status)
    if machine_id:
        query = query.join(
            MoldMachineAssignment,
            MoldMachineAssignment.mold_id == Mold.id).filter(
                MoldMachineAssignment.machine_id == machine_id,
                MoldMachineAssignment.unmounted_at.is_(None))
    total = query.count()
    rows = (query.order_by(Mold.mold_code)
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [mold_out(db, m) for m in rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/molds", status_code=201, response_model=dict)
def create_mold(body: MoldCreate,
                user: models.User = Depends(
                    require_permission("molds:manage")),
                db: Session = Depends(get_db)):
    if not (_roles(user) & {"QUALITY_MANAGER", "ADMINISTRATOR"}):
        raise ApiError(403, "FORBIDDEN",
                       "Mold master data is QM/Admin only")
    if body.pm_lock_mode != "WARN" and "QUALITY_MANAGER" not in _roles(user):
        raise ApiError(403, "FORBIDDEN",
                       "pm_lock_mode is set by QM only")
    if db.query(Mold).filter(
            func.lower(Mold.mold_code) == body.mold_code.lower()).first():
        raise ApiError(409, "CONFLICT",
                       f"mold_code {body.mold_code} already exists")
    _check_part_machine(db, body.part_id, body.machine_id)
    mold = Mold(
        mold_code=body.mold_code, name=body.name, part_id=body.part_id,
        cavity_count=body.cavity_count,
        pm_interval_shots=body.pm_interval_shots,
        rated_life_shots=body.rated_life_shots,
        total_shots=body.total_shots,
        shots_since_pm=body.shots_since_pm,
        pm_lock_mode=body.pm_lock_mode, is_demo=body.is_demo,
        notes=body.notes, created_by=user.id, updated_by=user.id)
    if mold.pm_interval_shots and mold.shots_since_pm is not None \
            and mold.shots_since_pm >= mold.pm_interval_shots:
        mold.status = "PM_DUE"
    db.add(mold)
    db.flush()
    if body.machine_id:
        _mount(db, mold, body.machine_id, user)
    audit(db, user, "MOLD_CREATED", "mold", mold.id, after={
        "mold_code": mold.mold_code, "cavity_count": mold.cavity_count,
        "total_shots": mold.total_shots,
        "pm_lock_mode": mold.pm_lock_mode})
    db.commit()
    db.refresh(mold)
    return mold_out(db, mold)


@router.put("/molds/{mold_id}", response_model=dict)
def update_mold(mold_id: uuid.UUID, body: MoldUpdate,
                user: models.User = Depends(
                    require_permission("molds:manage")),
                db: Session = Depends(get_db)):
    if not (_roles(user) & {"QUALITY_MANAGER", "ADMINISTRATOR"}):
        raise ApiError(403, "FORBIDDEN",
                       "Mold master data is QM/Admin only")
    mold = _get_mold(db, mold_id)
    values = body.model_dump(exclude_unset=True)
    if "pm_lock_mode" in values and values["pm_lock_mode"] != mold.pm_lock_mode \
            and "QUALITY_MANAGER" not in _roles(user):
        raise ApiError(403, "FORBIDDEN", "pm_lock_mode is set by QM only")
    if body.expected_version is not None \
            and body.expected_version != mold.version:
        raise ApiError(409, "CONFLICT", "Mold was modified by someone else",
                       {"current_version": mold.version})
    _check_part_machine(db, values.get("part_id"), None)
    before = {"total_shots": mold.total_shots,
              "shots_since_pm": mold.shots_since_pm,
              "pm_lock_mode": mold.pm_lock_mode, "status": mold.status}
    for field, value in values.items():
        if field == "expected_version":
            continue
        setattr(mold, field, value)
    mold.version += 1
    mold.updated_by = user.id
    audit(db, user, "MOLD_UPDATED", "mold", mold.id, before=before, after={
        "total_shots": mold.total_shots,
        "shots_since_pm": mold.shots_since_pm,
        "pm_lock_mode": mold.pm_lock_mode, "status": mold.status})
    db.commit()
    db.refresh(mold)
    return mold_out(db, mold)


@router.post("/molds/{mold_id}/assign", response_model=dict)
def assign_mold(mold_id: uuid.UUID, body: AssignCreate,
                user: models.User = Depends(
                    require_permission("molds:manage")),
                db: Session = Depends(get_db)):
    mold = _get_mold(db, mold_id)
    _check_part_machine(db, None, body.machine_id)
    _mount(db, mold, body.machine_id, user)
    audit(db, user, "MOLD_MOUNTED", "mold", mold.id,
          after={"machine_id": str(body.machine_id)})
    db.commit()
    return mold_out(db, mold)


@router.post("/molds/{mold_id}/unassign", response_model=dict)
def unassign_mold(mold_id: uuid.UUID,
                  user: models.User = Depends(
                      require_permission("molds:manage")),
                  db: Session = Depends(get_db)):
    mold = _get_mold(db, mold_id)
    now = datetime.now(timezone.utc)
    for row in (db.query(MoldMachineAssignment)
                .filter(MoldMachineAssignment.mold_id == mold.id,
                        MoldMachineAssignment.unmounted_at.is_(None)).all()):
        row.unmounted_at = now
    audit(db, user, "MOLD_UNMOUNTED", "mold", mold.id)
    db.commit()
    return mold_out(db, mold)


def _require_auth_or_plc(request: Request):
    """401 before body validation when neither JWT nor PLC HMAC
    signature header is present (contract: protected route)."""
    if not (request.headers.get("authorization")
            or request.headers.get("x-mold-plc-signature")):
        raise ApiError(401, "UNAUTHENTICATED",
                       "Authentication required")


@router.post("/molds/{mold_id}/shots", status_code=201,
             response_model=dict,
             dependencies=[Depends(_require_auth_or_plc)])
def create_shot_log(mold_id: uuid.UUID, body: ShotLogCreate, request: Request,
                    x_mold_plc_signature: str | None = Header(default=None),
                    user: models.User | None = Depends(
                        get_current_user_optional),
                    db: Session = Depends(get_db)):
    mold = _get_mold(db, mold_id)
    actor = None
    if body.source == "PLC_WEBHOOK":
        # HMAC instead of JWT; fail closed if key unset/invalid.
        if not verify_plc_signature(
                mold_id, body.client_event_id, body.delta_shots,
                body.shift_date.isoformat(), body.shift_code,
                x_mold_plc_signature):
            raise ApiError(403, "FORBIDDEN",
                           "PLC webhook signature invalid or "
                           "MOLD_PLC_HMAC_KEY not configured")
    else:
        if user is None:
            raise ApiError(401, "UNAUTHENTICATED", "Authentication required")
        if "molds:log_shots" not in user_permissions(user):
            raise ApiError(403, "FORBIDDEN",
                           "Missing permission: molds:log_shots")
        actor = user
    machine_id = body.machine_id
    if machine_id is None:
        assignment = mounted_assignment(db, mold.id)
        machine_id = assignment.machine_id if assignment else None
    else:
        _check_part_machine(db, None, machine_id)
    log, duplicate = log_shots(
        db, mold, machine_id=machine_id, shift_date=body.shift_date,
        shift_code=body.shift_code, delta_shots=body.delta_shots,
        source=body.source, client_event_id=body.client_event_id,
        observation_tag=body.observation_tag,
        photo_storage_key=body.photo_storage_key, actor=actor)
    out = shot_log_out(log, mold, duplicate=duplicate)
    out["mold"] = mold_out(db, mold)
    out["alert"] = getattr(log, "_alert", None)
    return out


@router.post("/molds/{mold_id}/shot-photo", status_code=201, response_model=dict)
def upload_shot_photo(mold_id: uuid.UUID,
                      file: UploadFile = File(...),
                      user: models.User = Depends(
                          require_permission("molds:log_shots")),
                      db: Session = Depends(get_db)):
    mold = _get_mold(db, mold_id)
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes or not content:
        raise ApiError(422, "VALIDATION_ERROR", "Photo empty or too large",
                       {"fields": {"file": ["invalid size"]}})
    if file.content_type not in ("image/jpeg", "image/png"):
        raise ApiError(422, "VALIDATION_ERROR", "Only JPEG/PNG photos",
                       {"fields": {"file": ["invalid content type"]}})
    try:
        content = sanitize_image_bytes(content, file.content_type)
    except InvalidUploadError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc),
                       {"fields": {"file": ["invalid file content"]}})
    ext = "jpg" if file.content_type == "image/jpeg" else "png"
    digest = hashlib.sha256(content).hexdigest()[:16]
    key = f"mold-shots/{mold.id}/{uuid.uuid4()}-{digest}.{ext}"
    path = storage_path(key)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(content)
    audit(db, user, "MOLD_SHOT_PHOTO_UPLOADED", "mold", mold.id,
          after={"photo_storage_key": key})
    db.commit()
    return {"photo_storage_key": key}


@router.post("/molds/import-shots-csv", response_model=dict)
def import_shots_csv(file: UploadFile = File(...),
                     user: models.User = Depends(
                         require_permission("molds:manage")),
                     db: Session = Depends(get_db)):
    """CSV columns: mold_code,shift_date,shift_code,delta_shots,
    client_event_id[,observation_tag,machine_code]. Row errors are
    reported, valid rows import, replays are idempotent duplicates."""
    raw = file.file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise ApiError(422, "VALIDATION_ERROR", "CSV too large (max 5 MB)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ApiError(422, "VALIDATION_ERROR", "CSV must be UTF-8")
    reader = csv.DictReader(io.StringIO(text))
    required = {"mold_code", "shift_date", "shift_code", "delta_shots",
                "client_event_id"}
    if not reader.fieldnames or not required.issubset(
            {f.strip() for f in reader.fieldnames}):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"CSV header must include {sorted(required)}")
    imported = duplicates = 0
    errors = []
    for line_no, row in enumerate(reader, start=2):
        try:
            mold_code = (row.get("mold_code") or "").strip()
            mold = db.query(Mold).filter(
                func.lower(Mold.mold_code) == mold_code.lower()).first()
            if not mold:
                raise ValueError(f"mold_code {mold_code!r} not found")
            delta = int((row.get("delta_shots") or "").strip())
            if delta <= 0:
                raise ValueError("delta_shots must be > 0")
            shift_date = date.fromisoformat(
                (row.get("shift_date") or "").strip())
            shift_code = (row.get("shift_code") or "").strip()
            client_event_id = (row.get("client_event_id") or "").strip()
            if not shift_code or not client_event_id:
                raise ValueError("shift_code/client_event_id required")
            tag = (row.get("observation_tag") or "").strip().upper() or None
            if tag is not None and tag not in OBSERVATION_TAGS:
                raise ValueError(f"observation_tag must be {OBSERVATION_TAGS}")
            machine_id = None
            machine_code = (row.get("machine_code") or "").strip()
            if machine_code:
                machine = db.query(models.Machine).filter(
                    func.lower(models.Machine.code)
                    == machine_code.lower()).first()
                if not machine:
                    raise ValueError(f"machine_code {machine_code!r} "
                                     "not found")
                machine_id = machine.id
            else:
                assignment = mounted_assignment(db, mold.id)
                machine_id = assignment.machine_id if assignment else None
            _log, duplicate = log_shots(
                db, mold, machine_id=machine_id, shift_date=shift_date,
                shift_code=shift_code, delta_shots=delta,
                source="CSV_IMPORT", client_event_id=client_event_id,
                observation_tag=tag, actor=user)
            if duplicate:
                duplicates += 1
            else:
                imported += 1
        except Exception as exc:  # per-row: report, keep importing
            db.rollback()
            errors.append({"line": line_no, "error": str(
                getattr(exc, "message", exc))})
    audit(db, user, "MOLD_SHOTS_CSV_IMPORTED", "mold", None, after={
        "imported": imported, "duplicates": duplicates,
        "errors": len(errors)})
    db.commit()
    return {"imported": imported, "duplicates": duplicates,
            "errors": errors}


@router.post("/molds/{mold_id}/pm", status_code=201, response_model=dict)
def create_pm(mold_id: uuid.UUID, body: PmCreate,
              user: models.User = Depends(
                  require_permission("molds:manage")),
              db: Session = Depends(get_db)):
    if not (_roles(user) & {"QUALITY_ENGINEER", "QUALITY_MANAGER"}):
        raise ApiError(403, "FORBIDDEN",
                       "Mold PM work is QE/QM only (Admin master-data only)")
    mold = _get_mold(db, mold_id)
    if mold.status == "RETIRED":
        raise ApiError(409, "CONFLICT", "Retired mold cannot enter PM")
    rec = MoldPmRecord(
        mold_id=mold.id, pm_type=body.pm_type,
        shots_at_pm=mold.shots_since_pm, checklist_json=body.checklist,
        report_storage_key=body.report_storage_key, notes=body.notes,
        performed_by=user.id,
        completed_at=datetime.now(timezone.utc))
    mold.status = "IN_PM"
    mold.version += 1
    db.add(rec)
    db.flush()
    audit(db, user, "MOLD_PM_PERFORMED", "mold_pm_record", rec.id, after={
        "mold_code": mold.mold_code, "pm_type": body.pm_type,
        "shots_at_pm": rec.shots_at_pm})
    db.commit()
    db.refresh(rec)
    out = pm_record_out(rec)
    out["mold"] = mold_out(db, mold)
    return out


@router.post("/molds/{mold_id}/pm/{pm_id}/verify", response_model=dict)
def verify_pm(mold_id: uuid.UUID, pm_id: uuid.UUID,
              user: models.User = Depends(
                  require_permission("molds:manage")),
              db: Session = Depends(get_db)):
    if not (_roles(user) & {"QUALITY_ENGINEER", "QUALITY_MANAGER"}):
        raise ApiError(403, "FORBIDDEN",
                       "Mold PM verification is QE/QM only")
    mold = _get_mold(db, mold_id)
    rec = db.query(MoldPmRecord).filter_by(id=pm_id, mold_id=mold.id).first()
    if not rec:
        raise ApiError(404, "NOT_FOUND", "PM record not found")
    if rec.verified_by:
        raise ApiError(409, "CONFLICT", "PM already verified")
    if rec.performed_by == user.id:
        raise ApiError(403, "FORBIDDEN",
                       "4-eyes: PM verifier must differ from performer")
    total_before = mold.total_shots
    rec.verified_by = user.id
    rec.verified_at = datetime.now(timezone.utc)
    # Reset ONLY the PM counter; lifetime total_shots is never reset.
    mold.shots_since_pm = 0
    mold.status = "ACTIVE"
    mold.version += 1
    assert mold.total_shots == total_before
    audit(db, user, "MOLD_PM_VERIFIED", "mold_pm_record", rec.id, after={
        "mold_code": mold.mold_code, "shots_since_pm": 0,
        "total_shots": mold.total_shots})
    db.commit()
    db.refresh(rec)
    out = pm_record_out(rec)
    out["mold"] = mold_out(db, mold)
    return out


@router.get("/molds/{mold_id}", response_model=dict)
def get_mold(mold_id: uuid.UUID,
             user: models.User = Depends(require_permission("molds:read")),
             db: Session = Depends(get_db)):
    mold = _get_mold(db, mold_id)
    out = mold_out(db, mold)
    out["pm_records"] = [pm_record_out(r) for r in
                         db.query(MoldPmRecord)
                         .filter_by(mold_id=mold.id)
                         .order_by(MoldPmRecord.created_at.desc())
                         .limit(50).all()]
    out["recent_shot_logs"] = [shot_log_out(log, mold) for log in
                               db.query(MoldShotLog)
                               .filter_by(mold_id=mold.id)
                               .order_by(MoldShotLog.created_at.desc())
                               .limit(50).all()]
    return out
