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

def _pdf_text(pdf: bytes) -> bytes:
    """Raw PDF bytes + decoded content streams (bulk labels are
    pageCompression=1: ASCII85+Flate; single labels uncompressed)."""
    import base64 as _b64
    import re as _re
    import zlib as _zlib
    out = [pdf]
    for m in _re.finditer(rb"stream\r?\n(.*?)endstream", pdf, _re.S):
        raw = m.group(1).strip()
        if not raw:
            continue
        try:
            out.append(_zlib.decompress(_b64.a85decode(raw, adobe=True)))
        except Exception:
            pass
    return b"\n".join(out)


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
    # Matrix Bulk No/No/View/Yes: QE has no bulk access at all; QM
    # views (template download + history) but cannot import.
    assert client.get("/api/v1/imports/templates/parts",
                      headers=auth(tokens, "qe01")).status_code == 403
    assert client.get("/api/v1/imports/templates/machines",
                      headers=auth(tokens, "qe01")).status_code == 403
    assert client.get("/api/v1/imports/templates/machines",
                      headers=auth(tokens, "qm01")).status_code == 200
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
    # Another user cannot commit someone else's job (owner-scoped 404,
    # no existence leak — see routers_bulk._get_own_job).
    other = make_xlsx(MACHINE_HEADERS, [[
        f"BI-{s}-I2", "Other", "MOULDING", "", "", "", "INACTIVE"]])
    job2 = preview(client, tokens, "machines", other).json()
    assert commit(client, tokens, "machines", job2["job_id"],
                  who="qm01").status_code == 404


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
    job = preview(client, tokens, "parts", content, who="admin").json()
    assert job["counts"]["valid"] == 1
    r = commit(client, tokens, "parts", job["job_id"], who="admin")
    assert r.json()["summary"]["created"] == 1

    update = make_xlsx(PART_HEADERS, [[
        number, "Changed Description", "B", "Housing v2", "CUST-REF-2",
        "ACTIVE"]])
    job = preview(client, tokens, "parts", update,
                  mode="create_or_update", who="admin").json()
    assert job["counts"]["existing"] == 1
    r = commit(client, tokens, "parts", job["job_id"], who="admin")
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
    job = preview(client, tokens, "checkpoints", content, who="admin").json()
    assert job["counts"]["valid"] == 1, job
    r = commit(client, tokens, "checkpoints", job["job_id"], who="admin")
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
    # QE has no bulk access (matrix Bulk No for QE).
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
    # Error report is uploader-only (owner-scoped 404, no existence leak).
    assert client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                      headers=auth(tokens, "qm01")).status_code == 404


# ---------------- QR labels ----------------
def label_count(pdf_bytes):
    return _pdf_text(pdf_bytes).count(b"Scan to Open FPA Inspection")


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
    # Inactive machines are listed with is_active=False (web "Include
    # inactive" toggle filters from this list); deleted are excluded.
    assert all(isinstance(m["is_active"], bool) for m in data)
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
    # Generate-all covers active machines only, even though the list
    # endpoint also returns inactive rows for the web toggle.
    data = [m for m in qr_machines(client, tokens) if m["is_active"]]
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
            assert machine["code"].encode() in _pdf_text(r.content)
    assert _pdf_text(r.content).count(b"FPA1:") == len(data)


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
    assert old_payload.encode() not in _pdf_text(r.content)
    refreshed = next(m for m in qr_machines(client, tokens)
                     if m["code"] == "MLD-03")
    assert refreshed["qr_payload"] != old_payload
    assert refreshed["qr_payload"].encode() in _pdf_text(r.content)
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
    assert listed["qr_payload"].encode() in _pdf_text(r.content)


