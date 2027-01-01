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

GROUP E hardening:
- Revision-only changeover (same part, rev A -> rev B) is clearable:
  the new-revision label passes, the old-revision label is mixing.
- A PART_MIXING_RISK scan invalidates a prior barcode_match_ok.
- Barcode identity is canonicalised to ``PART|REV`` so separator
  variants (``|`` / ``/`` / ``:``) cannot bypass duplicate checks.
- Clearer must differ from preparer, barcode verifier and every
  proof-photo uploader.
- Identical proof-photo bytes (sha256) cannot serve two kinds or
  two clearances (same record+kind re-upload dedupes idempotently).
- BLOCKED is immutable (only unblock, or a non-requester QE/QM
  cancel, exits it); the requester cannot cancel a blocked record.
- Mutations accept expected_version; a stale version is a 409.
- Create replay with the same client_event_id but a different
  payload (or user) is a 409, never a silent return of the original.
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
              .filter(cm.ChangeoverClearance.id == record_id)
              # Same-session reloads (e.g. photo upload response)
              # must see the just-added photo, not the identity
              # map's stale collection.
              .populate_existing().first())
    if record is None:
        raise ApiError(404, "NOT_FOUND", "Changeover not found")
    return record


def get_record(db: Session, record_id) -> cm.ChangeoverClearance:
    return _load(db, record_id)


def _check_version(db, user, record, action, expected_version):
    """Optimistic-concurrency gate: when the caller supplies
    expected_version it must match the stored version (409)."""
    if expected_version is None:
        return
    try:
        expected = int(expected_version)
    except (TypeError, ValueError):
        deny(db, user, action, record.id, "version_invalid", 422,
             "VALIDATION_ERROR", "expected_version must be an integer",
             {"fields": {"expected_version": ["invalid"]}})
    if expected != record.version:
        deny(db, user, action, record.id, "version_conflict", 409,
             "CONFLICT",
             "Changeover changed since it was loaded; reload",
             {"current_version": record.version})


def _ensure_not_frozen(db, user, record, action, what):
    """CLEARED/CANCELLED are terminal and BLOCKED is immutable:
    no checks/barcode/photo/block edits until unblocked."""
    if record.status in ("CLEARED", "CANCELLED", "BLOCKED"):
        deny(db, user, action, record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is {record.status}; {what} "
             + ("are frozen until it is unblocked"
                if record.status == "BLOCKED" else "are frozen"))


def _canonical_barcode(value) -> str:
    """Canonical barcode identity: separator variants of an encoded
    PART<sep>REV label all map to ``PART|REV``.

    The split is at the LAST separator, not the first: part numbers
    may themselves contain ``/`` or ``:`` (e.g. ``SL7/PN-9001|A``
    and its ``SL7/PN-9001/A`` variant are one label), and the
    canonical form must be a fixed point of this function so a
    stored scanned barcode compares equal to a fresh scan.
    """
    normalized = normalize_barcode(str(value or ""))
    match = re.fullmatch(r"(.+)[|/:](.+)", normalized)
    if match:
        return f"{match.group(1)}|{match.group(2)}"
    return normalized


