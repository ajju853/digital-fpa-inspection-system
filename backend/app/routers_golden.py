"""Golden Sample photo comparison API.

QM-managed master (reference) photos per part + part revision + view/angle,
with a draft -> approve -> supersede workflow and a four-eyes rule: the
uploader cannot approve their own sample (DEF-005). Only an APPROVED sample whose
effective_date has arrived is served for comparison. Inspectors may view the
effective reference and capture comparison evidence, but can never create,
edit, approve or supersede a golden sample (enforced here, not just in UI).

This is a visual aid only: no automated defect detection, no dimensional
measurement and no pass/fail judgement is derived from the overlay anywhere.

RBAC matrix Golden View/View/Yes/View (Inspector/QE/QM/Admin):
golden_samples:read for every role (Inspector sees only the approved +
effective reference operationally), golden_samples:manage for QM only
— QE and Administrator view, never create/edit/approve/supersede.
An explicit QM role gate backs the permission for master-data changes.
"""
import hashlib
import json
import math
import os
import uuid
from datetime import date

from fastapi import (APIRouter, Depends, File, Form, Query, Response,
                     UploadFile)
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models
from .config import get_settings
from .database import get_db
from .deps import ApiError, require_permission, user_permissions
from .gauge_service import today_ist
from .golden_sample_models import GoldenComparisonEvidence, GoldenSample
from .routers_master import storage_path
from .schemas import RequestModel, utc_iso
from .services import audit, utcnow
from .upload_validation import InvalidImageError, sanitize_image_bytes

router = APIRouter(tags=["golden-samples"])
settings = get_settings()

# Draft/history visibility (QE/QM/Admin View); Inspector is
# operational effective-only. Manage is QM-only (see below).
QUALITY_ROLES = ("QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR")
_ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}



# ---------------- response schemas (API contract) ----------------
class GoldenSampleOut(BaseModel):
    id: str
    part_id: str
    part_number: str | None = None
    part_revision_id: str
    part_revision_code: str | None = None
    view_label: str
    revision_number: int
    reference_description: str | None = None
    status: str
    is_effective: bool
    effective_date: str | None = None
    content_type: str
    size_bytes: int
    sha256: str | None = None
    original_filename: str | None = None
    content_url: str
    created_by: str
    created_by_name: str | None = None
    approved_by: str | None = None
    approved_by_name: str | None = None
    approved_at: str | None = None
    superseded_by_id: str | None = None
    superseded_at: str | None = None
    supersede_reason: str | None = None
    version: int
    created_at: str
    updated_at: str
    visual_aid_only: bool = True


class GoldenSampleListOut(BaseModel):
    data: list[GoldenSampleOut]
    total: int
    visual_aid_only: bool = True


class GoldenEvidenceOut(BaseModel):
    id: str
    inspection_id: str
    inspection_photo_id: str
    photo_type: str | None = None
    photo_sha256: str | None = None
    photo_content_url: str
    golden_sample_id: str
    golden_revision_number: int
    golden_content_url: str
    view_label: str
    part_id: str
    part_revision_id: str
    machine_id: str
    captured_by: str
    overlay_settings: dict = {}
    created_at: str
    visual_aid_only: bool = True


class GoldenEvidenceListOut(BaseModel):
    data: list[GoldenEvidenceOut]
    total: int


class GoldenMessageOut(BaseModel):
    message: str


# ---------------- helpers ----------------
def _is_quality(user: models.User) -> bool:
    return any(r.code in QUALITY_ROLES for r in user.roles)


def _require_quality(user: models.User) -> None:
    """History/draft visibility gate: QE/QM/Admin View, not Inspector."""
    if not _is_quality(user):
        raise ApiError(403, "FORBIDDEN",
                       "Golden sample history is Quality / Administrator "
                       "view only")


def _require_golden_manager(user: models.User) -> None:
    """Manage gate: QM only publishes quality standards (matrix)."""
    if not any(r.code == "QUALITY_MANAGER" for r in user.roles):
        raise ApiError(403, "FORBIDDEN",
                       "Golden samples are managed by the Quality "
                       "Manager only")


