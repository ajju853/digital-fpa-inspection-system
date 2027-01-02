"""SQM Phase 1 API (/api/v1/sqm): suppliers, ASL, GRN, material lots.

RBAC (blueprint p.7, internal-only V1):
- sqm:read — every internal role incl. STORE_RECEIVER + Admin
  (Administrator view-only on quality).
- sqm:manage — QE/QM (supplier master + ASL mapping).
- sqm:approve_vendor — QM only (status changes + GRN waivers);
  Inspector/QE/Admin can never approve or block a vendor.
- iqc:receive — STORE_RECEIVER/QE/QM create GRN + lots only; the
  receiver cannot decide IQC (SQM-2 enforces received_by !=
  inspector) or approve vendors. Inspector views GRNs, never
  receives. No external supplier login routes exist in V1.

Mutating routes check permission manually so a denied attempt is
audit-logged (SQM_DENIED) before the 403.
"""
import hashlib
import math
import os
import re
import uuid
from datetime import date, datetime
from decimal import Decimal

from fastapi import (APIRouter, Depends, File, Form, Query, Response,
                     UploadFile)
from pydantic import Field, field_validator
from sqlalchemy.orm import Session

from . import models
from . import sqm_service as svc
from .config import get_settings
from .database import get_db
from .deps import (ApiError, get_current_user, require_permission,
                   user_permissions)
from .qr_labels import render_lot_label_pdf
from .routers_master import storage_path
from .schemas import RequestModel
from .security import safe_download_filename
from .services import audit
from .upload_validation import (InvalidUploadError,
                                sanitize_image_bytes,
                                validate_pdf_bytes)

router = APIRouter(prefix="/sqm", tags=["sqm"])
settings = get_settings()

COA_TYPES = {"application/pdf": "pdf", "image/jpeg": "jpg",
             "image/png": "png"}


def _validate_supplier_email(value):
    # Same contract as user email (schemas._validate_user_email):
    # blank means none; a non-blank value must look like a mailbox,
    # never stored verbatim ("nope" was accepted and would silently
    # break SCAR/supplier notifications).
    if value is None:
        return None
    value = value.strip().lower()
    if not value:
        return None
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("must be a valid email address")
    return value


class SupplierIn(RequestModel):
    legal_name: str = Field(min_length=1, max_length=255)
    contact_person: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=2000)
    gst_or_tax_id: str | None = Field(default=None, max_length=32)
    # Declared so a forged score/status reaches the service guard
    # and fails loudly (422) instead of a generic schema error.
    cached_score: float | None = None
    quality_tier: str | None = None
    external_portal_enabled: bool | None = None
    approval_status: str | None = None
    supplier_code: str | None = None

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        return _validate_supplier_email(value)


class SupplierPatch(RequestModel):
    version: int
    legal_name: str | None = Field(default=None, max_length=255)
    contact_person: str | None = Field(default=None, max_length=128)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=2000)
    gst_or_tax_id: str | None = Field(default=None, max_length=32)
    cached_score: float | None = None
    quality_tier: str | None = None
    external_portal_enabled: bool | None = None
    approval_status: str | None = None
    supplier_code: str | None = None

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        return _validate_supplier_email(value)


class SupplierStatusIn(RequestModel):
    approval_status: str = Field(min_length=1, max_length=32)
    remarks: str = Field(min_length=1, max_length=2000)
    # Optimistic-lock version is mandatory for a QM status decision.
    version: int


class MaterialIn(RequestModel):
    part_id: uuid.UUID
    part_revision_id: uuid.UUID | None = None
    material_category: str = Field(min_length=1, max_length=32)
    supplier_part_code: str | None = Field(default=None, max_length=64)
    inspection_mode: str | None = Field(default=None, max_length=32)
    iqc_template_id: uuid.UUID | None = None
    is_primary: bool = False
    approval_status: str | None = Field(default=None, max_length=32)
    valid_until: date | None = None


class MaterialRestoreIn(RequestModel):
    approval_status: str | None = Field(default=None, max_length=32)


class GrnLineIn(RequestModel):
    part_id: uuid.UUID
    part_revision_id: uuid.UUID | None = None
    material_category: str = Field(min_length=1, max_length=32)
    supplier_batch_no: str = Field(min_length=1, max_length=128)
    qty_received: Decimal = Field(gt=0)
    unit: str | None = Field(default=None, max_length=16)
    mfg_date: date | None = None
    expiry_date: date | None = None
    storage_bin: str | None = Field(default=None, max_length=64)


class GrnIn(RequestModel):
    client_event_id: str = Field(min_length=1, max_length=128)
    supplier_id: uuid.UUID
    invoice_no: str | None = Field(default=None, max_length=64)
    po_no: str | None = Field(default=None, max_length=64)
    received_at: datetime | None = None
    remarks: str | None = Field(default=None, max_length=2000)
    waiver_reason: str | None = Field(default=None, max_length=2000)
    lines: list[GrnLineIn] = Field(min_length=1, max_length=100)


def _require(db, user, permission, action, entity_type="supplier",
             entity_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, entity_type, entity_id,
                 f"missing_permission:{permission}", 403, "FORBIDDEN",
                 f"Missing permission: {permission}")


# ---------------- suppliers ----------------

@router.get("/suppliers", response_model=dict)
def list_suppliers(status: str | None = Query(default=None),
                   tier: str | None = Query(default=None),
                   category: str | None = Query(default=None),
                   search: str | None = Query(default=None,
                                              max_length=128),
                   page: int = Query(1, ge=1, le=100000),
                   page_size: int = Query(50, ge=1, le=200),
                   user: models.User = Depends(
                       require_permission("sqm:read")),
                   db: Session = Depends(get_db)):
    return svc.list_suppliers(db, status=status, tier=tier,
                              category=category, search=search,
                              page=page, page_size=page_size,
                              user=user)


