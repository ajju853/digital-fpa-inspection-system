"""Machine Dossier (AI V2): deterministic SQL counts + prose summary.

Every number comes from SQL in this module. The LLM/mock only
writes the executive-summary prose, and any number in that prose
that SQL did not supply is replaced with [verify] (word-boundary
guard in safety.py). Empty window => honest "No Data", never an
invented zero-trend story. PDF via ReportLab when available, CSV
always. Internal source links only.
"""
import csv
import io
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from . import safety

MAX_WINDOW_DAYS = 366


def dossier_stats(db, machine_id, window_days=90):
    """Flat int stats dict (the number-guard allowlist)."""
    from .. import models
    from ..containment_models import (OPEN_QUARANTINE_STATUSES,
                                      QuarantineRecord)
    from ..gauge_models import GaugeCalibrationRecord, GaugeUsage
    from ..ncr_models import NcrRecord
    from .models import SopDocument, SopVersion

    window_days = max(1, min(int(window_days or 90), MAX_WINDOW_DAYS))
    since = datetime.now(timezone.utc) - timedelta(days=window_days)
    insp = models.Inspection
    fpa = (db.query(func.count(insp.id)).filter(
        insp.machine_id == machine_id,
        insp.inspection_kind == "FPA",
        insp.submitted_at.isnot(None), insp.submitted_at >= since))

    def _fpa(*statuses):
        return fpa.filter(insp.status.in_(statuses)).scalar() or 0

    from sqlalchemy import exists as _exists
    _closed_from_approved = _exists().where(
        models.QualityReview.inspection_id == insp.id,
        models.QualityReview.action == "CLOSE",
        models.QualityReview.from_status == "APPROVED")
    _closed_approved = fpa.filter(
        insp.status == "CLOSED",
        _closed_from_approved).scalar() or 0

    closed_ncr = (db.query(func.count(NcrRecord.id)).filter(
        NcrRecord.machine_id == machine_id,
        NcrRecord.ncr_kind == "INTERNAL_NCR",
        NcrRecord.status == "CLOSED",
        NcrRecord.closed_at.isnot(None),
        NcrRecord.closed_at >= since).scalar() or 0)
    open_ncr = (db.query(func.count(NcrRecord.id)).filter(
        NcrRecord.machine_id == machine_id,
        NcrRecord.ncr_kind == "INTERNAL_NCR",
        NcrRecord.status == "OPEN").scalar() or 0)
    # Gauge certs actually used on this machine in the window
    # (gauges have no machine FK; usage is the honest link).
    gauge_certs = (db.query(
        func.count(func.distinct(GaugeUsage.calibration_record_id)))
        .join(insp, GaugeUsage.inspection_id == insp.id)
        .filter(insp.machine_id == machine_id,
                GaugeUsage.calibration_record_id.isnot(None),
                GaugeUsage.used_at >= since).scalar() or 0)
    gauge_certs_recorded = (db.query(func.count(
        GaugeCalibrationRecord.id)).filter(
            GaugeCalibrationRecord.created_at >= since)
        .scalar() or 0)
    holds = (db.query(func.count(QuarantineRecord.id)).filter(
        QuarantineRecord.machine_id == machine_id,
        QuarantineRecord.created_at >= since).scalar() or 0)
    holds_open = (db.query(func.count(QuarantineRecord.id)).filter(
        QuarantineRecord.machine_id == machine_id,
        QuarantineRecord.status.in_(OPEN_QUARANTINE_STATUSES))
        .scalar() or 0)
    sop_revs = (db.query(func.count(SopVersion.id))
                .join(SopDocument,
                      SopVersion.sop_document_id == SopDocument.id)
                .filter(SopVersion.status == "APPROVED",
                        SopDocument.machine_id == machine_id,
                        SopVersion.updated_at >= since)
                .scalar() or 0)
    sop_docs = (db.query(func.count(SopDocument.id)).filter(
        SopDocument.machine_id == machine_id,
        SopDocument.is_active.is_(True)).scalar() or 0)
    return {
        "window_days": window_days,
        "fpas_submitted": fpa.scalar() or 0,
        # Was-approved only (closed-from-rejected is not approved).
        "fpas_approved": _fpa("APPROVED") + _closed_approved,
        "fpas_rejected": _fpa("REJECTED"),
        "fpas_pending_review": _fpa("SUBMITTED", "UNDER_REVIEW"),
        "closed_ncrs": closed_ncr,
        "open_ncrs": open_ncr,
        "gauge_certs_used": gauge_certs,
        "gauge_certs_recorded_plant": gauge_certs_recorded,
        "hold_tags": holds,
        "hold_tags_open": holds_open,
        "sop_revisions_approved": sop_revs,
        "sop_documents": sop_docs,
    }


