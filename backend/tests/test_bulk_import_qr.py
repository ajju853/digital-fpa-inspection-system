"""Phase 5: bulk Excel import (machines/parts/checkpoints) + QR labels.

Synthetic rows only, unique codes per test. Machines created active are
deactivated again so area-count tests sharing the session DB still see
the seeded 29/7/5; checkpoint imports land in a DRAFT template version
(published version untouched) with mandatory=NO for new checkpoints so
the 20-required publish gate is unaffected.
"""
import io
import re
import uuid

import pytest
from openpyxl import Workbook, load_workbook

from tests.conftest import auth

MACHINE_HEADERS = ["machine_code", "machine_name", "production_area",
                   "machine_type", "location", "description", "active_status"]
PART_HEADERS = ["part_number", "part_description", "revision",
                "product_category", "customer_reference", "active_status"]
CHECKPOINT_HEADERS = ["checkpoint_code", "checkpoint_name", "description",
                      "inspection_category", "sequence_number", "mandatory",
                      "photo_required", "active_status"]


def suffix(n=6):
    return uuid.uuid4().hex[:n].upper()


def make_xlsx(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def preview(client, tokens, entity, content, mode="create_only",
            who="admin", filename="import.xlsx"):
    return client.post(
        f"/api/v1/imports/{entity}/preview", headers=auth(tokens, who),
        files={"file": (filename, io.BytesIO(content),
                        "application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet")},
        data={"mode": mode})


def commit(client, tokens, entity, job_id, who="admin"):
    return client.post(f"/api/v1/imports/{entity}/commit",
                       headers=auth(tokens, who), json={"job_id": job_id})


def db_session():
    from app.database import SessionLocal
    return SessionLocal()


def deactivate_machine(client, tokens, code):
    listing = client.get("/api/v1/machines", headers=auth(tokens, "admin"),
                         params={"q": code, "page_size": 5}).json()
    for machine in listing["data"]:
        if machine["code"] == code and machine["is_active"]:
            client.patch(f"/api/v1/machines/{machine['id']}",
                         headers=auth(tokens, "admin"),
                         json={"is_active": False})


# ---------------- templates & permissions ----------------
@pytest.mark.parametrize("entity,headers", [
    ("machines", MACHINE_HEADERS), ("parts", PART_HEADERS),
    ("checkpoints", CHECKPOINT_HEADERS)])
def test_template_download(client, tokens, entity, headers):
    r = client.get(f"/api/v1/imports/templates/{entity}",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb.worksheets[0]
    assert [c.value for c in ws[1]] == headers
    assert str(ws[2][0].value).startswith("DEMO")  # example row marked DEMO
    assert "Instructions" in wb.sheetnames


def test_template_permissions_and_unknown_entity(client, tokens):
    assert client.get("/api/v1/imports/templates/machines",
                      headers=auth(tokens, "inspector01")).status_code == 403
    # QE manages parts/templates but not machines.
    assert client.get("/api/v1/imports/templates/parts",
                      headers=auth(tokens, "qe01")).status_code == 200
    assert client.get("/api/v1/imports/templates/machines",
                      headers=auth(tokens, "qe01")).status_code == 403
    assert client.get("/api/v1/imports/templates/widgets",
                      headers=auth(tokens, "admin")).status_code == 404
    assert client.get("/api/v1/imports/templates/machines").status_code == 401


def test_demo_example_row_rejected(client, tokens):
    template = client.get("/api/v1/imports/templates/machines",
                          headers=auth(tokens, "admin")).content
    r = preview(client, tokens, "machines", template)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"]["invalid"] == 1
    assert "DEMO" in body["rows"][0]["errors"][0]


# ---------------- machines ----------------
def test_machine_preview_counts_and_commit(client, tokens):
    s = suffix()
    code = f"BI-{s}-01"
    rows = [
        [code, "Bulk Import Machine", "Moulding", "Injection", "Bay 9",
         "synthetic", "ACTIVE"],                      # valid (area by name)
        [code, "Duplicate Row", "MOULDING", "", "", "", "ACTIVE"],  # dup
        [f"BI-{s}-02", "Bad Area", "NOPE-AREA", "", "", "", "ACTIVE"],
        ["MLD-01", "Existing", "MOULDING", "", "", "", "ACTIVE"],   # existing
        [f"BI-{s}-03", "", "MOULDING", "", "", "", "ACTIVE"],       # no name
    ]
    r = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, rows))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "PREVIEWED"
    assert body["counts"] == {"total": 5, "valid": 1, "invalid": 2,
                              "duplicate": 1, "existing": 1,
                              "will_create": 1, "will_update": 0,
                              "will_skip": 4}
    statuses = [row["status"] for row in body["rows"]]
    assert statuses == ["valid", "duplicate", "invalid", "existing", "invalid"]

    r = commit(client, tokens, "machines", body["job_id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "COMMITTED"
    assert r.json()["summary"]["created"] == 1
    assert r.json()["summary"]["skipped"] == 4

    # Machine + details + active QR were created; existing MLD-01 untouched.
    db = db_session()
    try:
        from app import models
        from app.bulk_import_models import MachineDetails
        machine = db.query(models.Machine).filter_by(code=code).one()
        assert machine.name == "Bulk Import Machine"
        details = db.query(MachineDetails).filter_by(
            machine_id=machine.id).one()
        assert (details.machine_type, details.location) == ("Injection", "Bay 9")
        assert db.query(models.MachineQrCode).filter_by(
            machine_id=machine.id, status="ACTIVE").count() == 1
        assert db.query(models.Machine).filter_by(code="MLD-01").one().name \
            != "Existing"
        # Audit entry written.
        assert db.query(models.AuditLog).filter_by(
            action="IMPORT_COMMITTED").count() >= 1
    finally:
        db.close()
        deactivate_machine(client, tokens, code)


def test_machine_create_or_update(client, tokens):
    s = suffix()
    code = f"BI-{s}-U1"
    create = make_xlsx(MACHINE_HEADERS, [[
        code, "Before", "ASSEMBLY_ONLINE", "TypeA", "LocA", "d1", "ACTIVE"]])
    job = preview(client, tokens, "machines", create).json()
    assert commit(client, tokens, "machines", job["job_id"]).status_code == 200

    update = make_xlsx(MACHINE_HEADERS, [[
        code, "After", "Firewall Inspection", "TypeB", "LocB", "d2",
        "INACTIVE"]])
    job = preview(client, tokens, "machines", update,
                  mode="create_or_update").json()
    assert job["counts"]["existing"] == 1
    assert job["counts"]["will_update"] == 1
    r = commit(client, tokens, "machines", job["job_id"])
    assert r.json()["summary"]["updated"] == 1

    db = db_session()
    try:
        from app import models
        from app.bulk_import_models import MachineDetails
        machine = db.query(models.Machine).filter_by(code=code).one()
        assert machine.name == "After" and machine.is_active is False
        assert machine.area.code == "FIREWALL"
        details = db.query(MachineDetails).filter_by(
            machine_id=machine.id).one()
        assert (details.machine_type, details.location) == ("TypeB", "LocB")
    finally:
        db.close()


def test_preview_idempotency_and_double_commit(client, tokens):
    s = suffix()
    content = make_xlsx(MACHINE_HEADERS, [[
        f"BI-{s}-I1", "Idempotent", "MOULDING", "", "", "", "INACTIVE"]])
    job = preview(client, tokens, "machines", content).json()
    assert commit(client, tokens, "machines", job["job_id"]).status_code == 200
    # Same file again -> 409 (already committed by this uploader).
    assert preview(client, tokens, "machines", content).status_code == 409
    # Committing the same job twice -> 409.
    assert commit(client, tokens, "machines", job["job_id"]).status_code == 409
    # Another user cannot commit someone else's job.
    other = make_xlsx(MACHINE_HEADERS, [[
        f"BI-{s}-I2", "Other", "MOULDING", "", "", "", "INACTIVE"]])
    job2 = preview(client, tokens, "machines", other).json()
    assert commit(client, tokens, "machines", job2["job_id"],
                  who="qm01").status_code == 403


# ---------------- file validation ----------------
def test_file_validation_errors(client, tokens):
    # Wrong extension.
    r = preview(client, tokens, "machines", b"whatever", filename="x.csv")
    assert r.status_code == 422
    # .xlsx name but not a zip container.
    r = preview(client, tokens, "machines", b"not a zip at all")
    assert r.status_code == 422
    # Missing columns.
    r = preview(client, tokens, "machines",
                make_xlsx(["machine_code"], [["X-1"]]))
    assert r.status_code == 422
    assert "machine_name" in r.text
    # Empty sheet (headers only).
    r = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, []))
    assert r.status_code == 422
    # Oversized (>5 MB) with valid magic bytes.
    big = b"PK\x03\x04" + b"\0" * (5 * 1024 * 1024)
    r = preview(client, tokens, "machines", big)
    assert r.status_code == 422
    # Unknown mode.
    ok = make_xlsx(MACHINE_HEADERS, [[
        f"BI-{suffix()}-M", "Mode", "MOULDING", "", "", "", "INACTIVE"]])
    r = preview(client, tokens, "machines", ok, mode="upsert_everything")
    assert r.status_code == 422


