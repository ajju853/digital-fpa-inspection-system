import hashlib
import io
import math
import os
import re
import uuid

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import ApiError, get_current_user, require_permission
from .security import escape_like, parse_qr_payload, qr_payload
from .schemas import utc_iso
from .serializers import (area_out, checkpoint_version_out, grade_out,
                          machine_out, part_out,
                          prefetch_area_machine_counts,
                          prefetch_grade_photos, prefetch_machine_qr_codes,
                          published_template_versions,
                          resolve_template_version,
                          template_version_load_options, template_version_out)
from .services import audit, is_placeholder_label, is_production_env, utcnow
from .upload_validation import InvalidImageError, sanitize_image_bytes

router = APIRouter(tags=["master"])
settings = get_settings()


def storage_path(object_key: str) -> str:
    """Resolve an object key inside the storage root, or refuse.

    Object keys are server-minted (UUID/sha based), but a key that
    ever carries user-influenced segments (e.g. a grade code) or a
    tampered DB row must never resolve outside STORAGE_DIR — that
    would turn an evidence download/delete into arbitrary file
    read/delete. Backslashes are separators too (Windows hosts)."""
    root = os.path.realpath(settings.storage_dir)
    key = str(object_key or "").replace("\\", "/")
    if key.startswith("/") or (len(key) > 1 and key[1] == ":"):
        raise ValueError("object key escapes storage root")
    path = os.path.realpath(os.path.join(root, key))
    # path == root is an empty/dot key: resolving to the storage
    # directory itself turned downloads into IsADirectoryError 500s
    # and deletes into attempts on the root. A real object key always
    # names a file below the root.
    if path == root or not path.startswith(root + os.sep):
        raise ValueError("object key escapes storage root")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


