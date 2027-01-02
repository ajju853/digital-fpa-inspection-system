"""Module 4 service — complaints, debit notes, SLA, COPQ emit.

Invariants:
- Complaint + linked NcrRecord are created in ONE transaction
  (caller commits; any failure rolls both back). HIGH/CRITICAL ->
  NCR MAJOR/CRITICAL = the engine's FULL_8D discipline; LOW/MED ->
  MINOR. The complaint NCR has no machine (customer-site defect,
  like a SCAR at incoming) unless the caller supplies a validated
  machine_id; ncr_service.create_ncr is not reused because it
  hard-requires a machine for internal NCRs.
- Debit-note totals are ALWAYS server-computed from lines with
  Decimal; client totals are rejected by the request schema
  (extra=forbid) and never read here.
- Approval is QM-only (router permission debit_note:approve +
  role re-check here) and four-eyes (approver != creator, also a
  DB CHECK). APPROVED/REJECTED lines are immutable (409).
- COPQ emit is an OPTIONAL-IMPORT GUARD: Module 3 (copq ledger)
  is built in parallel and may not exist in this tree. On approval
  we try (1) app.copq_models.CopqLedgerEntry, else (2) a reflected
  copq_ledger_entries table if present in the DB, else (3) no-op
  with the reason recorded in the audit entry. The emit is
  idempotent on (source_type='debit_note', source_id,
  cost_category='DEBIT_NOTE') and never blocks approval.
- SLA notifications at 50% and 100% of D3/D4/D6/D8 are deduped
  per (complaint, stage, threshold, user) via Notification
  dedupe_key; run_sla_notifications() is called by the optional
  background sweep (ENABLE_BACKGROUND_SWEEP=1, same gate as
  patrol) and is safe to call repeatedly / from a cron.
"""
import hashlib
import io
import os
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from sqlalchemy import cast, func, inspect as sa_inspect, or_, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from . import complaint_models as cm
from . import models
from . import ncr_models as nm
from .config import get_settings
from .deps import ApiError
from .schemas import utc_iso
from .services import audit, notify, notify_role
from .upload_validation import (InvalidUploadError, sanitize_image_bytes,
                                validate_pdf_bytes)

IST = ZoneInfo("Asia/Kolkata")
settings = get_settings()
_CENT = Decimal("0.01")
_EXT = {"image/jpeg": "jpg", "image/png": "png",
        "image/webp": "webp", "application/pdf": "pdf"}


def deny(db, user, action, entity_id, reason, status_code, code,
         message, details=None):
    audit(db, user, "COMPLAINT_DENIED", "customer_complaint",
          entity_id, after={"attempted_action": action,
                            "reason": reason,
                            "status_code": status_code})
    db.commit()
    raise ApiError(status_code, code, message, details or {})


def _clean(value, field, required=True, max_length=4000):
    text = str(value or "").strip()
    if required and not text:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is required",
                       {"fields": {field: ["required"]}})
    if len(text) > max_length:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is too long",
                       {"fields": {field: ["too long"]}})
    return text or None


def _aware(value):
    return (value if value.tzinfo
            else value.replace(tzinfo=timezone.utc))


def format_inr(amount) -> str:
    """en-IN grouping: 342800 -> ₹3,42,800.00 (honest, no rounding
    beyond paise)."""
    value = Decimal(str(amount or 0)).quantize(_CENT)
    sign = "-" if value < 0 else ""
    whole, _, frac = f"{abs(value):.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return f"{sign}₹{whole}.{frac}"


def _roles(user):
    return {r.code for r in (user.roles or [])}


def _is_privileged_reader(user):
    """QE/QM/Admin read every complaint (Admin view-only); an
    Inspector reads only assigned / NCR-owner / NCR-team ones."""
    return bool(_roles(user) & {"QUALITY_ENGINEER",
                                "QUALITY_MANAGER",
                                "ADMINISTRATOR"})


def can_read_complaint(user, complaint) -> bool:
    if _is_privileged_reader(user):
        return True
    if complaint.assigned_to == user.id:
        return True
    ncr = complaint.ncr
    if ncr is not None and (ncr.owner_id == user.id
                            or str(user.id) in (ncr.team_user_ids
                                                or [])):
        return True
    return False


def _load(db, complaint_id):
    complaint = (db.query(cm.CustomerComplaint)
                 .options(joinedload(cm.CustomerComplaint.part),
                          joinedload(cm.CustomerComplaint.ncr),
                          joinedload(cm.CustomerComplaint.creator),
                          joinedload(cm.CustomerComplaint.assignee),
                          joinedload(cm.CustomerComplaint.debit_notes))
                 .filter(cm.CustomerComplaint.id == complaint_id)
                 .first())
    if complaint is None:
        raise ApiError(404, "NOT_FOUND", "Complaint not found")
    return complaint


def get_complaint(db, user, complaint_id, action="READ"):
    complaint = _load(db, complaint_id)
    if not can_read_complaint(user, complaint):
        deny(db, user, action, complaint.id, "read_scope", 403,
             "FORBIDDEN",
             "Complaint is not assigned to you")
    return complaint