def test_qr_single_label_and_history(client, tokens):
    data = qr_machines(client, tokens)
    target = next(m for m in data if m["code"] == "FWL-01")
    r = client.get(f"/api/v1/qr-labels/machines/{target['id']}/label.pdf",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert label_count(r.content) == 1
    assert b"FWL-01" in _pdf_text(r.content)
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
    # Listed with is_active=False (web "Include inactive" toggle filters
    # from this list), rejected without include_inactive...
    row = next(m for m in qr_machines(client, tokens) if m["code"] == code)
    assert row["is_active"] is False
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [machine_id]})
    assert r.status_code == 422
    # ...printed when explicitly included, and via single-label endpoint.
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [machine_id],
                          "include_inactive": True})
    assert r.status_code == 200, r.text
    assert code.encode() in _pdf_text(r.content)
    r = client.get(f"/api/v1/qr-labels/machines/{machine_id}/label.pdf",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200


# ---------------- concurrency / idempotency (409, not 500) ----------------
def _delete_machines_by_prefix(prefix):
    db = db_session()
    try:
        from app import models
        from app.bulk_import_models import MachineDetails
        ids = [mid for (mid,) in db.query(models.Machine.id).filter(
            models.Machine.code.like(f"{prefix}%")).all()]
        if ids:
            db.query(models.MachineQrCode).filter(
                models.MachineQrCode.machine_id.in_(ids)).delete(
                synchronize_session=False)
            db.query(MachineDetails).filter(
                MachineDetails.machine_id.in_(ids)).delete(
                synchronize_session=False)
            db.query(models.Machine).filter(
                models.Machine.id.in_(ids)).delete(
                synchronize_session=False)
            db.commit()
    finally:
        db.close()


def test_concurrent_duplicate_commit_one_wins_other_409(client, tokens):
    """Same file previewed twice, both jobs committed concurrently:
    exactly one 200 (created N), the loser a clean 409 -- never a 500
    IMPORT_FAILED -- and the rows are created exactly once."""
    import threading

    from fastapi.testclient import TestClient

    from app.main import app

    s = suffix()
    prefix = f"BI-{s}-C"
    rows = [[f"{prefix}{i:02d}", f"Concurrent {i}", "MOULDING", "Injection",
             "Bay 1", "synthetic", "INACTIVE"] for i in range(20)]
    content = make_xlsx(MACHINE_HEADERS, rows)
    job1 = preview(client, tokens, "machines", content).json()
    job2 = preview(client, tokens, "machines", content).json()
    assert job1["job_id"] != job2["job_id"]

    results = {}
    barrier = threading.Barrier(2)

    def worker(idx, http_client, job_id):
        barrier.wait(timeout=30)
        r = http_client.post(
            "/api/v1/imports/machines/commit",
            headers=auth(tokens, "admin"), json={"job_id": job_id})
        results[idx] = r

    try:
        with TestClient(app) as c1, TestClient(app) as c2:
            threads = [threading.Thread(target=worker,
                                         args=(0, c1, job1["job_id"])),
                       threading.Thread(target=worker,
                                         args=(1, c2, job2["job_id"]))]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=120)
        assert sorted(r.status_code for r in results.values()) == [200, 409], \
            [r.text for r in results.values()]
        winner = next(r for r in results.values() if r.status_code == 200)
        loser = next(r for r in results.values() if r.status_code == 409)
        assert winner.json()["summary"]["created"] == 20
        # Sequential-serialised loser: CONFLICT; true race loser (unique
        # constraint fired): IMPORT_DUPLICATE. Both are clean 409s.
        assert loser.json()["error"]["code"] in ("IMPORT_DUPLICATE",
                                                  "CONFLICT")
        assert "UNIQUE constraint" not in loser.text
        assert "IMPORT_FAILED" not in loser.text

        db = db_session()
        try:
            from app import models
            from app.bulk_import_models import ImportJob
            assert db.query(models.Machine).filter(
                models.Machine.code.like(f"{prefix}%")).count() == 20
            assert db.query(ImportJob).filter_by(
                file_sha256=job1["file_sha256"],
                status="COMMITTED").count() == 1
        finally:
            db.close()
    finally:
        _delete_machines_by_prefix(prefix)


