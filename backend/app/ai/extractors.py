"""Allowlist extractors: source entity -> indexable document text.

Only the entity types in EXTRACTORS can ever enter the index.
Users, audit logs, passwords, tokens and draft/unpublished records
have no extractor and are structurally excluded. Each extractor
returns None when the record is not in an indexable state (draft
template, open NCR, superseded golden, ...), which archives any
previously indexed revision. Fields are picked explicitly — never
a blanket dump of the row.
"""
import uuid
from dataclasses import dataclass, field

from . import safety
from .models import ROLE_SCOPE_BY_SOURCE, role_scope_str


@dataclass
class ExtractedDoc:
    source_type: str
    source_id: str
    title: str
    rev_code: str | None
    text: str
    role_scope: str
    internal_route: str | None = None
    owner_id: object = None
    machine_id: object = None
    part_id: object = None
    extra: dict = field(default_factory=dict)


def _doc(source_type, source_id, title, rev_code, lines, **kw):
    # SOP Vault stamps its per-document role_scope verbatim.
    role_scope_override = kw.pop("role_scope_override", None)
    text = safety.redact("\n".join(
        str(ln) for ln in lines if ln is not None and str(ln).strip()))
    if not text.strip():
        return None
    # Title/rev reach citations verbatim, so they get the same PII
    # redaction as chunk text (a template/gauge name carrying an
    # email or phone must not leak through the citation), and are
    # truncated to the ai_documents column widths (title 512,
    # rev_code 64) so Postgres never rejects the index row.
    safe_title = safety.redact(str(title or source_type))[:512]
    safe_rev = (safety.redact(str(rev_code))[:64]
                if rev_code is not None else None)
    return ExtractedDoc(
        source_type=source_type, source_id=str(source_id),
        title=safe_title, rev_code=safe_rev, text=text,
        role_scope=role_scope_override or role_scope_str(
            ROLE_SCOPE_BY_SOURCE[source_type]),
        **kw)


def _uuid_or_none(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def extract_template(db, entity_id):
    """entity_id = template VERSION id; only PUBLISHED is indexable.

    source_id is the template id so publishing Rev B atomically swaps
    is_current away from Rev A (stale-spec defence).
    """
    from .. import models
    vid = _uuid_or_none(entity_id)
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(id=vid).first() if vid else None)
    if tv is None or tv.status != "PUBLISHED" or not getattr(tv.template,'is_active',True):
        return None
    tpl = tv.template
    lines = [f"# {tpl.code} {tpl.name}",
             tpl.description,
             f"Template version {tv.version_number} published. "
             f"Change note: {tv.change_note or '-'}"]
    for cv in tv.checkpoint_versions:
        if not cv.is_enabled:
            continue
        limits = ""
        if cv.numeric_min is not None and cv.numeric_max is not None:
            limits = (f" Limits: {cv.numeric_min} to {cv.numeric_max} "
                      f"{cv.unit or ''} (as configured by Quality).")
        elif cv.numeric_min is not None:
            limits = (f" Minimum: {cv.numeric_min} {cv.unit or ''} "
                      f"(as configured by Quality).")
        elif cv.numeric_max is not None:
            limits = (f" Maximum: {cv.numeric_max} {cv.unit or ''} "
                      f"(as configured by Quality).")
        lines.append(
            f"## {cv.checkpoint.code if cv.checkpoint else ''} {cv.label}\n"
            f"Instruction: {cv.instruction or '-'}\n"
            f"Acceptance criteria: {cv.acceptance_criteria or '-'}"
            f"{limits}")
    return _doc("TEMPLATE", tpl.id, f"{tpl.code} {tpl.name}",
                f"v{tv.version_number}", lines,
                internal_route="/templates", part_id=tpl.part_id)