def _next_number(db, model, column, prefix):
    year = datetime.now(IST).year
    full = f"{prefix}-{year}-"
    numbers = (db.query(column)
               .filter(column.like(f"{full}%")).all())
    highest = 0
    for (number,) in numbers:
        match = re.fullmatch(r"[A-Z]+-\d{4}-(\d+)", number or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{full}{highest + 1:04d}"


def _sla_out(complaint, now=None):
    now = now or datetime.now(timezone.utc)
    created = _aware(complaint.created_at) \
        if complaint.created_at else now
    out = {}
    for stage, due in (("D3", complaint.d3_due_at),
                       ("D4", complaint.d4_due_at),
                       ("D6", complaint.d6_due_at),
                       ("D8", complaint.d8_due_at)):
        due = _aware(due)
        total = max((due - created).total_seconds(), 1)
        elapsed = (now - created).total_seconds()
        out[stage] = {
            "due_at": utc_iso(due),
            "due_at_ist": due.astimezone(IST).strftime(
                "%d %b %Y, %I:%M %p IST"),
            "seconds_left": int((due - now).total_seconds()),
            "overdue": bool(complaint.status != "CLOSED"
                            and now > due),
            "pct_elapsed": round(min(max(elapsed / total, 0), 9.99)
                                 * 100, 1),
        }
    return out


def complaint_out(db, complaint, detail=False, now=None):
    ncr = complaint.ncr
    debit = sorted(complaint.debit_notes or [],
                   key=lambda d: (d.created_at or datetime.min
                                  .replace(tzinfo=timezone.utc),
                                  str(d.id)))
    out = {
        "id": str(complaint.id),
        "complaint_no": complaint.complaint_no,
        "customer_name": complaint.customer_name,
        "part_id": str(complaint.part_id),
        "part_number": complaint.part.part_number
        if complaint.part else None,
        "part_name": complaint.part.name if complaint.part else None,
        "affected_lot_code": complaint.affected_lot_code,
        "reported_qty": complaint.reported_qty,
        "severity": complaint.severity,
        "requires_full_8d": complaint.requires_full_8d,
        "discipline": "FULL_8D" if complaint.requires_full_8d
        else "QUICK_CAPA",
        "description": complaint.description,
        "status": complaint.status,
        "sla": _sla_out(complaint, now),
        "d3_due_at": utc_iso(complaint.d3_due_at),
        "d4_due_at": utc_iso(complaint.d4_due_at),
        "d6_due_at": utc_iso(complaint.d6_due_at),
        "d8_due_at": utc_iso(complaint.d8_due_at),
        "ncr_id": str(complaint.ncr_id) if complaint.ncr_id else None,
        "ncr_number": ncr.ncr_number if ncr else None,
        "ncr_status": ncr.status if ncr else None,
        "ncr_stage": ncr.current_stage if ncr else None,
        "ncr_severity": ncr.severity if ncr else None,
        "effectiveness_status": ncr.effectiveness_status
        if ncr else None,
        "created_by": str(complaint.created_by),
        "creator_name": complaint.creator.full_name
        if complaint.creator else None,
        "assigned_to": str(complaint.assigned_to)
        if complaint.assigned_to else None,
        "assignee_name": complaint.assignee.full_name
        if complaint.assignee else None,
        "evidence_count": len(complaint.evidence_files or []),
        "debit_notes": [debit_out(d) for d in debit],
        "closed_by": str(complaint.closed_by)
        if complaint.closed_by else None,
        "closed_at": utc_iso(complaint.closed_at),
        "closure_note": complaint.closure_note,
        "version": complaint.version,
        "created_at": utc_iso(complaint.created_at),
        "updated_at": utc_iso(complaint.updated_at),
    }
    if detail:
        out["evidence_files"] = [
            {k: v for k, v in (f or {}).items() if k != "key"}
            for f in (complaint.evidence_files or [])]
        out["close_blockers"] = close_blockers(complaint)
    return out


def close_blockers(complaint):
    blockers = []
    if complaint.status == "CLOSED":
        return ["Complaint is already CLOSED"]
    ncr = complaint.ncr
    if ncr is None:
        blockers.append("Linked NCR is missing")
        return blockers
    if ncr.status == "OPEN":
        blockers.append(
            f"Linked {ncr.ncr_number} is still OPEN "
            f"(stage {ncr.current_stage})")
    if complaint.requires_full_8d \
            and ncr.effectiveness_status != "PASS":
        blockers.append(
            "Effectiveness check is pending "
            f"({ncr.effectiveness_status}); FULL_8D complaints "
            "need effectiveness PASS before D8 close")
    return blockers


def create_complaint(db, user, payload):
    customer = _clean(payload.get("customer_name"), "customer_name",
                      max_length=255)
    description = _clean(payload.get("description"), "description")
    severity = str(payload.get("severity") or "MED").strip().upper()
    if severity not in cm.SEVERITIES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown severity",
                       {"fields": {"severity": [
                           "LOW, MED, HIGH or CRITICAL"]}})
    reported_qty = payload.get("reported_qty") or 0
    if not isinstance(reported_qty, int) or reported_qty < 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       "reported_qty must be a non-negative integer",
                       {"fields": {"reported_qty": ["invalid"]}})
    part = (db.query(models.Part)
            .filter(models.Part.id == payload.get("part_id"),
                    models.Part.deleted_at.is_(None)).first())
    if part is None:
        raise ApiError(422, "VALIDATION_ERROR", "Part not found",
                       {"fields": {"part_id": ["not found"]}})
    machine = None
    if payload.get("machine_id"):
        machine = (db.query(models.Machine)
                   .filter(models.Machine.id
                           == payload["machine_id"],
                           models.Machine.deleted_at.is_(None))
                   .first())
        if machine is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Machine not found",
                           {"fields": {"machine_id": ["not found"]}})
    assigned_to = payload.get("assigned_to") or user.id
    assignee = (db.query(models.User)
                .filter(models.User.id == assigned_to,
                        models.User.is_active.is_(True)).first())
    if assignee is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "assigned_to not found",
                       {"fields": {"assigned_to": ["not found"]}})

    now = datetime.now(timezone.utc)
    dues = {stage: now + timedelta(hours=hours)
            for stage, hours in cm.SLA_OFFSETS_HOURS.items()}
    lot = _clean(payload.get("affected_lot_code"),
                 "affected_lot_code", required=False, max_length=128)

    complaint = None
    for _attempt in range(5):
        complaint = cm.CustomerComplaint(
            id=uuid.uuid4(),
            complaint_no=_next_number(
                db, cm.CustomerComplaint,
                cm.CustomerComplaint.complaint_no, "CC"),
            customer_name=customer, part_id=part.id,
            affected_lot_code=lot, reported_qty=reported_qty,
            severity=severity, description=description,
            d3_due_at=dues["D3"], d4_due_at=dues["D4"],
            d6_due_at=dues["D6"], d8_due_at=dues["D8"],
            status="OPEN", created_by=user.id,
            assigned_to=assignee.id, evidence_files=[], version=1)
        # Linked NCR in the same transaction. FULL_8D is driven by
        # the mapped NCR severity (MAJOR/CRITICAL), exactly as the
        # existing engine gates closure.
        ncr = nm.NcrRecord(
            ncr_number=_next_number(db, nm.NcrRecord,
                                    nm.NcrRecord.ncr_number, "NCR"),
            client_event_id=f"complaint:{complaint.id}",
            source_type="MANUAL",
            machine_id=machine.id if machine else None,
            area_id=machine.area_id if machine else None,
            part_id=part.id,
            severity=cm.NCR_SEVERITY[severity], status="OPEN",
            current_stage="D1",
            problem_statement=(
                f"Customer complaint {complaint.complaint_no} "
                f"from {customer}: {description}"
                + (f" Affected lot {lot}." if lot else "")
                + f" Reported qty {reported_qty}."),
            team_user_ids=[], owner_id=assignee.id,
            created_by=user.id,
            due_date=dues["D8"].astimezone(IST).date(),
            effectiveness_status="NOT_CHECKED", version=1)
        try:
            with db.begin_nested():
                db.add(ncr)
                db.flush()
                complaint.ncr_id = ncr.id
                db.add(complaint)
                db.flush()
            break
        except IntegrityError:
            db.expunge_all()
            complaint = None
    if complaint is None:
        raise ApiError(409, "CONFLICT",
                       "Could not allocate a complaint number; retry")

    audit(db, user, "COMPLAINT_CREATED", "customer_complaint",
          complaint.id,
          after={"complaint_no": complaint.complaint_no,
                 "customer_name": customer, "severity": severity,
                 "discipline": "FULL_8D"
                 if complaint.requires_full_8d else "QUICK_CAPA",
                 "ncr_id": str(complaint.ncr_id),
                 "ncr_number": ncr.ncr_number,
                 "part_id": str(part.id),
                 "affected_lot_code": lot,
                 "reported_qty": reported_qty})
    audit(db, user, "NCR_CREATED", "ncr_record", ncr.id,
          after={"ncr_number": ncr.ncr_number,
                 "severity": ncr.severity, "source_type": "MANUAL",
                 "complaint_no": complaint.complaint_no,
                 "part_id": str(part.id)})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "COMPLAINT_CREATED",
            f"{complaint.complaint_no} ({severity}) from {customer}",
            f"D3 containment due "
            f"{dues['D3'].astimezone(IST).strftime('%d %b %I:%M %p IST')}"
            f" · linked {ncr.ncr_number}.",
            entity_type="customer_complaint",
            entity_id=complaint.id,
            dedupe_prefix=f"complaint-created:{complaint.id}:{role}",
            exclude_user_id=user.id)
    if assignee.id != user.id:
        notify(db, assignee.id, "COMPLAINT_ASSIGNED",
               f"You own {complaint.complaint_no} ({severity})",
               description[:240],
               entity_type="customer_complaint",
               entity_id=complaint.id,
               dedupe_key=f"complaint-owner:{complaint.id}:"
                          f"{assignee.id}")
    _enqueue_ai(db, "COMPLAINT_CREATED", "customer_complaint",
                complaint.id)
    return _load(db, complaint.id)


