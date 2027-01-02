"""E2E area 6/10: bulk import (machines/parts/checkpoints) + QR labels.

Complements tests/test_bulk_import_qr.py with: template round-trips,
preview-writes-nothing, row-error matrix, cross-user idempotency,
mid-commit rollback (fault injection after real apply), audit contents,
blank-optional-field semantics on update, and the full 41 seeded
machines on A4 QR-label PDF (6 pages x 8), selected/individual/
regenerate. Synthetic unique codes; machines created INACTIVE unless
the test is about defaults (then deactivated again in DB).
"""
import io
import re
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from tests.conftest import auth
from tests.test_bulk_import_qr import (
    _pdf_text,
    CHECKPOINT_HEADERS, MACHINE_HEADERS, PART_HEADERS, commit, db_session,
    make_xlsx, preview, suffix,
)

SEEDED_CODES = ([f"MLD-{i:02d}" for i in range(1, 30)]
                + [f"ASM-{i:02d}" for i in range(1, 8)]
                + [f"FWL-{i:02d}" for i in range(1, 6)])


def _audit_rows(action, entity_id=None):
    from app import models
    db = db_session()
    try:
        q = db.query(models.AuditLog).filter_by(action=action)
        if entity_id is not None:
            q = q.filter_by(entity_id=uuid.UUID(str(entity_id)))
        return [(r.entity_type, r.after) for r in q.all()]
    finally:
        db.close()


# ---------------- templates round-trip ----------------
def test_template_roundtrip_all_entities(client, tokens):
    """Download each template, replace only the DEMO row (Instructions
    sheet kept), preview+commit: exactly one record created per entity."""
    s = suffix()
    edits = {
        "machines": [f"E6-{s}-M", "Roundtrip Machine", "MOULDING",
                     "Injection", "Bay 6", "rt", "INACTIVE"],
        "parts": [f"E6-{s}-P", "Roundtrip Part", "A", "Cat", "Ref",
                  "INACTIVE"],
        "checkpoints": [f"E6-{s[:4]}", "Roundtrip checkpoint", "desc",
                        "Visual", 6100 + int(s[:2], 16) % 100,
                        "NO", "NO", "ACTIVE"],
    }
    for entity, row in edits.items():
        r = client.get(f"/api/v1/imports/templates/{entity}",
                       headers=auth(tokens, "admin"))
        assert r.status_code == 200, r.text
        assert f"fpa-{entity}-import-template.xlsx" in \
            r.headers["content-disposition"]
        wb = load_workbook(io.BytesIO(r.content))
        ws = wb.worksheets[0]
        for idx, value in enumerate(row, start=1):
            ws.cell(row=2, column=idx, value=value)
        instructions = "\n".join(
            str(c.value) for c in wb["Instructions"]["A"] if c.value)
        assert entity in instructions
        if entity == "machines":
            assert "MOULDING" in instructions  # valid areas listed
        buf = io.BytesIO()
        wb.save(buf)
        job = preview(client, tokens, entity, buf.getvalue()).json()
        assert job["counts"]["valid"] == 1, (entity, job)
        r = commit(client, tokens, entity, job["job_id"])
        assert r.status_code == 200, r.text
        assert r.json()["summary"]["created"] == 1, (entity, r.json())


# ---------------- preview writes nothing; audit ----------------
def test_preview_writes_no_master_data_and_audit(client, tokens):
    s = suffix()
    code, number, cp_code = f"E6-{s}-PV", f"E6-{s}-PP", f"E6P-{s[:4]}"
    jobs = {}
    for entity, headers, row in (
            ("machines", MACHINE_HEADERS,
             [code, "Preview Only", "MOULDING", "", "", "", "INACTIVE"]),
            ("parts", PART_HEADERS,
             [number, "Preview Part", "A", "", "", "INACTIVE"]),
            ("checkpoints", CHECKPOINT_HEADERS,
             [cp_code, "Preview CP", "", "Visual",
              6200 + int(s[:2], 16) % 100, "NO", "NO", "ACTIVE"])):
        r = preview(client, tokens, entity, make_xlsx(headers, [row]))
        assert r.status_code == 200, r.text
        jobs[entity] = r.json()
        assert jobs[entity]["counts"]["valid"] == 1

    from app import models
    db = db_session()
    try:
        assert db.query(models.Machine).filter_by(code=code).count() == 0
        assert db.query(models.Part).filter_by(
            part_number=number).count() == 0
        assert db.query(models.Checkpoint).filter_by(
            code=cp_code).count() == 0
    finally:
        db.close()
    for entity, job in jobs.items():
        previewed = _audit_rows("IMPORT_PREVIEWED", job["job_id"])
        assert len(previewed) == 1
        assert previewed[0][0] == "import_job"
        assert previewed[0][1]["entity"] == entity
        assert previewed[0][1]["counts"]["valid"] == 1
        assert _audit_rows("IMPORT_COMMITTED", job["job_id"]) == []

    r = commit(client, tokens, "machines", jobs["machines"]["job_id"])
    assert r.status_code == 200, r.text
    committed = _audit_rows("IMPORT_COMMITTED", jobs["machines"]["job_id"])
    assert len(committed) == 1
    assert committed[0][1]["entity"] == "machines"
    assert committed[0][1]["summary"]["created"] == 1
    assert committed[0][1]["summary"]["total"] == 1


