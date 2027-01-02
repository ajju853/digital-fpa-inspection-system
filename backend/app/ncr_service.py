"""NCR + 8D / CAPA service (Phase 3).

Severity-based gates (the correction this phase is built around):
- MINOR: correction/containment only — close needs >=1 verified
  CORRECTION/CONTAINMENT action and no unverified one. No 8D stage,
  5-Why, CAPA-corrective or effectiveness requirement.
- MAJOR/CRITICAL: full 8D. Stage advances one step at a time with
  per-stage prerequisites; close needs stage D8, >=3 five-whys,
  >=1 CORRECTIVE and every CORRECTIVE verified, effectiveness PASS
  (independent checker), and a D7 preventive note.
Severity may be escalated at any time while open (audited); a
downgrade is denied — the stricter discipline, once triggered by a
serious defect, is never quietly relaxed.

Four-eyes: a CAPA action's owner can never verify it; the
effectiveness checker can never be the NCR owner. Denied attempts
(RBAC, four-eyes, gate blocks) are audit-logged as NCR_DENIED and
committed BEFORE the 403/409 is raised, mirroring containment.
"""
import hashlib
import os
import re
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from . import containment_models as cm
from . import models
from . import ncr_models as nm
from .config import get_settings
from .deps import ApiError
from .gauge_service import today_ist
from .schemas import utc_iso
from .security import escape_like
from .services import audit, notify, notify_role
from .upload_validation import InvalidImageError, sanitize_image_bytes

IST = ZoneInfo("Asia/Kolkata")
settings = get_settings()
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def _clean(value, field, required=True, max_length=4000):
    text_value = str(value or "").strip()
    if required and not text_value:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is required",
                       {"fields": {field: ["required"]}})
    if len(text_value) > max_length:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is too long",
                       {"fields": {field: ["too long"]}})
    return text_value or None


def _parse_date(value, field):
    if value in (None, ""):
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be YYYY-MM-DD",
                       {"fields": {field: ["invalid date"]}})


def deny(db: Session, user, action: str, ncr_id, reason: str,
         status_code: int, code: str, message: str, details=None):
    """Audit-log a denied NCR attempt, commit, then raise."""
    audit(db, user, "NCR_DENIED", "ncr_record", ncr_id,
          after={"attempted_action": action, "reason": reason,
                 "status_code": status_code})
    db.commit()
    raise ApiError(status_code, code, message, details or {})


def _requires_full(record) -> bool:
    """Full-8D discipline: MAJOR/CRITICAL, or a SCAR whose
    discipline is FULL_8D (even if a legacy row kept MINOR)."""
    return bool(record.requires_full_8d
                or (record.is_scar
                    and record.scar_discipline == "FULL_8D"))


def _invalidate_effectiveness(record, *, clear_fail=False) -> bool:
    """A PASS/MONITORING verdict no longer stands when its basis
    changes (action rejected, new corrective, 5-Why edit,
    escalation). SCAR clean-lot monitoring restarts from zero.
    FAIL is only cleared by a NEW corrective action (clear_fail),
    never by rejecting/editing the old plan. Returns True if a
    recorded verdict was invalidated."""
    if record.effectiveness_status == "NOT_CHECKED":
        return False
    if record.effectiveness_status == "FAIL" and not clear_fail:
        return False
    record.effectiveness_status = "NOT_CHECKED"
    record.effectiveness_note = None
    record.effectiveness_checked_by = None
    record.effectiveness_checked_at = None
    if record.is_scar:
        record.effectiveness_clean_lots_count = 0
        record.effectiveness_started_at = None
    return True


def _why_rows(db: Session, record_id):
    return (db.query(nm.NcrFiveWhy).filter_by(ncr_id=record_id)
            .order_by(nm.NcrFiveWhy.level).all())


def _whys_valid(rows, *, minimum=3) -> bool:
    """Contiguous levels from 1, exactly one root cause, and the
    root is the deepest level."""
    levels = [w.level for w in rows]
    if len(rows) < minimum or levels != list(range(1, len(rows) + 1)):
        return False
    roots = [w.level for w in rows if w.is_root_cause]
    return roots == [levels[-1]]


def _scar_reopen_cutoff(db: Session, record):
    """When this SCAR was last re-opened (audit trail is the
    durable record; no reopened_at column). Actions verified
    before this instant belong to the failed cycle."""
    if not record.is_scar or not record.reopened_count:
        return None
    row = (db.query(models.AuditLog.created_at)
           .filter(models.AuditLog.action == "SCAR_REOPENED",
                   models.AuditLog.entity_type == "ncr_record",
                   models.AuditLog.entity_id == record.id)
           .order_by(models.AuditLog.created_at.desc()).first())
    return _aware(row[0]) if row and row[0] else None


# ---------------- serialization ----------------

def _aware(value):
    return (value if value.tzinfo else
            value.replace(tzinfo=timezone.utc))


def _overdue(due, status) -> bool:
    return bool(due and status in ("OPEN", "IN_PROGRESS")
                and due < today_ist())


def action_out(a: nm.CapaAction) -> dict:
    return {
        "id": str(a.id), "ncr_id": str(a.ncr_id),
        "ncr_number": a.ncr.ncr_number if a.ncr else None,
        "action_type": a.action_type, "description": a.description,
        "owner_id": str(a.owner_id),
        "owner_name": a.owner.full_name if a.owner else None,
        "due_date": a.due_date.isoformat() if a.due_date else None,
        "status": a.status, "is_overdue": _overdue(a.due_date, a.status),
        "completion_note": a.completion_note,
        "evidence_photo_key": a.evidence_photo_key,
        "evidence_content_type": a.evidence_content_type,
        "evidence_sha256": a.evidence_sha256,
        "evidence_size_bytes": a.evidence_size_bytes,
        "completed_by": str(a.completed_by) if a.completed_by else None,
        "completed_at": utc_iso(a.completed_at),
        "verified_by": str(a.verified_by) if a.verified_by else None,
        "verified_by_name": (a.verified_by_user.full_name
                             if a.verified_by_user else None),
        "verified_at": utc_iso(a.verified_at),
        "verification_note": a.verification_note,
        "version": a.version,
        "created_at": utc_iso(a.created_at),
        "updated_at": utc_iso(a.updated_at),
    }


def why_out(w: nm.NcrFiveWhy) -> dict:
    return {"id": str(w.id), "ncr_id": str(w.ncr_id), "level": w.level,
            "question": w.question, "answer": w.answer,
            "evidence_note": w.evidence_note,
            "is_root_cause": bool(w.is_root_cause)}


def close_blockers(db: Session, record: nm.NcrRecord) -> list[str]:
    """Human-readable reasons this NCR cannot close yet (empty = ready).
    Single source for the close gate and the UI checklist.

    Universal gates (every severity, SCAR included): an
    effectiveness FAIL blocks closure, and ANY action that is not
    VERIFIED blocks closure — an open preventive/containment
    action cannot be left behind by closing the record."""
    if record.status != "OPEN":
        return [f"NCR is already {record.status}"]
    actions = db.query(nm.CapaAction).filter_by(ncr_id=record.id).all()
    blockers: list[str] = []
    if record.effectiveness_status == "FAIL":
        blockers.append(
            "Effectiveness check FAILED: a new corrective action "
            "must be implemented and verified before closure")
    unverified = [a for a in actions if a.status != "VERIFIED"]
    if unverified:
        kinds = ", ".join(sorted({a.action_type for a in unverified}))
        blockers.append(
            f"Every action must be verified before closure "
            f"({len(unverified)} not verified: {kinds})")
    if record.is_scar:
        # SQM-3 SCAR closure: supplier reply logged by QE (internal
        # only) + effectiveness proven over the next N clean lots.
        # A promise to "check more carefully" never closes a SCAR.
        if not (record.supplier_response_summary or "").strip():
            blockers.append(
                "SCAR: supplier response must be logged by QE/QM "
                "(internal-only V1) before closure")
        required = record.effectiveness_clean_lots_required or 3
        if record.effectiveness_clean_lots_count < required:
            blockers.append(
                f"SCAR: effectiveness needs {required} clean "
                f"incoming lots after corrective action "
                f"({record.effectiveness_clean_lots_count}/"
                f"{required} so far)")
        cutoff = _scar_reopen_cutoff(db, record)
        if cutoff is not None and not any(
                a.action_type == "CORRECTIVE"
                and a.status == "VERIFIED" and a.verified_at
                and _aware(a.verified_at) > cutoff for a in actions):
            blockers.append(
                "SCAR: a new CORRECTIVE action verified after the "
                "re-open is required (the previous cycle's verified "
                "action does not count)")
    if not _requires_full(record):
        corrections = [a for a in actions if a.action_type
                       in ("CORRECTION", "CONTAINMENT")]
        if not any(a.status == "VERIFIED" for a in corrections):
            blockers.append(
                "MINOR: a correction/containment action must be "
                "done and verified")
        return blockers
    if record.current_stage != "D8":
        blockers.append(
            f"{record.severity}: full 8D required — currently "
            f"{record.current_stage}, must reach D8")
    # D3 containment must still stand at closure: clearing the
    # summary after passing the D4 gate (same-stage field edit)
    # cannot erase the containment record from a closing 8D.
    contained = (
        bool((record.containment_summary or "").strip())
        or record.quarantine_id is not None
        or any(a.action_type == "CONTAINMENT"
               and a.status in ("DONE", "VERIFIED")
               for a in actions))
    if not contained:
        blockers.append(
            f"{record.severity}: D3 containment (summary, "
            "quarantine hold, or done CONTAINMENT action) "
            "is required")
    rows = _why_rows(db, record.id)
    if not _whys_valid(rows):
        blockers.append(
            f"{record.severity}: 5-Why root cause needs at least "
            "3 contiguous levels from 1 with exactly one root "
            f"cause at the deepest level (has {len(rows)})")
    corrective = [a for a in actions if a.action_type == "CORRECTIVE"]
    if not corrective:
        blockers.append(
            f"{record.severity}: at least one CORRECTIVE action "
            "is required")
    if record.effectiveness_status != "PASS":
        blockers.append(
            f"{record.severity}: effectiveness check must PASS "
            f"(currently {record.effectiveness_status})")
    if not (record.preventive_summary or "").strip():
        blockers.append(
            f"{record.severity}: D7 preventive note (CP/SOP "
            "update) is required")
    return blockers

