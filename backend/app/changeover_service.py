"""Changeover Clearance service (Phase 4) — anti-mix poka-yoke.

Barcode identity resolution (no barcode master table exists, so the
guard resolves identity from evidence the system already holds):
1. Encoded label ``PART_NUMBER|REVISION_CODE`` (also ``/`` or ``:``
   separators) — the bin-card label format the wizard asks for.
2. A barcode already registered on an inspection
   (inspection_barcodes.normalized_value) resolves to that
   inspection's part + revision.
3. A bare part number resolves to that part with revision unproven.

Rejections (each audited as CHANGEOVER_BARCODE_REJECTED and committed
BEFORE the 422):
- PART_MIXING_RISK — barcode is the from-part (or any part other
  than the to-part): wrong-part mixing risk, line stays blocked.
- BARCODE_UNREGISTERED — barcode resolves to no known part/revision.
- BARCODE_REVISION_MISMATCH — right part, wrong (or unproven)
  revision vs to_part_rev.
- BARCODE_DUPLICATE — barcode already consumed by another clearance
  (a cleared/verified label cannot clear a second line).

Clear gates (409 CHANGEOVER_NOT_CLEARABLE with the missing list,
audited CHANGEOVER_DENIED first): all 5 mandatory checks,
barcode_match_ok, >=2 proof photos including EMPTY_LINE + NEW_LABEL,
four-eyes requested_by != clearer. Clearing raises/links an
FpaRequirement (via a ProductionChangeEvent) — clearance alone never
approves the first piece.
"""
import hashlib
import os
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session, joinedload

from . import changeover_models as cm
from . import fpa_trigger_models as tm
from . import models
from .config import get_settings
from .deps import ApiError
from .gauge_service import today_ist
from .intelligence.common import aware
from .schemas import utc_iso
from .services import audit, normalize_barcode, notify_role
from .upload_validation import InvalidImageError, sanitize_image_bytes

settings = get_settings()
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def deny(db: Session, user, action: str, record_id, reason: str,
         status: int, code: str, message: str, details=None):
    """Audit-log a denied changeover attempt, commit, then raise."""
    audit(db, user, "CHANGEOVER_DENIED", "changeover_clearance",
          record_id, after={"action": action, "reason": reason})
    db.commit()
    raise ApiError(status, code, message, details or {})


def _load(db: Session, record_id) -> cm.ChangeoverClearance:
    record = (db.query(cm.ChangeoverClearance)
              .options(joinedload(cm.ChangeoverClearance.machine),
                       joinedload(cm.ChangeoverClearance.area),
                       joinedload(cm.ChangeoverClearance.from_part),
                       joinedload(cm.ChangeoverClearance.from_part_rev),
                       joinedload(cm.ChangeoverClearance.to_part),
                       joinedload(cm.ChangeoverClearance.to_part_rev),
                       joinedload(cm.ChangeoverClearance.photos))
              .filter(cm.ChangeoverClearance.id == record_id).first())
    if record is None:
        raise ApiError(404, "NOT_FOUND", "Changeover not found")
    return record


def get_record(db: Session, record_id) -> cm.ChangeoverClearance:
    return _load(db, record_id)


def clear_blockers(record: cm.ChangeoverClearance) -> list[str]:
    blockers = [f"check:{c}" for c in record.missing_checks()]
    if not record.barcode_match_ok:
        blockers.append("barcode_match_ok")
    kinds = [p.photo_kind for p in record.photos]
    if len(kinds) < 2:
        blockers.append("photos:min_2")
    for required in ("EMPTY_LINE", "NEW_LABEL"):
        if required not in kinds:
            blockers.append(f"photo:{required}")
    return blockers