def test_formula_cells_rejected(client, tokens):
    wb = Workbook()
    ws = wb.active
    ws.append(MACHINE_HEADERS)
    ws.append([f"BI-{suffix()}-F", "=1+1", "MOULDING", "", "", "", "ACTIVE"])
    buf = io.BytesIO()
    wb.save(buf)
    r = preview(client, tokens, "machines", buf.getvalue())
    assert r.status_code == 200, r.text
    row = r.json()["rows"][0]
    assert row["status"] == "invalid"
    assert any("formula" in e for e in row["errors"])


# ---------------- parts ----------------
def test_part_import_and_update_never_overwrites_name(client, tokens):
    s = suffix()
    number = f"BP-{s}-001"
    content = make_xlsx(PART_HEADERS, [[
        number, "Original Part Name", "A", "Housing", "CUST-REF-1", "ACTIVE"]])
    job = preview(client, tokens, "parts", content, who="qe01").json()
    assert job["counts"]["valid"] == 1
    r = commit(client, tokens, "parts", job["job_id"], who="qe01")
    assert r.json()["summary"]["created"] == 1

    update = make_xlsx(PART_HEADERS, [[
        number, "Changed Description", "B", "Housing v2", "CUST-REF-2",
        "ACTIVE"]])
    job = preview(client, tokens, "parts", update,
                  mode="create_or_update", who="qe01").json()
    assert job["counts"]["existing"] == 1
    r = commit(client, tokens, "parts", job["job_id"], who="qe01")
    assert r.json()["summary"]["updated"] == 1

    db = db_session()
    try:
        from app import models
        from app.bulk_import_models import PartDetails
        part = db.query(models.Part).filter_by(part_number=number).one()
        assert part.name == "Original Part Name"  # never silently overwritten
        assert part.description == "Changed Description"
        current = [rev for rev in part.revisions if rev.is_current]
        assert [rev.revision_code for rev in current] == ["B"]
        details = db.query(PartDetails).filter_by(part_id=part.id).one()
        assert details.product_category == "Housing v2"
        assert details.customer_reference == "CUST-REF-2"
    finally:
        db.close()


