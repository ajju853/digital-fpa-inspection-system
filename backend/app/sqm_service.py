"""SQM Phase 1 service: suppliers, ASL mappings, GRN, material lots.

Guards (all denied attempts audit-logged BEFORE the 403/409):
- GRN only from an APPROVED/CONDITIONAL supplier; PROBATION /
  INACTIVE -> 409 unless the actor is QM (sqm:approve_vendor)
  with an explicit waiver_reason (>= 10 chars, only accepted
  when a guard actually tripped; audited GRN_WAIVER_GRANTED).
  BLOCKED supplier (PDF 9.1/9.3: band supplier se material
  receive nahi hoga) -> 409 SUPPLIER_BLOCKED always: a waiver
  can never override BLOCKED; QM must unblock the supplier
  first. A store receiver can never self-waive.
- Every GRN line needs an active ASL mapping (supplier+part+
  category, approval_status APPROVED/PROBATION, not past
  valid_until, part revision matching the ASL revision when the
  ASL pins one); missing/suspended/expired/mismatched -> 409
  unless QM waiver. Creating an APPROVED ASL mapping or a
  SKIP_LOT mode is QM-only (sqm:approve_vendor); QE creates
  PROBATION NORMAL/TIGHTENED mappings.
- Supplier status changes are QM-only (router permission) with
  mandatory remarks + required optimistic-lock version;
  cached_score/quality_tier are never settable through the API
  (scorecard-owned, SQM-3). Supplier PII (contact/email/phone/
  address/GST) is only serialized for sqm:manage / sqm:reports.
- GRN/IQC creation is idempotent on client_event_id, but a replay
  whose payload (or actor) differs from the original is a 409,
  never a silent return of someone else's record. Lots start
  PENDING_IQC fully quarantined (qty CHECK keeps the balance).
"""
import csv
import io
import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from . import models
from . import sqm_models as sm
from .config import get_settings
from .deps import ApiError, user_permissions
from .services import audit, notify, notify_role

settings = get_settings()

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


def _strict_decimal(value, field, *, places=3, integer_digits=11,
                    allow_negative=False):
    """Decimal quantity/spec validation: finite, bounded to the
    Numeric column shape, and strict on decimal places (a 4dp GRN
    qty is a 422, never silently rounded into Numeric(14,3)).
    Negative values only where the caller allows them (spec /
    measured values may legitimately be negative, quantities may
    not). Booleans are never numbers here."""
    if value is None or isinstance(value, bool):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    try:
        out = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    if not out.is_finite():
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a finite number",
                       {"fields": {field: ["must be finite"]}})
    if -out.as_tuple().exponent > places:
        raise ApiError(
            422, "VALIDATION_ERROR",
            f"{field} allows at most {places} decimal places",
            {"fields": {field: [f"max {places} decimal places"]}})
    limit = Decimal(10) ** integer_digits - Decimal(1).scaleb(-places)
    if abs(out) > limit:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} is out of range",
                       {"fields": {field: ["out of range"]}})
    if not allow_negative and out < 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be zero or greater",
                       {"fields": {field: ["must be >= 0"]}})
    return out


def _dec(value, field):
    """Non-negative quantity: Numeric(14,3) shape, strict 3dp."""
    return _strict_decimal(value, field, places=3, integer_digits=11)


def _spec_dec(value, field):
    """Spec/measured value: Numeric(14,4) shape, strict 4dp,
    negative allowed (e.g. a -0.05 mm lower limit)."""
    return _strict_decimal(value, field, places=4, integer_digits=10,
                           allow_negative=True)


def _date_or_none(value, field):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a date (YYYY-MM-DD)",
                       {"fields": {field: ["invalid date"]}})


SUPPLIER_PII_FIELDS = ("contact_person", "email", "phone", "address",
                       "gst_or_tax_id")


def can_see_supplier_pii(user) -> bool:
    """Supplier contact/tax PII only for sqm:manage (QE/QM master
    data) or sqm:reports (QE/QM/Admin vendor reports). Store and
    Inspector get the operational fields only, PII keys null."""
    if user is None:
        return False
    perms = user_permissions(user)
    return "sqm:manage" in perms or "sqm:reports" in perms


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
                 open_lots=None, last_grn_at=None,
                 include_pii=False) -> dict:
    # PII keys stay present (contract shape) but null unless the
    # caller proved sqm:manage / sqm:reports (can_see_supplier_pii).
    return {
        "id": str(s.id),
        "supplier_code": s.supplier_code,
        "legal_name": s.legal_name,
        "contact_person": s.contact_person if include_pii else None,
        "email": s.email if include_pii else None,
        "phone": s.phone if include_pii else None,
        "address": s.address if include_pii else None,
        "gst_or_tax_id": s.gst_or_tax_id if include_pii else None,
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
        # Live vendor status so app/web can warn before IQC submit
        # that a since-blocked supplier holds the lot (server
        # SUPPLIER_NOT_APPROVED), instead of previewing ACCEPTED.
        "supplier_status": (b.supplier.approval_status
                            if b.supplier else None),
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
                   page=1, page_size=50, user=None):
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
    include_pii = can_see_supplier_pii(user)
    if search:
        like = f"%{_escape_like(search.strip())}%"
        # No PII search oracle for Store/Inspector: searching by a
        # contact email / GST must not confirm the value exists.
        fields = [sm.Supplier.legal_name.ilike(like, escape="\\"),
                  sm.Supplier.supplier_code.ilike(like, escape="\\")]
        if include_pii:
            fields += [sm.Supplier.contact_person.ilike(like, escape="\\"),
                       sm.Supplier.email.ilike(like, escape="\\"),
                       sm.Supplier.gst_or_tax_id.ilike(like, escape="\\")]
        query = query.filter(or_(*fields))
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
            last_grn_at=last_grn.get(s.id),
            include_pii=include_pii) for s in rows],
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
    # open_lots counts every pending lot (as list_suppliers does);
    # `lots` above is only the 50-row recent_lots window, so
    # counting from it silently capped the badge at 50.
    open_lots = int(db.query(func.count(sm.MaterialBatch.id))
                    .filter(sm.MaterialBatch.supplier_id
                            == supplier.id,
                            sm.MaterialBatch.iqc_status
                            == "PENDING_IQC").scalar() or 0)
    out = supplier_out(
        supplier,
        materials_count=sum(1 for m in materials
                            if m.approval_status != "SUSPENDED"),
        open_lots=open_lots,
        include_pii=can_see_supplier_pii(user))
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


def _required_version(payload):
    version = payload.get("version")
    if version is None or isinstance(version, bool):
        raise ApiError(422, "VALIDATION_ERROR",
                       "version is required for optimistic locking",
                       {"fields": {"version": ["required"]}})
    try:
        return int(version)
    except (TypeError, ValueError):
        raise ApiError(422, "VALIDATION_ERROR",
                       "version must be an integer",
                       {"fields": {"version": ["invalid"]}})


def update_supplier(db, user, supplier_id, payload):
    _reject_forbidden(payload, "UPDATE_SUPPLIER")
    supplier = _supplier_or_404(db, supplier_id)
    if _required_version(payload) != supplier.version:
        deny(db, user, "UPDATE_SUPPLIER", "supplier", supplier.id,
             "stale_version", 409, "CONFLICT",
             "Supplier was changed by someone else; reload and retry",
             {"current": supplier_out(
                 supplier, include_pii=can_see_supplier_pii(user))})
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
    # Version is mandatory: a status decision made against a stale
    # supplier snapshot must never land silently.
    if _required_version(payload) != supplier.version:
        deny(db, user, "SUPPLIER_STATUS", "supplier", supplier.id,
             "stale_version", 409, "CONFLICT",
             "Supplier was changed by someone else; reload and retry",
             {"current": supplier_out(
                 supplier, include_pii=can_see_supplier_pii(user))})
    before = supplier.approval_status
    supplier.approval_status = new_status
    supplier.status_remarks = remarks
    if new_status in ("APPROVED", "CONDITIONAL"):
        supplier.approved_by = user.id
        supplier.approved_at = _now()
    else:
        # BLOCKED / INACTIVE / back to PROBATION: the approval
        # marker is cleared so approved_by never claims a blocked
        # vendor is QM-approved (history stays in the audit log).
        supplier.approved_by = None
        supplier.approved_at = None
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_STATUS_CHANGED", "supplier", supplier.id,
          before={"approval_status": before},
          after={"approval_status": new_status, "remarks": remarks})
    return supplier


def delete_supplier(db, user, supplier_id):
    """Soft-delete only; GRN history keeps its vendor row. A
    supplier the QM has decided on (any status past fresh
    PROBATION, or an approval marker) can only be deleted by the
    QM (sqm:approve_vendor) — QE deleting a QM-approved vendor
    would silently undo the QM decision. QE may delete a fresh
    PROBATION supplier that was never approved."""
    supplier = _supplier_or_404(db, supplier_id)
    qm_decided = (supplier.approval_status != "PROBATION"
                  or supplier.approved_by is not None)
    if qm_decided and "sqm:approve_vendor" not in \
            user_permissions(user):
        deny(db, user, "DELETE_SUPPLIER", "supplier", supplier.id,
             "qm_approved_supplier_delete", 403, "FORBIDDEN",
             "Only the Quality Manager can delete a supplier that "
             "has a QM status decision "
             f"({supplier.approval_status})")
    supplier.deleted_at = _now()
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_DELETED", "supplier", supplier.id,
          after={"supplier_code": supplier.supplier_code,
                 "approval_status": supplier.approval_status,
                 "soft_delete": True})
    return supplier