# ---------------- row-error matrix ----------------
def test_row_error_matrix_machines_parts_checkpoints(client, tokens):
    s = suffix()
    rows = [
        [f"E6-{s}-OK", "Good", "MOULDING", "", "", "", "INACTIVE"],
        [f"e6-{s}-ok", "Case duplicate", "MOULDING", "", "", "", "ACTIVE"],
        [f"E6-{s}-B1", "Bad bool", "MOULDING", "", "", "", "MAYBE"],
        [f"E6-{s}-B2", "x" * 129, "MOULDING", "", "", "", "ACTIVE"],
        [f"E6 {s} B3", "Bad code", "MOULDING", "", "", "", "ACTIVE"],
        [f"E6-{s}-B4", "=SUM(A1)", "MOULDING", "", "", "", "ACTIVE"],
        [f"E6-{s}-B5", "No area", "", "", "", "", "ACTIVE"],
        ["", "No code", "MOULDING", "", "", "", "ACTIVE"],
    ]
    # Force the =SUM cell to literal text (not a formula cell) so the
    # formula-injection value guard is what rejects it.
    wb = Workbook()
    ws = wb.active
    ws.append(MACHINE_HEADERS)
    for row in rows:
        ws.append(row)
    ws.cell(row=7, column=2).data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    job = preview(client, tokens, "machines", buf.getvalue()).json()
    statuses = [r["status"] for r in job["rows"]]
    assert statuses[0] == "valid" and statuses[1] == "duplicate", statuses
    assert all(st == "invalid" for st in statuses[2:]), statuses
    errors = ["; ".join(r["errors"]) for r in job["rows"]]
    assert "duplicate in file" in errors[1]
    assert "active_status: invalid value" in errors[2]
    assert "machine_name: exceeds 128" in errors[3]
    assert "invalid characters" in errors[4]
    assert "must not start with '='" in errors[5]
    assert "production_area: required" in errors[6]
    assert "machine_code: required" in errors[7]
    c = job["counts"]
    assert c["total"] == 8
    assert c["valid"] + c["invalid"] + c["duplicate"] + c["existing"] == 8
    assert job["errors"] and all("row_number" in e for e in job["errors"])

    rows = [
        [f"E6-{s}-PA", "Part A", "A", "", "", "INACTIVE"],
        [f"e6-{s}-pa", "Part dup case", "A", "", "", "ACTIVE"],
        [f"E6-{s}-PB", "", "A", "", "", "ACTIVE"],
    ]
    job = preview(client, tokens, "parts",
                  make_xlsx(PART_HEADERS, rows)).json()
    assert [r["status"] for r in job["rows"]] == \
        ["valid", "duplicate", "invalid"], job["rows"]

    base = 6300 + int(s[:2], 16) % 50
    rows = [
        [f"E6C-{s[:4]}A", "Good CP", "", "Visual", base, "NO", "NO",
         "ACTIVE"],
        [f"e6c-{s[:4]}a", "Dup CP", "", "Visual", base + 1, "NO", "NO",
         "ACTIVE"],
        [f"E6C-{s[:4]}B", "Seq zero", "", "Visual", 0, "NO", "NO",
         "ACTIVE"],
        [f"E6C-{s[:4]}C", "Seq huge", "", "Visual", 10000, "NO", "NO",
         "ACTIVE"],
        [f"E6C-{s[:4]}D", "Seq float", "", "Visual", "1.5", "NO", "NO",
         "ACTIVE"],
        [f"E6C-{s[:4]}E", "Seq text", "", "Visual", "abc", "NO", "NO",
         "ACTIVE"],
        [f"E6C-{s[:4]}F", "Bad mandatory", "", "Visual", base + 2,
         "PERHAPS", "NO", "ACTIVE"],
    ]
    job = preview(client, tokens, "checkpoints",
                  make_xlsx(CHECKPOINT_HEADERS, rows)).json()
    statuses = [r["status"] for r in job["rows"]]
    assert statuses[0] == "valid" and statuses[1] == "duplicate", statuses
    assert all(st == "invalid" for st in statuses[2:]), statuses
    errors = ["; ".join(r["errors"]) for r in job["rows"]]
    assert "between 1 and 9999" in errors[2]
    assert "between 1 and 9999" in errors[3]
    assert "not an integer" in errors[4]
    assert "not an integer" in errors[5]
    assert "mandatory: invalid value" in errors[6]