def extract_ncr(db, entity_id):
    """Only CLOSED internal NCRs are lessons-learned corpus."""
    from ..ncr_models import NcrRecord
    rid = _uuid_or_none(entity_id)
    rec = db.query(NcrRecord).filter_by(id=rid).first() if rid else None
    if rec is None or rec.ncr_kind != "INTERNAL_NCR" \
            or rec.status != "CLOSED":
        return None
    lines = [f"# {rec.ncr_number} closed NCR severity {rec.severity}",
             f"Problem: {rec.problem_statement}",
             f"Containment: {rec.containment_summary or '-'}",
             f"Preventive: {rec.preventive_summary or '-'}",
             f"Closure: {rec.closure_note or '-'}"]
    for why in rec.five_whys:
        lines.append(f"Why {why.level}: {why.question} {why.answer}")
    for act in rec.actions:
        lines.append(f"Action {act.action_type}: {act.description} "
                     f"status {act.status}")
    # Deep link: /ncr page reads ?id= to open the record (V2).
    return _doc("NCR", rec.id, rec.ncr_number, "CLOSED", lines,
                internal_route=f"/ncr?id={rec.id}",
                machine_id=rec.machine_id, part_id=rec.part_id)


def extract_scar(db, entity_id):
    """SCAR corpus: supplier reply summary, QE/QM/Admin only."""
    from ..ncr_models import NcrRecord
    rid = _uuid_or_none(entity_id)
    rec = db.query(NcrRecord).filter_by(id=rid).first() if rid else None
    if rec is None or rec.ncr_kind != "SUPPLIER_SCAR" \
            or str(rec.status).upper() in ("CANCELLED","CANCELED") \
            or not rec.supplier_response_summary:
        return None
    lines = [f"# {rec.ncr_number} supplier SCAR",
             f"Problem: {rec.problem_statement}",
             f"Defect category: {rec.defect_category or '-'}",
             f"Supplier response: {rec.supplier_response_summary}",
             f"Containment: {rec.containment_summary or '-'}",
             f"Preventive: {rec.preventive_summary or '-'}"]
    for why in rec.five_whys:
        lines.append(f"Why {why.level}: {why.question} {why.answer}")
    return _doc("SCAR", rec.id, rec.ncr_number, rec.status, lines,
                internal_route=f"/suppliers/reports?scar={rec.id}",
                part_id=rec.part_id)


def extract_gauge(db, entity_id):
    from ..gauge_models import Gauge
    gid = _uuid_or_none(entity_id)
    gauge = db.query(Gauge).filter_by(id=gid).first() if gid else None
    if gauge is None or not gauge.is_active:
        return None
    lines = [f"# Gauge {gauge.code} {gauge.name}",
             f"Type: {gauge.gauge_type}. Notes: {gauge.notes or '-'}",
             f"Certificate: {gauge.certificate_number or 'none recorded'}. "
             f"Last calibration: {gauge.last_calibration_date or '-'}. "
             f"Calibration due: {gauge.calibration_due_date or '-'}."]
    if gauge.range_min is not None and gauge.range_max is not None:
        lines.append(f"Range: {gauge.range_min} to {gauge.range_max} "
                     f"{gauge.range_unit or ''}.")
    elif gauge.range_min is not None:
        lines.append(f"Range minimum: {gauge.range_min} "
                     f"{gauge.range_unit or ''}.")
    elif gauge.range_max is not None:
        lines.append(f"Range maximum: {gauge.range_max} "
                     f"{gauge.range_unit or ''}.")
    return _doc("GAUGE", gauge.id, f"Gauge {gauge.code}",
                gauge.certificate_number, lines,
                internal_route=f"/gauges?id={gauge.id}")


def extract_golden(db, entity_id):
    """Only APPROVED golden samples; notes are a visual aid, no verdict."""
    from ..golden_sample_models import GoldenSample
    gid = _uuid_or_none(entity_id)
    sample = (db.query(GoldenSample).filter_by(id=gid).first()
              if gid else None)
    if sample is None or sample.status != "APPROVED":
        return None
    lines = [f"# Golden sample {sample.view_label} "
             f"revision {sample.revision_number}",
             f"Reference description: "
             f"{sample.reference_description or '-'}",
             "Visual reference only; the inspector makes the OK/NG "
             "decision against the approved template."]
    return _doc("GOLDEN", sample.id,
                f"Golden {sample.view_label} r{sample.revision_number}",
                f"r{sample.revision_number}", lines,
                internal_route="/golden-samples",
                part_id=sample.part_id)