def test_part_create_only_skips_existing(client, tokens):
    s = suffix()
    number = f"BP-{s}-CO"
    first = make_xlsx(PART_HEADERS, [[number, "First", "A", "", "", "ACTIVE"]])
    job = preview(client, tokens, "parts", first).json()
    commit(client, tokens, "parts", job["job_id"])
    second = make_xlsx(PART_HEADERS, [[number, "Second", "C", "", "", "ACTIVE"]])
    job = preview(client, tokens, "parts", second).json()  # create_only
    assert job["counts"]["existing"] == 1
    r = commit(client, tokens, "parts", job["job_id"])
    assert r.json()["summary"]["created"] == 0
    assert r.json()["summary"]["skipped"] == 1


# ---------------- checkpoints ----------------
def test_checkpoint_import_creates_in_draft(client, tokens):
    s = suffix(4)
    code = f"BC-{s}"
    seq = 3000 + (int(s, 16) % 500)
    content = make_xlsx(CHECKPOINT_HEADERS, [[
        code, "Bulk checkpoint", "Check the thing", "Visual", seq,
        "NO", "YES", "ACTIVE"]])
    job = preview(client, tokens, "checkpoints", content, who="qe01").json()
    assert job["counts"]["valid"] == 1, job
    r = commit(client, tokens, "checkpoints", job["job_id"], who="qe01")
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["created"] == 1
    assert r.json()["summary"]["template_status"] == "DRAFT"

    db = db_session()
    try:
        from app import models
        cp = db.query(models.Checkpoint).filter_by(code=code).one()
        cv = (db.query(models.CheckpointVersion)
              .join(models.InspectionTemplateVersion)
              .filter(models.CheckpointVersion.checkpoint_id == cp.id,
                      models.InspectionTemplateVersion.status == "DRAFT")
              .one())
        assert cv.label == "Bulk checkpoint"
        assert cv.sort_order == seq
        assert cv.is_required is False and cv.photo_required is True
        assert cv.config["inspection_category"] == "Visual"
        # Published version untouched: no version of this checkpoint there.
        published = (db.query(models.CheckpointVersion)
                     .join(models.InspectionTemplateVersion)
                     .filter(models.CheckpointVersion.checkpoint_id == cp.id,
                             models.InspectionTemplateVersion.status
                             == "PUBLISHED").count())
        assert published == 0
    finally:
        db.close()