def record_out(record: cm.ChangeoverClearance,
               detail: bool = False) -> dict:
    out = {
        "id": str(record.id),
        "clearance_number": record.clearance_number,
        "machine_id": str(record.machine_id),
        "machine_code": record.machine.code if record.machine else None,
        "machine_name": record.machine.name if record.machine else None,
        "area_id": str(record.area_id),
        "area_code": record.area.code if record.area else None,
        "from_part_id": (str(record.from_part_id)
                         if record.from_part_id else None),
        "from_part_number": (record.from_part.part_number
                             if record.from_part else None),
        "from_revision_code": (record.from_part_rev.revision_code
                               if record.from_part_rev else None),
        "to_part_id": str(record.to_part_id),
        "to_part_number": (record.to_part.part_number
                           if record.to_part else None),
        "to_part_rev_id": str(record.to_part_rev_id),
        "to_revision_code": (record.to_part_rev.revision_code
                             if record.to_part_rev else None),
        "change_event_id": (str(record.change_event_id)
                            if record.change_event_id else None),
        "fpa_requirement_id": (str(record.fpa_requirement_id)
                               if record.fpa_requirement_id else None),
        "linked_fpa_id": (str(record.linked_fpa_id)
                          if record.linked_fpa_id else None),
        "status": record.status, "is_open": record.is_open,
        "checks": {c: bool(getattr(record, c))
                   for c in cm.MANDATORY_CHECKS},
        "check_labels": cm.CHECK_LABELS,
        "missing_checks": record.missing_checks(),
        "checks_remarks": record.checks_remarks,
        "scanned_new_barcode": record.scanned_new_barcode,
        "barcode_match_ok": bool(record.barcode_match_ok),
        "requested_by": str(record.requested_by),
        "verified_by": (str(record.verified_by)
                        if record.verified_by else None),
        "verified_at": utc_iso(aware(record.verified_at)),
        "block_reason": record.block_reason,
        "clear_blockers": (clear_blockers(record)
                           if record.is_open else []),
        "can_clear": bool(record.is_open
                          and not clear_blockers(record)),
        "photos": [{
            "id": str(p.id), "photo_kind": p.photo_kind,
            "object_key": p.object_key,
            "content_type": p.content_type,
            "size_bytes": p.size_bytes, "sha256": p.sha256,
            "uploaded_by": (str(p.uploaded_by)
                            if p.uploaded_by else None),
            "created_at": utc_iso(aware(p.created_at)),
        } for p in record.photos],
        "version": record.version,
        "created_at": utc_iso(aware(record.created_at)),
        "updated_at": utc_iso(aware(record.updated_at)),
    }
    return out


