"""Phase 3 — automated shift handover summary.

Backend calculates the summary from real inspection/alert/health records
for the configured shift period. Duplicate generation for the same shift
instance returns the existing record (DB unique constraint backs this).
Unresolved issues stay OPEN as handover items; outgoing review and
incoming acknowledgement are separate, timestamped, and must come from
different users.
"""
import io
import uuid
from datetime import datetime, timezone

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from sqlalchemy import exists, func
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..deps import ApiError
from ..schemas import utc_iso
from ..services import audit, notify_role
from . import models as im
from .common import aware, latest_completed_shift_period, shift_period
from .defect_detection import NG_CONDITION, _superseded_inspection_ids
from .machine_health import compute_all_health


def _summary_for_period(db: Session, area_id, start, end, health_cache: dict | None = None) -> tuple[dict, list]:
    base = (db.query(models.Inspection)
            .filter(models.Inspection.area_id == area_id,
                    models.Inspection.submitted_at.isnot(None),
                    models.Inspection.submitted_at >= start,
                    models.Inspection.submitted_at < end,
                    models.Inspection.status != "DRAFT",
                    models.Inspection.inspection_kind == "FPA",
                    ~models.Inspection.id.in_(_superseded_inspection_ids(db))))
    by_status = dict(base.with_entities(models.Inspection.status,
                                        func.count(models.Inspection.id))
                     .group_by(models.Inspection.status).all())
    ng_rows = (db.query(models.Checkpoint.code,
                        func.count(func.distinct(models.Inspection.id)).label("n"))
               .join(models.InspectionCheckpoint,
                     models.InspectionCheckpoint.checkpoint_id == models.Checkpoint.id)
               .join(models.Inspection,
                     models.InspectionCheckpoint.inspection_id == models.Inspection.id)
               .filter(models.Inspection.area_id == area_id,
                       NG_CONDITION,
                       models.Inspection.submitted_at.isnot(None),
                       models.Inspection.submitted_at >= start,
                       models.Inspection.submitted_at < end,
                       models.Inspection.status != "DRAFT",
                       models.Inspection.inspection_kind == "FPA",
                       ~models.Inspection.id.in_(_superseded_inspection_ids(db)))
               .group_by(models.Checkpoint.code)
               .order_by(func.count(func.distinct(models.Inspection.id)).desc()).all())
    open_alerts = (db.query(im.RepeatDefectAlert)
                   .options(joinedload(im.RepeatDefectAlert.machine),
                            joinedload(im.RepeatDefectAlert.checkpoint))
                   .filter(im.RepeatDefectAlert.area_id == area_id,
                           im.RepeatDefectAlert.status.in_(im.OPEN_ALERT_STATUSES))
                   .order_by(im.RepeatDefectAlert.created_at.desc()).all())
    # Perf: count in SQL, load only the 50 rows that become items
    # (was: every pending inspection in the area, unbounded).
    pending_q = (db.query(models.Inspection)
                 .filter(models.Inspection.area_id == area_id,
                         models.Inspection.inspection_kind == "FPA",
                         models.Inspection.status.in_(("SUBMITTED", "UNDER_REVIEW", "REJECTED"))))
    pending_count = pending_q.count()
    pending_reviews = (pending_q.options(joinedload(models.Inspection.machine))
                       .order_by(models.Inspection.submitted_at.asc())
                       .limit(50).all())
    # Perf: generate-due runs 3 shifts/area; recomputing area health
    # per shift tripled the cost. Cache per area within one batch.
    if health_cache is not None and area_id in health_cache:
        health = health_cache[area_id]
    else:
        health = compute_all_health(db, "DAILY", now=end, area_id=area_id)
        if health_cache is not None:
            health_cache[area_id] = health
    attention = [h for h in health if h.category in ("NEEDS_ATTENTION", "POOR", "CRITICAL")]

    # CLOSED counts as approved only when it was closed FROM
    # approved; closed-from-rejected was inflating the handover.
    closed_from_approved = exists().where(
        models.QualityReview.inspection_id == models.Inspection.id,
        models.QualityReview.action == "CLOSE",
        models.QualityReview.from_status == "APPROVED")
    closed_approved = base.filter(
        models.Inspection.status == "CLOSED",
        closed_from_approved).count()
    # Module 5: active MLD- machines with a mounted mold but no shot
    # log this shift -> handover reminder (guarded; absent mold
    # tables simply yield no reminder).
    try:
        from ..mold_service import unlogged_mld_machines
        unlogged_molds = unlogged_mld_machines(db, area_id, start, end)
    except Exception:
        unlogged_molds = []
    summary = {
        "total_inspections": sum(by_status.values()),
        "approved": by_status.get("APPROVED", 0) + closed_approved,
        "rejected": by_status.get("REJECTED", 0),
        "pending": by_status.get("PENDING", 0) + by_status.get("SUBMITTED", 0),
        "under_review": by_status.get("UNDER_REVIEW", 0),
        "by_status": by_status,
        "ng_checkpoint_summary": [{"checkpoint_code": r.code, "ng_count": int(r.n)}
                                  for r in ng_rows],
        "repeat_defect_alerts_open": len(open_alerts),
        "machines_requiring_attention": [
            {"machine_code": h.machine.code if h.machine else None,
             "score": h.score, "category": h.category} for h in attention],
        "unresolved_quality_issues": len(open_alerts),
        "pending_quality_reviews": pending_count,
        "open_escalations": sum(1 for a in open_alerts if a.status == "ESCALATED"),
        "mold_shots_unlogged": [
            {"machine_code": u["machine_code"],
             "mold_code": u["mold_code"]} for u in unlogged_molds],
    }
    items = []
    for a in open_alerts:
        items.append(("OPEN_ESCALATION" if a.status == "ESCALATED" else "REPEAT_DEFECT_ALERT",
                      "repeat_defect_alert", a.id,
                      f"{a.severity} repeat-defect alert "
                      f"({a.machine.code if a.machine else 'area'} / "
                      f"{a.checkpoint.code if a.checkpoint else ''} NG x{a.repeat_count})",
                      {"severity": a.severity, "status": a.status,
                       "repeat_count": a.repeat_count}))
    for u in unlogged_molds:
        items.append(("MOLD_SHOTS_UNLOGGED", "machine", u["machine_id"],
                      f"Mold shots not logged this shift: "
                      f"{u['machine_code']} / mold {u['mold_code']}",
                      {"machine_code": u["machine_code"],
                       "mold_code": u["mold_code"]}))
    for h in attention:
        items.append(("MACHINE_ATTENTION", "machine", h.machine_id,
                      f"Machine {h.machine.code if h.machine else ''} health "
                      f"{h.score}/100 ({h.category})",
                      {"score": h.score, "category": h.category,
                       "explanation": h.explanation}))
    for insp in pending_reviews[:50]:
        items.append(("PENDING_REVIEW", "inspection", insp.id,
                      f"Inspection {insp.inspection_number or insp.id} {insp.status} "
                      f"awaiting Quality review",
                      {"status": insp.status,
                       "machine_code": insp.machine.code if insp.machine else None}))
    for r in ng_rows:
        items.append(("NG_CHECKPOINT", "checkpoint", None,
                      f"Checkpoint {r.code} NG x{int(r.n)} this shift",
                      {"checkpoint_code": r.code, "ng_count": int(r.n)}))
    return summary, items


