"""QR label service: machine QR listing + print-ready A4 label PDFs.

Payloads reuse security.qr_payload (FPA1:<uuid>:<checksum>) — the QR
contains only the opaque token, no machine/user data. Every payload is
verified (parses + resolves to an ACTIVE MachineQrCode for that machine)
before it is rendered into a PDF.
"""
import io
import uuid
from datetime import datetime, timezone

from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4, A6
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.lib.utils import simpleSplit
from sqlalchemy.orm import Session, joinedload

from . import models
from .bulk_import_models import QrLabelDownload
from .deps import ApiError
from .security import parse_qr_payload, qr_payload
from .services import audit

LABELS_PER_PAGE = 8  # 2 columns x 4 rows on A4
# Hard cap on labels per PDF, enforced on BOTH the explicit-id path
# (routers_bulk QrPdfRequest max_length) and the omit-ids "all
# machines" path, which previously bypassed it (1000 labels = 24s
# CPU / 18MB). Plant has 41 machines; 500 is generous.
MAX_LABELS_PER_PDF = 500


def _now():
    return datetime.now(timezone.utc)


def _active_qrs(db: Session, machine_id):
    """All ACTIVE QR rows for a machine, newest first. Normally exactly
    one; concurrent regeneration can leave duplicates (no partial unique
    index on (machine_id) WHERE status='ACTIVE'), and every one of them
    validates, so callers that replace/print must account for all."""
    return (db.query(models.MachineQrCode)
            .filter_by(machine_id=machine_id, status="ACTIVE")
            .order_by(models.MachineQrCode.issued_at.desc(),
                      models.MachineQrCode.created_at.desc(),
                      models.MachineQrCode.id.desc()).all())


def _active_qr(db: Session, machine_id):
    actives = _active_qrs(db, machine_id)
    return actives[0] if actives else None


def _latest_qr_status(db: Session, machine_id):
    qr = (db.query(models.MachineQrCode)
          .filter_by(machine_id=machine_id)
          .order_by(models.MachineQrCode.issued_at.desc(),
                    models.MachineQrCode.created_at.desc(),
                    models.MachineQrCode.id.desc()).first())
    return qr.status if qr else "NONE"


def list_machines_for_labels(db: Session) -> list[dict]:
    # Inactive machines are listed too (is_active flag on each row): the
    # web QR page's "Include inactive machines" toggle filters/selects
    # from this list, and generate-all still covers active only. Only
    # soft-deleted machines are excluded.
    machines = (db.query(models.Machine)
                .options(joinedload(models.Machine.area))
                .filter(models.Machine.deleted_at.is_(None))
                .order_by(models.Machine.code).all())
    # One batched QR query for the whole list (was _active_qr +
    # _latest_qr_status per machine: 44 queries for 41 machines).
    # Newest-first ordering matches _active_qrs/_latest_qr_status, so
    # the first ACTIVE row per machine is current and the first row
    # overall is the latest status.
    active_by_machine: dict = {}
    latest_status_by_machine: dict = {}
    if machines:
        qr_rows = (db.query(models.MachineQrCode)
                   .filter(models.MachineQrCode.machine_id.in_(
                       [m.id for m in machines]))
                   .order_by(models.MachineQrCode.issued_at.desc(),
                             models.MachineQrCode.created_at.desc(),
                             models.MachineQrCode.id.desc()).all())
        for qr in qr_rows:
            latest_status_by_machine.setdefault(qr.machine_id, qr.status)
            if qr.status == "ACTIVE":
                active_by_machine.setdefault(qr.machine_id, qr)
    out = []
    for m in machines:
        qr = active_by_machine.get(m.id)
        out.append({
            "id": str(m.id), "code": m.code, "name": m.name,
            "is_active": m.is_active,
            "area": ({"id": str(m.area.id), "code": m.area.code,
                      "name": m.area.name} if m.area else None),
            "area_name": m.area.name if m.area else None,
            "qr_status": qr.status if qr else
            latest_status_by_machine.get(m.id, "NONE"),
            "has_active_qr": qr is not None,
            "qr_payload": qr_payload(qr.payload_token) if qr else None,
        })
    return out


