"""Dispatch & Label Verification Gate service (Module 1).

Fail-closed 3-way check per scanned box:
1. customer label part/rev/qty vs the session picklist,
2. evaluate_release_gate() — approved, still-valid FPA for the exact
   part + revision + batch/lot key + MaterialBatch IQC state
   (free-text lot code resolved server-side),
3. open quarantine_records holds matching lot/part/material.

Any uncertainty (unparseable label, ambiguous lot, lookup failure)
is a BLOCK with an exact structured reason — never DISPATCH OK.
Scans are idempotent on client_event_id; a replay returns the prior
verdict and never double-counts shipped qty. Waivers are QM-only,
four-eyes (approver != scanner, service + DB CHECK), reason >= 15
chars, with a mandatory future expiry. Closing blocks on unresolved
BLOCK scans. Critical mutations are audit-logged and notify QE/QM
with dedupe keys.
"""
import base64
import io
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from . import dispatch_models as dm
from . import models
from .deps import ApiError
from .release_gate import evaluate_release_gate, resolve_material_batch
from .schemas import utc_iso
from .services import audit, notify_role

IST = ZoneInfo("Asia/Kolkata")


def deny(db, user, action, entity_id, reason, status_code, code,
         message, details=None):
    """Audit-log a denied dispatch attempt, commit, then raise."""
    audit(db, user, "DISPATCH_DENIED", "dispatch_session", entity_id,
          after={"attempted_action": action, "reason": reason,
                 "status_code": status_code})
    db.commit()
    raise ApiError(status_code, code, message, details or {})


# ---------------- customer label parser ----------------

_REV_PREFIX = re.compile(r"^(?:REV(?:ISION)?\.?\s*[:#-]?\s*)", re.I)
_PART_KEYS = ("part_no", "part_number", "part", "pn", "item", "item_no")
_REV_KEYS = ("rev", "revision", "rev_code", "revision_code")
_QTY_KEYS = ("qty", "quantity", "q", "pcs", "count")


def normalize_rev(value):
    text = _REV_PREFIX.sub("", str(value or "").strip())
    return text.strip().upper() or None


def _qty_value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() and value > 0 \
            else None
    match = re.fullmatch(r"(\d{1,9})(?:\s*(?:PCS|NOS|EA|UNITS?))?",
                         str(value).strip(), re.I)
    if not match:
        return None
    qty = int(match.group(1))
    return qty if qty > 0 else None


def parse_customer_label(raw):
    """Parse a customer shipping label into {part_no, rev, qty}.

    Accepted shapes (anything else -> all None, caller BLOCKs):
    - pipe:  PART-NO|REV|QTY            e.g. DEMO-PN-0001|Rev A|500
    - kv:    PART=..;REV=..;QTY=..     (; , or newline separated)
    - JSON:  {"part_no": .., "rev": .., "qty": ..}
    """
    text = str(raw or "").strip()
    out = {"part_no": None, "rev": None, "qty": None}
    if not text:
        return out
    data = None
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                data = {str(k).strip().lower(): v
                        for k, v in parsed.items()}
        except (ValueError, TypeError):
            data = None
    if data is None and "=" in text:
        data = {}
        for chunk in re.split(r"[;,\n]+", text):
            if "=" not in chunk:
                continue
            key, _, value = chunk.partition("=")
            data[key.strip().lower().replace(" ", "_")] = value.strip()
        if not data:
            data = None
    if data is not None:
        for key in _PART_KEYS:
            if data.get(key) not in (None, ""):
                out["part_no"] = str(data[key]).strip().upper() or None
                break
        for key in _REV_KEYS:
            if data.get(key) not in (None, ""):
                out["rev"] = normalize_rev(data[key])
                break
        for key in _QTY_KEYS:
            if data.get(key) not in (None, ""):
                out["qty"] = _qty_value(data[key])
                break
        return out
    parts = [p.strip() for p in text.split("|")]
    if len(parts) == 3 and all(parts):
        out["part_no"] = parts[0].upper() or None
        out["rev"] = normalize_rev(parts[1])
        out["qty"] = _qty_value(parts[2])
    return out


# ---------------- serializers ----------------

def _user_name(user):
    return user.full_name if user else None


