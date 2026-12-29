"""SQM Phase 1 service: suppliers, ASL mappings, GRN, material lots.

Guards (all denied attempts audit-logged BEFORE the 403/409):
- BLOCKED / INACTIVE supplier GRN -> 409 unless the actor is QM
  (sqm:approve_vendor) with an explicit waiver_reason (audited
  GRN_WAIVER_GRANTED). A store receiver can never self-waive.
- Every GRN line needs an active ASL mapping (supplier+part+
  category, approval_status APPROVED/PROBATION, not past
  valid_until); missing/suspended/expired -> 409 unless QM waiver.
- Supplier status changes are QM-only (router permission) with
  mandatory remarks; cached_score/quality_tier are never settable
  through the API (scorecard-owned, SQM-3).
- GRN creation is idempotent on client_event_id; lots start
  PENDING_IQC fully quarantined (qty CHECK keeps the balance).
"""
import csv
import io
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session, joinedload

from . import models
from . import sqm_models as sm
from .deps import ApiError, user_permissions
from .services import audit, notify, notify_role

IST = ZoneInfo("Asia/Kolkata")

SUPPLIER_EDITABLE = ("legal_name", "contact_person", "email", "phone",
                     "address", "gst_or_tax_id")
# Fields a client must never write directly (scorecard / QM-status /
# portal-reserved / identity). Presence in a payload is a 422, not a
# silent ignore, so a forged score fails loudly.
SUPPLIER_FORBIDDEN = ("cached_score", "quality_tier",
                      "external_portal_enabled", "approval_status",
                      "supplier_code", "approved_by", "approved_at",
                      "deleted_at")


def deny(db: Session, user, action: str, entity_type: str, entity_id,
         reason: str, status_code: int, code: str, message: str,
         details=None, audit_action="SQM_DENIED"):
    """Audit-log a denied SQM attempt, commit, then raise."""
    audit(db, user, audit_action, entity_type, entity_id,
          after={"attempted_action": action, "reason": reason,
                 "status_code": status_code})
    db.commit()
    raise ApiError(status_code, code, message, details or {})


def _now():
    return datetime.now(timezone.utc)


def _iso(value):
    return value.isoformat() if value is not None else None


def _clean(value, field, *, required=False, max_length=255):
    if value is None:
        if required:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"{field} is required",
                           {"fields": {field: ["required"]}})
        return None
    text = str(value).strip()
    if required and not text:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} is required",
                       {"fields": {field: ["required"]}})
    if len(text) > max_length:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} is too long",
                       {"fields": {field: ["too long"]}})
    return text or None


def _enum(value, allowed, field, default=None):
    if value is None:
        return default
    text = str(value).strip().upper()
    if text not in allowed:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be one of {', '.join(allowed)}",
                       {"fields": {field: ["invalid value"]}})
    return text


def _next_code(db, column, prefix, pattern):
    values = (db.query(column).filter(column.like(f"{prefix}%"))
              .all())
    highest = 0
    for (value,) in values:
        match = re.fullmatch(pattern, value or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


# ---------------- serialization ----------------

def supplier_out(s: sm.Supplier, *, materials_count=None,
                 open_lots=None, last_grn_at=None) -> dict:
    return {
        "id": str(s.id),
        "supplier_code": s.supplier_code,
        "legal_name": s.legal_name,
        "contact_person": s.contact_person,
        "email": s.email,
        "phone": s.phone,
        "address": s.address,
        "gst_or_tax_id": s.gst_or_tax_id,
        "approval_status": s.approval_status,
        "quality_tier": s.quality_tier,
        # Honest No Data until SQM-3 computes a score from decided
        # IQC lots; never a fabricated 100 for a new supplier.
        "cached_score": s.cached_score,
        "score_label": ("No IQC data" if s.cached_score is None
                        else f"{s.cached_score:g}"),
        "external_portal_enabled": bool(s.external_portal_enabled),
        "approved_by": str(s.approved_by) if s.approved_by else None,
        "approved_at": _iso(s.approved_at),
        "status_remarks": s.status_remarks,
        "materials_count": materials_count,
        "open_lots": open_lots,
        "last_grn_at": _iso(last_grn_at),
        "version": s.version,
        "deleted_at": _iso(s.deleted_at),
        "created_at": _iso(s.created_at),
        "updated_at": _iso(s.updated_at),
    }


def material_out(m: sm.SupplierMaterial) -> dict:
    return {
        "id": str(m.id),
        "supplier_id": str(m.supplier_id),
        "supplier_code": m.supplier.supplier_code if m.supplier else None,
        "supplier_name": m.supplier.legal_name if m.supplier else None,
        "supplier_status": (m.supplier.approval_status
                            if m.supplier else None),
        "part_id": str(m.part_id),
        "part_number": m.part.part_number if m.part else None,
        "part_name": m.part.name if m.part else None,
        "part_revision_id": (str(m.part_revision_id)
                             if m.part_revision_id else None),
        "revision_code": (m.part_revision.revision_code
                          if m.part_revision else None),
        "material_category": m.material_category,
        "supplier_part_code": m.supplier_part_code,
        "inspection_mode": m.inspection_mode,
        "iqc_template_id": (str(m.iqc_template_id)
                            if m.iqc_template_id else None),
        "is_primary": bool(m.is_primary),
        "approval_status": m.approval_status,
        "valid_until": _iso(m.valid_until),
        "expired": bool(m.valid_until
                        and m.valid_until < date.today()),
        "version": m.version,
        "created_at": _iso(m.created_at),
        "updated_at": _iso(m.updated_at),
    }


def batch_out(b: sm.MaterialBatch) -> dict:
    return {
        "id": str(b.id),
        "internal_lot_code": b.internal_lot_code,
        "grn_id": str(b.grn_id),
        "grn_number": b.grn.grn_number if b.grn else None,
        "supplier_id": str(b.supplier_id),
        "supplier_code": b.supplier.supplier_code if b.supplier else None,
        "supplier_name": b.supplier.legal_name if b.supplier else None,
        "supplier_material_id": (str(b.supplier_material_id)
                                 if b.supplier_material_id else None),
        "part_id": str(b.part_id),
        "part_number": b.part.part_number if b.part else None,
        "part_name": b.part.name if b.part else None,
        "part_revision_id": (str(b.part_revision_id)
                             if b.part_revision_id else None),
        "revision_code": (b.part_revision.revision_code
                          if b.part_revision else None),
        "material_category": b.material_category,
        "supplier_batch_no": b.supplier_batch_no,
        "qty_received": float(b.qty_received),
        "qty_available": float(b.qty_available),
        "qty_quarantined": float(b.qty_quarantined),
        "qty_consumed": float(b.qty_consumed),
        "qty_returned": float(b.qty_returned),
        "unit": b.unit,
        "mfg_date": _iso(b.mfg_date),
        "expiry_date": _iso(b.expiry_date),
        "storage_bin": b.storage_bin,
        "iqc_status": b.iqc_status,
        "inspection_mode": mode_for_batch(b),
        "expired": batch_expired(b),
        "coa_present": bool(b.grn and b.grn.coa_object_key),
        "received_by": (str(b.grn.received_by) if b.grn else None),
        "version": b.version,
        "created_at": _iso(b.created_at),
        "updated_at": _iso(b.updated_at),
    }


def grn_out(g: sm.GrnReceipt, *, batches=None) -> dict:
    out = {
        "id": str(g.id),
        "grn_number": g.grn_number,
        "client_event_id": g.client_event_id,
        "supplier_id": str(g.supplier_id),
        "supplier_code": g.supplier.supplier_code if g.supplier else None,
        "supplier_name": g.supplier.legal_name if g.supplier else None,
        "received_by": str(g.received_by),
        "received_at": _iso(g.received_at),
        "invoice_no": g.invoice_no,
        "po_no": g.po_no,
        "status": g.status,
        "remarks": g.remarks,
        "waiver_reason": g.waiver_reason,
        "waiver_by": str(g.waiver_by) if g.waiver_by else None,
        "waiver_at": _iso(g.waiver_at),
        "coa": ({"file_name": g.coa_file_name,
                 "content_type": g.coa_content_type,
                 "size_bytes": g.coa_size_bytes,
                 "sha256": g.coa_sha256}
                if g.coa_object_key else None),
        "version": g.version,
        "created_at": _iso(g.created_at),
        "updated_at": _iso(g.updated_at),
    }
    if batches is not None:
        out["batches"] = [batch_out(b) for b in batches]
    return out


# ---------------- suppliers ----------------

def _supplier_or_404(db, supplier_id, *, include_deleted=False):
    query = db.query(sm.Supplier).filter(sm.Supplier.id == supplier_id)
    if not include_deleted:
        query = query.filter(sm.Supplier.deleted_at.is_(None))
    supplier = query.first()
    if supplier is None:
        raise ApiError(404, "NOT_FOUND", "Supplier not found")
    return supplier


def list_suppliers(db, *, status=None, tier=None, search=None,
                   category=None, include_deleted=False,
                   page=1, page_size=50):
    query = db.query(sm.Supplier)
    if not include_deleted:
        query = query.filter(sm.Supplier.deleted_at.is_(None))
    if status:
        query = query.filter(
            sm.Supplier.approval_status == _enum(
                status, sm.SUPPLIER_STATUSES, "status"))
    if tier:
        query = query.filter(
            sm.Supplier.quality_tier == _enum(
                tier, sm.QUALITY_TIERS, "tier"))
    if category:
        cat = _enum(category, sm.MATERIAL_CATEGORIES, "category")
        query = query.join(
            sm.SupplierMaterial,
            sm.SupplierMaterial.supplier_id == sm.Supplier.id).filter(
                sm.SupplierMaterial.material_category == cat)
    if search:
        like = f"%{search.strip()}%"
        query = query.filter(or_(
            sm.Supplier.legal_name.ilike(like),
            sm.Supplier.supplier_code.ilike(like),
            sm.Supplier.contact_person.ilike(like),
            sm.Supplier.email.ilike(like),
            sm.Supplier.gst_or_tax_id.ilike(like)))
    total = query.distinct().count()
    rows = (query.distinct()
            .order_by(sm.Supplier.supplier_code)
            .offset((page - 1) * page_size).limit(page_size).all())
    ids = [s.id for s in rows]
    materials_count = {}
    open_lots = {}
    last_grn = {}
    if ids:
        for sid, count in (db.query(
                sm.SupplierMaterial.supplier_id,
                func.count(sm.SupplierMaterial.id))
                .filter(sm.SupplierMaterial.supplier_id.in_(ids),
                        sm.SupplierMaterial.approval_status
                        != "SUSPENDED")
                .group_by(sm.SupplierMaterial.supplier_id).all()):
            materials_count[sid] = count
        for sid, count in (db.query(
                sm.MaterialBatch.supplier_id,
                func.count(sm.MaterialBatch.id))
                .filter(sm.MaterialBatch.supplier_id.in_(ids),
                        sm.MaterialBatch.iqc_status == "PENDING_IQC")
                .group_by(sm.MaterialBatch.supplier_id).all()):
            open_lots[sid] = count
        for sid, latest in (db.query(
                sm.GrnReceipt.supplier_id,
                func.max(sm.GrnReceipt.received_at))
                .filter(sm.GrnReceipt.supplier_id.in_(ids))
                .group_by(sm.GrnReceipt.supplier_id).all()):
            last_grn[sid] = latest
    return {
        "data": [supplier_out(
            s, materials_count=materials_count.get(s.id, 0),
            open_lots=open_lots.get(s.id, 0),
            last_grn_at=last_grn.get(s.id)) for s in rows],
        "total": total, "page": page, "page_size": page_size,
    }


def _reject_forbidden(payload, action):
    present = [f for f in SUPPLIER_FORBIDDEN
               if payload.get(f) is not None]
    if present:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "These fields cannot be set directly (score is computed "
            "by the SQM scorecard; status changes go through the QM "
            "status endpoint): " + ", ".join(present),
            {"fields": {f: ["not settable"] for f in present}})


def create_supplier(db, user, payload):
    _reject_forbidden(payload, "CREATE_SUPPLIER")
    legal_name = _clean(payload.get("legal_name"), "legal_name",
                        required=True)
    seq = _next_code(db, sm.Supplier.supplier_code, "SUP-",
                     r"SUP-(\d+)")
    supplier = sm.Supplier(
        supplier_code=f"SUP-{seq:04d}",
        legal_name=legal_name,
        contact_person=_clean(payload.get("contact_person"),
                              "contact_person", max_length=128),
        email=_clean(payload.get("email"), "email"),
        phone=_clean(payload.get("phone"), "phone", max_length=32),
        address=_clean(payload.get("address"), "address",
                       max_length=2000),
        gst_or_tax_id=_clean(payload.get("gst_or_tax_id"),
                             "gst_or_tax_id", max_length=32),
        approval_status="PROBATION",
        quality_tier="UNRATED",
        cached_score=None,
        external_portal_enabled=False,
        created_by=user.id)
    db.add(supplier)
    db.flush()
    audit(db, user, "SUPPLIER_CREATED", "supplier", supplier.id,
          after={"supplier_code": supplier.supplier_code,
                 "legal_name": legal_name,
                 "approval_status": "PROBATION"})
    return supplier


def get_supplier(db, supplier_id, user=None):
    supplier = _supplier_or_404(db, supplier_id)
    materials = (db.query(sm.SupplierMaterial)
                 .options(joinedload(sm.SupplierMaterial.part),
                          joinedload(sm.SupplierMaterial.part_revision),
                          joinedload(sm.SupplierMaterial.supplier))
                 .filter_by(supplier_id=supplier.id)
                 .order_by(sm.SupplierMaterial.created_at).all())
    lots = (db.query(sm.MaterialBatch)
            .options(joinedload(sm.MaterialBatch.part),
                     joinedload(sm.MaterialBatch.part_revision),
                     joinedload(sm.MaterialBatch.supplier),
                     joinedload(sm.MaterialBatch.grn))
            .filter_by(supplier_id=supplier.id)
            .order_by(sm.MaterialBatch.created_at.desc())
            .limit(50).all())
    out = supplier_out(
        supplier,
        materials_count=sum(1 for m in materials
                            if m.approval_status != "SUSPENDED"),
        open_lots=sum(1 for b in lots
                      if b.iqc_status == "PENDING_IQC"))
    out["materials"] = [material_out(m) for m in materials]
    out["recent_lots"] = [batch_out(b) for b in lots]
    # SQM-3: real scorecard for sqm:reports holders (QE/QM/Admin);
    # other internal roles see counts only, never vendor metrics.
    from . import ncr_models as nm
    out["open_scars"] = int(db.query(func.count(nm.NcrRecord.id))
                            .filter(
                                nm.NcrRecord.ncr_kind
                                == "SUPPLIER_SCAR",
                                nm.NcrRecord.supplier_id
                                == supplier.id,
                                nm.NcrRecord.status == "OPEN")
                            .scalar() or 0)
    if user is not None and "sqm:reports" in user_permissions(user):
        card = compute_scorecard(db, supplier)
        out["scorecard"] = card
        out["scorecard_label"] = card["score_label"]
        out["cached_score"] = card["composite_score"]
        out["quality_tier"] = card["tier"]
        out["score_label"] = card["score_label"]
    else:
        out["scorecard"] = None
        out["scorecard_label"] = (
            "No Data" if supplier.cached_score is None
            else f"{supplier.cached_score:g}")
    return out


def update_supplier(db, user, supplier_id, payload):
    _reject_forbidden(payload, "UPDATE_SUPPLIER")
    supplier = _supplier_or_404(db, supplier_id)
    version = payload.get("version")
    if version is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "version is required for optimistic locking",
                       {"fields": {"version": ["required"]}})
    if int(version) != supplier.version:
        deny(db, user, "UPDATE_SUPPLIER", "supplier", supplier.id,
             "stale_version", 409, "CONFLICT",
             "Supplier was changed by someone else; reload and retry",
             {"current": supplier_out(supplier)})
    before = {f: getattr(supplier, f) for f in SUPPLIER_EDITABLE}
    for field in SUPPLIER_EDITABLE:
        if field in payload:
            setattr(supplier, field, _clean(
                payload.get(field), field,
                required=(field == "legal_name"),
                max_length=2000 if field == "address" else 255))
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_UPDATED", "supplier", supplier.id,
          before=before,
          after={f: getattr(supplier, f) for f in SUPPLIER_EDITABLE})
    return supplier