def generate_handover(db: Session, shift: im.ProductionShift,
                      period_start: datetime, period_end: datetime,
                      actor=None, generation: str = "MANUAL",
                      health_cache: dict | None = None):
    """Create (or return existing) handover for one shift instance."""
    period_start, period_end = aware(period_start), aware(period_end)
    existing = (db.query(im.ShiftHandoverRecord)
                .filter_by(shift_id=shift.id, period_start=period_start).first())
    if existing:
        return existing, False
    summary, items = _summary_for_period(db, shift.area_id, period_start, period_end, health_cache)
    record = im.ShiftHandoverRecord(
        shift_id=shift.id, area_id=shift.area_id, period_start=period_start,
        period_end=period_end, status="GENERATED", summary=summary,
        generated_by=actor.id if actor else None, generation=generation,
        generated_at=datetime.now(timezone.utc))
    db.add(record)
    db.flush()
    for item_type, entity_type, entity_id, title, details in items:
        db.add(im.ShiftHandoverItem(handover_id=record.id, item_type=item_type,
                                    entity_type=entity_type, entity_id=entity_id,
                                    title=title, details=details, status="OPEN"))
    audit(db, actor, "SHIFT_HANDOVER_GENERATED", "shift_handover_record", record.id,
          after={"shift": shift.name, "generation": generation,
                 "total_inspections": summary["total_inspections"],
                 "open_items": len(items)})
    notify_role(db, "QUALITY_ENGINEER", "SHIFT_HANDOVER_READY",
                f"Shift handover ready: {shift.name}",
                f"{summary['total_inspections']} inspections, "
                f"{summary['unresolved_quality_issues']} unresolved issue(s), "
                f"{summary['pending_quality_reviews']} pending review(s).",
                entity_type="shift_handover_record", entity_id=record.id,
                dedupe_prefix=f"handover:{record.id}")
    db.flush()
    return record, True


def generate_due_handovers(db: Session, now: datetime | None = None, actor=None) -> list:
    """Automatic generation: for every active shift, generate the handover
    for its most recently completed instance (idempotent)."""
    now = aware(now) or datetime.now(timezone.utc)
    results = []
    health_cache: dict = {}
    for shift in db.query(im.ProductionShift).filter_by(is_active=True).all():
        start, end = latest_completed_shift_period(shift, now)
        record, created = generate_handover(db, shift, start, end, actor=actor,
                                            generation="AUTOMATIC",
                                            health_cache=health_cache)
        results.append({"shift_id": str(shift.id), "shift_name": shift.name,
                        "handover_id": str(record.id), "created": created})
    return results