def _ensure_active_qr(db: Session, machine, user, regenerate: bool):
    actives = _active_qrs(db, machine.id)
    if regenerate:
        # Replace EVERY active QR, not just the newest: any duplicate
        # left ACTIVE would keep validating after regeneration, which
        # promises previously printed labels stop validating.
        for qr in actives:
            qr.status = "REPLACED"
            qr.revoked_at = _now()
            qr.revoke_reason = "replaced via QR label regeneration"
        if actives:
            db.flush()
        actives = []
    elif len(actives) > 1:
        # Heal duplicate ACTIVE rows (concurrent generation): keep the
        # newest, supersede the rest so exactly one payload validates.
        for qr in actives[1:]:
            qr.status = "REPLACED"
            qr.revoked_at = _now()
            qr.revoke_reason = "duplicate active QR superseded"
        db.flush()
        actives = actives[:1]
    if actives:
        return actives[0]
    qr = models.MachineQrCode(machine_id=machine.id,
                              payload_token=uuid.uuid4(),
                              status="ACTIVE", issued_by=user.id)
    db.add(qr)
    db.flush()
    return qr


def _verify_payload(db: Session, machine, qr) -> str:
    payload = qr_payload(qr.payload_token)
    token = parse_qr_payload(payload)
    if token != qr.payload_token:
        raise ApiError(500, "QR_VERIFICATION_FAILED",
                       f"QR payload for {machine.code} does not parse")
    resolved = (db.query(models.MachineQrCode)
                .filter_by(payload_token=token, status="ACTIVE").first())
    if resolved is None or resolved.machine_id != machine.id:
        raise ApiError(500, "QR_VERIFICATION_FAILED",
                       f"QR payload for {machine.code} does not resolve "
                       "to that machine")
    return payload


def _draw_qr(c, payload, x, y, size):
    """Draw the actual scannable QR graphic (vector modules + quiet zone)
    with (x, y) as its bottom-left corner. barBorder is in modules, so
    4 gives the standard 4-module quiet zone scanners require."""
    widget = QrCodeWidget(payload, barWidth=size, barHeight=size,
                          barBorder=4)
    drawing = Drawing(size, size)
    drawing.add(widget)
    from reportlab.graphics import renderPDF
    renderPDF.draw(drawing, c, x, y)