def record_out(db: Session, record: nm.NcrRecord, detail=False) -> dict:
    out = {
        "id": str(record.id), "ncr_number": record.ncr_number,
        "client_event_id": record.client_event_id,
        "source_type": record.source_type,
        "inspection_id": (str(record.inspection_id)
                          if record.inspection_id else None),
        "inspection_number": (record.inspection.inspection_number
                              if record.inspection else None),
        "quarantine_id": (str(record.quarantine_id)
                          if record.quarantine_id else None),
        "hold_tag_no": (record.quarantine.hold_tag_no
                        if record.quarantine else None),
        "alert_id": str(record.alert_id) if record.alert_id else None,
        "machine_id": (str(record.machine_id)
                           if record.machine_id else None),
        "machine_code": record.machine.code if record.machine else None,
        "machine_name": record.machine.name if record.machine else None,
        "area_id": (str(record.area_id)
                        if record.area_id else None),
        "area_code": record.area.code if record.area else None,
        "part_id": str(record.part_id),
        "part_number": record.part.part_number if record.part else None,
        "part_revision_id": (str(record.part_revision_id)
                             if record.part_revision_id else None),
        "revision_code": (record.part_revision.revision_code
                          if record.part_revision else None),
        "severity": record.severity,
        "requires_full_8d": _requires_full(record),
        "status": record.status, "is_open": record.is_open,
        "current_stage": record.current_stage,
        "stage_label": nm.STAGE_LABELS.get(record.current_stage),
        "problem_statement": record.problem_statement,
        "containment_summary": record.containment_summary,
        "preventive_summary": record.preventive_summary,
        "team_user_ids": list(record.team_user_ids or []),
        "owner_id": str(record.owner_id),
        "owner_name": record.owner.full_name if record.owner else None,
        "created_by": str(record.created_by),
        "creator_name": (record.creator.full_name
                         if record.creator else None),
        "due_date": (record.due_date.isoformat()
                     if record.due_date else None),
        "is_overdue": bool(record.is_open and record.due_date
                           and record.due_date < today_ist()),
        "effectiveness_status": record.effectiveness_status,
        "effectiveness_note": record.effectiveness_note,
        "effectiveness_checked_by": (
            str(record.effectiveness_checked_by)
            if record.effectiveness_checked_by else None),
        "effectiveness_checked_by_name": (
            record.effectiveness_checker.full_name
            if record.effectiveness_checker else None),
        "effectiveness_checked_at": utc_iso(
            record.effectiveness_checked_at),
        "effectiveness_due_date": (
            record.effectiveness_due_date.isoformat()
            if record.effectiveness_due_date else None),
        "ncr_kind": record.ncr_kind,
        "is_scar": record.is_scar,
        "scar_discipline": record.scar_discipline,
        "supplier_id": (str(record.supplier_id)
                        if record.supplier_id else None),
        "supplier_code": (record.supplier.supplier_code
                          if record.supplier else None),
        "supplier_name": (record.supplier.legal_name
                          if record.supplier else None),
        "material_batch_id": (str(record.material_batch_id)
                              if record.material_batch_id else None),
        "internal_lot_code": (record.material_batch.internal_lot_code
                              if record.material_batch else None),
        "supplier_batch_no": (record.material_batch.supplier_batch_no
                              if record.material_batch else None),
        "iqc_inspection_id": (str(record.iqc_inspection_id)
                              if record.iqc_inspection_id else None),
        "defect_category": record.defect_category,
        "supplier_response_due_at": utc_iso(
            record.supplier_response_due_at),
        "supplier_response_summary": record.supplier_response_summary,
        "supplier_response_received_at": utc_iso(
            record.supplier_response_received_at),
        "supplier_response_logged_by": (
            str(record.supplier_response_logged_by)
            if record.supplier_response_logged_by else None),
        "supplier_response_overdue": bool(
            record.is_scar and record.is_open
            and record.supplier_response_due_at
            and not record.supplier_response_received_at
            and _aware(record.supplier_response_due_at)
            < datetime.now(timezone.utc)),
        "effectiveness_clean_lots_required":
            record.effectiveness_clean_lots_required,
        "effectiveness_clean_lots_count":
            record.effectiveness_clean_lots_count,
        "effectiveness_started_at": utc_iso(
            record.effectiveness_started_at),
        "reopened_count": record.reopened_count,
        "closed_by": str(record.closed_by) if record.closed_by else None,
        "closed_by_name": (record.closed_by_user.full_name
                           if record.closed_by_user else None),
        "closed_at": utc_iso(record.closed_at),
        "closure_note": record.closure_note,
        "version": record.version,
        "created_at": utc_iso(record.created_at),
        "updated_at": utc_iso(record.updated_at),
    }
    if detail:
        whys = (db.query(nm.NcrFiveWhy).filter_by(ncr_id=record.id)
                .order_by(nm.NcrFiveWhy.level).all())
        actions = (db.query(nm.CapaAction)
                   .options(joinedload(nm.CapaAction.owner),
                            joinedload(nm.CapaAction.verified_by_user),
                            joinedload(nm.CapaAction.ncr))
                   .filter_by(ncr_id=record.id)
                   .order_by(nm.CapaAction.created_at,
                             nm.CapaAction.id).all())
        out["five_whys"] = [why_out(w) for w in whys]
        out["actions"] = [action_out(a) for a in actions]
        out["close_blockers"] = close_blockers(db, record)
        out["can_close"] = not out["close_blockers"]
    return out


def _load(db: Session, record_id):
    return (db.query(nm.NcrRecord)
            .options(joinedload(nm.NcrRecord.machine),
                     joinedload(nm.NcrRecord.area),
                     joinedload(nm.NcrRecord.part),
                     joinedload(nm.NcrRecord.part_revision),
                     joinedload(nm.NcrRecord.inspection),
                     joinedload(nm.NcrRecord.quarantine),
                     joinedload(nm.NcrRecord.owner),
                     joinedload(nm.NcrRecord.creator),
                     joinedload(nm.NcrRecord.closed_by_user),
                     joinedload(nm.NcrRecord.effectiveness_checker),
                     joinedload(nm.NcrRecord.supplier),
                     joinedload(nm.NcrRecord.material_batch))
            .filter(nm.NcrRecord.id == record_id).first())


def get_record(db: Session, record_id) -> nm.NcrRecord:
    record = _load(db, record_id)
    if record is None:
        raise ApiError(404, "NOT_FOUND", "NCR not found")
    return record


def get_action(db: Session, action_id) -> nm.CapaAction:
    action = (db.query(nm.CapaAction)
              .options(joinedload(nm.CapaAction.owner),
                       joinedload(nm.CapaAction.verified_by_user),
                       joinedload(nm.CapaAction.ncr))
              .filter(nm.CapaAction.id == action_id).first())
    if action is None:
        raise ApiError(404, "NOT_FOUND", "CAPA action not found")
    return action