# ---------------- Areas & machines ----------------
@router.get("/production-areas", response_model=list[schemas.AreaOut])
def list_areas(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    areas = db.query(models.ProductionArea).order_by(models.ProductionArea.sort_order).all()
    # E2E-BUG-1: machine_count must count ACTIVE machines only — deactivated
    # machines inflated the area counts shown in mobile/web (29 became 30).
    counts = dict(db.query(models.Machine.area_id, func.count(models.Machine.id))
                  .filter(models.Machine.deleted_at.is_(None),
                          models.Machine.is_active.is_(True))
                  .group_by(models.Machine.area_id).all())
    return [area_out(a, counts.get(a.id, 0)) for a in areas]


@router.get("/machines", response_model=schemas.PageOut)
def list_machines(page: int = Query(1, ge=1, le=100000), page_size: int = Query(50, ge=1, le=200),
                  limit: int | None = Query(None, ge=1, le=200),
                  area_id: uuid.UUID | None = None, q: str | None = None,
                  is_active: bool | None = None,
                  user: models.User = Depends(require_permission("machines:read")),
                  db: Session = Depends(get_db)):
    query = (db.query(models.Machine).options(joinedload(models.Machine.area))
             .filter(models.Machine.deleted_at.is_(None)))
    if area_id:
        query = query.filter(models.Machine.area_id == area_id)
    if is_active is not None:
        query = query.filter(models.Machine.is_active.is_(is_active))
    if q:
        like = f"%{escape_like(q)}%"
        query = query.filter((models.Machine.code.ilike(like, escape="\\")) |
                             (models.Machine.name.ilike(like, escape="\\")))
    if limit is not None:  # alias, see docs/API-PAGINATION.md
        page_size = limit
    total = query.count()
    rows = (query.order_by(models.Machine.code)
            .offset((page - 1) * page_size).limit(page_size).all())
    # Batch the per-machine QR lookup + per-area counts machine_out
    # needs (was 1 QR query per row, up to page_size=200).
    prefetch_machine_qr_codes(db, [m.id for m in rows])
    prefetch_area_machine_counts(db, [m.area_id for m in rows])
    return {"data": [machine_out(db, m, include_qr=True, viewer=user) for m in rows],
            "total": total, "page": page, "page_size": page_size}


@router.post("/machines", response_model=schemas.MachineOut, status_code=201)
def create_machine(body: schemas.MachineCreate, response: Response,
                   user: models.User = Depends(require_permission("machines:manage")),
                   db: Session = Depends(get_db)):
    if not db.query(models.ProductionArea).filter_by(id=body.area_id).first():
        raise ApiError(422, "VALIDATION_ERROR", "Unknown production area",
                       {"fields": {"area_id": ["not found"]}})
    # Case-insensitive like template code / username / gauge code:
    # "ASM-01" and "asm-01" must not coexist as look-alike machines.
    if db.query(models.Machine).filter(
            func.lower(models.Machine.code) == body.code.lower()).first():
        raise ApiError(422, "VALIDATION_ERROR", "Machine code already exists",
                       {"fields": {"code": ["duplicate"]}})
    m = models.Machine(area_id=body.area_id, code=body.code, name=body.name,
                       description=body.description)
    db.add(m)
    db.flush()
    db.add(models.MachineQrCode(machine_id=m.id, payload_token=uuid.uuid4(),
                                status="ACTIVE", issued_by=user.id))
    audit(db, user, "MACHINE_CREATED", "machine", m.id, after={"code": m.code})
    db.commit()
    db.refresh(m)
    response.headers["Location"] = f"/api/v1/machines/{m.id}"
    return machine_out(db, m, include_qr=True, viewer=user)


@router.get("/machines/{machine_id}", response_model=schemas.MachineOut)
def get_machine(machine_id: uuid.UUID,
                user: models.User = Depends(require_permission("machines:read")),
                db: Session = Depends(get_db)):
    m = (db.query(models.Machine).options(joinedload(models.Machine.area))
         .filter(models.Machine.id == machine_id, models.Machine.deleted_at.is_(None)).first())
    if not m:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    return machine_out(db, m, include_qr=True, viewer=user)


@router.patch("/machines/{machine_id}", response_model=schemas.MachineOut)
def patch_machine(machine_id: uuid.UUID, body: schemas.MachinePatch,
                  user: models.User = Depends(require_permission("machines:manage")),
                  db: Session = Depends(get_db)):
    m = (db.query(models.Machine)
         .filter(models.Machine.id == machine_id,
                 models.Machine.deleted_at.is_(None)).first())
    if not m:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    updates = body.model_dump(exclude_unset=True)
    for field in ("name", "is_active", "area_id"):
        if field in updates and updates[field] is None:
            raise ApiError(422, "VALIDATION_ERROR", f"{field} cannot be null",
                           {"fields": {field: ["cannot be null"]}})
    if updates.get("area_id") and not db.query(models.ProductionArea).filter_by(
            id=updates["area_id"]).first():
        raise ApiError(422, "VALIDATION_ERROR", "Unknown production area",
                       {"fields": {"area_id": ["not found"]}})
    before = {"name": m.name, "is_active": m.is_active}
    for field, value in updates.items():
        setattr(m, field, value)
    m.version += 1
    audit(db, user, "MACHINE_UPDATED", "machine", m.id, before=before,
          after=body.model_dump(exclude_unset=True, mode="json"))
    db.commit()
    db.refresh(m)
    return machine_out(db, m, include_qr=True, viewer=user)


@router.delete("/machines/{machine_id}", response_model=schemas.MachineOut)
def delete_machine(machine_id: uuid.UUID,
                   user: models.User = Depends(require_permission("machines:manage")),
                   db: Session = Depends(get_db)):
    m = db.query(models.Machine).filter(models.Machine.id == machine_id).first()
    if not m:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    m.deleted_at = utcnow()
    m.is_active = False
    audit(db, user, "MACHINE_DELETED", "machine", m.id)
    db.commit()
    db.refresh(m)
    # Standardized with user deactivate: return the updated object
    # (message kept for backward compatibility).
    return {**machine_out(db, m, include_qr=True, viewer=user),
            "message": "Machine deactivated (soft delete; history preserved)"}


@router.post("/machines/{machine_id}/qr-codes", response_model=schemas.MachineOut)
def replace_qr(machine_id: uuid.UUID,
               user: models.User = Depends(require_permission("qr_labels:manage")),
               db: Session = Depends(get_db)):
    m = db.query(models.Machine).filter(models.Machine.id == machine_id).first()
    if not m or m.deleted_at:
        # A soft-deleted machine must not mint a fresh QR label.
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    db.query(models.MachineQrCode).filter_by(machine_id=m.id, status="ACTIVE").update(
        {"status": "REPLACED", "revoked_at": utcnow(), "revoke_reason": "replaced"})
    db.add(models.MachineQrCode(machine_id=m.id, payload_token=uuid.uuid4(),
                                status="ACTIVE", issued_by=user.id))
    audit(db, user, "MACHINE_QR_REPLACED", "machine", m.id)
    db.commit()
    db.refresh(m)
    return machine_out(db, m, include_qr=True, viewer=user)


@router.post("/machines/{machine_id}/qr-codes/{qr_id}/revoke", response_model=schemas.MessageOut)
def revoke_qr(machine_id: uuid.UUID, qr_id: uuid.UUID,
              user: models.User = Depends(require_permission("qr_labels:manage")),
              db: Session = Depends(get_db)):
    # GAP-C2: qr_id is the MachineQrCode row id exposed as MachineOut.qr_id.
    # The payload token (the UUID inside qr_payload, the only identifier
    # older clients could see) is also accepted so revoke stays reachable
    # from a scanned/printed label.
    qr = (db.query(models.MachineQrCode)
          .filter(models.MachineQrCode.machine_id == machine_id,
                  or_(models.MachineQrCode.id == qr_id,
                      models.MachineQrCode.payload_token == qr_id))
          .first())
    if not qr:
        raise ApiError(404, "NOT_FOUND", "QR code not found")
    qr.status = "REVOKED"
    qr.revoked_at = utcnow()
    audit(db, user, "MACHINE_QR_REVOKED", "machine", machine_id)
    db.commit()
    return {"message": "QR code revoked"}


@router.post("/machines/qr/validate", response_model=schemas.QrValidateResponse)
def validate_qr(body: schemas.QrValidateRequest,
                user: models.User = Depends(require_permission("inspections:create")),
                db: Session = Depends(get_db)):
    token = parse_qr_payload(body.qr_payload)
    if token is None:
        raise ApiError(422, "VALIDATION_ERROR", "Malformed QR payload",
                       {"fields": {"qr_payload": ["invalid format or checksum"]}})
    qr = (db.query(models.MachineQrCode)
          .options(joinedload(models.MachineQrCode.machine).joinedload(models.Machine.area))
          .filter_by(payload_token=token, status="ACTIVE").first())
    if not qr or not qr.machine.is_active or qr.machine.deleted_at:
        audit(db, user, "MACHINE_QR_INVALID", "machine", qr.machine_id if qr else None)
        db.commit()
        raise ApiError(404, "NOT_FOUND", "Machine QR not recognized")
    machine = qr.machine
    tv = resolve_template_version(db, machine)
    last = (db.query(models.Inspection)
            .filter(models.Inspection.machine_id == machine.id,
                    models.Inspection.submitted_at.is_not(None))
            .order_by(models.Inspection.submitted_at.desc()).first())
    return {"machine": machine_out(db, machine, include_qr=True, viewer=user),
            "applicable_template": ({"template_id": str(tv.template_id),
                                     "template_version_id": str(tv.id),
                                     "version_number": tv.version_number} if tv else None),
            "last_inspection": ({"inspection_number": last.inspection_number,
                                 "status": last.status,
                                 "submitted_at": utc_iso(last.submitted_at)} if last else None)}


@router.get("/machines/{machine_id}/qr-label.pdf")
def qr_label_pdf(machine_id: uuid.UUID,
                 user: models.User = Depends(require_permission("qr_labels:manage")),
                 db: Session = Depends(get_db)):
    m = (db.query(models.Machine).options(joinedload(models.Machine.area))
         .filter(models.Machine.id == machine_id).first())
    if not m or m.deleted_at:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    # Newest ACTIVE wins on duplicate rows — same ordering as
    # serializers.machine_out and qr_labels, so all surfaces agree.
    qr = (db.query(models.MachineQrCode)
          .filter_by(machine_id=m.id, status="ACTIVE")
          .order_by(models.MachineQrCode.issued_at.desc(),
                    models.MachineQrCode.created_at.desc(),
                    models.MachineQrCode.id.desc()).first())
    if not qr:
        raise ApiError(404, "NOT_FOUND", "No active QR for machine")
    # Shared renderer draws the actual scannable QR graphic; this
    # endpoint previously printed only the payload text (no QR image).
    from .qr_labels import render_single_label_pdf
    pdf = render_single_label_pdf(m, qr_payload(qr.payload_token))
    audit(db, user, "MACHINE_QR_LABEL_DOWNLOADED", "machine", m.id)
    db.commit()
    # Machine codes are free text: never interpolate one raw into a
    # header (quote/CRLF in a code breaks Content-Disposition).
    safe_code = re.sub(r"[^A-Za-z0-9._-]", "_", m.code) or str(m.id)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'attachment; filename="qr-{safe_code}.pdf"'})