def scan_out(scan: dm.DispatchScan) -> dict:
    waiver = scan.waiver
    return {
        "id": str(scan.id),
        "session_id": str(scan.session_id),
        "client_event_id": scan.client_event_id,
        "internal_lot_code": scan.internal_lot_code,
        "customer_label_raw": scan.customer_label_raw,
        "parsed_part_no": scan.parsed_part_no,
        "parsed_rev": scan.parsed_rev,
        "parsed_qty": scan.parsed_qty,
        "verdict": scan.verdict,
        "blocking_reasons": scan.blocking_reasons or [],
        "material_batch_id": (str(scan.material_batch_id)
                              if scan.material_batch_id else None),
        "scanned_by": str(scan.scanned_by),
        "scanned_by_name": _user_name(scan.scanned_by_user),
        "scanned_at": utc_iso(scan.scanned_at),
        "waiver": ({
            "id": str(waiver.id), "reason": waiver.reason,
            "approved_by": str(waiver.approved_by),
            "approved_by_name": _user_name(waiver.approved_by_user),
            "expires_at": utc_iso(waiver.expires_at),
            "created_at": utc_iso(waiver.created_at),
            "expired": _aware(waiver.expires_at)
            <= datetime.now(timezone.utc),
        } if waiver else None),
    }


def _aware(value):
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(
        tzinfo=timezone.utc)


def _scan_counts(scans):
    ok = sum(1 for s in scans if s.verdict == "OK")
    blocked = sum(1 for s in scans if s.verdict == "BLOCK")
    waived = sum(1 for s in scans if s.verdict == "WAIVED")
    cleared_qty = sum(s.parsed_qty or 0 for s in scans
                      if s.verdict in ("OK", "WAIVED"))
    return ok, blocked, waived, cleared_qty


def session_out(session: dm.DispatchSession, scans=None) -> dict:
    if scans is None:
        scans = list(session.scans or [])
    ok, blocked, waived, cleared_qty = _scan_counts(scans)
    part = session.expected_part
    revision = session.expected_revision
    # Dock-register pills derive from the latest scan's reasons:
    # No Data (null) until a scan exists — never a fake pass.
    latest = scans[-1] if scans else None
    codes = {r.get("code") for r in (latest.blocking_reasons or [])} \
        if latest else set()
    if latest is None:
        pills = {"fpa": None, "qty": None, "label": None, "hold": None}
    else:
        pills = {
            "fpa": not bool(codes & {
                "NO_APPROVED_FPA", "FPA_EXPIRED",
                "FPA_VALIDITY_UNKNOWN", "GATE_UNVERIFIED",
                "GATE_LOOKUP_FAILED"}),
            "qty": not bool(codes & {
                "QTY_EXCEEDS_AVAILABLE", "QTY_EXCEEDS_EXPECTED",
                "LABEL_QTY_MISSING"}),
            "label": not bool(codes & {
                "LABEL_UNPARSEABLE", "PART_MISMATCH", "REV_MISMATCH",
                "LABEL_PART_MISSING", "LABEL_REV_MISSING"}),
            "hold": not bool(codes & {
                "QUARANTINE_HOLD_OPEN", "QUARANTINE_LOOKUP_FAILED",
                "RAW_MATERIAL_NOT_APPROVED", "RAW_MATERIAL_EXPIRED",
                "MATERIAL_LOT_AMBIGUOUS", "MATERIAL_BATCH_MISMATCH",
                "LOT_PART_MISMATCH", "SUPPLIER_NOT_APPROVED",
                "ASL_NOT_APPROVED"}),
        }
    return {
        "id": str(session.id),
        "dispatch_no": session.dispatch_no,
        "customer_name": session.customer_name,
        "dock_code": session.dock_code,
        "expected_part_id": str(session.expected_part_id),
        "expected_part_number": part.part_number if part else None,
        "expected_part_name": part.name if part else None,
        "expected_revision_id": str(session.expected_revision_id),
        "expected_revision_code": (revision.revision_code
                                   if revision else None),
        "expected_qty": session.expected_qty,
        "status": session.status,
        "is_demo": bool(session.is_demo),
        "created_by": str(session.created_by),
        "created_by_name": _user_name(session.created_by_user),
        "closed_by": (str(session.closed_by)
                      if session.closed_by else None),
        "closed_at": utc_iso(session.closed_at)
        if session.closed_at else None,
        "version": session.version,
        "created_at": utc_iso(session.created_at),
        "updated_at": utc_iso(session.updated_at),
        "scan_count": len(scans),
        "ok_count": ok, "blocked_count": blocked,
        "waived_count": waived,
        "cleared_qty": cleared_qty,
        "remaining_qty": max(session.expected_qty - cleared_qty, 0),
        "pills": pills,
        "latest_verdict": latest.verdict if latest else None,
        "scans": [scan_out(s) for s in scans],
    }