def restore_supplier(db, user, supplier_id):
    """Undo a soft-delete. QM-only (sqm:approve_vendor, checked
    here as well as in the router): restoring a deleted vendor
    re-enables GRN against it, a QM decision."""
    if "sqm:approve_vendor" not in user_permissions(user):
        deny(db, user, "RESTORE_SUPPLIER", "supplier", supplier_id,
             "restore_requires_qm", 403, "FORBIDDEN",
             "Only the Quality Manager can restore a deleted "
             "supplier")
    supplier = _supplier_or_404(db, supplier_id,
                                include_deleted=True)
    if supplier.deleted_at is None:
        deny(db, user, "RESTORE_SUPPLIER", "supplier", supplier.id,
             "supplier_not_deleted", 409, "CONFLICT",
             "Supplier is not deleted")
    supplier.deleted_at = None
    supplier.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_RESTORED", "supplier", supplier.id,
          after={"supplier_code": supplier.supplier_code,
                 "approval_status": supplier.approval_status})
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
    inspection_mode = _enum(payload.get("inspection_mode"),
                            sm.INSPECTION_MODES, "inspection_mode",
                            default="NORMAL")
    approval_status = _enum(payload.get("approval_status"),
                            sm.ASL_STATUSES, "approval_status",
                            default="PROBATION")
    # ASL approval and SKIP_LOT (reduced inspection) are QM
    # decisions: QE (sqm:manage) may only create PROBATION
    # NORMAL/TIGHTENED mappings.
    if (approval_status == "APPROVED"
            or inspection_mode == "SKIP_LOT") and \
            "sqm:approve_vendor" not in user_permissions(user):
        deny(db, user, "CREATE_MATERIAL", "supplier", supplier.id,
             "asl_approval_requires_qm", 403, "FORBIDDEN",
             "Only the Quality Manager can create an APPROVED ASL "
             "mapping or a SKIP_LOT inspection mode; QE mappings "
             "start PROBATION with NORMAL/TIGHTENED inspection")
    template_id = payload.get("iqc_template_id")
    if template_id is not None:
        template = (db.query(models.InspectionTemplate)
                    .filter_by(id=template_id).first())
        if template is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "iqc_template_id not found",
                           {"fields": {"iqc_template_id": ["not found"]}})
        if not template.is_active:
            raise ApiError(422, "VALIDATION_ERROR",
                           "iqc_template_id is not an active template",
                           {"fields": {"iqc_template_id": ["inactive"]}})
        if template.part_id is not None and \
                str(template.part_id) != str(part_id):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "iqc_template_id belongs to a different part",
                {"fields": {"iqc_template_id": ["part mismatch"]}})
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
    valid_until = _date_or_none(payload.get("valid_until"),
                                "valid_until")
    is_primary = payload.get("is_primary", False)
    if not isinstance(is_primary, bool):
        raise ApiError(422, "VALIDATION_ERROR",
                       "is_primary must be a boolean",
                       {"fields": {"is_primary": ["invalid"]}})
    material = sm.SupplierMaterial(
        supplier_id=supplier.id,
        part_id=part_id,
        part_revision_id=payload.get("part_revision_id"),
        material_category=category,
        supplier_part_code=_clean(payload.get("supplier_part_code"),
                                  "supplier_part_code", max_length=64),
        inspection_mode=inspection_mode,
        iqc_template_id=template_id,
        is_primary=is_primary,
        approval_status=approval_status,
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


def restore_material(db, user, supplier_id, material_id,
                     payload=None):
    """Undo an ASL soft-suspend. Restores to PROBATION by default;
    restoring straight to APPROVED, or restoring a SKIP_LOT
    mapping at all, is a QM decision (sqm:approve_vendor)."""
    payload = payload or {}
    _supplier_or_404(db, supplier_id)
    material = (db.query(sm.SupplierMaterial)
                .options(joinedload(sm.SupplierMaterial.part),
                         joinedload(sm.SupplierMaterial.part_revision),
                         joinedload(sm.SupplierMaterial.supplier))
                .filter_by(id=material_id, supplier_id=supplier_id)
                .first())
    if material is None:
        raise ApiError(404, "NOT_FOUND", "ASL mapping not found")
    if material.approval_status != "SUSPENDED":
        deny(db, user, "RESTORE_MATERIAL", "supplier_material",
             material.id, "asl_not_suspended", 409, "CONFLICT",
             "ASL mapping is not suspended")
    target = _enum(payload.get("approval_status"),
                   ("APPROVED", "PROBATION"), "approval_status",
                   default="PROBATION")
    if (target == "APPROVED"
            or material.inspection_mode == "SKIP_LOT") and \
            "sqm:approve_vendor" not in user_permissions(user):
        deny(db, user, "RESTORE_MATERIAL", "supplier_material",
             material.id, "asl_restore_requires_qm", 403, "FORBIDDEN",
             "Only the Quality Manager can restore an ASL mapping "
             "to APPROVED or restore a SKIP_LOT mapping")
    material.approval_status = target
    material.version += 1
    db.flush()
    audit(db, user, "SUPPLIER_MATERIAL_RESTORED",
          "supplier_material", material.id,
          before={"approval_status": "SUSPENDED"},
          after={"approval_status": target,
                 "inspection_mode": material.inspection_mode})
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


def _grn_replay_mismatches(user, payload, grn, batches):
    """Field names where a client_event_id replay payload differs
    from the GRN it claims to replay. An idempotent retry resends
    the same payload as the same receiver; anything else is a
    collision/forgery and must 409, not return the original."""
    mismatches = []
    if grn.received_by != user.id:
        mismatches.append("received_by")
    if str(payload.get("supplier_id") or "") != str(grn.supplier_id):
        mismatches.append("supplier_id")
    for field, limit in (("invoice_no", 64), ("po_no", 64),
                         ("remarks", 2000), ("waiver_reason", 2000)):
        try:
            value = _clean(payload.get(field), field,
                           max_length=limit)
        except ApiError:
            value = object()
        if value != getattr(grn, field):
            mismatches.append(field)
    received_at = payload.get("received_at")
    if received_at is not None:
        try:
            parsed = (received_at if isinstance(received_at, datetime)
                      else datetime.fromisoformat(
                          str(received_at).replace("Z", "+00:00")))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(timezone.utc).replace(
                    tzinfo=None)
            stored = grn.received_at
            if stored is not None and stored.tzinfo is not None:
                stored = stored.astimezone(timezone.utc).replace(
                    tzinfo=None)
            if parsed != stored:
                mismatches.append("received_at")
        except (ValueError, TypeError):
            mismatches.append("received_at")
    lines = payload.get("lines")
    if not isinstance(lines, list) or len(lines) != len(batches):
        mismatches.append("lines")
        return mismatches
    for index, (line, batch) in enumerate(zip(lines, batches)):
        prefix = f"lines[{index}]"
        if str(line.get("part_id") or "") != str(batch.part_id):
            mismatches.append(f"{prefix}.part_id")
        if str(line.get("part_revision_id") or "") != str(
                batch.part_revision_id or ""):
            mismatches.append(f"{prefix}.part_revision_id")
        if str(line.get("material_category") or "").upper() != \
                batch.material_category:
            mismatches.append(f"{prefix}.material_category")
        if _clean(line.get("supplier_batch_no"), "supplier_batch_no",
                  max_length=128) != batch.supplier_batch_no:
            mismatches.append(f"{prefix}.supplier_batch_no")
        try:
            qty = _strict_decimal(line.get("qty_received"),
                                  "qty_received")
        except ApiError:
            qty = None
        if qty is None or qty != Decimal(str(batch.qty_received)):
            mismatches.append(f"{prefix}.qty_received")
        unit = _clean(line.get("unit"), "unit", max_length=16) or "NOS"
        if unit.upper() != (batch.unit or "NOS").upper():
            mismatches.append(f"{prefix}.unit")
        for field in ("mfg_date", "expiry_date"):
            try:
                value = _date_or_none(line.get(field), field)
            except ApiError:
                value = object()
            stored = getattr(batch, field)
            if isinstance(stored, datetime):
                stored = stored.date()
            if value != stored:
                mismatches.append(f"{prefix}.{field}")
        if _clean(line.get("storage_bin"), "storage_bin",
                  max_length=64) != batch.storage_bin:
            mismatches.append(f"{prefix}.storage_bin")
    return mismatches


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
        mismatches = _grn_replay_mismatches(user, payload, existing,
                                            batches)
        if mismatches:
            deny(db, user, "CREATE_GRN", "grn_receipt", existing.id,
                 "grn_replay_payload_mismatch", 409, "CONFLICT",
                 "client_event_id was already used for a different "
                 "GRN payload; refusing to replay it",
                 {"mismatched_fields": mismatches,
                  "grn_number": existing.grn_number})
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

    problems = []
    # Only APPROVED / CONDITIONAL suppliers receive without a QM
    # waiver — a PROBATION vendor has no QM approval yet.
    if supplier.approval_status not in ("APPROVED", "CONDITIONAL"):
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
        qty = _strict_decimal(
            line.get("qty_received"),
            f"lines[{index}].qty_received")
        if qty <= 0:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "qty_received must be greater than zero",
                {"fields": {f"lines[{index}].qty_received":
                            ["must be > 0"]}})
        mfg = _date_or_none(line.get("mfg_date"),
                            f"lines[{index}].mfg_date")
        expiry = _date_or_none(line.get("expiry_date"),
                               f"lines[{index}].expiry_date")
        if mfg and mfg > datetime.now(IST).date():
            raise ApiError(
                422, "VALIDATION_ERROR",
                "mfg_date cannot be in the future",
                {"fields": {f"lines[{index}].mfg_date":
                            ["in the future"]}})
        unit = (_clean(line.get("unit"), "unit", max_length=16)
                or "NOS").upper()
        if unit in ("NOS", "PCS", "BIN") and \
                qty != qty.to_integral_value():
            raise ApiError(
                422, "VALIDATION_ERROR",
                f"qty_received must be a whole number for {unit}",
                {"fields": {f"lines[{index}].qty_received":
                            [f"must be a whole number for {unit}"]}})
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
        elif material.part_revision_id is not None and str(
                line.get("part_revision_id") or "") != str(
                material.part_revision_id):
            # ASL pins a part revision: receiving a different (or
            # unstated) revision is not the approved mapping.
            problems.append(
                f"line[{index}]:asl_revision_mismatch:{category}")
        prepared.append({
            "part_id": part_id,
            "part_revision_id": line.get("part_revision_id"),
            "material_category": category,
            "supplier_batch_no": supplier_batch_no,
            "qty": qty,
            "unit": unit,
            "mfg_date": mfg, "expiry_date": expiry,
            "storage_bin": _clean(line.get("storage_bin"),
                                  "storage_bin", max_length=64),
            "material": material,
        })

    if supplier.approval_status == "BLOCKED":
        # PDF 9.1/9.3 hard stop: waiver may bypass PROBATION /
        # ASL-not-approved (incl. SUSPENDED ASL), never a BLOCKED
        # supplier. Denied + audited even for QM with a reason.
        deny(db, user, "CREATE_GRN", "supplier", supplier.id,
             "supplier_blocked", 409, "SUPPLIER_BLOCKED",
             "GRN blocked: supplier is BLOCKED; material cannot "
             "be received from a blocked supplier and a QM "
             "waiver cannot override this. Quality Manager must "
             "unblock the supplier first.",
             {"problems": problems,
              "supplier_status": supplier.approval_status,
              "waiver_not_permitted": True})
    # A waiver is only meaningful when a guard tripped. Recording
    # one on a clean GRN would fabricate a QM override that never
    # happened, so it is refused instead of stored.
    if waiver_reason and not problems:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "waiver_reason supplied but no supplier/ASL guard "
            "tripped; a waiver is only accepted when it is needed",
            {"fields": {"waiver_reason": ["not needed"]}})
    waiver = False
    if problems and waiver_reason:
        if not is_qm:
            deny(db, user, "GRN_WAIVER", "supplier", supplier.id,
                 "waiver_requires_qm", 403, "FORBIDDEN",
                 "Only the Quality Manager can waive a supplier "
                 "or ASL guard")
        if len(waiver_reason) < 10:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "waiver_reason must explain the override "
                "(at least 10 characters)",
                {"fields": {"waiver_reason": ["too short"]}})
        waiver = True
    if problems and not waiver:
        if any(p in ("supplier_blocked", "supplier_inactive")
               for p in problems):
            code = "SUPPLIER_BLOCKED"
        elif any(p.startswith("supplier_") for p in problems):
            code = "SUPPLIER_NOT_APPROVED"
        else:
            code = "ASL_NOT_APPROVED"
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
    if isinstance(received_at, str):
        try:
            received_at = datetime.fromisoformat(
                received_at.replace("Z", "+00:00"))
        except ValueError:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "received_at must be an ISO datetime",
                {"fields": {"received_at": ["invalid datetime"]}})
    # Normalize to aware UTC before storage (naive assumed UTC):
    # on SQLite an aware IST value is stored with its offset
    # stripped and NO conversion, which both falsifies the
    # receipt instant and makes an idempotent replay of the same
    # payload 409 against its own timestamp.
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=timezone.utc)
    else:
        received_at = received_at.astimezone(timezone.utc)
    # A receipt cannot be future-dated (24h device-clock-skew
    # allowance, as for client timestamps elsewhere): a 2099
    # received_at would corrupt scorecard periods, FIFO order
    # and expiry ageing. Past receipts stay allowed (paper GRN /
    # offline sync digitized late).
    if received_at > _now() + timedelta(hours=24):
        raise ApiError(
            422, "VALIDATION_ERROR",
            "received_at cannot be in the future",
            {"fields": {"received_at": ["in the future"]}})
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
        like = f"%{_escape_like(search.strip())}%"
        query = query.filter(or_(
            sm.GrnReceipt.grn_number.ilike(like, escape="\\"),
            sm.GrnReceipt.invoice_no.ilike(like, escape="\\"),
            sm.GrnReceipt.po_no.ilike(like, escape="\\")))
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
                      # batch_out -> mode_for_batch reads
                      # supplier_material.inspection_mode; without
                      # this each mapped lot lazy-loads it (N+1).
                      joinedload(sm.MaterialBatch.supplier_material),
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
        like = f"%{_escape_like(search.strip())}%"
        query = query.filter(or_(
            sm.MaterialBatch.internal_lot_code.ilike(like, escape="\\"),
            sm.MaterialBatch.supplier_batch_no.ilike(like, escape="\\")))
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
        # Accept the raw MAT-YYYY-XXXX code or any scanned payload
        # containing it (the printed lot QR encodes the MAT code).
        match = re.search(r"MAT-\d{4}-\d{4,}",
                          str(lot_code).upper())
        code = match.group(0) if match else str(lot_code).strip().upper()
        query = query.filter(
            func.upper(sm.MaterialBatch.internal_lot_code) == code)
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
        # GRN COA or an IQC COA photo both count (same rule the
        # verdict uses in _coa_present).
        "coa_present": bool(
            (batch and batch.grn and batch.grn.coa_object_key)
            or any(p.kind == "COA" for p in (iqc.photos or []))),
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
            # Replay is only a replay for the same inspector, same
            # lot, same sample. Segregation is checked BEFORE the
            # record is returned — the GRN receiver must never
            # obtain/continue the IQC through a replayed event id.
            loaded = _iqc_or_404(db, existing.id)
            _segregation_check(db, user, loaded.batch, "CREATE_IQC",
                               entity_id=loaded.id)
            requested = _batch_loaded(
                db, batch_id=payload.get("batch_id"),
                lot_code=payload.get("internal_lot_code"))
            if requested is not None and requested.id != loaded.batch_id:
                deny(db, user, "CREATE_IQC", "iqc_inspection",
                     loaded.id, "iqc_replay_batch_mismatch", 409,
                     "CONFLICT",
                     "client_event_id was already used for a "
                     "different material lot",
                     {"iqc_number": loaded.iqc_number,
                      "internal_lot_code":
                          loaded.batch.internal_lot_code})
            if loaded.inspector_id != user.id:
                deny(db, user, "CREATE_IQC", "iqc_inspection",
                     loaded.id, "iqc_replay_other_inspector", 403,
                     "FORBIDDEN",
                     "client_event_id belongs to another "
                     "inspector's IQC")
            if payload.get("sample_qty") is not None and _dec(
                    payload["sample_qty"], "sample_qty") != Decimal(
                    str(loaded.sample_qty)):
                deny(db, user, "CREATE_IQC", "iqc_inspection",
                     loaded.id, "iqc_replay_payload_mismatch", 409,
                     "CONFLICT",
                     "client_event_id replay sample_qty differs "
                     "from the original IQC",
                     {"iqc_number": loaded.iqc_number})
            return loaded, True
    batch = _batch_loaded(db, batch_id=payload.get("batch_id"),
                          lot_code=payload.get("internal_lot_code"))
    if batch is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Material batch not found (batch_id or "
                       "internal_lot_code)",
                       {"fields": {"batch_id": ["not found"]}})
    _segregation_check(db, user, batch, "CREATE_IQC")
    draft = (db.query(sm.IqcInspection)
             .filter_by(batch_id=batch.id, verdict="DRAFT").first())
    if draft is not None:
        if draft.inspector_id == user.id:
            if payload.get("sample_qty") is not None and _dec(
                    payload["sample_qty"], "sample_qty") != Decimal(
                    str(draft.sample_qty)):
                deny(db, user, "CREATE_IQC", "iqc_inspection",
                     draft.id, "iqc_draft_payload_mismatch", 409,
                     "CONFLICT",
                     "An IQC draft already exists for this lot "
                     "with a different sample_qty; continue that "
                     "draft instead of starting over",
                     {"existing_iqc_id": str(draft.id),
                      "iqc_number": draft.iqc_number})
            return _iqc_or_404(db, draft.id), True
        deny(db, user, "CREATE_IQC", "material_batch", batch.id,
             "iqc_draft_exists", 409, "CONFLICT",
             f"An IQC draft ({draft.iqc_number}) already exists "
             "for this lot",
             {"existing_iqc_id": str(draft.id),
              "iqc_number": draft.iqc_number})
    # ON_HOLD lots get a re-IQC path: a NEW inspection supersedes
    # the held decision (the held IQC + its quarantine stay as
    # history; the open quarantine still blocks release until a
    # four-eyes disposition). ACCEPTED/REJECTED/RELEASED lots are
    # terminal for IQC.
    supersedes = None
    if batch.iqc_status == "ON_HOLD":
        supersedes = (db.query(sm.IqcInspection)
                      .filter_by(batch_id=batch.id, verdict="ON_HOLD")
                      .order_by(sm.IqcInspection.created_at.desc())
                      .first())
    elif batch.iqc_status != "PENDING_IQC":
        deny(db, user, "CREATE_IQC", "material_batch", batch.id,
             f"batch_status_{batch.iqc_status.lower()}", 409,
             "CONFLICT",
             f"Lot {batch.internal_lot_code} is {batch.iqc_status}; "
             "IQC can only start on a PENDING_IQC or ON_HOLD "
             "(re-IQC) lot",
             {"iqc_status": batch.iqc_status})
    sample = _dec(payload.get("sample_qty")
                  if payload.get("sample_qty") is not None else 0,
                  "sample_qty")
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
    if supersedes is not None:
        # Back to PENDING_IQC while the re-inspection runs: the
        # lot is undecided again and release stays blocked.
        batch.iqc_status = "PENDING_IQC"
        batch.version += 1
    db.flush()
    audit(db, user, "IQC_CREATED", "iqc_inspection", iqc.id,
          after={"iqc_number": iqc.iqc_number,
                 "internal_lot_code": batch.internal_lot_code,
                 "inspection_mode": iqc.inspection_mode,
                 "sample_qty": float(sample),
                 "supersedes_iqc_id": (str(supersedes.id)
                                       if supersedes else None),
                 "supersedes_iqc_number": (supersedes.iqc_number
                                           if supersedes else None)})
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