def set_supplier_status(db, user, supplier_id, payload):
    """QM-only (router permission sqm:approve_vendor)."""
    supplier = _supplier_or_404(db, supplier_id)
    new_status = _enum(payload.get("approval_status"),
                       sm.SUPPLIER_STATUSES, "approval_status")
    if new_status is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "approval_status is required",
                       {"fields": {"approval_status": ["required"]}})
    remarks = _clean(payload.get("remarks"), "remarks",
                     required=True, max_length=2000)
    version = payload.get("version")
    if version is not None and int(version) != supplier.version:
        deny(db, user, "SUPPLIER_STATUS", "supplier", supplier.id,
             "stale_version", 409, "CONFLICT",
             "Supplier was changed by someone else; reload and retry",
             {"current": supplier_out(supplier)})
    before = supplier.approval_status
    supplier.approval_status = new_status
    supplier.status_remarks = remarks
    if new_status == "APPROVED":
        supplier.approved_by = user.id
        supplier.approved_at = _now()
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_STATUS_CHANGED", "supplier", supplier.id,
          before={"approval_status": before},
          after={"approval_status": new_status, "remarks": remarks})
    return supplier


def delete_supplier(db, user, supplier_id):
    """Soft-delete only; GRN history keeps its vendor row."""
    supplier = _supplier_or_404(db, supplier_id)
    supplier.deleted_at = _now()
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_DELETED", "supplier", supplier.id,
          after={"supplier_code": supplier.supplier_code,
                 "soft_delete": True})
    return supplier


# ---------------- ASL materials ----------------

def _part_or_422(db, part_id, field="part_id"):
    part = (db.query(models.Part)
            .filter(models.Part.id == part_id,
                    models.Part.deleted_at.is_(None)).first())
    if part is None:
        raise ApiError(422, "VALIDATION_ERROR", "part not found",
                       {"fields": {field: ["not found"]}})
    return part


def _revision_or_422(db, part_id, revision_id):
    if revision_id is None:
        return None
    revision = (db.query(models.PartRevision)
                .filter_by(id=revision_id, part_id=part_id).first())
    if revision is None:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "part_revision_id does not belong to part_id",
            {"fields": {"part_revision_id": ["mismatch"]}})
    return revision


def list_materials(db, supplier_id):
    _supplier_or_404(db, supplier_id)
    rows = (db.query(sm.SupplierMaterial)
            .options(joinedload(sm.SupplierMaterial.part),
                     joinedload(sm.SupplierMaterial.part_revision),
                     joinedload(sm.SupplierMaterial.supplier))
            .filter_by(supplier_id=supplier_id)
            .order_by(sm.SupplierMaterial.created_at).all())
    return {"data": [material_out(m) for m in rows],
            "total": len(rows)}


def create_material(db, user, supplier_id, payload):
    supplier = _supplier_or_404(db, supplier_id)
    part_id = payload.get("part_id")
    if not part_id:
        raise ApiError(422, "VALIDATION_ERROR", "part_id is required",
                       {"fields": {"part_id": ["required"]}})
    _part_or_422(db, part_id)
    _revision_or_422(db, part_id, payload.get("part_revision_id"))
    category = _enum(payload.get("material_category"),
                     sm.MATERIAL_CATEGORIES, "material_category")
    if category is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "material_category is required",
                       {"fields": {"material_category": ["required"]}})
    template_id = payload.get("iqc_template_id")
    if template_id is not None:
        template = (db.query(models.InspectionTemplate)
                    .filter_by(id=template_id).first())
        if template is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "iqc_template_id not found",
                           {"fields": {"iqc_template_id": ["not found"]}})
    existing = (db.query(sm.SupplierMaterial)
                .filter_by(supplier_id=supplier.id, part_id=part_id,
                           material_category=category).first())
    if existing is not None:
        deny(db, user, "CREATE_MATERIAL", "supplier_material",
             existing.id, "duplicate_asl_mapping", 409, "CONFLICT",
             "This supplier already has an ASL mapping for this "
             "part and category",
             {"existing_id": str(existing.id),
              "approval_status": existing.approval_status})
    valid_until = payload.get("valid_until")
    if isinstance(valid_until, datetime):
        valid_until = valid_until.date()
    material = sm.SupplierMaterial(
        supplier_id=supplier.id,
        part_id=part_id,
        part_revision_id=payload.get("part_revision_id"),
        material_category=category,
        supplier_part_code=_clean(payload.get("supplier_part_code"),
                                  "supplier_part_code", max_length=64),
        inspection_mode=_enum(payload.get("inspection_mode"),
                              sm.INSPECTION_MODES, "inspection_mode",
                              default="NORMAL"),
        iqc_template_id=template_id,
        is_primary=bool(payload.get("is_primary")),
        approval_status=_enum(payload.get("approval_status"),
                              sm.ASL_STATUSES, "approval_status",
                              default="PROBATION"),
        valid_until=valid_until,
        created_by=user.id)
    db.add(material)
    db.flush()
    audit(db, user, "SUPPLIER_MATERIAL_CREATED", "supplier_material",
          material.id,
          after={"supplier_code": supplier.supplier_code,
                 "part_id": str(part_id), "material_category": category,
                 "inspection_mode": material.inspection_mode,
                 "approval_status": material.approval_status})
    return material


def suspend_material(db, user, supplier_id, material_id):
    """DELETE = soft-suspend; the row (and GRN traceability) stays."""
    _supplier_or_404(db, supplier_id)
    material = (db.query(sm.SupplierMaterial)
                .filter_by(id=material_id, supplier_id=supplier_id)
                .first())
    if material is None:
        raise ApiError(404, "NOT_FOUND", "ASL mapping not found")
    if material.approval_status != "SUSPENDED":
        before = material.approval_status
        material.approval_status = "SUSPENDED"
        material.version += 1
        db.flush()
        audit(db, user, "SUPPLIER_MATERIAL_SUSPENDED",
              "supplier_material", material.id,
              before={"approval_status": before},
              after={"approval_status": "SUSPENDED",
                     "soft_suspend": True})
    return material


def suppliers_for_part(db, part_id):
    _part_or_422(db, part_id)
    rows = (db.query(sm.SupplierMaterial)
            .options(joinedload(sm.SupplierMaterial.part),
                     joinedload(sm.SupplierMaterial.part_revision),
                     joinedload(sm.SupplierMaterial.supplier))
            .join(sm.Supplier,
                  sm.Supplier.id == sm.SupplierMaterial.supplier_id)
            .filter(sm.SupplierMaterial.part_id == part_id,
                    sm.Supplier.deleted_at.is_(None))
            .order_by(sm.SupplierMaterial.is_primary.desc(),
                      sm.Supplier.supplier_code).all())
    return {"data": [material_out(m) for m in rows],
            "total": len(rows)}


# ---------------- GRN + batches ----------------

def _asl_for(db, supplier_id, part_id, category):
    return (db.query(sm.SupplierMaterial)
            .filter_by(supplier_id=supplier_id, part_id=part_id,
                       material_category=category).first())


def _asl_problem(material):
    if material is None:
        return "no_asl_mapping"
    if material.approval_status == "SUSPENDED":
        return "asl_suspended"
    if material.valid_until and material.valid_until < date.today():
        return "asl_expired"
    return None


def create_grn(db, user, payload):
    """Returns (grn, batches, replayed). Caller commits."""
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", required=True,
                             max_length=128)
    existing = (db.query(sm.GrnReceipt)
                .options(joinedload(sm.GrnReceipt.supplier))
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        batches = (db.query(sm.MaterialBatch)
                   .options(joinedload(sm.MaterialBatch.part),
                            joinedload(sm.MaterialBatch.part_revision),
                            joinedload(sm.MaterialBatch.supplier),
                            joinedload(sm.MaterialBatch.grn))
                   .filter_by(grn_id=existing.id)
                   .order_by(sm.MaterialBatch.created_at).all())
        return existing, batches, True

    supplier_id = payload.get("supplier_id")
    if not supplier_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "supplier_id is required",
                       {"fields": {"supplier_id": ["required"]}})
    supplier = _supplier_or_404(db, supplier_id)
    lines = payload.get("lines") or []
    if not lines:
        raise ApiError(422, "VALIDATION_ERROR",
                       "at least one GRN line is required",
                       {"fields": {"lines": ["required"]}})

    waiver_reason = _clean(payload.get("waiver_reason"),
                           "waiver_reason", max_length=2000)
    is_qm = "sqm:approve_vendor" in user_permissions(user)
    waiver = bool(waiver_reason and is_qm)
    if waiver_reason and not is_qm:
        deny(db, user, "GRN_WAIVER", "supplier", supplier.id,
             "waiver_requires_qm", 403, "FORBIDDEN",
             "Only the Quality Manager can waive a blocked supplier "
             "or ASL guard")

    problems = []
    if supplier.approval_status in ("BLOCKED", "INACTIVE"):
        problems.append(f"supplier_{supplier.approval_status.lower()}")
    prepared = []
    for index, line in enumerate(lines):
        part_id = line.get("part_id")
        if not part_id:
            raise ApiError(422, "VALIDATION_ERROR",
                           "part_id is required on every line",
                           {"fields": {f"lines[{index}].part_id":
                                       ["required"]}})
        _part_or_422(db, part_id, f"lines[{index}].part_id")
        _revision_or_422(db, part_id, line.get("part_revision_id"))
        category = _enum(line.get("material_category"),
                         sm.MATERIAL_CATEGORIES,
                         f"lines[{index}].material_category")
        if category is None:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "material_category is required on every line",
                {"fields": {f"lines[{index}].material_category":
                            ["required"]}})
        supplier_batch_no = _clean(
            line.get("supplier_batch_no"),
            f"lines[{index}].supplier_batch_no", required=True,
            max_length=128)
        qty_raw = line.get("qty_received")
        try:
            qty = Decimal(str(qty_raw))
        except Exception:
            qty = Decimal("0")
        if qty_raw is None or qty <= 0:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "qty_received must be greater than zero",
                {"fields": {f"lines[{index}].qty_received":
                            ["must be > 0"]}})
        mfg = line.get("mfg_date")
        expiry = line.get("expiry_date")
        if isinstance(mfg, datetime):
            mfg = mfg.date()
        if isinstance(expiry, datetime):
            expiry = expiry.date()
        if mfg and expiry and expiry < mfg:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "expiry_date cannot be before mfg_date",
                {"fields": {f"lines[{index}].expiry_date":
                            ["before mfg_date"]}})
        material = _asl_for(db, supplier.id, part_id, category)
        problem = _asl_problem(material)
        if problem:
            problems.append(
                f"line[{index}]:{problem}:{category}")
        prepared.append({
            "part_id": part_id,
            "part_revision_id": line.get("part_revision_id"),
            "material_category": category,
            "supplier_batch_no": supplier_batch_no,
            "qty": qty,
            "unit": _clean(line.get("unit"), "unit", max_length=16)
                    or "NOS",
            "mfg_date": mfg, "expiry_date": expiry,
            "storage_bin": _clean(line.get("storage_bin"),
                                  "storage_bin", max_length=64),
            "material": material,
        })

    if problems and not waiver:
        code = ("SUPPLIER_BLOCKED"
                if any(p.startswith("supplier_") for p in problems)
                else "ASL_NOT_APPROVED")
        deny(db, user, "CREATE_GRN", "supplier", supplier.id,
             ";".join(problems), 409, code,
             "GRN blocked: " + "; ".join(problems) +
             ". A Quality Manager waiver with reason is required.",
             {"problems": problems,
              "supplier_status": supplier.approval_status})

    year = datetime.now(IST).year
    grn_seq = _next_code(db, sm.GrnReceipt.grn_number,
                         f"GRN-{year}-", r"GRN-\d{4}-(\d+)")
    lot_seq = _next_code(db, sm.MaterialBatch.internal_lot_code,
                         f"MAT-{year}-", r"MAT-\d{4}-(\d+)")
    received_at = payload.get("received_at") or _now()
    grn = sm.GrnReceipt(
        grn_number=f"GRN-{year}-{grn_seq:04d}",
        client_event_id=client_event_id,
        supplier_id=supplier.id,
        received_by=user.id,
        received_at=received_at,
        invoice_no=_clean(payload.get("invoice_no"), "invoice_no",
                          max_length=64),
        po_no=_clean(payload.get("po_no"), "po_no", max_length=64),
        status="RECEIVED",
        remarks=_clean(payload.get("remarks"), "remarks",
                       max_length=2000),
        waiver_reason=waiver_reason if waiver else None,
        waiver_by=user.id if waiver else None,
        waiver_at=_now() if waiver else None)
    db.add(grn)
    db.flush()
    batches = []
    for offset, line in enumerate(prepared):
        batch = sm.MaterialBatch(
            internal_lot_code=f"MAT-{year}-{lot_seq + offset:04d}",
            grn_id=grn.id,
            supplier_id=supplier.id,
            supplier_material_id=(line["material"].id
                                  if line["material"] else None),
            part_id=line["part_id"],
            part_revision_id=line["part_revision_id"],
            material_category=line["material_category"],
            supplier_batch_no=line["supplier_batch_no"],
            qty_received=line["qty"],
            qty_available=Decimal("0"),
            qty_quarantined=line["qty"],
            qty_consumed=Decimal("0"),
            qty_returned=Decimal("0"),
            unit=line["unit"],
            mfg_date=line["mfg_date"],
            expiry_date=line["expiry_date"],
            storage_bin=line["storage_bin"],
            iqc_status="PENDING_IQC")
        db.add(batch)
        batches.append(batch)
    db.flush()
    if waiver:
        audit(db, user, "GRN_WAIVER_GRANTED", "grn_receipt", grn.id,
              after={"grn_number": grn.grn_number,
                     "supplier_code": supplier.supplier_code,
                     "supplier_status": supplier.approval_status,
                     "problems": problems,
                     "waiver_reason": waiver_reason})
    audit(db, user, "GRN_CREATED", "grn_receipt", grn.id,
          after={"grn_number": grn.grn_number,
                 "supplier_code": supplier.supplier_code,
                 "received_by": str(user.id),
                 "lots": [b.internal_lot_code for b in batches],
                 "waiver": waiver})
    for batch in batches:
        db.refresh(batch)
    db.refresh(grn)
    return grn, batches, False