def _validate_image(file: UploadFile) -> tuple[bytes, str]:
    """Type + size + magic-byte validation (same rules as evidence photos,
    with the magic bytes required to match the declared type)."""
    if file.content_type not in _ALLOWED_TYPES:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only JPEG/PNG/WebP images allowed",
                       {"fields": {"file": ["invalid content type"]}})
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR", "Photo too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if not content:
        raise ApiError(422, "VALIDATION_ERROR", "Photo file is empty",
                       {"fields": {"file": ["empty"]}})
    # FPA-QA-011: magic matched to declared type + Pillow decode-verify
    # (header-only/corrupt files no longer pass). SEC-FPA-014: return
    # the metadata-stripped bytes so EXIF/GPS never reaches storage.
    try:
        content = sanitize_image_bytes(content, file.content_type)
    except InvalidImageError:
        raise ApiError(422, "VALIDATION_ERROR",
                       "File content is not a valid image of the declared type",
                       {"fields": {"file": ["invalid image content"]}})
    return content, _ALLOWED_TYPES[file.content_type]


def _same_view(view_label: str):
    """View identity is case-insensitive: "Front" and "front" are the
    same view, so revision numbering / supersession / history must
    match them together or two APPROVED references for one view can
    be served to inspectors at once."""
    return func.lower(GoldenSample.view_label) == view_label.strip().lower()


def _is_effective(sample: GoldenSample, today: date | None = None) -> bool:
    return (sample.status == "APPROVED"
            and (sample.effective_date is None
                 or sample.effective_date <= (today or today_ist())))


def _out(db: Session, s: GoldenSample, labels: dict | None = None) -> dict:
    # labels (from _out_many) carries batched part/revision/user names;
    # without it, resolve this sample's four lookups directly.
    if labels is None:
        part = db.query(models.Part).filter_by(id=s.part_id).first()
        rev = db.query(models.PartRevision).filter_by(
            id=s.part_revision_id).first()
        approver = (db.query(models.User).filter_by(id=s.approved_by).first()
                    if s.approved_by else None)
        creator = db.query(models.User).filter_by(id=s.created_by).first()
        labels = {"part_number": part.part_number if part else None,
                  "part_revision_code": rev.revision_code if rev else None,
                  "created_by_name": creator.full_name if creator else None,
                  "approved_by_name": (approver.full_name
                                       if approver else None)}
    return {
        "id": str(s.id),
        "part_id": str(s.part_id),
        "part_number": labels["part_number"],
        "part_revision_id": str(s.part_revision_id),
        "part_revision_code": labels["part_revision_code"],
        "view_label": s.view_label,
        "revision_number": s.revision_number,
        "reference_description": s.reference_description,
        "status": s.status,
        "is_effective": _is_effective(s),
        "effective_date": s.effective_date.isoformat() if s.effective_date else None,
        "content_type": s.content_type,
        "size_bytes": s.size_bytes,
        "sha256": s.sha256,
        "original_filename": s.original_filename,
        "content_url": f"/api/v1/golden-samples/{s.id}/content",
        "created_by": str(s.created_by),
        "created_by_name": labels["created_by_name"],
        "approved_by": str(s.approved_by) if s.approved_by else None,
        "approved_by_name": labels["approved_by_name"],
        "approved_at": utc_iso(s.approved_at) if s.approved_at else None,
        "superseded_by_id": str(s.superseded_by_id) if s.superseded_by_id else None,
        "superseded_at": utc_iso(s.superseded_at) if s.superseded_at else None,
        "supersede_reason": s.supersede_reason,
        "version": s.version,
        "created_at": utc_iso(s.created_at),
        "updated_at": utc_iso(s.updated_at),
        "visual_aid_only": True,
    }


def _out_many(db: Session, rows: list[GoldenSample]) -> list[dict]:
    """List serializer: 3 batched column-only lookups for the page
    instead of _out's 4 full-row queries per sample."""
    if not rows:
        return []
    part_numbers = dict(db.query(models.Part.id, models.Part.part_number)
                        .filter(models.Part.id.in_(
                            {r.part_id for r in rows})).all())
    revision_codes = dict(db.query(models.PartRevision.id,
                                   models.PartRevision.revision_code)
                          .filter(models.PartRevision.id.in_(
                              {r.part_revision_id for r in rows})).all())
    user_ids = {r.created_by for r in rows} | {
        r.approved_by for r in rows if r.approved_by}
    user_names = dict(db.query(models.User.id, models.User.full_name)
                      .filter(models.User.id.in_(user_ids)).all())
    return [_out(db, r, labels={
        "part_number": part_numbers.get(r.part_id),
        "part_revision_code": revision_codes.get(r.part_revision_id),
        "created_by_name": user_names.get(r.created_by),
        "approved_by_name": (user_names.get(r.approved_by)
                             if r.approved_by else None)})
        for r in rows]