# ---------------- Parts ----------------
@router.get("/parts", response_model=schemas.PageOut)
def list_parts(page: int = Query(1, ge=1, le=100000), page_size: int = Query(50, ge=1, le=200),
               q: str | None = None,
               user: models.User = Depends(require_permission("parts:read")),
               db: Session = Depends(get_db)):
    query = (db.query(models.Part).options(joinedload(models.Part.revisions))
             .filter(models.Part.deleted_at.is_(None)))
    if q:
        like = f"%{escape_like(q)}%"
        query = query.filter((models.Part.part_number.ilike(like, escape="\\")) |
                             (models.Part.name.ilike(like, escape="\\")))
    total = query.count()
    rows = query.order_by(models.Part.part_number).offset((page - 1) * page_size).limit(page_size).all()
    return {"data": [part_out(p) for p in rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/parts", response_model=schemas.PartOut, status_code=201)
def create_part(body: schemas.PartCreate, response: Response,
                user: models.User = Depends(require_permission("parts:manage")),
                db: Session = Depends(get_db)):
    if db.query(models.Part).filter(
            func.lower(models.Part.part_number)
            == body.part_number.lower()).first():
        raise ApiError(422, "VALIDATION_ERROR", "Part number already exists",
                       {"fields": {"part_number": ["duplicate"]}})
    p = models.Part(part_number=body.part_number, name=body.name, description=body.description)
    db.add(p)
    db.flush()
    db.add(models.PartRevision(part_id=p.id, revision_code=body.revision_code, is_current=True))
    audit(db, user, "PART_CREATED", "part", p.id, after={"part_number": p.part_number})
    db.commit()
    db.refresh(p)
    response.headers["Location"] = f"/api/v1/parts/{p.id}"
    return part_out(p)


@router.patch("/parts/{part_id}", response_model=schemas.PartOut)
def patch_part(part_id: uuid.UUID, body: schemas.PartPatch,
               user: models.User = Depends(require_permission("parts:manage")),
               db: Session = Depends(get_db)):
    p = (db.query(models.Part)
         .filter(models.Part.id == part_id,
                 models.Part.deleted_at.is_(None)).first())
    if not p:
        raise ApiError(404, "NOT_FOUND", "Part not found")
    for field in ("name", "is_active"):
        if field in body.model_dump(exclude_unset=True) and getattr(body, field) is None:
            raise ApiError(422, "VALIDATION_ERROR", f"{field} cannot be null",
                           {"fields": {field: ["cannot be null"]}})
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(p, field, value)
    p.version += 1
    audit(db, user, "PART_UPDATED", "part", p.id, after=body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(p)
    return part_out(p)


@router.post("/parts/{part_id}/revisions", response_model=schemas.PartOut, status_code=201)
def create_revision(part_id: uuid.UUID, body: schemas.RevisionCreate,
                    response: Response,
                    user: models.User = Depends(require_permission("parts:manage")),
                    db: Session = Depends(get_db)):
    p = (db.query(models.Part)
         .filter(models.Part.id == part_id,
                 models.Part.deleted_at.is_(None)).first())
    if not p:
        raise ApiError(404, "NOT_FOUND", "Part not found")
    if db.query(models.PartRevision).filter(
            models.PartRevision.part_id == p.id,
            func.lower(models.PartRevision.revision_code)
            == body.revision_code.lower()).first():
        raise ApiError(422, "VALIDATION_ERROR", "Revision already exists",
                       {"fields": {"revision_code": ["duplicate"]}})
    if body.make_current:
        db.query(models.PartRevision).filter_by(part_id=p.id).update({"is_current": False})
    revision = models.PartRevision(part_id=p.id, revision_code=body.revision_code,
                                   is_current=body.make_current, notes=body.notes,
                                   effective_from=body.effective_from)
    db.add(revision)
    db.flush()
    audit(db, user, "PART_REVISION_CREATED", "part", p.id,
          after={"revision_code": body.revision_code})
    db.commit()
    db.refresh(p)
    response.headers["Location"] = f"/api/v1/parts/{p.id}/revisions/{revision.id}"
    return part_out(p)


# ---------------- Templates / checkpoints ----------------
@router.get("/inspection-templates", response_model=list[schemas.TemplateOut])
def list_templates(user: models.User = Depends(require_permission("templates:read")),
                   db: Session = Depends(get_db)):
    templates = (db.query(models.InspectionTemplate)
                 .order_by(models.InspectionTemplate.code).all())
    # One batched published-version query (+ selectin checkpoints)
    # instead of per-template version + checkpoint lazy loads.
    published = published_template_versions(db, [t.id for t in templates])
    return [{"id": t.id, "code": t.code, "name": t.name,
             "description": t.description, "area_id": t.area_id,
             "part_id": t.part_id, "is_active": t.is_active,
             "published_version": (template_version_out(published[t.id])
                                   if t.id in published else None)}
            for t in templates]


@router.post("/inspection-templates", response_model=schemas.TemplateOut, status_code=201)
def create_template(body: schemas.TemplateCreate, response: Response,
                    user: models.User = Depends(require_permission("templates:manage")),
                    db: Session = Depends(get_db)):
    if body.area_id and not db.query(models.ProductionArea).filter_by(id=body.area_id).first():
        raise ApiError(422, "VALIDATION_ERROR", "Unknown production area",
                       {"fields": {"area_id": ["not found"]}})
    if body.part_id and not (db.query(models.Part)
                             .filter(models.Part.id == body.part_id,
                                     models.Part.deleted_at.is_(None))
                             .first()):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown part",
                       {"fields": {"part_id": ["not found"]}})
    if (db.query(models.InspectionTemplate)
            .filter(func.lower(models.InspectionTemplate.code)
                    == body.code.lower()).first()):
        raise ApiError(422, "VALIDATION_ERROR", "Template code already exists",
                       {"fields": {"code": ["duplicate"]}})
    t = models.InspectionTemplate(**body.model_dump())
    db.add(t)
    db.flush()
    audit(db, user, "TEMPLATE_CREATED", "inspection_template", t.id, after={"code": t.code})
    db.commit()
    db.refresh(t)
    response.headers["Location"] = f"/api/v1/inspection-templates/{t.id}"
    return {"id": t.id, "code": t.code, "name": t.name, "description": t.description,
            "area_id": t.area_id, "part_id": t.part_id, "is_active": t.is_active,
            "published_version": None}


@router.get("/inspection-templates/{template_id}/versions",
            response_model=list[schemas.TemplateVersionOut])
def list_template_versions(template_id: uuid.UUID,
                           user: models.User = Depends(require_permission("templates:read")),
                           db: Session = Depends(get_db)):
    if not db.query(models.InspectionTemplate).filter_by(id=template_id).first():
        raise ApiError(404, "NOT_FOUND", "Template not found")
    rows = (db.query(models.InspectionTemplateVersion)
            .options(*template_version_load_options())
            .filter_by(template_id=template_id)
            .order_by(models.InspectionTemplateVersion.version_number).all())
    return [template_version_out(tv) for tv in rows]


@router.post("/inspection-templates/{template_id}/versions",
             response_model=schemas.TemplateVersionOut, status_code=201)
def create_template_version(template_id: uuid.UUID, response: Response,
                            user: models.User = Depends(require_permission("templates:manage")),
                            db: Session = Depends(get_db)):
    t = db.query(models.InspectionTemplate).filter_by(id=template_id).first()
    if not t:
        raise ApiError(404, "NOT_FOUND", "Template not found")
    latest = (db.query(models.InspectionTemplateVersion)
              .filter_by(template_id=t.id)
              .order_by(models.InspectionTemplateVersion.version_number.desc()).first())
    tv = models.InspectionTemplateVersion(
        template_id=t.id, version_number=(latest.version_number + 1 if latest else 1),
        status="DRAFT",
        rule_set=dict(latest.rule_set) if latest else dict(models.DEFAULT_RULE_SET),
        rule_set_version=(latest.rule_set_version + 1 if latest else 1))
    db.add(tv)
    db.flush()
    if latest:  # clone checkpoint definitions
        for cv in latest.checkpoint_versions:
            db.add(models.CheckpointVersion(
                checkpoint_id=cv.checkpoint_id, template_version_id=tv.id,
                label=cv.label, instruction=cv.instruction,
                acceptance_criteria=cv.acceptance_criteria, result_type=cv.result_type,
                is_required=cv.is_required, is_enabled=cv.is_enabled,
                sort_order=cv.sort_order, numeric_min=cv.numeric_min,
                numeric_max=cv.numeric_max, unit=cv.unit,
                select_options=cv.select_options, ng_values=cv.ng_values,
                photo_required=cv.photo_required, config=dict(cv.config or {})))
    audit(db, user, "TEMPLATE_VERSION_CREATED", "inspection_template", t.id,
          after={"version_number": tv.version_number})
    db.commit()
    db.refresh(tv)
    response.headers["Location"] = f"/api/v1/template-versions/{tv.id}"
    return template_version_out(tv)


@router.get("/template-versions/{version_id}", response_model=schemas.TemplateVersionOut)
def get_template_version(version_id: uuid.UUID,
                         user: models.User = Depends(require_permission("templates:read")),
                         db: Session = Depends(get_db)):
    tv = (db.query(models.InspectionTemplateVersion)
          .options(*template_version_load_options())
          .filter_by(id=version_id).first())
    if not tv:
        raise ApiError(404, "NOT_FOUND", "Template version not found")
    return template_version_out(tv)


# Policy vocabularies services.calculate_status actually honours. Values
# outside these were stored verbatim and silently fell back to REVIEW at
# submit (e.g. grade_policy {"A": "APPROVE"} never auto-approved, and
# "IGNORE"/"BLOCK" from older docs never applied), so the QM believed a
# policy was in force that never took effect — same silent-misconfig
# class as the unknown-key rejection below.
_RULE_SET_POLICIES = {
    "ng_policy": ("REVIEW", "REJECT"),
    "required_photo_policy": ("BLOCK", "REVIEW"),
}
_RULE_SET_GRADE_POLICIES = ("PASS", "REVIEW", "REJECT")
_RULE_SET_BARCODE_POLICIES = {
    "invalid_format": ("BLOCK", "REVIEW"),
    "duplicate": ("WARN", "REVIEW", "REJECT"),
}


def _validate_rule_set_values(rule_set: dict) -> None:
    errors: dict[str, list[str]] = {}

    def _check(field: str, value, allowed: tuple) -> None:
        if value not in allowed:
            errors.setdefault(field, []).append(
                f"must be one of {', '.join(allowed)}")

    for field, allowed in _RULE_SET_POLICIES.items():
        if field in rule_set:
            _check(field, rule_set[field], allowed)
    grade_policy = rule_set.get("grade_policy")
    if grade_policy is not None:
        if not isinstance(grade_policy, dict):
            errors.setdefault("grade_policy", []).append("must be an object")
        else:
            for grade, value in grade_policy.items():
                if grade not in ("A", "B", "C"):
                    errors.setdefault("grade_policy", []).append(
                        f"unknown grade key: {grade} (A/B/C only)")
                    continue
                _check(f"grade_policy.{grade}", value,
                       _RULE_SET_GRADE_POLICIES)
    barcode_policy = rule_set.get("barcode_policy")
    if barcode_policy is not None:
        if not isinstance(barcode_policy, dict):
            errors.setdefault("barcode_policy", []).append(
                "must be an object")
        else:
            for key, value in barcode_policy.items():
                allowed = _RULE_SET_BARCODE_POLICIES.get(key)
                if allowed is None:
                    errors.setdefault("barcode_policy", []).append(
                        f"unknown key: {key}")
                else:
                    _check(f"barcode_policy.{key}", value, allowed)
    for field in ("auto_close_approved", "rules_configured"):
        if field in rule_set and not isinstance(rule_set[field], bool):
            errors.setdefault(field, []).append("must be a boolean")
    if errors:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Invalid rule_set policy values",
                       {"fields": errors})


@router.patch("/template-versions/{version_id}", response_model=schemas.TemplateVersionOut)
def patch_template_version(version_id: uuid.UUID, body: schemas.TemplateVersionPatch,
                           user: models.User = Depends(require_permission("templates:manage")),
                           db: Session = Depends(get_db)):
    tv = db.query(models.InspectionTemplateVersion).filter_by(id=version_id).first()
    if not tv:
        raise ApiError(404, "NOT_FOUND", "Template version not found")
    if tv.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Only DRAFT template versions can be edited; create a new version")
    if body.rule_set is not None:
        # Unknown policy keys (typos like "ng_polciy") were stored and
        # silently ignored by services.calculate_status, so the QM
        # believed a policy was in force that never applied. Reject
        # them; underscore-prefixed keys stay allowed as inert
        # metadata annotations (e.g. test-fixture markers).
        unknown = sorted(k for k in body.rule_set
                         if k not in models.DEFAULT_RULE_SET
                         and not str(k).startswith("_"))
        if unknown:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown rule_set keys: {', '.join(unknown)}",
                           {"fields": {"rule_set": [
                               f"unknown keys: {', '.join(unknown)}"]}})
        _validate_rule_set_values(body.rule_set)
        tv.rule_set = body.rule_set
        tv.rule_set_version += 1
    if body.change_note is not None:
        tv.change_note = body.change_note
    audit(db, user, "TEMPLATE_VERSION_UPDATED", "inspection_template", tv.template_id,
          after={"version_number": tv.version_number})
    db.commit()
    db.refresh(tv)
    return template_version_out(tv)