def list_records(db: Session, *, status=None, machine_id=None,
                 page=1, page_size=50) -> dict:
    query = (db.query(cm.ChangeoverClearance)
             .options(joinedload(cm.ChangeoverClearance.machine),
                      joinedload(cm.ChangeoverClearance.area),
                      joinedload(cm.ChangeoverClearance.from_part),
                      joinedload(cm.ChangeoverClearance.from_part_rev),
                      joinedload(cm.ChangeoverClearance.to_part),
                      joinedload(cm.ChangeoverClearance.to_part_rev),
                      joinedload(cm.ChangeoverClearance.photos)))
    if status:
        statuses = [s.strip() for s in str(status).split(",")]
        invalid = [s for s in statuses
                   if s not in cm.CHANGEOVER_STATUSES]
        if invalid:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown status: {invalid}",
                           {"fields": {"status": ["unknown value"]}})
        query = query.filter(cm.ChangeoverClearance.status.in_(statuses))
    if machine_id:
        query = query.filter(
            cm.ChangeoverClearance.machine_id == machine_id)
    total = query.count()
    rows = (query.order_by(cm.ChangeoverClearance.created_at.desc(),
                           cm.ChangeoverClearance.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    open_count = (db.query(cm.ChangeoverClearance)
                  .filter(cm.ChangeoverClearance.status.in_(
                      cm.OPEN_CHANGEOVER_STATUSES)).count())
    blocked_count = (db.query(cm.ChangeoverClearance)
                     .filter_by(status="BLOCKED").count())
    return {"data": [record_out(r) for r in rows], "total": total,
            "page": page, "page_size": page_size,
            "summary": {"open": open_count, "blocked": blocked_count}}


def _next_number(db: Session) -> str:
    year = today_ist().year
    prefix = f"CO-{year}-"
    count = (db.query(cm.ChangeoverClearance)
             .filter(cm.ChangeoverClearance.clearance_number.like(
                 prefix + "%")).count())
    return f"{prefix}{count + 1:04d}"


def _active_machine(db, user, machine_id):
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if machine is None or not machine.is_active:
        deny(db, user, "CREATE", None, "machine_not_found_or_inactive",
             422, "VALIDATION_ERROR", "Machine not found or inactive",
             {"fields": {"machine_id": ["not found or inactive"]}})
    return machine


def _part_rev(db, user, part_id, rev_id, part_field, rev_field,
              required=True):
    if not part_id:
        if required:
            deny(db, user, "CREATE", None, f"{part_field}_required",
                 422, "VALIDATION_ERROR", f"{part_field} is required",
                 {"fields": {part_field: ["required"]}})
        return None, None
    part = (db.query(models.Part)
            .filter(models.Part.id == part_id,
                    models.Part.deleted_at.is_(None)).first())
    if part is None or not part.is_active:
        deny(db, user, "CREATE", None, f"{part_field}_not_found",
             422, "VALIDATION_ERROR", "Part not found or inactive",
             {"fields": {part_field: ["not found or inactive"]}})
    revision = None
    if rev_id:
        revision = (db.query(models.PartRevision)
                    .filter_by(id=rev_id).first())
        if revision is None or revision.part_id != part.id:
            deny(db, user, "CREATE", None, f"{rev_field}_mismatch",
                 422, "VALIDATION_ERROR",
                 "Revision does not belong to the part",
                 {"fields": {rev_field: ["revision/part mismatch"]}})
    elif required:
        deny(db, user, "CREATE", None, f"{rev_field}_required",
             422, "VALIDATION_ERROR", f"{rev_field} is required",
             {"fields": {rev_field: ["required"]}})
    return part, revision


def create_changeover(db: Session, user, payload: dict):
    """Returns (record, replayed). Caller commits."""
    client_event_id = str(payload.get("client_event_id") or "").strip()
    if not client_event_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "client_event_id is required",
                       {"fields": {"client_event_id": ["required"]}})
    existing = (db.query(cm.ChangeoverClearance)
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        return _load(db, existing.id), True
    machine = _active_machine(db, user, payload.get("machine_id"))
    to_part, to_rev = _part_rev(
        db, user, payload.get("to_part_id"),
        payload.get("to_part_rev_id"), "to_part_id", "to_part_rev_id")
    from_part, from_rev = _part_rev(
        db, user, payload.get("from_part_id"),
        payload.get("from_part_rev_id"), "from_part_id",
        "from_part_rev_id", required=False)
    if from_part is not None and from_part.id == to_part.id:
        same_rev = (from_rev is None or from_rev.id == to_rev.id)
        if same_rev:
            deny(db, user, "CREATE", None, "from_equals_to", 422,
                 "VALIDATION_ERROR",
                 "from_part and to_part are the same part/revision; "
                 "no changeover to clear",
                 {"fields": {"to_part_id": ["same as from_part"]}})
    change_event = None
    if payload.get("change_event_id"):
        change_event = (db.query(tm.ProductionChangeEvent)
                        .filter_by(id=payload["change_event_id"])
                        .first())
        if change_event is None:
            deny(db, user, "CREATE", None, "change_event_not_found",
                 422, "VALIDATION_ERROR",
                 "Production change event not found",
                 {"fields": {"change_event_id": ["not found"]}})
        if change_event.machine_id != machine.id:
            deny(db, user, "CREATE", None, "change_event_machine",
                 422, "VALIDATION_ERROR",
                 "Change event belongs to a different machine",
                 {"fields": {"change_event_id": ["machine mismatch"]}})
    record = cm.ChangeoverClearance(
        clearance_number=_next_number(db),
        client_event_id=client_event_id,
        machine_id=machine.id, area_id=machine.area_id,
        from_part_id=from_part.id if from_part else None,
        from_part_rev_id=from_rev.id if from_rev else None,
        to_part_id=to_part.id, to_part_rev_id=to_rev.id,
        change_event_id=change_event.id if change_event else None,
        status="DRAFT", requested_by=user.id)
    db.add(record)
    db.flush()
    audit(db, user, "CHANGEOVER_CREATED", "changeover_clearance",
          record.id,
          after={"clearance_number": record.clearance_number,
                 "machine_id": str(machine.id),
                 "machine_code": machine.code,
                 "from_part_number": (from_part.part_number
                                      if from_part else None),
                 "to_part_number": to_part.part_number,
                 "to_revision_code": to_rev.revision_code})
    notify_role(db, "QUALITY_ENGINEER", "CHANGEOVER_CREATED",
                f"Changeover started: {machine.code}",
                f"{record.clearance_number}: "
                f"{from_part.part_number if from_part else '—'} -> "
                f"{to_part.part_number} ({to_rev.revision_code}). "
                "Line clearance + four-eyes sign-off required.",
                entity_type="changeover_clearance",
                entity_id=record.id,
                dedupe_prefix=f"changeover-created:{record.id}",
                exclude_user_id=user.id)
    return _load(db, record.id), False


# ---------------- barcode guard ----------------

def _resolve_barcode(db: Session, normalized: str):
    """(part, revision_or_None, source) or (None, None, None)."""
    # 1. Encoded PART|REV label.
    match = re.fullmatch(r"(.+?)[|/:](.+)", normalized)
    if match:
        part_number, revision_code = match.group(1), match.group(2)
        part = (db.query(models.Part)
                .filter(models.Part.deleted_at.is_(None))
                .all())
        for candidate in part:
            if normalize_barcode(candidate.part_number) == part_number:
                revision = next(
                    (r for r in candidate.revisions
                     if normalize_barcode(r.revision_code)
                     == revision_code), None)
                # Known part, unknown revision code: revision
                # mismatch is decided by the caller.
                return candidate, revision, "encoded_label"
    # 2. Registered on an inspection -> that part + revision.
    registered = (db.query(models.InspectionBarcode)
                  .filter_by(normalized_value=normalized)
                  .order_by(models.InspectionBarcode.created_at.desc())
                  .first())
    if registered is not None:
        inspection = db.get(models.Inspection, registered.inspection_id)
        if inspection is not None:
            revision = (db.query(models.PartRevision)
                        .options(joinedload(models.PartRevision.part))
                        .filter_by(id=inspection.part_revision_id)
                        .first())
            if revision is not None:
                return revision.part, revision, "registered_barcode"
    # 3. Bare part number (revision unproven).
    for candidate in (db.query(models.Part)
                      .filter(models.Part.deleted_at.is_(None)).all()):
        if normalize_barcode(candidate.part_number) == normalized:
            return candidate, None, "part_number"
    return None, None, None


def _barcode_reject(db, user, record, barcode, code, message):
    audit(db, user, "CHANGEOVER_BARCODE_REJECTED",
          "changeover_clearance", record.id,
          after={"clearance_number": record.clearance_number,
                 "barcode": barcode, "code": code,
                 "from_part_number": (record.from_part.part_number
                                      if record.from_part else None),
                 "to_part_number": (record.to_part.part_number
                                    if record.to_part else None)})
    db.commit()
    raise ApiError(422, code, message,
                   {"fields": {"barcode": [code]}})


def verify_barcode(db: Session, user, record_id, barcode: str):
    record = _load(db, record_id)
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "VERIFY_BARCODE", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is {record.status}; barcode cannot be "
             "verified")
    normalized = normalize_barcode(str(barcode or ""))
    if not normalized:
        deny(db, user, "VERIFY_BARCODE", record.id, "barcode_empty",
             422, "VALIDATION_ERROR", "Barcode is required",
             {"fields": {"barcode": ["required"]}})
    part, revision, _source = _resolve_barcode(db, normalized)
    if part is None:
        _barcode_reject(db, user, record, normalized,
                        "BARCODE_UNREGISTERED",
                        "Barcode is not registered to any known "
                        "part/revision; do not use this bin/label")
    if record.from_part_id and part.id == record.from_part_id:
        _barcode_reject(db, user, record, normalized,
                        "PART_MIXING_RISK",
                        "Scanned barcode belongs to the OLD part "
                        f"({part.part_number}); remove old stock/bins "
                        "before clearing the line")
    if part.id != record.to_part_id:
        _barcode_reject(db, user, record, normalized,
                        "PART_MIXING_RISK",
                        "Scanned barcode belongs to a different part "
                        f"({part.part_number}), not the new part; "
                        "wrong-part mixing risk")
    if revision is None or revision.id != record.to_part_rev_id:
        _barcode_reject(db, user, record, normalized,
                        "BARCODE_REVISION_MISMATCH",
                        "Barcode revision does not match the new "
                        "part revision "
                        f"({record.to_part_rev.revision_code if record.to_part_rev else '?'}); "
                        "scan the correct revision label "
                        "(PART_NUMBER|REVISION_CODE)")
    duplicate = (db.query(cm.ChangeoverClearance)
                 .filter(cm.ChangeoverClearance.id != record.id,
                         cm.ChangeoverClearance.scanned_new_barcode
                         == normalized,
                         cm.ChangeoverClearance.barcode_match_ok
                         .is_(True),
                         cm.ChangeoverClearance.status.notin_(
                             ("CANCELLED",)))
                 .first())
    if duplicate is not None:
        _barcode_reject(db, user, record, normalized,
                        "BARCODE_DUPLICATE",
                        "This barcode already cleared changeover "
                        f"{duplicate.clearance_number}; a label cannot "
                        "clear a second line")
    record.scanned_new_barcode = normalized
    record.barcode_match_ok = True
    record.barcode_verified_by = user.id
    record.barcode_verified_at = datetime.now(timezone.utc)
    record.version += 1
    _derive_status(record)
    db.flush()
    audit(db, user, "CHANGEOVER_BARCODE_VERIFIED",
          "changeover_clearance", record.id,
          after={"clearance_number": record.clearance_number,
                 "barcode": normalized,
                 "to_part_number": part.part_number,
                 "to_revision_code": revision.revision_code})
    return _load(db, record.id)


def _derive_status(record: cm.ChangeoverClearance) -> None:
    if record.status in ("CLEARED", "BLOCKED", "CANCELLED"):
        return
    if not record.missing_checks() and record.barcode_match_ok:
        record.status = "SETUP_VERIFIED"
    elif record.old_stock_removed and record.bins_labels_purged:
        record.status = "LINE_CLEARED"
    else:
        record.status = "DRAFT"


def update_checks(db: Session, user, record_id, payload: dict):
    record = _load(db, record_id)
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "CHECKS", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is {record.status}; checks are frozen")
    for check in cm.MANDATORY_CHECKS:
        if payload.get(check) is not None:
            setattr(record, check, bool(payload[check]))
    if payload.get("checks_remarks") is not None:
        record.checks_remarks = str(payload["checks_remarks"])[:4000]
    record.version += 1
    _derive_status(record)
    db.flush()
    audit(db, user, "CHANGEOVER_CHECKS_UPDATED",
          "changeover_clearance", record.id,
          after={"clearance_number": record.clearance_number,
                 "status": record.status,
                 "checks": {c: bool(getattr(record, c))
                            for c in cm.MANDATORY_CHECKS}})
    return _load(db, record.id)


def add_photo(db: Session, user, record_id, photo_kind: str,
              photo: tuple[bytes, str]):
    record = _load(db, record_id)
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "PHOTO", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is {record.status}; photos are frozen")
    if photo_kind not in cm.PHOTO_KINDS:
        deny(db, user, "PHOTO", record.id, "photo_kind_invalid",
             422, "VALIDATION_ERROR",
             f"photo_kind must be one of {cm.PHOTO_KINDS}",
             {"fields": {"photo_kind": ["invalid"]}})
    content, declared = photo
    if declared not in _EXT:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only JPEG/PNG/WebP proof photos allowed",
                       {"fields": {"file": ["invalid content type"]}})
    if not content or len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Photo empty or too large (max 10 MB)",
                       {"fields": {"file": ["empty or too large"]}})
    try:
        content = sanitize_image_bytes(content, declared)
    except InvalidImageError:
        raise ApiError(422, "VALIDATION_ERROR",
                       "File content is not a valid image of the "
                       "declared type",
                       {"fields": {"file": ["invalid image content"]}})
    key = (f"changeover/{record.id}/{photo_kind.lower()}-"
           f"{uuid.uuid4().hex}.{_EXT[declared]}")
    path = os.path.join(settings.storage_dir, key)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(content)
    row = cm.ChangeoverPhoto(
        changeover_id=record.id, photo_kind=photo_kind,
        object_key=key, content_type=declared,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        uploaded_by=user.id)
    db.add(row)
    record.version += 1
    db.flush()
    audit(db, user, "CHANGEOVER_PHOTO_ADDED", "changeover_clearance",
          record.id,
          after={"clearance_number": record.clearance_number,
                 "photo_kind": photo_kind, "object_key": key,
                 "sha256": row.sha256})
    return _load(db, record.id)


