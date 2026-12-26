"""Report generation R1-R10 (LLD §9.2): Excel via openpyxl, PDF via reportlab.
Spreadsheet formula injection prevented by prefixing dangerous cells."""
import io
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

REPORT_CATALOG = [
    {"code": "R1", "name": "Individual FPA Inspection Report", "params": ["inspection_id"]},
    {"code": "R2", "name": "Machine-wise Inspection Report", "params": ["machine_id", "date_from", "date_to"]},
    {"code": "R3", "name": "Production Area Report", "params": ["area_id", "date_from", "date_to"]},
    {"code": "R4", "name": "Part Number-wise Report", "params": ["part_number", "date_from", "date_to"]},
    {"code": "R5", "name": "Barcode-wise Traceability Report", "params": ["barcode"]},
    {"code": "R6", "name": "Inspector-wise Report", "params": ["inspector_id", "date_from", "date_to"]},
    {"code": "R7", "name": "Date-wise Inspection Report", "params": ["date_from", "date_to"]},
    {"code": "R8", "name": "Rejection Report", "params": ["date_from", "date_to"]},
    {"code": "R9", "name": "Checkpoint-wise NG Report", "params": ["date_from", "date_to"]},
    {"code": "R10", "name": "Monthly Quality Summary", "params": ["month"]},
]

HEADERS = ["Inspection No", "Status", "Submitted", "Area", "Machine", "Part Number",
           "Revision", "Inspector", "Grade", "Internal Barcode", "External Barcode",
           "Bin Card Barcode", "NG Checkpoints", "Revision No"]


def _safe(value):
    if isinstance(value, str):
        value = "".join(ch for ch in value
                        if ch in "\t\n\r" or ord(ch) >= 0x20)
        if value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@", "|", "%"):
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
        insp.submitted_at.isoformat() if insp.submitted_at else "",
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
    ws.append([f"Generated {datetime.now(timezone.utc).isoformat()}"])
    ws.append([])
    ws.append(HEADERS)
    header_fill = PatternFill("solid", fgColor="1F4E79")
    for cell in ws[4]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
    for insp in inspections:
        ws.append([_safe(v) for v in inspection_row(insp)])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 18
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


def build_pdf(title: str, inspections: list, company_name: str = "") -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def header(page_title: str):
        y = height - 18 * mm
        c.setFont("Helvetica-Bold", 15)
        c.drawString(15 * mm, y, company_name or "Digital FPA Inspection System")
        y -= 8 * mm
        c.setFont("Helvetica-Bold", 12)
        c.drawString(15 * mm, y, page_title)
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        c.drawString(15 * mm, y, f"Report generated: {generated}")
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
            f"Submitted: {insp.submitted_at.isoformat() if insp.submitted_at else '-'}",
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
            c.drawString(15 * mm, y, line[:110])
            y -= 6 * mm
        results = sorted(insp.checkpoint_results,
                         key=lambda r: r.snapshot.get("sort_order", 99) if r.snapshot else 99)
        for r in results:
            if y < 20 * mm:
                c.showPage()
                y = header(title + " (continued)")
                c.setFont("Helvetica", 10)
            label = (r.snapshot or {}).get("label", r.checkpoint.code)
            c.drawString(15 * mm, y,
                         f"{r.checkpoint.code}  {label[:52]:<52}  {r.verdict:<5}  "
                         f"{(r.result_value or '')[:18]}  {(r.remark or '')[:30]}")
            y -= 5.5 * mm
        c.showPage()
    else:
        y = header(title)
        c.setFont("Helvetica", 9)
        c.drawString(15 * mm, y, f"Total inspections: {len(inspections)}")
        y -= 7 * mm
        for insp in inspections:
            if y < 18 * mm:
                c.showPage()
                y = header(title + " (continued)")
                c.setFont("Helvetica", 9)
            row = inspection_row(insp)
            c.drawString(15 * mm, y,
                         f"{row[0]:<18} {row[1]:<13} {str(row[2])[:16]:<17} {row[4]:<10} "
                         f"{str(row[5])[:16]:<17} {str(row[7])[:20]}")
            y -= 5.5 * mm
        c.showPage()
    c.save()
    return buf.getvalue()