def _enqueue_ai(db, event, entity_type, entity_id):
    """AI hook: no-op while AI_ENABLED=0 (enqueue guards itself)."""
    try:
        from .ai.outbox_worker import enqueue_ai_event
        enqueue_ai_event(db, event, entity_type, entity_id)
    except Exception:
        pass  # indexing must never break the quality transaction


def list_complaints(db, user, status=None, severity=None,
                    customer=None, part_id=None, overdue=False,
                    q=None, page=1, page_size=50):
    query = (db.query(cm.CustomerComplaint)
             .options(joinedload(cm.CustomerComplaint.part),
                      joinedload(cm.CustomerComplaint.ncr),
                      joinedload(cm.CustomerComplaint.creator),
                      joinedload(cm.CustomerComplaint.assignee),
                      joinedload(cm.CustomerComplaint.debit_notes)))
    if not _is_privileged_reader(user):
        query = query.outerjoin(
            nm.NcrRecord,
            nm.NcrRecord.id == cm.CustomerComplaint.ncr_id).filter(
            or_(cm.CustomerComplaint.assigned_to == user.id,
                nm.NcrRecord.owner_id == user.id,
                cast(nm.NcrRecord.team_user_ids, String)
                .like(f'%"{user.id}"%')))
    if status:
        query = query.filter(
            cm.CustomerComplaint.status == status.upper())
    if severity:
        query = query.filter(
            cm.CustomerComplaint.severity == severity.upper())
    if customer:
        query = query.filter(cm.CustomerComplaint.customer_name
                             .ilike(f"%{customer}%"))
    if part_id:
        query = query.filter(cm.CustomerComplaint.part_id == part_id)
    if overdue:
        now = datetime.now(timezone.utc)
        query = query.filter(
            cm.CustomerComplaint.status != "CLOSED",
            or_(cm.CustomerComplaint.d3_due_at < now,
                cm.CustomerComplaint.d4_due_at < now,
                cm.CustomerComplaint.d6_due_at < now,
                cm.CustomerComplaint.d8_due_at < now))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(
            cm.CustomerComplaint.complaint_no.ilike(like),
            cm.CustomerComplaint.customer_name.ilike(like),
            cm.CustomerComplaint.affected_lot_code.ilike(like),
            cm.CustomerComplaint.description.ilike(like)))
    total = query.count()
    rows = (query.order_by(cm.CustomerComplaint.created_at.desc(),
                           cm.CustomerComplaint.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [complaint_out(db, r) for r in rows],
            "total": total, "page": page, "page_size": page_size}


def update_status(db, user, complaint_id, payload):
    complaint = get_complaint(db, user, complaint_id, "STATUS")
    target = str(payload.get("status") or "").strip().upper()
    if target not in ("CONTAINED", "CAPA"):
        raise ApiError(422, "VALIDATION_ERROR",
                       "status must be CONTAINED or CAPA "
                       "(use /close for CLOSED)",
                       {"fields": {"status": ["invalid"]}})
    if complaint.status == "CLOSED":
        deny(db, user, "STATUS", complaint.id, "already_closed",
             409, "CONFLICT", "Complaint is CLOSED")
    order = ["OPEN", "CONTAINED", "CAPA", "CLOSED"]
    if order.index(target) < order.index(complaint.status):
        deny(db, user, "STATUS", complaint.id, "status_regress",
             409, "CONFLICT",
             f"Complaint is {complaint.status}; it cannot go back "
             f"to {target}")
    before = complaint.status
    complaint.status = target
    complaint.version += 1
    db.flush()
    audit(db, user, "COMPLAINT_STATUS", "customer_complaint",
          complaint.id, before={"status": before},
          after={"status": target,
                 "complaint_no": complaint.complaint_no})
    return _load(db, complaint.id)


def close_complaint(db, user, complaint_id, payload):
    complaint = get_complaint(db, user, complaint_id, "CLOSE")
    blockers = close_blockers(complaint)
    if blockers:
        deny(db, user, "CLOSE", complaint.id, "close_gate", 409,
             "CONFLICT",
             f"{complaint.complaint_no} cannot close yet",
             {"blockers": blockers})
    complaint.status = "CLOSED"
    complaint.closed_by = user.id
    complaint.closed_at = datetime.now(timezone.utc)
    complaint.closure_note = _clean(payload.get("closure_note")
                                    or payload.get("note"),
                                    "closure_note", required=False)
    complaint.version += 1
    db.flush()
    audit(db, user, "COMPLAINT_CLOSED", "customer_complaint",
          complaint.id,
          after={"complaint_no": complaint.complaint_no,
                 "ncr_number": complaint.ncr.ncr_number
                 if complaint.ncr else None,
                 "closure_note": complaint.closure_note})
    _enqueue_ai(db, "COMPLAINT_CLOSED", "customer_complaint",
                complaint.id)
    return _load(db, complaint.id)


def add_evidence(db, user, complaint_id, content, declared_type,
                 client_event_id=None, original_name=None):
    """Magic-byte validated evidence (photo or customer PDF).
    Images are metadata-stripped; PDFs are structurally validated
    (upload_validation). client_event_id dedupes offline replay."""
    complaint = get_complaint(db, user, complaint_id, "EVIDENCE")
    if client_event_id:
        for existing in complaint.evidence_files or []:
            if existing.get("client_event_id") == client_event_id:
                return complaint, existing, True
    if declared_type not in _EXT:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only JPEG/PNG/WebP photo or PDF evidence "
                       "allowed",
                       {"fields": {"file": ["invalid content type"]}})
    if not content:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Evidence file is empty",
                       {"fields": {"file": ["empty"]}})
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Evidence too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    try:
        if declared_type == "application/pdf":
            validate_pdf_bytes(content)
        else:
            content = sanitize_image_bytes(content, declared_type)
    except InvalidUploadError:
        raise ApiError(422, "VALIDATION_ERROR",
                       "File content does not match its declared "
                       "type or is not a valid file",
                       {"fields": {"file": ["invalid content"]}})
    key = (f"complaint-evidence/{complaint.id}/"
           f"{uuid.uuid4().hex}.{_EXT[declared_type]}")
    path = os.path.join(settings.storage_dir, key)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(content)
    meta = {
        "key": key, "content_type": declared_type,
        "sha256": hashlib.sha256(content).hexdigest(),
        "size_bytes": len(content),
        "original_name": (original_name or "")[:255] or None,
        "client_event_id": client_event_id,
        "uploaded_by": str(user.id),
        "uploaded_at": utc_iso(datetime.now(timezone.utc)),
    }
    complaint.evidence_files = list(complaint.evidence_files or []) \
        + [meta]
    complaint.version += 1
    db.flush()
    audit(db, user, "COMPLAINT_EVIDENCE", "customer_complaint",
          complaint.id,
          after={"complaint_no": complaint.complaint_no,
                 "evidence_key": key, "content_type": declared_type,
                 "sha256": meta["sha256"],
                 "size_bytes": meta["size_bytes"]})
    return _load(db, complaint.id), meta, False