def test_reordered_extra_columns_blank_rows_and_dup_header(client, tokens):
    s = suffix()
    headers = list(reversed(MACHINE_HEADERS)) + ["notes"]
    row1 = ["INACTIVE", "d", "Loc", "Type", "MOULDING", "Reordered",
            f"E6-{s}-R1", "ignored"]
    row2 = ["INACTIVE", "d", "Loc", "Type", "FIREWALL", "Reordered 2",
            f"E6-{s}-R2", "ignored"]
    content = make_xlsx(headers, [row1, [None] * len(headers), row2])
    job = preview(client, tokens, "machines", content).json()
    assert job["counts"]["valid"] == 2, job
    assert [r["row_number"] for r in job["rows"]] == [2, 4]  # blank skipped
    r = commit(client, tokens, "machines", job["job_id"])
    assert r.json()["summary"]["created"] == 2

    dup = make_xlsx(MACHINE_HEADERS + ["machine_code"],
                    [[f"E6-{s}-R3", "x", "MOULDING", "", "", "",
                      "INACTIVE", "y"]])
    assert preview(client, tokens, "machines", dup).status_code == 422
    # Header names are case-insensitive.
    mixed = [h.title() for h in MACHINE_HEADERS]
    job = preview(client, tokens, "machines", make_xlsx(mixed, [[
        f"E6-{s}-R4", "Mixed case headers", "MOULDING", "", "", "",
        "INACTIVE"]])).json()
    assert job["counts"]["valid"] == 1, job


def test_max_rows_rejected(client, tokens):
    s = suffix()
    rows = [[f"E6-{s}-{i:05d}", "Bulk", "MOULDING", "", "", "",
             "INACTIVE"] for i in range(5001)]
    r = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, rows))
    assert r.status_code == 422, r.text[:300]
    assert "5000" in r.text


# ---------------- permissions / mismatch / idempotency ----------------
def test_commit_mismatch_unknown_and_preview_permissions(client, tokens):
    s = suffix()
    content = make_xlsx(MACHINE_HEADERS, [[
        f"E6-{s}-PM", "Perm", "MOULDING", "", "", "", "INACTIVE"]])
    job = preview(client, tokens, "machines", content).json()
    # Right job, wrong entity in the URL.
    assert commit(client, tokens, "parts", job["job_id"]).status_code == 422
    # Unknown job id.
    assert commit(client, tokens, "machines",
                  str(uuid.uuid4())).status_code == 404
    # Inspector/QE cannot preview any entity (bulk No/No/View/Yes).
    for entity, headers in (("machines", MACHINE_HEADERS),
                            ("parts", PART_HEADERS),
                            ("checkpoints", CHECKPOINT_HEADERS)):
        r = preview(client, tokens, entity,
                    make_xlsx(headers, [["X-1"] * len(headers)]),
                    who="inspector01")
        assert r.status_code == 403, entity
    assert preview(client, tokens, "machines", content,
                   who="qe01").status_code == 403
    # Unknown entity preview -> 404, unauthenticated -> 401.
    assert preview(client, tokens, "widgets", content).status_code == 404
    assert client.post("/api/v1/imports/machines/preview").status_code == 401