@router.put("/template-versions/{version_id}/checkpoints",
            response_model=schemas.TemplateVersionOut)
def bulk_checkpoints(version_id: uuid.UUID, body: schemas.CheckpointBulkRequest,
                     user: models.User = Depends(require_permission("templates:manage")),
                     db: Session = Depends(get_db)):
    tv = db.query(models.InspectionTemplateVersion).filter_by(id=version_id).first()
    if not tv:
        raise ApiError(404, "NOT_FOUND", "Template version not found")
    if tv.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Only DRAFT template versions can be edited")
    existing = {cv.checkpoint_id: cv for cv in tv.checkpoint_versions}
    if len({i.checkpoint_id for i in body.checkpoints}) != len(body.checkpoints):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate checkpoint in payload",
                       {"fields": {"checkpoints": ["duplicate checkpoint_id"]}})
    # sort_order uniqueness across payload + untouched existing rows
    payload_orders = [i.sort_order for i in body.checkpoints]
    untouched_orders = {cv.sort_order for cid, cv in existing.items()
                        if cid not in {i.checkpoint_id for i in body.checkpoints}}
    if len(set(payload_orders)) != len(payload_orders) or set(payload_orders) & untouched_orders:
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate sort_order",
                       {"fields": {"sort_order": ["duplicate"]}})
    for item in body.checkpoints:
        # exclude_unset: a partial payload ({checkpoint_id, label,
        # sort_order}) must only touch the fields it sent. Previously
        # every omitted field overwrote the stored row with its schema
        # default — instruction/criteria/min/max/unit nulled,
        # photo_required/is_enabled forced false, config wiped.
        # Explicitly sent values (including explicit null for nullable
        # fields) still apply, so full-payload saves are unchanged.
        sent = item.model_dump(exclude_unset=True)
        cv = existing.get(item.checkpoint_id)
        effective_type = sent.get(
            "result_type", cv.result_type if cv is not None else item.result_type)
        if effective_type not in ("PASS_FAIL", "NUMERIC", "TEXT", "SELECT", "GRADE"):
            raise ApiError(422, "VALIDATION_ERROR", "Unknown result_type",
                           {"fields": {"result_type": ["unknown"]}})
        effective_min = sent.get(
            "numeric_min", cv.numeric_min if cv is not None else None)
        effective_max = sent.get(
            "numeric_max", cv.numeric_max if cv is not None else None)
        if (effective_min is not None and effective_max is not None
                and float(effective_min) > float(effective_max)):
            raise ApiError(422, "VALIDATION_ERROR", "numeric_min exceeds numeric_max",
                           {"fields": {"numeric_min": ["greater than numeric_max"]}})
        # Blank labels were accepted via the API (web blocks them): an
        # enabled checkpoint with no label is unconfigured content that
        # inspectors cannot act on. Mirror the web rule server-side.
        effective_label = sent.get(
            "label", cv.label if cv is not None else item.label)
        if not str(effective_label or "").strip():
            raise ApiError(422, "VALIDATION_ERROR", "Checkpoint label is required",
                           {"fields": {"label": ["required"]}})
        # An enabled SELECT checkpoint with no options PASSes any value
        # in the status engine (options check is skipped when empty),
        # so publishing one silently disables that checkpoint's NG
        # detection. Require real, unique options and NG values drawn
        # from them before it can be enabled.
        effective_enabled = sent.get(
            "is_enabled", cv.is_enabled if cv is not None else item.is_enabled)
        if effective_enabled and effective_type == "SELECT":
            options = sent.get(
                "select_options",
                cv.select_options if cv is not None else item.select_options)
            cleaned = [str(o).strip() for o in options] \
                if isinstance(options, list) else []
            if not cleaned or any(not o for o in cleaned) \
                    or len({o.upper() for o in cleaned}) != len(cleaned):
                raise ApiError(
                    422, "VALIDATION_ERROR",
                    "Enabled SELECT checkpoint needs unique, non-blank "
                    "select_options",
                    {"fields": {"select_options": ["required for SELECT"]}})
            ng = sent.get("ng_values",
                          cv.ng_values if cv is not None else item.ng_values)
            if ng:
                allowed = {o.upper() for o in cleaned}
                if any(str(v).strip().upper() not in allowed for v in ng):
                    raise ApiError(
                        422, "VALIDATION_ERROR",
                        "ng_values must be drawn from select_options",
                        {"fields": {"ng_values": ["not in select_options"]}})
        if not db.query(models.Checkpoint).filter_by(id=item.checkpoint_id).first():
            raise ApiError(422, "VALIDATION_ERROR", "Unknown checkpoint",
                           {"fields": {"checkpoint_id": [str(item.checkpoint_id)]}})
        if cv is None:
            cv = models.CheckpointVersion(checkpoint_id=item.checkpoint_id,
                                          template_version_id=tv.id, label=item.label,
                                          sort_order=item.sort_order)
            db.add(cv)
            # New row: schema defaults fill the fields not sent.
            values = item.model_dump()
        else:
            values = sent
        for field, value in values.items():
            if field == "checkpoint_id":
                continue
            if field == "label" and isinstance(value, str):
                value = value.strip()
            if field == "ng_values" and value is None:
                # Review finding: omitting ng_values wiped it to null,
                # silently disabling NG detection for the version.
                # Preserve the existing value; for a new PASS_FAIL row
                # default to ["NG"] (the seeded convention). An
                # explicit null in a full-payload round-trip (web
                # client) keeps this same preserve behaviour.
                if cv.ng_values is None and effective_type == "PASS_FAIL":
                    cv.ng_values = ["NG"]
                continue
            setattr(cv, field, value)
    audit(db, user, "TEMPLATE_CHECKPOINTS_UPDATED", "inspection_template", tv.template_id,
          after={"version_number": tv.version_number, "count": len(body.checkpoints)})
    db.commit()
    db.refresh(tv)
    return template_version_out(tv)