def _template_mandatory_checks(db, batch):
    """Mandatory floor from the ASL IQC template: enabled +
    required checkpoints of the latest PUBLISHED template version
    (latest version at all if none published — fail closed, a
    draft template's mandatory checks still floor the IQC)."""
    material = getattr(batch, "supplier_material", None)
    template_id = getattr(material, "iqc_template_id", None)
    if not template_id:
        return []
    versions = (db.query(models.InspectionTemplateVersion)
                .options(joinedload(
                    models.InspectionTemplateVersion
                    .checkpoint_versions))
                .filter_by(template_id=template_id)
                .order_by(
                    models.InspectionTemplateVersion
                    .version_number.desc()).all())
    if not versions:
        return []
    chosen = next((v for v in versions if v.status == "PUBLISHED"),
                  versions[0])
    checks = []
    for cv in chosen.checkpoint_versions:
        if cv.is_enabled and cv.is_required:
            checks.append({
                "label": cv.label,
                "result_type": cv.result_type,
                "spec_min": (Decimal(str(cv.numeric_min))
                             if cv.numeric_min is not None else None),
                "spec_max": (Decimal(str(cv.numeric_max))
                             if cv.numeric_max is not None else None),
                "unit": cv.unit,
            })
    return checks


def _norm_label(label):
    return " ".join(str(label or "").split()).casefold()


def _template_floor_problems(db, iqc, rows, *, require_present):
    """rows: dicts with check_label/is_mandatory/spec_min/spec_max/
    unit/measured_value. Returns problem strings: a mandatory
    template check omitted (submit only), downgraded to optional,
    given looser spec bounds than the template, or a numeric
    mandatory check without a measured value."""
    problems = []
    by_label = {_norm_label(r["check_label"]): r for r in rows}
    for check in _template_mandatory_checks(db, iqc.batch):
        row = by_label.get(_norm_label(check["label"]))
        if row is None:
            if require_present:
                problems.append(
                    f"missing mandatory template check: "
                    f"{check['label']}")
            continue
        if not row["is_mandatory"]:
            problems.append(
                f"mandatory template check downgraded to "
                f"optional: {check['label']}")
        if check["spec_min"] is not None and (
                row["spec_min"] is None
                or row["spec_min"] < check["spec_min"]):
            problems.append(
                f"spec_min loosened below template for: "
                f"{check['label']}")
        if check["spec_max"] is not None and (
                row["spec_max"] is None
                or row["spec_max"] > check["spec_max"]):
            problems.append(
                f"spec_max loosened above template for: "
                f"{check['label']}")
        if check["unit"] and row["unit"] and \
                str(row["unit"]).casefold() != \
                str(check["unit"]).casefold():
            problems.append(
                f"unit differs from template for: {check['label']}")
        numeric = (check["result_type"] == "NUMERIC"
                   or check["spec_min"] is not None
                   or check["spec_max"] is not None)
        if numeric and row["measured_value"] is None and \
                require_present:
            problems.append(
                f"numeric mandatory check has no measured "
                f"value: {check['label']}")
    return problems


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
    seen_labels = set()
    for index, row in enumerate(rows):
        label = _clean(row.get("check_label"),
                       f"results[{index}].check_label",
                       required=True, max_length=255)
        if _norm_label(label) in seen_labels:
            raise ApiError(
                422, "VALIDATION_ERROR",
                f"duplicate check_label: {label}",
                {"fields": {f"results[{index}].check_label":
                            ["duplicate"]}})
        seen_labels.add(_norm_label(label))
        # Spec/measured: finite, bounded, strict 4dp, negative
        # bounds allowed (e.g. -0.05 mm).
        spec_min = (_spec_dec(row["spec_min"],
                              f"results[{index}].spec_min")
                    if row.get("spec_min") is not None else None)
        spec_max = (_spec_dec(row["spec_max"],
                              f"results[{index}].spec_max")
                    if row.get("spec_max") is not None else None)
        measured = (_spec_dec(row["measured_value"],
                              f"results[{index}].measured_value")
                    if row.get("measured_value") is not None else None)
        if (spec_min is not None and spec_max is not None
                and spec_min > spec_max):
            raise ApiError(422, "VALIDATION_ERROR",
                           "spec_min cannot exceed spec_max",
                           {"fields": {"spec_min": ["above spec_max"]}})
        verdict = _enum(row.get("verdict"), sm.IQC_RESULT_VERDICTS,
                        f"results[{index}].verdict", default="NA")
        if (spec_min is not None or spec_max is not None) and \
                measured is None and verdict in ("OK", "NG"):
            # A numeric check decided without a measurement is a
            # fabricated verdict.
            raise ApiError(
                422, "VALIDATION_ERROR",
                "measured_value is required for a numeric check "
                f"decided {verdict}: {label}",
                {"fields": {f"results[{index}].measured_value":
                            ["required for numeric check"]}})
        is_mandatory = row.get("is_mandatory", True)
        if not isinstance(is_mandatory, bool):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "is_mandatory must be a boolean",
                {"fields": {f"results[{index}].is_mandatory":
                            ["invalid"]}})
        verdict, forced = _forced_verdict(spec_min, spec_max,
                                          measured, verdict)
        prepared.append(sm.IqcResult(
            iqc_id=iqc.id, check_label=label,
            is_mandatory=is_mandatory,
            spec_min=spec_min, spec_max=spec_max,
            unit=_clean(row.get("unit"), "unit", max_length=32),
            measured_value=measured, verdict=verdict,
            remark=_clean(row.get("remark"), "remark",
                          max_length=2000),
            sort_order=index))
    # Draft saves may omit template checks (work in progress), but
    # a present mandatory template check can never be downgraded
    # or given looser bounds. Omission is blocked at submit.
    floor = _template_floor_problems(
        db, iqc,
        [{"check_label": r.check_label,
          "is_mandatory": r.is_mandatory,
          "spec_min": r.spec_min, "spec_max": r.spec_max,
          "unit": r.unit, "measured_value": r.measured_value}
         for r in prepared],
        require_present=False)
    if floor:
        raise ApiError(422, "VALIDATION_ERROR",
                       "IQC template mandatory floor: "
                       + "; ".join(floor),
                       {"fields": {"results": floor}})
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
    # Re-validate stored quantities through the strict Decimal
    # gate too (finite / bounded / 3dp), whatever path set them.
    for field in ("sample_qty", "inspected_qty", "rejected_qty"):
        _dec(getattr(iqc, field), field)
    if Decimal(str(iqc.rejected_qty)) > Decimal(str(iqc.inspected_qty)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "rejected_qty cannot exceed inspected_qty",
                       {"fields": {"rejected_qty": ["exceeds inspected"]}})
    batch = iqc.batch
    if batch is not None:
        lot_qty = Decimal(str(batch.qty_received))
        if Decimal(str(iqc.sample_qty)) > lot_qty:
            raise ApiError(422, "VALIDATION_ERROR",
                           "sample_qty cannot exceed lot qty_received",
                           {"fields": {"sample_qty": ["exceeds lot qty"]}})
        if Decimal(str(iqc.inspected_qty)) > lot_qty:
            raise ApiError(422, "VALIDATION_ERROR",
                           "inspected_qty cannot exceed lot "
                           "qty_received",
                           {"fields": {"inspected_qty":
                                       ["exceeds lot qty"]}})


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


def _supplier_accept_block(batch, supplier):
    """Supplier status that blocks IQC-accept / release, or None.
    A supplier dropped to PROBATION/INACTIVE after GRN must not
    have its lot accepted/released — unless this very GRN was
    received under a QM waiver, which already decided that
    receipt explicitly. BLOCKED is never waived (PDF 9.1/9.3):
    a waiver GRN whose supplier is later BLOCKED stays blocked
    until QM unblocks the supplier."""
    if supplier is None:
        return None
    if getattr(supplier, "deleted_at", None) is not None:
        return "DELETED"
    if supplier.approval_status in ("APPROVED", "CONDITIONAL"):
        return None
    if supplier.approval_status == "BLOCKED":
        return "BLOCKED"
    grn = getattr(batch, "grn", None) if batch is not None else None
    if grn is not None and grn.waiver_by and grn.waiver_reason:
        return None
    return supplier.approval_status


def _asl_release_block(batch):
    """ASL mapping suspended/expired after IQC acceptance blocks
    release to production (mirrors the supplier-status block): a
    suspended mapping is an active quality decision against this
    supplier+part, so accepted stock must not flow until QM/QE
    restores the mapping. A waiver lot with no mapping has nothing
    to suspend and is unaffected."""
    material = getattr(batch, "supplier_material", None)
    if material is None:
        return None
    return _asl_problem(material)


def _asl_waived(batch, problem) -> bool:
    """Scoped QM-waiver exception for an ASL problem at IQC verdict:
    the GRN waiver covers only a problem that already existed when
    QM waived it (suspension recorded before the waiver, or expiry
    date already passed at waiver). A suspension/expiry AFTER the
    waiver is a new quality decision and is never waived."""
    grn = getattr(batch, "grn", None) if batch is not None else None
    if not grn or not grn.waiver_by or not grn.waiver_reason \
            or not grn.waiver_at:
        return False
    material = getattr(batch, "supplier_material", None)
    waiver_at = grn.waiver_at
    if waiver_at.tzinfo is None:
        waiver_at = waiver_at.replace(tzinfo=timezone.utc)
    if problem == "asl_expired" and material is not None \
            and material.valid_until:
        return material.valid_until < waiver_at.date()
    if material is not None and material.updated_at:
        updated = material.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        return updated <= waiver_at
    return False