def list_grns(db, *, supplier_id=None, status=None, search=None,
              page=1, page_size=50):
    query = (db.query(sm.GrnReceipt)
             .options(joinedload(sm.GrnReceipt.supplier)))
    if supplier_id:
        query = query.filter(sm.GrnReceipt.supplier_id == supplier_id)
    if status:
        query = query.filter(sm.GrnReceipt.status == _enum(
            status, sm.GRN_STATUSES, "status"))
    if search:
        like = f"%{search.strip()}%"
        query = query.filter(or_(
            sm.GrnReceipt.grn_number.ilike(like),
            sm.GrnReceipt.invoice_no.ilike(like),
            sm.GrnReceipt.po_no.ilike(like)))
    total = query.count()
    rows = (query.order_by(sm.GrnReceipt.received_at.desc(),
                           sm.GrnReceipt.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    counts = {}
    if rows:
        for grn_id, count in (db.query(
                sm.MaterialBatch.grn_id,
                func.count(sm.MaterialBatch.id))
                .filter(sm.MaterialBatch.grn_id.in_(
                    [g.id for g in rows]))
                .group_by(sm.MaterialBatch.grn_id).all()):
            counts[grn_id] = count
    data = []
    for grn in rows:
        out = grn_out(grn)
        out["batch_count"] = counts.get(grn.id, 0)
        data.append(out)
    return {"data": data, "total": total, "page": page,
            "page_size": page_size}


def get_grn(db, grn_id):
    grn = (db.query(sm.GrnReceipt)
           .options(joinedload(sm.GrnReceipt.supplier))
           .filter_by(id=grn_id).first())
    if grn is None:
        raise ApiError(404, "NOT_FOUND", "GRN not found")
    batches = (db.query(sm.MaterialBatch)
               .options(joinedload(sm.MaterialBatch.part),
                        joinedload(sm.MaterialBatch.part_revision),
                        joinedload(sm.MaterialBatch.supplier),
                        joinedload(sm.MaterialBatch.grn))
               .filter_by(grn_id=grn.id)
               .order_by(sm.MaterialBatch.created_at).all())
    return grn_out(grn, batches=batches)


def list_batches(db, *, supplier_id=None, part_id=None,
                 iqc_status=None, search=None, page=1, page_size=50):
    query = (db.query(sm.MaterialBatch)
             .options(joinedload(sm.MaterialBatch.part),
                      joinedload(sm.MaterialBatch.part_revision),
                      joinedload(sm.MaterialBatch.supplier),
                      joinedload(sm.MaterialBatch.grn)))
    if supplier_id:
        query = query.filter(
            sm.MaterialBatch.supplier_id == supplier_id)
    if part_id:
        query = query.filter(sm.MaterialBatch.part_id == part_id)
    if iqc_status:
        query = query.filter(sm.MaterialBatch.iqc_status == _enum(
            iqc_status, sm.IQC_STATUSES, "iqc_status"))
    if search:
        like = f"%{search.strip()}%"
        query = query.filter(or_(
            sm.MaterialBatch.internal_lot_code.ilike(like),
            sm.MaterialBatch.supplier_batch_no.ilike(like)))
    total = query.count()
    rows = (query.order_by(sm.MaterialBatch.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [batch_out(b) for b in rows], "total": total,
            "page": page, "page_size": page_size}


def get_batch(db, batch_id):
    batch = (db.query(sm.MaterialBatch)
             .options(joinedload(sm.MaterialBatch.part),
                      joinedload(sm.MaterialBatch.part_revision),
                      joinedload(sm.MaterialBatch.supplier),
                      joinedload(sm.MaterialBatch.grn))
             .filter_by(id=batch_id).first())
    if batch is None:
        raise ApiError(404, "NOT_FOUND", "Material batch not found")
    return batch


# ---------------- SQM Phase 2: IQC + release ----------------

def _dec(value, field):
    try:
        out = Decimal(str(value))
    except Exception:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    if not out.is_finite() or out < 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be zero or greater",
                       {"fields": {field: ["must be >= 0"]}})
    return out


def mode_for_batch(batch) -> str:
    """ASL inspection mode for the lot. A waiver lot with no ASL
    mapping gets the strictest mode (TIGHTENED), never SKIP_LOT."""
    material = getattr(batch, "supplier_material", None)
    if material is not None and material.inspection_mode:
        return material.inspection_mode
    return "TIGHTENED"


def batch_expired(batch, on=None) -> bool:
    if batch.expiry_date is None:
        return False
    today = on or datetime.now(IST).date()
    expiry = batch.expiry_date
    if isinstance(expiry, datetime):
        expiry = expiry.date()
    return expiry < today


def _batch_loaded(db, batch_id=None, lot_code=None):
    query = (db.query(sm.MaterialBatch)
             .options(joinedload(sm.MaterialBatch.part),
                      joinedload(sm.MaterialBatch.part_revision),
                      joinedload(sm.MaterialBatch.supplier),
                      joinedload(sm.MaterialBatch.supplier_material),
                      joinedload(sm.MaterialBatch.grn)))
    if batch_id:
        query = query.filter(sm.MaterialBatch.id == batch_id)
    elif lot_code:
        query = query.filter(
            func.upper(sm.MaterialBatch.internal_lot_code)
            == str(lot_code).strip().upper())
    else:
        return None
    return query.first()


def _segregation_check(db, user, batch, action, entity_id=None):
    """received_by != inspector, always. Denied attempt audited."""
    received_by = batch.grn.received_by if batch.grn else None
    if received_by is not None and received_by == user.id:
        deny(db, user, action, "material_batch",
             entity_id or batch.id, "segregation_received_by",
             403, "SEGREGATION_OF_DUTIES",
             "Segregation of duties: the person who received this "
             "lot (GRN) cannot run its IQC inspection")


def result_out(r: sm.IqcResult) -> dict:
    return {
        "id": str(r.id), "check_label": r.check_label,
        "is_mandatory": bool(r.is_mandatory),
        "spec_min": float(r.spec_min) if r.spec_min is not None else None,
        "spec_max": float(r.spec_max) if r.spec_max is not None else None,
        "unit": r.unit,
        "measured_value": (float(r.measured_value)
                           if r.measured_value is not None else None),
        "verdict": r.verdict, "remark": r.remark,
        "sort_order": r.sort_order,
    }


def photo_out(p: sm.IqcPhoto) -> dict:
    return {
        "id": str(p.id), "kind": p.kind, "file_name": p.file_name,
        "content_type": p.content_type, "size_bytes": p.size_bytes,
        "sha256": p.sha256, "uploaded_by": str(p.uploaded_by),
        "created_at": _iso(p.created_at),
    }


def iqc_out(iqc: sm.IqcInspection, *, detail=True) -> dict:
    batch = iqc.batch
    out = {
        "id": str(iqc.id), "iqc_number": iqc.iqc_number,
        "client_event_id": iqc.client_event_id,
        "batch_id": str(iqc.batch_id),
        "internal_lot_code": (batch.internal_lot_code
                              if batch else None),
        "supplier_batch_no": (batch.supplier_batch_no
                              if batch else None),
        "grn_id": str(batch.grn_id) if batch else None,
        "grn_number": (batch.grn.grn_number
                       if batch and batch.grn else None),
        "coa_present": bool(batch and batch.grn
                            and batch.grn.coa_object_key),
        "supplier_id": str(iqc.supplier_id),
        "supplier_code": (iqc.supplier.supplier_code
                          if iqc.supplier else None),
        "supplier_name": (iqc.supplier.legal_name
                          if iqc.supplier else None),
        "part_id": str(batch.part_id) if batch else None,
        "part_number": (batch.part.part_number
                        if batch and batch.part else None),
        "part_name": batch.part.name if batch and batch.part else None,
        "inspector_id": str(iqc.inspector_id),
        "inspector_name": (iqc.inspector.full_name
                           if iqc.inspector else None),
        "received_by": (str(batch.grn.received_by)
                        if batch and batch.grn else None),
        "inspection_mode": iqc.inspection_mode,
        "sample_qty": float(iqc.sample_qty),
        "inspected_qty": float(iqc.inspected_qty),
        "rejected_qty": float(iqc.rejected_qty),
        "unit": batch.unit if batch else None,
        "verdict": iqc.verdict,
        "decision_reasons": iqc.decision_reasons or [],
        "decided_by": str(iqc.decided_by) if iqc.decided_by else None,
        "decided_at": _iso(iqc.decided_at),
        "quarantine_id": (str(iqc.quarantine_id)
                          if iqc.quarantine_id else None),
        "scar_id": str(iqc.scar_id) if iqc.scar_id else None,
        "draft_scar_prompt": bool(iqc.draft_scar_prompt),
        "remarks": iqc.remarks,
        "batch_iqc_status": batch.iqc_status if batch else None,
        "version": iqc.version,
        "created_at": _iso(iqc.created_at),
        "updated_at": _iso(iqc.updated_at),
    }
    if detail:
        out["results"] = [result_out(r) for r in iqc.results]
        out["photos"] = [photo_out(p) for p in iqc.photos]
        out["batch"] = batch_out(batch) if batch else None
    return out


def _iqc_loaded(db, iqc_id):
    return (db.query(sm.IqcInspection)
            .options(joinedload(sm.IqcInspection.batch)
                     .joinedload(sm.MaterialBatch.grn),
                     joinedload(sm.IqcInspection.batch)
                     .joinedload(sm.MaterialBatch.part),
                     joinedload(sm.IqcInspection.batch)
                     .joinedload(sm.MaterialBatch.supplier),
                     joinedload(sm.IqcInspection.batch)
                     .joinedload(sm.MaterialBatch.supplier_material),
                     joinedload(sm.IqcInspection.batch)
                     .joinedload(sm.MaterialBatch.part_revision),
                     joinedload(sm.IqcInspection.supplier),
                     joinedload(sm.IqcInspection.inspector),
                     joinedload(sm.IqcInspection.results),
                     joinedload(sm.IqcInspection.photos))
            .filter(sm.IqcInspection.id == iqc_id).first())


def _iqc_or_404(db, iqc_id):
    iqc = _iqc_loaded(db, iqc_id)
    if iqc is None:
        raise ApiError(404, "NOT_FOUND", "IQC inspection not found")
    return iqc


def create_iqc(db, user, payload):
    """Returns (iqc, replayed). Caller commits."""
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", max_length=128)
    if client_event_id:
        existing = (db.query(sm.IqcInspection)
                    .filter_by(client_event_id=client_event_id).first())
        if existing is not None:
            return _iqc_or_404(db, existing.id), True
    batch = _batch_loaded(db, batch_id=payload.get("batch_id"),
                          lot_code=payload.get("internal_lot_code"))
    if batch is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Material batch not found (batch_id or "
                       "internal_lot_code)",
                       {"fields": {"batch_id": ["not found"]}})
    _segregation_check(db, user, batch, "CREATE_IQC")
    if batch.iqc_status != "PENDING_IQC":
        deny(db, user, "CREATE_IQC", "material_batch", batch.id,
             f"batch_status_{batch.iqc_status.lower()}", 409,
             "CONFLICT",
             f"Lot {batch.internal_lot_code} is {batch.iqc_status}; "
             "IQC can only start on a PENDING_IQC lot",
             {"iqc_status": batch.iqc_status})
    draft = (db.query(sm.IqcInspection)
             .filter_by(batch_id=batch.id, verdict="DRAFT").first())
    if draft is not None:
        if draft.inspector_id == user.id:
            return _iqc_or_404(db, draft.id), True
        deny(db, user, "CREATE_IQC", "material_batch", batch.id,
             "iqc_draft_exists", 409, "CONFLICT",
             f"An IQC draft ({draft.iqc_number}) already exists "
             "for this lot",
             {"existing_iqc_id": str(draft.id),
              "iqc_number": draft.iqc_number})
    sample = _dec(payload.get("sample_qty") or 0, "sample_qty")
    if sample > Decimal(str(batch.qty_received)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "sample_qty cannot exceed qty_received",
                       {"fields": {"sample_qty": ["exceeds lot qty"]}})
    year = datetime.now(IST).year
    seq = _next_code(db, sm.IqcInspection.iqc_number,
                     f"IQC-{year}-", r"IQC-\d{4}-(\d+)")
    iqc = sm.IqcInspection(
        iqc_number=f"IQC-{year}-{seq:04d}",
        client_event_id=client_event_id,
        batch_id=batch.id, supplier_id=batch.supplier_id,
        inspector_id=user.id, inspection_mode=mode_for_batch(batch),
        sample_qty=sample, inspected_qty=Decimal("0"),
        rejected_qty=Decimal("0"), verdict="DRAFT",
        decision_reasons=[],
        remarks=_clean(payload.get("remarks"), "remarks",
                       max_length=2000))
    db.add(iqc)
    db.flush()
    audit(db, user, "IQC_CREATED", "iqc_inspection", iqc.id,
          after={"iqc_number": iqc.iqc_number,
                 "internal_lot_code": batch.internal_lot_code,
                 "inspection_mode": iqc.inspection_mode,
                 "sample_qty": float(sample)})
    return _iqc_or_404(db, iqc.id), False


def assert_can_edit_iqc(db, user, iqc_id, action):
    """Owner-inspector + segregation + DRAFT gate for mutations."""
    iqc = _iqc_or_404(db, iqc_id)
    _segregation_check(db, user, iqc.batch, action, entity_id=iqc.id)
    if iqc.inspector_id != user.id:
        deny(db, user, action, "iqc_inspection", iqc.id,
             "not_iqc_inspector", 403, "FORBIDDEN",
             "Only the IQC inspector who started this inspection "
             "can record its results/photos or submit it")
    if iqc.verdict != "DRAFT":
        deny(db, user, action, "iqc_inspection", iqc.id,
             "iqc_already_decided", 409, "CONFLICT",
             f"{iqc.iqc_number} is already {iqc.verdict}; a decided "
             "IQC is never edited",
             {"verdict": iqc.verdict})
    return iqc


def _forced_verdict(spec_min, spec_max, measured, verdict):
    """Numeric out-of-spec is NG whatever the client claimed."""
    if measured is not None and (
            (spec_min is not None and measured < spec_min)
            or (spec_max is not None and measured > spec_max)):
        return "NG", True
    return verdict, False


def put_iqc_results(db, user, iqc_id, payload):
    iqc = assert_can_edit_iqc(db, user, iqc_id, "IQC_RESULTS")
    rows = payload.get("results")
    if rows is None or not isinstance(rows, list):
        raise ApiError(422, "VALIDATION_ERROR",
                       "results list is required",
                       {"fields": {"results": ["required"]}})
    if len(rows) > 200:
        raise ApiError(422, "VALIDATION_ERROR",
                       "too many result rows (max 200)",
                       {"fields": {"results": ["too many"]}})
    prepared = []
    for index, row in enumerate(rows):
        label = _clean(row.get("check_label"),
                       f"results[{index}].check_label",
                       required=True, max_length=255)
        spec_min = (_dec(row["spec_min"], "spec_min")
                    if row.get("spec_min") is not None else None)
        spec_max = (_dec(row["spec_max"], "spec_max")
                    if row.get("spec_max") is not None else None)
        # spec bounds may legitimately be negative (e.g. -0.05 mm)
        for key in ("spec_min", "spec_max", "measured_value"):
            if row.get(key) is not None:
                try:
                    val = Decimal(str(row[key]))
                except Exception:
                    raise ApiError(
                        422, "VALIDATION_ERROR",
                        f"{key} must be a number",
                        {"fields": {key: ["invalid number"]}})
                if key == "spec_min":
                    spec_min = val
                elif key == "spec_max":
                    spec_max = val
        measured = (Decimal(str(row["measured_value"]))
                    if row.get("measured_value") is not None else None)
        if (spec_min is not None and spec_max is not None
                and spec_min > spec_max):
            raise ApiError(422, "VALIDATION_ERROR",
                           "spec_min cannot exceed spec_max",
                           {"fields": {"spec_min": ["above spec_max"]}})
        verdict = _enum(row.get("verdict"), sm.IQC_RESULT_VERDICTS,
                        f"results[{index}].verdict", default="NA")
        verdict, forced = _forced_verdict(spec_min, spec_max,
                                          measured, verdict)
        prepared.append(sm.IqcResult(
            iqc_id=iqc.id, check_label=label,
            is_mandatory=bool(row.get("is_mandatory", True)),
            spec_min=spec_min, spec_max=spec_max,
            unit=_clean(row.get("unit"), "unit", max_length=32),
            measured_value=measured, verdict=verdict,
            remark=_clean(row.get("remark"), "remark",
                          max_length=2000),
            sort_order=index))
    for old in list(iqc.results):
        db.delete(old)
    db.flush()
    for row in prepared:
        db.add(row)
    for field in ("sample_qty", "inspected_qty", "rejected_qty"):
        if payload.get(field) is not None:
            setattr(iqc, field, _dec(payload[field], field))
    if payload.get("remarks") is not None:
        iqc.remarks = _clean(payload["remarks"], "remarks",
                             max_length=2000)
    _validate_iqc_qtys(iqc)
    iqc.version += 1
    db.flush()
    audit(db, user, "IQC_RESULTS_RECORDED", "iqc_inspection", iqc.id,
          after={"iqc_number": iqc.iqc_number,
                 "result_count": len(prepared),
                 "ng_count": sum(1 for r in prepared
                                 if r.verdict == "NG")})
    db.expire(iqc)  # replaced results collection must reload fresh
    return _iqc_or_404(db, iqc.id)


def _validate_iqc_qtys(iqc):
    if Decimal(str(iqc.rejected_qty)) > Decimal(str(iqc.inspected_qty)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "rejected_qty cannot exceed inspected_qty",
                       {"fields": {"rejected_qty": ["exceeds inspected"]}})
    batch = iqc.batch
    if batch is not None and Decimal(str(iqc.inspected_qty)) > Decimal(
            str(batch.qty_received)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "inspected_qty cannot exceed lot qty_received",
                       {"fields": {"inspected_qty": ["exceeds lot qty"]}})


def add_iqc_photo(db, user, iqc, kind, object_key, file_name,
                  content_type, size_bytes, sha256):
    photo = sm.IqcPhoto(
        iqc_id=iqc.id, kind=kind, object_key=object_key,
        file_name=file_name, content_type=content_type,
        size_bytes=size_bytes, sha256=sha256, uploaded_by=user.id)
    db.add(photo)
    iqc.version += 1
    db.flush()
    audit(db, user, "IQC_PHOTO_UPLOADED", "iqc_inspection", iqc.id,
          after={"iqc_number": iqc.iqc_number, "kind": kind,
                 "sha256": sha256, "object_key": object_key})
    return photo


def _coa_present(iqc) -> bool:
    batch = iqc.batch
    if batch is not None and batch.grn is not None \
            and batch.grn.coa_object_key:
        return True
    return any(p.kind == "COA" for p in iqc.photos)


def compute_iqc_verdict(iqc):
    """Returns (verdict, reasons[]). Rules (documented, no invented
    AQL acceptance numbers — any rejected sample qty rejects):
    - expired lot -> REJECTED
    - rejected_qty > 0 or mandatory NG -> REJECTED
    - TIGHTENED: any NG -> REJECTED; COA + evidence photo
      mandatory, missing -> ON_HOLD; NA anywhere -> ON_HOLD
    - NORMAL: non-mandatory NG / mandatory NA -> ON_HOLD
    - SKIP_LOT: doc check only is allowed (no results) but COA
      mandatory for traceability, missing -> ON_HOLD; any NG
      result present still rejects/holds as NORMAL
    - otherwise ACCEPTED
    """
    reasons = []

    def add(code, message, severity):
        reasons.append({"code": code, "message": message,
                        "severity": severity})

    batch = iqc.batch
    mode = iqc.inspection_mode
    results = list(iqc.results)
    if batch is not None and batch_expired(batch):
        add("MATERIAL_EXPIRED",
            f"Lot expired on {batch.expiry_date}", "REJECT")
    if Decimal(str(iqc.rejected_qty)) > 0:
        add("SAMPLE_REJECTS",
            f"{float(iqc.rejected_qty):g} of "
            f"{float(iqc.inspected_qty):g} inspected rejected",
            "REJECT")
    for r in results:
        verdict, forced = _forced_verdict(
            Decimal(str(r.spec_min)) if r.spec_min is not None else None,
            Decimal(str(r.spec_max)) if r.spec_max is not None else None,
            Decimal(str(r.measured_value))
            if r.measured_value is not None else None,
            r.verdict)
        if verdict == "NG":
            if r.is_mandatory or mode == "TIGHTENED":
                add("MANDATORY_CHECK_NG" if r.is_mandatory
                    else "TIGHTENED_CHECK_NG",
                    f"Check NG: {r.check_label}"
                    + (" (measured out of spec)" if forced else ""),
                    "REJECT")
            else:
                add("CHECK_NG", f"Check NG: {r.check_label}", "HOLD")
        elif verdict == "NA" and (r.is_mandatory
                                  or mode == "TIGHTENED"):
            add("MANDATORY_CHECK_NA" if r.is_mandatory
                else "TIGHTENED_CHECK_NA",
                f"Check not done (NA): {r.check_label}", "HOLD")
    if mode in ("TIGHTENED", "SKIP_LOT") and not _coa_present(iqc):
        add("COA_MISSING",
            f"COA is mandatory in {mode} mode and none is attached "
            "(GRN COA or IQC COA photo)", "HOLD")
    if mode == "TIGHTENED" and not any(
            p.kind in ("PACKAGING", "LABEL", "SAMPLE", "DEFECT")
            for p in iqc.photos):
        add("PHOTO_MISSING",
            "Evidence photo (packaging/label/sample) is mandatory "
            "in TIGHTENED mode", "HOLD")
    if any(r["severity"] == "REJECT" for r in reasons):
        return "REJECTED", reasons
    if any(r["severity"] == "HOLD" for r in reasons):
        return "ON_HOLD", reasons
    add("ALL_CHECKS_OK",
        f"All {len(results)} check(s) OK in {mode} mode", "INFO")
    return "ACCEPTED", reasons


def _auto_quarantine(db, user, iqc, verdict, reasons):
    """Create/link the containment hold for ON_HOLD/REJECTED.
    Idempotent on client_event_id iqc:<id>; qty = the lot's full
    quarantined qty (nothing of this lot reaches production)."""
    from . import containment_models as cm
    from .containment_service import _next_hold_tag
    from .services import notify_role
    batch = iqc.batch
    client_event_id = f"iqc:{iqc.id}"
    existing = (db.query(cm.QuarantineRecord)
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        return existing
    qty = Decimal(str(batch.qty_quarantined))
    if qty <= 0:
        qty = Decimal(str(batch.qty_received))
    unit = {"NOS": "PCS", "PCS": "PCS", "KG": "KG",
            "BIN": "BIN"}.get((batch.unit or "NOS").upper(), "PCS")
    reason_text = "; ".join(r["message"] for r in reasons
                            if r["severity"] in ("REJECT", "HOLD"))
    record = cm.QuarantineRecord(
        hold_tag_no=_next_hold_tag(db),
        client_event_id=client_event_id,
        inspection_id=None, ncr_id=None,
        machine_id=None, area_id=None,
        material_batch_id=batch.id,
        source_type=("IQC_REJECT" if verdict == "REJECTED"
                     else "IQC_HOLD"),
        part_id=batch.part_id,
        part_revision_id=batch.part_revision_id,
        batch_lot=batch.internal_lot_code,
        material_lot=batch.internal_lot_code,
        supplier_lot=batch.supplier_batch_no,
        qty_initial=qty, qty_remaining=qty, qty_unit=unit,
        status="HOLD",
        current_location=batch.storage_bin or "Incoming IQC hold area",
        reason=(f"IQC {verdict} ({iqc.iqc_number}, lot "
                f"{batch.internal_lot_code}): {reason_text}"),
        held_by=user.id, version=1)
    db.add(record)
    db.flush()
    db.add(cm.QuarantineMovement(
        quarantine_id=record.id, movement_type="HOLD_IN",
        qty_delta=qty, qty_after=qty, from_location=None,
        to_location=record.current_location, remarks=record.reason,
        client_event_id=f"{client_event_id}:hold-in",
        performed_by=user.id))
    db.flush()
    audit(db, user, "QUARANTINE_CREATED", "quarantine_record",
          record.id,
          after={"hold_tag_no": record.hold_tag_no,
                 "source_type": record.source_type,
                 "material_batch_id": str(batch.id),
                 "internal_lot_code": batch.internal_lot_code,
                 "qty_initial": float(qty), "qty_unit": unit,
                 "iqc_number": iqc.iqc_number})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "QUARANTINE_CREATED",
            f"IQC hold {record.hold_tag_no}",
            f"Lot {batch.internal_lot_code} is {verdict} at IQC "
            f"({iqc.iqc_number}); {float(qty):g} {unit} quarantined. "
            "Release needs a different QE/QM (four-eyes).",
            entity_type="quarantine_record", entity_id=record.id,
            dedupe_prefix=f"iqc-quarantine:{record.id}:{role}",
            exclude_user_id=user.id)
    return record


def _refresh_grn_status(db, grn_id):
    grn = db.query(sm.GrnReceipt).filter_by(id=grn_id).first()
    if grn is None or grn.status in ("CANCELLED", "RETURNED"):
        return
    statuses = [b.iqc_status for b in db.query(sm.MaterialBatch)
                .filter_by(grn_id=grn_id).all()]
    if not statuses:
        return
    if all(s in ("ACCEPTED", "RELEASED", "CONSUMED")
           for s in statuses):
        grn.status = "ACCEPTED"
    elif all(s in ("REJECTED", "RETURNED", "EXPIRED")
             for s in statuses):
        grn.status = "REJECTED"
    elif any(s != "PENDING_IQC" for s in statuses):
        grn.status = "PARTIALLY_ACCEPTED"


def submit_iqc(db, user, iqc_id, payload=None):
    """Compute verdict; auto-quarantine ON_HOLD/REJECTED; REJECTED
    raises the draft-SCAR prompt flag (full SCAR is SQM-3).
    Re-submit of a decided IQC replays the decision (offline-safe,
    never a second quarantine hold)."""
    payload = payload or {}
    iqc = _iqc_or_404(db, iqc_id)
    _segregation_check(db, user, iqc.batch, "IQC_SUBMIT",
                       entity_id=iqc.id)
    if iqc.inspector_id != user.id:
        deny(db, user, "IQC_SUBMIT", "iqc_inspection", iqc.id,
             "not_iqc_inspector", 403, "FORBIDDEN",
             "Only the IQC inspector who started this inspection "
             "can submit it")
    if iqc.verdict != "DRAFT":
        return iqc, True
    for field in ("sample_qty", "inspected_qty", "rejected_qty"):
        if payload.get(field) is not None:
            setattr(iqc, field, _dec(payload[field], field))
    if payload.get("remarks") is not None:
        iqc.remarks = _clean(payload["remarks"], "remarks",
                             max_length=2000)
    _validate_iqc_qtys(iqc)
    mode = iqc.inspection_mode
    if mode != "SKIP_LOT":
        if not iqc.results:
            raise ApiError(422, "VALIDATION_ERROR",
                           "At least one checklist result is "
                           f"required in {mode} mode",
                           {"fields": {"results": ["required"]}})
        if Decimal(str(iqc.inspected_qty)) <= 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "inspected_qty must be greater than zero "
                           f"in {mode} mode",
                           {"fields": {"inspected_qty": ["must be > 0"]}})
    if mode == "TIGHTENED" and Decimal(str(iqc.sample_qty)) > 0 \
            and Decimal(str(iqc.inspected_qty)) < Decimal(
                str(iqc.sample_qty)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "TIGHTENED mode: inspected_qty must cover "
                       "the full sample_qty",
                       {"fields": {"inspected_qty": ["below sample"]}})
    verdict, reasons = compute_iqc_verdict(iqc)
    batch = iqc.batch
    iqc.verdict = verdict
    iqc.decision_reasons = reasons
    iqc.decided_by = user.id
    iqc.decided_at = _now()
    iqc.draft_scar_prompt = verdict == "REJECTED"
    iqc.version += 1
    batch.iqc_status = verdict
    batch.version += 1
    db.flush()
    quarantine = None
    if verdict in ("ON_HOLD", "REJECTED"):
        quarantine = _auto_quarantine(db, user, iqc, verdict, reasons)
        iqc.quarantine_id = quarantine.id
        db.flush()
    _refresh_grn_status(db, batch.grn_id)
    # SQM-3 effectiveness: clean-lot counting / repeat-defect
    # SCAR re-open + TIGHTENED (same transaction as the verdict).
    on_iqc_decided(db, user, iqc)
    audit(db, user, "IQC_SUBMITTED", "iqc_inspection", iqc.id,
          after={"iqc_number": iqc.iqc_number,
                 "internal_lot_code": batch.internal_lot_code,
                 "inspection_mode": mode, "verdict": verdict,
                 "decision_reasons": reasons,
                 "quarantine_id": (str(quarantine.id)
                                   if quarantine else None),
                 "hold_tag_no": (quarantine.hold_tag_no
                                 if quarantine else None),
                 "draft_scar_prompt": iqc.draft_scar_prompt})
    return _iqc_or_404(db, iqc.id), False


def list_iqc(db, *, verdict=None, batch_id=None, supplier_id=None,
             inspector_id=None, search=None, page=1, page_size=50):
    query = (db.query(sm.IqcInspection)
             .options(joinedload(sm.IqcInspection.batch)
                      .joinedload(sm.MaterialBatch.grn),
                      joinedload(sm.IqcInspection.batch)
                      .joinedload(sm.MaterialBatch.part),
                      joinedload(sm.IqcInspection.supplier),
                      joinedload(sm.IqcInspection.inspector)))
    if verdict:
        query = query.filter(sm.IqcInspection.verdict == _enum(
            verdict, sm.IQC_VERDICTS, "verdict"))
    if batch_id:
        query = query.filter(sm.IqcInspection.batch_id == batch_id)
    if supplier_id:
        query = query.filter(
            sm.IqcInspection.supplier_id == supplier_id)
    if inspector_id:
        query = query.filter(
            sm.IqcInspection.inspector_id == inspector_id)
    if search:
        like = f"%{search.strip()}%"
        query = query.join(
            sm.MaterialBatch,
            sm.MaterialBatch.id == sm.IqcInspection.batch_id).filter(
                or_(sm.IqcInspection.iqc_number.ilike(like),
                    sm.MaterialBatch.internal_lot_code.ilike(like),
                    sm.MaterialBatch.supplier_batch_no.ilike(like)))
    total = query.count()
    rows = (query.order_by(sm.IqcInspection.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [iqc_out(r, detail=False) for r in rows],
            "total": total, "page": page, "page_size": page_size}


def release_batch(db, user, batch_id, payload=None):
    """Issue an ACCEPTED lot to production: quarantined -> available.
    409 (audited BATCH_RELEASE_DENIED) for any non-ACCEPTED or
    expired lot, whoever asks. Partial qty keeps ACCEPTED until
    the quarantined remainder is fully issued (then RELEASED)."""
    payload = payload or {}
    batch = _batch_loaded(db, batch_id=batch_id)
    if batch is None:
        raise ApiError(404, "NOT_FOUND", "Material batch not found")
    if batch_expired(batch):
        if batch.iqc_status in ("ACCEPTED", "RELEASED"):
            batch.iqc_status = "EXPIRED"
            batch.version += 1
        deny(db, user, "BATCH_RELEASE", "material_batch", batch.id,
             "raw_material_expired", 409, "RAW_MATERIAL_EXPIRED",
             f"Lot {batch.internal_lot_code} expired on "
             f"{batch.expiry_date}; release blocked",
             {"iqc_status": batch.iqc_status,
              "expiry_date": _iso(batch.expiry_date)},
             audit_action="BATCH_RELEASE_DENIED")
    if batch.iqc_status != "ACCEPTED":
        deny(db, user, "BATCH_RELEASE", "material_batch", batch.id,
             f"batch_status_{batch.iqc_status.lower()}", 409,
             "RAW_MATERIAL_NOT_APPROVED",
             f"Lot {batch.internal_lot_code} is "
             f"{batch.iqc_status}; only an IQC ACCEPTED lot can be "
             "released to production",
             {"iqc_status": batch.iqc_status},
             audit_action="BATCH_RELEASE_DENIED")
    quarantined = Decimal(str(batch.qty_quarantined))
    qty = (_dec(payload["qty"], "qty")
           if payload.get("qty") is not None else quarantined)
    if qty <= 0 or qty > quarantined:
        raise ApiError(422, "VALIDATION_ERROR",
                       "qty must be greater than zero and no more "
                       "than qty_quarantined",
                       {"fields": {"qty": ["out of range"]}})
    batch.qty_quarantined = quarantined - qty
    batch.qty_available = Decimal(str(batch.qty_available)) + qty
    if batch.qty_quarantined == 0:
        batch.iqc_status = "RELEASED"
    batch.version += 1
    db.flush()
    _refresh_grn_status(db, batch.grn_id)
    audit(db, user, "BATCH_RELEASED", "material_batch", batch.id,
          after={"internal_lot_code": batch.internal_lot_code,
                 "qty_released": float(qty), "unit": batch.unit,
                 "qty_available": float(batch.qty_available),
                 "qty_quarantined": float(batch.qty_quarantined),
                 "iqc_status": batch.iqc_status,
                 "remarks": _clean(payload.get("remarks"), "remarks",
                                   max_length=2000)})
    return _batch_loaded(db, batch_id=batch.id)


def raw_material_reasons(db, material_batch_id, part_id=None):
    """Release-gate / FPA-start lot check. Returns (batch|None,
    blocking_reasons[]). Unknown, unapproved (not ACCEPTED/
    RELEASED), expired or wrong-part lots all block."""
    batch = _batch_loaded(db, batch_id=material_batch_id)
    if batch is None:
        return None, [{
            "code": "RAW_MATERIAL_NOT_APPROVED",
            "message": "Linked material lot was not found; "
                       "production release blocked",
            "material_batch_id": str(material_batch_id)}]
    reasons = []
    if part_id is not None and batch.part_id != part_id:
        reasons.append({
            "code": "RAW_MATERIAL_NOT_APPROVED",
            "message": f"Lot {batch.internal_lot_code} belongs to a "
                       "different part than this release",
            "material_batch_id": str(batch.id),
            "internal_lot_code": batch.internal_lot_code})
    if batch_expired(batch):
        reasons.append({
            "code": "RAW_MATERIAL_EXPIRED",
            "message": f"Lot {batch.internal_lot_code} expired on "
                       f"{batch.expiry_date}",
            "material_batch_id": str(batch.id),
            "internal_lot_code": batch.internal_lot_code,
            "expiry_date": _iso(batch.expiry_date)})
    elif batch.iqc_status not in ("ACCEPTED", "RELEASED"):
        reasons.append({
            "code": "RAW_MATERIAL_NOT_APPROVED",
            "message": f"Lot {batch.internal_lot_code} is "
                       f"{batch.iqc_status}; only an IQC ACCEPTED "
                       "lot may go to production",
            "material_batch_id": str(batch.id),
            "internal_lot_code": batch.internal_lot_code,
            "iqc_status": batch.iqc_status})
    return batch, reasons


def iqc_tv_counts(db) -> dict:
    """PII/vendor-free TV counts only: lots awaiting IQC and lots
    rejected at IQC today (plant IST day). No vendor, lot, PO or
    person data ever leaves through here."""
    try:
        pending = (db.query(func.count(sm.MaterialBatch.id))
                   .filter(sm.MaterialBatch.iqc_status
                           == "PENDING_IQC").scalar() or 0)
        ist_now = datetime.now(IST)
        day_start = ist_now.replace(hour=0, minute=0, second=0,
                                    microsecond=0)
        start_utc = day_start.astimezone(timezone.utc)
        end_utc = start_utc + timedelta(days=1)
        rejected = (db.query(func.count(sm.IqcInspection.id))
                    .filter(sm.IqcInspection.verdict == "REJECTED",
                            sm.IqcInspection.decided_at >= start_utc,
                            sm.IqcInspection.decided_at < end_utc)
                    .scalar() or 0)
    except Exception:
        db.rollback()
        return {"iqc_pending_count": 0, "iqc_rejected_today": 0}
    return {"iqc_pending_count": int(pending),
            "iqc_rejected_today": int(rejected)}


# ================= SQM Phase 3: scorecard / SCAR / reports =================
# Formulas (blueprint p.5, task-locked):
#   decided_lots = lots ACCEPTED-family (ACCEPTED/RELEASED/CONSUMED)
#     + REJECTED + RETURNED (RTV). PENDING_IQC/ON_HOLD/EXPIRED and
#     DRAFT IQCs are excluded — pending work never dilutes a score.
#   acceptance_rate = accepted/decided*100, rejection_rate likewise,
#   defect_ppm = rejected_qty/inspected_qty*1e6 over decided IQCs,
#   on_time_scar_pct = SCAR responses received by due date / due SCARs,
#   composite = weighted(acceptance, scar timeliness, repeat score)
#     with weights from the versioned config; a missing component
#     (no due SCARs) renormalizes the remaining weights, never
#     invents a 100. repeat_score = max(0, 100 - 25*max(0,
#     recent_rejects-1)) over the config repeat window.
#   Tier A >= tier_a_min (min lots), B >= tier_b_min, C >= tier_c_min,
#   CRITICAL below that or >= critical_reject_count rejects.
#   Zero / below-min-lots: every rate + composite is null ("No
#   Data"), tier UNRATED — except CRITICAL on reject count alone,
#   which must never hide behind UNRATED. Counts always shown.

ACCEPTED_LOT_STATUSES = ("ACCEPTED", "RELEASED", "CONSUMED")
REJECTED_LOT_STATUSES = ("REJECTED", "RETURNED")  # RETURNED = RTV
DECIDED_LOT_STATUSES = ACCEPTED_LOT_STATUSES + REJECTED_LOT_STATUSES


def _aware(value):
    if value is None:
        return None
    return (value if value.tzinfo else
            value.replace(tzinfo=timezone.utc))


def config_out(c) -> dict:
    return {
        "id": str(c.id), "version_no": c.version_no,
        "is_active": bool(c.is_active), "is_demo": bool(c.is_demo),
        "sop_ref": c.sop_ref, "disclaimer": c.disclaimer,
        "acceptance_weight": c.acceptance_weight,
        "scar_timeliness_weight": c.scar_timeliness_weight,
        "repeat_penalty_weight": c.repeat_penalty_weight,
        "tier_a_min": c.tier_a_min, "tier_b_min": c.tier_b_min,
        "tier_c_min": c.tier_c_min, "min_lots": c.min_lots,
        "critical_reject_count": c.critical_reject_count,
        "effectiveness_clean_lots": c.effectiveness_clean_lots,
        "scar_response_days": c.scar_response_days,
        "repeat_window_days": c.repeat_window_days,
        "repeat_threshold": c.repeat_threshold,
        "approved_by": (str(c.approved_by)
                        if c.approved_by else None),
        "approved_at": _iso(c.approved_at),
        "created_by": str(c.created_by) if c.created_by else None,
        "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at),
    }


def active_scorecard_config(db):
    """Active config; lazily seeds the DEMO v1 on a pre-SQM-3 DB so
    scorecards never crash or silently use hidden weights."""
    config = (db.query(sm.SupplierScorecardConfig)
              .filter_by(is_active=True)
              .order_by(sm.SupplierScorecardConfig.version_no.desc())
              .first())
    if config is None:
        highest = (db.query(func.max(
            sm.SupplierScorecardConfig.version_no)).scalar() or 0)
        config = sm.SupplierScorecardConfig(
            version_no=highest + 1, is_active=True, is_demo=True)
        db.add(config)
        db.flush()
    return config


def list_scorecard_configs(db):
    active_scorecard_config(db)
    rows = (db.query(sm.SupplierScorecardConfig)
            .order_by(sm.SupplierScorecardConfig.version_no.desc())
            .all())
    return {"data": [config_out(c) for c in rows],
            "total": len(rows)}


def _num(payload, field, default, *, lo=None, hi=None, integer=False):
    value = payload.get(field)
    if value is None:
        return default
    try:
        value = int(value) if integer else float(value)
    except (TypeError, ValueError):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    if lo is not None and value < lo:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be >= {lo}",
                       {"fields": {field: ["out of range"]}})
    if hi is not None and value > hi:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be <= {hi}",
                       {"fields": {field: ["out of range"]}})
    return value