def test_duplicate_commit_integrity_error_maps_to_409(client, tokens):
    """Deterministic race-loser simulation: fault-inject the loser's
    duplicate check to see nothing (exactly what it sees while the
    winner is still in flight), so the loser proceeds and hits the
    partial unique index on committed jobs at commit time. It must
    get 409 IMPORT_DUPLICATE with no raw SQL leaked, stay PREVIEWED
    (same as the sequential duplicate path), and create nothing.
    The partial unique index itself is also verified directly."""
    from unittest.mock import patch

    from sqlalchemy.exc import IntegrityError

    from app import bulk_import as bulk_module

    s = suffix()
    prefix = f"BI-{s}-D"
    rows = [[f"{prefix}{i}", f"Dup {i}", "MOULDING", "", "", "",
             "INACTIVE"] for i in range(3)]
    content = make_xlsx(MACHINE_HEADERS, rows)
    job_a = preview(client, tokens, "machines", content).json()
    job_b = preview(client, tokens, "machines", content).json()
    try:
        assert commit(client, tokens, "machines",
                      job_a["job_id"]).status_code == 200

        real_check = bulk_module._committed_duplicate_id
        calls = {"n": 0}

        def race_window_check(db, job_id, sha, entity, uploaded_by):
            calls["n"] += 1
            if calls["n"] == 1:
                return None  # winner not yet visible: the race window
            return real_check(db, job_id, sha, entity, uploaded_by)

        with patch.object(bulk_module, "_committed_duplicate_id",
                          race_window_check):
            r = commit(client, tokens, "machines", job_b["job_id"])
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "IMPORT_DUPLICATE"
        assert "UNIQUE constraint" not in r.text
        assert "uq_import_jobs" not in r.text

        db = db_session()
        try:
            from app import models
            from app.bulk_import_models import ImportJob
            assert db.query(models.Machine).filter(
                models.Machine.code.like(f"{prefix}%")).count() == 3
            loser = db.query(ImportJob).filter_by(
                id=uuid.UUID(job_b["job_id"])).one()
            assert loser.status == "PREVIEWED"
            # Prove the partial unique index itself rejects a second
            # COMMITTED job for the same (uploader, entity, file).
            loser.status = "COMMITTED"
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
        finally:
            db.close()
    finally:
        _delete_machines_by_prefix(prefix)


# ---------------- large import correctness ----------------
def test_large_machine_import_1000_rows(client, tokens):
    """1,000-row preview+commit: every row created exactly once, with
    details + active QR, across all three areas. (Timing is measured
    by backend/perf/bulk_import_perf.py, not asserted here.)"""
    s = suffix()
    prefix = f"BI-{s}-L"
    areas = ["MOULDING", "ASSEMBLY_ONLINE", "FIREWALL"]
    rows = [[f"{prefix}{i:04d}", f"Large Machine {i}", areas[i % 3],
             "Injection", f"Bay {i % 20}", "synthetic large row",
             "INACTIVE"] for i in range(1000)]
    try:
        r = preview(client, tokens, "machines",
                    make_xlsx(MACHINE_HEADERS, rows))
        assert r.status_code == 200, r.text[:500]
        body = r.json()
        assert body["counts"]["total"] == 1000
        assert body["counts"]["valid"] == 1000
        assert body["counts"]["will_create"] == 1000

        r = commit(client, tokens, "machines", body["job_id"])
        assert r.status_code == 200, r.text[:500]
        summary = r.json()["summary"]
        assert summary["created"] == 1000
        assert summary["skipped"] == 0
        assert r.json()["status"] == "COMMITTED"

        db = db_session()
        try:
            from app import models
            from app.bulk_import_models import MachineDetails
            machines = db.query(models.Machine).filter(
                models.Machine.code.like(f"{prefix}%")).all()
            assert len(machines) == 1000
            assert len({m.code for m in machines}) == 1000
            ids = [m.id for m in machines]
            assert db.query(models.MachineQrCode).filter(
                models.MachineQrCode.machine_id.in_(ids),
                models.MachineQrCode.status == "ACTIVE").count() == 1000
            assert db.query(MachineDetails).filter(
                MachineDetails.machine_id.in_(ids)).count() == 1000
            by_code = {m.code: m for m in machines}
            assert by_code[f"{prefix}0000"].name == "Large Machine 0"
            assert by_code[f"{prefix}0000"].area.code == "MOULDING"
            assert by_code[f"{prefix}0999"].name == "Large Machine 999"
            assert by_code[f"{prefix}0999"].area.code == "MOULDING"
            assert all(m.is_active is False for m in machines)
        finally:
            db.close()
    finally:
        _delete_machines_by_prefix(prefix)


