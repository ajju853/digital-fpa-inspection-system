"""Regression tests for API-audit fix slice A (master data / bulk / QR):

1. Checkpoint PUT partial payload must not wipe stored criteria.
2. Bulk single-label PDF Content-Disposition header injection.
3. Master-data validation bounds (strip / non-blank / DB width) +
   case-insensitive template-code duplicate check.
4. Parts bulk import: blank revision on create_or_update keeps current.
5. Duplicate ACTIVE QR rows: every surface picks the newest.
6. PATCH machine/part + create revision on soft-deleted rows -> 404.
7. Part revision notes/effective_from exposed, deterministic order.
8. GET versions of a nonexistent template -> 404.
9. TemplateVersionOut exposes published_by/published_at.
10. QrPdfRequest rejects unknown fields.
11. Bogus rule_set keys -> 422.
"""
import io
import uuid
from datetime import datetime, timedelta, timezone

from openpyxl import Workbook

from tests.conftest import auth

PART_HEADERS = ["part_number", "part_description", "revision",
                "product_category", "customer_reference", "active_status"]


def suffix(n=8):
    return uuid.uuid4().hex[:n].upper()


def db_session():
    from app.database import SessionLocal
    return SessionLocal()


def area_id(client, tokens):
    return client.get("/api/v1/production-areas",
                      headers=auth(tokens, "admin")).json()[0]["id"]


def make_machine(client, tokens, code=None, name="Audit Machine"):
    r = client.post("/api/v1/machines", headers=auth(tokens, "admin"), json={
        "area_id": area_id(client, tokens),
        "code": code or f"AUD-{suffix()}", "name": name})
    assert r.status_code == 201, r.text
    return r.json()


def make_part(client, tokens, revision_code="A"):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"AUD-PN-{suffix()}", "name": "Audit Part",
        "revision_code": revision_code})
    assert r.status_code == 201, r.text
    return r.json()


def make_template_version(client, tokens):
    qm = auth(tokens, "qm01")
    r = client.post("/api/v1/inspection-templates", headers=qm, json={
        "code": f"AUD-T-{suffix()}", "name": "Audit Template"})
    assert r.status_code == 201, r.text
    template = r.json()
    r = client.post(f"/api/v1/inspection-templates/{template['id']}/versions",
                    headers=qm)
    assert r.status_code == 201, r.text
    return template, r.json()


# ---------------- 1. checkpoint PUT exclude_unset ----------------
def test_checkpoint_put_partial_payload_preserves_criteria(client, tokens):
    qm = auth(tokens, "qm01")
    _template, tv = make_template_version(client, tokens)
    cp = client.get("/api/v1/checkpoints", headers=qm).json()[0]
    full = {"checkpoint_id": cp["id"], "label": "Torque check",
            "instruction": "Use calibrated wrench",
            "acceptance_criteria": "10-20 Nm", "result_type": "NUMERIC",
            "is_required": True, "is_enabled": True, "sort_order": 1,
            "numeric_min": 10.0, "numeric_max": 20.0, "unit": "Nm",
            "select_options": ["x"], "ng_values": ["NG"],
            "photo_required": True, "config": {"gauge": "TW-1"}}
    r = client.put(f"/api/v1/template-versions/{tv['id']}/checkpoints",
                   headers=qm, json={"checkpoints": [full]})
    assert r.status_code == 200, r.text
    saved = r.json()["checkpoints"][0]
    for field in ("instruction", "acceptance_criteria", "result_type",
                  "is_enabled", "unit", "photo_required", "config"):
        assert saved[field] == full[field], field
    assert saved["numeric_min"] == 10.0 and saved["numeric_max"] == 20.0

    # Partial payload: only label/sort_order sent — nothing else may move.
    r = client.put(f"/api/v1/template-versions/{tv['id']}/checkpoints",
                   headers=qm, json={"checkpoints": [{
                       "checkpoint_id": cp["id"], "label": "Torque check v2",
                       "sort_order": 1}]})
    assert r.status_code == 200, r.text
    saved = r.json()["checkpoints"][0]
    assert saved["label"] == "Torque check v2"
    assert saved["instruction"] == "Use calibrated wrench"
    assert saved["acceptance_criteria"] == "10-20 Nm"
    assert saved["result_type"] == "NUMERIC"
    assert saved["is_required"] is True and saved["is_enabled"] is True
    assert saved["numeric_min"] == 10.0 and saved["numeric_max"] == 20.0
    assert saved["unit"] == "Nm" and saved["select_options"] == ["x"]
    assert saved["ng_values"] == ["NG"]
    assert saved["photo_required"] is True
    assert saved["config"] == {"gauge": "TW-1"}

    # Explicit null clears a nullable field; untouched fields survive.
    r = client.put(f"/api/v1/template-versions/{tv['id']}/checkpoints",
                   headers=qm, json={"checkpoints": [{
                       "checkpoint_id": cp["id"], "label": "Torque check v2",
                       "sort_order": 1, "instruction": None, "unit": None}]})
    assert r.status_code == 200, r.text
    saved = r.json()["checkpoints"][0]
    assert saved["instruction"] is None and saved["unit"] is None
    assert saved["acceptance_criteria"] == "10-20 Nm"
    assert saved["is_enabled"] is True

    # Effective-range validation: new min against the STORED max.
    r = client.put(f"/api/v1/template-versions/{tv['id']}/checkpoints",
                   headers=qm, json={"checkpoints": [{
                       "checkpoint_id": cp["id"], "label": "Torque check v2",
                       "sort_order": 1, "numeric_min": 99.0}]})
    assert r.status_code == 422, r.text