def summary(db: Session, *, exclude_scar=False) -> dict:
    # SQL aggregates only: loading every open+closed NCR ORM row
    # cost ~424ms at 5200 rows (load test). _requires_full in SQL:
    # MAJOR/CRITICAL severity, or a SCAR with FULL_8D discipline.
    # exclude_scar scopes the open counts only (closed TAT always
    # includes SCARs), exactly as before.
    requires_full = or_(
        nm.NcrRecord.severity.in_(nm.FULL_8D_SEVERITIES),
        and_(nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
             nm.NcrRecord.scar_discipline == "FULL_8D"))
    open_query = (
        db.query(func.count(nm.NcrRecord.id),
                 func.coalesce(func.sum(case(
                     (requires_full, 1), else_=0)), 0))
        .filter(nm.NcrRecord.status == "OPEN"))
    if exclude_scar:
        open_query = open_query.filter(
            nm.NcrRecord.ncr_kind != "SUPPLIER_SCAR")
    open_ncrs, open_major_critical = open_query.one()
    today = today_ist()
    overdue_actions = (db.query(func.count(nm.CapaAction.id))
                       .filter(nm.CapaAction.status.in_(
                                   ("OPEN", "IN_PROGRESS")),
                               nm.CapaAction.due_date.isnot(None),
                               nm.CapaAction.due_date < today)
                       .scalar() or 0)
    # Average closure days in SQL; epoch extraction is the one
    # dialect-specific piece (PostgreSQL interval vs SQLite
    # julianday). Stored timestamps are UTC on both.
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        avg_days = func.avg(func.extract(
            "epoch", nm.NcrRecord.closed_at
            - nm.NcrRecord.created_at)) / 86400
    else:
        avg_days = func.avg(
            func.julianday(nm.NcrRecord.closed_at)
            - func.julianday(nm.NcrRecord.created_at))
    tat_value = (db.query(avg_days)
                 .filter(nm.NcrRecord.status == "CLOSED",
                         nm.NcrRecord.closed_at.isnot(None))
                 .scalar())
    tat = (round(float(tat_value), 2)
           if tat_value is not None else None)
    root_causes = (db.query(func.count(nm.NcrFiveWhy.id))
                   .filter(nm.NcrFiveWhy.is_root_cause.is_(True))
                   .scalar() or 0)
    return {
        "open_ncrs": int(open_ncrs),
        "open_major_critical": int(open_major_critical),
        "open_minor": int(open_ncrs) - int(open_major_critical),
        "overdue_capas": int(overdue_actions),
        "avg_closure_days": tat,
        "repeat_root_causes": int(root_causes),
    }


def list_records(db: Session, *, status=None, severity=None, stage=None,
                 owner_id=None, machine_id=None, part_id=None,
                 overdue=False, q=None, page=1, page_size=50,
                 ncr_kind=None, supplier_id=None,
                 scar_overdue=False, exclude_scar=False):
    query = (db.query(nm.NcrRecord)
             .options(joinedload(nm.NcrRecord.machine),
                      joinedload(nm.NcrRecord.area),
                      joinedload(nm.NcrRecord.part),
                      joinedload(nm.NcrRecord.part_revision),
                      joinedload(nm.NcrRecord.inspection),
                      joinedload(nm.NcrRecord.quarantine),
                      joinedload(nm.NcrRecord.owner),
                      joinedload(nm.NcrRecord.creator),
                      joinedload(nm.NcrRecord.closed_by_user),
                      joinedload(nm.NcrRecord.effectiveness_checker),
                      joinedload(nm.NcrRecord.supplier),
                      joinedload(nm.NcrRecord.material_batch)))
    if status:
        statuses = [s.strip().upper() for s in str(status).split(",")
                    if s.strip()]
        unknown = [s for s in statuses if s not in nm.NCR_STATUSES]
        if unknown:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown status: {unknown[0]}",
                           {"fields": {"status": ["unknown"]}})
        query = query.filter(nm.NcrRecord.status.in_(statuses))
    if severity:
        severities = [s.strip().upper()
                      for s in str(severity).split(",") if s.strip()]
        unknown = [s for s in severities if s not in nm.SEVERITIES]
        if unknown:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown severity: {unknown[0]}",
                           {"fields": {"severity": ["unknown"]}})
        query = query.filter(nm.NcrRecord.severity.in_(severities))
    if stage:
        stage = str(stage).strip().upper()
        if stage not in nm.STAGES:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown stage: {stage}",
                           {"fields": {"stage": ["unknown"]}})
        query = query.filter(nm.NcrRecord.current_stage == stage)
    if exclude_scar:
        # SCAR read scope (sqm:reports / sqm:scar_manage) also
        # applies on the shared NCR list: an Inspector's ncr:read
        # must not surface supplier defect/response records.
        query = query.filter(nm.NcrRecord.ncr_kind != "SUPPLIER_SCAR")
    if ncr_kind:
        kind = str(ncr_kind).strip().upper()
        if kind not in nm.NCR_KINDS:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Unknown ncr_kind: {kind}",
                           {"fields": {"ncr_kind": ["unknown"]}})
        query = query.filter(nm.NcrRecord.ncr_kind == kind)
    if supplier_id:
        query = query.filter(nm.NcrRecord.supplier_id == supplier_id)
    if owner_id:
        query = query.filter(nm.NcrRecord.owner_id == owner_id)
    if machine_id:
        query = query.filter(nm.NcrRecord.machine_id == machine_id)
    if part_id:
        query = query.filter(nm.NcrRecord.part_id == part_id)
    if overdue:
        query = query.filter(nm.NcrRecord.status == "OPEN",
                             nm.NcrRecord.due_date.isnot(None),
                             nm.NcrRecord.due_date < today_ist())
    if scar_overdue:
        # Supplier-response overdue, filtered in SQL BEFORE
        # count/pagination (never page-then-filter).
        query = query.filter(
            nm.NcrRecord.ncr_kind == "SUPPLIER_SCAR",
            nm.NcrRecord.status == "OPEN",
            nm.NcrRecord.supplier_response_due_at.isnot(None),
            nm.NcrRecord.supplier_response_due_at
            < datetime.now(timezone.utc),
            nm.NcrRecord.supplier_response_received_at.is_(None))
    if q:
        # Escape LIKE wildcards: q=% / q=_ are literal search text,
        # never a pattern that dumps/pattern-matches every NCR.
        like = f"%{escape_like(str(q).strip())}%"
        query = query.filter(
            (nm.NcrRecord.ncr_number.ilike(like, escape="\\"))
            | (nm.NcrRecord.problem_statement.ilike(like, escape="\\")))
    total = query.count()
    rows = (query.order_by(nm.NcrRecord.created_at.desc(),
                           nm.NcrRecord.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"data": [record_out(db, r) for r in rows], "total": total,
            "page": page, "page_size": page_size,
            "summary": summary(db, exclude_scar=exclude_scar)}


def my_actions(db: Session, user, *, include_done=False):
    query = (db.query(nm.CapaAction)
             .options(joinedload(nm.CapaAction.owner),
                      joinedload(nm.CapaAction.verified_by_user),
                      joinedload(nm.CapaAction.ncr))
             .join(nm.NcrRecord, nm.CapaAction.ncr_id == nm.NcrRecord.id)
             .filter(nm.CapaAction.owner_id == user.id,
                     nm.NcrRecord.status == "OPEN"))
    if not include_done:
        query = query.filter(nm.CapaAction.status.in_(
            ("OPEN", "IN_PROGRESS")))
    rows = query.order_by(nm.CapaAction.due_date.is_(None),
                          nm.CapaAction.due_date,
                          nm.CapaAction.created_at).all()
    return {"data": [action_out(a) for a in rows], "total": len(rows)}


def assignees(db: Session):
    """Minimal user picker for NCR/CAPA assignment (QE has no
    users:read): id + name + role codes only, active users who
    hold ncr:update_own (an assignee without it could never
    complete the action)."""
    users = (db.query(models.User)
             .options(joinedload(models.User.roles)
                      .joinedload(models.Role.permissions))
             .filter(models.User.is_active.is_(True))
             .order_by(models.User.full_name).all())
    users = [u for u in users if "ncr:update_own" in {
        p.code for r in u.roles for p in r.permissions}]
    return {"data": [{"id": str(u.id), "full_name": u.full_name,
                      "username": u.username,
                      "roles": [r.code for r in u.roles]}
                     for u in users],
            "total": len(users)}


# ---------------- create ----------------

def _next_number(db: Session) -> str:
    year = datetime.now(IST).year
    prefix = f"NCR-{year}-"
    numbers = (db.query(nm.NcrRecord.ncr_number)
               .filter(nm.NcrRecord.ncr_number.like(f"{prefix}%")).all())
    highest = 0
    for (number,) in numbers:
        match = re.fullmatch(r"NCR-\d{4}-(\d+)", number or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1:04d}"


def _active_user(db, user_id, field):
    user = (db.query(models.User)
            .filter(models.User.id == user_id,
                    models.User.is_active.is_(True)).first())
    if user is None:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} not found",
                       {"fields": {field: ["not found"]}})
    return user