@router.post("/template-versions/{version_id}/publish",
             response_model=schemas.TemplateVersionOut)
def publish_template_version(version_id: uuid.UUID,
                             user: models.User = Depends(require_permission("templates:publish")),
                             db: Session = Depends(get_db)):
    tv = db.query(models.InspectionTemplateVersion).filter_by(id=version_id).first()
    if not tv:
        raise ApiError(404, "NOT_FOUND", "Template version not found")
    if tv.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION", "Only DRAFT versions can be published")
    if is_production_env():
        # Placeholders must never be presented as approved quality
        # criteria: in production a version with enabled placeholder
        # (DEMO/UNAPPROVED/[QE TO CONFIGURE]) checkpoints cannot be
        # published. QE replaces them with real names/limits first.
        placeholders = sorted(
            cv.checkpoint.code for cv in tv.checkpoint_versions
            if cv.is_enabled and cv.checkpoint
            and is_placeholder_label(cv.label))
        if placeholders:
            raise ApiError(
                422, "UNAPPROVED_PLACEHOLDER_CHECKPOINTS",
                "Cannot publish in production: enabled checkpoints are "
                "unapproved placeholders. Quality Engineer must configure "
                "real checkpoint names/limits first.",
                {"placeholder_checkpoints": placeholders})
    # All 20 required checkpoints must be present and enabled before a
    # template version may be published.
    required = [cv for cv in tv.checkpoint_versions if cv.is_required]
    enabled_required = [cv for cv in required if cv.is_enabled]
    if len(enabled_required) < 20 or len(enabled_required) != len(required):
        disabled = sorted(cv.checkpoint.code for cv in required
                          if not cv.is_enabled and cv.checkpoint)
        raise ApiError(422, "VALIDATION_ERROR",
                       "Cannot publish: all 20 required checkpoints must be enabled "
                       f"({len(enabled_required)}/20 enabled)",
                       {"fields": {"checkpoints": [
                           "all 20 required checkpoints must be enabled"]},
                        "enabled_required": len(enabled_required),
                        "required_total": len(required),
                        "disabled_required": disabled})
    # Publish gate: every ENABLED checkpoint must be usable criteria
    # (legacy/imported rows bypass the bulk-save validation):
    # active checkpoint master, non-blank label, SELECT with unique
    # non-blank options (+ NG values drawn from them), NUMERIC with
    # finite ordered bounds.
    invalid_enabled = []
    for cv in tv.checkpoint_versions:
        if not cv.is_enabled:
            continue
        code = cv.checkpoint.code if cv.checkpoint else str(cv.checkpoint_id)
        problems = []
        if cv.checkpoint is None or not cv.checkpoint.is_active:
            problems.append("checkpoint inactive")
        if not str(cv.label or "").strip():
            problems.append("label blank")
        if cv.result_type not in ("PASS_FAIL", "NUMERIC", "TEXT",
                                  "SELECT", "GRADE"):
            problems.append(f"unknown result_type {cv.result_type}")
        elif cv.result_type == "SELECT":
            options = [str(o).strip() for o in (cv.select_options or [])
                       if str(o).strip()] \
                if isinstance(cv.select_options, list) else []
            if not options or len({o.upper() for o in options}) != len(options):
                problems.append("SELECT options missing/duplicate")
            elif cv.ng_values and any(
                    str(v).strip().upper()
                    not in {o.upper() for o in options}
                    for v in cv.ng_values):
                problems.append("ng_values not in select_options")
        elif cv.result_type == "NUMERIC":
            lo, hi = cv.numeric_min, cv.numeric_max
            if lo is None and hi is None:
                problems.append("NUMERIC needs numeric_min and/or numeric_max")
            elif (lo is not None and not math.isfinite(float(lo))) \
                    or (hi is not None and not math.isfinite(float(hi))):
                problems.append("NUMERIC bounds not finite")
            elif lo is not None and hi is not None \
                    and float(lo) > float(hi):
                problems.append("numeric_min exceeds numeric_max")
        if problems:
            invalid_enabled.append(f"{code}: {', '.join(problems)}")
    if invalid_enabled:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "Cannot publish: enabled checkpoints are not valid "
            "criteria: " + "; ".join(invalid_enabled),
            {"fields": {"checkpoints": invalid_enabled}})
    db.query(models.InspectionTemplateVersion).filter_by(
        template_id=tv.template_id, status="PUBLISHED").update({"status": "RETIRED"})
    tv.status = "PUBLISHED"
    tv.published_by = user.id
    tv.published_at = utcnow()
    audit(db, user, "TEMPLATE_VERSION_PUBLISHED", "inspection_template", tv.template_id,
          after={"version_number": tv.version_number})
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "TEMPLATE_PUBLISHED", "template_version", tv.id,
                {"source_id": str(tv.template_id)})
    db.commit()
    db.refresh(tv)
    return template_version_out(tv)