# ---------------- 2. bulk single-label header injection ----------------
def test_bulk_single_label_pdf_sanitizes_machine_code_header(client, tokens):
    from app import models
    db = db_session()
    try:
        area = db.query(models.ProductionArea).first()
        machine = models.Machine(
            area_id=area.id, code='EV"IL\r\nX-Injected: 1 ü',
            name="Evil Code Machine")
        db.add(machine)
        db.flush()
        db.add(models.MachineQrCode(machine_id=machine.id,
                                    payload_token=uuid.uuid4(),
                                    status="ACTIVE"))
        db.commit()
        machine_id = str(machine.id)
    finally:
        db.close()
    for path in (f"/api/v1/qr-labels/machines/{machine_id}/label.pdf",
                 f"/api/v1/machines/{machine_id}/qr-label.pdf"):
        r = client.get(path, headers=auth(tokens, "admin"))
        assert r.status_code == 200, (path, r.text)
        disposition = r.headers["content-disposition"]
        assert "\r" not in disposition and "\n" not in disposition
        assert disposition.count('"') == 2, disposition
        disposition.encode("ascii")  # unicode must not 500 / leak raw
        assert "X-Injected" not in r.headers


# ---------------- 3. validation bounds ----------------
def test_master_data_validation_bounds(client, tokens):
    admin, qm = auth(tokens, "admin"), auth(tokens, "qm01")
    aid = area_id(client, tokens)
    bad_machines = [
        {"area_id": aid, "code": "", "name": "X"},
        {"area_id": aid, "code": "   ", "name": "X"},
        {"area_id": aid, "code": "A" * 33, "name": "X"},
        {"area_id": aid, "code": f"AUD-{suffix()}", "name": ""},
        {"area_id": aid, "code": f"AUD-{suffix()}", "name": "  "},
        {"area_id": aid, "code": f"AUD-{suffix()}", "name": "N" * 129},
    ]
    for body in bad_machines:
        r = client.post("/api/v1/machines", headers=admin, json=body)
        assert r.status_code == 422, (body, r.text)
    # Stripping: padded valid values are stored trimmed.
    code = f"AUD-{suffix()}"
    r = client.post("/api/v1/machines", headers=admin, json={
        "area_id": aid, "code": f"  {code}  ", "name": "  Padded Name  "})
    assert r.status_code == 201, r.text
    assert r.json()["code"] == code and r.json()["name"] == "Padded Name"
    machine_id = r.json()["id"]
    for body in ({"name": "   "}, {"name": "N" * 129}):
        r = client.patch(f"/api/v1/machines/{machine_id}",
                         headers=admin, json=body)
        assert r.status_code == 422, (body, r.text)

    bad_parts = [
        {"part_number": "", "name": "X"},
        {"part_number": "  ", "name": "X"},
        {"part_number": "P" * 65, "name": "X"},
        {"part_number": f"AUD-PN-{suffix()}", "name": " "},
        {"part_number": f"AUD-PN-{suffix()}", "name": "N" * 256},
        {"part_number": f"AUD-PN-{suffix()}", "name": "X",
         "revision_code": " "},
        {"part_number": f"AUD-PN-{suffix()}", "name": "X",
         "revision_code": "R" * 33},
    ]
    for body in bad_parts:
        r = client.post("/api/v1/parts", headers=admin, json=body)
        assert r.status_code == 422, (body, r.text)
    part = make_part(client, tokens)
    for body in ({"name": " "}, {"name": "N" * 256}):
        r = client.patch(f"/api/v1/parts/{part['id']}",
                         headers=admin, json=body)
        assert r.status_code == 422, (body, r.text)
    for body in ({"revision_code": " "}, {"revision_code": "R" * 33}):
        r = client.post(f"/api/v1/parts/{part['id']}/revisions",
                        headers=admin, json=body)
        assert r.status_code == 422, (body, r.text)

    bad_templates = [
        {"code": "", "name": "X"}, {"code": "  ", "name": "X"},
        {"code": "T" * 65, "name": "X"},
        {"code": f"AUD-T-{suffix()}", "name": " "},
        {"code": f"AUD-T-{suffix()}", "name": "N" * 256},
    ]
    for body in bad_templates:
        r = client.post("/api/v1/inspection-templates",
                        headers=qm, json=body)
        assert r.status_code == 422, (body, r.text)
    # Duplicate template code is case-insensitive (seeded + fresh).
    r = client.post("/api/v1/inspection-templates", headers=qm,
                    json={"code": "global-fpa", "name": "Clone"})
    assert r.status_code == 422, r.text
    tcode = f"AUD-T-{suffix()}"
    r = client.post("/api/v1/inspection-templates", headers=qm,
                    json={"code": f"  {tcode}  ", "name": "  Trimmed  "})
    assert r.status_code == 201, r.text
    assert r.json()["code"] == tcode and r.json()["name"] == "Trimmed"
    r = client.post("/api/v1/inspection-templates", headers=qm,
                    json={"code": tcode.lower(), "name": "Clone"})
    assert r.status_code == 422, r.text