# ---------------- debit notes ----------------

def _decimal(value, field):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["invalid number"]}})
    if not result.is_finite():
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a finite number",
                       {"fields": {field: ["invalid number"]}})
    return result


def _validate_lines(raw_lines):
    if not isinstance(raw_lines, list) or not raw_lines:
        raise ApiError(422, "VALIDATION_ERROR",
                       "At least one debit-note line is required",
                       {"fields": {"lines": ["required"]}})
    if len(raw_lines) > 100:
        raise ApiError(422, "VALIDATION_ERROR",
                       "At most 100 lines per debit note",
                       {"fields": {"lines": ["too many"]}})
    lines = []
    subtotal = Decimal("0")
    for idx, raw in enumerate(raw_lines):
        if not isinstance(raw, dict):
            raise ApiError(422, "VALIDATION_ERROR",
                           f"lines[{idx}] must be an object",
                           {"fields": {"lines": ["invalid"]}})
        charge = str(raw.get("charge_type") or "").strip().upper()
        if charge not in cm.CHARGE_TYPES:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown charge_type {charge!r}",
                           {"fields": {"charge_type": [
                               "SORTING, FREIGHT, REPLACEMENT, "
                               "REWORK or PENALTY"]}})
        description = _clean(raw.get("description"), "description",
                             max_length=512)
        qty = _decimal(raw.get("qty"), "qty")
        rate = _decimal(raw.get("rate_inr"), "rate_inr")
        if qty <= 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "qty must be > 0",
                           {"fields": {"qty": ["must be > 0"]}})
        if rate < 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "rate_inr must be >= 0",
                           {"fields": {"rate_inr": ["must be >= 0"]}})
        amount = (qty * rate).quantize(_CENT,
                                       rounding=ROUND_HALF_UP)
        subtotal += amount
        lines.append({"charge_type": charge,
                      "description": description, "qty": qty,
                      "rate_inr": rate.quantize(_CENT),
                      "amount_inr": amount})
    return lines, subtotal.quantize(_CENT)