def extract_inspection(db, entity_id):
    """Submitted inspections; owner-scoped for inspectors in SQL."""
    from .. import models
    iid = _uuid_or_none(entity_id)
    insp = db.query(models.Inspection).filter_by(id=iid).first() \
        if iid else None
    # deleted_at: no such column today (draft delete is a hard
    # delete), but a soft-deleted row from any future/other writer
    # must archive, never stay citable.
    if insp is None or getattr(insp, "deleted_at", None) is not None \
            or insp.status in ("DRAFT", "PENDING"):
        return None
    lines = [f"# Inspection {insp.inspection_number or insp.id} "
             f"status {insp.status}",
             f"Batch/lot: {insp.batch_lot or '-'}. "
             f"Grade note: {insp.grade_note or '-'}"]
    for res in insp.checkpoint_results:
        if res.verdict == "NG" or res.remark:
            # Snapshot is JSON from older/mobile writers; a non-dict
            # shape must not crash indexing (or admin reindex).
            snap = res.snapshot if isinstance(res.snapshot, dict) \
                else {}
            lines.append(
                f"Checkpoint {snap.get('code', '')} "
                f"{snap.get('label', '')}: verdict {res.verdict}, "
                f"result {res.result_value or '-'}, "
                f"remark {res.remark or '-'}")
    return _doc("INSPECTION", insp.id,
                f"Inspection {insp.inspection_number or insp.id}",
                insp.status, lines,
                internal_route=f"/inspections/{insp.id}",
                owner_id=insp.inspector_id, machine_id=insp.machine_id,
                part_id=(insp.part_revision.part_id
                         if insp.part_revision else None))


def extract_grn(db, entity_id):
    """GRN/material receiving summary — the store receiver's corpus."""
    from ..sqm_models import GrnReceipt
    gid = _uuid_or_none(entity_id)
    grn = db.query(GrnReceipt).filter_by(id=gid).first() if gid else None
    if grn is None or getattr(grn, "status", None) == "CANCELLED":
        # A cancelled GRN never received material; it must not stay
        # citable as a receiving record (archive on reindex/event).
        return None
    lines = [f"# GRN {getattr(grn, 'grn_number', grn.id)}",
             f"Status: {getattr(grn, 'status', '-')}. "
             "Material receiving record; IQC decision is made by the "
             "IQC inspector (receiver is never the inspector)."]
    for attr in ("remarks",):
        value = getattr(grn, attr, None)
        if value:
            lines.append(f"{attr}: {value}")
    return _doc("GRN", grn.id,
                f"GRN {getattr(grn, 'grn_number', grn.id)}",
                getattr(grn, "status", None), lines,
                internal_route=f"/suppliers?grn={grn.id}")


def extract_sop_document(db, entity_id):
    """SOP Vault: entity_id = SopDocument id; APPROVED version only.

    Draft/OCR_CHECK/PENDING/ARCHIVED versions are never indexed:
    with no APPROVED version this returns None, which archives any
    previously indexed revision. role_scope is the document's own
    (store sees a SOP only when explicitly scoped in). Email/phone
    redaction happens in _doc via safety.redact.
    """
    from .models import SopDocument, SopVersion
    did = _uuid_or_none(entity_id)
    doc = (db.query(SopDocument).filter_by(id=did).first()
           if did else None)
    if doc is None or not doc.is_active:
        return None
    version = (db.query(SopVersion)
               .filter_by(sop_document_id=doc.id, status="APPROVED")
               .order_by(SopVersion.updated_at.desc()).first())
    if version is None or not (version.extracted_text or "").strip():
        return None
    lines = [f"# {doc.doc_code} {doc.title} revision "
             f"{version.rev_code}",
             f"Category: {doc.category or '-'}",
             version.extracted_text]
    return _doc("SOP", doc.id, f"{doc.doc_code} {doc.title}",
                version.rev_code, lines,
                internal_route=f"/sop-vault?doc={doc.id}",
                machine_id=doc.machine_id, part_id=doc.part_id,
                role_scope_override=doc.role_scope)