def render_single_label_pdf(machine, payload) -> bytes:
    """One machine's print-ready A6 label: code/name/area, a large
    scannable QR graphic, the payload text small below it, scan hint."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A6, pageCompression=0)
    c.setTitle(f"FPA Machine QR Label {machine.code}")
    page_w, page_h = A6
    c.setFillColorRGB(0.08, 0.1, 0.14)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(page_w / 2, page_h - 16 * mm, machine.code)
    c.setFont("Helvetica", 11)
    for i, line in enumerate(simpleSplit(machine.name or "",
                                         "Helvetica", 11, page_w - 16 * mm)):
        c.drawCentredString(page_w / 2, page_h - (24 + 5 * i) * mm, line)
    c.setFont("Helvetica", 10)
    c.setFillColorRGB(0.35, 0.38, 0.42)
    c.drawCentredString(page_w / 2, page_h - 36 * mm,
                        machine.area.name if machine.area else "")
    qr_size = 68 * mm
    _draw_qr(c, payload, (page_w - qr_size) / 2,
             page_h - 40 * mm - qr_size, qr_size)
    c.setFont("Courier", 7)
    c.setFillColorRGB(0.35, 0.38, 0.42)
    c.drawCentredString(page_w / 2, page_h - 44 * mm - qr_size, payload)
    c.setFont("Helvetica-Bold", 10)
    c.setFillColorRGB(0.05, 0.35, 0.2)
    c.drawCentredString(page_w / 2, page_h - 50 * mm - qr_size,
                        "Scan with FPA app to start inspection")
    c.showPage()
    c.save()
    return buf.getvalue()


def _draw_label(c, x, y, width, height, machine, payload):
    """One label cell with (x, y) as its bottom-left corner."""
    c.saveState()
    c.setStrokeColorRGB(0.75, 0.78, 0.82)
    c.setLineWidth(0.7)
    c.roundRect(x, y, width, height, 6, stroke=1, fill=0)

    pad = 10
    qr_size = min(height - 2 * pad, 118)
    _draw_qr(c, payload, x + pad, y + (height - qr_size) / 2, qr_size)

    text_x = x + pad + qr_size + 10
    text_w = width - (text_x - x) - pad
    cursor = y + height - pad - 6

    def write(text, font, size, leading=None, color=(0.08, 0.1, 0.14)):
        nonlocal cursor
        c.setFont(font, size)
        c.setFillColorRGB(*color)
        for line in simpleSplit(text or "", font, size, text_w):
            cursor -= (leading or size + 3)
            c.drawString(text_x, cursor, line)
        cursor -= 3

    write(machine.name, "Helvetica-Bold", 11.5, 14)
    write(machine.code, "Helvetica-Bold", 15, 18, color=(0.05, 0.25, 0.5))
    write(machine.area.name if machine.area else "", "Helvetica", 10, 13)
    # Payload + footer pinned to the label bottom, full label width, so
    # the 46-char payload never overflows the label edge or crops.
    c.setFont("Courier", 6.5)
    c.setFillColorRGB(0.35, 0.38, 0.42)
    c.drawString(x + pad, y + pad + 14, payload)
    c.setFont("Helvetica-Bold", 9)
    c.setFillColorRGB(0.05, 0.35, 0.2)
    c.drawString(x + pad, y + pad + 2, "Scan to Open FPA Inspection")
    c.restoreState()


def render_labels_pdf(labels: list[tuple]) -> bytes:
    """labels: [(machine, payload)] -> A4 PDF bytes, 2x4 labels/page."""
    buf = io.BytesIO()
    # pageCompression=1: vector QR modules are hundreds of rect ops
    # per label; uncompressed that was ~18.2KB/label (18MB @1000).
    # Compressed streams are still standard PDF text/graphics.
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle("FPA Machine QR Labels")
    page_w, page_h = A4
    margin = 12 * mm
    gutter = 6 * mm
    cell_w = (page_w - 2 * margin - gutter) / 2
    cell_h = (page_h - 2 * margin - 3 * gutter) / 4
    for index, (machine, payload) in enumerate(labels):
        slot = index % LABELS_PER_PAGE
        if index and slot == 0:
            c.showPage()
        col, row = slot % 2, slot // 2
        x = margin + col * (cell_w + gutter)
        y = page_h - margin - (row + 1) * cell_h - row * gutter
        _draw_label(c, x, y, cell_w, cell_h, machine, payload)
    c.showPage()
    c.save()
    return buf.getvalue()


def _select_machines(db, machine_ids, include_inactive):
    query = (db.query(models.Machine)
             .options(joinedload(models.Machine.area))
             .filter(models.Machine.deleted_at.is_(None)))
    if machine_ids is not None:
        # An explicit empty selection is not "all machines" (omitting
        # machine_ids is). Treating [] as all would print — and with
        # regenerate=true, replace — every machine's QR label.
        if len(machine_ids) == 0:
            raise ApiError(422, "VALIDATION_ERROR",
                           "No machines selected",
                           {"fields": {"machine_ids": ["empty selection"]}})
        if len(machine_ids) > MAX_LABELS_PER_PDF:
            raise ApiError(
                422, "VALIDATION_ERROR",
                f"Too many machines selected: max "
                f"{MAX_LABELS_PER_PDF} labels per PDF",
                {"fields": {"machine_ids": [
                    f"exceeds {MAX_LABELS_PER_PDF} label limit"]}})
        wanted = []
        seen = set()
        for raw in machine_ids:
            mid = raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))
            if mid not in seen:
                seen.add(mid)
                wanted.append(mid)
        found = {m.id: m for m in query.filter(
            models.Machine.id.in_(wanted)).all()}
        missing = [str(mid) for mid in wanted if mid not in found]
        if missing:
            raise ApiError(422, "VALIDATION_ERROR", "Unknown machine ids",
                           {"fields": {"machine_ids": missing}})
        machines = [found[mid] for mid in wanted]
        if len(machines) > 500:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Too many machines for one label PDF "
                           "(max 500); select a subset",
                           {"fields": {"machine_ids": ["max 500"]}})
        inactive = [m.code for m in machines if not m.is_active]
        if inactive and not include_inactive:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Inactive machines requested; pass include_inactive=true "
                f"to print their labels: {', '.join(inactive)}",
                {"fields": {"machine_ids": inactive}})
        return machines
    if not include_inactive:
        query = query.filter(models.Machine.is_active.is_(True))
    # Same 500 cap as the explicit-id path (branch 407 capped this
    # omit-ids path at limit(501) + the >500 check below; load fix
    # expresses it via MAX_LABELS_PER_PDF): fetch one extra row to
    # detect overflow without loading/rendering an unbounded set.
    machines = (query.order_by(models.Machine.code)
                .limit(MAX_LABELS_PER_PDF + 1).all())
    if len(machines) > MAX_LABELS_PER_PDF:
        raise ApiError(
            422, "VALIDATION_ERROR",
            f"Too many machines to label: max {MAX_LABELS_PER_PDF} "
            "labels per PDF; select machines explicitly",
            {"fields": {"machine_ids": [
                f"exceeds {MAX_LABELS_PER_PDF} label limit"]}})
    if not machines:
        raise ApiError(422, "VALIDATION_ERROR", "No machines to label",
                       {"fields": {"machine_ids": ["empty"]}})
    if len(machines) > 500:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Too many machines for one label PDF "
                       "(max 500); select a subset",
                       {"fields": {"machine_ids": ["max 500"]}})
    return machines


def _batch_ensure_active_qrs(db: Session, machines, user,
                             regenerate: bool) -> dict:
    """machine_id -> ACTIVE MachineQrCode for every machine, with ONE
    batched SELECT (was _ensure_active_qr per machine: 2 SELECTs per
    label incl. verify, 407 queries @200 / 2007 @1000). Semantics
    identical to _ensure_active_qr: regenerate replaces EVERY active
    row, duplicates are healed keeping the newest, missing rows are
    created. All writes flush once."""
    actives_by_machine: dict = {m.id: [] for m in machines}
    if machines:
        rows = (db.query(models.MachineQrCode)
                .filter(models.MachineQrCode.machine_id.in_(
                    [m.id for m in machines]),
                    models.MachineQrCode.status == "ACTIVE")
                .order_by(models.MachineQrCode.issued_at.desc(),
                          models.MachineQrCode.created_at.desc(),
                          models.MachineQrCode.id.desc()).all())
        for qr in rows:
            actives_by_machine[qr.machine_id].append(qr)
    chosen = {}
    dirty = False
    for machine in machines:
        actives = actives_by_machine[machine.id]
        if regenerate:
            for qr in actives:
                qr.status = "REPLACED"
                qr.revoked_at = _now()
                qr.revoke_reason = "replaced via QR label regeneration"
            dirty = dirty or bool(actives)
            actives = []
        elif len(actives) > 1:
            for qr in actives[1:]:
                qr.status = "REPLACED"
                qr.revoked_at = _now()
                qr.revoke_reason = "duplicate active QR superseded"
            dirty = True
            actives = actives[:1]
        if actives:
            chosen[machine.id] = actives[0]
        else:
            qr = models.MachineQrCode(machine_id=machine.id,
                                      payload_token=uuid.uuid4(),
                                      status="ACTIVE", issued_by=user.id)
            db.add(qr)
            chosen[machine.id] = qr
            dirty = True
    if dirty:
        db.flush()
    return chosen


def _verify_payload_batched(machine, qr, token_owner: dict) -> str:
    """_verify_payload without its per-label SELECT: the token ->
    machine map comes from the same batched ACTIVE query (plus rows
    just created above), and payload_token is unique, so resolution
    semantics are identical."""
    payload = qr_payload(qr.payload_token)
    token = parse_qr_payload(payload)
    if token != qr.payload_token:
        raise ApiError(500, "QR_VERIFICATION_FAILED",
                       f"QR payload for {machine.code} does not parse")
    if token_owner.get(token) != machine.id:
        raise ApiError(500, "QR_VERIFICATION_FAILED",
                       f"QR payload for {machine.code} does not resolve "
                       "to that machine")
    return payload


def generate_labels_pdf(db: Session, user, machine_ids=None,
                        include_inactive=False, regenerate=False):
    """Returns (pdf_bytes, machines). Creates/replaces QR rows as needed,
    verifies every payload, records download history + audit, commits."""
    machines = _select_machines(db, machine_ids, include_inactive)
    qr_by_machine = _batch_ensure_active_qrs(db, machines, user,
                                             regenerate)
    token_owner = {qr.payload_token: mid
                   for mid, qr in qr_by_machine.items()}
    labels = [(machine, _verify_payload_batched(
        machine, qr_by_machine[machine.id], token_owner))
        for machine in machines]
    pdf = render_labels_pdf(labels)
    download = QrLabelDownload(
        generated_by=user.id,
        machine_ids=[str(m.id) for m in machines],
        count=len(machines), regenerated=bool(regenerate))
    db.add(download)
    db.flush()
    audit(db, user, "QR_LABELS_GENERATED", "qr_label_download", download.id,
          after={"count": len(machines), "regenerated": bool(regenerate),
                 "machine_codes": [m.code for m in machines]})
    db.commit()
    return pdf, machines


def render_hold_tag_pdf(record: dict) -> bytes:
    """Print-ready red Quarantine Hold Tag (A6, Phase 2).

    Reuses the shared QR renderer (_draw_qr). The QR payload is the
    opaque containment deep link (/containment/{id}) plus the hold
    tag number — no user names, remarks or other PII on the sticker.
    """
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A6, pageCompression=0)
    hold_tag = str(record.get("hold_tag_no") or "")
    c.setTitle(f"FPA Quarantine Hold Tag {hold_tag}")
    page_w, page_h = A6
    # Red HOLD banner (safety semantics: NG/hold is always red + X).
    c.setFillColorRGB(0.85, 0.08, 0.08)
    c.rect(0, page_h - 22 * mm, page_w, 22 * mm, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(page_w / 2, page_h - 14 * mm, "X  QUARANTINE HOLD")
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(page_w / 2, page_h - 19.5 * mm,
                        "DO NOT USE - DO NOT DISPATCH")
    c.setFillColorRGB(0.08, 0.1, 0.14)
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(page_w / 2, page_h - 32 * mm, hold_tag)
    lines = [
        f"Status: {record.get('status') or ''}",
        f"Machine: {record.get('machine_code') or ''}",
        f"Part: {record.get('part_number') or ''}"
        + (f" Rev {record.get('revision_code')}"
           if record.get("revision_code") else ""),
        f"Batch/Lot: {record.get('batch_lot') or ''}",
        f"Qty held: {record.get('qty_remaining')} "
        f"{record.get('qty_unit') or ''} of "
        f"{record.get('qty_initial')}",
        f"Location: {record.get('current_location') or ''}",
    ]
    c.setFont("Helvetica", 10.5)
    y = page_h - 40 * mm
    for line in lines:
        for wrapped in simpleSplit(line, "Helvetica", 10.5,
                                   page_w - 16 * mm):
            c.drawCentredString(page_w / 2, y, wrapped)
            y -= 5 * mm
    payload = f"/containment/{record.get('id')}"
    qr_size = 42 * mm
    _draw_qr(c, payload, (page_w - qr_size) / 2, y - qr_size - 2 * mm,
             qr_size)
    c.setFont("Courier", 7)
    c.setFillColorRGB(0.35, 0.38, 0.42)
    c.drawCentredString(page_w / 2, y - qr_size - 7 * mm, payload)
    c.setFont("Helvetica-Bold", 9)
    c.setFillColorRGB(0.85, 0.08, 0.08)
    c.drawCentredString(
        page_w / 2, 10 * mm,
        "Release only by QE/QM other than holder (four-eyes)")
    c.showPage()
    c.save()
    return buf.getvalue()


def render_lot_label_pdf(batch: dict) -> bytes:
    """Print-ready material lot label (A6, SQM Phase 1).

    Reuses the shared QR renderer (_draw_qr). The QR payload is
    the MAT-YYYY-XXXX internal lot code itself — exactly what
    mobile IQC scanning parses (parseLotCode) to open the lot.
    No contact/PO/GST data on the sticker; supplier + part +
    supplier batch are the traceability minimum a store label
    needs. Banner whitelist: green ONLY for a non-expired
    ACCEPTED/RELEASED lot; expired is always red EXPIRED whatever
    the IQC status, PENDING_IQC amber, everything else red.
    """
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A6, pageCompression=0)
    lot = str(batch.get("internal_lot_code") or "")
    c.setTitle(f"FPA Material Lot {lot}")
    page_w, page_h = A6
    iqc_status = str(batch.get("iqc_status") or "")
    expired = bool(batch.get("expired"))
    if not expired and batch.get("expiry_date"):
        try:
            expiry = datetime.fromisoformat(
                str(batch["expiry_date"])[:10]).date()
            expired = expiry < datetime.now(timezone.utc).date()
        except ValueError:
            expired = False
    if expired or iqc_status == "EXPIRED":
        banner, sub, rgb = ("EXPIRED", "DO NOT USE - MATERIAL EXPIRED",
                            (0.85, 0.08, 0.08))
    elif iqc_status == "PENDING_IQC":
        banner, sub, rgb = ("PENDING IQC", "DO NOT USE - AWAITING IQC",
                            (0.85, 0.45, 0.0))
    elif iqc_status in ("ACCEPTED", "RELEASED"):
        banner, sub, rgb = (f"IQC {iqc_status}",
                            "Verify status in system before use",
                            (0.08, 0.35, 0.12))
    else:
        banner, sub, rgb = (f"IQC {iqc_status or 'UNKNOWN'}",
                            "DO NOT USE - DO NOT DISPATCH",
                            (0.85, 0.08, 0.08))
    c.setFillColorRGB(*rgb)
    c.rect(0, page_h - 22 * mm, page_w, 22 * mm, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(page_w / 2, page_h - 14 * mm, banner)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawCentredString(page_w / 2, page_h - 19.5 * mm, sub)
    c.setFillColorRGB(0.08, 0.1, 0.14)
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(page_w / 2, page_h - 32 * mm, lot)
    lines = [
        f"GRN: {batch.get('grn_number') or ''}",
        f"Supplier: {batch.get('supplier_code') or ''} "
        f"{batch.get('supplier_name') or ''}",
        f"Part: {batch.get('part_number') or ''}"
        + (f" Rev {batch.get('revision_code')}"
           if batch.get("revision_code") else ""),
        f"Supplier batch: {batch.get('supplier_batch_no') or ''}",
        f"Qty: {batch.get('qty_received')} "
        f"{batch.get('unit') or ''} (quarantined "
        f"{batch.get('qty_quarantined')})",
        f"Bin: {batch.get('storage_bin') or '-'}",
    ]
    if batch.get("expiry_date"):
        lines.append(f"Expiry: {batch.get('expiry_date')}")
    c.setFont("Helvetica", 10.5)
    y = page_h - 40 * mm
    for line in lines:
        for wrapped in simpleSplit(line, "Helvetica", 10.5,
                                   page_w - 16 * mm):
            c.drawCentredString(page_w / 2, y, wrapped)
            y -= 5 * mm
    payload = lot
    qr_size = 38 * mm
    _draw_qr(c, payload, (page_w - qr_size) / 2, y - qr_size - 2 * mm,
             qr_size)
    c.setFont("Courier", 7)
    c.setFillColorRGB(0.35, 0.38, 0.42)
    c.drawCentredString(page_w / 2, y - qr_size - 7 * mm, lot)
    c.showPage()
    c.save()
    return buf.getvalue()