def _deterministic_summary(machine_code, stats):
    if not any(v for k, v in stats.items() if k != "window_days"):
        return (f"No Data: no FPA, closed NCR, gauge certificate, "
                f"hold tag or SOP revision records for "
                f"{machine_code} in the selected window.")
    return (
        f"Machine {machine_code} dossier: {stats.get('fpas_submitted', 0)} "
        f"FPAs submitted ({stats.get('fpas_approved', 0)} approved, "
        f"{stats.get('fpas_rejected', 0)} rejected, "
        f"{stats.get('fpas_pending_review', 0)} pending review), "
        f"{stats.get('closed_ncrs', 0)} closed NCRs "
        f"({stats.get('open_ncrs', 0)} open), "
        f"{stats.get('gauge_certs_used', 0)} gauge certificates used, "
        f"{stats.get('hold_tags', 0)} hold tags "
        f"({stats.get('hold_tags_open', 0)} open), "
        f"{stats.get('sop_revisions_approved', 0)} approved SOP revisions "
        f"across {stats.get('sop_documents', 0)} SOP documents. "
        f"Counts are SQL-derived; verify before acting.")


def executive_summary(machine_code, stats, client=None):
    """LLM/mock prose with the number guard; deterministic fallback
    if the client is absent or fails. Returns (text, source)."""
    fallback = _deterministic_summary(machine_code, stats)
    if client is None:
        return fallback, "deterministic"
    lines = "\n".join(f"{k}: {v}" for k, v in stats.items())
    messages = [
        {"role": "system", "content":
         "You write a short executive summary for a quality dossier. "
         "Use ONLY the integers supplied, exactly as given; never "
         "count, add, estimate or invent. No verdicts."},
        {"role": "user", "content":
         f"Machine {machine_code}. SQL counts:\n{lines}\n"
         "Write 3-4 sentences summarising these counts."}]
    try:
        raw = client.chat(messages)
    except Exception:
        return fallback, "deterministic"
    if not raw or safety.INSUFFICIENT in raw:
        return fallback, "deterministic"
    text, _cited = safety.strip_invalid_citations(raw, 0)
    text = safety.strip_verdict_phrases(text)
    text = safety.replace_numbers_outside_stats(text, stats)
    if not text.strip():
        return fallback, "deterministic"
    return text, "llm_prose_sql_numbers"


def dossier_csv(machine_code, stats) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["machine_code", machine_code])
    writer.writerow(["metric", "value"])
    for key in sorted(stats):
        writer.writerow([key, stats[key]])
    return buf.getvalue()


def dossier_pdf(machine_code, stats, summary):
    """ReportLab PDF bytes, or None when ReportLab is unavailable."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas
        from reportlab.lib.utils import simpleSplit
    except ImportError:
        return None
    from ..reports import _pdf_text
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 20 * mm
    replaced = False

    def draw(text, font="Helvetica", size=10, gap=5 * mm):
        nonlocal y, replaced
        # WinAnsi-safe text (Devanagari -> "?" footnoted), wrapped,
        # with a page break — a long summary previously ran off
        # the bottom of page 1 and was silently lost.
        safe, was = _pdf_text(text)
        replaced = replaced or was
        for wrapped in simpleSplit(safe, font, size,
                                   width - 30 * mm) or [""]:
            if y < 15 * mm:
                pdf.showPage()
                y = height - 20 * mm
            pdf.setFont(font, size)
            pdf.drawString(15 * mm, y, wrapped)
            y -= gap

    draw(f"Machine Dossier — {machine_code}",
         "Helvetica-Bold", 16, 10 * mm)
    draw(summary)
    y -= 4 * mm
    draw("SQL counts (deterministic)", "Helvetica-Bold", 11,
         7 * mm)
    for key in sorted(stats):
        draw(f"{key}: {stats[key]}")
    if replaced:
        y -= 3 * mm
        draw("Note: '?' marks characters the PDF font cannot "
             "render; see the JSON/CSV dossier for exact text.",
             "Helvetica-Oblique", 8)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def source_links(machine_id):
    return [
        {"label": "Inspections", "internal_route": "/inspections"},
        {"label": "NCR / 8D", "internal_route": "/ncr"},
        {"label": "Gauges", "internal_route": "/gauges"},
        {"label": "Containment / hold tags",
         "internal_route": "/containment"},
        {"label": "SOP Vault", "internal_route": "/sop-vault"},
    ]