def line_out(line):
    return {"id": str(line.id),
            "debit_note_id": str(line.debit_note_id),
            "charge_type": line.charge_type,
            "description": line.description,
            "qty": float(line.qty),
            "rate_inr": float(line.rate_inr),
            "amount_inr": float(line.amount_inr),
            "amount_formatted": format_inr(line.amount_inr)}


def debit_out(note, detail=False):
    out = {
        "id": str(note.id), "dn_number": note.dn_number,
        "complaint_id": str(note.complaint_id),
        "complaint_no": note.complaint.complaint_no
        if note.complaint else None,
        "customer_name": note.complaint.customer_name
        if note.complaint else None,
        "status": note.status, "currency": note.currency,
        "subtotal_inr": float(note.subtotal_inr),
        "tax_note": note.tax_note,
        "total_inr": float(note.total_inr),
        "total_formatted": format_inr(note.total_inr),
        "created_by": str(note.created_by),
        "creator_name": note.creator.full_name
        if note.creator else None,
        "approved_by": str(note.approved_by)
        if note.approved_by else None,
        "approver_name": note.approver.full_name
        if note.approver else None,
        "approved_at": utc_iso(note.approved_at),
        "erp_ref_no": note.erp_ref_no,
        "rejection_note": note.rejection_note,
        "version": note.version,
        "created_at": utc_iso(note.created_at),
        "updated_at": utc_iso(note.updated_at),
        "lines": [line_out(ln) for ln in (note.lines or [])],
    }
    return out


def _load_debit(db, debit_id):
    note = (db.query(cm.DebitNote)
            .options(joinedload(cm.DebitNote.complaint)
                     .joinedload(cm.CustomerComplaint.ncr),
                     joinedload(cm.DebitNote.creator),
                     joinedload(cm.DebitNote.approver),
                     joinedload(cm.DebitNote.lines))
            .filter(cm.DebitNote.id == debit_id).first())
    if note is None:
        raise ApiError(404, "NOT_FOUND", "Debit note not found")
    return note


def get_debit(db, user, debit_id, action="READ"):
    note = _load_debit(db, debit_id)
    if not can_read_complaint(user, note.complaint):
        deny(db, user, action, note.complaint_id, "read_scope",
             403, "FORBIDDEN",
             "Debit note belongs to a complaint not assigned "
             "to you")
    return note


def create_debit(db, user, payload):
    complaint = get_complaint(db, user, payload.get("complaint_id"),
                              "DEBIT_CREATE")
    lines, subtotal = _validate_lines(payload.get("lines"))
    note = None
    for _attempt in range(5):
        note = cm.DebitNote(
            dn_number=_next_number(db, cm.DebitNote,
                                   cm.DebitNote.dn_number, "DN"),
            complaint_id=complaint.id, status="DRAFT",
            currency="INR", subtotal_inr=subtotal,
            tax_note=_clean(payload.get("tax_note"), "tax_note",
                            required=False, max_length=512),
            # Total = subtotal: GST/IRN/GL are ERP-owned and no
            # tax amount is invented here.
            total_inr=subtotal, created_by=user.id, version=1)
        note.lines = [cm.DebitNoteLine(**ln) for ln in lines]
        try:
            with db.begin_nested():
                db.add(note)
                db.flush()
            break
        except IntegrityError:
            db.expunge_all()
            note = None
    if note is None:
        raise ApiError(409, "CONFLICT",
                       "Could not allocate a debit-note number; "
                       "retry")
    audit(db, user, "DEBIT_NOTE_CREATED", "debit_note", note.id,
          after={"dn_number": note.dn_number,
                 "complaint_no": complaint.complaint_no,
                 "total_inr": str(note.total_inr),
                 "lines": len(lines)})
    for role in ("QUALITY_MANAGER",):
        notify_role(db, role, "DEBIT_NOTE_CREATED",
                    f"{note.dn_number} draft "
                    f"{format_inr(note.total_inr)} awaiting QM "
                    "approval",
                    f"{complaint.complaint_no} · "
                    f"{complaint.customer_name}",
                    entity_type="debit_note", entity_id=note.id,
                    dedupe_prefix=f"debit-created:{note.id}:{role}",
                    exclude_user_id=user.id)
    return _load_debit(db, note.id)