def _get_part(db: Session, part_id: uuid.UUID) -> models.Part:
    part = (db.query(models.Part)
            .filter(models.Part.id == part_id,
                    models.Part.deleted_at.is_(None)).first())
    if not part:
        raise ApiError(404, "NOT_FOUND", "Part not found")
    return part


def _get_sample(db: Session, sample_id: uuid.UUID) -> GoldenSample:
    s = db.query(GoldenSample).filter_by(id=sample_id).first()
    if not s:
        raise ApiError(404, "NOT_FOUND", "Golden sample not found")
    return s


def _visible_sample(db: Session, user: models.User,
                    sample_id: uuid.UUID) -> GoldenSample:
    """Quality sees every revision; everyone else only the approved +
    effective reference (drafts/superseded are never served to inspectors)."""
    s = _get_sample(db, sample_id)
    if not _is_quality(user) and not _is_effective(s):
        raise ApiError(404, "NOT_FOUND", "Golden sample not found")
    return s


# ---------------- CRUD under a part ----------------
@router.post("/parts/{part_id}/golden-samples", status_code=201,
             response_model=GoldenSampleOut)
def create_golden_sample(
        part_id: uuid.UUID, response: Response,
        file: UploadFile = File(...),
        part_revision_id: uuid.UUID = Form(...),
        view_label: str = Form(..., min_length=1, max_length=128),
        reference_description: str | None = Form(None, max_length=2000),
        effective_date: date | None = Form(None),
        user: models.User = Depends(require_permission("golden_samples:manage")),
        db: Session = Depends(get_db)):
    _require_golden_manager(user)
    part = _get_part(db, part_id)
    revision = (db.query(models.PartRevision)
                .filter_by(id=part_revision_id, part_id=part.id).first())
    if not revision:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Part revision does not belong to this part",
                       {"fields": {"part_revision_id": ["not found for part"]}})
    view = view_label.strip()
    if not view:
        raise ApiError(422, "VALIDATION_ERROR", "View label is required",
                       {"fields": {"view_label": ["required"]}})
    content, ext = _validate_image(file)
    sample_id = uuid.uuid4()
    object_key = f"golden-samples/{part.id}/{sample_id}.{ext}"
    current_max = (db.query(func.max(GoldenSample.revision_number))
                   .filter(GoldenSample.part_id == part.id,
                           GoldenSample.part_revision_id == revision.id,
                           _same_view(view)).scalar()) or 0
    sample = GoldenSample(
        id=sample_id, part_id=part.id, part_revision_id=revision.id,
        view_label=view, revision_number=current_max + 1,
        reference_description=(reference_description or "").strip() or None,
        status="DRAFT", effective_date=effective_date,
        object_key=object_key,
        original_filename=os.path.basename(file.filename or "")[:255] or None,
        content_type=file.content_type, size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(), created_by=user.id)
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    db.add(sample)
    audit(db, user, "GOLDEN_SAMPLE_CREATED", "golden_sample", sample.id,
          after={"part_number": part.part_number,
                 "part_revision_code": revision.revision_code,
                 "view_label": view, "revision_number": sample.revision_number,
                 "status": "DRAFT", "sha256": sample.sha256})
    db.commit()
    db.refresh(sample)
    response.headers["Location"] = f"/api/v1/golden-samples/{sample.id}"
    return _out(db, sample)


@router.get("/parts/{part_id}/golden-samples", response_model=GoldenSampleListOut)
def list_golden_samples(
        part_id: uuid.UUID,
        part_revision_id: uuid.UUID | None = None,
        status: str | None = Query(None),
        user: models.User = Depends(require_permission("golden_samples:read")),
        db: Session = Depends(get_db)):
    part = _get_part(db, part_id)
    query = db.query(GoldenSample).filter_by(part_id=part.id)
    if part_revision_id:
        query = query.filter_by(part_revision_id=part_revision_id)
    if status:
        if status not in ("DRAFT", "APPROVED", "SUPERSEDED"):
            raise ApiError(422, "VALIDATION_ERROR", "Unknown status",
                           {"fields": {"status": ["invalid"]}})
        query = query.filter_by(status=status)
    rows = (query.order_by(GoldenSample.view_label,
                           GoldenSample.revision_number.desc()).all())
    if not _is_quality(user):
        rows = [r for r in rows if _is_effective(r)]
    return {"data": _out_many(db, rows), "total": len(rows)}