def _raise_fpa_requirement(db: Session, user,
                           record: cm.ChangeoverClearance):
    """Link the existing requirement or raise a fresh one.

    FpaRequirement is unique per ProductionChangeEvent, so a linked
    event's requirement is reused; otherwise a change event is
    recorded for this clearance (idempotent client_event_id) and a
    PENDING requirement raised against it.
    """
    if record.fpa_requirement_id:
        return db.get(tm.FpaRequirement, record.fpa_requirement_id)
    event = None
    if record.change_event_id:
        event = db.get(tm.ProductionChangeEvent, record.change_event_id)
        if event is not None:
            existing = (db.query(tm.FpaRequirement)
                        .filter_by(change_event_id=event.id).first())
            if existing is not None:
                record.fpa_requirement_id = existing.id
                return existing
    if event is None:
        event = tm.ProductionChangeEvent(
            client_event_id=f"changeover:{record.id}",
            machine_id=record.machine_id, area_id=record.area_id,
            part_id=record.to_part_id,
            part_revision_id=record.to_part_rev_id,
            change_types=["OTHER"],
            reason=(f"Changeover clearance "
                    f"{record.clearance_number} cleared; first piece "
                    "approval required before release"),
            changed_by=user.id, fpa_required=True,
            evaluation={"outcome": "REQUIREMENT_CREATED",
                        "source": "changeover_clearance",
                        "clearance_number": record.clearance_number})
        db.add(event)
        db.flush()
        record.change_event_id = event.id
    requirement = tm.FpaRequirement(
        change_event_id=event.id, machine_id=record.machine_id,
        area_id=record.area_id, part_id=record.to_part_id,
        part_revision_id=record.to_part_rev_id, status="PENDING",
        reasons=[f"CHANGEOVER {record.clearance_number} cleared on "
                 f"{record.machine.code if record.machine else 'machine'}"
                 " requires First Piece Approval"])
    db.add(requirement)
    db.flush()
    record.fpa_requirement_id = requirement.id
    audit(db, user, "FPA_REQUIREMENT_CREATED", "fpa_requirement",
          requirement.id,
          after={"change_event_id": str(event.id),
                 "machine_id": str(record.machine_id),
                 "source": "changeover_clearance",
                 "clearance_number": record.clearance_number})
    return requirement


