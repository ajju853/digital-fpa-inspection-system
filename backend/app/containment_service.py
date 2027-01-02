"""Containment / Quarantine service (Phase 2).

Create HOLD -> move location -> dispose (RELEASE / PARTIAL_RELEASE /
REWORK / SCRAP) with four-eyes (holder != releaser), mandatory
remarks, optimistic version lock, append-only custody ledger and
hash-chained audit. Denied disposition/RBAC attempts are audit-logged
(CONTAINMENT_RELEASE_DENIED) and committed BEFORE the 403/409 is
raised, so a probing pattern is visible even though nothing changed.
"""
import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, inspect as sa_inspect, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from . import containment_models as cm
from . import models
from .deps import ApiError
from .schemas import utc_iso
from .security import escape_like
from .services import audit, notify_role

IST = ZoneInfo("Asia/Kolkata")
_TERMINAL = {"RELEASE": "RELEASED", "REWORK": "REWORKED",
             "SCRAP": "SCRAPPED", "PARTIAL_RELEASE": "RELEASED"}
_MOVEMENT_FOR = {"RELEASE": "RELEASE_OUT",
                 "PARTIAL_RELEASE": "RELEASE_OUT",
                 "REWORK": "REWORK_OUT", "SCRAP": "SCRAP_OUT"}


# Numeric(14, 3) columns: 11 integer digits + 3 decimal places.
_QTY_MAX = Decimal("99999999999.999")
_QTY_STEP = Decimal("0.001")


def _qty(value, field="qty", unit=None) -> Decimal:
    """Strict quantity: a real JSON number / int / Decimal only.

    Booleans and numeric strings are rejected (never coerced), the
    value must fit Numeric(14, 3) with at most 3 decimal places
    (no silent rounding), and PCS/BIN quantities must be whole
    numbers (only KG may be fractional)."""
    def invalid(message):
        return ApiError(422, "VALIDATION_ERROR", "Quantity is invalid",
                        {"fields": {field: [message]}})

    if isinstance(value, bool) or value is None \
            or isinstance(value, str):
        raise invalid("must be a number")
    if isinstance(value, Decimal):
        qty = value
    elif isinstance(value, int):
        qty = Decimal(value)
    elif isinstance(value, float):
        # repr-shortest round-trip: 1.005 stays 1.005, 1.0001 stays
        # 1.0001 (and is then rejected for >3dp below).
        qty = Decimal(str(value))
    else:
        raise invalid("must be a number")
    if not qty.is_finite() or abs(qty) > _QTY_MAX:
        raise invalid("out of range")
    try:
        quantized = qty.quantize(_QTY_STEP)
    except InvalidOperation:
        raise invalid("out of range")
    if qty != quantized:
        raise invalid("at most 3 decimal places")
    if unit in ("PCS", "BIN") and qty != qty.to_integral_value():
        raise invalid(f"must be a whole number for {unit}")
    return quantized


def _resolve_qty_alias(payload, primary, alias):
    """Resolve a qty alias pair (qty_initial/qty, qty/qty_released).

    Either name alone works; both present must agree exactly,
    otherwise 422 — never silently prefer one over the other."""
    first = payload.get(primary)
    second = payload.get(alias)
    if first is not None and second is not None:
        if _qty(first, primary) != _qty(second, alias):
            raise ApiError(
                422, "VALIDATION_ERROR",
                f"{primary} and {alias} conflict",
                {"fields": {primary: [f"conflicts with {alias}"],
                            alias: [f"conflicts with {primary}"]}})
        return first
    return first if first is not None else second


def _photo_key(value):
    """Validate a client-supplied photo object key.

    Only plain relative keys (``containment/2026/abc.jpg``) are
    accepted: no absolute paths, drive/scheme colons, backslashes,
    ``.``/``..``/empty segments, query/fragment, whitespace/control
    characters, or percent-encoded traversal — the key must never
    be usable to escape the storage root downstream."""
    if value is None:
        return None
    def invalid():
        return ApiError(422, "VALIDATION_ERROR", "photo_key is invalid",
                        {"fields": {"photo_key": ["invalid key"]}})
    if not isinstance(value, str):
        raise invalid()
    key = value.strip()
    if not key:
        return None
    if len(key) > 512 or key != value \
            or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127
                   for ch in key) \
            or "\\" in key or ":" in key or "?" in key or "#" in key \
            or key.startswith("/"):
        raise invalid()
    if any(segment in ("", ".", "..") for segment in key.split("/")):
        raise invalid()
    decoded = unquote(key)
    if decoded != key and (
            "\\" in decoded or decoded.startswith("/")
            or any(segment in ("", ".", "..")
                   for segment in decoded.split("/"))):
        raise invalid()
    return key


def _require_event_version(payload):
    """Move/dispose require client_event_id + expected_version:
    idempotency identity and the optimistic-lock token are both
    mandatory, never optional."""
    raw_event = payload.get("client_event_id")
    if not isinstance(raw_event, str) or not raw_event.strip():
        raise ApiError(422, "VALIDATION_ERROR",
                       "client_event_id is required",
                       {"fields": {"client_event_id": ["required"]}})
    client_event_id = _clean(raw_event, "client_event_id",
                             max_length=128)
    expected = payload.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int) \
            or expected < 1:
        raise ApiError(422, "VALIDATION_ERROR",
                       "expected_version is required",
                       {"fields": {"expected_version": [
                           "required integer >= 1"]}})
    return client_event_id, expected


def _hold_in_event_id(client_event_id: str) -> str:
    """HOLD_IN movement identity for a create event.

    Hashing (instead of truncating the client id to fit
    ``:hold-in``) keeps long client_event_ids that share a prefix
    from colliding on the movement unique constraint."""
    digest = hashlib.sha256(client_event_id.encode("utf-8")).hexdigest()
    return f"hold-in:{digest}"


def _num(value) -> float:
    return float(Decimal(str(value)))


def _clean(value, field, required=True, max_length=2000):
    text_value = str(value or "").strip()
    if required and not text_value:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is required",
                       {"fields": {field: ["required"]}})
    if len(text_value) > max_length:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is too long",
                       {"fields": {field: ["too long"]}})
    return text_value or None