def _assignee_user(db, user_id, field):
    """An assignee (NCR/SCAR owner, CAPA action owner) must be an
    active user holding ncr:update_own — otherwise the assigned
    work can never be completed by them (Admin/Store view-only
    or receiving roles are not assignable)."""
    user = (db.query(models.User)
            .options(joinedload(models.User.roles)
                     .joinedload(models.Role.permissions))
            .filter(models.User.id == user_id,
                    models.User.is_active.is_(True)).first())
    if user is None:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} not found",
                       {"fields": {field: ["not found"]}})
    if "ncr:update_own" not in {p.code for r in user.roles
                                for p in r.permissions}:
        raise ApiError(
            422, "VALIDATION_ERROR",
            f"{field} must hold ncr:update_own to be assigned "
            "NCR/CAPA work",
            {"fields": {field: ["missing ncr:update_own"]}})
    return user


def _check_create_replay(db, user, existing, payload):
    """Offline-queue replay scope (mirrors containment/changeover):
    a known client_event_id is a duplicate success ONLY for the
    creator re-sending the same NCR. A different actor, or any
    provided field that disagrees with the recorded NCR, is an
    audited 409 — never a false success that silently drops the
    second NCR from the client's queue as "synced". Omitted fields
    are not compared (derived machine/part may be omitted)."""
    def mismatch():
        deny(db, user, "CREATE", existing.id,
             "client_event_mismatch", 409, "CONFLICT",
             "client_event_id was already used for a different "
             "actor or NCR payload")
    if existing.created_by != user.id or existing.is_scar:
        mismatch()
    for field in ("inspection_id", "quarantine_id", "alert_id",
                  "machine_id", "part_id", "part_revision_id",
                  "owner_id"):
        provided = payload.get(field)
        if provided is not None \
                and str(provided) != str(getattr(existing, field)):
            mismatch()
    problem = payload.get("problem_statement")
    if problem is not None and str(problem).strip() \
            != existing.problem_statement:
        mismatch()
    severity = payload.get("severity")
    if severity is not None and str(severity).strip().upper() \
            != existing.severity:
        mismatch()
    source = payload.get("source_type")
    if source is not None:
        source = str(source).strip().upper()
        # MANUAL + inspection_id is stored as FPA_NG (derived).
        if not (source == "MANUAL" and payload.get("inspection_id")) \
                and source != existing.source_type:
            mismatch()