def extract_dispatch_scan(db, entity_id):
    """Dispatch scan verdict + exact blocking reasons (Module 1).

    Role scope Store/QE/QM/Admin via ROLE_SCOPE_BY_SOURCE (SQL
    prefilter in retriever); inspector never retrieves dispatch
    scans. Draft-only: the copilot explains a block, it can never
    waive or clear one.
    """
    from ..dispatch_models import DispatchScan
    sid = _uuid_or_none(entity_id)
    scan = (db.query(DispatchScan).filter_by(id=sid).first()
            if sid else None)
    if scan is None:
        return None
    session = scan.session
    lines = [
        f"# Dispatch {session.dispatch_no if session else ''} "
        f"scan verdict {scan.verdict}",
        f"Customer: {session.customer_name if session else '-'}; "
        f"dock: {session.dock_code if session else '-'}; "
        f"session status: {session.status if session else '-'}",
        f"Internal lot: {scan.internal_lot_code}; label part "
        f"{scan.parsed_part_no or '-'} rev {scan.parsed_rev or '-'} "
        f"qty {scan.parsed_qty if scan.parsed_qty is not None else '-'}",
    ]
    for reason in (scan.blocking_reasons or []):
        if isinstance(reason, dict):
            lines.append(
                f"Blocking reason {reason.get('code')}: "
                f"{reason.get('message')}")
    if scan.waiver is not None:
        lines.append(
            f"QM waiver until {scan.waiver.expires_at}: "
            f"{scan.waiver.reason}")
    return _doc(
        "DISPATCH_SCAN", scan.id,
        f"Dispatch {session.dispatch_no if session else scan.id} "
        f"{scan.verdict}",
        scan.verdict, lines, internal_route="/dispatch-gate",
        part_id=(session.expected_part_id if session else None))
def extract_skill_cert(db, entity_id):
    """Operator ILUO certification (Module 2). ACTIVE rows only —
    a revoked cert returns None and archives any indexed revision.
    Dates are stated verbatim (expiry is derived by the reader
    against the certified/expires dates, never a stale baked-in
    EXPIRED label). Owner-scoped for inspectors in SQL prefilter;
    evidence file contents are never indexed."""
    from ..skill_models import SkillCertification
    cid = _uuid_or_none(entity_id)
    cert = (db.query(SkillCertification).filter_by(id=cid).first()
            if cid else None)
    if cert is None or cert.status != "ACTIVE":
        return None
    operator = cert.user.full_name if cert.user else "Operator"
    machine = cert.machine
    machine_label = (f"{machine.code} {machine.name}"
                     if machine else "machine")
    lines = [
        f"# Skill certification {operator} — {machine_label}",
        f"Operator {operator} holds ILUO level {cert.level} for "
        f"machine {machine_label}.",
        f"Certified at: {cert.certified_at or 'not recorded'}. "
        f"Expires at: {cert.expires_at or 'not recorded'}. "
        "An expired certification counts as level 0 / Unassigned.",
        "Skill levels: 0 Unassigned, I trainee (supervised), "
        "L independent, U can train others, O expert/assessor.",
    ]
    return _doc("SKILL_CERT", cert.id,
                f"Skill {operator} {machine.code if machine else ''}",
                cert.level, lines, internal_route="/skill-matrix",
                owner_id=cert.user_id, machine_id=cert.machine_id)

def extract_customer_complaint(db, entity_id):
    """Module 4 complaint corpus: QE/QM/Admin only (role_scope in
    ai/models.py); Inspector/Store can never retrieve it."""
    from ..complaint_models import CustomerComplaint
    cid = _uuid_or_none(entity_id)
    rec = (db.query(CustomerComplaint).filter_by(id=cid).first()
           if cid else None)
    if rec is None:
        return None
    lines = [f"# {rec.complaint_no} customer complaint "
             f"from {rec.customer_name}",
             f"Severity {rec.severity} status {rec.status}. "
             f"Affected lot {rec.affected_lot_code or 'No Data'}. "
             f"Reported qty {rec.reported_qty}.",
             f"Problem: {rec.description}",
             f"Linked NCR: {rec.ncr.ncr_number if rec.ncr else '-'} "
             f"({rec.ncr.status if rec.ncr else '-'})."]
    if rec.closure_note:
        lines.append(f"Closure: {rec.closure_note}")
    return _doc("CUSTOMER_COMPLAINT", rec.id, rec.complaint_no,
                rec.status, lines,
                internal_route=f"/complaints?id={rec.id}",
                part_id=rec.part_id)