def record_out(record: cm.QuarantineRecord, movements=None) -> dict:
    now = datetime.now(timezone.utc)
    created = record.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    age_hours = (round((now - created).total_seconds() / 3600, 2)
                 if created else None)
    out = {
        "id": str(record.id),
        "hold_tag_no": record.hold_tag_no,
        "client_event_id": record.client_event_id,
        "inspection_id": (str(record.inspection_id)
                          if record.inspection_id else None),
        "inspection_number": (record.inspection.inspection_number
                              if record.inspection else None),
        "ncr_id": str(record.ncr_id) if record.ncr_id else None,
        "machine_id": (str(record.machine_id)
                       if record.machine_id else None),
        "material_batch_id": (str(record.material_batch_id)
                              if getattr(record, "material_batch_id",
                                         None) else None),
        "source_type": getattr(record, "source_type", None)
                       or "MANUAL",
        "machine_code": record.machine.code if record.machine else None,
        "machine_name": record.machine.name if record.machine else None,
        "area_id": str(record.area_id) if record.area_id else None,
        "area_code": record.area.code if record.area else None,
        "part_id": str(record.part_id),
        "part_number": record.part.part_number if record.part else None,
        "part_revision_id": (str(record.part_revision_id)
                             if record.part_revision_id else None),
        "revision_code": (record.part_revision.revision_code
                          if record.part_revision else None),
        "batch_lot": record.batch_lot,
        "material_lot": record.material_lot,
        "supplier_lot": record.supplier_lot,
        "internal_barcode": record.internal_barcode,
        "external_barcode": record.external_barcode,
        "bin_card_barcode": record.bin_card_barcode,
        "qty_initial": _num(record.qty_initial),
        "qty_remaining": _num(record.qty_remaining),
        "qty_unit": record.qty_unit,
        "status": record.status,
        "is_open": record.status in cm.OPEN_QUARANTINE_STATUSES,
        "current_location": record.current_location,
        "reason": record.reason,
        "held_by": str(record.held_by),
        "held_by_name": (record.held_by_user.full_name
                         if record.held_by_user else None),
        "released_by": (str(record.released_by)
                        if record.released_by else None),
        "released_by_name": (record.released_by_user.full_name
                             if record.released_by_user else None),
        "released_at": utc_iso(record.released_at),
        "release_remarks": record.release_remarks,
        "disposition": record.disposition,
        "age_hours": age_hours,
        "aging_over_24h": bool(
            record.status in cm.OPEN_QUARANTINE_STATUSES
            and age_hours is not None and age_hours > 24),
        "version": record.version,
        "created_at": utc_iso(record.created_at),
        "updated_at": utc_iso(record.updated_at),
    }
    if movements is not None:
        out["movements"] = [movement_out(m) for m in movements]
    return out


def movement_out(movement: cm.QuarantineMovement) -> dict:
    return {
        "id": str(movement.id),
        "quarantine_id": str(movement.quarantine_id),
        "movement_type": movement.movement_type,
        "qty_delta": _num(movement.qty_delta),
        "qty_after": _num(movement.qty_after),
        "from_location": movement.from_location,
        "to_location": movement.to_location,
        "remarks": movement.remarks,
        "photo_key": movement.photo_key,
        "performed_by": str(movement.performed_by),
        "performed_by_name": (movement.performed_by_user.full_name
                              if movement.performed_by_user else None),
        "verified_by": (str(movement.verified_by)
                        if movement.verified_by else None),
        "created_at": utc_iso(movement.created_at),
    }


def _load(db: Session, record_id):
    return (db.query(cm.QuarantineRecord)
            .options(joinedload(cm.QuarantineRecord.machine),
                     joinedload(cm.QuarantineRecord.area),
                     joinedload(cm.QuarantineRecord.part),
                     joinedload(cm.QuarantineRecord.part_revision),
                     joinedload(cm.QuarantineRecord.inspection),
                     joinedload(cm.QuarantineRecord.held_by_user),
                     joinedload(cm.QuarantineRecord.released_by_user))
            .filter(cm.QuarantineRecord.id == record_id).first())


def get_record(db: Session, record_id) -> cm.QuarantineRecord:
    record = _load(db, record_id)
    if record is None:
        raise ApiError(404, "NOT_FOUND", "Quarantine record not found")
    return record