@router.post("/template-versions/{version_id}/retire",
             response_model=schemas.TemplateVersionOut)
def retire_template_version(version_id: uuid.UUID,
                            user: models.User = Depends(require_permission("templates:publish")),
                            db: Session = Depends(get_db)):
    tv = db.query(models.InspectionTemplateVersion).filter_by(id=version_id).first()
    if not tv:
        raise ApiError(404, "NOT_FOUND", "Template version not found")
    if tv.status == "RETIRED":
        raise ApiError(409, "INVALID_STATE_TRANSITION", "Version already retired")
    tv.status = "RETIRED"
    audit(db, user, "TEMPLATE_VERSION_RETIRED", "inspection_template", tv.template_id,
          after={"version_number": tv.version_number})
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "TEMPLATE_RETIRED", "template_version", tv.id,
                {"source_id": str(tv.template_id)})
    db.commit()
    db.refresh(tv)
    return template_version_out(tv)


@router.get("/checkpoints", response_model=list[dict])
def list_checkpoints(user: models.User = Depends(require_permission("checkpoints:read")),
                     db: Session = Depends(get_db)):
    return [{"id": str(cp.id), "code": cp.code, "is_active": cp.is_active}
            for cp in db.query(models.Checkpoint).order_by(models.Checkpoint.code).all()]