def create_ncr(db: Session, user, payload: dict):
    """Returns (record, replayed). Caller commits."""
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", max_length=128)
    existing = (db.query(nm.NcrRecord)
                .filter_by(client_event_id=client_event_id).first())
    if existing is not None:
        _check_create_replay(db, user, existing, payload)
        return _load(db, existing.id), True

    if str(payload.get("ncr_kind") or "").strip().upper() == \
            "SUPPLIER_SCAR":
        raise ApiError(422, "VALIDATION_ERROR",
                       "Supplier SCARs are issued via "
                       "POST /api/v1/sqm/scars (from a rejected IQC "
                       "lot), not the internal NCR route",
                       {"fields": {"ncr_kind": ["use /sqm/scars"]}})
    severity = str(payload.get("severity") or "MAJOR").strip().upper()
    if severity not in nm.SEVERITIES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown severity",
                       {"fields": {"severity": [
                           "MINOR, MAJOR or CRITICAL"]}})
    source_type = str(payload.get("source_type")
                      or "MANUAL").strip().upper()

    inspection = quarantine = alert = None
    if payload.get("inspection_id"):
        inspection = (db.query(models.Inspection)
                      .options(joinedload(
                          models.Inspection.part_revision))
                      .filter(models.Inspection.id
                              == payload["inspection_id"]).first())
        if inspection is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Inspection not found",
                           {"fields": {"inspection_id": ["not found"]}})
        if source_type == "MANUAL":
            source_type = "FPA_NG"
    if payload.get("quarantine_id"):
        quarantine = (db.query(cm.QuarantineRecord)
                      .filter(cm.QuarantineRecord.id
                              == payload["quarantine_id"]).first())
        if quarantine is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Quarantine hold not found",
                           {"fields": {"quarantine_id": ["not found"]}})
        if quarantine.status not in cm.OPEN_QUARANTINE_STATUSES:
            deny(db, user, "CREATE", quarantine.id,
                 "quarantine_closed", 409, "CONFLICT",
                 f"Hold {quarantine.hold_tag_no} is "
                 f"{quarantine.status}; a new NCR needs an open hold")
        if quarantine.ncr_id:
            # Never overwrite an existing link, even a closed NCR's:
            # the hold's containment history belongs to that record.
            linked = db.get(nm.NcrRecord, quarantine.ncr_id)
            deny(db, user, "CREATE",
                 linked.id if linked else quarantine.id,
                 "quarantine_already_linked", 409, "CONFLICT",
                 f"Hold {quarantine.hold_tag_no} already has "
                 f"{linked.ncr_number if linked else 'an NCR'} linked")
        reverse = (db.query(nm.NcrRecord)
                   .filter(nm.NcrRecord.quarantine_id
                           == quarantine.id).first())
        if reverse is not None:
            deny(db, user, "CREATE", reverse.id,
                 "quarantine_already_linked", 409, "CONFLICT",
                 f"Hold {quarantine.hold_tag_no} already has "
                 f"{reverse.ncr_number} linked")
    if payload.get("alert_id"):
        from .intelligence import models as im
        alert = (db.query(im.RepeatDefectAlert)
                 .filter(im.RepeatDefectAlert.id
                         == payload["alert_id"]).first())
        if alert is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Repeat-defect alert not found",
                           {"fields": {"alert_id": ["not found"]}})
        if source_type == "MANUAL":
            source_type = "REPEAT_ALERT"
    if source_type not in nm.SOURCE_TYPES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown source_type",
                       {"fields": {"source_type": [
                           "FPA_NG, PATROL_NG, REPEAT_ALERT or MANUAL"]}})
    # Source labels are evidence, not free text: IQC_REJECT is
    # reserved for SCARs issued from a rejected IQC lot, and
    # FPA_NG / REPEAT_ALERT require the linked record they claim.
    if source_type == "IQC_REJECT":
        raise ApiError(422, "VALIDATION_ERROR",
                       "IQC_REJECT NCRs are supplier SCARs issued "
                       "via POST /api/v1/sqm/scars",
                       {"fields": {"source_type": ["use /sqm/scars"]}})
    if source_type == "FPA_NG" and inspection is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "FPA_NG source requires inspection_id",
                       {"fields": {"inspection_id": ["required"]}})
    if source_type == "REPEAT_ALERT" and alert is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "REPEAT_ALERT source requires alert_id",
                       {"fields": {"alert_id": ["required"]}})

    machine_id = (payload.get("machine_id")
                  or (inspection.machine_id if inspection else None)
                  or (quarantine.machine_id if quarantine else None)
                  or (alert.machine_id if alert else None))
    if not machine_id:
        raise ApiError(422, "VALIDATION_ERROR", "machine_id is required",
                       {"fields": {"machine_id": ["required"]}})
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if machine is None:
        raise ApiError(422, "VALIDATION_ERROR", "Machine not found",
                       {"fields": {"machine_id": ["not found"]}})
    for linked, label in ((inspection, "inspection_id"),
                          (quarantine, "quarantine_id")):
        if linked is not None and linked.machine_id != machine.id:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"{label} belongs to a different machine",
                           {"fields": {label: ["machine mismatch"]}})

    revision_id = (payload.get("part_revision_id")
                   or (inspection.part_revision_id if inspection else None)
                   or (quarantine.part_revision_id if quarantine else None))
    revision = None
    if revision_id:
        revision = (db.query(models.PartRevision)
                    .filter(models.PartRevision.id == revision_id).first())
        if revision is None:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Part revision not found",
                           {"fields": {"part_revision_id": ["not found"]}})
    part_id = (payload.get("part_id")
               or (revision.part_id if revision else None)
               or (quarantine.part_id if quarantine else None))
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
    # Linked source records must describe the same machine/part:
    # an NCR cannot borrow an inspection/hold/alert from one
    # part and file it against another.
    if inspection is not None and inspection.part_revision is not None \
            and inspection.part_revision.part_id != part.id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "inspection_id belongs to a different part",
                       {"fields": {"inspection_id": ["part mismatch"]}})
    if quarantine is not None and quarantine.part_id is not None \
            and quarantine.part_id != part.id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "quarantine_id belongs to a different part",
                       {"fields": {"quarantine_id": ["part mismatch"]}})
    if quarantine is not None and quarantine.part_revision_id \
            and revision is not None \
            and quarantine.part_revision_id != revision.id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "quarantine_id belongs to a different part "
                       "revision",
                       {"fields": {"quarantine_id": [
                           "revision mismatch"]}})
    if quarantine is not None and inspection is not None:
        if inspection.batch_lot and quarantine.batch_lot \
                and inspection.batch_lot.strip().casefold() \
                != quarantine.batch_lot.strip().casefold():
            raise ApiError(422, "VALIDATION_ERROR",
                           "quarantine_id batch/lot does not match "
                           "the inspection batch/lot",
                           {"fields": {"quarantine_id": [
                               "batch/lot mismatch"]}})
        if inspection.material_batch_id \
                and quarantine.material_batch_id \
                and inspection.material_batch_id \
                != quarantine.material_batch_id:
            raise ApiError(422, "VALIDATION_ERROR",
                           "quarantine_id material lot does not "
                           "match the inspection material lot",
                           {"fields": {"quarantine_id": [
                               "material lot mismatch"]}})
    if alert is not None and alert.machine_id is not None \
            and alert.machine_id != machine.id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "alert_id belongs to a different machine",
                       {"fields": {"alert_id": ["machine mismatch"]}})

    owner_id = payload.get("owner_id") or user.id
    _assignee_user(db, owner_id, "owner_id")
    team = payload.get("team_user_ids") or []
    if not isinstance(team, list) or len(team) > 50:
        raise ApiError(422, "VALIDATION_ERROR",
                       "team_user_ids must be a list of user ids",
                       {"fields": {"team_user_ids": ["invalid"]}})
    team_ids = []
    for member in team:
        try:
            member_id = uuid.UUID(str(member))
        except (ValueError, TypeError):
            raise ApiError(422, "VALIDATION_ERROR",
                           "team_user_ids contains an invalid user id",
                           {"fields": {"team_user_ids": ["invalid"]}})
        _active_user(db, member_id, "team_user_ids")
        if str(member_id) not in team_ids:
            team_ids.append(str(member_id))

    problem = _clean(payload.get("problem_statement"),
                     "problem_statement")
    record = None
    for _attempt in range(5):
        record = nm.NcrRecord(
            ncr_number=_next_number(db),
            client_event_id=client_event_id, source_type=source_type,
            inspection_id=inspection.id if inspection else None,
            quarantine_id=quarantine.id if quarantine else None,
            # Carry the material lot from the source inspection /
            # hold so genealogy and material-scoped checks see
            # this NCR (SCARs already set it from the IQC batch).
            material_batch_id=(
                inspection.material_batch_id if inspection
                and inspection.material_batch_id else
                quarantine.material_batch_id if quarantine else None),
            alert_id=alert.id if alert else None,
            machine_id=machine.id, area_id=machine.area_id,
            part_id=part.id,
            part_revision_id=revision.id if revision else None,
            severity=severity, status="OPEN", current_stage="D1",
            problem_statement=problem,
            containment_summary=_clean(
                payload.get("containment_summary"),
                "containment_summary", required=False),
            preventive_summary=_clean(
                payload.get("preventive_summary"),
                "preventive_summary", required=False),
            team_user_ids=team_ids, owner_id=owner_id,
            created_by=user.id,
            due_date=_parse_date(payload.get("due_date"), "due_date"),
            effectiveness_status="NOT_CHECKED", version=1)
        try:
            with db.begin_nested():
                db.add(record)
                db.flush()
            break
        except IntegrityError:
            db.expunge(record)
            winner = (db.query(nm.NcrRecord)
                      .filter_by(client_event_id=client_event_id).first())
            if winner is not None:
                _check_create_replay(db, user, winner, payload)
                return _load(db, winner.id), True
            record = None
    if record is None:
        raise ApiError(409, "CONFLICT",
                       "Could not allocate an NCR number; retry")

    # Real containment link both ways: the hold now points at this
    # NCR, so quarantine release is blocked while it stays open.
    if quarantine is not None:
        quarantine.ncr_id = record.id
        quarantine.version += 1
    db.flush()
    audit(db, user, "NCR_CREATED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number, "severity": severity,
                 "source_type": source_type,
                 "machine_id": str(machine.id),
                 "part_id": str(part.id),
                 "inspection_id": (str(inspection.id)
                                   if inspection else None),
                 "quarantine_id": (str(quarantine.id)
                                   if quarantine else None),
                 "alert_id": str(alert.id) if alert else None})
    discipline = ("full 8D + 5-Why + CAPA + effectiveness PASS"
                  if _requires_full(record)
                  else "correction/containment + verification only")
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "NCR_CREATED",
            f"{record.ncr_number} ({severity}) raised",
            f"{problem[:180]} — {discipline} required to close.",
            entity_type="ncr_record", entity_id=record.id,
            dedupe_prefix=f"ncr-created:{record.id}:{role}",
            exclude_user_id=user.id)
    if owner_id != user.id:
        notify(db, owner_id, "NCR_ASSIGNED",
               f"You own {record.ncr_number} ({severity})",
               problem[:240], entity_type="ncr_record",
               entity_id=record.id,
               dedupe_key=f"ncr-owner:{record.id}:{owner_id}")
    return _load(db, record.id), False


# ---------------- stage / severity ----------------

def _check_open(db, user, record, action):
    if record.status != "OPEN":
        deny(db, user, action, record.id, "ncr_closed", 409,
             "CONFLICT",
             f"{record.ncr_number} is {record.status}; it cannot "
             "be changed")


def _check_version(db, user, record, action, expected):
    if expected is not None and int(expected) != record.version:
        deny(db, user, action, record.id, "version_conflict", 409,
             "CONFLICT", "Record changed since it was loaded; reload",
             {"current_version": record.version})


def _stage_gate(db, record, target) -> str | None:
    """Prerequisite message for entering `target`, or None if clear.
    MINOR has no stage gates (no full 8D required), but still
    advances one stage at a time (advance_stage)."""
    if not _requires_full(record):
        return None
    actions = db.query(nm.CapaAction).filter_by(ncr_id=record.id).all()
    if target == "D3" and not (record.problem_statement or "").strip():
        return "D2 problem statement is required before D3"
    if target == "D4":
        contained = (
            bool((record.containment_summary or "").strip())
            or record.quarantine_id is not None
            or any(a.action_type == "CONTAINMENT"
                   and a.status in ("DONE", "VERIFIED")
                   for a in actions))
        if not contained:
            return ("D3 containment is required before D4: add a "
                    "containment summary, link a quarantine hold, "
                    "or add a CONTAINMENT action")
    if target == "D5":
        rows = _why_rows(db, record.id)
        if not _whys_valid(rows):
            return ("D4 root cause needs at least 3 contiguous "
                    "5-Why levels from 1 with exactly one root "
                    f"cause at the deepest level before D5 "
                    f"(has {len(rows)})")
    if target == "D6":
        if not any(a.action_type == "CORRECTIVE" for a in actions):
            return ("D5 needs at least one CORRECTIVE action "
                    "before D6")
    if target == "D7":
        corrective = [a for a in actions
                      if a.action_type == "CORRECTIVE"]
        if not corrective or any(
                a.status not in ("DONE", "VERIFIED")
                for a in corrective):
            return ("D6 verification needs every CORRECTIVE "
                    "action done before D7")
    if target == "D8":
        blockers = [b for b in close_blockers(db, record)
                    if "full 8D required" not in b]
        if blockers:
            return "D8 closure gates not met: " + "; ".join(blockers)
    return None