# ---------------- 4. bulk parts blank revision ----------------
def _parts_xlsx(rows):
    wb = Workbook()
    ws = wb.active
    ws.append(PART_HEADERS)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _import_parts(client, tokens, rows, mode):
    admin = auth(tokens, "admin")
    r = client.post("/api/v1/imports/parts/preview", headers=admin,
                    files={"file": ("parts.xlsx",
                                    io.BytesIO(_parts_xlsx(rows)),
                                    "application/vnd.openxmlformats-"
                                    "officedocument.spreadsheetml.sheet")},
                    data={"mode": mode})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    r = client.post("/api/v1/imports/parts/commit", headers=admin,
                    json={"job_id": job_id})
    assert r.status_code == 200, r.text
    return r.json()


def _part_by_number(client, tokens, part_number):
    r = client.get("/api/v1/parts", headers=auth(tokens, "admin"),
                   params={"q": part_number})
    assert r.status_code == 200, r.text
    return next(p for p in r.json()["data"]
                if p["part_number"] == part_number)


def test_bulk_parts_blank_revision_keeps_current_on_update(client, tokens):
    part = make_part(client, tokens, revision_code="B")
    _import_parts(client, tokens,
                  [[part["part_number"], "Updated description", None,
                    None, None, None]],
                  mode="create_or_update")
    after = _part_by_number(client, tokens, part["part_number"])
    current = [r for r in after["revisions"] if r["is_current"]]
    assert [r["revision_code"] for r in current] == ["B"], after
    assert "A" not in {r["revision_code"] for r in after["revisions"]}

    # Blank revision on CREATE still defaults to A.
    number = f"AUD-PN-{suffix()}"
    _import_parts(client, tokens,
                  [[number, "Fresh part", None, None, None, None]],
                  mode="create_only")
    created = _part_by_number(client, tokens, number)
    assert [r["revision_code"] for r in created["revisions"]
            if r["is_current"]] == ["A"]

    # Explicit revision on update still switches current.
    _import_parts(client, tokens,
                  [[part["part_number"], "Updated again", "C",
                    None, None, None]],
                  mode="create_or_update")
    after = _part_by_number(client, tokens, part["part_number"])
    assert [r["revision_code"] for r in after["revisions"]
            if r["is_current"]] == ["C"]