def _load_session(db, session_id):
    session = (db.query(dm.DispatchSession)
               .options(joinedload(dm.DispatchSession.expected_part),
                        joinedload(
                            dm.DispatchSession.expected_revision),
                        joinedload(
                            dm.DispatchSession.created_by_user),
                        joinedload(dm.DispatchSession.scans)
                        .joinedload(dm.DispatchScan.scanned_by_user),
                        joinedload(dm.DispatchSession.scans)
                        .joinedload(dm.DispatchScan.waiver)
                        .joinedload(dm.DispatchWaiver.approved_by_user))
               .filter(dm.DispatchSession.id == session_id).first())
    if session is None:
        raise ApiError(404, "NOT_FOUND", "Dispatch session not found")
    return session


def _refresh_status(session):
    """OPEN -> VERIFIED (cleared qty reached, no open BLOCK) /
    BLOCKED (any unresolved BLOCK) / back to OPEN. CLOSED is final."""
    if session.status == "CLOSED":
        return
    scans = list(session.scans or [])
    _ok, blocked, _waived, cleared = _scan_counts(scans)
    if blocked:
        session.status = "BLOCKED"
    elif scans and cleared >= session.expected_qty:
        session.status = "VERIFIED"
    else:
        session.status = "OPEN"


# ---------------- sessions ----------------

def _next_dispatch_no(db):
    year = datetime.now(IST).year
    prefix = f"DSP-{year}-"
    last = (db.query(dm.DispatchSession.dispatch_no)
            .filter(dm.DispatchSession.dispatch_no.like(prefix + "%"))
            .order_by(dm.DispatchSession.dispatch_no.desc()).first())
    seq = 1
    if last:
        try:
            seq = int(last[0].rsplit("-", 1)[1]) + 1
        except (ValueError, IndexError):
            seq = 1
    return f"{prefix}{seq:04d}"


def create_session(db, user, payload):
    customer = str(payload.get("customer_name") or "").strip()
    dock = str(payload.get("dock_code") or "").strip()
    fields = {}
    if not customer:
        fields["customer_name"] = ["required"]
    if not dock:
        fields["dock_code"] = ["required"]
    qty = payload.get("expected_qty")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
        fields["expected_qty"] = ["must be a positive integer"]
    if fields:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Invalid dispatch session", {"fields": fields})
    part = db.query(models.Part).filter(
        models.Part.id == payload.get("expected_part_id")).first()
    if part is None or part.deleted_at is not None \
            or not part.is_active:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Expected part not found or inactive",
                       {"fields": {"expected_part_id": ["invalid"]}})
    revision = db.query(models.PartRevision).filter(
        models.PartRevision.id
        == payload.get("expected_revision_id")).first()
    if revision is None or revision.part_id != part.id:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "Expected revision does not belong to the expected part",
            {"fields": {"expected_revision_id": ["invalid"]}})
    if not revision.is_current:
        raise ApiError(
            422, "VALIDATION_ERROR",
            f"Revision {revision.revision_code} is not the current "
            "revision; a dispatch picklist must name the current rev",
            {"fields": {"expected_revision_id": ["not current"]}})
    for _attempt in range(3):
        session = dm.DispatchSession(
            dispatch_no=_next_dispatch_no(db),
            customer_name=customer[:255], dock_code=dock[:64],
            expected_part_id=part.id,
            expected_revision_id=revision.id,
            expected_qty=qty, status="OPEN", created_by=user.id,
            is_demo=bool(payload.get("is_demo")))
        db.add(session)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()  # dispatch_no race: re-allocate
    else:
        raise ApiError(409, "CONFLICT",
                       "Could not allocate a dispatch number; retry")
    audit(db, user, "DISPATCH_SESSION_CREATED", "dispatch_session",
          session.id,
          after={"dispatch_no": session.dispatch_no,
                 "customer_name": customer, "dock_code": dock,
                 "expected_part_number": part.part_number,
                 "expected_revision_code": revision.revision_code,
                 "expected_qty": qty, "is_demo": session.is_demo})
    return _load_session(db, session.id)


def _encode_cursor(session):
    raw = f"{utc_iso(session.created_at)}|{session.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor):
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        stamp, _, sid = raw.partition("|")
        return (datetime.fromisoformat(stamp.replace("Z", "+00:00")),
                uuid.UUID(sid))
    except Exception:
        raise ApiError(422, "VALIDATION_ERROR", "Invalid cursor",
                       {"fields": {"cursor": ["invalid"]}})