def clear_changeover(db: Session, user, record_id, remarks=None):
    """Four-eyes sign-off. RBAC (changeover:clear) in the router."""
    record = _load(db, record_id)
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "CLEAR", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is already {record.status}")
    if record.requested_by == user.id:
        deny(db, user, "CLEAR", record.id, "four_eyes_requester",
             403, "FOUR_EYES_VIOLATION",
             "Four-eyes: the requester cannot clear their own "
             "changeover; a second QE/QM must sign off")
    blockers = clear_blockers(record)
    if record.status == "BLOCKED":
        blockers = ["status:BLOCKED"] + blockers
    if blockers:
        deny(db, user, "CLEAR", record.id,
             "gates:" + ",".join(blockers), 409,
             "CHANGEOVER_NOT_CLEARABLE",
             "Changeover cannot be cleared yet: "
             + ", ".join(blockers),
             {"blockers": blockers})
    requirement = _raise_fpa_requirement(db, user, record)
    record.status = "CLEARED"
    record.verified_by = user.id
    record.verified_at = datetime.now(timezone.utc)
    record.clear_remarks = (str(remarks)[:4000]
                            if remarks else None)
    record.version += 1
    db.flush()
    audit(db, user, "CHANGEOVER_CLEARED", "changeover_clearance",
          record.id,
          after={"clearance_number": record.clearance_number,
                 "machine_id": str(record.machine_id),
                 "requested_by": str(record.requested_by),
                 "verified_by": str(user.id),
                 "fpa_requirement_id": str(requirement.id)})
    for role in ("INSPECTOR", "QUALITY_ENGINEER"):
        notify_role(db, role, "CHANGEOVER_CLEARED",
                    f"Changeover cleared: "
                    f"{record.machine.code if record.machine else ''}",
                    f"{record.clearance_number} setup cleared. "
                    "An approved FPA is still required before "
                    "production release.",
                    entity_type="changeover_clearance",
                    entity_id=record.id,
                    dedupe_prefix=f"changeover-cleared:{record.id}",
                    exclude_user_id=user.id)
    return _load(db, record.id)