# ---------------- E2E gap regressions (agent 7/10) ----------------
def test_qr_pdf_empty_selection_rejected_not_all(client, tokens):
    """Explicit machine_ids=[] is an empty selection, not 'all machines'
    (omitting the field is). With regenerate=true the old behaviour
    replaced every machine's QR, invalidating all printed labels."""
    before = {m["code"]: m["qr_payload"] for m in qr_machines(client, tokens)}
    history_before = client.get(
        "/api/v1/qr-labels/history", headers=auth(tokens, "admin"),
        params={"limit": 200}).json()["total"]
    for body in ({"machine_ids": []},
                 {"machine_ids": [], "regenerate": True},
                 {"machine_ids": [], "include_inactive": True}):
        r = client.post("/api/v1/qr-labels/pdf",
                        headers=auth(tokens, "admin"), json=body)
        assert r.status_code == 422, (body, r.status_code, r.text[:200])
    after = {m["code"]: m["qr_payload"] for m in qr_machines(client, tokens)}
    assert after == before  # no QR was regenerated
    history_after = client.get(
        "/api/v1/qr-labels/history", headers=auth(tokens, "admin"),
        params={"limit": 200}).json()["total"]
    assert history_after == history_before


def test_qr_regenerate_replaces_all_active_qrs(client, tokens):
    """Duplicate ACTIVE QR rows (reachable via concurrent regeneration)
    must all be REPLACED on regenerate, leaving exactly one ACTIVE;
    a plain print heals duplicates by superseding all but the newest."""
    from app import models
    from app.security import parse_qr_payload, qr_payload

    data = qr_machines(client, tokens)
    for code, regenerate in (("MLD-06", True), ("MLD-07", False)):
        target = next(m for m in data if m["code"] == code)
        db = db_session()
        try:
            extra = models.MachineQrCode(
                machine_id=uuid.UUID(target["id"]),
                payload_token=uuid.uuid4(), status="ACTIVE")
            db.add(extra)
            db.commit()
            extra_payload = qr_payload(extra.payload_token)
            assert db.query(models.MachineQrCode).filter_by(
                machine_id=uuid.UUID(target["id"]),
                status="ACTIVE").count() == 2
        finally:
            db.close()
        r = client.post("/api/v1/qr-labels/pdf",
                        headers=auth(tokens, "admin"),
                        json={"machine_ids": [target["id"]],
                              "regenerate": regenerate})
        assert r.status_code == 200, r.text
        db = db_session()
        try:
            actives = db.query(models.MachineQrCode).filter_by(
                machine_id=uuid.UUID(target["id"]),
                status="ACTIVE").all()
            assert len(actives) == 1
            statuses = {
                str(qr.payload_token): qr.status
                for qr in db.query(models.MachineQrCode).filter_by(
                    machine_id=uuid.UUID(target["id"])).all()}
            if regenerate:
                # Both pre-existing payloads replaced; printed one is new.
                assert statuses[str(parse_qr_payload(
                    target["qr_payload"]))] == "REPLACED"
                assert statuses[str(parse_qr_payload(
                    extra_payload))] == "REPLACED"
                assert qr_payload(actives[0].payload_token).encode() \
                    in _pdf_text(r.content)
            else:
                # Newest (the extra) is kept and printed; original replaced.
                assert str(actives[0].payload_token) == str(
                    parse_qr_payload(extra_payload))
                assert extra_payload.encode() in _pdf_text(r.content)
                assert statuses[str(parse_qr_payload(
                    target["qr_payload"]))] == "REPLACED"
        finally:
            db.close()