def list_sessions(db, user, *, status=None, dock_code=None, q=None,
                  date_from=None, date_to=None, cursor=None,
                  limit=50, own_only=False):
    query = (db.query(dm.DispatchSession)
             .options(joinedload(dm.DispatchSession.expected_part),
                      joinedload(dm.DispatchSession.expected_revision),
                      joinedload(dm.DispatchSession.created_by_user),
                      joinedload(dm.DispatchSession.scans)
                      .joinedload(dm.DispatchScan.scanned_by_user),
                      joinedload(dm.DispatchSession.scans)
                      .joinedload(dm.DispatchScan.waiver)
                      .joinedload(dm.DispatchWaiver.approved_by_user)))
    if own_only:
        # Inspector own/view: sessions they created (they cannot
        # create via verify, so this is normally empty — never the
        # whole dock register).
        query = query.filter(
            dm.DispatchSession.created_by == user.id)
    if status:
        if status not in dm.DISPATCH_SESSION_STATUSES:
            raise ApiError(422, "VALIDATION_ERROR", "Invalid status",
                           {"fields": {"status": ["invalid"]}})
        query = query.filter(dm.DispatchSession.status == status)
    if dock_code:
        query = query.filter(
            func.lower(dm.DispatchSession.dock_code)
            == dock_code.strip().lower())
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(
            func.lower(dm.DispatchSession.dispatch_no).like(like),
            func.lower(dm.DispatchSession.customer_name).like(like),
            func.lower(dm.DispatchSession.dock_code).like(like)))
    if date_from:
        query = query.filter(
            dm.DispatchSession.created_at >= date_from)
    if date_to:
        query = query.filter(dm.DispatchSession.created_at <= date_to)
    if cursor:
        stamp, sid = _decode_cursor(cursor)
        query = query.filter(or_(
            dm.DispatchSession.created_at < stamp,
            and_(dm.DispatchSession.created_at == stamp,
                 dm.DispatchSession.id < sid)))
    rows = (query.order_by(dm.DispatchSession.created_at.desc(),
                           dm.DispatchSession.id.desc())
            .limit(limit + 1).all())
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = _encode_cursor(rows[-1])
    # KPI strip over the caller's visible scope (own-only honoured).
    kpi_q = db.query(dm.DispatchSession.status, func.count())
    if own_only:
        kpi_q = kpi_q.filter(
            dm.DispatchSession.created_by == user.id)
    counts = dict(kpi_q.group_by(dm.DispatchSession.status).all())
    scan_q = db.query(dm.DispatchScan.verdict, func.count())
    if own_only:
        scan_q = scan_q.join(
            dm.DispatchSession,
            dm.DispatchScan.session_id == dm.DispatchSession.id).filter(
            dm.DispatchSession.created_by == user.id)
    verdicts = dict(scan_q.group_by(dm.DispatchScan.verdict).all())
    return {
        "data": [session_out(s) for s in rows],
        "next_cursor": next_cursor,
        "summary": {
            "open": counts.get("OPEN", 0),
            "verified": counts.get("VERIFIED", 0),
            "blocked": counts.get("BLOCKED", 0),
            "closed": counts.get("CLOSED", 0),
            "scans_ok": verdicts.get("OK", 0),
            "scans_blocked": verdicts.get("BLOCK", 0),
            "scans_waived": verdicts.get("WAIVED", 0),
        },
    }


# ---------------- scan gate ----------------

def _open_holds(db, session, lot_code, material_batch):
    """Open quarantine holds matching this lot/part/material/rev —
    any machine scope (a hold anywhere blocks the dock)."""
    from . import containment_models as cm
    record = cm.QuarantineRecord
    codes = {(lot_code or "").strip().casefold()}
    if material_batch is not None:
        codes.add((material_batch.internal_lot_code or "")
                  .strip().casefold())
        codes.add((material_batch.supplier_batch_no or "")
                  .strip().casefold())
    codes.discard("")
    scopes = []
    if material_batch is not None:
        scopes.append(record.material_batch_id == material_batch.id)
    if codes:
        scopes.append(and_(
            record.part_id == session.expected_part_id,
            or_(func.lower(func.trim(record.batch_lot)).in_(codes),
                func.lower(func.trim(record.material_lot)).in_(codes),
                func.lower(func.trim(record.supplier_lot)).in_(codes))))
    if not scopes:
        return []
    return (db.query(record)
            .filter(record.status.in_(cm.OPEN_QUARANTINE_STATUSES),
                    or_(*scopes),
                    or_(record.part_revision_id
                        == session.expected_revision_id,
                        record.part_revision_id.is_(None)))
            .order_by(record.created_at).all())