@router.post("/suppliers", response_model=dict, status_code=201)
def create_supplier(body: SupplierIn, response: Response,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "sqm:manage", "CREATE_SUPPLIER")
    supplier = svc.create_supplier(db, user, body.model_dump())
    db.commit()
    response.headers["Location"] = f"/api/v1/sqm/suppliers/{supplier.id}"
    return svc.supplier_out(
        supplier, include_pii=svc.can_see_supplier_pii(user))


@router.get("/suppliers/reports", response_model=dict)
def supplier_scorecard_summary(
        status: str | None = Query(default=None),
        tier: str | None = Query(default=None),
        category: str | None = Query(default=None),
        search: str | None = Query(default=None, max_length=128),
        date_from: str | None = Query(default=None),
        date_to: str | None = Query(default=None),
        user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """S1 scorecard summary for every supplier (sqm:reports:
    QE/QM/Admin view; Inspector/Store denied + audited)."""
    _require(db, user, "sqm:reports", "SCORECARD_SUMMARY",
             entity_type="supplier_scorecard")
    result = svc.list_scorecards(
        db, status=status, tier=tier, category=category,
        search=search, date_from=date_from, date_to=date_to)
    db.commit()  # persist lazily-seeded demo config if created
    return result


@router.get("/suppliers/{supplier_id}", response_model=dict)
def get_supplier(supplier_id: uuid.UUID,
                 user: models.User = Depends(
                     require_permission("sqm:read")),
                 db: Session = Depends(get_db)):
    return svc.get_supplier(db, supplier_id, user=user)


@router.patch("/suppliers/{supplier_id}", response_model=dict)
def update_supplier(supplier_id: uuid.UUID, body: SupplierPatch,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "sqm:manage", "UPDATE_SUPPLIER",
             entity_id=supplier_id)
    payload = body.model_dump(exclude_unset=True)
    supplier = svc.update_supplier(db, user, supplier_id, payload)
    db.commit()
    return svc.supplier_out(
        supplier, include_pii=svc.can_see_supplier_pii(user))


@router.delete("/suppliers/{supplier_id}", response_model=dict)
def delete_supplier(supplier_id: uuid.UUID,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "sqm:manage", "DELETE_SUPPLIER",
             entity_id=supplier_id)
    supplier = svc.delete_supplier(db, user, supplier_id)
    db.commit()
    return svc.supplier_out(
        supplier, include_pii=svc.can_see_supplier_pii(user))


@router.post("/suppliers/{supplier_id}/restore", response_model=dict)
def restore_supplier(supplier_id: uuid.UUID,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """Undo a supplier soft-delete (QM only, audited)."""
    _require(db, user, "sqm:approve_vendor", "RESTORE_SUPPLIER",
             entity_id=supplier_id)
    supplier = svc.restore_supplier(db, user, supplier_id)
    db.commit()
    return svc.supplier_out(
        supplier, include_pii=svc.can_see_supplier_pii(user))


@router.post("/suppliers/{supplier_id}/status", response_model=dict)
def set_supplier_status(supplier_id: uuid.UUID,
                        body: SupplierStatusIn,
                        user: models.User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _require(db, user, "sqm:approve_vendor", "SUPPLIER_STATUS",
             entity_id=supplier_id)
    supplier = svc.set_supplier_status(db, user, supplier_id,
                                       body.model_dump())
    db.commit()
    return svc.supplier_out(
        supplier, include_pii=svc.can_see_supplier_pii(user))


# ---------------- ASL materials ----------------

@router.get("/suppliers/{supplier_id}/materials", response_model=dict)
def list_materials(supplier_id: uuid.UUID,
                   user: models.User = Depends(
                       require_permission("sqm:read")),
                   db: Session = Depends(get_db)):
    return svc.list_materials(db, supplier_id)


@router.post("/suppliers/{supplier_id}/materials", response_model=dict,
             status_code=201)
def create_material(supplier_id: uuid.UUID, body: MaterialIn,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "sqm:manage", "CREATE_MATERIAL",
             entity_type="supplier_material", entity_id=supplier_id)
    material = svc.create_material(db, user, supplier_id,
                                   body.model_dump())
    db.commit()
    return svc.material_out(material)


@router.delete("/suppliers/{supplier_id}/materials/{material_id}",
               response_model=dict)
def suspend_material(supplier_id: uuid.UUID, material_id: uuid.UUID,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _require(db, user, "sqm:manage", "SUSPEND_MATERIAL",
             entity_type="supplier_material", entity_id=material_id)
    material = svc.suspend_material(db, user, supplier_id, material_id)
    db.commit()
    return svc.material_out(material)


@router.post(
    "/suppliers/{supplier_id}/materials/{material_id}/restore",
    response_model=dict)
def restore_material(supplier_id: uuid.UUID, material_id: uuid.UUID,
                     body: MaterialRestoreIn | None = None,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """Undo an ASL soft-suspend (PROBATION default; APPROVED /
    SKIP_LOT restore is QM-only in the service)."""
    _require(db, user, "sqm:manage", "RESTORE_MATERIAL",
             entity_type="supplier_material", entity_id=material_id)
    material = svc.restore_material(
        db, user, supplier_id, material_id,
        body.model_dump() if body else {})
    db.commit()
    return svc.material_out(material)


@router.get("/materials/{part_id}/suppliers", response_model=dict)
def suppliers_for_part(part_id: uuid.UUID,
                       user: models.User = Depends(
                           require_permission("sqm:read")),
                       db: Session = Depends(get_db)):
    return svc.suppliers_for_part(db, part_id)


# ---------------- GRN + batches ----------------

@router.post("/grn", response_model=dict, status_code=201)
def create_grn(body: GrnIn, response: Response,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _require(db, user, "iqc:receive", "CREATE_GRN",
             entity_type="grn_receipt")
    grn, batches, replayed = svc.create_grn(db, user,
                                            body.model_dump())
    if not replayed:
        from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
        _ai_enqueue(db, "GRN_CREATED", "grn", grn.id)
    db.commit()
    if replayed:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/sqm/grn/{grn.id}"
    out = svc.grn_out(grn, batches=batches)
    out["duplicate"] = replayed
    return out


@router.get("/grn", response_model=dict)
def list_grns(supplier_id: uuid.UUID | None = Query(default=None),
              status: str | None = Query(default=None),
              search: str | None = Query(default=None, max_length=128),
              page: int = Query(1, ge=1, le=100000),
              page_size: int = Query(50, ge=1, le=200),
              user: models.User = Depends(
                  require_permission("sqm:read")),
              db: Session = Depends(get_db)):
    return svc.list_grns(db, supplier_id=supplier_id, status=status,
                         search=search, page=page, page_size=page_size)


@router.get("/grn/{grn_id}", response_model=dict)
def get_grn(grn_id: uuid.UUID,
            user: models.User = Depends(
                require_permission("sqm:read")),
            db: Session = Depends(get_db)):
    return svc.get_grn(db, grn_id)


@router.post("/grn/{grn_id}/coa", response_model=dict)
def upload_coa(grn_id: uuid.UUID, file: UploadFile = File(...),
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """COA upload: PDF/JPEG/PNG, magic/structure validated via
    upload_validation (never trust declared type), UUID object key,
    sha256 recorded; download is auth-gated + integrity-checked."""
    from . import sqm_models as sm
    grn = db.query(sm.GrnReceipt).filter_by(id=grn_id).first()
    if grn is None:
        raise ApiError(404, "NOT_FOUND", "GRN not found")
    # COA provenance: only the original receiver, an IQC inspector
    # of a lot on this GRN, or QM (sqm:approve_vendor) may attach
    # the supplier COA — another receiver/inspector cannot swap in
    # a certificate for someone else's receipt.
    is_iqc_inspector = db.query(sm.IqcInspection.id).join(
        sm.MaterialBatch,
        sm.MaterialBatch.id == sm.IqcInspection.batch_id).filter(
        sm.MaterialBatch.grn_id == grn.id,
        sm.IqcInspection.inspector_id == user.id).first() is not None
    if not (grn.received_by == user.id or is_iqc_inspector
            or "sqm:approve_vendor" in user_permissions(user)):
        svc.deny(db, user, "UPLOAD_COA", "grn_receipt", grn.id,
                 "coa_uploader_not_receiver_inspector_or_qm", 403,
                 "FORBIDDEN",
                 "COA can only be uploaded by the original "
                 "receiver, the IQC inspector, or the Quality "
                 "Manager")
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR",
                       "COA file too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if not content:
        raise ApiError(422, "VALIDATION_ERROR", "COA file is empty",
                       {"fields": {"file": ["empty"]}})
    if file.content_type not in COA_TYPES:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only PDF/JPEG/PNG COA files allowed",
                       {"fields": {"file": ["invalid content type"]}})
    try:
        if file.content_type == "application/pdf":
            validate_pdf_bytes(content)
        else:
            content = sanitize_image_bytes(content, file.content_type)
    except InvalidUploadError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc),
                       {"fields": {"file": ["invalid file content"]}})
    digest = hashlib.sha256(content).hexdigest()
    if grn.coa_object_key and grn.coa_sha256 == digest:
        return svc.get_grn(db, grn_id)  # idempotent re-upload
    # COA freeze: once any lot on this GRN has a decided IQC, the
    # COA that decision relied on can never be swapped out.
    decided = (db.query(sm.IqcInspection.id)
               .join(sm.MaterialBatch,
                     sm.MaterialBatch.id
                     == sm.IqcInspection.batch_id)
               .filter(sm.MaterialBatch.grn_id == grn.id,
                       sm.IqcInspection.verdict != "DRAFT")
               .first())
    if decided is not None:
        svc.deny(db, user, "UPLOAD_COA", "grn_receipt", grn.id,
                 "coa_frozen_after_iqc_decided", 409, "CONFLICT",
                 "COA is frozen: a lot on this GRN already has a "
                 "decided IQC that relied on the attached COA")
    ext = COA_TYPES[file.content_type]
    object_key = f"sqm/grn/{grn_id}/coa-{uuid.uuid4()}.{ext}"
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    before_key = grn.coa_object_key
    grn.coa_object_key = object_key
    grn.coa_file_name = re.sub(
        r"[^A-Za-z0-9._-]", "_",
        os.path.basename(file.filename or f"coa.{ext}"))[:255]
    grn.coa_content_type = file.content_type
    grn.coa_size_bytes = len(content)
    grn.coa_sha256 = digest
    grn.version += 1
    audit(db, user, "GRN_COA_UPLOADED", "grn_receipt", grn.id,
          before={"object_key": before_key},
          after={"grn_number": grn.grn_number, "sha256": digest,
                 "object_key": object_key,
                 "content_type": file.content_type,
                 "size_bytes": len(content)})
    db.commit()
    return svc.get_grn(db, grn_id)


@router.get("/grn/{grn_id}/coa",
            responses={200: {"description": "COA file",
                             "content": {"application/octet-stream": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def download_coa(grn_id: uuid.UUID,
                 user: models.User = Depends(
                     require_permission("sqm:read")),
                 db: Session = Depends(get_db)):
    from . import sqm_models as sm
    grn = db.query(sm.GrnReceipt).filter_by(id=grn_id).first()
    if grn is None or not grn.coa_object_key:
        raise ApiError(404, "NOT_FOUND", "No COA attached to this GRN")
    try:
        path = storage_path(grn.coa_object_key)
    except ValueError:
        raise ApiError(404, "NOT_FOUND", "COA file missing")
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "COA file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    if grn.coa_sha256 and hashlib.sha256(
            content).hexdigest() != grn.coa_sha256:
        raise ApiError(500, "COA_INTEGRITY_ERROR",
                       "COA file does not match its recorded sha256; "
                       "contact Quality")
    return Response(
        content=content, media_type=grn.coa_content_type,
        headers={"Content-Disposition":
                 f'attachment; filename="'
                 f'{safe_download_filename(grn.coa_file_name, "coa")}"',
                 "X-Content-Type-Options": "nosniff"})


@router.get("/batches", response_model=dict)
def list_batches(supplier_id: uuid.UUID | None = Query(default=None),
                 part_id: uuid.UUID | None = Query(default=None),
                 iqc_status: str | None = Query(default=None),
                 bucket: str | None = Query(default=None),
                 search: str | None = Query(default=None,
                                            max_length=128),
                 page: int = Query(1, ge=1, le=100000),
                 page_size: int = Query(50, ge=1, le=200),
                 user: models.User = Depends(
                     require_permission("sqm:read")),
                 db: Session = Depends(get_db)):
    if bucket and not iqc_status:
        iqc_status = {"pending": "PENDING_IQC", "hold": "ON_HOLD",
                      "rejected": "REJECTED", "accepted": "ACCEPTED",
                      "released": "RELEASED"}.get(bucket.lower())
        if iqc_status is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "bucket must be pending, hold, rejected, "
                           "accepted or released",
                           {"fields": {"bucket": ["invalid value"]}})
    return svc.list_batches(db, supplier_id=supplier_id,
                            part_id=part_id, iqc_status=iqc_status,
                            search=search, page=page,
                            page_size=page_size)


@router.get("/batches/{batch_id}", response_model=dict)
def get_batch(batch_id: uuid.UUID,
              user: models.User = Depends(
                  require_permission("sqm:read")),
              db: Session = Depends(get_db)):
    return svc.batch_out(svc.get_batch(db, batch_id))


@router.get("/batches/{batch_id}/label-pdf",
            responses={200: {"description": "Lot QR label PDF",
                             "content": {"application/pdf": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def batch_label_pdf(batch_id: uuid.UUID,
                    user: models.User = Depends(
                        require_permission("sqm:read")),
                    db: Session = Depends(get_db)):
    batch = svc.get_batch(db, batch_id)
    pdf = render_lot_label_pdf(svc.batch_out(batch))
    audit(db, user, "BATCH_LABEL_GENERATED", "material_batch",
          batch.id,
          after={"internal_lot_code": batch.internal_lot_code})
    db.commit()
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{batch.internal_lot_code}'
                 '-label.pdf"',
                 "X-Content-Type-Options": "nosniff"})


# ---------------- SQM Phase 2: IQC + batch release ----------------

class IqcIn(RequestModel):
    batch_id: uuid.UUID | None = None
    internal_lot_code: str | None = Field(default=None, max_length=64)
    client_event_id: str | None = Field(default=None, max_length=128)
    sample_qty: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = Field(default=None, max_length=2000)


class IqcResultIn(RequestModel):
    check_label: str = Field(min_length=1, max_length=255)
    is_mandatory: bool = True
    spec_min: Decimal | None = None
    spec_max: Decimal | None = None
    unit: str | None = Field(default=None, max_length=32)
    measured_value: Decimal | None = None
    verdict: str | None = Field(default=None, max_length=8)
    remark: str | None = Field(default=None, max_length=2000)


class IqcResultsIn(RequestModel):
    results: list[IqcResultIn] = Field(max_length=200)
    sample_qty: Decimal | None = Field(default=None, ge=0)
    inspected_qty: Decimal | None = Field(default=None, ge=0)
    rejected_qty: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = Field(default=None, max_length=2000)


class IqcSubmitIn(RequestModel):
    sample_qty: Decimal | None = Field(default=None, ge=0)
    inspected_qty: Decimal | None = Field(default=None, ge=0)
    rejected_qty: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = Field(default=None, max_length=2000)


class BatchReleaseIn(RequestModel):
    qty: Decimal | None = Field(default=None, gt=0)
    remarks: str | None = Field(default=None, max_length=2000)
    # Offline-retry identity: same event id + actor + qty replays
    # instead of double-issuing quantity.
    client_event_id: str | None = Field(default=None, max_length=128)


@router.post("/iqc", response_model=dict, status_code=201)
def create_iqc(body: IqcIn, response: Response,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """Start IQC on a PENDING_IQC lot. iqc:inspect only (Store and
    Admin 403, audited); receiver != inspector (403, audited)."""
    _require(db, user, "iqc:inspect", "CREATE_IQC",
             entity_type="iqc_inspection")
    iqc, replayed = svc.create_iqc(db, user, body.model_dump())
    db.commit()
    if replayed:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/sqm/iqc/{iqc.id}"
    out = svc.iqc_out(iqc)
    out["duplicate"] = replayed
    return out


@router.get("/iqc", response_model=dict)
def list_iqc(verdict: str | None = Query(default=None),
             batch_id: uuid.UUID | None = Query(default=None),
             supplier_id: uuid.UUID | None = Query(default=None),
             inspector_id: uuid.UUID | None = Query(default=None),
             search: str | None = Query(default=None, max_length=128),
             page: int = Query(1, ge=1, le=100000),
             page_size: int = Query(50, ge=1, le=200),
             user: models.User = Depends(
                 require_permission("sqm:read")),
             db: Session = Depends(get_db)):
    return svc.list_iqc(db, verdict=verdict, batch_id=batch_id,
                        supplier_id=supplier_id,
                        inspector_id=inspector_id, search=search,
                        page=page, page_size=page_size)


@router.get("/iqc/{iqc_id}", response_model=dict)
def get_iqc(iqc_id: uuid.UUID,
            user: models.User = Depends(
                require_permission("sqm:read")),
            db: Session = Depends(get_db)):
    return svc.iqc_out(svc._iqc_or_404(db, iqc_id))


@router.put("/iqc/{iqc_id}/results", response_model=dict)
def put_iqc_results(iqc_id: uuid.UUID, body: IqcResultsIn,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "iqc:inspect", "IQC_RESULTS",
             entity_type="iqc_inspection", entity_id=iqc_id)
    iqc = svc.put_iqc_results(db, user, iqc_id, body.model_dump())
    db.commit()
    return svc.iqc_out(iqc)


@router.post("/iqc/{iqc_id}/photos", response_model=dict,
             status_code=201)
def upload_iqc_photo(iqc_id: uuid.UUID,
                     kind: str = Form(...),
                     file: UploadFile = File(...),
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """Evidence photo / COA: upload_validation magic-byte checked,
    UUID object key, sha256 recorded. COA kind also accepts PDF."""
    _require(db, user, "iqc:inspect", "IQC_PHOTO",
             entity_type="iqc_inspection", entity_id=iqc_id)
    from . import sqm_models as sm
    kind = (kind or "").strip().upper()
    if kind not in sm.IQC_PHOTO_KINDS:
        raise ApiError(422, "VALIDATION_ERROR",
                       "kind must be PACKAGING, LABEL, COA, DEFECT "
                       "or SAMPLE",
                       {"fields": {"kind": ["invalid value"]}})
    iqc = svc.assert_can_edit_iqc(db, user, iqc_id, "IQC_PHOTO")
    allowed = dict(COA_TYPES) if kind == "COA" else {
        "image/jpeg": "jpg", "image/png": "png"}
    if file.content_type not in allowed:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only JPEG/PNG photos allowed"
                       + (" (COA also PDF)" if kind == "COA" else ""),
                       {"fields": {"file": ["invalid content type"]}})
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Photo too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if not content:
        raise ApiError(422, "VALIDATION_ERROR", "Photo file is empty",
                       {"fields": {"file": ["empty"]}})
    try:
        if file.content_type == "application/pdf":
            validate_pdf_bytes(content)
        else:
            content = sanitize_image_bytes(content, file.content_type)
    except InvalidUploadError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc),
                       {"fields": {"file": ["invalid file content"]}})
    digest = hashlib.sha256(content).hexdigest()
    for existing in iqc.photos:
        if existing.kind == kind and existing.sha256 == digest:
            return svc.photo_out(existing)  # idempotent re-upload
    ext = allowed[file.content_type]
    object_key = f"sqm/iqc/{iqc_id}/{kind.lower()}-{uuid.uuid4()}.{ext}"
    with open(storage_path(object_key), "wb") as fh:
        fh.write(content)
    photo = svc.add_iqc_photo(
        db, user, iqc, kind, object_key,
        re.sub(r"[^A-Za-z0-9._-]", "_",
               os.path.basename(file.filename or f"{kind.lower()}.{ext}"))[:255],
        file.content_type, len(content), digest)
    db.commit()
    return svc.photo_out(photo)


@router.get("/iqc/{iqc_id}/photos/{photo_id}",
            responses={200: {"description": "IQC photo/COA file",
                             "content": {"application/octet-stream": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def download_iqc_photo(iqc_id: uuid.UUID, photo_id: uuid.UUID,
                       user: models.User = Depends(
                           require_permission("sqm:read")),
                       db: Session = Depends(get_db)):
    from . import sqm_models as sm
    photo = (db.query(sm.IqcPhoto)
             .filter_by(id=photo_id, iqc_id=iqc_id).first())
    if photo is None:
        raise ApiError(404, "NOT_FOUND", "IQC photo not found")
    try:
        path = storage_path(photo.object_key)
    except ValueError:
        raise ApiError(404, "NOT_FOUND", "IQC photo file missing")
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "IQC photo file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    if hashlib.sha256(content).hexdigest() != photo.sha256:
        raise ApiError(500, "PHOTO_INTEGRITY_ERROR",
                       "IQC photo does not match its recorded "
                       "sha256; contact Quality")
    return Response(
        content=content, media_type=photo.content_type,
        headers={"Content-Disposition":
                 f'inline; filename="'
                 f'{safe_download_filename(photo.file_name, "iqc-photo")}"',
                 "X-Content-Type-Options": "nosniff"})


@router.post("/iqc/{iqc_id}/submit", response_model=dict)
def submit_iqc(iqc_id: uuid.UUID, body: IqcSubmitIn | None = None,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """Compute ACCEPTED/ON_HOLD/REJECTED from results + ASL mode;
    ON_HOLD/REJECTED auto-link quarantine, REJECTED flags the
    draft-SCAR prompt. Decided IQC re-submit replays."""
    _require(db, user, "iqc:inspect", "IQC_SUBMIT",
             entity_type="iqc_inspection", entity_id=iqc_id)
    iqc, replayed = svc.submit_iqc(
        db, user, iqc_id, body.model_dump() if body else {})
    if not replayed:
        # IQC verdict refreshes the parent GRN status; reindex it
        # (no GRN cancel route exists — extractor archives
        # CANCELLED GRNs when an event/reindex reaches them).
        from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
        _ai_enqueue(db, "GRN_IQC_STATUS", "grn", iqc.batch.grn_id)
    db.commit()
    out = svc.iqc_out(iqc)
    out["duplicate"] = replayed
    return out


@router.post("/batches/{batch_id}/release", response_model=dict)
def release_batch(batch_id: uuid.UUID,
                  body: BatchReleaseIn | None = None,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Release an ACCEPTED lot to production (iqc:release: QE/QM +
    Store-accepted-only; Inspector/Admin 403 audited). Non-ACCEPTED
    or expired lot -> 409, audited BATCH_RELEASE_DENIED."""
    _require(db, user, "iqc:release", "BATCH_RELEASE",
             entity_type="material_batch", entity_id=batch_id)
    batch, replayed = svc.release_batch(
        db, user, batch_id, body.model_dump() if body else {})
    if not replayed:
        from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
        _ai_enqueue(db, "GRN_IQC_STATUS", "grn", batch.grn_id)
    db.commit()
    out = svc.batch_out(batch)
    out["duplicate"] = replayed
    return out


# ---------------- SQM Phase 3: scorecard / SCAR / reports ----------------

def _require_any(db, user, permissions, action,
                 entity_type="ncr_record", entity_id=None):
    if not any(p in user_permissions(user) for p in permissions):
        svc.deny(db, user, action, entity_type, entity_id,
                 "missing_permission:" + "|".join(permissions),
                 403, "FORBIDDEN",
                 "Missing permission: " + " or ".join(permissions))


class ScorecardConfigIn(RequestModel):
    # bool/NaN/Infinity must reach a 422, not be coerced by
    # pydantic (True -> 1.0) or slip past range checks (NaN).
    @field_validator(
        "acceptance_weight", "scar_timeliness_weight",
        "repeat_penalty_weight", "tier_a_min", "tier_b_min",
        "tier_c_min", "min_lots", "critical_reject_count",
        "effectiveness_clean_lots", "scar_response_days",
        "repeat_window_days", "repeat_threshold", mode="before")
    @classmethod
    def _finite_not_bool(cls, value):
        if isinstance(value, bool) or (
                isinstance(value, float)
                and not math.isfinite(value)) or (
                isinstance(value, str) and value.strip().lower()
                in ("nan", "inf", "+inf", "-inf", "infinity",
                    "+infinity", "-infinity")):
            raise ValueError("must be a finite number")
        return value

    @field_validator("is_demo", mode="before")
    @classmethod
    def _is_demo_bool(cls, value):
        if value is not None and not isinstance(value, bool):
            raise ValueError("is_demo must be true or false")
        return value

    acceptance_weight: float | None = None
    scar_timeliness_weight: float | None = None
    repeat_penalty_weight: float | None = None
    tier_a_min: float | None = None
    tier_b_min: float | None = None
    tier_c_min: float | None = None
    min_lots: int | None = None
    critical_reject_count: int | None = None
    effectiveness_clean_lots: int | None = None
    scar_response_days: int | None = None
    repeat_window_days: int | None = None
    repeat_threshold: int | None = None
    is_demo: bool | None = None
    sop_ref: str | None = Field(default=None, max_length=128)
    disclaimer: str | None = Field(default=None, max_length=2000)


class ScarIn(RequestModel):
    iqc_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None
    material_batch_id: uuid.UUID | None = None
    client_event_id: str | None = Field(default=None,
                                        max_length=128)
    severity: str | None = Field(default=None, max_length=32)
    discipline: str | None = Field(default=None, max_length=32)
    defect_category: str | None = Field(default=None,
                                         max_length=255)
    problem_statement: str | None = Field(default=None,
                                          max_length=4000)
    owner_id: uuid.UUID | None = None
    response_days: int | None = None
    supplier_response_due_at: str | None = Field(
        default=None, max_length=64)


class ScarResponseIn(RequestModel):
    supplier_response_summary: str | None = Field(
        default=None, max_length=8000)
    summary: str | None = Field(default=None, max_length=8000)
    received_at: str | None = Field(default=None, max_length=64)


class ScarCloseIn(RequestModel):
    closure_note: str | None = Field(default=None, max_length=4000)
    note: str | None = Field(default=None, max_length=4000)
    preventive_summary: str | None = Field(default=None,
                                           max_length=4000)
    expected_version: int | None = None


@router.get("/scorecard-config", response_model=dict)
def get_scorecard_config(user: models.User = Depends(
                             get_current_user),
                         db: Session = Depends(get_db)):
    _require(db, user, "sqm:reports", "SCORECARD_CONFIG_READ",
             entity_type="supplier_scorecard_config")
    result = svc.list_scorecard_configs(db)
    db.commit()
    return {"active": result["data"][0] if result["data"] else None,
            **result}


@router.post("/scorecard-config", response_model=dict,
             status_code=201)
def create_scorecard_config(body: ScorecardConfigIn,
                            response: Response,
                            user: models.User = Depends(
                                get_current_user),
                            db: Session = Depends(get_db)):
    """QM only (sqm:scorecard_config); QE/Admin/Inspector denied
    + audited. New version, history never edited."""
    _require(db, user, "sqm:scorecard_config",
             "SCORECARD_CONFIG_UPDATE",
             entity_type="supplier_scorecard_config")
    config = svc.create_scorecard_config(db, user,
                                         body.model_dump())
    db.commit()
    response.headers["Location"] = "/api/v1/sqm/scorecard-config"
    return svc.config_out(config)


@router.get("/suppliers/{supplier_id}/scorecard",
            response_model=dict)
def get_supplier_scorecard(
        supplier_id: uuid.UUID,
        date_from: str | None = Query(default=None),
        date_to: str | None = Query(default=None),
        part_id: uuid.UUID | None = Query(default=None),
        category: str | None = Query(default=None),
        user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    _require(db, user, "sqm:reports", "SCORECARD_READ",
             entity_type="supplier", entity_id=supplier_id)
    card = svc.scorecard_for_supplier(
        db, supplier_id, date_from=date_from, date_to=date_to,
        part_id=part_id,
        category=(svc._enum(category, svc.sm.MATERIAL_CATEGORIES,
                            "category") if category else None))
    db.commit()
    return card


@router.post("/suppliers/{supplier_id}/scorecard/recompute",
             response_model=dict)
def recompute_supplier_scorecard(
        supplier_id: uuid.UUID,
        user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    _require(db, user, "sqm:scar_manage", "SCORECARD_RECOMPUTE",
             entity_type="supplier", entity_id=supplier_id)
    card = svc.recompute_supplier_cache(db, user, supplier_id)
    db.commit()
    return card


@router.get("/suppliers/{supplier_id}/report-pdf",
            responses={200: {"description": "Supplier quality "
                             "report PDF",
                             "content": {"application/pdf": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def supplier_report_pdf(supplier_id: uuid.UUID,
                        user: models.User = Depends(
                            get_current_user),
                        db: Session = Depends(get_db)):
    _require(db, user, "sqm:reports", "SUPPLIER_REPORT_PDF",
             entity_type="supplier", entity_id=supplier_id)
    pdf = svc.supplier_report_pdf(db, supplier_id)
    audit(db, user, "SUPPLIER_REPORT_EXPORTED", "supplier",
          supplier_id, after={"format": "PDF"})
    db.commit()
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="supplier-quality-'
                 'report.pdf"',
                 "X-Content-Type-Options": "nosniff"})


@router.post("/scars", response_model=dict, status_code=201)
def issue_scar(body: ScarIn, response: Response,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """Issue SCAR from a rejected IQC (sqm:scar_manage QE/QM;
    Inspector/Admin/Store denied + audited)."""
    _require(db, user, "sqm:scar_manage", "ISSUE_SCAR",
             entity_type="ncr_record")
    record, replayed = svc.issue_scar(db, user, body.model_dump())
    db.commit()
    if replayed:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/sqm/scars/{record.id}"
    out = svc.scar_out(db, record)
    out["duplicate"] = replayed
    return out


@router.get("/scars", response_model=dict)
def list_scars(status: str | None = Query(default=None),
               severity: str | None = Query(default=None),
               supplier_id: uuid.UUID | None = Query(default=None),
               overdue: bool = Query(default=False),
               q: str | None = Query(default=None, max_length=128),
               page: int = Query(1, ge=1, le=100000),
               page_size: int = Query(50, ge=1, le=200),
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    # SCAR read scope: sqm:reports / sqm:scar_manage only —
    # Store (and Inspector) sqm:read does not include supplier
    # defect/response records.
    _require_any(db, user, ("sqm:reports", "sqm:scar_manage"),
                 "SCAR_LIST", entity_type="ncr_record")
    result = svc.list_scars(db, status=status, severity=severity,
                            supplier_id=supplier_id,
                            overdue=overdue, q=q, page=page,
                            page_size=page_size)
    db.commit()  # overdue outbox sweep side-effects
    return result


@router.post("/scars/overdue-sweep", response_model=dict)
def sweep_scars(user: models.User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _require(db, user, "sqm:scar_manage", "SCAR_OVERDUE_SWEEP",
             entity_type="ncr_record")
    result = svc.sweep_scar_overdue(db)
    audit(db, user, "SCAR_OVERDUE_SWEEP", "ncr_record", None,
          after=result)
    db.commit()
    return result


@router.get("/scars/{scar_id}", response_model=dict)
def get_scar(scar_id: uuid.UUID,
             user: models.User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    _require_any(db, user, ("sqm:reports", "sqm:scar_manage"),
                 "SCAR_READ", entity_type="ncr_record",
                 entity_id=scar_id)
    return svc.scar_out(db, svc._scar_or_404(db, scar_id))


@router.post("/scars/{scar_id}/supplier-response",
             response_model=dict)
def log_scar_response(scar_id: uuid.UUID, body: ScarResponseIn,
                      user: models.User = Depends(
                          get_current_user),
                      db: Session = Depends(get_db)):
    """QE logs supplier reply (internal-only; no supplier login)."""
    _require(db, user, "sqm:scar_manage", "SCAR_RESPONSE",
             entity_type="ncr_record", entity_id=scar_id)
    record = svc.log_supplier_response(db, user, scar_id,
                                       body.model_dump())
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "SCAR_RESPONSE", "scar", record.id)
    db.commit()
    return svc.scar_out(db, record)


@router.post("/scars/{scar_id}/effectiveness/monitoring",
             response_model=dict)
def start_scar_monitoring(scar_id: uuid.UUID,
                          user: models.User = Depends(
                              get_current_user),
                          db: Session = Depends(get_db)):
    _require(db, user, "sqm:scar_manage", "SCAR_MONITORING",
             entity_type="ncr_record", entity_id=scar_id)
    record = svc.start_scar_monitoring(db, user, scar_id)
    db.commit()
    return svc.scar_out(db, record)


@router.post("/scars/{scar_id}/close", response_model=dict)
def close_scar(scar_id: uuid.UUID,
               body: ScarCloseIn | None = None,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    """QM only (sqm:scar_close). Inspector/Admin/QE denied +
    audited; clean-lot effectiveness gate applies."""
    _require(db, user, "sqm:scar_close", "SCAR_CLOSE",
             entity_type="ncr_record", entity_id=scar_id)
    record = svc.close_scar(db, user, scar_id,
                            body.model_dump() if body else {})
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "SCAR_CLOSED", "scar", record.id)
    db.commit()
    return svc.scar_out(db, record)


@router.get("/scars/{scar_id}/pdf",
            responses={200: {"description": "SCAR supplier "
                             "report PDF",
                             "content": {"application/pdf": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def scar_pdf(scar_id: uuid.UUID,
             user: models.User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    _require_any(db, user, ("sqm:scar_manage", "sqm:reports"),
                 "SCAR_PDF", entity_id=scar_id)
    record = svc._scar_or_404(db, scar_id)
    pdf = svc.scar_pdf(db, record)
    audit(db, user, "SCAR_PDF_EXPORTED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number})
    db.commit()
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{record.ncr_number}'
                 '.pdf"',
                 "X-Content-Type-Options": "nosniff"})


@router.get("/reports", response_model=dict)
def sqm_report_catalog(user: models.User = Depends(
                           get_current_user),
                       db: Session = Depends(get_db)):
    _require(db, user, "sqm:reports", "SQM_REPORTS",
             entity_type="sqm_report")
    return {"data": svc.REPORT_CATALOG,
            "total": len(svc.REPORT_CATALOG)}


def _report_params(supplier_id, part_id, category, tier, severity,
                   status, date_from, date_to, months):
    return dict(supplier_id=supplier_id, part_id=part_id,
                category=category, tier=tier, severity=severity,
                status=status, date_from=date_from,
                date_to=date_to, months=months)


@router.get("/reports/{code}", response_model=dict)
def sqm_report(code: str,
               supplier_id: uuid.UUID | None = Query(default=None),
               part_id: uuid.UUID | None = Query(default=None),
               category: str | None = Query(default=None),
               tier: str | None = Query(default=None),
               severity: str | None = Query(default=None),
               status: str | None = Query(default=None),
               date_from: str | None = Query(default=None),
               date_to: str | None = Query(default=None),
               months: int = Query(12, ge=1, le=36),
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _require(db, user, "sqm:reports", "SQM_REPORT",
             entity_type="sqm_report")
    result = svc.report_data(db, code, **_report_params(
        supplier_id, part_id, category, tier, severity, status,
        date_from, date_to, months))
    db.commit()
    return result


@router.get("/reports/{code}/export",
            responses={200: {"description": "SQM report CSV/PDF",
                             "content": {
                                 "text/csv": {"schema": {
                                     "type": "string"}},
                                 "application/pdf": {"schema": {
                                     "type": "string",
                                     "format": "binary"}}}}})
def sqm_report_export(code: str,
                      format: str = Query(default="csv"),
                      supplier_id: uuid.UUID | None = Query(
                          default=None),
                      part_id: uuid.UUID | None = Query(
                          default=None),
                      category: str | None = Query(default=None),
                      tier: str | None = Query(default=None),
                      severity: str | None = Query(default=None),
                      status: str | None = Query(default=None),
                      date_from: str | None = Query(default=None),
                      date_to: str | None = Query(default=None),
                      months: int = Query(12, ge=1, le=36),
                      user: models.User = Depends(
                          get_current_user),
                      db: Session = Depends(get_db)):
    _require(db, user, "sqm:reports", "SQM_REPORT_EXPORT",
             entity_type="sqm_report")
    fmt = (format or "csv").strip().lower()
    if fmt not in ("csv", "pdf"):
        raise ApiError(422, "VALIDATION_ERROR",
                       "format must be csv or pdf",
                       {"fields": {"format": ["csv or pdf"]}})
    report = svc.report_data(db, code, **_report_params(
        supplier_id, part_id, category, tier, severity, status,
        date_from, date_to, months))
    audit(db, user, "SQM_REPORT_EXPORTED", "sqm_report", None,
          after={"code": report["code"], "format": fmt.upper(),
                 "rows": len(report["rows"])})
    db.commit()
    if fmt == "csv":
        return Response(
            content=svc.report_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition":
                     f'attachment; filename="sqm-{code.lower()}'
                     '-report.csv"',
                     "X-Content-Type-Options": "nosniff"})
    pdf = svc.build_table_pdf(
        f"{report['code']} · {report['title']}",
        report["columns"], report["rows"],
        disclaimer=report["disclaimer"])
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="sqm-{code.lower()}'
                 '-report.pdf"',
                 "X-Content-Type-Options": "nosniff"})


@router.get("/traceability", response_model=dict)
def sqm_traceability(batch_no: str | None = Query(
                         default=None, max_length=128),
                     q: str | None = Query(default=None,
                                           max_length=128),
                     user: models.User = Depends(
                         get_current_user),
                     db: Session = Depends(get_db)):
    """Genealogy / recall impact: supplier -> GRN -> batch ->
    IQC -> quarantine/SCAR -> machines -> FPA tree."""
    _require(db, user, "sqm:read", "SQM_TRACEABILITY",
             entity_type="material_batch")
    # SCAR fields follow SCAR read scope (sqm:reports /
    # sqm:scar_manage); sqm:read alone gets them redacted.
    include_scars = bool({"sqm:reports", "sqm:scar_manage"}
                         & user_permissions(user))
    return svc.traceability(db, batch_no or q,
                            include_scars=include_scars)


@router.get("/dashboard-summary", response_model=dict)
def sqm_dashboard_summary(user: models.User = Depends(
                              get_current_user),
                          db: Session = Depends(get_db)):
    _require(db, user, "sqm:read", "SQM_DASHBOARD",
             entity_type="material_batch")
    return svc.incoming_dashboard(db)