def test_error_report_escapes_literal_formula_text(client, tokens):
    """Literal text starting with =/+/@/- (stored as a string cell, not a
    formula) is rejected at preview and escaped with a leading ' in the
    error report; no exported cell is a formula."""
    s = suffix()
    wb = Workbook()
    ws = wb.active
    ws.append(MACHINE_HEADERS)
    rows = [
        [f"EI-{s}-1", "=HYPERLINK(\"http://example.invalid\")", "MOULDING",
         "", "", "", "ACTIVE"],
        [f"EI-{s}-2", "+2+2", "MOULDING", "", "", "", "ACTIVE"],
        [f"EI-{s}-3", "@SUM(1+1)", "MOULDING", "", "", "", "ACTIVE"],
        [f"EI-{s}-4", "-2+3", "NOPE-AREA", "", "", "", "ACTIVE"],
    ]
    for row in rows:
        ws.append(row)
    for row_idx in range(2, 6):  # force literal string, not formula cells
        ws.cell(row=row_idx, column=2).data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    job = preview(client, tokens, "machines", buf.getvalue()).json()
    assert job["counts"]["invalid"] == 4, job["counts"]
    r = commit(client, tokens, "machines", job["job_id"])
    assert r.json()["summary"]["created"] == 0
    r = client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content)).active
    cells = [c for row in ws.iter_rows() for c in row]
    assert all(c.data_type != "f" for c in cells)
    values = [str(c.value) for c in cells if c.value is not None]
    for prefix in ("'=", "'+", "'@", "'-"):
        assert any(v.startswith(prefix) for v in values), (prefix, values)


def test_history_total_is_full_count_not_page_size(client, tokens):
    """limit truncates data, never total: total is the full matching
    count (same contract as every other list endpoint). Regression:
    both history endpoints returned total == len(data)."""
    s = suffix()
    for i in range(2):
        content = make_xlsx(MACHINE_HEADERS, [[
            f"BI-{s}-T{i}", "Total Probe", "MOULDING", "", "", "",
            "INACTIVE"]])
        job = preview(client, tokens, "machines", content).json()
        assert commit(client, tokens, "machines",
                      job["job_id"]).status_code == 200
    page = client.get("/api/v1/imports/history",
                      headers=auth(tokens, "admin"),
                      params={"entity": "machines", "limit": 1}).json()
    assert len(page["data"]) == 1
    assert page["total"] >= 2
    full = client.get("/api/v1/imports/history",
                      headers=auth(tokens, "admin"),
                      params={"entity": "machines", "limit": 200}).json()
    assert page["total"] == full["total"] == len(full["data"])

    data = qr_machines(client, tokens)
    for machine in data[:2]:
        r = client.get(
            f"/api/v1/qr-labels/machines/{machine['id']}/label.pdf",
            headers=auth(tokens, "admin"))
        assert r.status_code == 200, r.text
    page = client.get("/api/v1/qr-labels/history",
                      headers=auth(tokens, "admin"),
                      params={"limit": 1}).json()
    assert len(page["data"]) == 1
    assert page["total"] >= 2
    full = client.get("/api/v1/qr-labels/history",
                      headers=auth(tokens, "admin"),
                      params={"limit": 200}).json()
    assert page["total"] == full["total"] == len(full["data"])