def clear_blockers(record: cm.ChangeoverClearance) -> list[str]:
    blockers = [f"check:{c}" for c in record.missing_checks()]
    if not record.barcode_match_ok:
        blockers.append("barcode_match_ok")
    kinds = [p.photo_kind for p in record.photos]
    # Identical bytes count once: the same sha cannot be both the
    # empty-line and the new-label proof (legacy rows included).
    def _sha_key(photo):
        return photo.sha256 or f"photo:{photo.id}"
    if len({_sha_key(p) for p in record.photos}) < 2:
        blockers.append("photos:min_2")
    for required in ("EMPTY_LINE", "NEW_LABEL"):
        if required not in kinds:
            blockers.append(f"photo:{required}")
    if all(r in kinds for r in ("EMPTY_LINE", "NEW_LABEL")):
        empty_shas = {_sha_key(p) for p in record.photos
                      if p.photo_kind == "EMPTY_LINE"}
        label_shas = {_sha_key(p) for p in record.photos
                      if p.photo_kind == "NEW_LABEL"}
        if not any(e != label for e in empty_shas
                   for label in label_shas):
            blockers.append("photos:duplicate_sha")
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
        if rev_id:
            # A revision with no part must never be silently
            # dropped: the stored record would differ from the
            # submitted payload (an identical replay then 409s as
            # a payload mismatch) and the from-part mixing guard
            # would lose the old-revision identity.
            deny(db, user, "CREATE", None, f"{rev_field}_without_part",
                 422, "VALIDATION_ERROR",
                 f"{rev_field} requires {part_field}",
                 {"fields": {rev_field: ["requires part"]}})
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
        # Replay is idempotent only for the identical payload from
        # the same user; reusing the id for a different changeover
        # must never silently return the original as if recorded.
        def _norm(value):
            return str(value) if value else None
        mismatched = (
            existing.requested_by != user.id
            or any(_norm(getattr(existing, field))
                   != _norm(payload.get(field))
                   for field in ("machine_id", "from_part_id",
                                 "from_part_rev_id", "to_part_id",
                                 "to_part_rev_id"))
            # change_event_id may be auto-filled at clear time, so
            # only an explicitly supplied, different id mismatches.
            or (payload.get("change_event_id")
                and _norm(existing.change_event_id)
                != _norm(payload.get("change_event_id"))))
        if mismatched:
            deny(db, user, "CREATE", existing.id,
                 "replay_payload_mismatch", 409, "CONFLICT",
                 "client_event_id already used with a different "
                 "changeover payload",
                 {"fields": {"client_event_id": ["payload mismatch"]}})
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
        # The linked event's FpaRequirement is reused at clear time,
        # so an event naming a different part/revision would link a
        # requirement for the wrong part and leave the to-part with
        # no FPA requirement after clearance.
        if change_event.part_id is not None \
                and change_event.part_id != to_part.id:
            deny(db, user, "CREATE", None, "change_event_part",
                 422, "VALIDATION_ERROR",
                 "Change event belongs to a different part",
                 {"fields": {"change_event_id": ["part mismatch"]}})
        if change_event.part_revision_id is not None \
                and change_event.part_revision_id != to_rev.id:
            deny(db, user, "CREATE", None, "change_event_revision",
                 422, "VALIDATION_ERROR",
                 "Change event belongs to a different part revision",
                 {"fields": {"change_event_id": [
                     "revision mismatch"]}})
    open_existing = (db.query(cm.ChangeoverClearance)
                     .filter(cm.ChangeoverClearance.machine_id
                             == machine.id,
                             cm.ChangeoverClearance.status.in_(
                                 cm.OPEN_CHANGEOVER_STATUSES))
                     .order_by(cm.ChangeoverClearance.created_at)
                     .first())
    if open_existing is not None:
        deny(db, user, "CREATE", open_existing.id,
             "changeover_already_open", 409, "CONFLICT",
             f"{open_existing.clearance_number} is already open on "
             f"{machine.code}; one open changeover per machine — "
             "clear or cancel it first",
             {"active_changeover_id": str(open_existing.id)})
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
    # 1. Encoded PART<sep>REV label. Part numbers may contain the
    # separator characters themselves (``SL7/PN-9001``), so split
    # by matching known part numbers as a prefix — longest match
    # wins — instead of splitting at the first separator, which
    # made every label for such a part BARCODE_UNREGISTERED and
    # the changeover impossible to clear.
    parts = (db.query(models.Part)
             .options(joinedload(models.Part.revisions))
             .filter(models.Part.deleted_at.is_(None)).all())
    exact_part = next(
        (p for p in parts
         if normalize_barcode(p.part_number) == normalized), None)
    encoded = None
    for candidate in parts:
        prefix = normalize_barcode(candidate.part_number)
        if len(normalized) > len(prefix) + 1 \
                and normalized.startswith(prefix) \
                and normalized[len(prefix)] in "|/:":
            if encoded is None or len(prefix) > len(
                    normalize_barcode(encoded[0].part_number)):
                revision_code = normalized[len(prefix) + 1:]
                revision = next(
                    (r for r in candidate.revisions
                     if normalize_barcode(r.revision_code)
                     == revision_code), None)
                encoded = (candidate, revision)
    if encoded is not None:
        candidate, revision = encoded
        if revision is None and exact_part is not None \
                and exact_part.id != candidate.id:
            # The scan is exactly another part's (separator-bearing)
            # part number, not an encoded label for this part.
            return exact_part, None, "part_number"
        # Known part, unknown revision code: revision mismatch is
        # decided by the caller.
        return candidate, revision, "encoded_label"
    # 2. Registered on an inspection -> that part + revision.
    # Separator variants of the same label resolve identically.
    canonical = _canonical_barcode(normalized)
    variants = {normalized, canonical}
    match = re.fullmatch(r"(.+)\|(.+)", canonical)
    if match:
        variants |= {f"{match.group(1)}{sep}{match.group(2)}"
                     for sep in ("|", "/", ":")}
    registered = (db.query(models.InspectionBarcode)
                  .filter(models.InspectionBarcode.normalized_value
                          .in_(variants))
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
    if exact_part is not None:
        return exact_part, None, "part_number"
    return None, None, None


def _barcode_reject(db, user, record, barcode, code, message):
    if code == "PART_MIXING_RISK" and record.barcode_match_ok:
        # Old/wrong-part stock is present on the line: a prior good
        # scan no longer proves the setup. Invalidate it (the
        # scanned label is retained as evidence and keeps its
        # duplicate claim) and re-derive the status.
        record.barcode_match_ok = False
        record.version += 1
        _derive_status(record)
        db.flush()
    audit(db, user, "CHANGEOVER_BARCODE_REJECTED",
          "changeover_clearance", record.id,
          after={"clearance_number": record.clearance_number,
                 "barcode": barcode, "code": code,
                 "barcode_match_ok": bool(record.barcode_match_ok),
                 "from_part_number": (record.from_part.part_number
                                      if record.from_part else None),
                 "to_part_number": (record.to_part.part_number
                                    if record.to_part else None)})
    db.commit()
    raise ApiError(422, code, message,
                   {"fields": {"barcode": [code]}})


def verify_barcode(db: Session, user, record_id, barcode: str,
                   expected_version=None):
    record = _load(db, record_id)
    _ensure_not_frozen(db, user, record, "VERIFY_BARCODE",
                       "barcode verification")
    _check_version(db, user, record, "VERIFY_BARCODE",
                   expected_version)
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
    revision_only = bool(
        record.from_part_id
        and record.from_part_id == record.to_part_id)
    if (record.from_part_id and part.id == record.from_part_id
            and not revision_only):
        _barcode_reject(db, user, record, normalized,
                        "PART_MIXING_RISK",
                        "Scanned barcode belongs to the OLD part "
                        f"({part.part_number}); remove old stock/bins "
                        "before clearing the line")
    if (revision_only and part.id == record.to_part_id
            and revision is not None
            and record.from_part_rev_id
            and revision.id == record.from_part_rev_id):
        # Same part, OLD revision: mixing, not a revision typo.
        _barcode_reject(db, user, record, normalized,
                        "PART_MIXING_RISK",
                        "Scanned barcode belongs to the OLD revision "
                        f"of {part.part_number}; remove old-revision "
                        "stock/bins before clearing the line")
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
    # Canonical identity: PART/A, PART:A and PART|A are one label.
    # A label claimed by another non-cancelled clearance (even one
    # whose match was later invalidated by a mixing scan) cannot
    # clear a second line.
    canonical = _canonical_barcode(normalized)
    if _source == "encoded_label" and revision is not None:
        canonical = (f"{normalize_barcode(part.part_number)}|"
                     f"{normalize_barcode(revision.revision_code)}")
    # Canonicalise BOTH sides: a stored label whose part/revision
    # contains a separator (``SL7/PN-9001|A``, rev ``A/1``) is not
    # byte-equal to its own canonical form, and comparing raw vs
    # canonical let the same label clear a second line.
    canonical_key = _canonical_barcode(canonical)
    duplicate = next(
        (other for other in db.query(cm.ChangeoverClearance)
         .filter(cm.ChangeoverClearance.id != record.id,
                 cm.ChangeoverClearance.scanned_new_barcode
                 .isnot(None),
                 cm.ChangeoverClearance.status.notin_(
                     ("CANCELLED",))).all()
         if _canonical_barcode(other.scanned_new_barcode)
         == canonical_key),
        None)
    if duplicate is not None:
        _barcode_reject(db, user, record, canonical,
                        "BARCODE_DUPLICATE",
                        "This barcode already cleared changeover "
                        f"{duplicate.clearance_number}; a label cannot "
                        "clear a second line")
    record.scanned_new_barcode = canonical
    record.barcode_match_ok = True
    record.barcode_verified_by = user.id
    record.barcode_verified_at = datetime.now(timezone.utc)
    record.version += 1
    _derive_status(record)
    db.flush()
    audit(db, user, "CHANGEOVER_BARCODE_VERIFIED",
          "changeover_clearance", record.id,
          after={"clearance_number": record.clearance_number,
                 "barcode": canonical,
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
    _ensure_not_frozen(db, user, record, "CHECKS", "checks")
    _check_version(db, user, record, "CHECKS",
                   payload.get("expected_version"))
    # Only a patch that actually supplies a check value is an
    # attestation. An empty patch (or remarks-only) previously
    # still audited CHANGEOVER_CHECKS_UPDATED, which made the
    # caller a "checks preparer" for four-eyes: a QM who merely
    # opened/annotated the record was then blocked from clearing
    # it. Remarks-only edits audit under their own action, and a
    # fully empty patch is a no-op (no version bump).
    attested = [c for c in cm.MANDATORY_CHECKS
                if payload.get(c) is not None]
    remarks = payload.get("checks_remarks")
    if not attested and remarks is None:
        return _load(db, record.id)
    for check in attested:
        setattr(record, check, bool(payload[check]))
    if remarks is not None:
        record.checks_remarks = str(remarks)[:4000]
    record.version += 1
    _derive_status(record)
    db.flush()
    audit(db, user,
          "CHANGEOVER_CHECKS_UPDATED" if attested
          else "CHANGEOVER_REMARKS_UPDATED",
          "changeover_clearance", record.id,
          after={"clearance_number": record.clearance_number,
                 "status": record.status,
                 "checks": {c: bool(getattr(record, c))
                            for c in cm.MANDATORY_CHECKS}})
    return _load(db, record.id)


def add_photo(db: Session, user, record_id, photo_kind: str,
              photo: tuple[bytes, str], expected_version=None):
    record = _load(db, record_id)
    _ensure_not_frozen(db, user, record, "PHOTO", "photos")
    _check_version(db, user, record, "PHOTO", expected_version)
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
    digest = hashlib.sha256(content).hexdigest()
    # Sha dedupe: identical bytes cannot prove two kinds on this
    # clearance or be reused as proof on another (non-cancelled)
    # clearance. An exact same-record/same-kind re-upload is an
    # idempotent retry and returns the existing proof.
    same_proof = None
    for existing in (db.query(cm.ChangeoverPhoto)
                     .filter_by(sha256=digest).all()):
        if existing.changeover_id == record.id:
            if existing.photo_kind == photo_kind:
                same_proof = existing
                continue
            deny(db, user, "PHOTO", record.id,
                 "photo_duplicate_sha_other_kind", 409,
                 "PHOTO_DUPLICATE",
                 "Identical photo already uploaded as "
                 f"{existing.photo_kind}; one photo cannot prove "
                 "two changeover checks",
                 {"fields": {"file": ["duplicate photo"]},
                  "sha256": digest})
        other = db.get(cm.ChangeoverClearance,
                       existing.changeover_id)
        if other is not None and other.status != "CANCELLED":
            deny(db, user, "PHOTO", record.id,
                 "photo_duplicate_sha_other_changeover", 409,
                 "PHOTO_DUPLICATE",
                 "Identical photo already used as proof on "
                 f"changeover {other.clearance_number}; take a "
                 "fresh proof photo",
                 {"fields": {"file": ["duplicate photo"]},
                  "sha256": digest})
    if same_proof is not None:
        return _load(db, record.id)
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
        sha256=digest,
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
    def _reusable(req):
        # Only an OPEN requirement for THIS machine/to-part/revision
        # may be linked: reusing a FULFILLED/WAIVED one (or another
        # part's) would clear the line with no pending FPA owed.
        return bool(req is not None
                    and req.status in tm.OPEN_REQUIREMENT_STATUSES
                    and req.machine_id == record.machine_id
                    and req.part_id in (None, record.to_part_id)
                    and req.part_revision_id in (
                        None, record.to_part_rev_id))

    if record.fpa_requirement_id:
        linked = db.get(tm.FpaRequirement, record.fpa_requirement_id)
        if _reusable(linked):
            return linked
        record.fpa_requirement_id = None
    event = None
    if record.change_event_id:
        candidate = db.get(tm.ProductionChangeEvent,
                           record.change_event_id)
        if candidate is not None:
            existing = (db.query(tm.FpaRequirement)
                        .filter_by(change_event_id=candidate.id)
                        .first())
            if existing is None:
                event = candidate  # raise the req against it below
            elif _reusable(existing):
                record.fpa_requirement_id = existing.id
                return existing
            # else: fall through and raise a fresh event+requirement
    if event is None:
        client_event_id = f"changeover:{record.id}"
        if db.query(tm.ProductionChangeEvent.id).filter_by(
                client_event_id=client_event_id).first():
            client_event_id = f"{client_event_id}:{uuid.uuid4().hex}"
        event = tm.ProductionChangeEvent(
            client_event_id=client_event_id,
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


def clear_changeover(db: Session, user, record_id, remarks=None,
                     expected_version=None):
    """Four-eyes sign-off. RBAC (changeover:clear) in the router."""
    record = _load(db, record_id)
    if record.status in ("CLEARED", "CANCELLED"):
        deny(db, user, "CLEAR", record.id,
             f"status:{record.status}", 409, "CONFLICT",
             f"Changeover is already {record.status}")
    _check_version(db, user, record, "CLEAR", expected_version)
    # Four-eyes covers everyone who prepared the proof: the
    # requester/preparer, the barcode verifier and every proof
    # photo uploader must all differ from the clearer.
    if record.requested_by == user.id:
        deny(db, user, "CLEAR", record.id, "four_eyes_requester",
             403, "FOUR_EYES_VIOLATION",
             "Four-eyes: the requester cannot clear their own "
             "changeover; a second QE/QM must sign off")
    if record.barcode_verified_by == user.id:
        deny(db, user, "CLEAR", record.id,
             "four_eyes_barcode_verifier", 403,
             "FOUR_EYES_VIOLATION",
             "Four-eyes: the barcode verifier cannot clear this "
             "changeover; a second QE/QM must sign off")
    if any(p.uploaded_by == user.id for p in record.photos):
        deny(db, user, "CLEAR", record.id,
             "four_eyes_photo_uploader", 403,
             "FOUR_EYES_VIOLATION",
             "Four-eyes: a proof-photo uploader cannot clear this "
             "changeover; a second QE/QM must sign off")
    # Preparer history from the audit trail: whoever attested the
    # mandatory checks (or verified the barcode, even if a later
    # re-scan overwrote barcode_verified_by) prepared the proof and
    # cannot also be the clearer.
    preparer_actions = {
        action for (action,) in db.query(models.AuditLog.action)
        .filter(models.AuditLog.entity_type
                == "changeover_clearance",
                models.AuditLog.entity_id == record.id,
                models.AuditLog.actor_id == user.id,
                models.AuditLog.action.in_(
                    ("CHANGEOVER_CHECKS_UPDATED",
                     "CHANGEOVER_BARCODE_VERIFIED"))).all()}
    if "CHANGEOVER_CHECKS_UPDATED" in preparer_actions:
        deny(db, user, "CLEAR", record.id,
             "four_eyes_checks_preparer", 403,
             "FOUR_EYES_VIOLATION",
             "Four-eyes: whoever attested the mandatory checks "
             "cannot clear this changeover; a second QE/QM must "
             "sign off")
    if "CHANGEOVER_BARCODE_VERIFIED" in preparer_actions:
        deny(db, user, "CLEAR", record.id,
             "four_eyes_barcode_verifier", 403,
             "FOUR_EYES_VIOLATION",
             "Four-eyes: the barcode verifier cannot clear this "
             "changeover; a second QE/QM must sign off")
    blockers = clear_blockers(record)
    # Legacy cross-clearance photo reuse (upload now rejects it).
    proof_shas = {p.sha256 for p in record.photos if p.sha256}
    if proof_shas and "photos:duplicate_sha" not in blockers:
        reused = (db.query(cm.ChangeoverPhoto)
                  .join(cm.ChangeoverClearance,
                        cm.ChangeoverPhoto.changeover_id
                        == cm.ChangeoverClearance.id)
                  .filter(cm.ChangeoverPhoto.changeover_id
                          != record.id,
                          cm.ChangeoverPhoto.sha256.in_(proof_shas),
                          cm.ChangeoverClearance.status
                          != "CANCELLED")
                  .first())
        if reused is not None:
            blockers.append("photos:duplicate_sha")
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


def block_changeover(db: Session, user, record_id, reason: str,
                     expected_version=None):
    record = _load(db, record_id)
    _ensure_not_frozen(db, user, record, "BLOCK", "blocking")
    _check_version(db, user, record, "BLOCK", expected_version)
    reason = str(reason or "").strip()
    if not reason:
        deny(db, user, "BLOCK", record.id, "reason_required", 422,
             "VALIDATION_ERROR", "Block reason is required",
             {"fields": {"reason": ["required"]}})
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


def unblock_changeover(db: Session, user, record_id, remarks=None,
                       expected_version=None):
    """QE/QM resolves a BLOCKED clearance back to its derived
    status (gates must still be met before clear)."""
    record = _load(db, record_id)
    _check_version(db, user, record, "UNBLOCK", expected_version)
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
                      can_manage=False, expected_version=None):
    record = _load(db, record_id)
    _check_version(db, user, record, "CANCEL", expected_version)
    if record.status == "BLOCKED" and record.requested_by == user.id:
        # A blocked clearance cannot be cancelled away by its
        # requester (even a QE/QM requester); QE/QM disposition
        # (unblock, or cancel by a non-requester manager) only.
        deny(db, user, "CANCEL", record.id,
             "blocked_requester_cancel", 403, "FORBIDDEN",
             "A BLOCKED changeover cannot be cancelled by its "
             "requester; a QE/QM must unblock or disposition it")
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
    """Open clearances blocking the release gate: ANY open changeover
    on the machine blocks, regardless of to-part (part_id unused)."""
    query = (db.query(cm.ChangeoverClearance)
             .filter(cm.ChangeoverClearance.machine_id == machine_id,
                     cm.ChangeoverClearance.status.in_(
                         cm.OPEN_CHANGEOVER_STATUSES)))
    return query.order_by(cm.ChangeoverClearance.created_at).all()