def test_checkpoint_sequence_duplicates_rejected(client, tokens):
    s = suffix(4)
    seq = 4000 + (int(s, 16) % 500)
    rows = [
        [f"BD-{s}A", "One", "", "Visual", seq, "NO", "NO", "ACTIVE"],
        [f"BD-{s}B", "Two", "", "Visual", seq, "NO", "NO", "ACTIVE"],
        # Sequence 1 belongs to CP-01, which is not in this file.
        [f"BD-{s}C", "Three", "", "Visual", 1, "NO", "NO", "ACTIVE"],
    ]
    job = preview(client, tokens, "checkpoints",
                  make_xlsx(CHECKPOINT_HEADERS, rows)).json()
    statuses = [row["status"] for row in job["rows"]]
    assert statuses[0] == "valid"
    assert statuses[1] == "invalid" and statuses[2] == "invalid"
    assert any("duplicate sequence" in e for e in job["rows"][1]["errors"])
    assert any("already used by checkpoint CP-01" in e
               for e in job["rows"][2]["errors"])


def test_checkpoint_sequence_swap_within_file(client, tokens):
    # Swap CP-19/CP-20 sequences in the draft, then swap back.
    def swap(seq19, seq20):
        rows = [
            ["CP-19", "Checkpoint CP-19 [QE TO CONFIGURE]", "", "", seq19,
             "YES", "NO", "ACTIVE"],
            ["CP-20", "Checkpoint CP-20 [QE TO CONFIGURE]", "", "", seq20,
             "YES", "NO", "ACTIVE"],
        ]
        job = preview(client, tokens, "checkpoints",
                      make_xlsx(CHECKPOINT_HEADERS, rows),
                      mode="create_or_update").json()
        assert job["counts"]["existing"] == 2, job
        r = commit(client, tokens, "checkpoints", job["job_id"])
        assert r.status_code == 200, r.text
        assert r.json()["summary"]["updated"] == 2
    swap(20, 19)
    swap(19, 20)