def block_changeover(db: Session, user, record_id, reason: str):
    record = _load(db, record_id)
    reason = str(reason or "").strip()
    if not reason:
        deny(db, user, "BLOCK", record.id, "reason_required", 422,
             "VALIDATION_ERROR", "Block reason is required",
             {"fields": {"reason": ["required"]}})
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "BLOCK", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is {record.status}; it cannot be blocked")
    record.status = "BLOCKED"
    record.blocked_by = user.id
    record.blocked_at = datetime.now(timezone.utc)
    record.block_reason = reason[:2000]
    record.version += 1
    db.flush()
    audit(db, user, "CHANGEOVER_BLOCKED", "changeover_clearance",
          record.id,
          after={"clearance_number": record.clearance_number,
                 "reason": reason})
    notify_role(db, "QUALITY_MANAGER", "CHANGEOVER_BLOCKED",
                f"Changeover BLOCKED: "
                f"{record.machine.code if record.machine else ''}",
                f"{record.clearance_number}: {reason}",
                entity_type="changeover_clearance",
                entity_id=record.id,
                dedupe_prefix=(f"changeover-blocked:{record.id}:"
                               f"{record.version}"),
                exclude_user_id=user.id)
    return _load(db, record.id)


def unblock_changeover(db: Session, user, record_id, remarks=None):
    """QE/QM resolves a BLOCKED clearance back to its derived
    status (gates must still be met before clear)."""
    record = _load(db, record_id)
    if record.status != "BLOCKED":
        deny(db, user, "UNBLOCK", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is {record.status}; only BLOCKED "
             "clearances can be unblocked")
    record.blocked_by = None
    record.blocked_at = None
    record.block_reason = None
    record.status = "DRAFT"
    _derive_status(record)
    record.version += 1
    db.flush()
    audit(db, user, "CHANGEOVER_UNBLOCKED", "changeover_clearance",
          record.id,
          after={"clearance_number": record.clearance_number,
                 "status": record.status,
                 "remarks": str(remarks)[:2000] if remarks else None})
    return _load(db, record.id)