def extract_debit_note(db, entity_id):
    """Module 4 debit-note corpus: FINANCIAL — QM/Admin only via
    role_scope; never Inspector/Store/QE. REJECTED notes archive."""
    from ..complaint_models import DebitNote
    did = _uuid_or_none(entity_id)
    note = db.query(DebitNote).filter_by(id=did).first() if did else None
    if note is None or note.status == "REJECTED":
        return None
    complaint = note.complaint
    lines = [f"# {note.dn_number} debit note {note.status}",
             f"Complaint {complaint.complaint_no if complaint else '-'} "
             f"customer {complaint.customer_name if complaint else '-'}.",
             f"Total INR {note.total_inr}. "
             f"ERP ref {note.erp_ref_no or 'pending'}."]
    for ln in note.lines:
        lines.append(f"Charge {ln.charge_type}: {ln.description} "
                     f"qty {ln.qty} rate INR {ln.rate_inr} "
                     f"amount INR {ln.amount_inr}")
    return _doc("DEBIT_NOTE", note.id, note.dn_number, note.status,
                lines, internal_route="/complaints",
                part_id=complaint.part_id if complaint else None)
def extract_mold_pm(db, entity_id):
    """Module 5: mold life/PM summary. entity_id = mold id.

    Honest data: an UNINITIALIZED lifetime counter is stated as
    No Data, never as 0 shots. Only allowlisted fields are indexed;
    role_scope (QUALITY_ROLES, store blocked) is stamped by _doc and
    SQL-prefiltered at retrieval."""
    from ..mold_models import Mold, MoldPmRecord
    mid = _uuid_or_none(entity_id)
    mold = db.query(Mold).filter_by(id=mid).first() if mid else None
    if mold is None or mold.status == "RETIRED":
        return None
    total = ("No Data (UNINITIALIZED)" if mold.total_shots is None
             else f"{mold.total_shots} shots")
    lines = [f"# Mold {mold.mold_code} life and PM status {mold.status}",
             f"Cavities: {mold.cavity_count}. PM interval: "
             f"{mold.pm_interval_shots or 'not configured'} shots. "
             f"Rated life: {mold.rated_life_shots or 'not configured'} "
             f"shots.",
             f"Total shots: {total}. Shots since PM: "
             f"{mold.shots_since_pm if mold.shots_since_pm is not None else 'No Data'}. "
             f"PM lock mode: {mold.pm_lock_mode}."]
    for rec in (db.query(MoldPmRecord).filter_by(mold_id=mold.id)
                .order_by(MoldPmRecord.created_at.desc()).limit(10).all()):
        lines.append(
            f"PM {rec.pm_type} at {rec.shots_at_pm} shots since PM, "
            f"{'verified' if rec.verified_by else 'pending verification'}.")
    return _doc("MOLD_PM", mold.id, f"Mold {mold.mold_code} PM",
                mold.status, lines, internal_route="/molds",
                part_id=mold.part_id)


# entity_type (outbox) -> extractor. Anything else is rejected.
EXTRACTORS = {
    "template_version": extract_template,
    "ncr": extract_ncr,
    "scar": extract_scar,
    "gauge": extract_gauge,
    "golden_sample": extract_golden,
    "inspection": extract_inspection,
    "grn": extract_grn,
    "sop_document": extract_sop_document,
    "dispatch_scan": extract_dispatch_scan,
    "skill_cert": extract_skill_cert,
    "customer_complaint": extract_customer_complaint,
    "debit_note": extract_debit_note,
    "mold_pm": extract_mold_pm,
}

# entity_type -> source_type, for archiving when extractor returns None.
ENTITY_SOURCE_TYPE = {
    "template_version": "TEMPLATE", "ncr": "NCR", "scar": "SCAR",
    "gauge": "GAUGE", "golden_sample": "GOLDEN",
    "inspection": "INSPECTION", "grn": "GRN", "sop_document": "SOP",
    "dispatch_scan": "DISPATCH_SCAN",
    "skill_cert": "SKILL_CERT",
    "customer_complaint": "CUSTOMER_COMPLAINT",
    "debit_note": "DEBIT_NOTE",
    "mold_pm": "MOLD_PM",
}