def scan_box(db, user, session_id, payload):
    """Idempotent fail-closed scan. Returns (scan, session, replayed)."""
    client_event_id = str(payload.get("client_event_id") or "").strip()
    lot_code = str(payload.get("internal_lot_code") or "").strip()
    label_raw = str(payload.get("customer_label_raw") or "")
    if not client_event_id or len(client_event_id) > 128:
        raise ApiError(422, "VALIDATION_ERROR",
                       "client_event_id is required",
                       {"fields": {"client_event_id": ["required"]}})
    existing = (db.query(dm.DispatchScan)
                .options(joinedload(dm.DispatchScan.scanned_by_user),
                         joinedload(dm.DispatchScan.waiver)
                         .joinedload(dm.DispatchWaiver.approved_by_user))
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        if existing.session_id != session_id \
                or existing.internal_lot_code != lot_code \
                or existing.customer_label_raw != label_raw:
            deny(db, user, "SCAN", session_id,
                 "client_event_mismatch", 409, "CONFLICT",
                 "client_event_id already used for a different scan; "
                 "use a new event id for a new box")
        return existing, _load_session(db, session_id), True

    session = _load_session(db, session_id)
    if session.status == "CLOSED":
        deny(db, user, "SCAN", session.id, "session_closed", 409,
             "CONFLICT",
             f"{session.dispatch_no} is CLOSED; no further scans")

    parsed = parse_customer_label(label_raw)
    reasons: list[dict] = []

    def block(code, message, **extra):
        reasons.append({"code": code, "message": message, **extra})

    # 1) Label vs picklist (3-way check).
    expected_part_no = (session.expected_part.part_number
                        if session.expected_part else None)
    expected_rev = normalize_rev(
        session.expected_revision.revision_code
        if session.expected_revision else None)
    if not lot_code:
        block("LOT_CODE_MISSING",
              "Internal lot code is blank; dispatch blocked "
              "(fail-closed)")
    if parsed["part_no"] is None and parsed["rev"] is None \
            and parsed["qty"] is None:
        block("LABEL_UNPARSEABLE",
              "Customer label could not be parsed as part/rev/qty; "
              "dispatch blocked (fail-closed)")
    else:
        if parsed["part_no"] is None:
            block("LABEL_PART_MISSING",
                  "Customer label carries no part number; dispatch "
                  "blocked")
        elif expected_part_no and parsed["part_no"] \
                != expected_part_no.strip().upper():
            block("PART_MISMATCH",
                  f"Label part {parsed['part_no']} != expected "
                  f"{expected_part_no}",
                  parsed_part_no=parsed["part_no"],
                  expected_part_number=expected_part_no)
        if parsed["rev"] is None:
            block("LABEL_REV_MISSING",
                  "Customer label carries no revision; dispatch "
                  "blocked")
        elif expected_rev and parsed["rev"] != expected_rev:
            block("REV_MISMATCH",
                  f"Label rev {parsed['rev']} != expected rev "
                  f"{expected_rev}",
                  parsed_rev=parsed["rev"],
                  expected_revision_code=session.expected_revision
                  .revision_code if session.expected_revision else None)
        if parsed["qty"] is None:
            block("LABEL_QTY_MISSING",
                  "Customer label carries no valid qty; dispatch "
                  "blocked")

    # 2) MaterialBatch resolve from free-text lot code.
    material_batch = None
    if lot_code:
        try:
            with db.begin_nested():
                resolved, candidates = resolve_material_batch(
                    db, lot_code, part_id=session.expected_part_id)
            material_batch = resolved
            if resolved is None and candidates:
                block("MATERIAL_LOT_AMBIGUOUS",
                      f"Lot {lot_code} matches multiple material "
                      "lots and cannot be verified; dispatch blocked",
                      internal_lot_code=lot_code)
        except Exception:
            block("GATE_LOOKUP_FAILED",
                  "Material lot could not be verified; dispatch "
                  "blocked (fail-closed)")
    if material_batch is not None:
        if material_batch.part_id != session.expected_part_id:
            block("LOT_PART_MISMATCH",
                  f"Lot {material_batch.internal_lot_code} belongs "
                  "to a different part than this shipment",
                  internal_lot_code=material_batch.internal_lot_code)
        if parsed["qty"] is not None and float(
                material_batch.qty_available or 0) < parsed["qty"]:
            block("QTY_EXCEEDS_AVAILABLE",
                  f"Label qty {parsed['qty']} exceeds lot "
                  f"{material_batch.internal_lot_code} available qty "
                  f"{float(material_batch.qty_available or 0):g}",
                  parsed_qty=parsed["qty"],
                  qty_available=float(
                      material_batch.qty_available or 0))

    # Cumulative qty vs picklist (OK/WAIVED boxes already cleared).
    _ok, _blocked, _waived, cleared = _scan_counts(
        list(session.scans or []))
    if parsed["qty"] is not None \
            and cleared + parsed["qty"] > session.expected_qty:
        block("QTY_EXCEEDS_EXPECTED",
              f"Cleared {cleared} + label qty {parsed['qty']} "
              f"exceeds expected qty {session.expected_qty}",
              parsed_qty=parsed["qty"], cleared_qty=cleared,
              expected_qty=session.expected_qty)

    # 3) Release gate (FPA validity + IQC) — fail-closed on error.
    gate = None
    try:
        with db.begin_nested():
            gate = evaluate_release_gate(
                db, lot_code, part_id=session.expected_part_id,
                part_revision_id=session.expected_revision_id,
                material_batch_id=(material_batch.id
                                   if material_batch else None))
    except Exception:
        block("GATE_LOOKUP_FAILED",
              "Release gate could not be evaluated; dispatch "
              "blocked (fail-closed)")
    if gate is not None:
        seen = {r["code"] for r in reasons}
        for entry in gate["blocking_reasons"]:
            if entry["code"] not in seen:
                reasons.append(entry)
                seen.add(entry["code"])

    # 4) Open quarantine holds — fail-closed on lookup error.
    try:
        with db.begin_nested():
            holds = _open_holds(db, session, lot_code, material_batch)
    except Exception:
        holds = []
        block("QUARANTINE_LOOKUP_FAILED",
              "Quarantine state could not be verified; dispatch "
              "blocked (fail-closed)")
    if holds:
        tags = [h.hold_tag_no for h in holds]
        block("QUARANTINE_HOLD_OPEN",
              "Open quarantine hold blocks dispatch ("
              + ", ".join(tags) + ")",
              hold_tag_nos=tags,
              hold_ids=[str(h.id) for h in holds])

    verdict = "OK" if not reasons else "BLOCK"
    scan = dm.DispatchScan(
        session_id=session.id, client_event_id=client_event_id,
        internal_lot_code=lot_code[:128],
        customer_label_raw=label_raw,
        parsed_part_no=parsed["part_no"], parsed_rev=parsed["rev"],
        parsed_qty=parsed["qty"], verdict=verdict,
        blocking_reasons=reasons,
        material_batch_id=(material_batch.id
                           if material_batch else None),
        scanned_by=user.id,
        scanned_at=datetime.now(timezone.utc))
    db.add(scan)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        prior = (db.query(dm.DispatchScan)
                 .filter_by(client_event_id=client_event_id).first())
        if prior is not None:
            return prior, _load_session(db, session_id), True
        raise
    session.scans.append(scan)
    _refresh_status(session)
    session.version += 1
    audit(db, user, "DISPATCH_SCAN_OK" if verdict == "OK"
          else "DISPATCH_SCAN_BLOCKED", "dispatch_session", session.id,
          after={"dispatch_no": session.dispatch_no,
                 "scan_id": str(scan.id),
                 "internal_lot_code": lot_code,
                 "parsed_part_no": parsed["part_no"],
                 "parsed_rev": parsed["rev"],
                 "parsed_qty": parsed["qty"],
                 "verdict": verdict,
                 "reason_codes": [r["code"] for r in reasons],
                 "session_status": session.status})
    if verdict == "BLOCK":
        body = (f"{session.dispatch_no} dock {session.dock_code}: "
                + "; ".join(r["message"] for r in reasons[:3]))
        for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
            notify_role(db, role, "DISPATCH_BLOCKED",
                        f"Dispatch HARD BLOCK {session.dispatch_no}",
                        body, entity_type="dispatch_session",
                        entity_id=session.id,
                        dedupe_prefix=f"dispatch-block:{scan.id}:{role}")
    # AI index event (draft-only copilot corpus; no-op when AI off
    # because the outbox worker only drains with AI_ENABLED=1).
    from .ai.outbox_worker import enqueue_ai_event
    enqueue_ai_event(db, "DISPATCH_SCAN", "dispatch_scan", scan.id)
    db.flush()
    return scan, _load_session(db, session.id), False


# ---------------- waiver / close ----------------

def waive_scan(db, user, scan_id, payload):
    scan = (db.query(dm.DispatchScan)
            .options(joinedload(dm.DispatchScan.session),
                     joinedload(dm.DispatchScan.waiver))
            .filter(dm.DispatchScan.id == scan_id).first())
    if scan is None:
        raise ApiError(404, "NOT_FOUND", "Dispatch scan not found")
    session = scan.session
    if scan.verdict != "BLOCK":
        deny(db, user, "WAIVE", session.id, "scan_not_blocked", 409,
             "CONFLICT",
             f"Only a BLOCK scan can be waived (this scan is "
             f"{scan.verdict})")
    if scan.waiver is not None:
        deny(db, user, "WAIVE", session.id, "already_waived", 409,
             "CONFLICT", "This scan already has a waiver")
    if session.status == "CLOSED":
        deny(db, user, "WAIVE", session.id, "session_closed", 409,
             "CONFLICT", f"{session.dispatch_no} is CLOSED")
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 15:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Waiver reason must be at least 15 characters",
                       {"fields": {"reason": ["min 15 characters"]}})
    expires_raw = payload.get("expires_at")
    expires_at = None
    if isinstance(expires_raw, datetime):
        expires_at = _aware(expires_raw)
    elif expires_raw:
        try:
            expires_at = _aware(datetime.fromisoformat(
                str(expires_raw).replace("Z", "+00:00")))
        except ValueError:
            expires_at = None
    if expires_at is None:
        # Default: end of the current IST day + 24h window is NOT
        # assumed — expiry is mandatory and explicit.
        raise ApiError(422, "VALIDATION_ERROR",
                       "expires_at is required (ISO timestamp)",
                       {"fields": {"expires_at": ["required"]}})
    if expires_at <= datetime.now(timezone.utc):
        raise ApiError(422, "VALIDATION_ERROR",
                       "expires_at must be in the future",
                       {"fields": {"expires_at": ["must be future"]}})
    if expires_at > datetime.now(timezone.utc) + timedelta(days=30):
        raise ApiError(422, "VALIDATION_ERROR",
                       "expires_at must be within 30 days",
                       {"fields": {"expires_at": ["max 30 days"]}})
    # Four-eyes: approver != scanner (service check; DB CHECK too).
    if user.id == scan.scanned_by:
        deny(db, user, "WAIVE", session.id, "four_eyes", 403,
             "FOUR_EYES_VIOLATION",
             "Waiver approver must differ from the scanner "
             "(four-eyes); another QM must approve")
    waiver = dm.DispatchWaiver(
        scan_id=scan.id, reason=reason, approved_by=user.id,
        scanned_by=scan.scanned_by, expires_at=expires_at)
    db.add(waiver)
    scan.waiver = waiver  # keep identity-map relationship fresh
    scan.verdict = "WAIVED"
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "CONFLICT",
                       "Waiver conflicts with an existing waiver or "
                       "the four-eyes rule")
    loaded = _load_session(db, session.id)
    _refresh_status(loaded)
    loaded.version += 1
    audit(db, user, "DISPATCH_WAIVED", "dispatch_session", session.id,
          after={"dispatch_no": session.dispatch_no,
                 "scan_id": str(scan.id), "reason": reason,
                 "expires_at": utc_iso(expires_at),
                 "scanned_by": str(scan.scanned_by),
                 "reason_codes": [r.get("code") for r in
                                  (scan.blocking_reasons or [])]})
    notify_role(db, "QUALITY_ENGINEER", "DISPATCH_WAIVED",
                f"Dispatch waiver {session.dispatch_no}",
                f"QM waived blocked scan on {session.dispatch_no} "
                f"until {utc_iso(expires_at)}: {reason}",
                entity_type="dispatch_session", entity_id=session.id,
                dedupe_prefix=f"dispatch-waive:{scan.id}")
    from .ai.outbox_worker import enqueue_ai_event
    enqueue_ai_event(db, "DISPATCH_WAIVED", "dispatch_scan", scan.id)
    db.flush()
    return scan, _load_session(db, session.id)