def list_records(db: Session, *, status=None, area_id=None,
                 machine_id=None, part_id=None, batch_lot=None,
                 aging_over_24h=False, q=None, page=1, page_size=50):
    query = (db.query(cm.QuarantineRecord)
             .options(joinedload(cm.QuarantineRecord.machine),
                      joinedload(cm.QuarantineRecord.area),
                      joinedload(cm.QuarantineRecord.part),
                      joinedload(cm.QuarantineRecord.part_revision),
                      joinedload(cm.QuarantineRecord.inspection),
                      joinedload(cm.QuarantineRecord.held_by_user),
                      joinedload(cm.QuarantineRecord.released_by_user)))
    if status:
        statuses = [s.strip().upper() for s in str(status).split(",")
                    if s.strip()]
        unknown = [s for s in statuses
                   if s not in cm.QUARANTINE_STATUSES]
        if unknown:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown status: {unknown[0]}",
                           {"fields": {"status": ["unknown"]}})
        query = query.filter(cm.QuarantineRecord.status.in_(statuses))
    if area_id:
        query = query.filter(cm.QuarantineRecord.area_id == area_id)
    if machine_id:
        query = query.filter(cm.QuarantineRecord.machine_id == machine_id)
    if part_id:
        query = query.filter(cm.QuarantineRecord.part_id == part_id)
    if batch_lot:
        query = query.filter(
            func.lower(cm.QuarantineRecord.batch_lot)
            == str(batch_lot).strip().lower())
    if aging_over_24h:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        query = query.filter(
            cm.QuarantineRecord.status.in_(cm.OPEN_QUARANTINE_STATUSES),
            cm.QuarantineRecord.created_at < cutoff)
    if q:
        # Escape LIKE wildcards (SEC-FPA-033 twin): q=% must match a
        # literal %, never dump every hold; q=_ is not a pattern.
        like = f"%{escape_like(str(q).strip())}%"
        query = query.filter(
            (cm.QuarantineRecord.hold_tag_no.ilike(like, escape="\\"))
            | (cm.QuarantineRecord.batch_lot.ilike(like, escape="\\"))
            | (cm.QuarantineRecord.current_location.ilike(
                like, escape="\\")))
    total = query.count()
    rows = (query.order_by(cm.QuarantineRecord.created_at.desc(),
                           cm.QuarantineRecord.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [record_out(r) for r in rows], "total": total,
            "page": page, "page_size": page_size,
            "summary": summary(db)}


def summary(db: Session) -> dict:
    # SQL aggregates only: loading every open hold ORM row to
    # count/sum in Python cost ~277ms CPU at 3000 holds (load test).
    # created_at is NOT NULL and stored UTC, so the aging cutoff
    # compares in SQL exactly as the old aware-datetime check did
    # (same pattern as list_records' aging_over_24h filter).
    now = datetime.now(timezone.utc)
    open_holds, qty_held, aging = (
        db.query(
            func.count(cm.QuarantineRecord.id),
            func.coalesce(
                func.sum(cm.QuarantineRecord.qty_remaining), 0),
            func.coalesce(func.sum(case(
                (cm.QuarantineRecord.created_at
                 < now - timedelta(hours=24), 1), else_=0)), 0))
        .filter(cm.QuarantineRecord.status.in_(
            cm.OPEN_QUARANTINE_STATUSES)).one())
    released_7d = (db.query(func.count(cm.QuarantineRecord.id))
                   .filter(cm.QuarantineRecord.released_at.isnot(None),
                           cm.QuarantineRecord.released_at
                           >= now - timedelta(days=7)).scalar() or 0)
    return {
        "open_holds": int(open_holds),
        "qty_held": _num(qty_held),
        "aging_over_24h": int(aging),
        "released_7d": int(released_7d),
    }


def _next_hold_tag(db: Session) -> str:
    year = datetime.now(IST).year
    prefix = f"HLD-{year}-"
    tags = (db.query(cm.QuarantineRecord.hold_tag_no)
            .filter(cm.QuarantineRecord.hold_tag_no.like(f"{prefix}%"))
            .all())
    highest = 0
    for (tag,) in tags:
        match = re.fullmatch(r"HLD-\d{4}-(\d+)", tag or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1:04d}"


def deny(db: Session, user, action: str, record_id, reason: str,
         status_code: int, code: str, message: str, details=None):
    """Audit-log a denied containment attempt, commit, then raise."""
    audit(db, user, "CONTAINMENT_RELEASE_DENIED", "quarantine_record",
          record_id,
          after={"attempted_action": action, "reason": reason,
                 "status_code": status_code})
    db.commit()
    raise ApiError(status_code, code, message, details or {})


def _check_create_replay(db, user, existing, payload, raw_qty):
    """Scoped create replay, mirroring move/dispose: a known
    client_event_id is a duplicate success ONLY for the same actor
    re-sending the same hold. A different actor, or any provided
    field that disagrees with the recorded hold, is a 409 (audited)
    — never a false success handing back somebody else's hold.
    Omitted fields are not compared (inspection-prefill creates
    legitimately omit machine/part/batch)."""
    def mismatch():
        deny(db, user, "CREATE", existing.id, "client_event_mismatch",
             409, "CONFLICT",
             "client_event_id was already used for a different "
             "actor or payload")
    if existing.held_by != user.id:
        mismatch()
    for field in ("inspection_id", "ncr_id", "machine_id", "area_id",
                  "part_id", "part_revision_id"):
        provided = payload.get(field)
        if provided is not None \
                and str(provided) != str(getattr(existing, field)):
            mismatch()
    for field in ("batch_lot", "material_lot", "supplier_lot",
                  "internal_barcode", "external_barcode",
                  "bin_card_barcode"):
        provided = payload.get(field)
        if provided is not None and str(provided).strip().casefold() \
                != str(getattr(existing, field) or "").strip().casefold():
            mismatch()
    location = payload.get("current_location") or payload.get("location")
    if location is not None:
        # Compare with the original HOLD_IN location, not the current
        # one — the hold may legitimately have been moved since.
        hold_in = (db.query(cm.QuarantineMovement)
                   .filter_by(quarantine_id=existing.id,
                              movement_type="HOLD_IN").first())
        original = hold_in.to_location if hold_in else \
            existing.current_location
        if str(location).strip() != original:
            mismatch()
    if payload.get("reason") is not None \
            and str(payload["reason"]).strip() != existing.reason:
        mismatch()
    unit = payload.get("qty_unit")
    if unit is not None and str(unit).strip().upper() != existing.qty_unit:
        mismatch()
    if raw_qty is not None:
        try:
            qty = _qty(raw_qty, "qty_initial", unit=existing.qty_unit)
        except ApiError:
            mismatch()
        if qty != Decimal(str(existing.qty_initial)):
            mismatch()


def create_hold(db: Session, user, payload: dict):
    """Returns (record, replayed). Caller commits."""
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", max_length=128)
    # qty_initial/qty alias: resolve (and 422 on conflict) before
    # the replay check so a conflicting payload never false-succeeds.
    raw_qty = _resolve_qty_alias(payload, "qty_initial", "qty")
    existing = (db.query(cm.QuarantineRecord)
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        _check_create_replay(db, user, existing, payload, raw_qty)
        return _load(db, existing.id), True

    inspection = None
    if payload.get("inspection_id"):
        inspection = (db.query(models.Inspection)
                      .options(joinedload(models.Inspection.part_revision),
                               joinedload(models.Inspection.barcodes))
                      .filter(models.Inspection.id
                              == payload["inspection_id"]).first())
        if inspection is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Inspection not found",
                           {"fields": {"inspection_id": ["not found"]}})

    machine_id = payload.get("machine_id") or (
        inspection.machine_id if inspection else None)
    if not machine_id:
        raise ApiError(422, "VALIDATION_ERROR", "machine_id is required",
                       {"fields": {"machine_id": ["required"]}})
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if machine is None:
        raise ApiError(422, "VALIDATION_ERROR", "Machine not found",
                       {"fields": {"machine_id": ["not found"]}})
    if inspection is not None and inspection.machine_id != machine.id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "inspection_id belongs to a different machine",
                       {"fields": {"inspection_id": ["machine mismatch"]}})
    area_id = payload.get("area_id") or machine.area_id
    if area_id != machine.area_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "area_id does not match the machine's area",
                       {"fields": {"area_id": ["machine area mismatch"]}})

    revision = None
    revision_id = payload.get("part_revision_id") or (
        inspection.part_revision_id if inspection else None)
    if revision_id:
        revision = (db.query(models.PartRevision)
                    .filter(models.PartRevision.id == revision_id).first())
        if revision is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Part revision not found",
                           {"fields": {"part_revision_id": ["not found"]}})
    part_id = payload.get("part_id") or (revision.part_id if revision
                                         else None)
    if not part_id:
        raise ApiError(422, "VALIDATION_ERROR", "part_id is required",
                       {"fields": {"part_id": ["required"]}})
    part = (db.query(models.Part)
            .filter(models.Part.id == part_id,
                    models.Part.deleted_at.is_(None)).first())
    if part is None:
        raise ApiError(422, "VALIDATION_ERROR", "Part not found",
                       {"fields": {"part_id": ["not found"]}})
    if revision is not None and revision.part_id != part.id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "part_id does not match part_revision_id",
                       {"fields": {"part_id": ["revision mismatch"]}})
    if inspection is not None:
        # The hold must stay scoped to the source inspection's gate
        # key (like the machine/batch checks): overriding part or
        # revision would file the hold where the release gate for
        # the inspection's part+revision never sees it.
        if revision is not None \
                and revision.id != inspection.part_revision_id:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "part_revision_id does not match the inspection revision",
                {"fields": {"part_revision_id": ["inspection mismatch"]}})
        if inspection.part_revision is not None \
                and part.id != inspection.part_revision.part_id:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "part_id does not match the inspection part",
                {"fields": {"part_id": ["inspection mismatch"]}})

    # Lot/batch traceability is mandatory: payload wins, else the
    # source inspection's batch_lot; neither -> 422, never a hold
    # the release gate cannot scope.
    batch_lot = _clean(payload.get("batch_lot")
                       or (inspection.batch_lot if inspection else None),
                       "batch_lot", max_length=128)
    if (inspection is not None and inspection.batch_lot
            and batch_lot.casefold()
            != inspection.batch_lot.strip().casefold()):
        raise ApiError(422, "VALIDATION_ERROR",
                       "batch_lot does not match the inspection batch/lot",
                       {"fields": {"batch_lot": ["inspection mismatch"]}})

    qty_unit = str(payload.get("qty_unit") or "PCS").strip().upper()
    if qty_unit not in cm.QTY_UNITS:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown qty_unit",
                       {"fields": {"qty_unit": ["PCS, KG or BIN"]}})
    qty = _qty(raw_qty, "qty_initial", unit=qty_unit)
    if qty <= 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       "qty_initial must be greater than zero",
                       {"fields": {"qty_initial": ["must be > 0"]}})
    location = _clean(payload.get("current_location")
                      or payload.get("location"), "current_location",
                      max_length=255)
    reason = _clean(payload.get("reason"), "reason")

    barcodes = {}
    if inspection is not None:
        for row in inspection.barcodes or []:
            barcodes[row.barcode_type] = row.value

    linked_ncr = None
    if payload.get("ncr_id"):
        from . import ncr_models as nm
        linked_ncr = db.get(nm.NcrRecord, payload["ncr_id"])
        if linked_ncr is None:
            raise ApiError(422, "VALIDATION_ERROR", "NCR not found",
                           {"fields": {"ncr_id": ["not found"]}})
        if linked_ncr.status != "OPEN":
            # A closed NCR cannot take a new hold: the link would
            # claim containment under a finished record and the
            # open-NCR release block would never apply.
            raise ApiError(409, "CONFLICT",
                           f"{linked_ncr.ncr_number} is "
                           f"{linked_ncr.status}; a new hold "
                           "needs an open NCR",
                           {"fields": {"ncr_id": ["ncr closed"]}})
        if linked_ncr.quarantine_id is not None:
            raise ApiError(409, "CONFLICT",
                           f"{linked_ncr.ncr_number} is already "
                           "linked to another quarantine hold",
                           {"fields": {"ncr_id": ["already linked"]}})
        # Scope match: the hold must describe the same machine /
        # part / revision / batch as the NCR it claims containment
        # under (SCARs have no machine; null fields don't mismatch).
        scope_errors = []
        if linked_ncr.machine_id and linked_ncr.machine_id != machine.id:
            scope_errors.append("machine mismatch")
        if linked_ncr.part_id != part.id:
            scope_errors.append("part mismatch")
        if linked_ncr.part_revision_id and revision is not None \
                and linked_ncr.part_revision_id != revision.id:
            scope_errors.append("revision mismatch")
        hold_material_id = (inspection.material_batch_id
                            if inspection else None)
        if linked_ncr.material_batch_id and hold_material_id \
                and linked_ncr.material_batch_id != hold_material_id:
            scope_errors.append("material lot mismatch")
        if linked_ncr.inspection_id:
            ncr_insp = db.get(models.Inspection,
                              linked_ncr.inspection_id)
            if ncr_insp is not None and ncr_insp.batch_lot \
                    and batch_lot.casefold() != \
                    ncr_insp.batch_lot.strip().casefold():
                scope_errors.append("batch/lot mismatch")
        if scope_errors:
            raise ApiError(422, "VALIDATION_ERROR",
                           "ncr_id scope does not match this hold: "
                           + ", ".join(scope_errors),
                           {"fields": {"ncr_id": scope_errors}})
    record = None
    for _attempt in range(5):
        record = cm.QuarantineRecord(
            hold_tag_no=_next_hold_tag(db),
            client_event_id=client_event_id,
            inspection_id=inspection.id if inspection else None,
            # Carry the source inspection's material lot (or the
            # linked NCR's) so genealogy/recall and material-scoped
            # gates see this hold; manual holds by lot code keep
            # material_batch_id NULL and match by code instead.
            material_batch_id=(
                inspection.material_batch_id if inspection
                and inspection.material_batch_id else
                linked_ncr.material_batch_id if linked_ncr else None),
            ncr_id=payload.get("ncr_id"),
            machine_id=machine.id, area_id=machine.area_id,
            part_id=part.id,
            part_revision_id=revision.id if revision else None,
            batch_lot=batch_lot,
            material_lot=_clean(payload.get("material_lot"),
                                "material_lot", required=False,
                                max_length=128),
            supplier_lot=_clean(payload.get("supplier_lot"),
                                "supplier_lot", required=False,
                                max_length=128),
            internal_barcode=_clean(
                payload.get("internal_barcode")
                or barcodes.get("INTERNAL"),
                "internal_barcode", required=False, max_length=128),
            external_barcode=_clean(
                payload.get("external_barcode")
                or barcodes.get("EXTERNAL"),
                "external_barcode", required=False, max_length=128),
            bin_card_barcode=_clean(
                payload.get("bin_card_barcode")
                or barcodes.get("BIN_CARD"),
                "bin_card_barcode", required=False, max_length=128),
            qty_initial=qty, qty_remaining=qty, qty_unit=qty_unit,
            status="HOLD", current_location=location, reason=reason,
            held_by=user.id, version=1)
        try:
            with db.begin_nested():
                db.add(record)
                db.flush()
            break
        except IntegrityError:
            # Concurrent create: either the same client_event_id won
            # (replay) or the hold-tag sequence collided (retry).
            db.expunge(record)
            winner = (db.query(cm.QuarantineRecord)
                      .filter_by(client_event_id=client_event_id).first())
            if winner is not None:
                _check_create_replay(db, user, winner, payload, raw_qty)
                return _load(db, winner.id), True
            record = None
    if record is None:
        raise ApiError(409, "CONFLICT",
                       "Could not allocate a hold tag; retry")

    if linked_ncr is not None and linked_ncr.quarantine_id is None:
        linked_ncr.quarantine_id = record.id
        linked_ncr.version += 1
    db.add(cm.QuarantineMovement(
        quarantine_id=record.id, movement_type="HOLD_IN",
        qty_delta=qty, qty_after=qty, from_location=None,
        to_location=location, remarks=reason,
        client_event_id=_hold_in_event_id(client_event_id),
        performed_by=user.id))
    db.flush()
    audit(db, user, "QUARANTINE_CREATED", "quarantine_record", record.id,
          after={"hold_tag_no": record.hold_tag_no,
                 "machine_id": str(machine.id),
                 "part_id": str(part.id), "batch_lot": batch_lot,
                 "qty_initial": _num(qty), "qty_unit": qty_unit,
                 "inspection_id": (str(inspection.id)
                                   if inspection else None)})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "QUARANTINE_CREATED",
            f"Quarantine hold {record.hold_tag_no}",
            f"{_num(qty)} {qty_unit} of batch/lot {batch_lot} held at "
            f"{location} ({machine.code}). Release needs a different "
            "QE/QM (four-eyes).",
            entity_type="quarantine_record", entity_id=record.id,
            dedupe_prefix=f"quarantine-created:{record.id}:{role}",
            exclude_user_id=user.id)
    return _load(db, record.id), False