def test_idempotency_cross_user_and_mode(client, tokens):
    s = suffix()
    code = f"E6-{s}-ID"
    content = make_xlsx(MACHINE_HEADERS, [[
        code, "Idempotent", "MOULDING", "", "", "", "INACTIVE"]])
    job = preview(client, tokens, "machines", content).json()
    assert commit(client, tokens, "machines",
                  job["job_id"]).status_code == 200
    # Same uploader, same file, different mode: still 409.
    assert preview(client, tokens, "machines", content,
                   mode="create_or_update").status_code == 409
    # Another uploader (bulk is Admin-only, so a second Administrator)
    # may preview the same file, but create_only commit creates
    # nothing (row is existing) -- no duplicate machine. QM is
    # bulk View-only and cannot preview at all.
    assert preview(client, tokens, "machines", content,
                   who="qm01").status_code == 403
    from tests.conftest import login
    client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": "admin2", "full_name": "Second Administrator",
        "password": "TempPass@123", "roles": ["ADMINISTRATOR"]})
    tokens["admin2"] = login(client, "admin2", "TempPass@123")
    job2 = preview(client, tokens, "machines", content, who="admin2")
    assert job2.status_code == 200, job2.text
    assert job2.json()["counts"]["existing"] == 1
    r = commit(client, tokens, "machines", job2.json()["job_id"], who="admin2")
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["created"] == 0
    assert r.json()["summary"]["skipped"] == 1
    from app import models
    db = db_session()
    try:
        assert db.query(models.Machine).filter_by(code=code).count() == 1
    finally:
        db.close()


# ---------------- rollback ----------------
def test_commit_rollback_on_mid_apply_failure(client, tokens):
    """Failure AFTER the real apply ran (rows flushed) must roll back
    everything: no machine/QR/details, job FAILED, retry 409, no
    IMPORT_COMMITTED audit; re-upload then commits cleanly."""
    from app import bulk_import as bulk_module
    from app import models
    from app.bulk_import_models import ImportJob, MachineDetails

    s = suffix()
    code = f"E6-{s}-RB"
    content = make_xlsx(MACHINE_HEADERS, [[
        code, "Rollback", "MOULDING", "Type", "Loc", "d", "INACTIVE"]])
    job = preview(client, tokens, "machines", content).json()

    real_apply = bulk_module._apply_machines

    def apply_then_fail(db, rows, mode, user, summary):
        real_apply(db, rows, mode, user, summary)
        raise RuntimeError("injected mid-commit failure")

    with patch.object(bulk_module, "_apply_machines", apply_then_fail):
        r = commit(client, tokens, "machines", job["job_id"])
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "IMPORT_FAILED"
    assert "injected" not in r.text  # raw exception not leaked

    db = db_session()
    try:
        assert db.query(models.Machine).filter_by(code=code).count() == 0
        assert db.query(ImportJob).filter_by(
            id=uuid.UUID(job["job_id"])).one().status == "FAILED"
    finally:
        db.close()
    assert _audit_rows("IMPORT_COMMITTED", job["job_id"]) == []
    # FAILED job cannot be committed again.
    assert commit(client, tokens, "machines",
                  job["job_id"]).status_code == 409
    # Same file re-uploaded (never committed) previews + commits fine.
    job2 = preview(client, tokens, "machines", content).json()
    r = commit(client, tokens, "machines", job2["job_id"])
    assert r.status_code == 200 and r.json()["summary"]["created"] == 1
    db = db_session()
    try:
        machine = db.query(models.Machine).filter_by(code=code).one()
        assert db.query(models.MachineQrCode).filter_by(
            machine_id=machine.id, status="ACTIVE").count() == 1
        assert db.query(MachineDetails).filter_by(
            machine_id=machine.id).count() == 1
    finally:
        db.close()