# ---------------- 5. duplicate ACTIVE QR ordering ----------------
def test_duplicate_active_qr_newest_wins_everywhere(client, tokens):
    from app import models
    admin = auth(tokens, "admin")
    machine = make_machine(client, tokens)
    newest_token = uuid.uuid4()
    db = db_session()
    try:
        db.add(models.MachineQrCode(
            machine_id=uuid.UUID(machine["id"]),
            payload_token=newest_token, status="ACTIVE",
            issued_at=datetime.now(timezone.utc) + timedelta(days=1)))
        db.commit()
    finally:
        db.close()

    got = client.get(f"/api/v1/machines/{machine['id']}",
                     headers=admin).json()
    assert str(newest_token) in got["qr_payload"], got

    labels = client.get("/api/v1/qr-labels/machines",
                        headers=admin).json()["data"]
    row = next(m for m in labels if m["id"] == machine["id"])
    assert row["qr_payload"] == got["qr_payload"]

    pdf = client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                     headers=admin)
    assert pdf.status_code == 200, pdf.text
    assert got["qr_payload"].encode() in pdf.content

    pdf = client.get(f"/api/v1/qr-labels/machines/{machine['id']}/label.pdf",
                     headers=admin)
    assert pdf.status_code == 200, pdf.text
    assert got["qr_payload"].encode() in pdf.content


# ---------------- 6. soft-deleted rows ----------------
def test_patch_and_revision_on_soft_deleted_rows_404(client, tokens):
    from app import models
    from app.services import utcnow
    admin = auth(tokens, "admin")
    machine = make_machine(client, tokens)
    r = client.delete(f"/api/v1/machines/{machine['id']}", headers=admin)
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/v1/machines/{machine['id']}", headers=admin,
                     json={"name": "Zombie"})
    assert r.status_code == 404, r.text

    part = make_part(client, tokens)
    db = db_session()
    try:
        row = db.query(models.Part).filter_by(
            id=uuid.UUID(part["id"])).first()
        row.deleted_at = utcnow()
        db.commit()
    finally:
        db.close()
    r = client.patch(f"/api/v1/parts/{part['id']}", headers=admin,
                     json={"name": "Zombie"})
    assert r.status_code == 404, r.text
    r = client.post(f"/api/v1/parts/{part['id']}/revisions",
                    headers=admin, json={"revision_code": "Z"})
    assert r.status_code == 404, r.text


# ---------------- 7. revision notes/effective_from + order ----------------
def test_part_revision_notes_effective_from_exposed_and_ordered(client, tokens):
    admin = auth(tokens, "admin")
    part = make_part(client, tokens)  # revision A, no notes/effective_from
    r = client.post(f"/api/v1/parts/{part['id']}/revisions", headers=admin,
                    json={"revision_code": "B", "make_current": False,
                          "notes": "Second rev",
                          "effective_from": "2026-02-01"})
    assert r.status_code == 201, r.text
    r = client.post(f"/api/v1/parts/{part['id']}/revisions", headers=admin,
                    json={"revision_code": "C", "make_current": True,
                          "notes": "Backdated rev",
                          "effective_from": "2025-01-15"})
    assert r.status_code == 201, r.text
    revisions = r.json()["revisions"]
    # Undated first, then effective_from ascending.
    assert [rev["revision_code"] for rev in revisions] == ["A", "C", "B"]
    by_code = {rev["revision_code"]: rev for rev in revisions}
    assert by_code["A"]["notes"] is None
    assert by_code["A"]["effective_from"] is None
    assert by_code["B"]["notes"] == "Second rev"
    assert by_code["B"]["effective_from"] == "2026-02-01"
    assert by_code["C"]["notes"] == "Backdated rev"
    assert by_code["C"]["effective_from"] == "2025-01-15"
    # Same shape via the list endpoint.
    listed = _part_by_number(client, tokens, part["part_number"])
    assert listed["revisions"] == revisions