def advance_stage(db: Session, user, record_id, payload: dict):
    record = get_record(db, record_id)
    _check_open(db, user, record, "STAGE")
    _check_version(db, user, record, "STAGE",
                   payload.get("expected_version"))
    target = str(payload.get("stage") or payload.get("current_stage")
                 or "").strip().upper()
    if target not in nm.STAGES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown stage",
                       {"fields": {"stage": ["D1..D8"]}})
    # Field updates ride along so a gate can be satisfied in the
    # same request (e.g. D7 note while entering D8).
    fields_before = {}
    for field in ("problem_statement", "containment_summary",
                  "preventive_summary"):
        if payload.get(field) is not None:
            fields_before[field] = getattr(record, field)
            setattr(record, field,
                    _clean(payload[field], field,
                           required=(field == "problem_statement")))
    if payload.get("team_user_ids") is not None:
        team = payload["team_user_ids"]
        if not isinstance(team, list) or len(team) > 50:
            raise ApiError(422, "VALIDATION_ERROR",
                           "team_user_ids must be a list",
                           {"fields": {"team_user_ids": ["invalid"]}})
        ids = []
        for member in team:
            try:
                member_id = uuid.UUID(str(member))
            except (ValueError, TypeError):
                raise ApiError(422, "VALIDATION_ERROR",
                               "team_user_ids contains an invalid id",
                               {"fields": {"team_user_ids": ["invalid"]}})
            _active_user(db, member_id, "team_user_ids")
            if str(member_id) not in ids:
                ids.append(str(member_id))
        record.team_user_ids = ids
    if payload.get("due_date") is not None:
        record.due_date = _parse_date(payload["due_date"], "due_date")

    current_idx = nm.STAGES.index(record.current_stage)
    target_idx = nm.STAGES.index(target)
    if target_idx < current_idx:
        db.rollback()
        deny(db, user, "STAGE", record.id, "stage_backward", 409,
             "CONFLICT",
             f"8D stage cannot move backward from "
             f"{record.current_stage} to {target}")
    if target_idx > current_idx + 1:
        # No stage jump at ANY severity: a MINOR walked to D8 in
        # one call then escalated would otherwise inherit D8.
        db.rollback()
        deny(db, user, "STAGE", record.id, "stage_skip", 409,
             "CONFLICT",
             f"{record.severity} NCRs advance one 8D stage at a "
             f"time: {record.current_stage} -> "
             f"{nm.STAGES[current_idx + 1]}, not {target}")
    gate = _stage_gate(db, record, target)
    if gate:
        db.rollback()
        deny(db, user, "STAGE", record.id, "stage_gate", 409,
             "CONFLICT", gate)
    before = record.current_stage
    record.current_stage = target
    record.version += 1
    db.flush()
    audit(db, user, "NCR_STAGE_ADVANCED", "ncr_record", record.id,
          before={"current_stage": before, **fields_before},
          after={"current_stage": target,
                 "ncr_number": record.ncr_number,
                 "severity": record.severity,
                 **{f: getattr(record, f) for f in fields_before}})
    return _load(db, record.id)


def escalate_severity(db: Session, user, record_id, payload: dict):
    record = get_record(db, record_id)
    _check_open(db, user, record, "SEVERITY")
    _check_version(db, user, record, "SEVERITY",
                   payload.get("expected_version"))
    target = str(payload.get("severity") or "").strip().upper()
    if target not in nm.SEVERITIES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown severity",
                       {"fields": {"severity": [
                           "MINOR, MAJOR or CRITICAL"]}})
    if nm.SEVERITY_RANK[target] < nm.SEVERITY_RANK[record.severity]:
        deny(db, user, "SEVERITY", record.id, "severity_downgrade",
             409, "CONFLICT",
             f"Severity cannot be downgraded from {record.severity} "
             f"to {target}; escalation only")
    if target == record.severity:
        return record
    reason = _clean(payload.get("reason"), "reason", required=False)
    before = record.severity
    before_stage = record.current_stage
    before_containment = record.containment_summary
    before_preventive = record.preventive_summary
    record.severity = target
    if record.is_scar and target in nm.FULL_8D_SEVERITIES:
        record.scar_discipline = "FULL_8D"
    # Escalation restarts the discipline at D1: stage progress,
    # containment and the D7 note earned under the lower severity
    # do not carry over — D3 containment must be re-confirmed
    # before D4, and a prior effectiveness PASS is invalidated
    # (a FAIL stays FAIL until a new corrective is verified).
    record.current_stage = "D1"
    record.containment_summary = None
    record.preventive_summary = None
    invalidated = _invalidate_effectiveness(record)
    record.version += 1
    db.flush()
    audit(db, user, "NCR_SEVERITY_ESCALATED", "ncr_record", record.id,
          before={"severity": before,
                  "current_stage": before_stage,
                  "containment_summary": before_containment,
                  "preventive_summary": before_preventive},
          after={"severity": target, "reason": reason,
                 "current_stage": "D1",
                 "containment_required": True,
                 "effectiveness_invalidated": invalidated,
                 "scar_discipline": record.scar_discipline,
                 "ncr_number": record.ncr_number,
                 "requires_full_8d": _requires_full(record)})
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "NCR_SEVERITY_ESCALATED",
            f"{record.ncr_number} escalated {before} -> {target}",
            (reason or "Full 8D discipline now applies.")
            if _requires_full(record) else (reason or ""),
            entity_type="ncr_record", entity_id=record.id,
            dedupe_prefix=(f"ncr-escalated:{record.id}:{target}:"
                           f"{record.version}:{role}"),
            exclude_user_id=user.id)
    return _load(db, record.id)


# ---------------- five whys ----------------

def upsert_five_whys(db: Session, user, record_id, payload: dict):
    record = get_record(db, record_id)
    _check_open(db, user, record, "FIVE_WHYS")
    # Root cause locks once the corrective plan is chosen (D5+;
    # a PASS at D6+ is therefore locked too). Before D5 an edit
    # is allowed but invalidates any standing effectiveness
    # verdict / SCAR monitoring built on the old root cause
    # (below; clean lots recount from zero). After a FAIL /
    # SCAR re-open
    # (stage reset to D1) rework is allowed again.
    if (nm.STAGES.index(record.current_stage)
            >= nm.STAGES.index("D5")):
        deny(db, user, "FIVE_WHYS", record.id, "five_whys_locked",
             409, "CONFLICT",
             "5-Why root cause is locked after D5 "
             f"(stage {record.current_stage}, effectiveness "
             f"{record.effectiveness_status})")
    rows = payload.get("five_whys") or payload.get("whys") or []
    if not isinstance(rows, list) or not rows or len(rows) > 5:
        raise ApiError(422, "VALIDATION_ERROR",
                       "five_whys must contain 1..5 levels",
                       {"fields": {"five_whys": ["1..5 levels"]}})
    seen = set()
    cleaned = []
    for row in rows:
        if not isinstance(row, dict):
            raise ApiError(422, "VALIDATION_ERROR",
                           "each five-why must be an object",
                           {"fields": {"five_whys": ["invalid"]}})
        try:
            level = int(row.get("level"))
        except (TypeError, ValueError):
            raise ApiError(422, "VALIDATION_ERROR",
                           "five-why level must be 1..5",
                           {"fields": {"level": ["1..5"]}})
        if level < 1 or level > 5 or level in seen:
            raise ApiError(422, "VALIDATION_ERROR",
                           "five-why levels must be unique 1..5",
                           {"fields": {"level": ["unique 1..5"]}})
        seen.add(level)
        cleaned.append({
            "level": level,
            "question": _clean(row.get("question")
                               or f"Why {level}?", "question"),
            "answer": _clean(row.get("answer"), "answer"),
            "evidence_note": _clean(row.get("evidence_note"),
                                    "evidence_note", required=False),
            "is_root_cause": bool(row.get("is_root_cause")),
        })
    existing = {w.level: w for w in db.query(nm.NcrFiveWhy)
                .filter_by(ncr_id=record.id).all()}
    # Validate the MERGED chain: contiguous from level 1, exactly
    # one root cause, at the deepest level. A partial upsert
    # cannot leave a gap or a second/shallow root behind.
    merged = {level: bool(w.is_root_cause)
              for level, w in existing.items()}
    for row in cleaned:
        merged[row["level"]] = row["is_root_cause"]
    levels = sorted(merged)
    roots = [level for level in levels if merged[level]]
    if levels != list(range(1, len(levels) + 1)) \
            or roots != [levels[-1]]:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "5-Why levels must be contiguous from 1 with exactly "
            "one root cause at the deepest level",
            {"fields": {"five_whys": [
                "contiguous from 1, one root at deepest level"]}})
    for row in cleaned:
        why = existing.get(row["level"])
        if why is None:
            db.add(nm.NcrFiveWhy(ncr_id=record.id, **row))
        else:
            for key, value in row.items():
                if key != "level":
                    setattr(why, key, value)
    invalidated = _invalidate_effectiveness(record)
    record.version += 1
    db.flush()
    audit(db, user, "NCR_FIVE_WHYS_UPDATED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "levels": sorted(seen),
                 "root_cause_level": levels[-1],
                 "effectiveness_invalidated": invalidated})
    return _load(db, record.id)


