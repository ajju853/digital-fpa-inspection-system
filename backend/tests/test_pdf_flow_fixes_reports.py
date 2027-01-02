"""PDF Ch12 reports flow: date/machine/part/STATUS filter.

The catalog had no status parameter, so {"status": "APPROVED"} was a
422 unknown-parameter on every report. Status is now an optional,
enum-validated filter on the multi-row inspection reports
(R2/R3/R4/R6/R7/R9/R10); R1 (single record), R5 (barcode
traceability) and R8 (REJECTED-only by definition) keep rejecting it
as unknown. Rows and export row_count must both reflect the filter.
"""
import io

from openpyxl import load_workbook

from tests.conftest import auth


def _insert(db, number, status, machine=None, part_rev=None):
    from app import models
    machine = machine or db.query(models.Machine) \
        .order_by(models.Machine.code).first()
    inspector = db.query(models.User).filter_by(username="inspector01").one()
    part_rev = part_rev or db.query(models.PartRevision).first()
    tmpl = db.query(models.InspectionTemplateVersion).first()
    insp = models.Inspection(
        inspection_number=number, machine_id=machine.id,
        area_id=machine.area_id, part_revision_id=part_rev.id,
        template_version_id=tmpl.id, inspector_id=inspector.id,
        status=status, inspection_kind="FPA")
    db.add(insp)
    db.commit()
    return insp


def _seed(client, tokens):
    """APPROVED + REJECTED + UNDER_REVIEW on machine/part #1, plus an
    APPROVED on another machine. Returns (machine_id, part_number)."""
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        machines = db.query(models.Machine) \
            .order_by(models.Machine.code).limit(2).all()
        part_rev = db.query(models.PartRevision).first()
        part_number = part_rev.part.part_number
        if db.query(models.Inspection).filter_by(
                inspection_number="PDF-STATUS-APPROVED").first():
            return str(machines[0].id), part_number
        _insert(db, "PDF-STATUS-APPROVED", "APPROVED",
                machines[0], part_rev)
        _insert(db, "PDF-STATUS-REJECTED", "REJECTED",
                machines[0], part_rev)
        _insert(db, "PDF-STATUS-REVIEW", "UNDER_REVIEW",
                machines[0], part_rev)
        _insert(db, "PDF-STATUS-OTHER-MACHINE", "APPROVED",
                machines[1], part_rev)
        return str(machines[0].id), part_number
    finally:
        db.close()


def _export(client, tokens, code, parameters):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qe01"),
                    json={"report_code": code, "format": "EXCEL",
                          "parameters": parameters})
    assert r.status_code == 201, r.text
    meta = r.json()
    dl = client.get(f"/api/v1/reports/exports/{meta['id']}/download",
                    headers=auth(tokens, "qe01"))
    assert dl.status_code == 200, dl.text
    wb = load_workbook(io.BytesIO(dl.content))
    rows = [(r[0], r[1]) for r in wb["Inspections"].iter_rows(
        min_row=5, values_only=True) if r[0]]
    return meta, rows


def test_r7_status_filter_rows_and_row_count(client, tokens):
    _seed(client, tokens)
    meta, rows = _export(client, tokens, "R7", {"status": "APPROVED"})
    assert {n for n, _ in rows} == {
        "PDF-STATUS-APPROVED", "PDF-STATUS-OTHER-MACHINE"}
    assert all(s == "APPROVED" for _, s in rows)
    assert meta["row_count"] == 2
    # No status -> unchanged behaviour (all rows).
    meta, rows = _export(client, tokens, "R7", {})
    assert meta["row_count"] == 4 and len(rows) == 4
    # Case-insensitive input, exact enum after normalization.
    meta, rows = _export(client, tokens, "R7", {"status": " rejected "})
    assert [n for n, _ in rows] == ["PDF-STATUS-REJECTED"]
    assert meta["row_count"] == 1


def test_r2_machine_and_r4_part_with_status(client, tokens):
    machine_id, part_number = _seed(client, tokens)
    meta, rows = _export(client, tokens, "R2",
                         {"machine_id": machine_id, "status": "APPROVED"})
    assert [n for n, _ in rows] == ["PDF-STATUS-APPROVED"]
    assert meta["row_count"] == 1
    meta, rows = _export(client, tokens, "R4",
                         {"part_number": part_number,
                          "status": "UNDER_REVIEW"})
    assert [n for n, _ in rows] == ["PDF-STATUS-REVIEW"]
    assert meta["row_count"] == 1


def test_catalog_advertises_status_only_where_supported(client, tokens):
    catalog = client.get("/api/v1/reports/catalog",
                         headers=auth(tokens, "qe01")).json()
    by_code = {r["code"]: r["params"] for r in catalog}
    for code in ("R2", "R3", "R4", "R6", "R7", "R9", "R10"):
        assert "status" in by_code[code], code
    for code in ("R1", "R5", "R8"):
        assert "status" not in by_code[code], code


def test_invalid_status_is_422_not_silent_empty(client, tokens):
    _seed(client, tokens)
    for bad in ("PASS", "APPROVE", 123, ["APPROVED"]):
        r = client.post("/api/v1/reports/exports",
                        headers=auth(tokens, "qe01"),
                        json={"report_code": "R7", "format": "EXCEL",
                              "parameters": {"status": bad}})
        assert r.status_code == 422, (bad, r.text)


def test_status_still_unknown_param_on_r1_r5_r8(client, tokens):
    for code, params in (
            ("R1", {"inspection_id": "x", "status": "APPROVED"}),
            ("R5", {"barcode": "x", "status": "APPROVED"}),
            ("R8", {"status": "REJECTED"}),
            ("R7", {"status": "APPROVED", "bogus": 1})):
        r = client.post("/api/v1/reports/exports",
                        headers=auth(tokens, "qe01"),
                        json={"report_code": code, "format": "EXCEL",
                              "parameters": params})
        assert r.status_code == 422, (code, r.text)
        assert "Unknown parameters" in r.text