def create_scorecard_config(db, user, payload):
    """QM only (router sqm:scorecard_config). Creates a NEW version
    and deactivates the old one — history is never edited."""
    payload = payload or {}
    current = active_scorecard_config(db)
    weights = {
        "acceptance_weight": _num(payload, "acceptance_weight",
                                  current.acceptance_weight,
                                  lo=0, hi=100),
        "scar_timeliness_weight": _num(
            payload, "scar_timeliness_weight",
            current.scar_timeliness_weight, lo=0, hi=100),
        "repeat_penalty_weight": _num(
            payload, "repeat_penalty_weight",
            current.repeat_penalty_weight, lo=0, hi=100),
    }
    if abs(sum(weights.values()) - 100.0) > 0.01:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "Scorecard weights must sum to 100 "
            f"(got {sum(weights.values()):g})",
            {"fields": {"weights": ["must sum to 100"]}})
    tiers = {
        "tier_a_min": _num(payload, "tier_a_min", current.tier_a_min,
                           lo=0, hi=100),
        "tier_b_min": _num(payload, "tier_b_min", current.tier_b_min,
                           lo=0, hi=100),
        "tier_c_min": _num(payload, "tier_c_min", current.tier_c_min,
                           lo=0, hi=100),
    }
    if not (tiers["tier_c_min"] < tiers["tier_b_min"]
            < tiers["tier_a_min"]):
        raise ApiError(422, "VALIDATION_ERROR",
                       "Tier bands must satisfy C < B < A",
                       {"fields": {"tier_a_min": ["band order"]}})
    sop_ref = _clean(payload.get("sop_ref"), "sop_ref",
                     max_length=128)
    is_demo = payload.get("is_demo")
    is_demo = (not sop_ref) if is_demo is None else bool(is_demo)
    if not is_demo and not sop_ref:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "A non-demo (official SOP) config requires sop_ref",
            {"fields": {"sop_ref": ["required when is_demo=false"]}})
    disclaimer = (_clean(payload.get("disclaimer"), "disclaimer",
                         max_length=2000)
                  or sm.SCORECARD_DISCLAIMER)
    for row in db.query(sm.SupplierScorecardConfig).filter_by(
            is_active=True).all():
        row.is_active = False
    config = sm.SupplierScorecardConfig(
        version_no=current.version_no + 1, is_active=True,
        is_demo=is_demo, sop_ref=sop_ref, disclaimer=disclaimer,
        min_lots=_num(payload, "min_lots", current.min_lots,
                      lo=1, hi=1000, integer=True),
        critical_reject_count=_num(
            payload, "critical_reject_count",
            current.critical_reject_count, lo=1, hi=1000,
            integer=True),
        effectiveness_clean_lots=_num(
            payload, "effectiveness_clean_lots",
            current.effectiveness_clean_lots, lo=1, hi=100,
            integer=True),
        scar_response_days=_num(payload, "scar_response_days",
                                current.scar_response_days, lo=1,
                                hi=365, integer=True),
        repeat_window_days=_num(payload, "repeat_window_days",
                                current.repeat_window_days, lo=1,
                                hi=3650, integer=True),
        repeat_threshold=_num(payload, "repeat_threshold",
                              current.repeat_threshold, lo=2,
                              hi=100, integer=True),
        approved_by=None if is_demo else user.id,
        approved_at=None if is_demo else _now(),
        created_by=user.id, **weights, **tiers)
    db.add(config)
    db.flush()
    audit(db, user, "SCORECARD_CONFIG_UPDATED",
          "supplier_scorecard_config", config.id,
          before={"version_no": current.version_no},
          after={"version_no": config.version_no,
                 "is_demo": is_demo, "sop_ref": sop_ref,
                 **weights, **tiers,
                 "min_lots": config.min_lots,
                 "effectiveness_clean_lots":
                     config.effectiveness_clean_lots})
    return config