# ---------------- CAPA actions ----------------

def add_action(db: Session, user, record_id, payload: dict):
    record = get_record(db, record_id)
    _check_open(db, user, record, "ACTION_CREATE")
    action_type = str(payload.get("action_type")
                      or "").strip().upper()
    if action_type not in nm.ACTION_TYPES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown action_type",
                       {"fields": {"action_type": [
                           "CONTAINMENT, CORRECTION, CORRECTIVE "
                           "or PREVENTIVE"]}})
    owner_id = payload.get("owner_id") or user.id
    _assignee_user(db, owner_id, "owner_id")
    action = nm.CapaAction(
        ncr_id=record.id, action_type=action_type,
        description=_clean(payload.get("description"), "description"),
        owner_id=owner_id,
        due_date=_parse_date(payload.get("due_date"), "due_date"),
        status="OPEN", version=1)
    db.add(action)
    # A new CORRECTIVE action changes the basis of any standing
    # effectiveness verdict: PASS/MONITORING is invalidated, and
    # a FAIL is cleared only into NOT_CHECKED — closure still
    # needs this action verified (and PASS re-earned for full
    # 8D), never the old plan. On a QUICK_CAPA SCAR the basis is
    # the verified correction/containment too, so adding one
    # during clean-lot monitoring restarts the window instead
    # of counting lots while it is still unverified.
    basis_types = (("CORRECTION", "CONTAINMENT", "CORRECTIVE")
                   if record.is_scar and not _requires_full(record)
                   else ("CORRECTIVE",))
    invalidated = (_invalidate_effectiveness(
                       record,
                       clear_fail=(action_type == "CORRECTIVE"))
                   if action_type in basis_types else False)
    record.version += 1
    db.flush()
    audit(db, user, "CAPA_ACTION_CREATED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "action_id": str(action.id),
                 "action_type": action_type,
                 "effectiveness_invalidated": invalidated,
                 "owner_id": str(owner_id)})
    if owner_id != user.id:
        notify(db, owner_id, "CAPA_ACTION_ASSIGNED",
               f"{record.ncr_number}: {action_type.title()} action "
               "assigned to you",
               action.description[:240], entity_type="ncr_record",
               entity_id=record.id,
               dedupe_key=f"capa-assigned:{action.id}:{owner_id}")
    return get_action(db, action.id)


def complete_action(db: Session, user, action_id, payload: dict,
                    photo: tuple[bytes, str] | None = None):
    """Owner marks DONE with validated photo proof. CORRECTIVE
    actions require BOTH a completion note and a photo — a bare
    "done" never proves a corrective action. `photo` is
    (raw_bytes, declared_content_type); bytes are sanitized via
    upload_validation before anything is stored."""
    action = get_action(db, action_id)
    record = get_record(db, action.ncr_id)
    _check_open(db, user, record, "ACTION_COMPLETE")
    client_event_id = _clean(payload.get("client_event_id"),
                             "client_event_id", required=False,
                             max_length=128)
    proof_complete = bool(
        (action.completion_note or "").strip()
        and action.evidence_photo_key)
    # Owner check BEFORE replay: knowing the client_event_id must
    # not hand a non-owner a success response for someone else's
    # action (mirrors GRN/IQC/containment replay scoping).
    if action.owner_id != user.id:
        deny(db, user, "ACTION_COMPLETE", record.id,
             "not_action_owner", 403, "FORBIDDEN",
             "Only the assigned action owner can mark it done")
    if (client_event_id
            and action.completion_client_event_id == client_event_id
            and action.status in ("DONE", "VERIFIED")
            and (action.action_type != "CORRECTIVE"
                 or proof_complete)):
        return action, True
    if action.status == "VERIFIED":
        deny(db, user, "ACTION_COMPLETE", record.id,
             "action_verified", 409, "CONFLICT",
             "A verified action cannot be completed again")
    if action.status == "DONE" and not photo and (
            action.action_type != "CORRECTIVE" or proof_complete):
        return action, True
    note = _clean(payload.get("completion_note"), "completion_note",
                  required=False)
    if action.action_type == "CORRECTIVE":
        if not (note or (action.completion_note or "").strip()):
            raise ApiError(
                422, "VALIDATION_ERROR",
                "CORRECTIVE action proof requires a "
                "completion_note",
                {"fields": {"completion_note": ["required"]}})
        if photo is None and not action.evidence_photo_key:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "CORRECTIVE action proof requires a photo "
                "(multipart file)",
                {"fields": {"file": ["required"]}})
    if photo is not None:
        content, declared = photo
        if declared not in _EXT:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Only JPEG/PNG/WebP photo proof allowed",
                           {"fields": {"file": [
                               "invalid content type"]}})
        if len(content) > settings.max_photo_bytes:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Photo too large (max 10 MB)",
                           {"fields": {"file": ["exceeds max size"]}})
        if not content:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Photo file is empty",
                           {"fields": {"file": ["empty"]}})
        try:
            content = sanitize_image_bytes(content, declared)
        except InvalidImageError:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "File content is not a valid image of the "
                "declared type",
                {"fields": {"file": ["invalid image content"]}})
        key = (f"ncr-evidence/{record.id}/{action.id}-"
               f"{uuid.uuid4().hex}.{_EXT[declared]}")
        path = os.path.join(settings.storage_dir, key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(content)
        action.evidence_photo_key = key
        action.evidence_content_type = declared
        action.evidence_sha256 = hashlib.sha256(content).hexdigest()
        action.evidence_size_bytes = len(content)
    if note:
        action.completion_note = note
    action.status = "DONE"
    action.completed_by = user.id
    action.completed_at = datetime.now(timezone.utc)
    if client_event_id:
        action.completion_client_event_id = client_event_id
    action.version += 1
    record.version += 1
    db.flush()
    audit(db, user, "CAPA_ACTION_COMPLETED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "action_id": str(action.id),
                 "action_type": action.action_type,
                 "evidence_photo_key": action.evidence_photo_key})
    return get_action(db, action.id), False


def verify_action(db: Session, user, action_id, payload: dict):
    action = get_action(db, action_id)
    record = get_record(db, action.ncr_id)
    _check_open(db, user, record, "ACTION_VERIFY")
    # Four-eyes first: owner can never verify own action, any role.
    if user.id in (action.owner_id, action.completed_by):
        deny(db, user, "ACTION_VERIFY", record.id,
             "four_eyes_action_owner", 403, "FORBIDDEN",
             "Four-eyes: the action owner/completer cannot "
             "verify their own action")
    if action.status != "DONE":
        deny(db, user, "ACTION_VERIFY", record.id,
             "action_not_done", 409, "CONFLICT",
             f"Action is {action.status}; only a DONE action "
             "can be verified")
    outcome = str(payload.get("outcome") or "VERIFIED").strip().upper()
    if outcome not in ("VERIFIED", "REJECTED"):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown outcome",
                       {"fields": {"outcome": ["VERIFIED or REJECTED"]}})
    note = _clean(payload.get("verification_note")
                  or payload.get("note"), "verification_note",
                  required=(outcome == "REJECTED"))
    invalidated = False
    if outcome == "VERIFIED":
        action.status = "VERIFIED"
        action.verified_by = user.id
        action.verified_at = datetime.now(timezone.utc)
    else:
        action.status = "IN_PROGRESS"
        action.verified_by = None
        action.verified_at = None
        action.completed_at = None
        action.completed_by = None
        action.completion_client_event_id = None
        # Rejected proof does not stand: clear note + photo
        # evidence (DB keys; the orphaned file is unreachable
        # through the auth-gated download) and invalidate any
        # effectiveness verdict built on it.
        action.completion_note = None
        action.evidence_photo_key = None
        action.evidence_content_type = None
        action.evidence_sha256 = None
        action.evidence_size_bytes = None
        invalidated = _invalidate_effectiveness(record)
    action.verification_note = note
    action.version += 1
    record.version += 1
    db.flush()
    audit(db, user, f"CAPA_ACTION_{outcome}", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "action_id": str(action.id),
                 "action_type": action.action_type,
                 "effectiveness_invalidated": invalidated,
                 "verification_note": note})
    if outcome == "VERIFIED" and record.is_scar:
        from .sqm_service import maybe_start_scar_monitoring
        maybe_start_scar_monitoring(db, user, record)
    if action.owner_id != user.id:
        notify(db, action.owner_id, f"CAPA_ACTION_{outcome}",
               f"{record.ncr_number} action {outcome.lower()}",
               (note or action.description)[:240],
               entity_type="ncr_record", entity_id=record.id,
               dedupe_key=(f"capa-{outcome.lower()}:{action.id}:"
                           f"{action.version}:{action.owner_id}"))
    return get_action(db, action.id)