def compute_iqc_verdict(iqc):
    """Returns (verdict, reasons[]). Rules (documented, no invented
    AQL acceptance numbers — any rejected sample qty rejects):
    - expired lot -> REJECTED
    - rejected_qty > 0 or mandatory NG -> REJECTED
    - supplier not APPROVED/CONDITIONAL at decision time (and no
      QM waiver on this GRN) -> ON_HOLD, never ACCEPTED
    - results present but not one OK check (e.g. a single NA)
      -> ON_HOLD; acceptance needs positive evidence
    - numeric mandatory check without measured value -> ON_HOLD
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
    asl_problem = _asl_release_block(batch) if batch is not None else None
    if asl_problem and not _asl_waived(batch, asl_problem):
        add("ASL_NOT_APPROVED",
            f"ASL mapping is {asl_problem}; lot cannot be accepted "
            "until the mapping is restored (or QM waives this lot)",
            "HOLD")
    if mode == "NORMAL" and Decimal(str(iqc.sample_qty)) > 0 \
            and Decimal(str(iqc.inspected_qty)) \
            < Decimal(str(iqc.sample_qty)):
        add("INSPECTED_BELOW_SAMPLE",
            f"NORMAL mode: inspected_qty "
            f"{float(iqc.inspected_qty):g} is below sample_qty "
            f"{float(iqc.sample_qty):g}; the full sample must be "
            "inspected before acceptance", "HOLD")
    blocked_status = _supplier_accept_block(
        batch, getattr(iqc, "supplier", None)
        or (batch.supplier if batch is not None else None))
    if blocked_status:
        add("SUPPLIER_NOT_APPROVED",
            f"Supplier is {blocked_status}; lot cannot be "
            "accepted until the Quality Manager approves the "
            "supplier (or waives this GRN)", "HOLD")
    ok_count = 0
    for r in results:
        verdict, forced = _forced_verdict(
            Decimal(str(r.spec_min)) if r.spec_min is not None else None,
            Decimal(str(r.spec_max)) if r.spec_max is not None else None,
            Decimal(str(r.measured_value))
            if r.measured_value is not None else None,
            r.verdict)
        if verdict == "OK":
            ok_count += 1
        if r.is_mandatory and (r.spec_min is not None
                               or r.spec_max is not None) and \
                r.measured_value is None:
            add("MEASURED_VALUE_MISSING",
                f"Numeric mandatory check has no measured "
                f"value: {r.check_label}", "HOLD")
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
    if results and ok_count == 0:
        add("NO_OK_CHECKS",
            "No check was recorded OK; a lot cannot be accepted "
            "on NA/NG evidence alone", "HOLD")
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
        # Decided replay only for the identical payload; different
        # quantities/remarks are a mismatch, not a silent replay
        # of a decision made on other numbers.
        mismatches = []
        for field in ("sample_qty", "inspected_qty",
                      "rejected_qty"):
            if payload.get(field) is not None and _dec(
                    payload[field], field) != Decimal(
                    str(getattr(iqc, field))):
                mismatches.append(field)
        if payload.get("remarks") is not None and _clean(
                payload["remarks"], "remarks",
                max_length=2000) != iqc.remarks:
            mismatches.append("remarks")
        if mismatches:
            deny(db, user, "IQC_SUBMIT", "iqc_inspection", iqc.id,
                 "iqc_submit_replay_mismatch", 409, "CONFLICT",
                 f"{iqc.iqc_number} is already {iqc.verdict} and "
                 "the replay payload differs from the decided "
                 "inspection",
                 {"verdict": iqc.verdict,
                  "mismatched_fields": mismatches})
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
        if not any(r.is_mandatory for r in iqc.results):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "At least one mandatory checklist result is "
                f"required in {mode} mode",
                {"fields": {"results": ["mandatory check required"]}})
        if Decimal(str(iqc.sample_qty)) <= 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "sample_qty must be greater than zero "
                           f"in {mode} mode",
                           {"fields": {"sample_qty": ["must be > 0"]}})
        if Decimal(str(iqc.inspected_qty)) <= 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "inspected_qty must be greater than zero "
                           f"in {mode} mode",
                           {"fields": {"inspected_qty": ["must be > 0"]}})
    if mode == "TIGHTENED" and Decimal(str(iqc.inspected_qty)) < \
            Decimal(str(iqc.sample_qty)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "TIGHTENED mode: inspected_qty must cover "
                       "the full sample_qty",
                       {"fields": {"inspected_qty": ["below sample"]}})
    # Template mandatory floor at the decision point: omitted /
    # downgraded / loosened mandatory checks and numeric
    # mandatory checks without a measurement cannot be submitted.
    floor = _template_floor_problems(
        db, iqc,
        [{"check_label": r.check_label,
          "is_mandatory": bool(r.is_mandatory),
          "spec_min": (Decimal(str(r.spec_min))
                       if r.spec_min is not None else None),
          "spec_max": (Decimal(str(r.spec_max))
                       if r.spec_max is not None else None),
          "unit": r.unit,
          "measured_value": (Decimal(str(r.measured_value))
                             if r.measured_value is not None
                             else None)}
         for r in iqc.results],
        require_present=True)
    if floor:
        raise ApiError(422, "VALIDATION_ERROR",
                       "IQC template mandatory floor: "
                       + "; ".join(floor),
                       {"fields": {"results": floor}})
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
                      joinedload(sm.IqcInspection.inspector),
                      # iqc_out(detail=False) reads photos only for
                      # the COA flag; selectinload (kind only) is
                      # one query for the page instead of one lazy
                      # load per row.
                      selectinload(sm.IqcInspection.photos)
                      .load_only(sm.IqcPhoto.kind,
                                 sm.IqcPhoto.iqc_id)))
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
        like = f"%{_escape_like(search.strip())}%"
        query = query.join(
            sm.MaterialBatch,
            sm.MaterialBatch.id == sm.IqcInspection.batch_id).filter(
                or_(sm.IqcInspection.iqc_number.ilike(like, escape="\\"),
                    sm.MaterialBatch.internal_lot_code.ilike(like, escape="\\"),
                    sm.MaterialBatch.supplier_batch_no.ilike(like, escape="\\")))
    total = query.count()
    rows = (query.order_by(sm.IqcInspection.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [iqc_out(r, detail=False) for r in rows],
            "total": total, "page": page, "page_size": page_size}


def _open_quarantine_for_batch(db, batch):
    """Open containment hold linked to this lot, if any. A lot
    re-accepted on re-IQC still has its ON_HOLD quarantine open;
    release/production use stays blocked until that hold gets a
    four-eyes disposition.

    Manual holds carry no material_batch_id (the containment API
    has no such field): they name the lot by batch_lot /
    material_lot / supplier_lot codes. A manual hold for this
    part naming this lot's internal or supplier batch code is
    therefore the same hold for gate purposes — otherwise QE
    could quarantine a suspect lot by code and Store could still
    release it through SQM. Code collisions fail closed."""
    from . import containment_models as cm
    batch_id = getattr(batch, "id", batch)
    query = db.query(cm.QuarantineRecord).filter(
        cm.QuarantineRecord.status.in_(
            cm.OPEN_QUARANTINE_STATUSES))
    part_id = getattr(batch, "part_id", None)
    codes = {str(c).strip().lower() for c in (
        getattr(batch, "internal_lot_code", None),
        getattr(batch, "supplier_batch_no", None)) if c}
    if part_id is not None and codes:
        query = query.filter(or_(
            cm.QuarantineRecord.material_batch_id == batch_id,
            (cm.QuarantineRecord.part_id == part_id) & or_(
                func.lower(cm.QuarantineRecord.batch_lot).in_(codes),
                func.lower(cm.QuarantineRecord.material_lot).in_(
                    codes),
                func.lower(cm.QuarantineRecord.supplier_lot).in_(
                    codes))))
    else:
        query = query.filter(
            cm.QuarantineRecord.material_batch_id == batch_id)
    return query.order_by(
        cm.QuarantineRecord.created_at.desc()).first()


def release_batch(db, user, batch_id, payload=None):
    """Issue an ACCEPTED lot to production: quarantined -> available.
    409 (audited BATCH_RELEASE_DENIED) for any non-ACCEPTED or
    expired lot, whoever asks. Partial qty keeps ACCEPTED until
    the quarantined remainder is fully issued (then RELEASED)."""
    payload = payload or {}
    batch = _batch_loaded(db, batch_id=batch_id)
    if batch is None:
        raise ApiError(404, "NOT_FOUND", "Material batch not found")
    # Idempotent issue: an offline retry carrying the same
    # client_event_id must never double-issue quantity. The
    # BATCH_RELEASED audit row is the durable replay record
    # (no schema change); a reused event id with a different
    # actor/qty is an audited 409, checked before the status
    # gates so a retry of a full release replays instead of
    # 409ing on RELEASED.
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", required=False,
                             max_length=128)
    if client_event_id:
        prior = [a for a in db.query(models.AuditLog).filter(
            models.AuditLog.action == "BATCH_RELEASED",
            models.AuditLog.entity_type == "material_batch",
            models.AuditLog.entity_id == batch.id).all()
            if (a.after or {}).get("client_event_id")
            == client_event_id]
        if prior:
            first = prior[0]
            qty = (_dec(payload["qty"], "qty")
                   if payload.get("qty") is not None else None)
            if (first.actor_id != user.id
                    or (qty is not None and Decimal(str(
                        (first.after or {}).get(
                            "qty_released"))) != qty)):
                deny(db, user, "BATCH_RELEASE", "material_batch",
                     batch.id, "release_replay_mismatch", 409,
                     "CONFLICT",
                     "client_event_id was already used for a "
                     "different batch release",
                     {"iqc_status": batch.iqc_status},
                     audit_action="BATCH_RELEASE_DENIED")
            return batch, True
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
    blocked_status = _supplier_accept_block(batch, batch.supplier)
    if blocked_status:
        deny(db, user, "BATCH_RELEASE", "material_batch", batch.id,
             f"supplier_{blocked_status.lower()}", 409,
             "SUPPLIER_NOT_APPROVED",
             f"Supplier is {blocked_status}; lot "
             f"{batch.internal_lot_code} cannot be released until "
             "the Quality Manager approves the supplier",
             {"iqc_status": batch.iqc_status,
              "supplier_status": blocked_status},
             audit_action="BATCH_RELEASE_DENIED")
    asl_problem = _asl_release_block(batch)
    if asl_problem:
        deny(db, user, "BATCH_RELEASE", "material_batch", batch.id,
             asl_problem, 409, "ASL_NOT_APPROVED",
             f"ASL mapping for lot {batch.internal_lot_code} is "
             f"{asl_problem}; release blocked until the mapping "
             "is restored",
             {"iqc_status": batch.iqc_status,
              "asl_problem": asl_problem},
             audit_action="BATCH_RELEASE_DENIED")
    hold = _open_quarantine_for_batch(db, batch)
    if hold is not None:
        deny(db, user, "BATCH_RELEASE", "material_batch", batch.id,
             "open_quarantine_hold", 409, "QUARANTINE_HOLD_OPEN",
             f"Lot {batch.internal_lot_code} has an open "
             f"quarantine hold ({hold.hold_tag_no}); release needs "
             "its four-eyes disposition first",
             {"iqc_status": batch.iqc_status,
              "hold_tag_no": hold.hold_tag_no,
              "quarantine_id": str(hold.id)},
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
                 "client_event_id": client_event_id,
                 "remarks": _clean(payload.get("remarks"), "remarks",
                                   max_length=2000)})
    return _batch_loaded(db, batch_id=batch.id), False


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
    blocked_status = _supplier_accept_block(batch, batch.supplier)
    if blocked_status:
        reasons.append({
            "code": "SUPPLIER_NOT_APPROVED",
            "message": f"Supplier is {blocked_status}; lot "
                       f"{batch.internal_lot_code} may not go to "
                       "production until the Quality Manager "
                       "approves the supplier",
            "material_batch_id": str(batch.id),
            "internal_lot_code": batch.internal_lot_code,
            "supplier_status": blocked_status})
    asl_problem = _asl_release_block(batch)
    if asl_problem:
        reasons.append({
            "code": "ASL_NOT_APPROVED",
            "message": f"ASL mapping for lot "
                       f"{batch.internal_lot_code} is "
                       f"{asl_problem}; lot may not go to "
                       "production until the mapping is restored",
            "material_batch_id": str(batch.id),
            "internal_lot_code": batch.internal_lot_code,
            "asl_problem": asl_problem})
    hold = _open_quarantine_for_batch(db, batch)
    if hold is not None:
        reasons.append({
            "code": "QUARANTINE_HOLD_OPEN",
            "message": f"Lot {batch.internal_lot_code} has an "
                       f"open quarantine hold ({hold.hold_tag_no})",
            "material_batch_id": str(batch.id),
            "internal_lot_code": batch.internal_lot_code,
            "hold_tag_no": hold.hold_tag_no,
            "quarantine_id": str(hold.id)})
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


def _config_disclaimer(config):
    """DEMO disclaimer text is shown ONLY for a demo config. A
    legacy official (SOP) config that stored the demo text gets an
    official note instead; a QM-supplied custom disclaimer on an
    official config is kept verbatim."""
    text = (getattr(config, "disclaimer", None) or "").strip()
    if getattr(config, "is_demo", True):
        return text or sm.SCORECARD_DISCLAIMER
    if not text or text == sm.SCORECARD_DISCLAIMER.strip() \
            or text.upper().startswith("DEMO"):
        sop = getattr(config, "sop_ref", None)
        return (f"Official SOP config ({sop}); weights and tier "
                "bands are plant-approved." if sop else
                "Official SOP config; weights and tier bands are "
                "plant-approved.")
    return text


def _escape_like(text):
    """Escape LIKE/ILIKE wildcards so a recall search for a lot
    containing % or _ matches literally, never as a pattern."""
    return (str(text).replace("\\", "\\\\")
            .replace("%", "\\%").replace("_", "\\_"))


def config_out(c) -> dict:
    return {
        "id": str(c.id), "version_no": c.version_no,
        "is_active": bool(c.is_active), "is_demo": bool(c.is_demo),
        "sop_ref": c.sop_ref,
        "disclaimer": _config_disclaimer(c),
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
    # bool is an int subclass (True == 1) and NaN/Infinity slip
    # past every range comparison: both are 422, never a weight.
    if isinstance(value, bool):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    if not math.isfinite(number):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a finite number",
                       {"fields": {field: ["invalid number"]}})
    if integer:
        if number != int(number):
            raise ApiError(422, "VALIDATION_ERROR",
                           f"{field} must be a whole number",
                           {"fields": {field: ["invalid number"]}})
        value = int(number)
    else:
        value = number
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
    if weights["acceptance_weight"] <= 0 \
            or weights["repeat_penalty_weight"] <= 0:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "acceptance_weight and repeat_penalty_weight must be "
            "greater than zero",
            {"fields": {"acceptance_weight": ["must be > 0"],
                        "repeat_penalty_weight": ["must be > 0"]}})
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
    if is_demo is not None and not isinstance(is_demo, bool):
        raise ApiError(422, "VALIDATION_ERROR",
                       "is_demo must be true or false",
                       {"fields": {"is_demo": ["invalid value"]}})
    is_demo = (not sop_ref) if is_demo is None else is_demo
    if not is_demo and not sop_ref:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "A non-demo (official SOP) config requires sop_ref",
            {"fields": {"sop_ref": ["required when is_demo=false"]}})
    # The DEMO disclaimer is the default ONLY for a demo config;
    # an official SOP config never inherits demo wording.
    disclaimer = (_clean(payload.get("disclaimer"), "disclaimer",
                         max_length=2000)
                  or (sm.SCORECARD_DISCLAIMER if is_demo else
                      f"Official SOP config ({sop_ref}); weights "
                      "and tier bands are plant-approved."))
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


def _effective_lot_status(batch, as_of):
    """Lot status as of an instant, expiry-consistent: a lot past
    its expiry_date counts EXPIRED whether or not a release
    attempt has flipped iqc_status yet, so the scorecard, S2 and
    the release gate can never disagree about the same lot.
    CONSUMED/REJECTED/RETURNED keep their decided status (the
    decision already happened); PENDING/ON_HOLD/ACCEPTED/RELEASED
    past expiry are EXPIRED, never accepted/pending."""
    status = batch.iqc_status
    if status == "EXPIRED":
        return "EXPIRED"
    if status in ("PENDING_IQC", "ON_HOLD", "ACCEPTED", "RELEASED") \
            and batch.expiry_date is not None:
        expiry = batch.expiry_date
        if isinstance(expiry, datetime):
            expiry = expiry.date()
        if expiry < _aware(as_of).astimezone(IST).date():
            return "EXPIRED"
    return status


def _decided_at_map(db, batch_ids):
    """batch_id -> latest IQC decided_at (ACCEPTED/REJECTED/
    ON_HOLD). Period membership for a decided/held lot is its
    decided_at everywhere (scorecard, S2, repeat window, PPM),
    never the GRN/batch created_at."""
    if not batch_ids:
        return {}
    rows = (db.query(sm.IqcInspection.batch_id,
                     func.max(sm.IqcInspection.decided_at))
            .filter(sm.IqcInspection.batch_id.in_(batch_ids),
                    sm.IqcInspection.verdict.in_(
                        ("ACCEPTED", "REJECTED", "ON_HOLD")),
                    sm.IqcInspection.decided_at.isnot(None))
            .group_by(sm.IqcInspection.batch_id).all())
    return {batch_id: _aware(decided)
            for batch_id, decided in rows if decided}


def _lot_period_date(batch, decided_map):
    """Date that places a lot in a period: decided_at when a
    decision exists, else created_at for a still-pending lot
    (legacy decided rows without an IQC fall back to updated_at)."""
    decided = decided_map.get(batch.id)
    if decided is not None:
        return decided
    if batch.iqc_status == "PENDING_IQC":
        return _aware(batch.created_at)
    return _aware(batch.updated_at or batch.created_at)


def compute_scorecard(db, supplier, *, date_from=None, date_to=None,
                      config=None, part_id=None, category=None):
    """Scorecard for one supplier (see header). part_id/category
    scope EVERY component (lots, PPM, SCAR timeliness, repeat
    score); the period is [date_from, date_to) on decided_at."""
    from . import ncr_models as nm
    config = config or active_scorecard_config(db)
    if category:
        category = _enum(category, sm.MATERIAL_CATEGORIES,
                         "category")
    start, end = _period_bounds(date_from, date_to)
    now = _now()
    as_of = (end - timedelta(microseconds=1)) if end else now
    batch_q = db.query(sm.MaterialBatch).filter(
        sm.MaterialBatch.supplier_id == supplier.id)
    if part_id:
        batch_q = batch_q.filter(sm.MaterialBatch.part_id == part_id)
    if category:
        batch_q = batch_q.filter(
            sm.MaterialBatch.material_category == category)
    batches = batch_q.all()
    decided_map = _decided_at_map(db, [b.id for b in batches])
    counts = {"total": 0, "accepted": 0, "rejected": 0, "rtv": 0,
              "pending": 0, "on_hold": 0, "expired": 0}
    for batch in batches:
        when = _lot_period_date(batch, decided_map)
        if start and (when is None or when < start):
            continue
        if end and (when is None or when >= end):
            continue
        eff = _effective_lot_status(batch, as_of)
        counts["total"] += 1
        if eff in ACCEPTED_LOT_STATUSES:
            counts["accepted"] += 1
        elif eff in REJECTED_LOT_STATUSES:
            counts["rejected"] += 1
            if eff == "RETURNED":
                counts["rtv"] += 1
        elif eff == "PENDING_IQC":
            counts["pending"] += 1
        elif eff == "ON_HOLD":
            counts["on_hold"] += 1
        elif eff == "EXPIRED":
            counts["expired"] += 1
    total_lots = counts["total"]
    accepted, rejected = counts["accepted"], counts["rejected"]
    rtv, pending = counts["rtv"], counts["pending"]
    on_hold, expired = counts["on_hold"], counts["expired"]
    decided = accepted + rejected

    # PPM quantities: decided IQCs (decided_at in period) whose
    # lot is still a decided lot at period end — an accepted lot
    # that has since expired leaves both the lot counts and PPM.
    batch_by_id = {b.id: b for b in batches}
    iqc_q = db.query(sm.IqcInspection).filter(
        sm.IqcInspection.supplier_id == supplier.id,
        sm.IqcInspection.verdict.in_(("ACCEPTED", "REJECTED")))
    if start:
        iqc_q = iqc_q.filter(sm.IqcInspection.decided_at >= start)
    if end:
        iqc_q = iqc_q.filter(sm.IqcInspection.decided_at < end)
    inspected_qty = rejected_qty = 0.0
    for iqc in iqc_q.all():
        batch = batch_by_id.get(iqc.batch_id)
        if batch is None:
            continue  # outside part/category scope
        if _effective_lot_status(batch, as_of) \
                not in DECIDED_LOT_STATUSES:
            continue
        inspected_qty += float(iqc.inspected_qty or 0)
        rejected_qty += float(iqc.rejected_qty or 0)

    scar_q = db.query(nm.NcrRecord).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.supplier_id == supplier.id)
    scars = []
    for record in scar_q.all():
        if part_id and str(record.part_id) != str(part_id):
            continue
        if category:
            lot = record.material_batch
            if lot is None or lot.material_category != category:
                continue
        scars.append(record)
    # A SCAR counts once its outcome is known: due date reached
    # (responded late or still overdue) OR response already
    # received by period end/now. An early response must count
    # as on-time immediately — counting only past-due SCARs made
    # early replies invisible while late ones counted at once,
    # understating on_time_scar_pct and the composite.
    due_scars = [s for s in scars
                 if s.supplier_response_due_at
                 and (not start or _aware(
                     s.supplier_response_due_at) >= start)
                 and ((_aware(s.supplier_response_due_at) < end
                       if end else _aware(
                           s.supplier_response_due_at) <= now)
                      or (s.supplier_response_received_at
                          and _aware(
                              s.supplier_response_received_at)
                          <= as_of))]
    on_time = sum(
        1 for s in due_scars
        if s.supplier_response_received_at
        and _aware(s.supplier_response_received_at)
        <= _aware(s.supplier_response_due_at))
    # Open/overdue are a snapshot as of period end (or now): a
    # SCAR created after the period never inflates that period.
    snapshot = [s for s in scars if s.status == "OPEN"
                and (not end or _aware(s.created_at) < end)]
    open_scars = len(snapshot)
    overdue_scars = sum(
        1 for s in snapshot
        if s.supplier_response_due_at
        and not s.supplier_response_received_at
        and _aware(s.supplier_response_due_at) < as_of)

    # Repeat score: trailing repeat_window_days ending AT period
    # end (or now), same part/category scope, decided_at based;
    # rejects decided after period end never count backwards.
    window_start = (end or now) - timedelta(
        days=config.repeat_window_days)
    recent_rejects = 0
    for batch in batches:
        if _effective_lot_status(batch, as_of) \
                not in REJECTED_LOT_STATUSES:
            continue
        when = _lot_period_date(batch, decided_map)
        if when is None or when < window_start:
            continue
        if end and when >= end:
            continue
        if not end and when > now:
            continue
        recent_rejects += 1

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
        "on_hold_lots": on_hold, "expired_lots": expired,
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
        "disclaimer": _config_disclaimer(config),
        "formula": (
            "decided=ACCEPTED/RELEASED/CONSUMED+REJECTED+RETURNED"
            "(RTV) by IQC decided_at in period; pending/on-hold/"
            "expired excluded (expired = past expiry_date at "
            "period end, flipped or not); composite=weighted"
            "(acceptance, SCAR on-time, repeat score) per config "
            f"v{config.version_no}; repeat = rejects decided in "
            f"the {config.repeat_window_days}d window ending at "
            "period end, same part/category scope; null below "
            f"{config.min_lots} decided lots"),
    }

def scorecard_for_supplier(db, supplier_id, **filters):
    supplier = _supplier_or_404(db, supplier_id)
    return compute_scorecard(db, supplier, **filters)


def _refresh_cached_tier(db, supplier_id):
    """Persist cached_score/quality_tier from the live scorecard.
    Version bumps only when the cache actually changes, so an
    IQC decision never silently invalidates an editor's version
    for a no-op refresh."""
    supplier = db.get(sm.Supplier, supplier_id)
    if supplier is None:
        return None
    card = compute_scorecard(db, supplier)
    if (supplier.cached_score != card["composite_score"]
            or supplier.quality_tier != card["tier"]):
        supplier.cached_score = card["composite_score"]
        supplier.quality_tier = card["tier"]
        supplier.version += 1
        db.flush()
    return card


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
                    search=None, date_from=None, date_to=None,
                    supplier_id=None, part_id=None):
    """Scorecards for the supplier-filtered set. category/part_id
    scope each card's computation (not just which suppliers are
    listed); tier_distribution is counted BEFORE the tier filter
    but AFTER every supplier filter (status/category/search/
    supplier_id), so filtering to Tier B still shows the whole
    filtered population's distribution."""
    config = active_scorecard_config(db)
    # Validate every filter up front: an invalid value is a 422
    # even when the supplier set happens to be empty.
    status = (_enum(status, sm.SUPPLIER_STATUSES, "status")
              if status else None)
    tier = _enum(tier, sm.QUALITY_TIERS, "tier") if tier else None
    category = (_enum(category, sm.MATERIAL_CATEGORIES, "category")
                if category else None)
    _period_bounds(date_from, date_to)
    query = db.query(sm.Supplier).filter(
        sm.Supplier.deleted_at.is_(None))
    if supplier_id:
        query = query.filter(sm.Supplier.id == supplier_id)
    if status:
        query = query.filter(sm.Supplier.approval_status == status)
    if category:
        query = query.join(
            sm.SupplierMaterial,
            sm.SupplierMaterial.supplier_id == sm.Supplier.id).filter(
                sm.SupplierMaterial.material_category == category)
    if search:
        like = f"%{_escape_like(search.strip())}%"
        query = query.filter(or_(
            sm.Supplier.legal_name.ilike(like, escape="\\"),
            sm.Supplier.supplier_code.ilike(like, escape="\\")))
    suppliers = query.distinct().order_by(
        sm.Supplier.supplier_code).all()
    cards = [compute_scorecard(db, s, date_from=date_from,
                               date_to=date_to, config=config,
                               part_id=part_id, category=category)
             for s in suppliers]
    distribution = {t: sum(1 for c in cards if c["tier"] == t)
                    for t in sm.QUALITY_TIERS}
    if tier:
        cards = [c for c in cards if c["tier"] == tier]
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
    # Repeat window is by IQC decision date (as the scorecard
    # repeat score is), never batch created_at: a lot received
    # long ago but rejected today is a repeat defect today, and
    # counting from receipt would let it escape FULL_8D.
    query = db.query(sm.MaterialBatch).filter(
        sm.MaterialBatch.supplier_id == supplier_id,
        sm.MaterialBatch.part_id == part_id,
        sm.MaterialBatch.iqc_status.in_(REJECTED_LOT_STATUSES))
    if exclude_batch_id:
        query = query.filter(
            sm.MaterialBatch.id != exclude_batch_id)
    batches = query.all()
    decided_map = _decided_at_map(db, [b.id for b in batches])
    return sum(1 for b in batches
               if (_lot_period_date(b, decided_map) or since)
               >= since)