def _period_bounds(date_from=None, date_to=None):
    """(start, end_exclusive) aware UTC; date strings are whole
    days. Invalid input is a 422, never a silent ignore."""
    def parse(value, field):
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return _aware(value)
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day,
                            tzinfo=timezone.utc)
        text = str(value).strip()
        try:
            if len(text) == 10:
                d = date.fromisoformat(text)
                return datetime(d.year, d.month, d.day,
                                tzinfo=timezone.utc)
            return _aware(datetime.fromisoformat(
                text.replace("Z", "+00:00")))
        except ValueError:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"{field} must be YYYY-MM-DD",
                           {"fields": {field: ["invalid date"]}})
    start = parse(date_from, "date_from")
    end = parse(date_to, "date_to")
    if end is not None and isinstance(date_to, (str, date)) \
            and not isinstance(date_to, datetime) \
            and len(str(date_to).strip()) == 10:
        end = end + timedelta(days=1)
    if start and end and end <= start:
        raise ApiError(422, "VALIDATION_ERROR",
                       "date_to must be after date_from",
                       {"fields": {"date_to": ["before date_from"]}})
    return start, end


def _round(value, digits=2):
    return None if value is None else round(float(value), digits)


def compute_scorecard(db, supplier, *, date_from=None, date_to=None,
                      config=None, part_id=None, category=None):
    """SQL-aggregated scorecard for one supplier (see header)."""
    from . import ncr_models as nm
    config = config or active_scorecard_config(db)
    start, end = _period_bounds(date_from, date_to)
    batch_q = db.query(
        func.count(sm.MaterialBatch.id),
        func.sum(case((sm.MaterialBatch.iqc_status.in_(
            ACCEPTED_LOT_STATUSES), 1), else_=0)),
        func.sum(case((sm.MaterialBatch.iqc_status.in_(
            REJECTED_LOT_STATUSES), 1), else_=0)),
        func.sum(case((sm.MaterialBatch.iqc_status == "RETURNED",
                       1), else_=0)),
        func.sum(case((sm.MaterialBatch.iqc_status == "PENDING_IQC",
                       1), else_=0)),
        func.sum(case((sm.MaterialBatch.iqc_status == "ON_HOLD",
                       1), else_=0)),
    ).filter(sm.MaterialBatch.supplier_id == supplier.id)
    if part_id:
        batch_q = batch_q.filter(sm.MaterialBatch.part_id == part_id)
    if category:
        batch_q = batch_q.filter(
            sm.MaterialBatch.material_category == category)
    if start:
        batch_q = batch_q.filter(sm.MaterialBatch.created_at >= start)
    if end:
        batch_q = batch_q.filter(sm.MaterialBatch.created_at < end)
    (total_lots, accepted, rejected, rtv, pending,
     on_hold) = [int(v or 0) for v in batch_q.one()]
    decided = accepted + rejected

    iqc_q = db.query(
        func.coalesce(func.sum(sm.IqcInspection.inspected_qty), 0),
        func.coalesce(func.sum(sm.IqcInspection.rejected_qty), 0),
    ).filter(sm.IqcInspection.supplier_id == supplier.id,
             sm.IqcInspection.verdict.in_(("ACCEPTED", "REJECTED")))
    if part_id or category:
        iqc_q = iqc_q.join(
            sm.MaterialBatch,
            sm.MaterialBatch.id == sm.IqcInspection.batch_id)
        if part_id:
            iqc_q = iqc_q.filter(sm.MaterialBatch.part_id == part_id)
        if category:
            iqc_q = iqc_q.filter(
                sm.MaterialBatch.material_category == category)
    if start:
        iqc_q = iqc_q.filter(sm.IqcInspection.decided_at >= start)
    if end:
        iqc_q = iqc_q.filter(sm.IqcInspection.decided_at < end)
    inspected_qty, rejected_qty = iqc_q.one()
    inspected_qty = float(inspected_qty or 0)
    rejected_qty = float(rejected_qty or 0)

    now = _now()
    scar_q = db.query(nm.NcrRecord).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.supplier_id == supplier.id)
    scars = scar_q.all()
    due_scars = [s for s in scars
                 if s.supplier_response_due_at
                 and _aware(s.supplier_response_due_at) <= (end or now)
                 and (not start or _aware(
                     s.supplier_response_due_at) >= start)]
    on_time = sum(
        1 for s in due_scars
        if s.supplier_response_received_at
        and _aware(s.supplier_response_received_at)
        <= _aware(s.supplier_response_due_at))
    open_scars = sum(1 for s in scars if s.status == "OPEN")
    overdue_scars = sum(
        1 for s in scars if s.status == "OPEN"
        and s.supplier_response_due_at
        and not s.supplier_response_received_at
        and _aware(s.supplier_response_due_at) < now)

    window_start = (end or now) - timedelta(
        days=config.repeat_window_days)
    recent_rejects = int(db.query(func.count(sm.MaterialBatch.id))
                         .filter(
                             sm.MaterialBatch.supplier_id
                             == supplier.id,
                             sm.MaterialBatch.iqc_status.in_(
                                 REJECTED_LOT_STATUSES),
                             sm.MaterialBatch.created_at
                             >= window_start)
                         .scalar() or 0)

    enough = decided >= config.min_lots
    acceptance = (accepted / decided * 100
                  if enough and decided else None)
    rejection = (rejected / decided * 100
                 if enough and decided else None)
    ppm = (rejected_qty / inspected_qty * 1_000_000
           if enough and inspected_qty > 0 else None)
    on_time_pct = (on_time / len(due_scars) * 100
                   if enough and due_scars else None)
    repeat_score = max(0.0, 100.0 - 25.0 * max(0, recent_rejects - 1))
    composite = None
    if enough and acceptance is not None:
        components = [(acceptance, config.acceptance_weight),
                      (repeat_score, config.repeat_penalty_weight)]
        if on_time_pct is not None:
            components.append(
                (on_time_pct, config.scar_timeliness_weight))
        weight_sum = sum(w for _v, w in components)
        if weight_sum > 0:
            composite = (sum(v * w for v, w in components)
                         / weight_sum)
    if rejected >= config.critical_reject_count:
        tier = "CRITICAL"
    elif not enough or composite is None:
        tier = "UNRATED"
    elif composite >= config.tier_a_min:
        tier = "A"
    elif composite >= config.tier_b_min:
        tier = "B"
    elif composite >= config.tier_c_min:
        tier = "C"
    else:
        tier = "CRITICAL"
    return {
        "supplier_id": str(supplier.id),
        "supplier_code": supplier.supplier_code,
        "supplier_name": supplier.legal_name,
        "approval_status": supplier.approval_status,
        "total_lots": total_lots, "decided_lots": decided,
        "accepted_lots": accepted, "rejected_lots": rejected,
        "rtv_lots": rtv, "pending_lots": pending,
        "on_hold_lots": on_hold,
        "inspected_qty": inspected_qty,
        "rejected_qty": rejected_qty,
        "acceptance_rate": _round(acceptance),
        "rejection_rate": _round(rejection),
        "defect_ppm": _round(ppm, 1),
        "due_scars": len(due_scars), "on_time_scars": on_time,
        "on_time_scar_pct": _round(on_time_pct),
        "open_scars": open_scars, "overdue_scars": overdue_scars,
        "recent_rejected_lots": recent_rejects,
        "repeat_score": _round(repeat_score) if enough else None,
        "composite_score": _round(composite),
        "tier": tier,
        "score_label": ("No Data" if composite is None
                        else f"{composite:.1f}"),
        "min_lots": config.min_lots,
        "config_version": config.version_no,
        "config_is_demo": bool(config.is_demo),
        "disclaimer": config.disclaimer,
        "formula": (
            "decided=ACCEPTED/RELEASED/CONSUMED+REJECTED+RETURNED"
            "(RTV), pending/on-hold excluded; composite=weighted"
            "(acceptance, SCAR on-time, repeat score) per config "
            f"v{config.version_no}; null below {config.min_lots} "
            "decided lots"),
    }