# ---------------- Surface grades & reference photos ----------------
@router.get("/surface-grades", response_model=list[schemas.GradeOut])
def list_grades(user: models.User = Depends(require_permission("grades:read")), db: Session = Depends(get_db)):
    grades = (db.query(models.SurfaceGrade)
              .order_by(models.SurfaceGrade.sort_order).all())
    prefetch_grade_photos(db, [g.id for g in grades])
    return [grade_out(db, g) for g in grades]


@router.patch("/surface-grades/{grade_id}", response_model=schemas.GradeOut)
def patch_grade(grade_id: uuid.UUID, body: schemas.GradePatch,
                user: models.User = Depends(require_permission("grades:manage")),
                db: Session = Depends(get_db)):
    g = db.query(models.SurfaceGrade).filter_by(id=grade_id).first()
    if not g:
        raise ApiError(404, "NOT_FOUND", "Grade not found")
    for field in ("label", "is_active"):
        if field in body.model_dump(exclude_unset=True) and getattr(body, field) is None:
            raise ApiError(422, "VALIDATION_ERROR", f"{field} cannot be null",
                           {"fields": {field: ["cannot be null"]}})
    # Blank label was accepted via the API (web requires a label): a
    # grade standard with no label is meaningless to inspectors.
    if body.label is not None and not body.label.strip():
        raise ApiError(422, "VALIDATION_ERROR", "Grade label is required",
                       {"fields": {"label": ["required"]}})
    for field, value in body.model_dump(exclude_unset=True).items():
        if field == "label" and value is not None:
            value = value.strip()
        setattr(g, field, value)
    audit(db, user, "GRADE_UPDATED", "surface_grade", g.id,
          after=body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(g)
    return grade_out(db, g)


@router.post("/surface-grades/{grade_id}/reference-photos", response_model=schemas.GradeOut,
             status_code=201)
def upload_reference_photo(grade_id: uuid.UUID, response: Response,
                           file: UploadFile = File(...),
                           user: models.User = Depends(require_permission("grades:manage")),
                           db: Session = Depends(get_db)):
    g = db.query(models.SurfaceGrade).filter_by(id=grade_id).first()
    if not g:
        raise ApiError(404, "NOT_FOUND", "Grade not found")
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR", "Photo too large",
                       {"fields": {"file": ["exceeds max size"]}})
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(422, "VALIDATION_ERROR", "Only JPEG/PNG/WebP images allowed",
                       {"fields": {"file": ["invalid content type"]}})
    # FPA-QA-011: magic must match the declared type + full decode.
    # SEC-FPA-014: EXIF/GPS/metadata stripped on ingest; the stored
    # bytes (and sha256 below) are the sanitized ones.
    try:
        content = sanitize_image_bytes(content, file.content_type)
    except InvalidImageError:
        raise ApiError(422, "VALIDATION_ERROR", "File content is not a valid image",
                       {"fields": {"file": ["invalid image content"]}})
    sha = hashlib.sha256(content).hexdigest()
    # Identical bytes already active on this grade: idempotent, no
    # duplicate reference row pointing at the same object.
    existing = (db.query(models.ReferencePhoto)
                .filter_by(surface_grade_id=g.id, sha256=sha,
                           is_active=True).first())
    if existing:
        response.headers["Location"] = (
            f"/api/v1/surface-grades/{g.id}/reference-photos/{existing.id}")
        return grade_out(db, g)
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[file.content_type]
    object_key = f"reference/{g.code}/{sha}.{ext}"
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    photo = models.ReferencePhoto(surface_grade_id=g.id, object_key=object_key,
                                  content_type=file.content_type, size_bytes=len(content),
                                  sha256=sha, uploaded_by=user.id)
    db.add(photo)
    db.flush()
    audit(db, user, "REFERENCE_PHOTO_UPLOADED", "surface_grade", g.id,
          after={"photo_id": str(photo.id)})
    db.commit()
    db.refresh(g)
    response.headers["Location"] = (
        f"/api/v1/surface-grades/{g.id}/reference-photos/{photo.id}")
    return grade_out(db, g)