# ---------------- 8 + 9. template versions 404 / published_* ----------------
def test_template_versions_404_and_published_fields(client, tokens):
    from app import models
    qm = auth(tokens, "qm01")
    r = client.get(f"/api/v1/inspection-templates/{uuid.uuid4()}/versions",
                   headers=qm)
    assert r.status_code == 404, r.text

    template, tv = make_template_version(client, tokens)
    assert tv["published_by"] is None and tv["published_at"] is None
    r = client.get(f"/api/v1/inspection-templates/{template['id']}/versions",
                   headers=qm)
    assert r.status_code == 200, r.text
    assert r.json()[0]["published_by"] is None

    published_at = datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc)
    db = db_session()
    try:
        row = db.query(models.InspectionTemplateVersion).filter_by(
            id=uuid.UUID(tv["id"])).first()
        publisher = db.query(models.User).filter_by(username="qm01").first()
        row.published_by = publisher.id
        row.published_at = published_at
        db.commit()
        publisher_id = str(publisher.id)
    finally:
        db.close()
    r = client.get(f"/api/v1/template-versions/{tv['id']}", headers=qm)
    assert r.status_code == 200, r.text
    assert r.json()["published_by"] == publisher_id
    assert r.json()["published_at"] == "2026-12-01T10:30:00Z"


# ---------------- 10. QrPdfRequest extra=forbid ----------------
def test_qr_pdf_request_rejects_unknown_fields(client, tokens):
    admin = auth(tokens, "admin")
    machine = make_machine(client, tokens)
    r = client.post("/api/v1/qr-labels/pdf", headers=admin, json={
        "machine_ids": [machine["id"]], "bogus_field": True})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/qr-labels/pdf", headers=admin, json={
        "machine_ids": [machine["id"]]})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"


# ---------------- 11. bogus rule_set keys ----------------
def test_rule_set_unknown_keys_rejected(client, tokens):
    qm = auth(tokens, "qm01")
    _template, tv = make_template_version(client, tokens)
    for bogus in ({"ng_polciy": "REJECT"}, {"bogus": 1},
                  {"ng_policy": "REJECT", "grade_polciy": {}}):
        r = client.patch(f"/api/v1/template-versions/{tv['id']}",
                         headers=qm, json={"rule_set": bogus})
        assert r.status_code == 422, (bogus, r.text)
    # Stored rule_set unchanged by the rejected patches.
    got = client.get(f"/api/v1/template-versions/{tv['id']}",
                     headers=qm).json()
    assert got["rule_set"] == tv["rule_set"]

    known = {"ng_policy": "REJECT",
             "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
             "barcode_policy": {"invalid_format": "BLOCK",
                                "duplicate": "WARN"},
             "required_photo_policy": "BLOCK",
             "auto_close_approved": False, "rules_configured": True}
    r = client.patch(f"/api/v1/template-versions/{tv['id']}",
                     headers=qm, json={"rule_set": known})
    assert r.status_code == 200, r.text
    assert r.json()["rule_set"] == known
    # Underscore-prefixed inert metadata (existing test fixtures) stays OK.
    r = client.patch(f"/api/v1/template-versions/{tv['id']}", headers=qm,
                     json={"rule_set": {**known, "_qa": "fixture marker"}})
    assert r.status_code == 200, r.text