def test_checkpoint_used_in_inspection_cannot_deactivate(client, tokens):
    # CP-01 is used once an inspection exists; ensure one via DB fixture
    # mirroring tests/test_quality_intelligence.make_inspection.
    db = db_session()
    try:
        from app import models
        cp = db.query(models.Checkpoint).filter_by(code="CP-01").one()
        used = db.query(models.InspectionCheckpoint).filter_by(
            checkpoint_id=cp.id).first()
        if used is None:
            part = models.Part(part_number=f"BI-USED-{suffix()}",
                               name="synthetic")
            db.add(part)
            db.flush()
            revision = models.PartRevision(part_id=part.id, revision_code="A",
                                           is_current=True)
            db.add(revision)
            db.flush()
            machine = db.query(models.Machine).filter_by(code="MLD-01").one()
            tv = (db.query(models.InspectionTemplateVersion)
                  .filter_by(status="PUBLISHED").first())
            inspector = db.query(models.User).filter_by(
                username="inspector01").one()
            insp = models.Inspection(
                machine_id=machine.id, area_id=machine.area_id,
                part_revision_id=revision.id, template_version_id=tv.id,
                inspector_id=inspector.id, status="DRAFT",
                inspection_number=f"BI-{uuid.uuid4().hex[:10]}")
            db.add(insp)
            db.flush()
            db.add(models.InspectionCheckpoint(
                inspection_id=insp.id, checkpoint_id=cp.id, verdict="UNSET",
                snapshot={"label": "CP-01"}))
            db.commit()
    finally:
        db.close()

    rows = [["CP-01", "Checkpoint CP-01 [QE TO CONFIGURE]", "", "", 1,
             "YES", "NO", "INACTIVE"]]
    job = preview(client, tokens, "checkpoints",
                  make_xlsx(CHECKPOINT_HEADERS, rows),
                  mode="create_or_update").json()
    assert job["rows"][0]["status"] == "invalid"
    assert any("cannot be deactivated" in e for e in job["rows"][0]["errors"])
    r = commit(client, tokens, "checkpoints", job["job_id"])
    assert r.json()["summary"]["updated"] == 0


# ---------------- history & error report ----------------
def test_import_history_and_error_report(client, tokens):
    s = suffix()
    rows = [
        [f"BI-{s}-E1", "Good", "MOULDING", "", "", "", "INACTIVE"],
        [f"BI-{s}-E2", "Bad", "WRONG-AREA", "", "", "", "ACTIVE"],
    ]
    job = preview(client, tokens, "machines",
                  make_xlsx(MACHINE_HEADERS, rows)).json()
    commit(client, tokens, "machines", job["job_id"])

    history = client.get("/api/v1/imports/history",
                         headers=auth(tokens, "admin"),
                         params={"entity": "machines"})
    assert history.status_code == 200
    assert any(j["id"] == job["job_id"] and j["status"] == "COMMITTED"
               for j in history.json()["data"])
    # Inspector has no manage permission at all.
    assert client.get("/api/v1/imports/history",
                      headers=auth(tokens, "inspector01")).status_code == 403
    # QE cannot see machine import history.
    assert client.get("/api/v1/imports/history",
                      headers=auth(tokens, "qe01"),
                      params={"entity": "machines"}).status_code == 403

    r = client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb.active
    values = [[c.value for c in row] for row in ws.iter_rows()]
    assert values[0][:2] == ["row_number", "status"]
    error_rows = values[1:]
    assert len(error_rows) == 1
    assert error_rows[0][1] == "invalid"
    assert "unknown area" in error_rows[0][-1]
    # Error report is uploader-only.
    assert client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                      headers=auth(tokens, "qm01")).status_code == 403


# ---------------- QR labels ----------------
def label_count(pdf_bytes):
    return pdf_bytes.count(b"Scan to Open FPA Inspection")


def page_count(pdf_bytes):
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf_bytes))


def qr_machines(client, tokens, who="admin"):
    r = client.get("/api/v1/qr-labels/machines", headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_qr_machines_list(client, tokens):
    data = qr_machines(client, tokens)
    codes = {m["code"] for m in data}
    assert {"MLD-01", "ASM-01", "FWL-01"} <= codes
    assert all(m["is_active"] for m in data)
    from app.security import parse_qr_payload
    for machine in data:
        assert machine["area"] and machine["area_name"]
        assert machine["qr_status"] in ("ACTIVE", "REVOKED", "REPLACED", "NONE")
        if machine["has_active_qr"]:
            assert parse_qr_payload(machine["qr_payload"]) is not None
    assert client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, "qe01")).status_code == 403