@router.get("/parts/{part_id}/golden-samples/effective",
            response_model=GoldenSampleListOut)
def effective_golden_samples(
        part_id: uuid.UUID,
        part_revision_id: uuid.UUID = Query(...),
        user: models.User = Depends(require_permission("golden_samples:read")),
        db: Session = Depends(get_db)):
    """The comparison set: approved + effective samples (all views) for one
    part revision. Drafts and superseded revisions are never returned."""
    part = _get_part(db, part_id)
    rows = (db.query(GoldenSample)
            .filter_by(part_id=part.id, part_revision_id=part_revision_id,
                       status="APPROVED")
            .order_by(GoldenSample.view_label).all())
    rows = [r for r in rows if _is_effective(r)]
    return {"data": _out_many(db, rows), "total": len(rows),
            "visual_aid_only": True}


@router.get("/golden-samples/{sample_id}", response_model=GoldenSampleOut)
def get_golden_sample(
        sample_id: uuid.UUID,
        user: models.User = Depends(require_permission("golden_samples:read")),
        db: Session = Depends(get_db)):
    return _out(db, _visible_sample(db, user, sample_id))


@router.get("/golden-samples/{sample_id}/history",
            response_model=GoldenSampleListOut)
def golden_sample_history(
        sample_id: uuid.UUID,
        user: models.User = Depends(require_permission("golden_samples:read")),
        db: Session = Depends(get_db)):
    _require_quality(user)
    s = _get_sample(db, sample_id)
    rows = (db.query(GoldenSample)
            .filter(GoldenSample.part_id == s.part_id,
                    GoldenSample.part_revision_id == s.part_revision_id,
                    _same_view(s.view_label))
            .order_by(GoldenSample.revision_number.desc()).all())
    return {"data": _out_many(db, rows), "total": len(rows)}


@router.get("/golden-samples/{sample_id}/content",
            responses={200: {"content": {"image/jpeg": {
                "schema": {"type": "string", "format": "binary"}}}}})
def golden_sample_content(
        sample_id: uuid.UUID,
        user: models.User = Depends(require_permission("golden_samples:read")),
        db: Session = Depends(get_db)):
    s = _visible_sample(db, user, sample_id)
    path = storage_path(s.object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Golden sample file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    if s.sha256 and hashlib.sha256(content).hexdigest() != s.sha256:
        raise ApiError(500, "PHOTO_INTEGRITY_ERROR",
                       "Golden sample does not match its recorded "
                       "sha256; contact Quality")
    return Response(content=content, media_type=s.content_type,
                    headers={"Content-Disposition":
                             f'inline; filename="golden-{s.id}"',
                             "X-Content-Type-Options": "nosniff",
                             "X-Golden-Revision": str(s.revision_number)})


class GoldenPatch(RequestModel):  # extra=forbid
    view_label: str | None = Field(None, min_length=1, max_length=128)
    reference_description: str | None = Field(None, max_length=2000)
    effective_date: date | None = None


@router.patch("/golden-samples/{sample_id}", response_model=GoldenSampleOut)
def patch_golden_sample(
        sample_id: uuid.UUID, body: GoldenPatch,
        user: models.User = Depends(require_permission("golden_samples:manage")),
        db: Session = Depends(get_db)):
    _require_golden_manager(user)
    s = _get_sample(db, sample_id)
    if s.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Only DRAFT golden samples can be edited; this one is "
                       f"{s.status}. Upload a new revision instead.")
    changes = body.model_dump(exclude_unset=True)
    if "view_label" in changes:
        view = (changes["view_label"] or "").strip()
        if not view:
            raise ApiError(422, "VALIDATION_ERROR", "View label is required",
                           {"fields": {"view_label": ["required"]}})
        if view != s.view_label:
            clash = (db.query(GoldenSample)
                     .filter(GoldenSample.part_id == s.part_id,
                             GoldenSample.part_revision_id
                             == s.part_revision_id,
                             _same_view(view),
                             GoldenSample.revision_number
                             == s.revision_number,
                             GoldenSample.id != s.id).first())
            if clash:
                raise ApiError(409, "CONFLICT",
                               "That view already has this revision number; "
                               "upload the photo under the new view instead")
            s.view_label = view
    if "reference_description" in changes:
        s.reference_description = (changes["reference_description"] or "").strip() or None
    if "effective_date" in changes:
        s.effective_date = changes["effective_date"]
    s.version += 1
    audit(db, user, "GOLDEN_SAMPLE_UPDATED", "golden_sample", s.id,
          after={k: str(v) for k, v in changes.items()})
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GOLDEN_UPDATED", "golden_sample", s.id)
    db.commit()
    db.refresh(s)
    return _out(db, s)