def scorecard_for_supplier(db, supplier_id, **filters):
    supplier = _supplier_or_404(db, supplier_id)
    return compute_scorecard(db, supplier, **filters)


def recompute_supplier_cache(db, user, supplier_id):
    """Persist composite/tier cache from the live computation.
    CRITICAL is a real tier value (never folded into C)."""
    supplier = _supplier_or_404(db, supplier_id)
    card = compute_scorecard(db, supplier)
    supplier.cached_score = card["composite_score"]
    supplier.quality_tier = card["tier"]
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_SCORECARD_RECOMPUTED", "supplier",
          supplier.id,
          after={"supplier_code": supplier.supplier_code,
                 "composite_score": card["composite_score"],
                 "tier": card["tier"],
                 "decided_lots": card["decided_lots"],
                 "config_version": card["config_version"]})
    return card


def list_scorecards(db, *, status=None, tier=None, category=None,
                    search=None, date_from=None, date_to=None):
    config = active_scorecard_config(db)
    query = db.query(sm.Supplier).filter(
        sm.Supplier.deleted_at.is_(None))
    if status:
        query = query.filter(sm.Supplier.approval_status == _enum(
            status, sm.SUPPLIER_STATUSES, "status"))
    if category:
        cat = _enum(category, sm.MATERIAL_CATEGORIES, "category")
        query = query.join(
            sm.SupplierMaterial,
            sm.SupplierMaterial.supplier_id == sm.Supplier.id).filter(
                sm.SupplierMaterial.material_category == cat)
    if search:
        like = f"%{search.strip()}%"
        query = query.filter(or_(
            sm.Supplier.legal_name.ilike(like),
            sm.Supplier.supplier_code.ilike(like)))
    suppliers = query.distinct().order_by(
        sm.Supplier.supplier_code).all()
    cards = [compute_scorecard(db, s, date_from=date_from,
                               date_to=date_to, config=config)
             for s in suppliers]
    if tier:
        wanted = _enum(tier, sm.QUALITY_TIERS, "tier")
        cards = [c for c in cards if c["tier"] == wanted]
    distribution = {t: sum(1 for c in cards if c["tier"] == t)
                    for t in sm.QUALITY_TIERS}
    return {"data": cards, "total": len(cards),
            "tier_distribution": distribution,
            "config": config_out(config)}


# ---------------- SCAR (reuses ncr_records) ----------------

def _scar_or_404(db, scar_id):
    from . import ncr_models as nm
    from .ncr_service import get_record
    record = get_record(db, scar_id)
    if not record.is_scar:
        raise ApiError(404, "NOT_FOUND", "SCAR not found")
    return record


def scar_out(db, record, *, detail=True):
    from .ncr_service import record_out
    return record_out(db, record, detail=detail)


def _next_scar_number(db):
    from . import ncr_models as nm
    year = datetime.now(IST).year
    prefix = f"SCAR-{year}-"
    highest = 0
    for (number,) in (db.query(nm.NcrRecord.ncr_number)
                      .filter(nm.NcrRecord.ncr_number.like(
                          f"{prefix}%")).all()):
        match = re.fullmatch(r"SCAR-\d{4}-(\d+)", number or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1:04d}"


def _repeat_reject_count(db, supplier_id, part_id, config,
                         *, exclude_batch_id=None):
    since = _now() - timedelta(days=config.repeat_window_days)
    query = db.query(func.count(sm.MaterialBatch.id)).filter(
        sm.MaterialBatch.supplier_id == supplier_id,
        sm.MaterialBatch.part_id == part_id,
        sm.MaterialBatch.iqc_status.in_(REJECTED_LOT_STATUSES),
        sm.MaterialBatch.created_at >= since)
    if exclude_batch_id:
        query = query.filter(
            sm.MaterialBatch.id != exclude_batch_id)
    return int(query.scalar() or 0)


def issue_scar(db, user, payload):
    """Issue a SCAR from a rejected IQC lot (draft-SCAR prompt).
    Returns (record, replayed). Discipline is severity-tiered:
    minor isolated -> QUICK_CAPA; major/critical or repeat
    (>= config threshold rejected lots in the window, counting
    this lot) -> FULL_8D. Asking for QUICK_CAPA on a repeat/major
    defect is denied + audited, never silently downgraded."""
    from . import ncr_models as nm
    from .ncr_service import _active_user, _load
    payload = payload or {}
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", required=False,
                             max_length=128)
    if client_event_id:
        existing = (db.query(nm.NcrRecord)
                    .filter_by(client_event_id=client_event_id)
                    .first())
        if existing is not None:
            if not existing.is_scar:
                raise ApiError(409, "CONFLICT",
                               "client_event_id already used")
            return _load(db, existing.id), True
    iqc = None
    batch = None
    if payload.get("iqc_id"):
        iqc = _iqc_loaded(db, payload["iqc_id"])
        if iqc is None:
            raise ApiError(422, "VALIDATION_ERROR", "IQC not found",
                           {"fields": {"iqc_id": ["not found"]}})
        batch = iqc.batch
        if iqc.verdict != "REJECTED":
            deny(db, user, "ISSUE_SCAR", "iqc_inspection", iqc.id,
                 f"iqc_verdict_{iqc.verdict.lower()}", 409,
                 "CONFLICT",
                 f"SCAR can only be issued from a REJECTED IQC "
                 f"(this lot is {iqc.verdict})")
        if iqc.scar_id:
            existing = db.get(nm.NcrRecord, iqc.scar_id)
            if existing is not None:
                return _load(db, existing.id), True
    elif payload.get("batch_id") or payload.get("material_batch_id"):
        batch = _batch_loaded(
            db, batch_id=payload.get("batch_id")
            or payload.get("material_batch_id"))
        if batch is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Material batch not found",
                           {"fields": {"batch_id": ["not found"]}})
        if batch.iqc_status not in REJECTED_LOT_STATUSES:
            deny(db, user, "ISSUE_SCAR", "material_batch", batch.id,
                 f"batch_status_{batch.iqc_status.lower()}", 409,
                 "CONFLICT",
                 "SCAR can only be issued for a REJECTED/RTV lot "
                 f"(this lot is {batch.iqc_status})")
        iqc = (db.query(sm.IqcInspection)
               .filter_by(batch_id=batch.id, verdict="REJECTED")
               .order_by(sm.IqcInspection.decided_at.desc())
               .first())
        if iqc is not None:
            iqc = _iqc_loaded(db, iqc.id)
            if iqc.scar_id:
                existing = db.get(nm.NcrRecord, iqc.scar_id)
                if existing is not None:
                    return _load(db, existing.id), True
    else:
        raise ApiError(422, "VALIDATION_ERROR",
                       "iqc_id or batch_id is required to issue "
                       "a SCAR from a rejected lot",
                       {"fields": {"iqc_id": ["required"]}})
    supplier = batch.supplier or _supplier_or_404(
        db, batch.supplier_id)
    config = active_scorecard_config(db)
    severity = _enum(payload.get("severity"), nm.SEVERITIES,
                     "severity")
    discipline = _enum(payload.get("discipline"),
                       nm.SCAR_DISCIPLINES, "discipline")
    repeats = _repeat_reject_count(
        db, supplier.id, batch.part_id, config,
        exclude_batch_id=batch.id) + 1  # including this lot
    is_repeat = repeats >= config.repeat_threshold
    needs_full = (is_repeat or severity in ("MAJOR", "CRITICAL")
                  or discipline == "FULL_8D")
    if discipline == "QUICK_CAPA" and needs_full:
        deny(db, user, "ISSUE_SCAR", "material_batch", batch.id,
             "quick_capa_not_allowed", 409, "CONFLICT",
             "QUICK_CAPA is only for a minor isolated defect; "
             f"this is {'a repeat defect' if is_repeat else severity}"
             " — FULL_8D discipline applies")
    discipline = "FULL_8D" if needs_full else "QUICK_CAPA"
    if severity is None:
        severity = "MAJOR" if needs_full else "MINOR"
    if discipline == "FULL_8D" and severity == "MINOR":
        severity = "MAJOR"
    ng_labels = [r.check_label for r in (iqc.results if iqc else [])
                 if r.verdict == "NG"]
    defect_category = (_clean(payload.get("defect_category"),
                              "defect_category")
                       or (ng_labels[0] if ng_labels else None)
                       or "IQC rejection")
    reasons = "; ".join(
        r["message"] for r in (iqc.decision_reasons if iqc else [])
        if r.get("severity") == "REJECT")
    problem = (_clean(payload.get("problem_statement"),
                      "problem_statement", max_length=4000)
               or (f"Supplier lot {batch.supplier_batch_no} "
                   f"({batch.internal_lot_code}) rejected at IQC"
                   + (f" {iqc.iqc_number}" if iqc else "")
                   + f": {defect_category}"
                   + (f" — {reasons}" if reasons else "")))
    owner_id = payload.get("owner_id") or user.id
    _active_user(db, owner_id, "owner_id")
    due_at = None
    if payload.get("supplier_response_due_at"):
        _start, due_at = _period_bounds(
            None, payload["supplier_response_due_at"])
        # _period_bounds adds a day for bare dates; a due date is
        # end-of-day, which is exactly that exclusive bound - 1s.
        due_at = due_at - timedelta(seconds=1)
    else:
        days = _num(payload, "response_days",
                    config.scar_response_days, lo=1, hi=365,
                    integer=True)
        due_at = _now() + timedelta(days=days)
    record = nm.NcrRecord(
        ncr_number=_next_scar_number(db),
        client_event_id=client_event_id or f"scar:{uuid.uuid4()}",
        source_type="IQC_REJECT", ncr_kind="SUPPLIER_SCAR",
        scar_discipline=discipline, defect_category=defect_category,
        supplier_id=supplier.id, material_batch_id=batch.id,
        iqc_inspection_id=iqc.id if iqc else None,
        quarantine_id=iqc.quarantine_id if iqc else None,
        machine_id=None, area_id=None, part_id=batch.part_id,
        part_revision_id=batch.part_revision_id,
        severity=severity, status="OPEN", current_stage="D1",
        problem_statement=problem,
        containment_summary=(
            f"Lot {batch.internal_lot_code} quarantined at IQC; "
            "no material released to production."),
        team_user_ids=[], owner_id=owner_id, created_by=user.id,
        due_date=due_at.date(),
        supplier_response_due_at=due_at,
        effectiveness_status="NOT_CHECKED",
        effectiveness_clean_lots_required=(
            config.effectiveness_clean_lots),
        effectiveness_clean_lots_count=0, reopened_count=0,
        version=1)
    db.add(record)
    db.flush()
    if iqc is not None:
        iqc.scar_id = record.id
        iqc.draft_scar_prompt = False
        iqc.version += 1
    if record.quarantine_id:
        from . import containment_models as cm
        hold = db.get(cm.QuarantineRecord, record.quarantine_id)
        if hold is not None and not hold.ncr_id:
            hold.ncr_id = record.id
            hold.version += 1
    db.flush()
    audit(db, user, "SCAR_ISSUED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "supplier_code": supplier.supplier_code,
                 "internal_lot_code": batch.internal_lot_code,
                 "supplier_batch_no": batch.supplier_batch_no,
                 "iqc_number": iqc.iqc_number if iqc else None,
                 "discipline": discipline, "severity": severity,
                 "defect_category": defect_category,
                 "repeat_rejected_lots": repeats,
                 "supplier_response_due_at": _iso(due_at),
                 "effectiveness_clean_lots_required":
                     record.effectiveness_clean_lots_required})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "SCAR_ISSUED",
            f"{record.ncr_number} issued to "
            f"{supplier.supplier_code}",
            f"{problem[:180]} Response due "
            f"{due_at:%d/%m/%Y}; {discipline} discipline. "
            "Internal-only: export the PDF to the supplier, QE "
            "logs the reply.",
            entity_type="ncr_record", entity_id=record.id,
            dedupe_prefix=f"scar-issued:{record.id}:{role}",
            exclude_user_id=user.id)
    if owner_id != user.id:
        notify(db, owner_id, "SCAR_ASSIGNED",
               f"You own {record.ncr_number}",
               problem[:240], entity_type="ncr_record",
               entity_id=record.id,
               dedupe_key=f"scar-owner:{record.id}:{owner_id}")
    return _load(db, record.id), False


def list_scars(db, *, status=None, severity=None, supplier_id=None,
               overdue=False, q=None, page=1, page_size=50):
    from .ncr_service import list_records
    # Lazy overdue sweep (patrol pattern): reminders land even
    # without a scheduler; the outbox dedupe makes it idempotent.
    sweep_scar_overdue(db)
    result = list_records(
        db, status=status, severity=severity,
        supplier_id=supplier_id, q=q, page=page,
        page_size=page_size, ncr_kind="SUPPLIER_SCAR")
    if overdue:
        rows = [r for r in result["data"]
                if r["supplier_response_overdue"]]
        result = {**result, "data": rows, "total": len(rows)}
    return result


def log_supplier_response(db, user, scar_id, payload):
    """QE/QM logs the supplier's emailed reply (internal-only V1;
    no supplier login). Starts effectiveness monitoring when a
    verified corrective action already exists."""
    record = _scar_or_404(db, scar_id)
    if record.status != "OPEN":
        deny(db, user, "SCAR_RESPONSE", "ncr_record", record.id,
             "scar_closed", 409, "CONFLICT",
             f"{record.ncr_number} is {record.status}")
    summary = _clean(
        (payload or {}).get("supplier_response_summary")
        or (payload or {}).get("summary"),
        "supplier_response_summary", required=True, max_length=8000)
    received_at = _now()
    if (payload or {}).get("received_at"):
        _s, received_at = _period_bounds(
            None, payload["received_at"])
        received_at = received_at - timedelta(seconds=1)
        if received_at > _now() + timedelta(days=1):
            raise ApiError(422, "VALIDATION_ERROR",
                           "received_at cannot be in the future",
                           {"fields": {"received_at": ["future"]}})
    record.supplier_response_summary = summary
    record.supplier_response_received_at = received_at
    record.supplier_response_logged_by = user.id
    record.version += 1
    db.flush()
    audit(db, user, "SCAR_RESPONSE_LOGGED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "received_at": _iso(received_at),
                 "on_time": bool(
                     record.supplier_response_due_at
                     and received_at <= _aware(
                         record.supplier_response_due_at)),
                 "summary": summary[:500]})
    maybe_start_scar_monitoring(db, user, record)
    from .ncr_service import _load
    return _load(db, record.id)


def _verified_action_exists(db, record):
    from . import ncr_models as nm
    types = (("CORRECTIVE",) if record.scar_discipline == "FULL_8D"
             else ("CORRECTION", "CONTAINMENT", "CORRECTIVE"))
    return bool(db.query(nm.CapaAction.id).filter(
        nm.CapaAction.ncr_id == record.id,
        nm.CapaAction.action_type.in_(types),
        nm.CapaAction.status == "VERIFIED").first())


def maybe_start_scar_monitoring(db, user, record):
    """Start the clean-lot effectiveness window once the supplier
    reply is logged AND a corrective action is verified
    (four-eyes). Idempotent; returns True when it started."""
    if (not record.is_scar or record.status != "OPEN"
            or record.effectiveness_started_at is not None
            or not (record.supplier_response_summary or "").strip()
            or not _verified_action_exists(db, record)):
        return False
    record.effectiveness_started_at = _now()
    record.effectiveness_clean_lots_count = 0
    record.effectiveness_status = "MONITORING"
    record.version += 1
    db.flush()
    required = record.effectiveness_clean_lots_required or 3
    audit(db, user, "SCAR_EFFECTIVENESS_MONITORING_STARTED",
          "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "clean_lots_required": required})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "SCAR_EFFECTIVENESS_MONITORING",
            f"{record.ncr_number} effectiveness monitoring",
            f"Next {required} clean incoming lots from this "
            "supplier/part must pass IQC; a repeat defect "
            "re-opens the SCAR and tightens inspection.",
            entity_type="ncr_record", entity_id=record.id,
            dedupe_prefix=(f"scar-monitoring:{record.id}:"
                           f"{record.reopened_count}:{role}"),
            exclude_user_id=user.id if user else None)
    return True