def test_qr_pdf_all_active_machines(client, tokens):
    data = qr_machines(client, tokens)
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert int(r.headers["x-label-count"]) == len(data)
    assert label_count(r.content) == len(data)
    assert page_count(r.content) == -(-len(data) // 8)  # 2x4 per A4 page
    # Every seeded machine code + payload printed, payloads parse.
    for machine in data:
        if machine["code"] in ("MLD-01", "ASM-07", "FWL-05"):
            assert machine["code"].encode() in r.content
    assert r.content.count(b"FPA1:") == len(data)


def test_qr_pdf_selected_and_unknown(client, tokens):
    data = qr_machines(client, tokens)
    picked = [m["id"] for m in data if m["code"] in ("MLD-01", "MLD-02")]
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": picked + picked[:1]})  # deduped
    assert r.status_code == 200, r.text
    assert label_count(r.content) == 2
    assert page_count(r.content) == 1
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [str(uuid.uuid4())]})
    assert r.status_code == 422


def test_qr_pdf_regenerate_replaces_token(client, tokens):
    data = qr_machines(client, tokens)
    target = next(m for m in data if m["code"] == "MLD-03")
    old_payload = target["qr_payload"]
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [target["id"]], "regenerate": True})
    assert r.status_code == 200, r.text
    assert old_payload.encode() not in r.content
    refreshed = next(m for m in qr_machines(client, tokens)
                     if m["code"] == "MLD-03")
    assert refreshed["qr_payload"] != old_payload
    assert refreshed["qr_payload"].encode() in r.content
    db = db_session()
    try:
        from app import models
        from app.security import parse_qr_payload
        old = db.query(models.MachineQrCode).filter_by(
            payload_token=parse_qr_payload(old_payload)).one()
        assert old.status == "REPLACED"
    finally:
        db.close()


def test_qr_pdf_creates_missing_active_qr(client, tokens):
    data = qr_machines(client, tokens)
    target = next(m for m in data if m["code"] == "MLD-04")
    db = db_session()
    try:
        from app import models
        db.query(models.MachineQrCode).filter_by(
            machine_id=uuid.UUID(target["id"]), status="ACTIVE").update(
            {"status": "REVOKED"})
        db.commit()
    finally:
        db.close()
    listed = next(m for m in qr_machines(client, tokens)
                  if m["code"] == "MLD-04")
    assert listed["has_active_qr"] is False
    assert listed["qr_status"] == "REVOKED"
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [target["id"]]})
    assert r.status_code == 200, r.text
    listed = next(m for m in qr_machines(client, tokens)
                  if m["code"] == "MLD-04")
    assert listed["has_active_qr"] is True
    assert listed["qr_payload"].encode() in r.content


def test_qr_single_label_and_history(client, tokens):
    data = qr_machines(client, tokens)
    target = next(m for m in data if m["code"] == "FWL-01")
    r = client.get(f"/api/v1/qr-labels/machines/{target['id']}/label.pdf",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert label_count(r.content) == 1
    assert b"FWL-01" in r.content
    assert client.get(f"/api/v1/qr-labels/machines/{uuid.uuid4()}/label.pdf",
                      headers=auth(tokens, "admin")).status_code == 404

    history = client.get("/api/v1/qr-labels/history",
                         headers=auth(tokens, "admin"))
    assert history.status_code == 200
    rows = history.json()["data"]
    assert rows and rows[0]["count"] == 1
    assert rows[0]["generated_by_username"] == "admin"
    assert target["id"] in rows[0]["machine_ids"]
    assert client.get("/api/v1/qr-labels/history",
                      headers=auth(tokens, "inspector01")).status_code == 403


def test_qr_pdf_inactive_machine_handling(client, tokens):
    s = suffix()
    code = f"BI-{s}-IN"
    content = make_xlsx(MACHINE_HEADERS, [[
        code, "Inactive Machine", "MOULDING", "", "", "", "INACTIVE"]])
    job = preview(client, tokens, "machines", content).json()
    commit(client, tokens, "machines", job["job_id"])
    db = db_session()
    try:
        from app import models
        machine_id = str(db.query(models.Machine).filter_by(code=code).one().id)
    finally:
        db.close()
    # Not in the active list, rejected without include_inactive...
    assert code not in {m["code"] for m in qr_machines(client, tokens)}
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [machine_id]})
    assert r.status_code == 422
    # ...printed when explicitly included, and via single-label endpoint.
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [machine_id],
                          "include_inactive": True})
    assert r.status_code == 200, r.text
    assert code.encode() in r.content
    r = client.get(f"/api/v1/qr-labels/machines/{machine_id}/label.pdf",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200