def auto_hold_for_rejected_inspection(db: Session, user, inspection,
                                      trigger: str):
    """PDF 11.1: NG/Reject -> sambandhit batch hold par.

    Idempotent auto-containment when an inspection becomes
    REJECTED (submit auto-reject or QE/QM REJECT_CONFIRM; patrol
    inspections share the submit path). Returns the hold, or None
    when not REJECTED / a hold already exists for this inspection
    (manual hold, earlier auto-hold, replay, re-reject after
    escalate — never a second hold for the same inspection).
    Caller commits (same transaction as the status change).

    Quantity: Inspection carries no quantity field and
    quarantine_records CHECKs qty_initial > 0, so an honest 0 is
    impossible in the current schema. The hold is created at the
    1 PCS minimum with the unknown-quantity caveat spelled out in
    the reason/ledger/audit — QE must confirm the actual held
    quantity; the hold's job is to block the batch/lot, not to
    invent a count.
    """
    if inspection is None or inspection.status != "REJECTED":
        return None
    existing = (db.query(cm.QuarantineRecord)
                .filter_by(inspection_id=inspection.id).first())
    if existing is not None:
        return None
    client_event_id = f"auto-ng:{inspection.id}"
    existing = (db.query(cm.QuarantineRecord)
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        return None
    revision = inspection.part_revision or db.get(
        models.PartRevision, inspection.part_revision_id)
    if revision is None:
        return None
    batch_lot = (inspection.batch_lot or "").strip()
    material_lot = None
    if inspection.material_batch_id:
        from . import sqm_models as sm
        batch = db.get(sm.MaterialBatch, inspection.material_batch_id)
        if batch is not None:
            material_lot = batch.internal_lot_code
            batch_lot = batch_lot or batch.internal_lot_code
    if not batch_lot:
        # Patrol/changeover records may carry no batch/lot; scope
        # the hold to the inspection itself rather than skipping
        # containment (batch_lot is NOT NULL by design).
        batch_lot = (f"INSPECTION-{inspection.inspection_number}"
                     if inspection.inspection_number
                     else f"INSPECTION-{inspection.id}")
    barcodes = {row.barcode_type: row.value
                for row in (inspection.barcodes or [])}
    machine = inspection.machine or db.get(
        models.Machine, inspection.machine_id)
    location = ("Quarantine hold area (auto-hold on NG/Reject; "
                "confirm physical location)")
    reason = (
        f"Auto-hold (PDF 11.1): inspection "
        f"{inspection.inspection_number or inspection.id} REJECTED "
        f"via {trigger}; batch/lot {batch_lot} held pending Quality "
        "disposition. Held quantity is NOT recorded on the "
        "inspection, so qty is the 1 PCS schema minimum "
        "(qty_initial > 0) — QE to confirm actual held quantity "
        "before disposition.")
    qty = Decimal("1")
    record = None
    for _attempt in range(5):
        record = cm.QuarantineRecord(
            hold_tag_no=_next_hold_tag(db),
            client_event_id=client_event_id,
            inspection_id=inspection.id,
            material_batch_id=inspection.material_batch_id,
            machine_id=inspection.machine_id,
            area_id=inspection.area_id,
            part_id=revision.part_id,
            part_revision_id=revision.id,
            batch_lot=batch_lot[:128],
            material_lot=material_lot,
            internal_barcode=barcodes.get("INTERNAL"),
            external_barcode=barcodes.get("EXTERNAL"),
            bin_card_barcode=barcodes.get("BIN_CARD"),
            qty_initial=qty, qty_remaining=qty, qty_unit="PCS",
            status="HOLD", current_location=location, reason=reason,
            held_by=user.id, version=1)
        try:
            with db.begin_nested():
                db.add(record)
                db.flush()
            break
        except IntegrityError:
            db.expunge(record)
            winner = (db.query(cm.QuarantineRecord)
                      .filter_by(client_event_id=client_event_id).first())
            if winner is not None:
                return None  # concurrent auto/manual hold won
            record = None  # hold-tag collision: retry
    if record is None:
        raise ApiError(409, "CONFLICT",
                       "Could not allocate a hold tag; retry")
    db.add(cm.QuarantineMovement(
        quarantine_id=record.id, movement_type="HOLD_IN",
        qty_delta=qty, qty_after=qty, from_location=None,
        to_location=location, remarks=reason,
        client_event_id=_hold_in_event_id(client_event_id),
        performed_by=user.id))
    db.flush()
    audit(db, user, "QUARANTINE_CREATED", "quarantine_record",
          record.id,
          after={"hold_tag_no": record.hold_tag_no, "auto": True,
                 "trigger": trigger,
                 "inspection_id": str(inspection.id),
                 "inspection_number": inspection.inspection_number,
                 "machine_id": str(inspection.machine_id),
                 "part_id": str(revision.part_id),
                 "batch_lot": batch_lot,
                 "material_batch_id": (
                     str(inspection.material_batch_id)
                     if inspection.material_batch_id else None),
                 "qty_initial": _num(qty), "qty_unit": "PCS",
                 "qty_unknown": True})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "QUARANTINE_CREATED",
            f"Auto-hold {record.hold_tag_no} (NG/Reject)",
            f"Inspection {inspection.inspection_number or ''} "
            f"REJECTED; batch/lot {batch_lot} auto-held"
            f"{' at ' + machine.code if machine else ''}. "
            "Confirm held quantity; release needs a different "
            "QE/QM (four-eyes).",
            entity_type="quarantine_record", entity_id=record.id,
            dedupe_prefix=f"quarantine-auto:{record.id}:{role}",
            exclude_user_id=user.id)
    return record