@router.delete("/golden-samples/{sample_id}", response_model=GoldenMessageOut)
def delete_golden_sample(
        sample_id: uuid.UUID,
        user: models.User = Depends(require_permission("golden_samples:manage")),
        db: Session = Depends(get_db)):
    _require_golden_manager(user)
    s = _get_sample(db, sample_id)
    if s.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Approved/superseded golden samples are history and "
                       "cannot be deleted; supersede instead")
    path = storage_path(s.object_key)
    audit(db, user, "GOLDEN_SAMPLE_DRAFT_DELETED", "golden_sample", s.id,
          after={"revision_number": s.revision_number,
                 "view_label": s.view_label})
    # Enqueue BEFORE delete so the worker archives any stale
    # current AI doc for this sample (extractor then finds none).
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GOLDEN_DELETED", "golden_sample", s.id)
    db.delete(s)
    db.commit()
    if os.path.exists(path):
        os.remove(path)
    return {"message": "Draft golden sample deleted"}


# ---------------- approval workflow ----------------
class ApproveBody(RequestModel):  # extra=forbid
    effective_date: date | None = None
    note: str | None = Field(None, max_length=2000)


@router.post("/golden-samples/{sample_id}/approve",
             response_model=GoldenSampleOut)
def approve_golden_sample(
        sample_id: uuid.UUID, body: ApproveBody | None = None,
        user: models.User = Depends(require_permission("golden_samples:manage")),
        db: Session = Depends(get_db)):
    _require_golden_manager(user)
    s = _get_sample(db, sample_id)
    if s.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Only a DRAFT golden sample can be approved; this "
                       f"one is {s.status}")
    # DEF-005 four-eyes: the uploader can never approve their own
    # master reference — a different Quality Engineer / Manager must.
    # No setting bypasses this, mirroring separation of duties for
    # quality master data.
    if s.created_by == user.id:
        raise ApiError(403, "FORBIDDEN",
                       "Four-eyes rule: the uploader cannot approve their "
                       "own golden sample; a different Quality Manager "
                       "must approve it")
    effective = (body.effective_date if body and body.effective_date
                 else s.effective_date) or today_ist()
    if effective > today_ist():
        # Approval takes effect on approval so the previous revision is
        # superseded atomically; a future-dated switch-over is not scheduled
        # (documented limitation — approve on the effective date).
        raise ApiError(422, "VALIDATION_ERROR",
                       "Effective date cannot be in the future; approve on "
                       "the effective date so supersession stays atomic",
                       {"fields": {"effective_date": ["in the future"]}})
    previous = (db.query(GoldenSample)
                .filter(GoldenSample.part_id == s.part_id,
                        GoldenSample.part_revision_id == s.part_revision_id,
                        _same_view(s.view_label),
                        GoldenSample.status == "APPROVED",
                        GoldenSample.id != s.id).all())
    now = utcnow()
    for old in previous:
        old.status = "SUPERSEDED"
        old.superseded_by_id = s.id
        old.superseded_at = now
        old.supersede_reason = (body.note if body and body.note
                                else f"Superseded by revision {s.revision_number}")
        old.version += 1
        audit(db, user, "GOLDEN_SAMPLE_SUPERSEDED", "golden_sample", old.id,
              before={"status": "APPROVED",
                      "revision_number": old.revision_number},
              after={"status": "SUPERSEDED",
                     "superseded_by_revision": s.revision_number})
    s.status = "APPROVED"
    s.effective_date = effective
    s.approved_by = user.id
    s.approved_at = now
    s.version += 1
    audit(db, user, "GOLDEN_SAMPLE_APPROVED", "golden_sample", s.id,
          before={"status": "DRAFT"},
          after={"status": "APPROVED", "revision_number": s.revision_number,
                 "view_label": s.view_label,
                 "effective_date": effective.isoformat(),
                 "superseded_revision_numbers":
                     [o.revision_number for o in previous]})
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GOLDEN_APPROVED", "golden_sample", s.id)
    for _old in previous:
        _ai_enqueue(db, "GOLDEN_SUPERSEDED", "golden_sample", _old.id)
    db.commit()
    db.refresh(s)
    return _out(db, s)