def issue_scar(db, user, payload):
    """Issue a SCAR from a rejected IQC lot (draft-SCAR prompt).
    Returns (record, replayed). Discipline is severity-tiered:
    minor isolated -> QUICK_CAPA; major/critical or repeat
    (>= config threshold rejected lots in the window, counting
    this lot) -> FULL_8D. Asking for QUICK_CAPA on a repeat/major
    defect is denied + audited, never silently downgraded."""
    from . import ncr_models as nm
    from .ncr_service import _assignee_user, _load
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
            # Replay scope (mirrors GRN/IQC/NCR): only the creator
            # re-sending the same lot/IQC gets duplicate success.
            # Another actor or a different lot is an audited 409,
            # never a false success dropping their SCAR. Severity/
            # discipline are not compared: both may be escalated
            # server-side (MINOR/QUICK_CAPA -> MAJOR/FULL_8D).
            batch_ref = (payload.get("batch_id")
                         or payload.get("material_batch_id"))
            if (existing.created_by != user.id
                    or (payload.get("iqc_id") and str(
                        payload["iqc_id"])
                        != str(existing.iqc_inspection_id))
                    or (batch_ref and str(batch_ref)
                        != str(existing.material_batch_id))):
                deny(db, user, "ISSUE_SCAR", "ncr_record",
                     existing.id, "scar_replay_mismatch", 409,
                     "CONFLICT",
                     "client_event_id was already used for a "
                     "different actor or SCAR payload")
            return _load(db, existing.id), True
    iqc = None
    batch = None
    if payload.get("iqc_id") and (payload.get("batch_id")
                                  or payload.get(
                                      "material_batch_id")):
        named = _batch_loaded(
            db, batch_id=payload.get("batch_id")
            or payload.get("material_batch_id"))
        source_iqc = _iqc_loaded(db, payload["iqc_id"])
        if (named is None or source_iqc is None
                or named.id != source_iqc.batch_id):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "batch_id does not match the lot of iqc_id",
                {"fields": {"batch_id": ["iqc mismatch"]}})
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
    # defect_category is derived from the IQC NG check(s), never
    # free-typed past them: a supplied category must match an NG
    # check label (canonical casing stored), so repeat-defect
    # matching and clean-lot defect checks cannot be evaded by
    # naming some other defect. With no NG check (e.g. sample
    # rejects only) an explicit category is required — there is
    # nothing honest to derive.
    supplied_defect = _clean(payload.get("defect_category"),
                             "defect_category", max_length=255)
    if ng_labels:
        match = next((label for label in ng_labels
                      if label.strip().lower()
                      == (supplied_defect or "").lower()), None)
        if supplied_defect and match is None:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "defect_category must match an NG check on the "
                f"source IQC ({', '.join(ng_labels)})",
                {"fields": {"defect_category": [
                    "must match an NG check label"]}})
        defect_category = match or ng_labels[0]
    elif supplied_defect:
        defect_category = supplied_defect
    else:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "defect_category is required: the source IQC has no "
            "NG check to derive it from",
            {"fields": {"defect_category": ["required"]}})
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
    owner = _assignee_user(db, owner_id, "owner_id")
    if "sqm:scar_manage" not in user_permissions(owner):
        raise ApiError(
            422, "VALIDATION_ERROR",
            "SCAR owner must hold sqm:scar_manage",
            {"fields": {"owner_id": ["missing sqm:scar_manage"]}})
    due_at = None
    if payload.get("supplier_response_due_at"):
        _start, due_at = _period_bounds(
            None, payload["supplier_response_due_at"])
        # _period_bounds adds a day for bare dates; a due date is
        # end-of-day, which is exactly that exclusive bound - 1s.
        due_at = due_at - timedelta(seconds=1)
        if due_at <= _now():
            raise ApiError(
                422, "VALIDATION_ERROR",
                "supplier_response_due_at must be in the future",
                {"fields": {"supplier_response_due_at":
                            ["in the past"]}})
        if due_at > _now() + timedelta(days=365):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "supplier_response_due_at cannot be more than "
                "365 days out",
                {"fields": {"supplier_response_due_at":
                            ["max 365 days"]}})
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
    # Overdue filters in SQL before count/pagination.
    return list_records(
        db, status=status, severity=severity,
        supplier_id=supplier_id, q=q, page=page,
        page_size=page_size, ncr_kind="SUPPLIER_SCAR",
        scar_overdue=bool(overdue))


def log_supplier_response(db, user, scar_id, payload):
    """QE/QM logs the supplier's emailed reply (internal-only V1;
    no supplier login). Starts effectiveness monitoring when a
    verified corrective action already exists."""
    record = _scar_or_404(db, scar_id)
    if record.status != "OPEN":
        deny(db, user, "SCAR_RESPONSE", "ncr_record", record.id,
             "scar_closed", 409, "CONFLICT",
             f"{record.ncr_number} is {record.status}")
    if (record.supplier_response_received_at is not None
            or (record.supplier_response_summary or "").strip()):
        # The first logged reply is the timeliness record: a
        # re-log could backdate received_at and flip an overdue
        # SCAR to on-time. Corrections belong in a new SCAR cycle
        # (re-open clears the response).
        deny(db, user, "SCAR_RESPONSE", "ncr_record", record.id,
             "supplier_response_already_logged", 409, "CONFLICT",
             f"{record.ncr_number} already has a logged supplier "
             "response; it cannot be overwritten or backdated")
    summary = _clean(
        (payload or {}).get("supplier_response_summary")
        or (payload or {}).get("summary"),
        "supplier_response_summary", required=True, max_length=8000)
    received_at = _now()
    if (payload or {}).get("received_at"):
        raw_received = payload["received_at"]
        _s, received_at = _period_bounds(None, raw_received)
        received_at = received_at - timedelta(seconds=1)
        # Date-only = that calendar day (today is fine, capped at
        # now); a datetime must not be in the future at all.
        is_date_only = isinstance(raw_received, str) and \
            "T" not in raw_received and " " not in raw_received.strip()
        if is_date_only:
            if received_at.date() > _now().astimezone(IST).date():
                raise ApiError(422, "VALIDATION_ERROR",
                               "received_at cannot be in the future",
                               {"fields": {"received_at": ["future"]}})
            received_at = min(received_at, _now())
        elif received_at > _now():
            raise ApiError(422, "VALIDATION_ERROR",
                           "received_at cannot be in the future",
                           {"fields": {"received_at": ["future"]}})
        # A reply cannot predate the SCAR it answers: backdating
        # would falsify the on-time/overdue record.
        if record.created_at and received_at < _aware(
                record.created_at):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "received_at cannot be before the SCAR was issued",
                {"fields": {"received_at": ["before SCAR issue"]}})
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
    """Monitoring may start only on a verified action from the
    CURRENT cycle: after a re-open the previous cycle's verified
    action does not count (a NEW corrective verified after the
    re-open is required), and no relevant action may still be
    unverified (a new corrective added after a PASS/monitoring
    invalidation blocks restart until it is verified)."""
    from . import ncr_models as nm
    from .ncr_service import _scar_reopen_cutoff
    types = (("CORRECTIVE",) if record.scar_discipline == "FULL_8D"
             else ("CORRECTION", "CONTAINMENT", "CORRECTIVE"))
    actions = (db.query(nm.CapaAction)
               .filter(nm.CapaAction.ncr_id == record.id,
                       nm.CapaAction.action_type.in_(types)).all())
    if any(a.status != "VERIFIED" for a in actions):
        return False
    cutoff = _scar_reopen_cutoff(db, record)
    return any(a.status == "VERIFIED" and a.verified_at
               and (cutoff is None
                    or _aware(a.verified_at) > cutoff)
               for a in actions)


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