@router.get("/surface-grades/{grade_id}/reference-photos/{photo_id}",
            responses={200: {"content": {"image/png": {
                "schema": {"type": "string", "format": "binary"}}}}})
def download_reference_photo(grade_id: uuid.UUID, photo_id: uuid.UUID,
                             user: models.User = Depends(require_permission("grades:read")),
                             db: Session = Depends(get_db)):
    # The upload Location header has always pointed here, but no GET
    # route existed (405) and grade_out only exposed a raw object_key,
    # so inspectors could never actually view a grade reference.
    p = (db.query(models.ReferencePhoto)
         .filter_by(id=photo_id, surface_grade_id=grade_id,
                    is_active=True).first())
    if not p:
        raise ApiError(404, "NOT_FOUND", "Reference photo not found")
    path = storage_path(p.object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Reference photo file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    if p.sha256 and hashlib.sha256(content).hexdigest() != p.sha256:
        raise ApiError(500, "PHOTO_INTEGRITY_ERROR",
                       "Reference photo does not match its recorded "
                       "sha256; contact Quality")
    return Response(content=content, media_type=p.content_type,
                    headers={"Content-Disposition":
                             f'inline; filename="{p.id}"',
                             "X-Content-Type-Options": "nosniff"})


@router.delete("/surface-grades/{grade_id}/reference-photos/{photo_id}",
               response_model=schemas.MessageOut)
def delete_reference_photo(grade_id: uuid.UUID, photo_id: uuid.UUID,
                           user: models.User = Depends(require_permission("grades:manage")),
                           db: Session = Depends(get_db)):
    # Active-only, like the GET: deleting an already-deactivated
    # photo is a 404, not a silent second 200 + duplicate audit row.
    p = (db.query(models.ReferencePhoto)
         .filter_by(id=photo_id, surface_grade_id=grade_id,
                    is_active=True).first())
    if not p:
        raise ApiError(404, "NOT_FOUND", "Reference photo not found")
    p.is_active = False
    audit(db, user, "REFERENCE_PHOTO_DEACTIVATED", "surface_grade", grade_id,
          after={"photo_id": str(photo_id)})
    object_key = p.object_key
    db.commit()
    # SEC-FPA-028: delete the bytes too, not just the row flag — a
    # deactivated reference must not linger in storage. Object keys are
    # content-addressed (sha256) and may be shared by another grade's
    # still-active photo; only remove when no active row references it.
    still_used = (db.query(models.ReferencePhoto)
                  .filter_by(object_key=object_key, is_active=True).first())
    if not still_used:
        try:
            os.remove(storage_path(object_key))
        except FileNotFoundError:
            pass
    return {"message": "Reference photo deactivated"}