def _movement_replay(db: Session, client_event_id):
    if not client_event_id:
        return None
    return (db.query(cm.QuarantineMovement)
            .filter_by(client_event_id=client_event_id).first())


def _check_movement_replay(db, user, record, client_event_id, action,
                           movement_type, payload_matches):
    """Scoped idempotent replay.

    A known client_event_id is a duplicate success ONLY for the
    exact same record + action (movement type) + actor + payload
    it originally recorded. Any mismatch is a 409 (audited via
    deny) before any false success — reusing an event id on
    another hold, for another disposition, by another person, or
    with different qty/location/remarks/photo never replays.
    Returns True when this request is an exact replay."""
    movement = _movement_replay(db, client_event_id)
    if movement is None:
        return False
    if movement.quarantine_id != record.id \
            or movement.movement_type != movement_type \
            or movement.performed_by != user.id \
            or not payload_matches(movement):
        deny(db, user, action, record.id, "client_event_mismatch",
             409, "CONFLICT",
             "client_event_id was already used for a different "
             "record, action, actor or payload")
    return True


def _claim(db: Session, record, expected, values) -> bool:
    """Atomic conditional-UPDATE claim (load-test P0 race fix,
    mirroring the review claim in routers_inspections.py).

    The status/version checks above are check-then-act: 10
    concurrent RELEASE-all with the same expected_version produced
    up to 9 winners and destroyed the custody ledger. This UPDATE
    only lands while the row is still open at the expected
    version, so exactly one concurrent move/dispose wins; the
    movement insert and audit then happen in the same transaction
    after the claim. Returns False when another transaction won —
    the caller rolls back, re-checks same-event replay, and
    otherwise answers the audited 409 stale-version denial."""
    claimed = db.execute(
        update(cm.QuarantineRecord)
        .where(cm.QuarantineRecord.id == record.id,
               cm.QuarantineRecord.version == expected,
               cm.QuarantineRecord.status.in_(
                   cm.OPEN_QUARANTINE_STATUSES))
        .values(version=expected + 1,
                updated_at=datetime.now(timezone.utc), **values)
        .execution_options(synchronize_session=False))
    return claimed.rowcount == 1