def start_scar_monitoring(db, user, scar_id):
    record = _scar_or_404(db, scar_id)
    if record.effectiveness_started_at is not None:
        from .ncr_service import _load
        return _load(db, record.id)
    if not (record.supplier_response_summary or "").strip():
        deny(db, user, "SCAR_MONITORING", "ncr_record", record.id,
             "no_supplier_response", 409, "CONFLICT",
             "Log the supplier response before effectiveness "
             "monitoring can start")
    if not _verified_action_exists(db, record):
        deny(db, user, "SCAR_MONITORING", "ncr_record", record.id,
             "no_verified_action", 409, "CONFLICT",
             "A verified corrective action (four-eyes) is "
             "required before effectiveness monitoring")
    maybe_start_scar_monitoring(db, user, record)
    from .ncr_service import _load
    return _load(db, record.id)


def close_scar(db, user, scar_id, payload):
    """QM only (router sqm:scar_close). All NCR severity gates +
    SCAR response/clean-lot gates apply via close_blockers."""
    from .ncr_service import close_ncr
    record = _scar_or_404(db, scar_id)
    closed = close_ncr(db, user, record.id, payload or {})
    audit(db, user, "SCAR_CLOSED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "clean_lots": record.effectiveness_clean_lots_count,
                 "clean_lots_required":
                     record.effectiveness_clean_lots_required})
    return closed


def sweep_scar_overdue(db, *, now=None):
    """Enqueue + dispatch overdue-response reminders through the
    DB outbox. Dedupe key = SCAR + due date + role, so repeated
    sweeps/restarts never double-remind. Returns counts."""
    from sqlalchemy.exc import IntegrityError
    from . import ncr_models as nm
    now = now or _now()
    overdue = (db.query(nm.NcrRecord)
               .filter(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
                       nm.NcrRecord.status == "OPEN",
                       nm.NcrRecord.supplier_response_due_at
                       .isnot(None),
                       nm.NcrRecord.supplier_response_due_at < now,
                       nm.NcrRecord.supplier_response_received_at
                       .is_(None))
               .all())
    enqueued = 0
    for record in overdue:
        due = _aware(record.supplier_response_due_at)
        for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
            key = (f"scar-overdue:{record.id}:"
                   f"{due.date().isoformat()}:{role}")
            if db.query(sm.SqmNotificationOutbox.id).filter_by(
                    dedupe_key=key).first():
                continue
            row = sm.SqmNotificationOutbox(
                dedupe_key=key, ncr_id=record.id,
                kind="SCAR_OVERDUE", target_role=role,
                title=f"{record.ncr_number} supplier response "
                      "overdue",
                body=(f"Supplier response for {record.ncr_number} "
                      f"was due {due:%d/%m/%Y} and has not been "
                      "logged. Follow up with the supplier and "
                      "log the reply (internal-only V1)."),
                status="PENDING")
            try:
                with db.begin_nested():
                    db.add(row)
                    db.flush()
                enqueued += 1
            except IntegrityError:
                continue
    dispatched = 0
    pending = (db.query(sm.SqmNotificationOutbox)
               .filter_by(status="PENDING")
               .order_by(sm.SqmNotificationOutbox.created_at)
               .limit(200).all())
    for row in pending:
        try:
            notify_role(db, row.target_role, "SCAR_OVERDUE",
                        row.title, row.body,
                        entity_type="ncr_record",
                        entity_id=row.ncr_id,
                        dedupe_prefix=row.dedupe_key)
            row.status = "SENT"
            row.attempts += 1
            row.sent_at = _now()
            row.last_error = None
            dispatched += 1
        except Exception as exc:  # stays PENDING for next sweep
            row.attempts += 1
            row.last_error = str(exc)[:500]
    db.flush()
    return {"overdue_scars": len(overdue), "enqueued": enqueued,
            "dispatched": dispatched}


def _tighten_supplier_material(db, user, batch, reason):
    """Drop the ASL mapping(s) for this supplier+part to
    TIGHTENED. Returns affected mapping ids."""
    query = db.query(sm.SupplierMaterial).filter(
        sm.SupplierMaterial.supplier_id == batch.supplier_id,
        sm.SupplierMaterial.part_id == batch.part_id,
        sm.SupplierMaterial.approval_status != "SUSPENDED")
    if batch.supplier_material_id:
        query = query.filter(
            sm.SupplierMaterial.id == batch.supplier_material_id)
    affected = []
    for mapping in query.all():
        if mapping.inspection_mode != "TIGHTENED":
            mapping.inspection_mode = "TIGHTENED"
            mapping.version += 1
            affected.append(str(mapping.id))
            audit(db, user, "SUPPLIER_MATERIAL_TIGHTENED",
                  "supplier_material", mapping.id,
                  after={"supplier_id": str(batch.supplier_id),
                         "part_id": str(batch.part_id),
                         "inspection_mode": "TIGHTENED",
                         "reason": reason})
    db.flush()
    return affected


def on_iqc_decided(db, user, iqc):
    """Effectiveness hook from submit_iqc. ACCEPTED counts as a
    clean lot for monitoring SCARs (same supplier+part, decided
    after monitoring started, never the SCAR's own lot).
    REJECTED with the same defect re-opens a closed/monitoring
    SCAR and tightens the ASL mapping; a repeat on an already
    open SCAR escalates it to FULL_8D + TIGHTENED."""
    from . import ncr_models as nm
    batch = iqc.batch
    if batch is None or iqc.verdict not in ("ACCEPTED", "REJECTED"):
        return
    decided_at = _aware(iqc.decided_at) or _now()
    scars = (db.query(nm.NcrRecord)
             .filter(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
                     nm.NcrRecord.supplier_id == batch.supplier_id,
                     nm.NcrRecord.part_id == batch.part_id)
             .all())
    if iqc.verdict == "ACCEPTED":
        for record in scars:
            if (record.status != "OPEN"
                    or record.effectiveness_started_at is None
                    or record.material_batch_id == batch.id
                    or _aware(record.effectiveness_started_at)
                    > decided_at
                    or record.effectiveness_status == "PASS"):
                continue
            record.effectiveness_clean_lots_count += 1
            required = (record.effectiveness_clean_lots_required
                        or 3)
            verified = (record.effectiveness_clean_lots_count
                        >= required)
            if verified:
                record.effectiveness_status = "PASS"
                record.effectiveness_checked_at = _now()
                record.effectiveness_note = (
                    f"{required} clean incoming lots passed IQC "
                    "after corrective action (auto-verified).")
            record.version += 1
            db.flush()
            audit(db, user,
                  "SCAR_EFFECTIVENESS_VERIFIED" if verified
                  else "SCAR_CLEAN_LOT_COUNTED",
                  "ncr_record", record.id,
                  after={"ncr_number": record.ncr_number,
                         "internal_lot_code":
                             batch.internal_lot_code,
                         "clean_lots":
                             record.effectiveness_clean_lots_count,
                         "clean_lots_required": required})
            if verified:
                for role in ("QUALITY_ENGINEER",
                             "QUALITY_MANAGER"):
                    notify_role(
                        db, role, "SCAR_EFFECTIVENESS_VERIFIED",
                        f"{record.ncr_number} effectiveness "
                        "verified",
                        f"{required} clean lots passed; QM can "
                        "close the SCAR.",
                        entity_type="ncr_record",
                        entity_id=record.id,
                        dedupe_prefix=(
                            f"scar-effective:{record.id}:"
                            f"{record.reopened_count}:{role}"),
                        exclude_user_id=user.id)
        return
    # REJECTED: recurring defect?
    ng_labels = {r.check_label.strip().lower()
                 for r in iqc.results if r.verdict == "NG"}
    config = active_scorecard_config(db)
    for record in scars:
        if record.material_batch_id == batch.id:
            continue
        defect = (record.defect_category or "").strip().lower()
        if defect and ng_labels and defect not in ng_labels:
            continue
        monitoring = (record.status == "OPEN"
                      and record.effectiveness_started_at
                      is not None)
        closed_before = (record.status == "CLOSED"
                         and record.closed_at
                         and _aware(record.closed_at) < decided_at)
        if monitoring or closed_before:
            record.status = "OPEN"
            record.closed_by = None
            record.closed_at = None
            record.reopened_count += 1
            record.effectiveness_status = "FAIL"
            record.effectiveness_clean_lots_count = 0
            record.effectiveness_started_at = None
            record.effectiveness_note = (
                f"Repeat defect on lot {batch.internal_lot_code} "
                f"({iqc.iqc_number}); SCAR re-opened.")
            record.supplier_response_summary = None
            record.supplier_response_received_at = None
            record.supplier_response_logged_by = None
            record.supplier_response_due_at = (
                _now() + timedelta(
                    days=config.scar_response_days))
            if record.scar_discipline == "FULL_8D":
                record.current_stage = "D5"
            record.version += 1
            db.flush()
            tightened = _tighten_supplier_material(
                db, user, batch,
                f"SCAR {record.ncr_number} repeat defect")
            audit(db, user, "SCAR_REOPENED", "ncr_record",
                  record.id,
                  after={"ncr_number": record.ncr_number,
                         "internal_lot_code":
                             batch.internal_lot_code,
                         "iqc_number": iqc.iqc_number,
                         "defect_category":
                             record.defect_category,
                         "reopened_count": record.reopened_count,
                         "tightened_mappings": tightened})
            for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
                notify_role(
                    db, role, "SCAR_REOPENED",
                    f"{record.ncr_number} re-opened — repeat "
                    "defect",
                    f"Lot {batch.internal_lot_code} failed IQC "
                    f"with the same defect "
                    f"({record.defect_category}); supplier "
                    "inspection tightened to TIGHTENED.",
                    entity_type="ncr_record", entity_id=record.id,
                    dedupe_prefix=(
                        f"scar-reopened:{record.id}:"
                        f"{record.reopened_count}:{role}"),
                    exclude_user_id=user.id)
        elif record.status == "OPEN":
            # Repeat while already open: escalate discipline +
            # tighten, never a second silent SCAR for same defect.
            changed = False
            if record.scar_discipline != "FULL_8D":
                record.scar_discipline = "FULL_8D"
                changed = True
            if record.severity == "MINOR":
                record.severity = "MAJOR"
                changed = True
            tightened = _tighten_supplier_material(
                db, user, batch,
                f"SCAR {record.ncr_number} repeat defect")
            if changed or tightened:
                record.version += 1
                db.flush()
                audit(db, user, "SCAR_REPEAT_DEFECT", "ncr_record",
                      record.id,
                      after={"ncr_number": record.ncr_number,
                             "internal_lot_code":
                                 batch.internal_lot_code,
                             "discipline": record.scar_discipline,
                             "severity": record.severity,
                             "tightened_mappings": tightened})


# ---------------- reports S1-S4 + genealogy ----------------

REPORT_CATALOG = [
    {"code": "S1", "name": "Vendor Scorecard Summary"},
    {"code": "S2", "name": "Monthly Rejection Trend"},
    {"code": "S3", "name": "Top Supplier Defects Pareto"},
    {"code": "S4", "name": "Open SCAR Aging & Hold Lots"},
]


def _month_key(value):
    value = _aware(value)
    return f"{value.year:04d}-{value.month:02d}" if value else None


def report_data(db, code, *, supplier_id=None, part_id=None,
                category=None, tier=None, severity=None,
                status=None, date_from=None, date_to=None,
                months=12):
    """One report payload for JSON/CSV/PDF — same rows everywhere,
    so exports can never disagree with the screen."""
    from . import containment_models as cm
    from . import ncr_models as nm
    code = str(code or "").strip().upper()
    if code not in ("S1", "S2", "S3", "S4"):
        raise ApiError(404, "NOT_FOUND",
                       "Report must be S1, S2, S3 or S4")
    config = active_scorecard_config(db)
    start, end = _period_bounds(date_from, date_to)
    title = next(r["name"] for r in REPORT_CATALOG
                 if r["code"] == code)
    base = {"code": code, "title": title,
            "generated_at": _iso(_now()),
            "config_version": config.version_no,
            "config_is_demo": bool(config.is_demo),
            "disclaimer": config.disclaimer}
    if code == "S1":
        result = list_scorecards(
            db, tier=tier, category=category,
            date_from=date_from, date_to=date_to)
        rows = result["data"]
        if supplier_id:
            rows = [r for r in rows
                    if r["supplier_id"] == str(supplier_id)]
        columns = ["supplier_code", "supplier_name",
                   "approval_status", "decided_lots",
                   "accepted_lots", "rejected_lots", "rtv_lots",
                   "acceptance_rate", "rejection_rate",
                   "defect_ppm", "on_time_scar_pct",
                   "composite_score", "tier", "open_scars",
                   "overdue_scars"]
        return {**base, "columns": columns, "rows": rows,
                "summary": {
                    "suppliers": len(rows),
                    "tier_distribution":
                        result["tier_distribution"]}}
    if code == "S2":
        months = max(1, min(int(months or 12), 36))
        end = end or _now()
        start = start or (end - timedelta(days=31 * months))
        query = db.query(sm.MaterialBatch).filter(
            sm.MaterialBatch.iqc_status.in_(DECIDED_LOT_STATUSES),
            sm.MaterialBatch.created_at >= start,
            sm.MaterialBatch.created_at < end)
        if supplier_id:
            query = query.filter(
                sm.MaterialBatch.supplier_id == supplier_id)
        if part_id:
            query = query.filter(sm.MaterialBatch.part_id == part_id)
        if category:
            query = query.filter(
                sm.MaterialBatch.material_category
                == _enum(category, sm.MATERIAL_CATEGORIES,
                         "category"))
        buckets = {}
        for batch in query.all():
            key = (_month_key(batch.created_at),
                   str(batch.supplier_id))
            row = buckets.setdefault(key, {
                "month": key[0],
                "supplier_id": key[1],
                "supplier_code": (batch.supplier.supplier_code
                                  if batch.supplier else None),
                "supplier_name": (batch.supplier.legal_name
                                  if batch.supplier else None),
                "decided_lots": 0, "accepted_lots": 0,
                "rejected_lots": 0})
            row["decided_lots"] += 1
            if batch.iqc_status in ACCEPTED_LOT_STATUSES:
                row["accepted_lots"] += 1
            else:
                row["rejected_lots"] += 1
        rows = sorted(buckets.values(),
                      key=lambda r: (r["month"],
                                     r["supplier_code"] or ""))
        for row in rows:
            decided = row["decided_lots"]
            row["rejection_rate"] = _round(
                row["rejected_lots"] / decided * 100
                if decided else None)
            row["acceptance_rate"] = _round(
                row["accepted_lots"] / decided * 100
                if decided else None)
        columns = ["month", "supplier_code", "supplier_name",
                   "decided_lots", "accepted_lots",
                   "rejected_lots", "acceptance_rate",
                   "rejection_rate"]
        return {**base, "columns": columns, "rows": rows,
                "summary": {"months": months,
                            "points": len(rows)}}
    if code == "S3":
        query = (db.query(sm.IqcResult.check_label,
                          func.count(sm.IqcResult.id))
                 .join(sm.IqcInspection,
                       sm.IqcInspection.id
                       == sm.IqcResult.iqc_id)
                 .filter(sm.IqcResult.verdict == "NG",
                         sm.IqcInspection.verdict.in_(
                             ("REJECTED", "ON_HOLD"))))
        if supplier_id:
            query = query.filter(
                sm.IqcInspection.supplier_id == supplier_id)
        if start:
            query = query.filter(
                sm.IqcInspection.decided_at >= start)
        if end:
            query = query.filter(sm.IqcInspection.decided_at < end)
        if part_id or category:
            query = query.join(
                sm.MaterialBatch,
                sm.MaterialBatch.id == sm.IqcInspection.batch_id)
            if part_id:
                query = query.filter(
                    sm.MaterialBatch.part_id == part_id)
            if category:
                query = query.filter(
                    sm.MaterialBatch.material_category
                    == _enum(category, sm.MATERIAL_CATEGORIES,
                             "category"))
        counts = query.group_by(sm.IqcResult.check_label).all()
        total = sum(int(c) for _label, c in counts)
        rows = []
        cumulative = 0
        for label, count in sorted(counts,
                                   key=lambda x: (-int(x[1]),
                                                  x[0])):
            count = int(count)
            cumulative += count
            rows.append({
                "defect": label, "ng_count": count,
                "share_pct": _round(count / total * 100
                                    if total else None),
                "cumulative_pct": _round(
                    cumulative / total * 100 if total else None)})
        return {**base,
                "columns": ["defect", "ng_count", "share_pct",
                            "cumulative_pct"],
                "rows": rows,
                "summary": {"total_ng": total,
                            "defect_kinds": len(rows)}}
    # S4: open SCAR aging + hold/stuck lots
    sweep_scar_overdue(db)
    now = _now()
    scar_q = db.query(nm.NcrRecord).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.status == "OPEN")
    if supplier_id:
        scar_q = scar_q.filter(
            nm.NcrRecord.supplier_id == supplier_id)
    if severity:
        scar_q = scar_q.filter(nm.NcrRecord.severity == _enum(
            severity, nm.SEVERITIES, "severity"))
    rows = []
    for record in scar_q.order_by(
            nm.NcrRecord.supplier_response_due_at).all():
        due = _aware(record.supplier_response_due_at)
        rows.append({
            "kind": "SCAR", "reference": record.ncr_number,
            "supplier_code": (record.supplier.supplier_code
                              if record.supplier else None),
            "supplier_name": (record.supplier.legal_name
                              if record.supplier else None),
            "severity": record.severity,
            "discipline": record.scar_discipline,
            "status": record.status,
            "age_days": _round(
                (now - _aware(record.created_at)).total_seconds()
                / 86400, 1),
            "response_due_at": _iso(due),
            "response_overdue": bool(
                due and due < now
                and not record.supplier_response_received_at),
            "clean_lots": (
                f"{record.effectiveness_clean_lots_count}/"
                f"{record.effectiveness_clean_lots_required or 3}"),
            "lot": (record.material_batch.internal_lot_code
                    if record.material_batch else None),
            "qty_held": None, "unit": None})
    hold_q = db.query(cm.QuarantineRecord).filter(
        cm.QuarantineRecord.status == "HOLD",
        cm.QuarantineRecord.material_batch_id.isnot(None))
    for hold in hold_q.order_by(
            cm.QuarantineRecord.created_at).all():
        batch = db.get(sm.MaterialBatch, hold.material_batch_id)
        if supplier_id and batch and str(batch.supplier_id) \
                != str(supplier_id):
            continue
        rows.append({
            "kind": "HOLD_LOT", "reference": hold.hold_tag_no,
            "supplier_code": (batch.supplier.supplier_code
                              if batch and batch.supplier
                              else None),
            "supplier_name": (batch.supplier.legal_name
                              if batch and batch.supplier
                              else None),
            "severity": None, "discipline": None,
            "status": hold.status,
            "age_days": _round(
                (now - _aware(hold.created_at)).total_seconds()
                / 86400, 1),
            "response_due_at": None, "response_overdue": False,
            "clean_lots": None,
            "lot": batch.internal_lot_code if batch else None,
            "qty_held": float(hold.qty_remaining),
            "unit": hold.qty_unit})
    stuck = int(db.query(func.count(sm.MaterialBatch.id)).filter(
        sm.MaterialBatch.iqc_status.in_(("PENDING_IQC", "ON_HOLD")),
        sm.MaterialBatch.created_at < now - timedelta(hours=48)
    ).scalar() or 0)
    columns = ["kind", "reference", "supplier_code",
               "supplier_name", "severity", "discipline",
               "status", "age_days", "response_due_at",
               "response_overdue", "clean_lots", "lot",
               "qty_held", "unit"]
    return {**base, "columns": columns, "rows": rows,
            "summary": {
                "open_scars": sum(1 for r in rows
                                  if r["kind"] == "SCAR"),
                "overdue_scars": sum(
                    1 for r in rows if r["response_overdue"]),
                "hold_lots": sum(1 for r in rows
                                 if r["kind"] == "HOLD_LOT"),
                "stuck_lots_over_48h": stuck}}