# SCAR-overdue outbox bounds (patrol pattern): poison / no-recipient
# rows terminally FAILED after this many attempts instead of being
# retried on every sweep (incl. every lazy list_scars read) forever
# and head-of-line blocking the capped dispatch batch.
SQM_OUTBOX_MAX_ATTEMPTS = 5
SQM_OUTBOX_DISPATCH_BATCH = 200
SQM_OVERDUE_SCAN_CHUNK = 200


def sweep_scar_overdue(db, *, now=None):
    """Enqueue + dispatch overdue-response reminders through the
    DB outbox. Dedupe key = SCAR + due date + role, so repeated
    sweeps/restarts never double-remind. Returns counts.

    Bounded like the patrol outbox: the overdue scan is chunked
    (id/number/due columns only, one bulk dedupe lookup per chunk
    instead of two queries per SCAR), dispatch is batch-capped
    oldest-first, each row dispatches in its own SAVEPOINT (a
    poison row rolls back only itself and never blocks later rows
    or poisons the caller's transaction), and failed/no-recipient
    rows stop retrying at SQM_OUTBOX_MAX_ATTEMPTS.
    """
    from sqlalchemy.exc import IntegrityError
    from . import ncr_models as nm
    now = now or _now()
    overdue_count = 0
    enqueued = 0
    offset = 0
    while True:
        chunk = (db.query(nm.NcrRecord.id, nm.NcrRecord.ncr_number,
                          nm.NcrRecord.supplier_response_due_at)
                 .filter(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
                         nm.NcrRecord.status == "OPEN",
                         nm.NcrRecord.supplier_response_due_at
                         .isnot(None),
                         nm.NcrRecord.supplier_response_due_at < now,
                         nm.NcrRecord.supplier_response_received_at
                         .is_(None))
                 .order_by(nm.NcrRecord.supplier_response_due_at,
                           nm.NcrRecord.id)
                 .offset(offset).limit(SQM_OVERDUE_SCAN_CHUNK).all())
        if not chunk:
            break
        overdue_count += len(chunk)
        offset += len(chunk)
        wanted = {}
        for record_id, ncr_number, due_at in chunk:
            due = _aware(due_at)
            for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
                key = (f"scar-overdue:{record_id}:"
                       f"{due.date().isoformat()}:{role}")
                wanted[key] = (record_id, ncr_number, due, role)
        existing = {key for (key,) in db.query(
            sm.SqmNotificationOutbox.dedupe_key).filter(
                sm.SqmNotificationOutbox.dedupe_key.in_(
                    list(wanted))).all()}
        for key, (record_id, ncr_number, due, role) in wanted.items():
            if key in existing:
                continue
            row = sm.SqmNotificationOutbox(
                dedupe_key=key, ncr_id=record_id,
                kind="SCAR_OVERDUE", target_role=role,
                title=f"{ncr_number} supplier response overdue",
                body=(f"Supplier response for {ncr_number} "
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
        if len(chunk) < SQM_OVERDUE_SCAN_CHUNK:
            break
    dispatched = 0
    pending = (db.query(sm.SqmNotificationOutbox)
               .filter_by(status="PENDING")
               .order_by(sm.SqmNotificationOutbox.created_at,
                         sm.SqmNotificationOutbox.id)
               .limit(SQM_OUTBOX_DISPATCH_BATCH).all())
    for row in pending:
        row_id = row.id
        try:
            with db.begin_nested():
                if (row.attempts or 0) >= SQM_OUTBOX_MAX_ATTEMPTS:
                    row.status = "FAILED"
                    row.last_error = (row.last_error
                                      or "max_attempts_exceeded")[:500]
                    db.flush()
                    continue
                # Re-check at dispatch time: a response logged (or
                # SCAR closed / due date moved) since enqueue means
                # this reminder must NOT go out. Stale rows are
                # FAILED with the reason, never silently SENT.
                record = db.get(nm.NcrRecord, row.ncr_id)
                still_overdue = bool(
                    record is not None and record.is_scar
                    and record.status == "OPEN"
                    and record.supplier_response_due_at is not None
                    and _aware(record.supplier_response_due_at) < now
                    and record.supplier_response_received_at is None
                    and row.dedupe_key == (
                        f"scar-overdue:{record.id}:"
                        f"{_aware(record.supplier_response_due_at).date().isoformat()}"
                        f":{row.target_role}"))
                if not still_overdue:
                    row.status = "FAILED"
                    row.attempts = (row.attempts or 0) + 1
                    row.last_error = ("superseded: SCAR no longer "
                                      "response-overdue at dispatch")
                    db.flush()
                    continue
                # SENT only when at least one active recipient
                # actually gets the notification; an empty role
                # retries up to the attempt cap, then FAILED.
                recipient_ids = [uid for (uid,) in (
                    db.query(models.User.id)
                    .join(models.UserRole,
                          models.UserRole.user_id == models.User.id)
                    .join(models.Role,
                          models.Role.id == models.UserRole.role_id)
                    .filter(models.Role.code == row.target_role,
                            models.User.is_active.is_(True))
                    .order_by(models.User.id).all())]
                if not recipient_ids:
                    row.attempts = (row.attempts or 0) + 1
                    row.last_error = (
                        f"no active recipients for role "
                        f"{row.target_role}")
                    if row.attempts >= SQM_OUTBOX_MAX_ATTEMPTS:
                        row.status = "FAILED"
                    db.flush()
                    continue
                for recipient_id in recipient_ids:
                    notify(db, recipient_id, "SCAR_OVERDUE",
                           row.title, row.body,
                           entity_type="ncr_record",
                           entity_id=row.ncr_id,
                           dedupe_key=f"{row.dedupe_key}:{recipient_id}")
                row.status = "SENT"
                row.attempts = (row.attempts or 0) + 1
                row.sent_at = _now()
                row.last_error = None
                db.flush()
            dispatched += 1
        except Exception as exc:
            # Savepoint rollback undid this row's partial
            # notifications and expired ORM state; re-fetch before
            # recording the failed attempt (capped, then FAILED).
            row = db.get(sm.SqmNotificationOutbox, row_id)
            if row is None or row.status != "PENDING":
                continue
            row.attempts = (row.attempts or 0) + 1
            row.last_error = str(exc)[:500]
            if row.attempts >= SQM_OUTBOX_MAX_ATTEMPTS:
                row.status = "FAILED"
            db.flush()
    db.flush()
    return {"overdue_scars": overdue_count, "enqueued": enqueued,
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
    clean lot for monitoring SCARs only when ALL hold: same
    supplier+part+revision, lot RECEIVED after monitoring
    started (not merely decided after), the defect check itself
    is present and OK, the full sample was inspected with zero
    rejects, and the lot was actually inspected (never
    SKIP_LOT, never the SCAR's own lot).
    REJECTED with the same defect re-opens a closed/monitoring
    SCAR (escalated to FULL_8D, stage reset to D1) and tightens
    the ASL mapping; a repeat on an already open SCAR escalates
    it to FULL_8D + TIGHTENED."""
    from . import ncr_models as nm
    batch = iqc.batch
    if batch is None:
        return
    if iqc.verdict not in ("ACCEPTED", "REJECTED"):
        # ON_HOLD is still an IQC decision: counts moved, so the
        # cached score/tier must not stay stale either.
        if iqc.verdict == "ON_HOLD":
            _refresh_cached_tier(db, batch.supplier_id)
        return
    decided_at = _aware(iqc.decided_at) or _now()
    scars = (db.query(nm.NcrRecord)
             .filter(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
                     nm.NcrRecord.supplier_id == batch.supplier_id,
                     nm.NcrRecord.part_id == batch.part_id)
             .all())
    if iqc.verdict == "ACCEPTED":
        received_at = _aware(
            batch.grn.received_at if batch.grn else batch.created_at)
        sample_met = bool(
            Decimal(str(iqc.sample_qty)) > 0
            and Decimal(str(iqc.inspected_qty))
            >= Decimal(str(iqc.sample_qty))
            and Decimal(str(iqc.rejected_qty)) == 0)
        for record in scars:
            defect = (record.defect_category or "").strip().lower()
            defect_ok = bool(defect) and any(
                r.check_label.strip().lower() == defect
                and r.verdict == "OK" for r in iqc.results)
            if (record.status != "OPEN"
                    or record.effectiveness_started_at is None
                    or record.material_batch_id == batch.id
                    or batch.part_revision_id
                    != record.part_revision_id
                    or iqc.inspection_mode == "SKIP_LOT"
                    or not sample_met or not defect_ok
                    or received_at is None
                    or received_at <= _aware(
                        record.effectiveness_started_at)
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
        _refresh_cached_tier(db, batch.supplier_id)
        return
    # REJECTED: recurring defect?
    ng_labels = {r.check_label.strip().lower()
                 for r in iqc.results if r.verdict == "NG"}
    config = active_scorecard_config(db)
    for record in scars:
        if record.material_batch_id == batch.id:
            continue
        defect = (record.defect_category or "").strip().lower()
        if not defect or defect not in ng_labels:
            continue
        monitoring = (record.status == "OPEN"
                      and record.effectiveness_started_at
                      is not None)
        closed_before = (record.status == "CLOSED"
                         and record.closed_at
                         and _aware(record.closed_at) < decided_at)
        if monitoring or closed_before:
            # Symmetric with the clean-lot rule: a lot RECEIVED
            # before the effectiveness window opened predates
            # the corrective action, so its late NG decision is
            # not a recurrence and must not re-open the SCAR
            # (nor escalate it via the repeat branch below).
            window_start = (record.effectiveness_started_at
                            or record.closed_at)
            received_at = _aware(
                batch.grn.received_at if batch.grn
                else batch.created_at)
            if (window_start and received_at
                    and received_at <= _aware(window_start)):
                continue
        if monitoring or closed_before:
            record.status = "OPEN"
            record.closed_by = None
            record.closed_at = None
            record.closure_note = None
            record.reopened_count += 1
            # Re-open escalates to FULL_8D (severity at least
            # MAJOR) and restarts at D1: the quick cycle failed,
            # so containment/5-Why/corrective/effectiveness are
            # all re-earned, with a NEW corrective verified
            # after this re-open (see _verified_action_exists).
            record.scar_discipline = "FULL_8D"
            if record.severity == "MINOR":
                record.severity = "MAJOR"
            record.current_stage = "D1"
            record.containment_summary = (
                f"Repeat lot {batch.internal_lot_code} "
                "quarantined at IQC; no material released.")
            record.preventive_summary = None
            record.effectiveness_status = "FAIL"
            record.effectiveness_checked_by = None
            record.effectiveness_checked_at = _now()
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
            record.due_date = record.supplier_response_due_at.date()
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
                         "discipline": record.scar_discipline,
                         "severity": record.severity,
                         "current_stage": record.current_stage,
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
            if changed:
                # Escalation restarts at D1 with fresh
                # containment, like a severity escalation.
                from .ncr_service import _invalidate_effectiveness
                record.current_stage = "D1"
                record.containment_summary = (
                    f"Repeat lot {batch.internal_lot_code} "
                    "quarantined at IQC; no material released.")
                record.preventive_summary = None
                _invalidate_effectiveness(record)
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
    # Cached score/tier refresh in the same transaction as the
    # decision (after any SCAR re-open/escalation above), so
    # supplier lists filtering on quality_tier are never stale.
    _refresh_cached_tier(db, batch.supplier_id)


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


# Filters each report actually applies. A supplied filter that a
# report cannot apply is a 422, never silently ignored (a screen
# that looks filtered but is not is worse than an error).
REPORT_FILTERS = {
    "S1": ("supplier_id", "part_id", "category", "tier", "status",
           "date_from", "date_to"),
    "S2": ("supplier_id", "part_id", "category", "date_from",
           "date_to", "months"),
    "S3": ("supplier_id", "part_id", "category", "date_from",
           "date_to"),
    "S4": ("supplier_id", "part_id", "category", "severity",
           "status", "date_from", "date_to"),
}


def report_data(db, code, *, supplier_id=None, part_id=None,
                category=None, tier=None, severity=None,
                status=None, date_from=None, date_to=None,
                months=12):
    """One report payload for JSON/CSV/PDF — same rows everywhere,
    so exports can never disagree with the screen. Read-only:
    S4 never sweeps the overdue outbox (POST /scars/overdue-sweep
    owns that side effect)."""
    from . import containment_models as cm
    from . import ncr_models as nm
    code = str(code or "").strip().upper()
    if code not in REPORT_FILTERS:
        raise ApiError(404, "NOT_FOUND",
                       "Report must be S1, S2, S3 or S4")
    supplied = {"supplier_id": supplier_id, "part_id": part_id,
                "category": category, "tier": tier,
                "severity": severity, "status": status,
                "date_from": date_from, "date_to": date_to}
    for field, value in supplied.items():
        if value not in (None, "") \
                and field not in REPORT_FILTERS[code]:
            raise ApiError(
                422, "VALIDATION_ERROR",
                f"{field} filter is not supported for report "
                f"{code} (supported: "
                f"{', '.join(REPORT_FILTERS[code])})",
                {"fields": {field: ["not supported for "
                                    f"{code}"]}})
    if isinstance(months, bool) or not isinstance(months, int) \
            or not 1 <= months <= 36:
        raise ApiError(422, "VALIDATION_ERROR",
                       "months must be a whole number 1-36",
                       {"fields": {"months": ["out of range"]}})
    if code != "S2" and months != 12:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"months filter is not supported for "
                       f"report {code}",
                       {"fields": {"months": ["not supported for "
                                              f"{code}"]}})
    category = (_enum(category, sm.MATERIAL_CATEGORIES, "category")
                if category else None)
    tier = _enum(tier, sm.QUALITY_TIERS, "tier") if tier else None
    severity = (_enum(severity, nm.SEVERITIES, "severity")
                if severity else None)
    config = active_scorecard_config(db)
    start, end = _period_bounds(date_from, date_to)
    title = next(r["name"] for r in REPORT_CATALOG
                 if r["code"] == code)
    base = {"code": code, "title": title,
            "generated_at": _iso(_now()),
            "config_version": config.version_no,
            "config_is_demo": bool(config.is_demo),
            "disclaimer": _config_disclaimer(config),
            "filters": {k: (str(v) if v not in (None, "")
                            else None)
                        for k, v in supplied.items()}}
    if code == "S1":
        # status = supplier approval status; supplier_id is a
        # supplier filter, so tier_distribution (counted before
        # the tier filter) already reflects it.
        result = list_scorecards(
            db, status=status, tier=tier, category=category,
            date_from=date_from, date_to=date_to,
            supplier_id=supplier_id, part_id=part_id)
        rows = result["data"]
        columns = ["supplier_code", "supplier_name",
                   "approval_status", "decided_lots",
                   "accepted_lots", "rejected_lots", "rtv_lots",
                   "expired_lots",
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
        # Monthly trend by IQC decided_at month (the decision
        # month), never batch/GRN created_at. Expired-at-period-
        # end lots are excluded, consistent with the scorecard.
        end = end or _now()
        start = start or (end - timedelta(days=31 * months))
        as_of = end - timedelta(microseconds=1)
        query = (db.query(sm.IqcInspection, sm.MaterialBatch)
                 .join(sm.MaterialBatch,
                       sm.MaterialBatch.id
                       == sm.IqcInspection.batch_id)
                 .filter(sm.IqcInspection.verdict.in_(
                             ("ACCEPTED", "REJECTED")),
                         sm.IqcInspection.decided_at >= start,
                         sm.IqcInspection.decided_at < end,
                         sm.MaterialBatch.iqc_status.in_(
                             DECIDED_LOT_STATUSES)))
        if supplier_id:
            query = query.filter(
                sm.MaterialBatch.supplier_id == supplier_id)
        if part_id:
            query = query.filter(sm.MaterialBatch.part_id == part_id)
        if category:
            query = query.filter(
                sm.MaterialBatch.material_category == category)
        buckets = {}
        for iqc, batch in query.all():
            if _effective_lot_status(batch, as_of) \
                    not in DECIDED_LOT_STATUSES:
                continue
            key = (_month_key(iqc.decided_at),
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
                            "points": len(rows),
                            "decided_lots": sum(
                                r["decided_lots"] for r in rows),
                            "rejected_lots": sum(
                                r["rejected_lots"]
                                for r in rows)}}
    if code == "S3":
        # Decided IQCs only: REJECTED verdicts. ON_HOLD is not a
        # decision and never enters the pareto. Labels group
        # case/whitespace-insensitively ("Width", " width ",
        # "WIDTH" are one defect); the display label is the most
        # frequent original variant.
        query = (db.query(sm.IqcResult.check_label)
                 .join(sm.IqcInspection,
                       sm.IqcInspection.id
                       == sm.IqcResult.iqc_id)
                 .join(sm.MaterialBatch,
                       sm.MaterialBatch.id
                       == sm.IqcInspection.batch_id)
                 .filter(sm.IqcResult.verdict == "NG",
                         sm.IqcInspection.verdict == "REJECTED"))
        if supplier_id:
            query = query.filter(
                sm.IqcInspection.supplier_id == supplier_id)
        if start:
            query = query.filter(
                sm.IqcInspection.decided_at >= start)
        if end:
            query = query.filter(sm.IqcInspection.decided_at < end)
        if part_id:
            query = query.filter(sm.MaterialBatch.part_id == part_id)
        if category:
            query = query.filter(
                sm.MaterialBatch.material_category == category)
        groups = {}
        for (label,) in query.all():
            display = " ".join(str(label or "").split()) \
                or "(unnamed)"
            group = groups.setdefault(display.casefold(),
                                      {"count": 0, "variants": {}})
            group["count"] += 1
            group["variants"][display] = \
                group["variants"].get(display, 0) + 1
        total = sum(g["count"] for g in groups.values())
        ordered = sorted(
            groups.values(),
            key=lambda g: (-g["count"],
                           sorted(g["variants"])[0].casefold()))
        rows = []
        cumulative = 0
        for group in ordered:
            count = group["count"]
            cumulative += count
            display = sorted(
                group["variants"].items(),
                key=lambda kv: (-kv[1], kv[0].casefold()))[0][0]
            rows.append({
                "defect": display, "ng_count": count,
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
    # S4: SCAR aging + hold lots. GET is read-only — no overdue
    # sweep here; reminders are the POST sweep's job.
    # status names either a SCAR status (OPEN/CLOSED/CANCELLED)
    # or a quarantine status (HOLD/...); anything else is 422.
    wanted = status.strip().upper() if status else None
    scar_status = wanted if wanted in nm.NCR_STATUSES else (
        None if wanted else "OPEN")
    hold_status = wanted if wanted in cm.QUARANTINE_STATUSES else (
        None if wanted else "HOLD")
    if wanted and scar_status is None and hold_status is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "status must be a SCAR status "
                       f"({', '.join(nm.NCR_STATUSES)}) or a hold "
                       f"status ({', '.join(cm.QUARANTINE_STATUSES)})",
                       {"fields": {"status": ["invalid value"]}})
    now = _now()
    scar_q = db.query(nm.NcrRecord).options(
        joinedload(nm.NcrRecord.supplier),
        joinedload(nm.NcrRecord.material_batch)).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.status == scar_status) \
        if scar_status else db.query(nm.NcrRecord).filter(
            nm.NcrRecord.id.is_(None))
    if supplier_id:
        scar_q = scar_q.filter(
            nm.NcrRecord.supplier_id == supplier_id)
    if severity:
        scar_q = scar_q.filter(nm.NcrRecord.severity == severity)
    if part_id:
        scar_q = scar_q.filter(nm.NcrRecord.part_id == part_id)
    if category:
        # Inner join: a SCAR with no lot (or a lot of another
        # category) is excluded, exactly as the old per-row
        # material_batch check did — but in SQL, not N+1.
        scar_q = scar_q.join(
            sm.MaterialBatch,
            sm.MaterialBatch.id == nm.NcrRecord.material_batch_id
        ).filter(sm.MaterialBatch.material_category == category)
    if start:
        scar_q = scar_q.filter(nm.NcrRecord.created_at >= start)
    if end:
        scar_q = scar_q.filter(nm.NcrRecord.created_at < end)
    # Hold lots have no severity: a severity filter means SCARs
    # only. A status filter applies to holds only when it names
    # a quarantine status (OPEN/CLOSED/CANCELLED = SCARs only).
    # Batch + supplier columns are joined in the same query;
    # the old code db.get(MaterialBatch) per hold (N+1) and
    # filtered supplier/part/category in Python.
    hold_q = None
    if not severity and hold_status:
        hold_q = (db.query(
            cm.QuarantineRecord,
            sm.MaterialBatch.internal_lot_code,
            sm.Supplier.supplier_code,
            sm.Supplier.legal_name)
            .outerjoin(sm.MaterialBatch,
                       sm.MaterialBatch.id
                       == cm.QuarantineRecord.material_batch_id)
            .outerjoin(sm.Supplier,
                       sm.Supplier.id
                       == sm.MaterialBatch.supplier_id)
            .filter(cm.QuarantineRecord.status == hold_status,
                    cm.QuarantineRecord.material_batch_id.isnot(None)))
        if supplier_id:
            hold_q = hold_q.filter(
                sm.MaterialBatch.supplier_id == supplier_id)
        if part_id:
            hold_q = hold_q.filter(
                sm.MaterialBatch.part_id == part_id)
        if category:
            hold_q = hold_q.filter(
                sm.MaterialBatch.material_category == category)
        if start:
            hold_q = hold_q.filter(
                cm.QuarantineRecord.created_at >= start)
        if end:
            hold_q = hold_q.filter(
                cm.QuarantineRecord.created_at < end)
    # Same row cap as the FPA reports (REPORT_MAX_ROWS): COUNT
    # pre-check rejects with 422 before loading rows, never a
    # silent truncation of the JSON/CSV/PDF export. <= 0
    # disables the cap, matching routers_platform.
    max_rows = settings.report_max_rows
    if max_rows > 0:
        matching = scar_q.enable_eagerloads(False).count() + (
            hold_q.count() if hold_q is not None else 0)
        if matching > max_rows:
            raise ApiError(
                422, "REPORT_ROW_LIMIT_EXCEEDED",
                f"Report matches {matching} SCAR/hold rows, more "
                f"than the {max_rows} limit; narrow the "
                "filters/date range",
                {"limit_rows": max_rows, "matching_rows": matching,
                 "fields": {"parameters": ["too many matching rows"]}})
    # Fetch one past the cap as a race backstop so overflow is
    # still reported instead of silently truncating at the cap.
    scar_fetch = scar_q.order_by(
        nm.NcrRecord.supplier_response_due_at,
        nm.NcrRecord.ncr_number)
    if max_rows > 0:
        scar_fetch = scar_fetch.limit(max_rows + 1)
    scar_records = scar_fetch.all()
    hold_rows = []
    if hold_q is not None:
        hold_fetch = hold_q.order_by(
            cm.QuarantineRecord.created_at,
            cm.QuarantineRecord.hold_tag_no)
        if max_rows > 0:
            hold_fetch = hold_fetch.limit(
                max_rows + 1 - len(scar_records))
        hold_rows = hold_fetch.all()
    if max_rows > 0 and len(scar_records) + len(hold_rows) > max_rows:
        raise ApiError(
            422, "REPORT_ROW_LIMIT_EXCEEDED",
            f"Report matches more than {max_rows} SCAR/hold rows; "
            "narrow the filters/date range",
            {"limit_rows": max_rows,
             "fields": {"parameters": ["too many matching rows"]}})
    rows = []
    for record in scar_records:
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
    for hold, lot_code, supplier_code, supplier_name in hold_rows:
        rows.append({
            "kind": "HOLD_LOT", "reference": hold.hold_tag_no,
            "supplier_code": supplier_code,
            "supplier_name": supplier_name,
            "severity": None, "discipline": None,
            "status": hold.status,
            "age_days": _round(
                (now - _aware(hold.created_at)).total_seconds()
                / 86400, 1),
            "response_due_at": None, "response_overdue": False,
            "clean_lots": None,
            "lot": lot_code,
            "qty_held": float(hold.qty_remaining),
            "unit": hold.qty_unit})
    stuck_q = db.query(sm.MaterialBatch).filter(
        sm.MaterialBatch.iqc_status.in_(("PENDING_IQC", "ON_HOLD")),
        sm.MaterialBatch.created_at < now - timedelta(hours=48))
    if supplier_id:
        stuck_q = stuck_q.filter(
            sm.MaterialBatch.supplier_id == supplier_id)
    if part_id:
        stuck_q = stuck_q.filter(sm.MaterialBatch.part_id == part_id)
    if category:
        stuck_q = stuck_q.filter(
            sm.MaterialBatch.material_category == category)
    if start:
        stuck_q = stuck_q.filter(sm.MaterialBatch.created_at >= start)
    if end:
        stuck_q = stuck_q.filter(sm.MaterialBatch.created_at < end)
    stuck = stuck_q.count()
    columns = ["kind", "reference", "supplier_code",
               "supplier_name", "severity", "discipline",
               "status", "age_days", "response_due_at",
               "response_overdue", "clean_lots", "lot",
               "qty_held", "unit"]
    return {**base, "columns": columns, "rows": rows,
            "summary": {
                "open_scars": sum(1 for r in rows
                                  if r["kind"] == "SCAR"
                                  and r["status"] == "OPEN"),
                "scars": sum(1 for r in rows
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
    # Strip DEL/BOM too (bulk_import._safe_cell twin): "\x7f=cmd" /
    # "\ufeff=cmd" must not smuggle a formula past the check.
    text = "".join(ch for ch in str(value)
                   if (ch in "\t\n\r" or ord(ch) >= 0x20)
                   and ord(ch) != 0x7f and ch != "\ufeff")
    if text[:1] in ("\t", "\r") or \
            text.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|", "%"):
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


# Helvetica is a WinAnsi (cp1252) font: map common symbols to
# readable ASCII, replace anything else unencodable with "?" and
# say so in the PDF instead of silently dropping/mangling text.
_PDF_SYMBOL_MAP = {
    "\u20b9": "Rs. ", "\u2713": "OK", "\u2717": "NG",
    "\u2718": "NG", "\u2192": "->", "\u2265": ">=",
    "\u2264": "<=", "\u2260": "!=", "\u00d7": "x",
}


def _pdf_safe_text(value):
    """(text, replaced?) — text guaranteed cp1252-encodable."""
    text = "" if value is None else str(value)
    replaced = False
    out = []
    for ch in text:
        if ch in _PDF_SYMBOL_MAP:
            out.append(_PDF_SYMBOL_MAP[ch])
            replaced = True
            continue
        try:
            ch.encode("cp1252")
            out.append(ch)
        except UnicodeEncodeError:
            out.append("?")
            replaced = True
    return "".join(out), replaced


def build_table_pdf(title, columns, rows, *, disclaimer=None,
                    subtitle=None) -> bytes:
    """Generic SQM report / SCAR / supplier PDF (reportlab).

    No silent truncation: cell text wraps by measured width
    (long unbroken tokens are hard-wrapped), column widths are
    weighted by content, rows split across pages line by line,
    and non-WinAnsi characters fall back to "?" / ASCII symbols
    with an explicit note (exact text stays in CSV/JSON)."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
    columns = [str(c) for c in columns] or ["value"]
    page = landscape(A4) if len(columns) > 6 else A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=page)
    width, height = page
    margin = 14 * mm
    usable = width - 2 * margin
    generated = _now().strftime("%Y-%m-%d %H:%M UTC")
    font_size = 7.5 if len(columns) > 6 else 8.5
    leading = font_size + 2.5
    unicode_fallback = False

    def safe(value):
        nonlocal unicode_fallback
        text, replaced = _pdf_safe_text(value)
        unicode_fallback = unicode_fallback or replaced
        return text

    # Normalize rows to lists of safe strings first so column
    # weighting and the unicode note know the full content.
    norm_rows = []
    for row in rows:
        values = [row.get(col) if isinstance(row, dict)
                  else row[i] if i < len(row) else None
                  for i, col in enumerate(columns)]
        norm_rows.append([safe(v) for v in values])
    headers = [safe(col.replace("_", " ")) for col in columns]
    title = safe(title)
    subtitle = safe(subtitle) if subtitle else None
    disclaimer = safe(disclaimer) if disclaimer else None

    # Column widths: weight by longest content (capped), with a
    # floor so narrow code/date columns stay readable and a cap
    # so one prose column cannot starve the rest. Two-column
    # field/value sheets naturally give value most of the page.
    weights = []
    for i, header in enumerate(headers):
        longest = max([len(header)] + [len(r[i])
                                       for r in norm_rows])
        weights.append(min(48, max(8, longest)))
    total_weight = sum(weights)
    col_widths = [usable * w / total_weight for w in weights]
    min_w = 16 * mm if len(columns) <= 8 else 12 * mm
    for _ in range(len(columns)):
        narrow = [i for i, w in enumerate(col_widths) if w < min_w]
        if not narrow:
            break
        deficit = sum(min_w - col_widths[i] for i in narrow)
        wide = [i for i, w in enumerate(col_widths) if w > min_w]
        spare = sum(col_widths[i] - min_w for i in wide)
        if not wide or spare <= 0:
            break
        for i in narrow:
            col_widths[i] = min_w
        for i in wide:
            col_widths[i] -= deficit * (col_widths[i] - min_w) / spare

    def wrap(text, col_w, bold=False):
        """Word-wrap to measured width; hard-wrap long tokens."""
        font = "Helvetica-Bold" if bold else "Helvetica"
        avail = max(10, col_w - 4)
        lines = []
        for paragraph in str(text).split("\n"):
            words = paragraph.split(" ")
            line = ""
            for word in words:
                while stringWidth(word, font, font_size) > avail:
                    cut = max(1, int(len(word) * avail / max(
                        1, stringWidth(word, font, font_size))))
                    while cut > 1 and stringWidth(
                            word[:cut], font, font_size) > avail:
                        cut -= 1
                    if line:
                        lines.append(line)
                        line = ""
                    lines.append(word[:cut])
                    word = word[cut:]
                candidate = f"{line} {word}".strip()
                if line and stringWidth(
                        candidate, font, font_size) > avail:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            lines.append(line)
        return lines or [""]

    def wrap_full(text, size, bold=False):
        font = "Helvetica-Bold" if bold else "Helvetica"
        lines = []
        for paragraph in str(text).split("\n"):
            line = ""
            for word in paragraph.split(" "):
                while stringWidth(word, font, size) > usable:
                    cut = max(1, int(len(word) * usable / max(
                        1, stringWidth(word, font, size))))
                    while cut > 1 and stringWidth(
                            word[:cut], font, size) > usable:
                        cut -= 1
                    if line:
                        lines.append(line)
                        line = ""
                    lines.append(word[:cut])
                    word = word[cut:]
                candidate = f"{line} {word}".strip()
                if line and stringWidth(
                        candidate, font, size) > usable:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            lines.append(line)
        return lines

    page_no = 0

    def header(continued=False):
        nonlocal page_no
        page_no += 1
        y = height - 16 * mm
        c.setFont("Helvetica-Bold", 14)
        c.drawString(margin, y, "Digital FPA Inspection System")
        y -= 7 * mm
        c.setFont("Helvetica-Bold", 12)
        for line in wrap_full(
                title + (" (continued)" if continued else ""), 12,
                bold=True):
            c.drawString(margin, y, line)
            y -= 6 * mm
        c.setFont("Helvetica", 9)
        c.drawString(margin, y, f"Generated: {generated}")
        y -= 5 * mm
        if subtitle:
            for line in wrap_full(subtitle, 9):
                c.drawString(margin, y, line)
                y -= 5 * mm
        if disclaimer:
            c.setFont("Helvetica-Oblique", 7.5)
            for line in wrap_full(disclaimer, 7.5):
                c.drawString(margin, y, line)
                y -= 4 * mm
            c.setFont("Helvetica", 9)
        if unicode_fallback:
            c.setFont("Helvetica-Oblique", 7.5)
            note = ("Note: some characters are not available in "
                    "the PDF font and were replaced (e.g. ? / "
                    "Rs. / OK / NG); CSV/JSON carry the exact "
                    "text.")
            for line in wrap_full(note, 7.5):
                c.drawString(margin, y, line)
                y -= 4 * mm
            c.setFont("Helvetica", 9)
        c.setFont("Helvetica", 7.5)
        c.drawRightString(width - margin, 10 * mm,
                          f"Page {page_no}")
        return y - 3 * mm

    def draw_cells(cell_lines, y, bold=False):
        """Draw one visual line-slice of a row; returns new y."""
        c.setFont("Helvetica-Bold" if bold else "Helvetica",
                  font_size)
        x = margin
        for i, lines in enumerate(cell_lines):
            if lines:
                c.drawString(x + 2, y, lines[0])
            x += col_widths[i]
        # Light row rule under the slice.
        c.setStrokeGray(0.85)
        c.line(margin, y - 2, width - margin, y - 2)
        return y - leading

    def draw_row(values, y, bold=False):
        cell_lines = [wrap(v, col_widths[i], bold=bold)
                      for i, v in enumerate(values)]
        while any(cell_lines):
            if y < 16 * mm:
                c.showPage()
                y = header(continued=True)
                if not bold:
                    y = draw_row(headers, y, bold=True)
            y = draw_cells(cell_lines, y, bold=bold)
            cell_lines = [lines[1:] for lines in cell_lines]
        return y - 1.5 * mm

    y = header()
    y = draw_row(headers, y, bold=True)
    if not norm_rows:
        c.setFont("Helvetica", 10)
        c.drawString(margin, y, "No Data - no rows for the "
                                "selected filters.")
    for values in norm_rows:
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


TRACEABILITY_LIMIT = 50


def traceability(db, batch_no, include_scars=True):
    """Recall / genealogy tree: Supplier -> GRN -> Batch -> IQC ->
    quarantine/SCAR -> machines -> FPA. Matches supplier batch
    no, internal lot code, or GRN number (exact, case-insensitive;
    falls back to a contains search for recall impact). The
    contains search escapes LIKE wildcards (%/_ in a lot number
    match literally) and the 50-tree cap is explicit: total +
    truncated flag, never a silent partial recall."""
    from . import containment_models as cm
    from . import ncr_models as nm
    needle = _clean(batch_no, "batch_no", required=True,
                    max_length=128)

    def loaded(query):
        return query.options(
            joinedload(sm.MaterialBatch.supplier),
            joinedload(sm.MaterialBatch.grn),
            joinedload(sm.MaterialBatch.part),
            joinedload(sm.MaterialBatch.part_revision))

    exact_q = db.query(sm.MaterialBatch).filter(or_(
        func.lower(sm.MaterialBatch.supplier_batch_no)
        == needle.lower(),
        func.lower(sm.MaterialBatch.internal_lot_code)
        == needle.lower()))
    total = exact_q.count()
    if total:
        batches = (loaded(exact_q)
                   .order_by(sm.MaterialBatch.created_at,
                             sm.MaterialBatch.internal_lot_code)
                   .limit(TRACEABILITY_LIMIT).all())
    else:
        like = f"%{_escape_like(needle)}%"
        fallback_q = (db.query(sm.MaterialBatch)
                      .join(sm.GrnReceipt,
                            sm.GrnReceipt.id
                            == sm.MaterialBatch.grn_id)
                      .filter(or_(
                          func.lower(sm.GrnReceipt.grn_number)
                          == needle.lower(),
                          sm.MaterialBatch.supplier_batch_no.ilike(
                              like, escape="\\"),
                          sm.MaterialBatch.internal_lot_code.ilike(
                              like, escape="\\"))))
        total = fallback_q.count()
        batches = (loaded(fallback_q)
                   .order_by(sm.MaterialBatch.created_at,
                             sm.MaterialBatch.internal_lot_code)
                   .limit(TRACEABILITY_LIMIT).all())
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
        # Holds link to a lot three ways: material_batch_id
        # (IQC/inspection-derived), lot codes on a manual hold
        # (batch_lot/material_lot/supplier_lot for this part, the
        # same matching the batch-release gate uses), or via an
        # FPA inspection that consumed this lot. Matching only
        # material_batch_id undercounted recall impact (open
        # holds invisible) for manual/inspection holds.
        codes = {str(c).strip().lower() for c in (
            batch.internal_lot_code, batch.supplier_batch_no) if c}
        insp_ids = [row[0] for row in db.query(models.Inspection.id)
                    .filter_by(material_batch_id=batch.id).all()]
        hold_link = (cm.QuarantineRecord.material_batch_id
                     == batch.id)
        if codes:
            hold_link = hold_link | (
                (cm.QuarantineRecord.part_id == batch.part_id)
                & or_(func.lower(cm.QuarantineRecord.batch_lot)
                      .in_(codes),
                      func.lower(cm.QuarantineRecord.material_lot)
                      .in_(codes),
                      func.lower(cm.QuarantineRecord.supplier_lot)
                      .in_(codes)))
        if insp_ids:
            hold_link = hold_link | (
                cm.QuarantineRecord.inspection_id.in_(insp_ids))
        holds = list({h.id: h for h in (db.query(cm.QuarantineRecord)
                 .filter(hold_link)
                 .order_by(cm.QuarantineRecord.created_at).all())
                 }.values())
        scars = (db.query(nm.NcrRecord)
                 .filter(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
                         nm.NcrRecord.material_batch_id == batch.id)
                 .order_by(nm.NcrRecord.created_at).all()) \
            if include_scars else []
        # Inspections link by material_batch_id OR by lot code
        # (batch_lot naming this lot, same part) — code-linked
        # consumption is recall impact too. Deduped by id.
        insp_query = (db.query(models.Inspection)
                       .options(
                           joinedload(models.Inspection.machine),
                           joinedload(models.Inspection.area),
                           joinedload(models.Inspection
                                      .part_revision),
                           joinedload(models.Inspection.inspector)))
        insp_rows = insp_query.filter_by(
            material_batch_id=batch.id).all()
        if codes:
            insp_rows += (insp_query
                          .join(models.PartRevision,
                                models.PartRevision.id
                                == models.Inspection.part_revision_id)
                          .filter(models.PartRevision.part_id
                                  == batch.part_id,
                                  func.lower(func.trim(
                                      models.Inspection.batch_lot))
                                  .in_(codes)).all())
        inspections = sorted(
            {i.id: i for i in insp_rows}.values(),
            key=lambda i: (i.created_at is None, i.created_at))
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
                "open_holds": sum(
                    1 for h in holds
                    if h.status in cm.OPEN_QUARANTINE_STATUSES),
                "open_scars": (sum(1 for s in scars
                                   if s.status == "OPEN")
                               if include_scars else None),
                "qty_received": float(batch.qty_received),
                "qty_quarantined": float(batch.qty_quarantined),
                "qty_available": float(batch.qty_available),
                "qty_consumed": float(batch.qty_consumed),
                "unit": batch.unit},
        })
    return {"query": needle, "matches": len(trees),
            "total": total, "limit": TRACEABILITY_LIMIT,
            "truncated": total > len(trees),
            "trees": trees,
            "impact": {
                "lots": len(trees), "total_lots": total,
                "truncated": total > len(trees),
                "machines_affected": len({
                    m["id"] for t in trees
                    for m in t["machines"]}),
                "fpa_inspections": sum(
                    t["impact"]["fpa_inspections"] for t in trees),
                "open_holds": sum(t["impact"]["open_holds"]
                                  for t in trees),
                "open_scars": (sum(t["impact"]["open_scars"]
                               for t in trees)
                           if include_scars else None)}}