def acknowledge_handover(db: Session, record: im.ShiftHandoverRecord,
                         user: models.User, ack_role: str,
                         remarks: str | None = None) -> im.ShiftHandoverRecord:
    existing = {a.ack_role: a for a in record.acknowledgements}
    if ack_role in existing:
        raise ApiError(409, "ALREADY_ACKNOWLEDGED",
                       f"{ack_role.title()} acknowledgement already recorded",
                       {"acknowledged_by": str(existing[ack_role].user_id),
                        "acknowledged_at": utc_iso(existing[ack_role].acknowledged_at)})
    if ack_role == "INCOMING":
        if "OUTGOING" not in existing:
            raise ApiError(409, "INVALID_STATE_TRANSITION",
                           "Outgoing shift must review before incoming acknowledgement")
        if existing["OUTGOING"].user_id == user.id:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Incoming acknowledgement must come from a different "
                           "user than the outgoing review",
                           {"fields": {"ack_role": ["same_user_as_outgoing"]}})
    db.add(im.HandoverAcknowledgement(
        handover_id=record.id, user_id=user.id, ack_role=ack_role, remarks=remarks,
        acknowledged_at=datetime.now(timezone.utc)))
    record.status = "OUTGOING_REVIEWED" if ack_role == "OUTGOING" else "COMPLETED"
    audit(db, user, f"SHIFT_HANDOVER_{ack_role}_ACK", "shift_handover_record",
          record.id, after={"status": record.status})
    db.flush()
    db.refresh(record)
    return record


def handover_pdf(record: im.ShiftHandoverRecord) -> bytes:
    buf = io.BytesIO()
    # invariant=1: same record exports byte-identical PDF every time
    # (no embedded creation timestamp / random document id), so repeat
    # exports are idempotent and diff-able.
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    width, height = A4
    y = height - 18 * mm

    from reportlab.lib.utils import simpleSplit

    from ..reports import _pdf_text
    replaced = False

    def line(text, bold=False, size=10, gap=6 * mm):
        nonlocal y, replaced
        font = "Helvetica-Bold" if bold else "Helvetica"
        # Helvetica is WinAnsi: Devanagari names rendered as black
        # squares / crashed encoders. _pdf_text maps symbols and
        # marks unrenderable chars "?" (footnoted below); wrap
        # instead of truncating at 110 chars.
        safe, was_replaced = _pdf_text(text)
        replaced = replaced or was_replaced
        for wrapped in simpleSplit(safe, font, size,
                                   width - 30 * mm) or [""]:
            if y < 20 * mm:
                c.showPage()
                y = height - 18 * mm
            c.setFont(font, size)
            c.drawString(15 * mm, y, wrapped)
            y -= gap

    s = record.summary or {}
    line("Digital FPA — Shift Handover Summary", bold=True, size=15, gap=9 * mm)
    line(f"Area: {record.area.name if record.area else ''}   "
         f"Shift: {record.shift.name if record.shift else ''}"
         f"{' [DEMO timing]' if record.shift and record.shift.is_demo else ''}")
    line(f"Period (UTC): {utc_iso(record.period_start)} to "
         f"{utc_iso(record.period_end)}")
    line(f"Status: {record.status}   Generated: {utc_iso(record.generated_at)}")
    y -= 3 * mm
    line("Inspection summary", bold=True, size=12)
    for key in ("total_inspections", "approved", "rejected", "pending",
                "under_review", "repeat_defect_alerts_open",
                "unresolved_quality_issues", "pending_quality_reviews",
                "open_escalations"):
        line(f"  {key.replace('_', ' ').title()}: {s.get(key, 0)}")
    y -= 3 * mm
    line("NG checkpoint summary", bold=True, size=12)
    for row in s.get("ng_checkpoint_summary", []) or [{"checkpoint_code": "-", "ng_count": 0}]:
        line(f"  {row['checkpoint_code']}: NG x{row['ng_count']}")
    y -= 3 * mm
    line("Machines requiring attention", bold=True, size=12)
    for m in s.get("machines_requiring_attention", []) or []:
        line(f"  {m['machine_code']}: {m['score']}/100 ({m['category']})")
    if not s.get("machines_requiring_attention"):
        line("  None")
    y -= 3 * mm
    line("Open handover items (unresolved issues remain open)", bold=True, size=12)
    for item in record.items:
        line(f"  [{item.status}] {item.title}")
    y -= 3 * mm
    line("Acknowledgements", bold=True, size=12)
    for a in record.acknowledgements:
        line(f"  {a.ack_role}: {a.user.full_name if a.user else a.user_id} at "
             f"{utc_iso(a.acknowledged_at)}")
    if not record.acknowledgements:
        line("  None recorded yet")
    if replaced:
        y -= 3 * mm
        line("Note: '?' marks characters the PDF font cannot "
             "render; see the web handover for exact text.",
             size=8)
    c.showPage()
    c.save()
    return buf.getvalue()