def cancel_changeover(db: Session, user, record_id, reason=None,
                      can_manage=False):
    record = _load(db, record_id)
    if record.requested_by != user.id and not can_manage:
        deny(db, user, "CANCEL", record.id, "not_requester", 403,
             "FORBIDDEN",
             "Only the requester or QE/QM can cancel a changeover")
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "CANCEL", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is already {record.status}")
    record.status = "CANCELLED"
    record.cancelled_by = user.id
    record.cancelled_at = datetime.now(timezone.utc)
    record.cancel_reason = str(reason)[:2000] if reason else None
    record.version += 1
    db.flush()
    audit(db, user, "CHANGEOVER_CANCELLED", "changeover_clearance",
          record.id,
          after={"clearance_number": record.clearance_number,
                 "reason": record.cancel_reason})
    return _load(db, record.id)


def open_changeovers_for_gate(db: Session, machine_id, part_id=None):
    """Open clearances blocking the release gate for this machine
    (and to-part, when the gate key names a part)."""
    query = (db.query(cm.ChangeoverClearance)
             .filter(cm.ChangeoverClearance.machine_id == machine_id,
                     cm.ChangeoverClearance.status.in_(
                         cm.OPEN_CHANGEOVER_STATUSES)))
    if part_id:
        query = query.filter(
            cm.ChangeoverClearance.to_part_id == part_id)
    return query.order_by(cm.ChangeoverClearance.created_at).all()