# ---------------- effectiveness + close ----------------

def record_effectiveness(db: Session, user, record_id, payload: dict):
    """Independent effectiveness verdict.

    PASS gates: stage at/after D6 and every CORRECTIVE action
    VERIFIED (four-eyes) — for a QUICK_CAPA SCAR the clean-lot
    window is the verdict, so a verified correction/containment/
    corrective + the required clean lots stand in for D6.
    The checker can be neither the NCR owner nor any relevant
    action's owner/completer. After a FAIL, PASS additionally
    needs a NEW corrective created after the FAIL and verified
    (adding it clears FAIL to NOT_CHECKED; re-PASSing the old
    plan in place is denied)."""
    record = get_record(db, record_id)
    _check_open(db, user, record, "EFFECTIVENESS")
    if record.owner_id == user.id:
        deny(db, user, "EFFECTIVENESS", record.id,
             "four_eyes_ncr_owner", 403, "FORBIDDEN",
             "Four-eyes: the NCR owner cannot record the "
             "effectiveness check on their own NCR")
    result = str(payload.get("result") or payload.get("effectiveness_status")
                 or "").strip().upper()
    if result not in ("PASS", "FAIL"):
        raise ApiError(422, "VALIDATION_ERROR",
                       "Effectiveness result must be PASS or FAIL",
                       {"fields": {"result": ["PASS or FAIL"]}})
    note = _clean(payload.get("note") or payload.get("effectiveness_note"),
                  "note")
    actions = db.query(nm.CapaAction).filter_by(ncr_id=record.id).all()
    corrective = [a for a in actions if a.action_type == "CORRECTIVE"]
    quick_scar = record.is_scar and not _requires_full(record)
    relevant = ([a for a in actions if a.action_type in
                 ("CORRECTION", "CONTAINMENT", "CORRECTIVE")]
                if quick_scar else corrective)
    if any(user.id in (a.owner_id, a.completed_by) for a in relevant):
        deny(db, user, "EFFECTIVENESS", record.id,
             "four_eyes_action_owner", 403, "FORBIDDEN",
             "Four-eyes: an action owner/completer cannot record "
             "the effectiveness check on their own corrective "
             "action")
    if record.is_scar and result == "PASS":
        required = record.effectiveness_clean_lots_required or 3
        if record.effectiveness_clean_lots_count < required:
            deny(db, user, "EFFECTIVENESS", record.id,
                 "scar_clean_lots_pending", 409, "CONFLICT",
                 f"SCAR effectiveness PASS needs {required} clean "
                 f"incoming lots "
                 f"({record.effectiveness_clean_lots_count}/"
                 f"{required}); it is set automatically when the "
                 "monitoring window passes, never by hand")
    if result == "PASS":
        if not quick_scar and nm.STAGES.index(
                record.current_stage) < nm.STAGES.index("D6"):
            deny(db, user, "EFFECTIVENESS", record.id,
                 "effectiveness_stage", 409, "CONFLICT",
                 "Effectiveness cannot PASS before D6 "
                 f"(currently {record.current_stage})")
        if not relevant or any(a.status != "VERIFIED"
                               for a in relevant):
            deny(db, user, "EFFECTIVENESS", record.id,
                 "corrective_not_verified", 409, "CONFLICT",
                 "Effectiveness cannot PASS until every "
                 "CORRECTIVE action is verified (four-eyes)")
        if record.effectiveness_status == "FAIL":
            checked_at = (record.effectiveness_checked_at
                          and _aware(record.effectiveness_checked_at))
            if not any(a.created_at and checked_at
                       and _aware(a.created_at) > checked_at
                       for a in corrective):
                deny(db, user, "EFFECTIVENESS", record.id,
                     "fail_needs_new_corrective", 409, "CONFLICT",
                     "Effectiveness FAILED: a new CORRECTIVE "
                     "action created after the FAIL and verified "
                     "is required before PASS")
    before = record.effectiveness_status
    record.effectiveness_status = result
    record.effectiveness_note = note
    record.effectiveness_checked_by = user.id
    record.effectiveness_checked_at = datetime.now(timezone.utc)
    if payload.get("effectiveness_due_date") is not None:
        record.effectiveness_due_date = _parse_date(
            payload["effectiveness_due_date"], "effectiveness_due_date")
    # A FAIL sends a full-8D NCR back to D5: the corrective plan
    # did not work, so D6-D8 progress cannot stand. A SCAR FAIL
    # also resets the clean-lot window.
    regressed = None
    if result == "FAIL":
        if (_requires_full(record)
                and nm.STAGES.index(record.current_stage)
                > nm.STAGES.index("D5")):
            regressed = record.current_stage
            record.current_stage = "D5"
        if record.is_scar:
            record.effectiveness_clean_lots_count = 0
            record.effectiveness_started_at = None
    record.version += 1
    db.flush()
    audit(db, user, "NCR_EFFECTIVENESS_RECORDED", "ncr_record",
          record.id,
          before={"effectiveness_status": before,
                  "current_stage": regressed or record.current_stage},
          after={"effectiveness_status": result, "note": note,
                 "ncr_number": record.ncr_number,
                 "current_stage": record.current_stage})
    return _load(db, record.id)


def get_action_evidence(db: Session, action_id):
    """(action, content_bytes) for the auth-gated evidence
    download. The stored key is server-generated; resolve it
    inside the storage dir and verify the recorded sha256."""
    action = get_action(db, action_id)
    if not action.evidence_photo_key:
        raise ApiError(404, "NOT_FOUND",
                       "No evidence photo on this action")
    root = os.path.realpath(settings.storage_dir)
    path = os.path.realpath(os.path.join(
        root, action.evidence_photo_key))
    if os.path.commonpath([root, path]) != root:
        raise ApiError(404, "NOT_FOUND", "Evidence photo not found")
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Evidence photo missing")
    with open(path, "rb") as fh:
        content = fh.read()
    if action.evidence_sha256 and hashlib.sha256(
            content).hexdigest() != action.evidence_sha256:
        raise ApiError(500, "EVIDENCE_INTEGRITY_ERROR",
                       "Evidence photo does not match its "
                       "recorded sha256; contact Quality")
    return action, content

def close_ncr(db: Session, user, record_id, payload: dict):
    record = get_record(db, record_id)
    _check_version(db, user, record, "CLOSE",
                   payload.get("expected_version"))
    if payload.get("preventive_summary") is not None:
        record.preventive_summary = _clean(
            payload["preventive_summary"], "preventive_summary",
            required=False)
    blockers = close_blockers(db, record)
    if blockers:
        db.rollback()
        deny(db, user, "CLOSE", record.id, "close_gate", 409,
             "CONFLICT",
             f"{record.ncr_number} cannot close yet",
             {"blockers": blockers})
    record.status = "CLOSED"
    record.closed_by = user.id
    record.closed_at = datetime.now(timezone.utc)
    record.closure_note = _clean(payload.get("closure_note")
                                 or payload.get("note"),
                                 "closure_note", required=False)
    record.version += 1
    db.flush()
    audit(db, user, "NCR_CLOSED", "ncr_record", record.id,
          after={"ncr_number": record.ncr_number,
                 "severity": record.severity,
                 "current_stage": record.current_stage,
                 "effectiveness_status": record.effectiveness_status,
                 "preventive_summary": record.preventive_summary,
                 "closure_note": record.closure_note,
                 "quarantine_id": (str(record.quarantine_id)
                                   if record.quarantine_id else None)})
    # Closing clears the linked repeat-defect alert link prompt:
    # notify QE/QM to review the linked quarantine hold (release is
    # a separate four-eyes disposition, never automatic).
    for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
        notify_role(
            db, role, "NCR_CLOSED",
            f"{record.ncr_number} closed",
            ("Review the linked quarantine hold for disposition; "
             "closure does not auto-release it."
             if record.quarantine_id else
             "NCR closed with all severity gates met."),
            entity_type="ncr_record", entity_id=record.id,
            dedupe_prefix=f"ncr-closed:{record.id}:{role}",
            exclude_user_id=user.id)
    return _load(db, record.id)