def csv_safe(value):
    """Spreadsheet formula-injection guard (reports._safe twin):
    a cell starting = + - @ | % (after whitespace/control chars)
    is prefixed with a quote so Excel/Sheets never execute it."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return value
    text = "".join(ch for ch in str(value)
                   if ch in "\t\n\r" or ord(ch) >= 0x20)
    if text.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|", "%"):
        return "'" + text
    return text


def report_csv(report) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([csv_safe(c) for c in report["columns"]])
    for row in report["rows"]:
        writer.writerow([csv_safe(row.get(c))
                         for c in report["columns"]])
    return buf.getvalue().encode("utf-8-sig")


def build_table_pdf(title, columns, rows, *, disclaimer=None,
                    subtitle=None) -> bytes:
    """Generic SQM report / SCAR / supplier PDF (reportlab)."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    page = landscape(A4) if len(columns) > 6 else A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=page)
    width, height = page
    generated = _now().strftime("%Y-%m-%d %H:%M UTC")

    def header(continued=False):
        y = height - 16 * mm
        c.setFont("Helvetica-Bold", 14)
        c.drawString(14 * mm, y, "Digital FPA Inspection System")
        y -= 7 * mm
        c.setFont("Helvetica-Bold", 12)
        c.drawString(14 * mm, y,
                     title + (" (continued)" if continued else ""))
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        c.drawString(14 * mm, y, f"Generated: {generated}")
        if subtitle:
            y -= 5 * mm
            c.drawString(14 * mm, y, str(subtitle)[:150])
        if disclaimer:
            y -= 5 * mm
            c.setFont("Helvetica-Oblique", 7.5)
            text = str(disclaimer)
            while text:
                c.drawString(14 * mm, y, text[:165])
                text = text[165:]
                y -= 4 * mm
            c.setFont("Helvetica", 9)
        return y - 4 * mm

    def draw_row(values, y, bold=False):
        usable = width - 28 * mm
        col_w = usable / max(1, len(columns))
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 7.5)
        for i, value in enumerate(values):
            text = "" if value is None else str(value)
            max_chars = max(6, int(col_w / (1.9 * mm)))
            c.drawString(14 * mm + i * col_w, y, text[:max_chars])
        return y - 5 * mm

    y = header()
    y = draw_row(columns, y, bold=True)
    if not rows:
        c.setFont("Helvetica", 10)
        c.drawString(14 * mm, y, "No Data — no rows for the "
                                 "selected filters.")
    for row in rows:
        if y < 16 * mm:
            c.showPage()
            y = header(continued=True)
            y = draw_row(columns, y, bold=True)
        values = [row.get(col) if isinstance(row, dict) else row[i]
                  for i, col in enumerate(columns)]
        y = draw_row(values, y)
    c.showPage()
    c.save()
    return buf.getvalue()


def scar_pdf(db, record) -> bytes:
    """Supplier-facing SCAR report PDF (emailed by QE; internal
    system, no supplier login)."""
    out = scar_out(db, record)
    rows = [
        {"field": "SCAR number", "value": out["ncr_number"]},
        {"field": "Supplier",
         "value": f"{out['supplier_code']} — "
                  f"{out['supplier_name']}"},
        {"field": "Lot (internal / supplier)",
         "value": f"{out['internal_lot_code']} / "
                  f"{out['supplier_batch_no']}"},
        {"field": "Part", "value": out["part_number"]},
        {"field": "Severity / discipline",
         "value": f"{out['severity']} / {out['scar_discipline']}"},
        {"field": "Defect", "value": out["defect_category"]},
        {"field": "Problem", "value": out["problem_statement"]},
        {"field": "Containment",
         "value": out["containment_summary"]},
        {"field": "Response due",
         "value": out["supplier_response_due_at"]},
        {"field": "Supplier response (logged by QE)",
         "value": out["supplier_response_summary"] or "Pending"},
        {"field": "Effectiveness",
         "value": f"{out['effectiveness_clean_lots_count']}/"
                  f"{out['effectiveness_clean_lots_required']} "
                  "clean lots"},
        {"field": "Status", "value": out["status"]},
    ]
    for why in out.get("five_whys", []):
        rows.append({"field": f"Why {why['level']}",
                     "value": why["answer"]})
    for action in out.get("actions", []):
        rows.append({"field": f"CAPA {action['action_type']}",
                     "value": f"{action['description']} "
                              f"[{action['status']}]"})
    return build_table_pdf(
        f"Supplier SCAR {out['ncr_number']}",
        ["field", "value"], rows,
        subtitle="Please respond with root cause (5-Why) and "
                 "corrective action by the due date. "
                 "Effectiveness is verified over the next "
                 "clean incoming lots.")


def supplier_report_pdf(db, supplier_id) -> bytes:
    supplier = _supplier_or_404(db, supplier_id)
    card = compute_scorecard(db, supplier)
    rows = [{"metric": k, "value": v} for k, v in card.items()
            if k not in ("disclaimer", "formula")]
    rows.append({"metric": "formula", "value": card["formula"]})
    return build_table_pdf(
        f"Supplier Quality Report {supplier.supplier_code}",
        ["metric", "value"], rows,
        subtitle=f"{supplier.legal_name} · tier {card['tier']} · "
                 f"score {card['score_label']}",
        disclaimer=card["disclaimer"])


def traceability(db, batch_no):
    """Recall / genealogy tree: Supplier -> GRN -> Batch -> IQC ->
    quarantine/SCAR -> machines -> FPA. Matches supplier batch
    no, internal lot code, or GRN number (exact, case-insensitive;
    falls back to a contains search for recall impact)."""
    from . import containment_models as cm
    from . import ncr_models as nm
    needle = _clean(batch_no, "batch_no", required=True,
                    max_length=128)
    batches = (db.query(sm.MaterialBatch)
               .options(joinedload(sm.MaterialBatch.supplier),
                        joinedload(sm.MaterialBatch.grn),
                        joinedload(sm.MaterialBatch.part),
                        joinedload(sm.MaterialBatch.part_revision))
               .filter(or_(
                   func.lower(sm.MaterialBatch.supplier_batch_no)
                   == needle.lower(),
                   func.lower(sm.MaterialBatch.internal_lot_code)
                   == needle.lower()))
               .all())
    if not batches:
        batches = (db.query(sm.MaterialBatch)
                   .options(joinedload(sm.MaterialBatch.supplier),
                            joinedload(sm.MaterialBatch.grn),
                            joinedload(sm.MaterialBatch.part),
                            joinedload(sm.MaterialBatch
                                       .part_revision))
                   .join(sm.GrnReceipt,
                         sm.GrnReceipt.id
                         == sm.MaterialBatch.grn_id)
                   .filter(or_(
                       func.lower(sm.GrnReceipt.grn_number)
                       == needle.lower(),
                       sm.MaterialBatch.supplier_batch_no.ilike(
                           f"%{needle}%"),
                       sm.MaterialBatch.internal_lot_code.ilike(
                           f"%{needle}%")))
                   .limit(50).all())
    if not batches:
        raise ApiError(404, "NOT_FOUND",
                       f"No material lot matches '{needle}'")
    trees = []
    for batch in batches:
        iqcs = (db.query(sm.IqcInspection)
                .options(joinedload(sm.IqcInspection.results),
                         joinedload(sm.IqcInspection.photos),
                         joinedload(sm.IqcInspection.batch),
                         joinedload(sm.IqcInspection.supplier),
                         joinedload(sm.IqcInspection.inspector))
                .filter_by(batch_id=batch.id)
                .order_by(sm.IqcInspection.created_at).all())
        holds = (db.query(cm.QuarantineRecord)
                 .filter_by(material_batch_id=batch.id)
                 .order_by(cm.QuarantineRecord.created_at).all())
        scars = (db.query(nm.NcrRecord)
                 .filter(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
                         nm.NcrRecord.material_batch_id == batch.id)
                 .order_by(nm.NcrRecord.created_at).all())
        inspections = (db.query(models.Inspection)
                       .options(
                           joinedload(models.Inspection.machine),
                           joinedload(models.Inspection.area),
                           joinedload(models.Inspection
                                      .part_revision),
                           joinedload(models.Inspection.inspector))
                       .filter_by(material_batch_id=batch.id)
                       .order_by(models.Inspection.created_at)
                       .all())
        machines = {}
        for insp in inspections:
            if insp.machine:
                machines[str(insp.machine.id)] = {
                    "id": str(insp.machine.id),
                    "code": insp.machine.code,
                    "name": insp.machine.name,
                    "area": (insp.area.name
                             if insp.area else None)}
        trees.append({
            "supplier": {
                "id": str(batch.supplier_id),
                "supplier_code": (batch.supplier.supplier_code
                                  if batch.supplier else None),
                "legal_name": (batch.supplier.legal_name
                               if batch.supplier else None),
                "approval_status": (
                    batch.supplier.approval_status
                    if batch.supplier else None)},
            "grn": grn_out(batch.grn) if batch.grn else None,
            "batch": batch_out(batch),
            "iqc": [iqc_out(i) for i in iqcs],
            "quarantine": [{
                "id": str(h.id), "hold_tag_no": h.hold_tag_no,
                "status": h.status, "source_type": h.source_type,
                "qty_initial": float(h.qty_initial),
                "qty_remaining": float(h.qty_remaining),
                "qty_unit": h.qty_unit, "reason": h.reason,
                "created_at": _iso(h.created_at)}
                for h in holds],
            "scars": [scar_out(db, s, detail=False) for s in scars],
            "machines": list(machines.values()),
            "fpa_inspections": [{
                "id": str(i.id),
                "inspection_number": i.inspection_number,
                "status": i.status,
                "inspection_kind": i.inspection_kind,
                "machine_code": (i.machine.code
                                 if i.machine else None),
                "area": i.area.name if i.area else None,
                "batch_lot": i.batch_lot,
                "inspector_name": (i.inspector.full_name
                                   if i.inspector else None),
                "submitted_at": _iso(i.submitted_at),
                "created_at": _iso(i.created_at)}
                for i in inspections],
            "impact": {
                "machines_affected": len(machines),
                "fpa_inspections": len(inspections),
                "open_holds": sum(1 for h in holds
                                  if h.status == "HOLD"),
                "open_scars": sum(1 for s in scars
                                  if s.status == "OPEN"),
                "qty_received": float(batch.qty_received),
                "qty_quarantined": float(batch.qty_quarantined),
                "qty_available": float(batch.qty_available),
                "qty_consumed": float(batch.qty_consumed),
                "unit": batch.unit},
        })
    return {"query": needle, "matches": len(trees),
            "trees": trees,
            "impact": {
                "lots": len(trees),
                "machines_affected": len({
                    m["id"] for t in trees
                    for m in t["machines"]}),
                "fpa_inspections": sum(
                    t["impact"]["fpa_inspections"] for t in trees),
                "open_holds": sum(t["impact"]["open_holds"]
                                  for t in trees),
                "open_scars": sum(t["impact"]["open_scars"]
                                  for t in trees)}}


def incoming_dashboard(db):
    """Dashboard Incoming Quality tile: counts only, real data,
    no vendor names (TV already carries its two PII-free counts)."""
    from . import ncr_models as nm
    counts = iqc_tv_counts(db)
    on_hold = int(db.query(func.count(sm.MaterialBatch.id)).filter(
        sm.MaterialBatch.iqc_status == "ON_HOLD").scalar() or 0)
    open_scars = int(db.query(func.count(nm.NcrRecord.id)).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.status == "OPEN").scalar() or 0)
    overdue = int(db.query(func.count(nm.NcrRecord.id)).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.status == "OPEN",
        nm.NcrRecord.supplier_response_due_at.isnot(None),
        nm.NcrRecord.supplier_response_due_at < _now(),
        nm.NcrRecord.supplier_response_received_at.is_(None),
    ).scalar() or 0)
    decided = int(db.query(func.count(sm.MaterialBatch.id)).filter(
        sm.MaterialBatch.iqc_status.in_(DECIDED_LOT_STATUSES)
    ).scalar() or 0)
    accepted = int(db.query(func.count(sm.MaterialBatch.id)).filter(
        sm.MaterialBatch.iqc_status.in_(ACCEPTED_LOT_STATUSES)
    ).scalar() or 0)
    return {**counts, "iqc_on_hold_count": on_hold,
            "open_scars": open_scars, "overdue_scars": overdue,
            "decided_lots": decided,
            "acceptance_rate": _round(
                accepted / decided * 100 if decided else None)}