def list_debits(db, user, status=None, complaint_id=None,
                page=1, page_size=50):
    query = (db.query(cm.DebitNote)
             .join(cm.CustomerComplaint,
                   cm.CustomerComplaint.id
                   == cm.DebitNote.complaint_id)
             .options(joinedload(cm.DebitNote.complaint)
                      .joinedload(cm.CustomerComplaint.ncr),
                      joinedload(cm.DebitNote.creator),
                      joinedload(cm.DebitNote.approver),
                      joinedload(cm.DebitNote.lines)))
    if not _is_privileged_reader(user):
        query = query.outerjoin(
            nm.NcrRecord,
            nm.NcrRecord.id == cm.CustomerComplaint.ncr_id).filter(
            or_(cm.CustomerComplaint.assigned_to == user.id,
                nm.NcrRecord.owner_id == user.id,
                cast(nm.NcrRecord.team_user_ids, String)
                .like(f'%"{user.id}"%')))
    if status:
        query = query.filter(cm.DebitNote.status == status.upper())
    if complaint_id:
        query = query.filter(
            cm.DebitNote.complaint_id == complaint_id)
    total = query.count()
    rows = (query.order_by(cm.DebitNote.created_at.desc(),
                           cm.DebitNote.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [debit_out(r) for r in rows], "total": total,
            "page": page, "page_size": page_size}


def replace_lines(db, user, debit_id, payload):
    note = get_debit(db, user, debit_id, "DEBIT_EDIT")
    if note.status in ("APPROVED", "REJECTED"):
        deny(db, user, "DEBIT_EDIT", note.complaint_id,
             "debit_locked", 409, "CONFLICT",
             f"{note.dn_number} is {note.status}; its lines are "
             "immutable — raise a revised debit note instead")
    lines, subtotal = _validate_lines(payload.get("lines"))
    note.lines = [cm.DebitNoteLine(**ln) for ln in lines]
    note.subtotal_inr = subtotal
    note.total_inr = subtotal
    if payload.get("tax_note") is not None:
        note.tax_note = _clean(payload.get("tax_note"), "tax_note",
                               required=False, max_length=512)
    note.version += 1
    db.flush()
    audit(db, user, "DEBIT_NOTE_LINES_EDITED", "debit_note", note.id,
          after={"dn_number": note.dn_number,
                 "total_inr": str(note.total_inr),
                 "lines": len(lines)})
    return _load_debit(db, note.id)


def submit_debit(db, user, debit_id):
    note = get_debit(db, user, debit_id, "DEBIT_SUBMIT")
    if note.status != "DRAFT":
        deny(db, user, "DEBIT_SUBMIT", note.complaint_id,
             "debit_state", 409, "CONFLICT",
             f"{note.dn_number} is {note.status}, not DRAFT")
    note.status = "REVIEW"
    note.version += 1
    db.flush()
    audit(db, user, "DEBIT_NOTE_SUBMITTED", "debit_note", note.id,
          after={"dn_number": note.dn_number,
                 "total_inr": str(note.total_inr)})
    return _load_debit(db, note.id)


def _check_qm_four_eyes(db, user, note, action):
    if "QUALITY_MANAGER" not in _roles(user):
        deny(db, user, action, note.complaint_id, "qm_only", 403,
             "FORBIDDEN",
             "Debit-note approval is Quality Manager only "
             "(Administrator is view-only)")
    if user.id == note.created_by:
        deny(db, user, action, note.complaint_id, "four_eyes",
             403, "FORBIDDEN",
             "Four-eyes: the debit-note creator cannot approve "
             "or reject their own note")


def approve_debit(db, user, debit_id):
    note = get_debit(db, user, debit_id, "DEBIT_APPROVE")
    _check_qm_four_eyes(db, user, note, "DEBIT_APPROVE")
    if note.status not in ("DRAFT", "REVIEW"):
        deny(db, user, "DEBIT_APPROVE", note.complaint_id,
             "debit_state", 409, "CONFLICT",
             f"{note.dn_number} is {note.status}; only DRAFT or "
             "REVIEW notes can be approved")
    note.status = "APPROVED"
    note.approved_by = user.id
    note.approved_at = datetime.now(timezone.utc)
    note.version += 1
    db.flush()
    copq = emit_copq_debit(db, note)
    audit(db, user, "DEBIT_NOTE_APPROVED", "debit_note", note.id,
          after={"dn_number": note.dn_number,
                 "total_inr": str(note.total_inr),
                 "created_by": str(note.created_by),
                 "copq_emitted": copq["emitted"],
                 "copq_reason": copq["reason"]})
    notify(db, note.created_by, "DEBIT_NOTE_APPROVED",
           f"{note.dn_number} approved "
           f"{format_inr(note.total_inr)}",
           "Signed PDF is ready for Finance / ERP entry.",
           entity_type="debit_note", entity_id=note.id,
           dedupe_key=f"debit-approved:{note.id}:{note.created_by}")
    _enqueue_ai(db, "DEBIT_NOTE_APPROVED", "debit_note", note.id)
    return _load_debit(db, note.id), copq


def reject_debit(db, user, debit_id, payload):
    note = get_debit(db, user, debit_id, "DEBIT_REJECT")
    _check_qm_four_eyes(db, user, note, "DEBIT_REJECT")
    if note.status not in ("DRAFT", "REVIEW"):
        deny(db, user, "DEBIT_REJECT", note.complaint_id,
             "debit_state", 409, "CONFLICT",
             f"{note.dn_number} is {note.status}")
    note.status = "REJECTED"
    note.rejected_by = user.id
    note.rejection_note = _clean(payload.get("note")
                                 or payload.get("rejection_note"),
                                 "note", required=False)
    note.version += 1
    db.flush()
    audit(db, user, "DEBIT_NOTE_REJECTED", "debit_note", note.id,
          after={"dn_number": note.dn_number,
                 "note": note.rejection_note})
    return _load_debit(db, note.id)


def set_erp_ref(db, user, debit_id, payload):
    note = get_debit(db, user, debit_id, "DEBIT_ERP_REF")
    if note.status != "APPROVED":
        deny(db, user, "DEBIT_ERP_REF", note.complaint_id,
             "debit_state", 409, "CONFLICT",
             "erp_ref_no can be recorded only after QM approval "
             "and ERP posting")
    note.erp_ref_no = _clean(payload.get("erp_ref_no"), "erp_ref_no",
                             max_length=128)
    note.version += 1
    db.flush()
    audit(db, user, "DEBIT_NOTE_ERP_REF", "debit_note", note.id,
          after={"dn_number": note.dn_number,
                 "erp_ref_no": note.erp_ref_no})
    return _load_debit(db, note.id)


# ---------------- COPQ optional-import guard ----------------

def emit_copq_debit(db, note):
    """Emit EXTERNAL/DEBIT_NOTE into Module 3's ledger if present.

    Guard order: (1) app.copq_models.CopqLedgerEntry ORM model,
    (2) reflected copq_ledger_entries table, (3) no-op. Only
    columns that actually exist are populated, so this works
    standalone (no ledger: approval still succeeds, reason is
    audited) and integrated (unique source_type/source_id/
    cost_category makes re-approval/replay a no-op). Runs inside
    a SAVEPOINT: a ledger failure never rolls back the approval.
    """
    complaint = note.complaint
    values = {
        "id": uuid.uuid4(),
        "source_type": "debit_note",
        "source_id": str(note.id),
        "cost_category": "DEBIT_NOTE",
        "bucket": "EXTERNAL",
        "failure_bucket": "EXTERNAL",
        "qty": 1,
        "cost_status": "PRICED",
        "defect_label": f"Debit note {note.dn_number}",
        "event_date": (note.approved_at
                       or datetime.now(timezone.utc))
        .astimezone(IST).date(),
        "amount_inr": note.total_inr,
        "amount": note.total_inr,
        "total_inr": note.total_inr,
        "currency": "INR",
        "complaint_id": complaint.id if complaint else None,
        "debit_note_id": note.id,
        "part_id": complaint.part_id if complaint else None,
        "customer_name": complaint.customer_name
        if complaint else None,
        "description": f"Debit note {note.dn_number} "
                       f"({complaint.complaint_no if complaint else ''})",
        "occurred_at": note.approved_at
        or datetime.now(timezone.utc),
        "entry_date": (note.approved_at
                       or datetime.now(timezone.utc))
        .astimezone(IST).date(),
        "created_by": note.approved_by,
        "approved_by": note.approved_by,
    }
    try:
        with db.begin_nested():
            model = None
            try:
                from .copq_models import CopqLedgerEntry as model
            except Exception:
                model = None
            if model is not None:
                columns = {c.key for c in
                           sa_inspect(model).columns}
                existing = (db.query(model).filter(
                    model.source_type == "debit_note",
                    cast(model.source_id, String) == str(note.id),
                    model.cost_category == "DEBIT_NOTE").first()) \
                    if {"source_type", "source_id",
                        "cost_category"} <= columns else None
                if existing is not None:
                    return {"emitted": True,
                            "reason": "already_emitted"}
                db.add(model(**{k: v for k, v in values.items()
                                if k in columns}))
                db.flush()
                return {"emitted": True, "reason": "copq_models"}
            bind = db.get_bind()
            inspector = sa_inspect(bind)
            if "copq_ledger_entries" not in \
                    inspector.get_table_names():
                return {"emitted": False,
                        "reason": "module3_ledger_absent"}
            from sqlalchemy import MetaData, Table
            table = Table("copq_ledger_entries", MetaData(),
                          autoload_with=bind)
            cols = set(table.columns.keys())
            if {"source_type", "source_id",
                    "cost_category"} <= cols:
                existing = db.execute(
                    table.select().where(
                        table.c.source_type == "debit_note",
                        cast(table.c.source_id, String)
                        == str(note.id),
                        table.c.cost_category == "DEBIT_NOTE")
                ).first()
                if existing is not None:
                    return {"emitted": True,
                            "reason": "already_emitted"}
            row = {k: v for k, v in values.items() if k in cols}
            # Coerce UUIDs to the reflected column type: Postgres
            # UUID keeps the object; SQLite reflection of a Uuid
            # column is CHAR(32) (hex, no dashes) and sqlite3
            # cannot bind UUID objects at all.
            for key, value in list(row.items()):
                if isinstance(value, uuid.UUID):
                    col_type = table.c[key].type
                    if str(col_type).upper().startswith(
                            ("UUID", "GUID")):
                        continue
                    row[key] = value.hex if getattr(
                        col_type, "length", None) == 32 else str(value)
            db.execute(table.insert().values(**row))
            db.flush()
            return {"emitted": True, "reason": "reflected_table"}
    except Exception as exc:  # guard: never block QM approval
        return {"emitted": False,
                "reason": f"copq_emit_failed:{type(exc).__name__}"}


# ---------------- SLA notifications + sweep ----------------

_STAGE_DONE = {
    "D3": ("CONTAINED", "CAPA", "CLOSED"),
    "D4": ("CAPA", "CLOSED"),
    "D6": ("CLOSED",),
    "D8": ("CLOSED",),
}


def run_sla_notifications(db, now=None):
    """Deduped 50%/100% SLA reminders. Returns count created.
    Caller commits. Safe to re-run (dedupe_key per user)."""
    now = now or datetime.now(timezone.utc)
    created = 0
    rows = (db.query(cm.CustomerComplaint)
            .filter(cm.CustomerComplaint.status != "CLOSED").all())
    for complaint in rows:
        start = _aware(complaint.created_at) if complaint.created_at \
            else now
        for stage, due in (("D3", complaint.d3_due_at),
                           ("D4", complaint.d4_due_at),
                           ("D6", complaint.d6_due_at),
                           ("D8", complaint.d8_due_at)):
            if complaint.status in _STAGE_DONE[stage]:
                continue
            due = _aware(due)
            span = due - start
            for pct, threshold in ((50, start + span / 2),
                                   (100, due)):
                if now < threshold:
                    continue
                title = (f"{complaint.complaint_no} {stage} SLA "
                         f"{'overdue' if pct == 100 else 'at 50%'}")
                body = (f"{complaint.customer_name} · {stage} due "
                        f"{due.astimezone(IST).strftime('%d %b %I:%M %p IST')}"
                        f" · status {complaint.status}")
                before = db.query(func.count(models.Notification.id)) \
                    .scalar()
                for role in ("QUALITY_ENGINEER",
                             "QUALITY_MANAGER"):
                    notify_role(
                        db, role, "COMPLAINT_SLA", title, body,
                        entity_type="customer_complaint",
                        entity_id=complaint.id,
                        dedupe_prefix=(
                            f"complaint-sla:{complaint.id}:{stage}:"
                            f"{pct}:{role}"))
                assignee_roles = {r.code for r in
                                  (complaint.assignee.roles or [])} \
                    if complaint.assignee else set()
                if complaint.assigned_to and not assignee_roles & {
                        "QUALITY_ENGINEER", "QUALITY_MANAGER"}:
                    notify(
                        db, complaint.assigned_to, "COMPLAINT_SLA",
                        title, body,
                        entity_type="customer_complaint",
                        entity_id=complaint.id,
                        dedupe_key=(
                            f"complaint-sla:{complaint.id}:{stage}:"
                            f"{pct}:assignee:{complaint.assigned_to}"))
                after = db.query(func.count(models.Notification.id)) \
                    .scalar()
                created += max(after - before, 0)
    return created


_sweep_lock = threading.Lock()
_sweep_thread = None


def start_background_sweep(interval_seconds=900):
    """Optional daemon SLA sweep — same ENABLE_BACKGROUND_SWEEP=1
    gate and backoff shape as patrol_service.start_background_sweep.
    Default OFF; deduped notifications make restarts safe."""
    global _sweep_thread
    if os.environ.get("ENABLE_BACKGROUND_SWEEP") != "1":
        return False
    interval = max(60, int(interval_seconds or 900))
    with _sweep_lock:
        if _sweep_thread is not None and _sweep_thread.is_alive():
            return False

        def _loop():
            import logging
            from .database import SessionLocal
            log = logging.getLogger("fpa.complaint_sla_sweep")
            failures = 0
            while True:
                try:
                    db = SessionLocal()
                    try:
                        run_sla_notifications(db)
                        db.commit()
                    finally:
                        db.close()
                    failures = 0
                    delay = interval
                except Exception:
                    failures += 1
                    delay = min(interval * (2 ** min(failures, 4)),
                                3600)
                    log.exception("complaint SLA sweep failed "
                                  "(consecutive=%d)", failures)
                threading.Event().wait(delay)

        _sweep_thread = threading.Thread(
            target=_loop, daemon=True, name="complaint-sla-sweep")
        _sweep_thread.start()
    return True


# ---------------- signed PDF ----------------

def debit_pdf(db, user, debit_id):
    """ReportLab approval PDF. 'Signed' = QM approver identity +
    approval timestamp + SHA-256 digest of the canonical note
    content printed on the page (tamper-evident, numbered DN).
    Explicitly NOT a GST invoice / IRN / GL posting."""
    note = get_debit(db, user, debit_id, "DEBIT_PDF")
    if note.status != "APPROVED":
        deny(db, user, "DEBIT_PDF", note.complaint_id,
             "debit_not_approved", 409, "CONFLICT",
             f"{note.dn_number} is {note.status}; the signed PDF "
             "is generated only after QM approval")
    complaint = note.complaint
    canonical = "|".join([
        note.dn_number, str(note.id), complaint.complaint_no,
        complaint.customer_name, str(note.total_inr),
        str(note.created_by), str(note.approved_by),
        utc_iso(note.approved_at) or "",
        ";".join(f"{ln.charge_type}:{ln.qty}x{ln.rate_inr}="
                 f"{ln.amount_inr}" for ln in note.lines)])
    digest = hashlib.sha256(canonical.encode()).hexdigest()

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import simpleSplit

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4, invariant=1)
    pdf.setTitle(f"Debit Note {note.dn_number}")
    width, height = A4
    y = height - 18 * mm

    def line(text, size=10, bold=False, dy=6 * mm):
        nonlocal y
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        for part in simpleSplit(str(text), pdf._fontname, size,
                                width - 36 * mm):
            pdf.drawString(18 * mm, y, part)
            y -= dy
            if y < 20 * mm:
                pdf.showPage()
                y = height - 18 * mm

    line("Digital FPA — Customer Debit Note", 16, True, 8 * mm)
    line(f"Debit Note No: {note.dn_number}", 12, True)
    line(f"Complaint: {complaint.complaint_no} · "
         f"Customer: {complaint.customer_name}")
    line(f"Part: {complaint.part.part_number if complaint.part else '-'}"
         f" · Affected lot: {complaint.affected_lot_code or 'No Data'}"
         f" · Reported qty: {complaint.reported_qty}")
    line(f"Linked NCR: {complaint.ncr.ncr_number if complaint.ncr else '-'}"
         f" · Severity: {complaint.severity}")
    y -= 2 * mm
    line("Charge lines (server-computed, INR)", 11, True)
    for ln in note.lines:
        line(f"{ln.charge_type} — {ln.description}: "
             f"{ln.qty} × {format_inr(ln.rate_inr)} = "
             f"{format_inr(ln.amount_inr)}")
    line(f"Subtotal: {format_inr(note.subtotal_inr)}", 11, True)
    line(f"Tax note: {note.tax_note or 'No Data'}")
    line(f"Total (INR): {format_inr(note.total_inr)}", 13, True,
         8 * mm)
    line(f"Prepared by: {note.creator.full_name if note.creator else '-'}"
         f" · Approved by (QM, four-eyes): "
         f"{note.approver.full_name if note.approver else '-'}")
    line("Approved at: " + (
        _aware(note.approved_at).astimezone(IST)
        .strftime("%d %b %Y, %I:%M %p IST")
        if note.approved_at else "-"))
    line(f"ERP reference (erp_ref_no): {note.erp_ref_no or 'Pending ERP posting'}")
    y -= 2 * mm
    line("Accounting boundary: this document is a quality claim "
         "calculation and QM sign-off for Finance/Tally entry. It "
         "is NOT a GST tax invoice, e-credit note (IRN) or GL "
         "posting — those remain in the ERP.", 9)
    line(f"SHA-256 (canonical content): {digest}", 8)
    pdf.showPage()
    pdf.save()
    audit(db, user, "DEBIT_NOTE_PDF", "debit_note", note.id,
          after={"dn_number": note.dn_number, "sha256": digest})
    return note, buf.getvalue()