def move_hold(db: Session, user, record_id, payload: dict):
    record = get_record(db, record_id)
    client_event_id, expected = _require_event_version(payload)
    to_location = _clean(payload.get("to_location")
                         or payload.get("current_location"),
                         "to_location", required=False, max_length=255)
    remarks = _clean(payload.get("remarks"), "remarks", required=False)
    photo_key = _photo_key(payload.get("photo_key"))
    if _check_movement_replay(
            db, user, record, client_event_id, "MOVE", "MOVE_LOCATION",
            lambda m: m.to_location == to_location
            and m.remarks == remarks and m.photo_key == photo_key):
        return record, True
    if record.status not in cm.OPEN_QUARANTINE_STATUSES:
        deny(db, user, "MOVE", record.id, "record_closed", 409,
             "CONFLICT",
             f"Hold {record.hold_tag_no} is {record.status}; "
             "it cannot be moved")
    if expected != record.version:
        deny(db, user, "MOVE", record.id, "version_conflict", 409,
             "CONFLICT", "Record changed since it was loaded; reload",
             {"current_version": record.version})
    if not to_location:
        raise ApiError(422, "VALIDATION_ERROR",
                       "to_location is required",
                       {"fields": {"to_location": ["required"]}})
    if to_location.casefold() == record.current_location.casefold():
        raise ApiError(422, "VALIDATION_ERROR",
                       "to_location is the current location",
                       {"fields": {"to_location": ["unchanged"]}})
    from_location = record.current_location
    remaining = Decimal(str(record.qty_remaining))
    if not _claim(db, record, expected,
                  {"current_location": to_location}):
        db.rollback()
        record = get_record(db, record_id)
        if _check_movement_replay(
                db, user, record, client_event_id, "MOVE",
                "MOVE_LOCATION",
                lambda m: m.to_location == to_location
                and m.remarks == remarks and m.photo_key == photo_key):
            return record, True
        deny(db, user, "MOVE", record.id, "version_conflict", 409,
             "CONFLICT", "Record changed since it was loaded; reload",
             {"current_version": record.version})
    # The claim updated the row behind the ORM object; expire so
    # the response/audit read the claimed state, never stale attrs.
    db.expire(record)
    db.add(cm.QuarantineMovement(
        quarantine_id=record.id, movement_type="MOVE_LOCATION",
        qty_delta=Decimal("0"), qty_after=remaining,
        from_location=from_location, to_location=to_location,
        remarks=remarks, photo_key=photo_key,
        client_event_id=client_event_id, performed_by=user.id))
    try:
        db.flush()
    except IntegrityError:
        # Concurrent identical move won the unique constraint:
        # roll back our copy and answer as scoped replay / 409.
        db.rollback()
        record = get_record(db, record_id)
        if _check_movement_replay(
                db, user, record, client_event_id, "MOVE",
                "MOVE_LOCATION",
                lambda m: m.to_location == to_location
                and m.remarks == remarks and m.photo_key == photo_key):
            return record, True
        raise ApiError(409, "CONFLICT",
                       "Concurrent move conflict; reload and retry")
    audit(db, user, "QUARANTINE_MOVED", "quarantine_record", record.id,
          before={"current_location": from_location},
          after={"current_location": to_location,
                 "hold_tag_no": record.hold_tag_no})
    return _load(db, record.id), False


def open_ncr_blocks(db: Session, record: cm.QuarantineRecord) -> bool:
    """Real open-NCR block (Phase 3): a linked NCR that is still
    OPEN blocks RELEASE / PARTIAL_RELEASE disposition of the hold
    (REWORK/SCRAP stay allowed per policy — destroying/reworking
    NG material is not a release). The link is checked both ways:
    quarantine_records.ncr_id (FK) and ncr_records.quarantine_id,
    so a hold linked from either side is protected."""
    from . import ncr_models as nm
    query = db.query(nm.NcrRecord.id).filter(
        nm.NcrRecord.status == "OPEN",
        (nm.NcrRecord.quarantine_id == record.id)
        | ((nm.NcrRecord.id == record.ncr_id)
           if record.ncr_id else False))
    return db.query(query.exists()).scalar() is True