def close_session(db, user, session_id):
    session = _load_session(db, session_id)
    if session.status == "CLOSED":
        return session, True
    scans = list(session.scans or [])
    unresolved = [s for s in scans if s.verdict == "BLOCK"]
    if unresolved:
        deny(db, user, "CLOSE", session.id, "unresolved_block", 409,
             "CONFLICT",
             f"{session.dispatch_no} has {len(unresolved)} "
             "unresolved BLOCK scan(s); resolve or QM-waive before "
             "closing",
             details={"blocked_scan_ids": [str(s.id)
                                           for s in unresolved]})
    expired_waivers = [
        s for s in scans if s.verdict == "WAIVED" and s.waiver
        and _aware(s.waiver.expires_at) <= datetime.now(timezone.utc)]
    if expired_waivers:
        deny(db, user, "CLOSE", session.id, "waiver_expired", 409,
             "CONFLICT",
             f"{session.dispatch_no} has {len(expired_waivers)} "
             "expired waiver(s); re-verify the box before closing",
             details={"expired_scan_ids": [str(s.id)
                                           for s in expired_waivers]})
    if not scans:
        deny(db, user, "CLOSE", session.id, "no_scans", 409,
             "CONFLICT",
             f"{session.dispatch_no} has no scans; nothing verified "
             "to close")
    _ok, _blocked, _waived, cleared = _scan_counts(scans)
    if cleared < session.expected_qty:
        deny(db, user, "CLOSE", session.id, "qty_short", 409,
             "CONFLICT",
             f"Cleared qty {cleared} is below expected qty "
             f"{session.expected_qty}; shipment is short",
             details={"cleared_qty": cleared,
                      "expected_qty": session.expected_qty})
    session.status = "CLOSED"
    session.closed_by = user.id
    session.closed_at = datetime.now(timezone.utc)
    session.version += 1
    audit(db, user, "DISPATCH_SESSION_CLOSED", "dispatch_session",
          session.id,
          after={"dispatch_no": session.dispatch_no,
                 "cleared_qty": cleared,
                 "expected_qty": session.expected_qty,
                 "scan_count": len(scans),
                 "waived_count": _waived})
    db.flush()
    return _load_session(db, session.id), False