def test_checkpoint_commit_rollback_restores_sequences(client, tokens):
    """Checkpoint apply offsets sequences (+100000) before rewriting;
    a mid-apply failure must restore original draft sort_orders."""
    from app import bulk_import as bulk_module
    from app import models

    def draft_orders():
        db = db_session()
        try:
            return {code: order for order, code in db.query(
                models.CheckpointVersion.sort_order, models.Checkpoint.code)
                .join(models.Checkpoint,
                      models.Checkpoint.id
                      == models.CheckpointVersion.checkpoint_id)
                .join(models.InspectionTemplateVersion,
                      models.InspectionTemplateVersion.id
                      == models.CheckpointVersion.template_version_id)
                .filter(models.InspectionTemplateVersion.status
                        == "DRAFT").all()}
        finally:
            db.close()

    before = draft_orders()
    s = suffix(4)
    code = f"E6R-{s}"
    content = make_xlsx(CHECKPOINT_HEADERS, [
        ["CP-19", "Checkpoint CP-19 [QE TO CONFIGURE]", "", "", 20,
         "YES", "NO", "ACTIVE"],
        ["CP-20", "Checkpoint CP-20 [QE TO CONFIGURE]", "", "", 19,
         "YES", "NO", "ACTIVE"],
        [code, "Rollback CP", "", "Visual", 6400 + int(s[:2], 16) % 50,
         "NO", "NO", "ACTIVE"],
    ])
    job = preview(client, tokens, "checkpoints", content,
                  mode="create_or_update").json()
    assert job["counts"]["existing"] == 2 and job["counts"]["valid"] == 1, job

    real_apply = bulk_module._apply_checkpoints

    def apply_then_fail(db, rows, mode, user, summary):
        real_apply(db, rows, mode, user, summary)
        raise RuntimeError("injected")

    with patch.object(bulk_module, "_apply_checkpoints", apply_then_fail):
        r = commit(client, tokens, "checkpoints", job["job_id"])
    assert r.status_code == 500, r.text
    assert draft_orders() == before
    db = db_session()
    try:
        assert db.query(models.Checkpoint).filter_by(code=code).count() == 0
    finally:
        db.close()


# ---------------- blank optional fields ----------------
def test_blank_booleans_default_on_create_preserve_on_update(client, tokens):
    """Blank active_status/mandatory/photo_required: defaults apply on
    create, but on create_or_update a blank must KEEP the stored value
    (like blank description/details already do) -- never silently
    reactivate a machine/part or flip checkpoint gates."""
    from app import models

    s = suffix()
    # Machine: created INACTIVE with details; update blanks keep state.
    code = f"E6-{s}-BL"
    job = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, [[
        code, "Before", "MOULDING", "TypeA", "LocA", "keep me",
        "INACTIVE"]])).json()
    assert commit(client, tokens, "machines",
                  job["job_id"]).status_code == 200
    job = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, [[
        code, "After", "MOULDING", "", "", "", ""]]),
        mode="create_or_update").json()
    assert job["counts"]["existing"] == 1, job
    assert commit(client, tokens, "machines",
                  job["job_id"]).status_code == 200
    db = db_session()
    try:
        machine = db.query(models.Machine).filter_by(code=code).one()
        assert machine.name == "After"
        assert machine.is_active is False, "blank active_status reactivated"
        assert machine.description == "keep me"
    finally:
        db.close()

    # Part: same for active_status.
    number = f"E6-{s}-BP"
    job = preview(client, tokens, "parts", make_xlsx(PART_HEADERS, [[
        number, "Blank Part", "A", "", "", "INACTIVE"]])).json()
    assert commit(client, tokens, "parts", job["job_id"]).status_code == 200
    job = preview(client, tokens, "parts", make_xlsx(PART_HEADERS, [[
        number, "Blank Part v2", "A", "", "", ""]]),
        mode="create_or_update").json()
    assert commit(client, tokens, "parts", job["job_id"]).status_code == 200
    db = db_session()
    try:
        part = db.query(models.Part).filter_by(part_number=number).one()
        assert part.is_active is False, "blank active_status reactivated part"
    finally:
        db.close()

    # Checkpoint: mandatory NO / photo YES preserved across blank update.
    cp_code = f"E6B-{s[:4]}"
    seq = 6500 + int(s[:2], 16) % 50
    job = preview(client, tokens, "checkpoints",
                  make_xlsx(CHECKPOINT_HEADERS, [[
                      cp_code, "Blank CP", "", "Visual", seq,
                      "NO", "YES", "ACTIVE"]])).json()
    assert commit(client, tokens, "checkpoints",
                  job["job_id"]).status_code == 200
    job = preview(client, tokens, "checkpoints",
                  make_xlsx(CHECKPOINT_HEADERS, [[
                      cp_code, "Blank CP v2", "", "Visual", seq,
                      "", "", ""]]),
                  mode="create_or_update").json()
    assert commit(client, tokens, "checkpoints",
                  job["job_id"]).status_code == 200
    db = db_session()
    try:
        cv = (db.query(models.CheckpointVersion)
              .join(models.Checkpoint)
              .join(models.InspectionTemplateVersion)
              .filter(models.Checkpoint.code == cp_code,
                      models.InspectionTemplateVersion.status == "DRAFT")
              .one())
        assert cv.label == "Blank CP v2"
        assert cv.is_required is False, "blank mandatory flipped to required"
        assert cv.photo_required is True, "blank photo_required flipped off"
        assert cv.is_enabled is True
    finally:
        db.close()

    # Create defaults still apply: blank active -> active machine,
    # blank mandatory/photo -> required, no photo.
    code2 = f"E6-{s}-BD"
    job = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, [[
        code2, "Default Active", "MOULDING", "", "", "", ""]])).json()
    assert commit(client, tokens, "machines",
                  job["job_id"]).status_code == 200
    cp2 = f"E6D-{s[:4]}"
    job = preview(client, tokens, "checkpoints",
                  make_xlsx(CHECKPOINT_HEADERS, [[
                      cp2, "Default CP", "", "Visual", seq + 1,
                      "", "", ""]])).json()
    assert commit(client, tokens, "checkpoints",
                  job["job_id"]).status_code == 200
    db = db_session()
    try:
        machine = db.query(models.Machine).filter_by(code=code2).one()
        assert machine.is_active is True
        machine.is_active = False  # keep seeded area counts pristine
        cv = (db.query(models.CheckpointVersion)
              .join(models.Checkpoint)
              .join(models.InspectionTemplateVersion)
              .filter(models.Checkpoint.code == cp2,
                      models.InspectionTemplateVersion.status == "DRAFT")
              .one())
        assert cv.is_required is True and cv.photo_required is False
        db.commit()
    finally:
        db.close()


