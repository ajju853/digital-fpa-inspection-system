"""Report generation R1-R10 (LLD §9.2): Excel via openpyxl, PDF via reportlab.
Spreadsheet formula injection prevented by prefixing dangerous cells."""
import io
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from .schemas import utc_iso

# Optional "status" filter (PDF Ch12: date/machine/part/status) on the
# multi-row inspection reports. R1 is one named record, R5 is barcode
# traceability, R8 is by definition REJECTED-only — status stays an
# unknown parameter there and is rejected, not silently ignored.
REPORT_CATALOG = [
    {"code": "R1", "name": "Individual FPA Inspection Report", "params": ["inspection_id"]},
    {"code": "R2", "name": "Machine-wise Inspection Report", "params": ["machine_id", "date_from", "date_to", "status"]},
    {"code": "R3", "name": "Production Area Report", "params": ["area_id", "date_from", "date_to", "status"]},
    {"code": "R4", "name": "Part Number-wise Report", "params": ["part_number", "date_from", "date_to", "status"]},
    {"code": "R5", "name": "Barcode-wise Traceability Report", "params": ["barcode"]},
    {"code": "R6", "name": "Inspector-wise Report", "params": ["inspector_id", "date_from", "date_to", "status"]},
    {"code": "R7", "name": "Date-wise Inspection Report", "params": ["date_from", "date_to", "status"]},
    {"code": "R8", "name": "Rejection Report", "params": ["date_from", "date_to"]},
    {"code": "R9", "name": "Checkpoint-wise NG Report", "params": ["date_from", "date_to", "status"]},
    {"code": "R10", "name": "Monthly Quality Summary", "params": ["month", "status"]},
]

HEADERS = ["Inspection No", "Status", "Submitted", "Area", "Machine", "Part Number",
           "Revision", "Inspector", "Grade", "Internal Barcode", "External Barcode",
           "Bin Card Barcode", "NG Checkpoints", "Revision No"]


# Characters stripped before the formula check: C0 controls other
# than tab/LF/CR, DEL, and BOM. str.translate with a deletion table
# runs in C; the old per-char Python generator loop cost 723ms for
# 70k cells and scaled with cell length (measured ~15-90x slower
# than translate on long cells). Semantics are identical: exactly
# these codepoints are removed, everything else is untouched.
_SAFE_STRIP_TABLE = {ord(ch): None for ch in
                     "\x00\x01\x02\x03\x04\x05\x06\x07\x08\x0b\x0c"
                     "\x0e\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18"
                     "\x19\x1a\x1b\x1c\x1d\x1e\x1f\x7f\ufeff"}


def _safe(value):
    if isinstance(value, str):
        # Same guard as bulk_import._safe_cell: strip C0/DEL controls
        # and BOM so "\x7f=cmd" / "\ufeff=cmd" cannot smuggle a
        # formula past the leading-character check.
        value = value.translate(_SAFE_STRIP_TABLE)
        if value[:1] in ("\t", "\r") or \
                value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@",
                                                "|", "%"):
            return "'" + value
    return value


def inspection_row(insp) -> list:
    # Multi-row reports attach column-only _report_barcodes /
    # _report_ng_codes (see _report_inspections); single-inspection
    # reports use the ORM collections. Same values either way.
    barcodes = getattr(insp, "_report_barcodes", None)
    if barcodes is None:
        barcodes = {b.barcode_type: b.value for b in insp.barcodes}
    ng = getattr(insp, "_report_ng_codes", None)
    if ng is None:
        ng = [r.checkpoint.code for r in insp.checkpoint_results
              if r.verdict == "NG"]
    return [
        insp.inspection_number or str(insp.id), insp.status,
        utc_iso(insp.submitted_at) or "",
        insp.area.name if insp.area else "", insp.machine.code if insp.machine else "",
        insp.part_revision.part.part_number if insp.part_revision and insp.part_revision.part else "",
        insp.part_revision.revision_code if insp.part_revision else "",
        insp.inspector.full_name if insp.inspector else "",
        insp.surface_grade.code if insp.surface_grade else "",
        barcodes.get("INTERNAL", ""), barcodes.get("EXTERNAL", ""), barcodes.get("BIN_CARD", ""),
        ", ".join(ng), insp.revision_number,
    ]