# ---------------- PDF certificate ----------------

def render_certificate_pdf(session: dm.DispatchSession) -> bytes:
    """ReportLab gate-pass certificate matching exact DB scan rows."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    out = session_out(session)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=0)
    width, height = A4
    y = height - 18 * mm

    def line(text, size=10, bold=False, gap=6 * mm):
        nonlocal y
        if y < 18 * mm:
            c.showPage()
            y = height - 18 * mm
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        for chunk in simpleSplit(str(text), c._fontname, size,
                                 width - 36 * mm):
            c.drawString(18 * mm, y, chunk)
            y -= gap

    line("Digital FPA — Dispatch Gate-Pass Certificate", 16, True,
         8 * mm)
    if out["is_demo"]:
        line("DEMO — synthetic shipment, not a real dispatch", 11,
             True)
    line(f"Dispatch No: {out['dispatch_no']}    "
         f"Status: {out['status']}", 11, True)
    line(f"Customer: {out['customer_name']}    "
         f"Dock: {out['dock_code']}")
    line(f"Expected: {out['expected_part_number']} "
         f"{out['expected_revision_code']} x {out['expected_qty']:,}")
    line(f"Cleared qty: {out['cleared_qty']:,}    "
         f"Scans: {out['scan_count']} (OK {out['ok_count']}, "
         f"BLOCK {out['blocked_count']}, WAIVED {out['waived_count']})")
    generated = datetime.now(IST).strftime("%d %b %Y %H:%M IST")
    line(f"Generated: {generated}    Session ID: {out['id']}")
    y -= 3 * mm
    line("Scan register (exact DB rows)", 12, True, 7 * mm)
    if not out["scans"]:
        line("No Data — no scans recorded for this session.")
    for scan in out["scans"]:
        stamp = scan["scanned_at"] or "-"
        line(f"{scan['verdict']}  lot {scan['internal_lot_code']}  "
             f"label {scan['parsed_part_no'] or '-'} / "
             f"{scan['parsed_rev'] or '-'} x "
             f"{scan['parsed_qty'] if scan['parsed_qty'] is not None else '-'}"
             f"  by {scan['scanned_by_name'] or scan['scanned_by']}"
             f"  at {stamp}", 9)
        for reason in scan["blocking_reasons"]:
            line(f"    {reason.get('code')}: "
                 f"{reason.get('message')}", 8.5)
        if scan["waiver"]:
            line(f"    WAIVER by "
                 f"{scan['waiver']['approved_by_name']} until "
                 f"{scan['waiver']['expires_at']}: "
                 f"{scan['waiver']['reason']}", 8.5)
    y -= 3 * mm
    line("Fail-closed gate: any BLOCK above means the box must not "
         "leave the dock unless QM-waived (four-eyes).", 9)
    c.showPage()
    c.save()
    return buf.getvalue()