def iqc_reject_release_blocked(db: Session,
                               record: cm.QuarantineRecord) -> bool:
    """IQC_REJECT holds must not be RELEASEd back to production
    while the lot is still rejected: release is allowed only once
    the material batch has been accepted/released at IQC, or a
    linked SCAR (by hold, by ncr_id, or by material batch — a
    batch-issued SCAR may carry no quarantine link) is CLOSED
    with no other SCAR still OPEN. No batch and no resolved SCAR
    fails closed. REWORK/SCRAP are not releases and stay allowed,
    mirroring the open-NCR policy."""
    if getattr(record, "source_type", None) != "IQC_REJECT":
        return False
    from . import ncr_models as nm
    from . import sqm_models as sm
    if record.material_batch_id:
        batch = db.get(sm.MaterialBatch, record.material_batch_id)
        if batch is not None and batch.iqc_status in (
                "ACCEPTED", "RELEASED"):
            return False
    scar_link = (nm.NcrRecord.quarantine_id == record.id)
    if record.ncr_id:
        scar_link = scar_link | (nm.NcrRecord.id == record.ncr_id)
    if record.material_batch_id:
        scar_link = scar_link | (
            nm.NcrRecord.material_batch_id == record.material_batch_id)
    statuses = [row[0] for row in db.query(nm.NcrRecord.status).filter(
        nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR", scar_link).all()]
    if "CLOSED" in statuses and "OPEN" not in statuses:
        return False
    return True


def _sync_material_batch(db, record, disposition, qty) -> None:
    """Keep MaterialBatch qty buckets/status in step with a
    quarantine disposition of its lot: RELEASE/PARTIAL_RELEASE
    quarantined->available, SCRAP ->consumed, REWORK ->available
    (reworked material returns to stock), RETURN ->returned.
    Only quantity actually in the quarantined bucket moves out of
    it; any remainder (manual hold of already-available stock)
    moves out of available for scrap/rework/return, so the
    received = available+quarantined+consumed+returned balance
    always holds."""
    if not record.material_batch_id:
        return
    from . import sqm_models as sm
    batch = db.get(sm.MaterialBatch, record.material_batch_id)
    if batch is None:
        return
    unit_map = {"NOS": "PCS", "PCS": "PCS", "KG": "KG", "BIN": "BIN"}
    if unit_map.get((batch.unit or "").upper()) != record.qty_unit:
        return  # incompatible units: never corrupt the buckets
    qty = Decimal(str(qty))
    quarantined = Decimal(str(batch.qty_quarantined))
    available = Decimal(str(batch.qty_available))
    from_quarantined = min(qty, quarantined)
    remainder = qty - from_quarantined
    if disposition in ("RELEASE", "PARTIAL_RELEASE"):
        batch.qty_quarantined = quarantined - from_quarantined
        batch.qty_available = available + from_quarantined
    else:
        from_available = min(remainder, available)
        moved = from_quarantined + from_available
        batch.qty_quarantined = quarantined - from_quarantined
        batch.qty_available = available - from_available
        if disposition == "SCRAP":
            batch.qty_consumed = Decimal(str(batch.qty_consumed)) + moved
        elif disposition == "RETURN":
            batch.qty_returned = Decimal(str(batch.qty_returned)) + moved
        else:  # REWORK returns to available stock
            batch.qty_available = Decimal(str(batch.qty_available)) + moved
    if Decimal(str(record.qty_remaining)) == 0 \
            and Decimal(str(batch.qty_quarantined)) == 0:
        if disposition in ("RELEASE", "PARTIAL_RELEASE") \
                and batch.iqc_status in ("ACCEPTED", "ON_HOLD",
                                         "REJECTED"):
            batch.iqc_status = "RELEASED"
        elif disposition == "SCRAP" \
                and Decimal(str(batch.qty_available)) == 0:
            batch.iqc_status = "CONSUMED"
        elif disposition == "RETURN" \
                and Decimal(str(batch.qty_available)) == 0:
            batch.iqc_status = "RETURNED"
    batch.version += 1


def dispose_hold(db: Session, user, record_id, payload: dict,
                 ncr_block_checker=None):
    record = get_record(db, record_id)
    disposition = str(payload.get("disposition") or "").strip().upper()
    if disposition not in cm.DISPOSITIONS:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown disposition",
                       {"fields": {"disposition": [
                           "RELEASE, PARTIAL_RELEASE, REWORK or SCRAP"]}})
    client_event_id, expected = _require_event_version(payload)
    # Four-eyes first: the holder can never dispose their own hold,
    # whatever their role — including by replaying somebody else's
    # recorded disposition event. Denied attempts are audited
    # before the 403.
    if record.held_by == user.id:
        deny(db, user, disposition, record.id, "four_eyes_holder", 403,
             "FORBIDDEN",
             "Four-eyes: the person who created this hold cannot "
             "release, rework or scrap it")
    # qty/qty_released alias: either name, both must agree (422).
    raw_qty = _resolve_qty_alias(payload, "qty", "qty_released")
    # COPQ rework hours: optional, but when supplied must be a real
    # positive number — a bogus hours value must never price a
    # REWORK ledger entry. Absent hours stays honestly UNPRICED.
    rework_hours = payload.get("rework_hours")
    if rework_hours is not None:
        rework_hours = _qty(rework_hours, "rework_hours")
        if rework_hours <= 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "rework_hours must be greater than zero",
                           {"fields": {"rework_hours": ["> 0"]}})
    remarks = str(payload.get("remarks") or "").strip()
    to_location = _clean(payload.get("to_location"), "to_location",
                         required=False, max_length=255)
    photo_key = _photo_key(payload.get("photo_key"))

    def _payload_matches(movement):
        if movement.remarks != (remarks or None) \
                or movement.to_location != to_location \
                or movement.photo_key != photo_key:
            return False
        if raw_qty is None:
            # "Dispose everything remaining" originally: the ledger
            # row must have drained the hold to zero.
            return Decimal(str(movement.qty_after)) == 0
        try:
            qty = _qty(raw_qty, "qty", unit=record.qty_unit)
        except ApiError:
            return False
        return Decimal(str(movement.qty_delta)) == -qty

    if _check_movement_replay(
            db, user, record, client_event_id, disposition,
            _MOVEMENT_FOR[disposition], _payload_matches):
        return record, True
    if record.status not in cm.OPEN_QUARANTINE_STATUSES:
        deny(db, user, disposition, record.id, "record_closed", 409,
             "CONFLICT",
             f"Hold {record.hold_tag_no} is already {record.status}")
    if expected != record.version:
        deny(db, user, disposition, record.id, "version_conflict", 409,
             "CONFLICT", "Record changed since it was loaded; reload",
             {"current_version": record.version})
    if not remarks:
        deny(db, user, disposition, record.id, "remarks_missing", 422,
             "VALIDATION_ERROR",
             "Disposition remarks are mandatory",
             {"fields": {"remarks": ["required"]}})
    remaining = Decimal(str(record.qty_remaining))
    if disposition == "PARTIAL_RELEASE":
        if raw_qty is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "qty is required for PARTIAL_RELEASE",
                           {"fields": {"qty": ["required"]}})
        qty = _qty(raw_qty, "qty", unit=record.qty_unit)
        if qty <= 0 or qty >= remaining:
            deny(db, user, disposition, record.id,
                 "partial_qty_invalid", 422, "VALIDATION_ERROR",
                 "PARTIAL_RELEASE qty must be greater than zero and "
                 "less than qty_remaining (use RELEASE for the rest)",
                 {"fields": {"qty": ["must be < qty_remaining"]}})
    else:
        qty = (_qty(raw_qty, "qty", unit=record.qty_unit)
               if raw_qty is not None else remaining)
        if qty <= 0 or qty > remaining:
            deny(db, user, disposition, record.id, "qty_invalid", 422,
                 "VALIDATION_ERROR",
                 "qty must be greater than zero and no more than "
                 "qty_remaining",
                 {"fields": {"qty": ["out of range"]}})
    if disposition in ("RELEASE", "PARTIAL_RELEASE") \
            and iqc_reject_release_blocked(db, record):
        deny(db, user, disposition, record.id, "iqc_reject_unresolved",
             409, "CONFLICT",
             "IQC-rejected lot cannot be released until the batch "
             "is accepted or its SCAR is resolved")
    checker = ncr_block_checker or open_ncr_blocks
    if disposition in ("RELEASE", "PARTIAL_RELEASE") \
            and checker(db, record):
        deny(db, user, disposition, record.id, "open_ncr", 409,
             "CONFLICT",
             "An open NCR linked to this hold blocks release")

    before = {"status": record.status,
              "qty_remaining": _num(remaining)}
    new_remaining = remaining - qty
    claim_values = {"qty_remaining": new_remaining,
                    "disposition": disposition,
                    "release_remarks": remarks}
    if new_remaining == 0:
        new_status = _TERMINAL[disposition]
        claim_values["released_by"] = user.id
        claim_values["released_at"] = datetime.now(timezone.utc)
    elif disposition in ("RELEASE", "PARTIAL_RELEASE"):
        new_status = "PARTIAL_RELEASE"
    else:
        # Partial SCRAP/REWORK: the remainder is still quarantined
        # material on hold — never PARTIAL_RELEASE (nothing was
        # released). HOLD is the existing open enum, so no
        # migration is needed.
        new_status = "HOLD"
    claim_values["status"] = new_status
    from_location = record.current_location
    if not _claim(db, record, expected, claim_values):
        db.rollback()
        record = get_record(db, record_id)
        if record.held_by == user.id:
            deny(db, user, disposition, record.id, "four_eyes_holder",
                 403, "FORBIDDEN",
                 "Four-eyes: the person who created this hold cannot "
                 "release, rework or scrap it")
        if _check_movement_replay(
                db, user, record, client_event_id, disposition,
                _MOVEMENT_FOR[disposition], _payload_matches):
            return record, True
        deny(db, user, disposition, record.id, "version_conflict",
             409, "CONFLICT",
             "Record changed since it was loaded; reload",
             {"current_version": record.version})
    # The claim updated the row behind the ORM object; expire so
    # the response/audit read the claimed state, never stale attrs.
    db.expire(record)
    # Branch (407) material-batch bucket sync, kept AFTER the
    # atomic claim: only the claim winner syncs the buckets, and
    # the expired record reloads qty_remaining=new_remaining, so
    # _sync_material_batch's drained-to-zero terminal batch-status
    # flip (RELEASED/CONSUMED/RETURNED) still fires. Same
    # transaction as the movement/audit below.
    _sync_material_batch(db, record, disposition, qty)
    db.add(cm.QuarantineMovement(
        quarantine_id=record.id,
        movement_type=_MOVEMENT_FOR[disposition],
        qty_delta=-qty, qty_after=new_remaining,
        from_location=from_location,
        to_location=to_location,
        remarks=remarks, photo_key=photo_key,
        client_event_id=client_event_id, performed_by=user.id,
        verified_by=user.id))
    try:
        db.flush()
    except IntegrityError:
        # Concurrent identical disposition won the unique
        # constraint: roll back our copy, answer scoped replay/409.
        db.rollback()
        record = get_record(db, record_id)
        if record.held_by == user.id:
            deny(db, user, disposition, record.id, "four_eyes_holder",
                 403, "FORBIDDEN",
                 "Four-eyes: the person who created this hold cannot "
                 "release, rework or scrap it")
        if _check_movement_replay(
                db, user, record, client_event_id, disposition,
                _MOVEMENT_FOR[disposition], _payload_matches):
            return record, True
        raise ApiError(409, "CONFLICT",
                       "Concurrent disposition conflict; reload "
                       "and retry")
    # COPQ hook (Module 3), same transaction as the movement: SCRAP
    # prices qty x (standard - salvage), REWORK prices hours x rate,
    # missing cost/hours records an UNPRICED entry (never Rs.0).
    # Idempotent on client_event_id via the ledger UNIQUE source
    # triple, so a disposition replay cannot double-count.
    from .copq_service import record_containment_disposal
    copq_entry = record_containment_disposal(
        db, user, record, disposition, qty, client_event_id,
        rework_hours=rework_hours)
    audit(db, user, "QUARANTINE_DISPOSED", "quarantine_record", record.id,
          before=before,
          after={"hold_tag_no": record.hold_tag_no,
                 "disposition": disposition, "qty": _num(qty),
                 "qty_remaining": _num(new_remaining),
                 "status": new_status, "remarks": remarks,
                 "copq_entry_id": (str(copq_entry.id)
                                   if copq_entry else None),
                 "copq_cost_status": (copq_entry.cost_status
                                      if copq_entry else None)})
    return _load(db, record.id), False