def incoming_dashboard(db):
    """Dashboard Incoming Quality tile: counts only, real data,
    no vendor names (TV already carries its two PII-free counts).
    Lot counts use the same expiry-effective status as the
    scorecard/S2, so an expired accepted lot never boosts the
    dashboard acceptance rate."""
    from . import ncr_models as nm
    counts = iqc_tv_counts(db)
    now = _now()
    # SQL aggregates only: loading all 10k batches to count 5
    # effective statuses cost ~729ms (load test). This mirrors
    # _effective_lot_status exactly: PENDING/ON_HOLD/ACCEPTED/
    # RELEASED past expiry_date (IST date) count EXPIRED;
    # CONSUMED/REJECTED/RETURNED keep their decided status.
    batch = sm.MaterialBatch
    ist_today = _aware(now).astimezone(IST).date()
    expired_by_date = (
        batch.iqc_status.in_(
            ("PENDING_IQC", "ON_HOLD", "ACCEPTED", "RELEASED"))
        & batch.expiry_date.isnot(None)
        & (batch.expiry_date < ist_today))

    def _count(condition):
        return func.coalesce(
            func.sum(case((condition, 1), else_=0)), 0)

    pending, on_hold, expired, decided, accepted = db.query(
        _count((batch.iqc_status == "PENDING_IQC")
               & ~expired_by_date),
        _count((batch.iqc_status == "ON_HOLD") & ~expired_by_date),
        _count((batch.iqc_status == "EXPIRED") | expired_by_date),
        _count(batch.iqc_status.in_(DECIDED_LOT_STATUSES)
               & ~expired_by_date),
        _count(batch.iqc_status.in_(ACCEPTED_LOT_STATUSES)
               & ~expired_by_date)).one()
    pending, on_hold, expired, decided, accepted = (
        int(pending), int(on_hold), int(expired), int(decided),
        int(accepted))
    open_scars = int(db.query(func.count(nm.NcrRecord.id)).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.status == "OPEN").scalar() or 0)
    overdue = int(db.query(func.count(nm.NcrRecord.id)).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
        nm.NcrRecord.status == "OPEN",
        nm.NcrRecord.supplier_response_due_at.isnot(None),
        nm.NcrRecord.supplier_response_due_at < now,
        nm.NcrRecord.supplier_response_received_at.is_(None),
    ).scalar() or 0)
    return {**counts, "iqc_pending_count": pending,
            "iqc_on_hold_count": on_hold,
            "expired_lots": expired,
            "open_scars": open_scars, "overdue_scars": overdue,
            "decided_lots": decided,
            "acceptance_rate": _round(
                accepted / decided * 100 if decided else None)}