# ---------------- error report completeness ----------------
def test_error_report_covers_all_nonvalid_rows(client, tokens):
    s = suffix()
    code = f"E6-{s}-ER"
    rows = [
        [code, "Good", "MOULDING", "", "", "", "INACTIVE"],
        ["MLD-01", "Existing", "MOULDING", "", "", "", "ACTIVE"],
        [code, "Duplicate", "MOULDING", "", "", "", "ACTIVE"],
        [f"E6-{s}-EX", "Bad", "NOPE", "", "", "", "ACTIVE"],
    ]
    job = preview(client, tokens, "machines",
                  make_xlsx(MACHINE_HEADERS, rows)).json()
    assert commit(client, tokens, "machines",
                  job["job_id"]).status_code == 200
    r = client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content)).active
    values = [[c.value for c in row] for row in ws.iter_rows()]
    assert sorted(v[1] for v in values[1:]) == \
        ["duplicate", "existing", "invalid"]
    assert code not in [v[2] for v in values[1:] if v[1] != "duplicate"]

    # All-valid job: header-only error report.
    job = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, [[
        f"E6-{s}-EV", "Clean", "MOULDING", "", "", "", "INACTIVE"]])).json()
    commit(client, tokens, "machines", job["job_id"])
    r = client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                   headers=auth(tokens, "admin"))
    ws = load_workbook(io.BytesIO(r.content)).active
    assert ws.max_row == 1


# ---------------- QR labels: 41 machines, A4 ----------------
def test_qr_41_seeded_machines_a4_pdf(client, tokens):
    from app import models
    from app.security import parse_qr_payload

    assert len(SEEDED_CODES) == 41
    db = db_session()
    try:
        ids = {m.code: str(m.id) for m in db.query(models.Machine).filter(
            models.Machine.code.in_(SEEDED_CODES)).all()}
    finally:
        db.close()
    assert sorted(ids) == sorted(SEEDED_CODES)

    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [ids[c] for c in SEEDED_CODES],
                          "include_inactive": True})
    assert r.status_code == 200, r.text
    assert r.headers["x-label-count"] == "41"
    assert "fpa-qr-labels.pdf" in r.headers["content-disposition"]
    pdf = r.content
    assert pdf.startswith(b"%PDF")
    assert _pdf_text(pdf).count(b"Scan to Open FPA Inspection") == 41
    pages = len(re.findall(rb"/Type\s*/Page[^s]", pdf))
    assert pages == 6, pages  # ceil(41 / 8) at 2x4 per A4 page
    boxes = re.findall(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]",
                       pdf)
    assert boxes, "no MediaBox found"
    for width, height in boxes:
        assert abs(float(width) - 595.28) < 1.0   # A4 width pt
        assert abs(float(height) - 841.89) < 1.0  # A4 height pt
    for code in SEEDED_CODES:
        assert _pdf_text(pdf).count(code.encode()) == 1, code
    payloads = re.findall(rb"FPA1:[0-9a-f-]{36}:[0-9A-Za-z]+", _pdf_text(pdf))
    assert len(payloads) == 41
    assert len(set(payloads)) == 41
    db = db_session()
    try:
        resolved = set()
        for payload in payloads:
            token = parse_qr_payload(payload.decode())
            assert token is not None, payload
            qr = db.query(models.MachineQrCode).filter_by(
                payload_token=token, status="ACTIVE").one()
            resolved.add(str(qr.machine_id))
        assert resolved == set(ids.values())
    finally:
        db.close()
    # History + audit record the 41-label generation.
    history = client.get("/api/v1/qr-labels/history",
                         headers=auth(tokens, "admin")).json()
    assert history["data"][0]["count"] == 41
    assert history["data"][0]["regenerated"] is False
    assert set(history["data"][0]["machine_ids"]) == set(ids.values())
    audits = [after for _t, after in _audit_rows("QR_LABELS_GENERATED")
              if after and after.get("count") == 41]
    assert audits and set(audits[-1]["machine_codes"]) == set(SEEDED_CODES)