def build_excel(title: str, inspections: list, extra_sheets: dict | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Inspections"
    ws.append([_safe(title)])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Generated {utc_iso(datetime.now(timezone.utc))}"])
    ws.append([])
    ws.append(HEADERS)
    header_fill = PatternFill("solid", fgColor="1F4E79")
    for cell in ws[4]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
    for insp in inspections:
        ws.append([_safe(v) for v in inspection_row(insp)])
    # Widths by letter: iterating ws.columns materializes a tuple of
    # every cell (rows x 14) just to read the first cell's letter.
    for idx in range(1, len(HEADERS) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 18
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:N{4 + len(inspections)}"
    for sheet_name, (headers, rows) in (extra_sheets or {}).items():
        s = wb.create_sheet(sheet_name[:31])
        s.append([_safe(h) for h in headers])
        for row in rows:
            s.append([_safe(v) for v in row])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# Helvetica is a WinAnsi (cp1252) font: characters outside cp1252
# (Devanagari names, the rupee sign) silently rendered as black
# squares. Map common symbols to readable ASCII and replace anything
# else unencodable with "?" (footnoted in the PDF), mirroring
# sqm_service._pdf_safe_text.
_PDF_SYMBOL_MAP = {
    "₹": "Rs. ", "✓": "OK", "✗": "NG",
    "✘": "NG", "→": "->", "≥": ">=",
    "≤": "<=", "≠": "!=", "×": "x",
}


def _pdf_text(value) -> tuple[str, bool]:
    """(text, replaced?) — text guaranteed cp1252-encodable."""
    text = "" if value is None else str(value)
    for symbol, replacement in _PDF_SYMBOL_MAP.items():
        text = text.replace(symbol, replacement)
    out, replaced = [], False
    for ch in text:
        try:
            out.append(ch.encode("cp1252").decode("cp1252"))
        except UnicodeEncodeError:
            out.append("?")
            replaced = True
    return "".join(out), replaced


def build_pdf(title: str, inspections: list, company_name: str = "",
              extra_sheets: dict | None = None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    replaced = False

    def draw(x, y, text):
        nonlocal replaced
        safe, was_replaced = _pdf_text(text)
        replaced = replaced or was_replaced
        c.drawString(x, y, safe)

    def footnote():
        if replaced:
            c.setFont("Helvetica-Oblique", 8)
            draw(15 * mm, 12 * mm,
                 "Note: '?' marks characters the PDF font cannot "
                 "render; see the Excel export for exact text.")

    def header(page_title: str):
        y = height - 18 * mm
        c.setFont("Helvetica-Bold", 15)
        draw(15 * mm, y, company_name or "Digital FPA Inspection System")
        y -= 8 * mm
        c.setFont("Helvetica-Bold", 12)
        draw(15 * mm, y, page_title)
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        draw(15 * mm, y, f"Report generated: {generated}")
        return y - 8 * mm

    if len(inspections) == 1:
        insp = inspections[0]
        y = header(title)
        barcodes = {b.barcode_type: b.value for b in insp.barcodes}
        lines = [
            f"Inspection reference: {insp.inspection_number or insp.id}",
            f"Status: {insp.status}   Revision: {insp.revision_number}",
            f"Production area: {insp.area.name if insp.area else ''}",
            f"Machine: {insp.machine.code if insp.machine else ''} — {insp.machine.name if insp.machine else ''}",
            f"Part: {insp.part_revision.part.part_number if insp.part_revision and insp.part_revision.part else ''}"
            f" ({insp.part_revision.part.name if insp.part_revision and insp.part_revision.part else ''})"
            f" Rev {insp.part_revision.revision_code if insp.part_revision else ''}",
            f"Batch/lot: {insp.batch_lot or '-'}",
            f"Inspector: {insp.inspector.full_name if insp.inspector else ''}",
            f"Submitted: {utc_iso(insp.submitted_at) or '-'}",
            f"Surface grade: {insp.surface_grade.code if insp.surface_grade else '-'}",
            f"Internal barcode: {barcodes.get('INTERNAL', '-')}",
            f"External barcode: {barcodes.get('EXTERNAL', '-')}",
            f"Bin card barcode: {barcodes.get('BIN_CARD', '-')}",
            f"Status reasons: {'; '.join(r.get('code', '') for r in (insp.status_reasons or []))}",
            f"Photographs attached: {len(insp.photos)}",
            "",
            "Checkpoint results:",
        ]
        c.setFont("Helvetica", 10)
        for line in lines:
            draw(15 * mm, y, line[:110])
            y -= 6 * mm
        results = sorted(insp.checkpoint_results,
                         key=lambda r: r.snapshot.get("sort_order", 99) if r.snapshot else 99)
        for r in results:
            if y < 20 * mm:
                c.showPage()
                y = header(title + " (continued)")
                c.setFont("Helvetica", 10)
            label = (r.snapshot or {}).get("label", r.checkpoint.code)
            draw(15 * mm, y,
                         f"{r.checkpoint.code}  {label[:52]:<52}  {r.verdict:<5}  "
                         f"{(r.result_value or '')[:18]}  {(r.remark or '')[:30]}")
            y -= 5.5 * mm
        footnote()
        c.showPage()
    else:
        y = header(title)
        c.setFont("Helvetica", 9)
        draw(15 * mm, y, f"Total inspections: {len(inspections)}")
        y -= 7 * mm
        for insp in inspections:
            if y < 18 * mm:
                c.showPage()
                y = header(title + " (continued)")
                c.setFont("Helvetica", 9)
            row = inspection_row(insp)
            draw(15 * mm, y,
                         f"{row[0]:<18} {row[1]:<13} {str(row[2])[:16]:<17} {row[4]:<10} "
                         f"{str(row[5])[:16]:<17} {str(row[7])[:20]}")
            y -= 5.5 * mm
        footnote()
        c.showPage()
    # Summary sheets (R9 "NG by checkpoint") ride along in Excel;
    # the PDF previously dropped them, so a checkpoint-wise report
    # contained no checkpoint-wise summary at all.
    for sheet_name, (headers, rows) in (extra_sheets or {}).items():
        y = header(f"{title} — {sheet_name}")
        c.setFont("Helvetica-Bold", 9)
        draw(15 * mm, y, "  ".join(f"{h:<24}" for h in headers))
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        for row in rows:
            if y < 18 * mm:
                footnote()
                c.showPage()
                y = header(f"{title} — {sheet_name} (continued)")
                c.setFont("Helvetica", 9)
            draw(15 * mm, y, "  ".join(f"{str(v):<24}" for v in row))
            y -= 5.5 * mm
        footnote()
        c.showPage()
    c.save()
    return buf.getvalue()