def open_holds_for_gate(db: Session, machine_id, part_id=None,
                        batch_lot=None, part_revision_id=None):
    """Open holds scoping the release gate: machine + part + batch +
    revision. A hold for a different batch/revision never blocks this
    key; a machine-summary query (no part/batch/revision) counts all
    open holds on the machine."""
    if "quarantine_records" not in {
            t for t in sa_inspect(db.bind).get_table_names()}:
        return []
    query = (db.query(cm.QuarantineRecord)
             .filter(cm.QuarantineRecord.machine_id == machine_id,
                     cm.QuarantineRecord.status.in_(
                         cm.OPEN_QUARANTINE_STATUSES)))
    if part_id:
        query = query.filter(cm.QuarantineRecord.part_id == part_id)
    if batch_lot:
        query = query.filter(
            func.lower(cm.QuarantineRecord.batch_lot)
            == str(batch_lot).strip().lower())
    if part_revision_id:
        query = query.filter(
            (cm.QuarantineRecord.part_revision_id == part_revision_id)
            | cm.QuarantineRecord.part_revision_id.is_(None))
    return query.order_by(cm.QuarantineRecord.created_at).all()


def holds_count_by_machine(db: Session) -> dict:
    """PII-free open-hold counts per machine id (TV wallboard)."""
    # Slice F: this runs on every 15s TV poll; reflecting the whole
    # schema (get_table_names) per poll is wasted work — the table is
    # registered in metadata at import (containment_models), same
    # check shop_floor uses for repeat_defect_alerts. A genuinely
    # missing table still fails the query below and the TV caller
    # catches it into {}.
    from .database import Base
    if "quarantine_records" not in Base.metadata.tables:
        return {}
    rows = (db.query(cm.QuarantineRecord.machine_id,
                     func.count(cm.QuarantineRecord.id))
            .filter(cm.QuarantineRecord.status.in_(
                cm.OPEN_QUARANTINE_STATUSES))
            .group_by(cm.QuarantineRecord.machine_id).all())
    return {machine_id: int(count) for machine_id, count in rows}