def test_qr_selected_order_individual_regenerate_deleted(client, tokens):
    from app import models
    from app.security import parse_qr_payload

    listing = client.get("/api/v1/qr-labels/machines",
                         headers=auth(tokens, "admin")).json()["data"]
    by_code = {m["code"]: m for m in listing}
    # Selected order is preserved in the PDF.
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [by_code["FWL-02"]["id"],
                                          by_code["MLD-01"]["id"]]})
    assert r.status_code == 200, r.text
    assert r.headers["x-label-count"] == "2"
    assert _pdf_text(r.content).index(b"FWL-02") < _pdf_text(r.content).index(b"MLD-01")

    # Individual label with regenerate=true replaces the token.
    target = by_code["ASM-03"]
    old_payload = target["qr_payload"]
    r = client.get(f"/api/v1/qr-labels/machines/{target['id']}/label.pdf",
                   headers=auth(tokens, "admin"),
                   params={"regenerate": True})
    assert r.status_code == 200, r.text
    assert r.headers["x-label-count"] == "1"
    assert "qr-label-ASM-03.pdf" in r.headers["content-disposition"]
    assert old_payload.encode() not in _pdf_text(r.content)
    assert _pdf_text(r.content).count(b"FPA1:") == 1
    db = db_session()
    try:
        old = db.query(models.MachineQrCode).filter_by(
            payload_token=parse_qr_payload(old_payload)).one()
        assert old.status == "REPLACED"
        assert db.query(models.MachineQrCode).filter_by(
            machine_id=uuid.UUID(target["id"]),
            status="ACTIVE").count() == 1
    finally:
        db.close()
    history = client.get("/api/v1/qr-labels/history",
                         headers=auth(tokens, "admin")).json()
    assert history["data"][0]["count"] == 1
    assert history["data"][0]["regenerated"] is True

    # No body at all == all active machines (same as {}). The listing
    # also carries inactive machines (is_active flag), generate-all
    # covers active only.
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert int(r.headers["x-label-count"]) == len(
        [m for m in listing if m["is_active"]])

    # Soft-deleted machine: single 404, selected 422, never listed.
    s = suffix()
    code = f"E6-{s}-DEL"
    job = preview(client, tokens, "machines", make_xlsx(MACHINE_HEADERS, [[
        code, "To Delete", "MOULDING", "", "", "", "INACTIVE"]])).json()
    commit(client, tokens, "machines", job["job_id"])
    db = db_session()
    try:
        machine = db.query(models.Machine).filter_by(code=code).one()
        machine.deleted_at = datetime.now(timezone.utc)
        machine_id = str(machine.id)
        db.commit()
    finally:
        db.close()
    assert client.get(f"/api/v1/qr-labels/machines/{machine_id}/label.pdf",
                      headers=auth(tokens, "admin")).status_code == 404
    r = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                    json={"machine_ids": [machine_id],
                          "include_inactive": True})
    assert r.status_code == 422, r.text
    codes = {m["code"] for m in client.get(
        "/api/v1/qr-labels/machines",
        headers=auth(tokens, "admin")).json()["data"]}
    assert code not in codes
