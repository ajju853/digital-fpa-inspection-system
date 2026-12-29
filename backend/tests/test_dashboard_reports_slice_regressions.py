"""Dashboard / shop-floor TV / reports slice regressions.

- R9 "NG by checkpoint" summary must count FPA-kind only (PATROL /
  CHANGEOVER NG verdicts inflated it so it never reconciled with the
  FPA inspections listed in the same export), in Excel and PDF.
- Report PDFs must not silently render non-cp1252 text (Devanagari
  names, rupee sign) as black squares.
- Dashboard summary/ng-pareto inverted date range is a 422 (like
  reports), not a silently all-zero payload.
- Public TV quarantine total includes machine-less (IQC) open holds.
"""
import base64
import io
import re
import zlib

from openpyxl import load_workbook

from tests.conftest import auth


def _insert_inspection(db, kind, number, verdict="NG"):
    from app import models
    machine = db.query(models.Machine).order_by(models.Machine.code).first()
    inspector = db.query(models.User).filter_by(username="inspector01").one()
    part_rev = db.query(models.PartRevision).first()
    tmpl = db.query(models.InspectionTemplateVersion).first()
    checkpoint = (db.query(models.Checkpoint)
                  .order_by(models.Checkpoint.code).first())
    insp = models.Inspection(
        inspection_number=number, machine_id=machine.id,
        area_id=machine.area_id, part_revision_id=part_rev.id,
        template_version_id=tmpl.id, inspector_id=inspector.id,
        status="REJECTED", inspection_kind=kind)
    db.add(insp)
    db.flush()
    db.add(models.InspectionCheckpoint(
        inspection_id=insp.id, checkpoint_id=checkpoint.id,
        verdict=verdict, result_value="NG", snapshot={}))
    db.commit()
    return checkpoint.code


def _export(client, tokens, code, fmt="EXCEL", parameters=None):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qe01"),
                    json={"report_code": code, "format": fmt,
                          "parameters": parameters or {}})
    assert r.status_code == 201, r.text
    dl = client.get(f"/api/v1/reports/exports/{r.json()['id']}/download",
                    headers=auth(tokens, "qe01"))
    assert dl.status_code == 200, dl.text
    return r.json(), dl.content


def _extract_pdf_text(content: bytes) -> str:
    out = []
    for m in re.finditer(rb"stream\n(.*?)~>endstream", content, re.S):
        try:
            out.append(zlib.decompress(
                base64.a85decode(m.group(1), adobe=False)).decode("latin1"))
        except Exception:
            pass
    return "\n".join(out)


def test_r9_ng_sheet_counts_fpa_only(client, tokens):
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        cp_code = _insert_inspection(db, "FPA", "SLICE-FPA-1")
        _insert_inspection(db, "PATROL", "SLICE-PATROL-1")
        _insert_inspection(db, "CHANGEOVER", "SLICE-CO-1")
    finally:
        db.close()
    meta, content = _export(client, tokens, "R9")
    wb = load_workbook(io.BytesIO(content))
    sheet = {r[0]: r[1] for r in wb["NG by checkpoint"].iter_rows(
        min_row=2, values_only=True) if r[0]}
    # Exactly the one FPA NG; patrol/changeover must not pollute.
    assert sheet == {cp_code: 1}
    main_numbers = {r[0] for r in wb["Inspections"].iter_rows(
        min_row=5, values_only=True) if r[0]}
    assert main_numbers == {"SLICE-FPA-1"}
    assert meta["row_count"] == 1


def test_r9_pdf_contains_ng_summary(client, tokens):
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        cp_code = _insert_inspection(db, "FPA", "SLICE-FPA-PDF")
        _insert_inspection(db, "PATROL", "SLICE-PATROL-PDF")
    finally:
        db.close()
    _, content = _export(client, tokens, "R9", fmt="PDF")
    text = _extract_pdf_text(content)
    assert "NG by checkpoint" in text
    assert cp_code in text
    assert "SLICE-PATROL-PDF" not in text


def test_pdf_text_sanitizes_non_cp1252():
    from app.reports import _pdf_text, build_pdf
    text, replaced = _pdf_text("Inspector अज्जू ₹500 — ok")
    assert "Rs. 500" in text
    assert "?" in text and replaced is True
    assert "—" in text  # cp1252-encodable punctuation survives
    pdf = build_pdf("Report", [], company_name="कंपनी ₹")
    assert pdf.startswith(b"%PDF")
    assert "Rs." in _extract_pdf_text(pdf)


def test_dashboard_inverted_range_is_422(client, tokens):
    for path in ("/api/v1/dashboard/summary", "/api/v1/dashboard/ng-pareto"):
        r = client.get(f"{path}?date_from=2026-12-21&date_to=2026-12-20",
                       headers=auth(tokens, "qm01"))
        assert r.status_code == 422, (path, r.text)
        same_day = client.get(
            f"{path}?date_from=2026-12-20&date_to=2026-12-20",
            headers=auth(tokens, "qm01"))
        assert same_day.status_code == 200, (path, same_day.text)


def test_public_tv_quarantine_total_includes_machineless_holds(
        client, tokens):
    from app import containment_models as cm
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        part = db.query(models.Part).first()
        qe = db.query(models.User).filter_by(username="qe01").one()
        machine = db.query(models.Machine).first()
        for n, machine_id in enumerate((machine.id, None)):
            db.add(cm.QuarantineRecord(
                hold_tag_no=f"QH-SLICE-{n}", client_event_id=f"slice-{n}",
                machine_id=machine_id, part_id=part.id, batch_lot="L1",
                qty_initial=1, qty_remaining=1, current_location="Bay",
                reason="slice", held_by=qe.id, status="HOLD"))
        db.commit()
    finally:
        db.close()
    payload = client.get("/api/v1/dashboard/shop-floor/public").json()
    # Plant total counts the machine-less IQC-style hold too.
    assert payload["quarantine_holds_count"] == 2
    blob = str(payload)
    assert "inspection_number" not in blob
    assert "held_by" not in blob