class SupersedeBody(RequestModel):  # extra=forbid
    reason: str | None = Field(None, max_length=2000)


@router.post("/golden-samples/{sample_id}/supersede",
             response_model=GoldenSampleOut)
def supersede_golden_sample(
        sample_id: uuid.UUID, body: SupersedeBody | None = None,
        user: models.User = Depends(require_permission("golden_samples:manage")),
        db: Session = Depends(get_db)):
    """Retire an approved sample without a replacement (no reference is then
    served for that view until a new revision is approved)."""
    _require_golden_manager(user)
    s = _get_sample(db, sample_id)
    if s.status != "APPROVED":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Only an APPROVED golden sample can be superseded; "
                       f"this one is {s.status}")
    s.status = "SUPERSEDED"
    s.superseded_at = utcnow()
    s.superseded_by_id = None
    s.supersede_reason = body.reason if body and body.reason else "Retired by Quality"
    s.version += 1
    audit(db, user, "GOLDEN_SAMPLE_SUPERSEDED", "golden_sample", s.id,
          before={"status": "APPROVED"},
          after={"status": "SUPERSEDED", "reason": s.supersede_reason})
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "GOLDEN_SUPERSEDED", "golden_sample", s.id)
    db.commit()
    db.refresh(s)
    return _out(db, s)


# ---------------- comparison evidence ----------------
def _evidence_out(db: Session, e: GoldenComparisonEvidence,
                  photo=None, _photo_resolved: bool = False) -> dict:
    if not _photo_resolved:
        photo = db.query(models.InspectionPhoto).filter_by(
            id=e.inspection_photo_id).first()
    return {
        "id": str(e.id),
        "inspection_id": str(e.inspection_id),
        "inspection_photo_id": str(e.inspection_photo_id),
        "photo_type": photo.photo_type if photo else None,
        "photo_sha256": photo.sha256 if photo else None,
        "photo_content_url": f"/api/v1/photos/{e.inspection_photo_id}/content",
        "golden_sample_id": str(e.golden_sample_id),
        "golden_revision_number": e.golden_revision_number,
        "golden_content_url": f"/api/v1/golden-samples/{e.golden_sample_id}/content",
        "view_label": e.view_label,
        "part_id": str(e.part_id),
        "part_revision_id": str(e.part_revision_id),
        "machine_id": str(e.machine_id),
        "captured_by": str(e.captured_by),
        "overlay_settings": e.overlay_settings or {},
        "created_at": utc_iso(e.created_at),
        "visual_aid_only": True,
    }


def _visible_inspection(db: Session, user: models.User,
                        inspection_id: uuid.UUID) -> models.Inspection:
    insp = db.query(models.Inspection).filter_by(id=inspection_id).first()
    perms = user_permissions(user)
    visible = insp and (insp.inspector_id == user.id
                        or "inspections:review" in perms
                        or "review_queue:read" in perms)
    if not visible:
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    return insp


@router.post("/inspections/{inspection_id}/golden-comparison-evidence",
             status_code=201, response_model=GoldenEvidenceOut)
def create_comparison_evidence(
        inspection_id: uuid.UUID, response: Response,
        file: UploadFile = File(...),
        golden_sample_id: uuid.UUID = Form(...),
        overlay_settings: str | None = Form(None),
        caption: str | None = Form(None, max_length=255),
        user: models.User = Depends(require_permission("photos:upload")),
        db: Session = Depends(get_db)):
    """Save the ORIGINAL captured photo as inspection evidence and record
    which golden revision was overlaid. The reference is never composited
    into the capture; capture bytes are stored with EXIF/GPS/metadata
    stripped on ingest (SEC-FPA-014), pixels otherwise unmodified."""
    insp = _visible_inspection(db, user, inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can upload evidence")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Evidence can only be added to DRAFT inspections")
    sample = db.query(GoldenSample).filter_by(id=golden_sample_id).first()
    if not sample or not _is_effective(sample):
        raise ApiError(422, "VALIDATION_ERROR",
                       "Golden sample is not approved and effective",
                       {"fields": {"golden_sample_id": ["not approved/effective"]}})
    if sample.part_revision_id != insp.part_revision_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Golden sample is for a different part revision than "
                       "this inspection",
                       {"fields": {"golden_sample_id": ["part revision mismatch"]}})
    overlay: dict = {}
    if overlay_settings:
        try:
            overlay = json.loads(overlay_settings)
        except (ValueError, TypeError):
            raise ApiError(422, "VALIDATION_ERROR",
                           "overlay_settings must be a JSON object",
                           {"fields": {"overlay_settings": ["invalid JSON"]}})
        if not isinstance(overlay, dict):
            raise ApiError(422, "VALIDATION_ERROR",
                           "overlay_settings must be a JSON object",
                           {"fields": {"overlay_settings": ["not an object"]}})
        # Known overlay fields are traceability numbers with the same
        # bounds the mobile controls enforce. Non-numeric values (str,
        # bool, list, NaN/Infinity from lenient JSON) must be a 422,
        # never a 500 from float() or garbage stored in the evidence.
        for field, lo, hi in (("opacity_percent", 10, 90),
                              ("zoom", 0.5, 3),
                              ("rotation_deg", -180, 180),
                              ("offset_x", -200, 200),
                              ("offset_y", -200, 200)):
            value = overlay.get(field)
            if value is None:
                continue
            if (isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or not (lo <= value <= hi)):
                raise ApiError(
                    422, "VALIDATION_ERROR",
                    f"Overlay {field} must be a number between "
                    f"{lo} and {hi}",
                    {"fields": {f"overlay_settings.{field}":
                                [f"out of range {lo}-{hi}"]}})
    content, ext = _validate_image(file)
    photo_id = uuid.uuid4()
    object_key = f"inspections/{insp.id}/{photo_id}.{ext}"
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    photo = models.InspectionPhoto(
        id=photo_id, inspection_id=insp.id, checkpoint_id=None,
        photo_type="GOLDEN_COMPARISON", object_key=object_key,
        content_type=file.content_type, size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(), upload_status="READY",
        caption=caption, captured_at=utcnow(), finalized_at=utcnow(),
        uploaded_by=user.id)
    db.add(photo)
    db.flush()
    evidence = GoldenComparisonEvidence(
        inspection_id=insp.id, inspection_photo_id=photo.id,
        golden_sample_id=sample.id,
        golden_revision_number=sample.revision_number,
        view_label=sample.view_label, part_id=sample.part_id,
        part_revision_id=insp.part_revision_id, machine_id=insp.machine_id,
        captured_by=user.id, overlay_settings=overlay)
    db.add(evidence)
    audit(db, user, "GOLDEN_COMPARISON_EVIDENCE_CAPTURED", "inspection",
          insp.id,
          after={"photo_id": str(photo.id),
                 "golden_sample_id": str(sample.id),
                 "golden_revision_number": sample.revision_number,
                 "view_label": sample.view_label,
                 "machine_id": str(insp.machine_id),
                 "part_revision_id": str(insp.part_revision_id)})
    db.commit()
    db.refresh(evidence)
    response.headers["Location"] = (
        f"/api/v1/inspections/{insp.id}/golden-comparison-evidence")
    return _evidence_out(db, evidence)


@router.get("/inspections/{inspection_id}/golden-comparison-evidence",
            response_model=GoldenEvidenceListOut)
def list_comparison_evidence(
        inspection_id: uuid.UUID,
        user: models.User = Depends(require_permission("inspections:read")),
        db: Session = Depends(get_db)):
    insp = _visible_inspection(db, user, inspection_id)
    rows = (db.query(GoldenComparisonEvidence)
            .filter_by(inspection_id=insp.id)
            .order_by(GoldenComparisonEvidence.created_at).all())
    # One batched photo lookup instead of one query per evidence row.
    photos = {}
    if rows:
        photos = {p.id: p for p in db.query(
            models.InspectionPhoto.id, models.InspectionPhoto.photo_type,
            models.InspectionPhoto.sha256).filter(
                models.InspectionPhoto.id.in_(
                    {r.inspection_photo_id for r in rows})).all()}
    return {"data": [_evidence_out(db, r, photo=photos.get(
        r.inspection_photo_id), _photo_resolved=True) for r in rows],
        "total": len(rows)}
