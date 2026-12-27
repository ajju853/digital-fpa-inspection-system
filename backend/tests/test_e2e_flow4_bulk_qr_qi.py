"""E2E flow 4: bulk import -> QR labels -> Quality Intelligence chain.

One integrated synthetic-DEMO journey across the seams the area suites
test in isolation:
  1. preview (writes nothing) + commit for machines/parts/checkpoints,
     error report + history;
  2. mid-commit rollback for parts (machines/checkpoints rollback is in
     test_e2e_bulk_qr_labels.py);
  3. QR label PDF for all 41 seeded machines with the QR *graphic*
     decoded (format-info -> unmask -> zigzag -> byte-mode payload),
     not just payload text extracted, each resolving to its machine;
  4. the imported machine/part/checkpoint then drive repeat-defect
     detection, the full alert lifecycle, machine-health scoring and
     shift-handover generate/ack/PDF, with counts cross-checked.

Synthetic DEMO data in the isolated per-module test DB only. The one
ACTIVE imported machine is deactivated again at the end of its test so
the seeded 41-machine counts stay pristine for other tests.
"""
import base64
import io
import re
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

from tests.conftest import auth
from tests.test_bulk_import_qr import (
    CHECKPOINT_HEADERS, MACHINE_HEADERS, PART_HEADERS, commit,
    deactivate_machine, db_session, make_xlsx, preview, suffix,
)
from tests.test_quality_intelligence import alerts_for, run_detection

QI = "/api/v1/intelligence"
SEEDED_CODES = ([f"MLD-{i:02d}" for i in range(1, 30)]
                + [f"ASM-{i:02d}" for i in range(1, 8)]
                + [f"FWL-{i:02d}" for i in range(1, 6)])


# ---------------- QR graphic decoder (version 3, EC level L) ----------------
# The label payload is 46 chars -> QR version 3 (29x29 modules), byte
# mode, single block. Rects are sampled back into the module grid and
# decoded properly, so a label whose graphic encodes a different (or
# no) payload than its printed text fails here.
_MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


def _decode_qr_grid(grid):
    n = len(grid)
    assert n == 29, n
    # Format information (first copy), MSB first; unmask 0x5412.
    pos = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
           (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    fmt = 0
    for r, c in pos:
        fmt = (fmt << 1) | int(grid[r][c])
    data5 = (fmt ^ 0x5412) >> 10
    assert data5 >> 3 == 1, "expected EC level L format bits"
    mask = data5 & 7
    # Function modules: finders/separators/format, timing, alignment.
    func = [[False] * n for _ in range(n)]
    for r in range(9):
        for c in range(9):
            func[r][c] = True
    for r in range(9):
        for c in range(n - 8, n):
            func[r][c] = True
    for r in range(n - 8, n):
        for c in range(9):
            func[r][c] = True
    for i in range(n):
        func[6][i] = func[i][6] = True
    for r in range(20, 25):  # version-3 alignment pattern centre (22,22)
        for c in range(20, 25):
            func[r][c] = True
    bits, upward, col = [], True, n - 1
    while col > 0:
        if col == 6:
            col -= 1
        for r in (range(n - 1, -1, -1) if upward else range(n)):
            for c in (col, col - 1):
                if not func[r][c]:
                    value = grid[r][c]
                    if _MASKS[mask](r, c):
                        value = not value
                    bits.append(int(value))
        upward, col = not upward, col - 2
    assert len(bits) == 567, len(bits)  # 70 codewords + 7 remainder bits
    assert int("".join(map(str, bits[:4])), 2) == 0b0100  # byte mode
    length = int("".join(map(str, bits[4:12])), 2)
    return bytes(
        int("".join(map(str, bits[12 + i * 8:20 + i * 8])), 2)
        for i in range(length)).decode()


def decode_label_pdf_qrs(pdf):
    """Decode every QR graphic in a bulk A4 label PDF, in label order.

    Each QR drawing starts with its 118x118 clip rect; the filled
    module-run rects after it (local 0..118 coords, 4-module quiet
    zone) are sampled at module centres."""
    payloads = []
    for part in pdf.decode("latin1").split("0 0 118 118 re")[1:]:
        rects = [tuple(float(x) for x in m.groups()) for m in re.finditer(
            r"n ([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re f\*", part)]
        assert rects, "label without QR graphic rects"
        size, border, n = 118.0, 4, 29
        module = size / (n + 2 * border)
        grid = []
        for r in range(n):
            cy = size - (border + r + 0.5) * module
            row = []
            for c in range(n):
                cx = (border + c + 0.5) * module
                row.append(any(x <= cx < x + w and y <= cy < y + h
                               for x, y, w, h in rects))
            grid.append(row)
        payloads.append(_decode_qr_grid(grid))
    return payloads


def _pdf_text(pdf):
    """Extractable text from (possibly Flate-compressed) PDF streams."""
    chunks = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        # ReportLab invariant PDFs: ASCII85 + Flate; label PDFs: raw.
        for decode in (lambda b: zlib.decompress(
                base64.a85decode(b.strip(), adobe=True)),
                       zlib.decompress):
            try:
                chunks.append(decode(stream))
                break
            except Exception:
                continue
        else:
            chunks.append(stream)
    return b"\n".join(chunks)


# ---------------- 1+4: import -> QI -> health -> handover ----------------
def test_flow4_import_qi_health_handover_chain(client, tokens):
    from app import models
    from app.security import parse_qr_payload

    s = suffix()
    machine_code = f"F4-{s}-M"
    part_number = f"F4-{s}-P"
    cp_code = f"F4{s[:4]}"
    seq = 6700 + int(s[:2], 16) % 50

    # -- Preview all three entities: valid + duplicate/invalid rows,
    #    and nothing is written to master data yet.
    previews = {}
    for entity, headers, rows in (
            ("machines", MACHINE_HEADERS, [
                [machine_code, "DEMO Flow4 Machine", "MOULDING",
                 "Injection", "Bay F4", "synthetic DEMO", "ACTIVE"],
                [machine_code, "Duplicate", "MOULDING", "", "", "",
                 "ACTIVE"],
                [f"F4-{s}-BAD", "Bad area", "NOPE", "", "", "",
                 "ACTIVE"]]),
            ("parts", PART_HEADERS, [
                [part_number, "DEMO Flow4 Part", "A", "Cat", "Ref",
                 "ACTIVE"],
                [part_number, "Duplicate", "A", "", "", "ACTIVE"]]),
            ("checkpoints", CHECKPOINT_HEADERS, [
                [cp_code, "DEMO Flow4 checkpoint", "synthetic", "Visual",
                 seq, "NO", "NO", "ACTIVE"],
                [f"F4{s[:4]}X", "Bad mandatory", "", "Visual", seq + 1,
                 "PERHAPS", "NO", "ACTIVE"]])):
        r = preview(client, tokens, entity, make_xlsx(headers, rows))
        assert r.status_code == 200, (entity, r.text)
        previews[entity] = r.json()
        assert previews[entity]["status"] == "PREVIEWED"
        assert previews[entity]["counts"]["valid"] == 1, previews[entity]
    assert previews["machines"]["counts"] == {
        "total": 3, "valid": 1, "invalid": 1, "duplicate": 1,
        "existing": 0, "will_create": 1, "will_update": 0, "will_skip": 2}

    db = db_session()
    try:
        assert db.query(models.Machine).filter_by(
            code=machine_code).count() == 0
        assert db.query(models.Part).filter_by(
            part_number=part_number).count() == 0
        assert db.query(models.Checkpoint).filter_by(
            code=cp_code).count() == 0
    finally:
        db.close()

    # -- Commit all three; exactly one record each.
    for entity in ("machines", "parts", "checkpoints"):
        r = commit(client, tokens, entity, previews[entity]["job_id"])
        assert r.status_code == 200, (entity, r.text)
        assert r.json()["status"] == "COMMITTED"
        assert r.json()["summary"]["created"] == 1, r.json()
        # Double-commit of the same job is a clean 409.
        assert commit(client, tokens, entity,
                      previews[entity]["job_id"]).status_code == 409

    # Error report lists the non-valid machine rows; history shows jobs.
    r = client.get(
        f"/api/v1/imports/{previews['machines']['job_id']}/errors.xlsx",
        headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content)).active
    assert sorted(row[1].value for row in list(ws.iter_rows())[1:]) == \
        ["duplicate", "invalid"]
    history = client.get("/api/v1/imports/history?limit=200",
                         headers=auth(tokens, "admin")).json()
    assert {previews[e]["job_id"] for e in previews} <= \
        {j["id"] for j in history["data"]}

    try:
        # -- Imported machine is QR-listed with a resolvable payload and
        #    its label graphic decodes back to that same payload.
        listing = client.get("/api/v1/qr-labels/machines",
                             headers=auth(tokens, "admin")).json()
        mine = next(m for m in listing["data"] if m["code"] == machine_code)
        assert mine["has_active_qr"] and mine["qr_payload"]
        r = client.post("/api/v1/qr-labels/pdf",
                        headers=auth(tokens, "admin"),
                        json={"machine_ids": [mine["id"]]})
        assert r.status_code == 200 and r.headers["x-label-count"] == "1"
        assert decode_label_pdf_qrs(r.content) == [mine["qr_payload"]]
        db = db_session()
        try:
            qr = db.query(models.MachineQrCode).filter_by(
                payload_token=parse_qr_payload(mine["qr_payload"]),
                status="ACTIVE").one()
            assert str(qr.machine_id) == mine["id"]
        finally:
            db.close()

        # -- Seed 5 NG inspections on the imported machine/part/checkpoint
        #    inside a just-completed custom shift (2h ago -> 1h ago IST),
        #    so the detection window, health period and handover period
        #    all contain them at any wall-clock time. (Handovers are
        #    completed-shift snapshots; in-progress instances reject.)
        ist = ZoneInfo("Asia/Kolkata")
        now = datetime.now(timezone.utc)
        now_ist = now.astimezone(ist)
        shift_start_ist = now_ist - timedelta(hours=2)
        shift_end_ist = now_ist - timedelta(hours=1)
        shift_date = shift_start_ist.date()
        areas = client.get("/api/v1/production-areas",
                           headers=auth(tokens, "qm01")).json()
        moulding = next(a for a in areas if a["code"] == "MOULDING")
        r = client.post(f"{QI}/shifts", headers=auth(tokens, "qm01"), json={
            "area_id": moulding["id"], "name": f"F4 Shift {s}",
            "start_time": shift_start_ist.strftime("%H:%M"),
            "end_time": shift_end_ist.strftime("%H:%M"),
            "timezone": "Asia/Kolkata"})
        assert r.status_code == 201, r.text
        shift = r.json()
        step = timedelta(minutes=10)
        db = db_session()
        try:
            machine = db.query(models.Machine).filter_by(
                code=machine_code).one()
            part = db.query(models.Part).filter_by(
                part_number=part_number).one()
            revision = db.query(models.PartRevision).filter_by(
                part_id=part.id).first()
            assert revision is not None
            checkpoint = db.query(models.Checkpoint).filter_by(
                code=cp_code).one()
            template = db.query(models.InspectionTemplateVersion).filter_by(
                status="PUBLISHED").first()
            inspector = db.query(models.User).filter_by(
                username="inspector01").one()
            for i in range(5):
                insp = models.Inspection(
                    machine_id=machine.id, area_id=machine.area_id,
                    part_revision_id=revision.id,
                    template_version_id=template.id,
                    inspector_id=inspector.id, status="UNDER_REVIEW",
                    submitted_at=now - timedelta(minutes=70) - step * i,
                    inspection_number=f"F4-{s}-{i}")
                db.add(insp)
                db.flush()
                db.add(models.InspectionCheckpoint(
                    inspection_id=insp.id, checkpoint_id=checkpoint.id,
                    verdict="NG", result_value="NG",
                    remark="synthetic DEMO NG (flow 4)",
                    snapshot={"is_enabled": True, "label": cp_code}))
            db.commit()
        finally:
            db.close()

        # -- Repeat-defect detection: one MACHINE alert, 5x NG, MEDIUM
        #    (DEMO thresholds MEDIUM>=4, HIGH>=6); rerun dedupes.
        run_detection(client, tokens)
        rows = alerts_for(client, tokens, machine_code, cp_code,
                          scope="MACHINE")
        assert len(rows) == 1, rows
        alert = rows[0]
        assert alert["status"] == "OPEN" and alert["severity"] == "MEDIUM"
        assert alert["repeat_count"] == 5
        run_detection(client, tokens)
        assert len(alerts_for(client, tokens, machine_code, cp_code,
                              scope="MACHINE")) == 1

        # -- Machine health: 5/5 NG, 0 rejected, 1 open MEDIUM alert.
        #    rejection 100*.4 + repeat 0*.3 + NG-severity 72*.2
        #    + alerts 90*.1 = 63.4 -> NEEDS_ATTENTION.
        r = client.get(f"{QI}/machine-health/{mine['id']}?period_type=WEEKLY",
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text
        health = r.json()
        assert health["score"] == 63.4, health
        assert health["category"] == "NEEDS_ATTENTION"
        assert health["data_sufficiency"] == "SUFFICIENT"
        ranking = client.get(f"{QI}/machine-health?period_type=WEEKLY",
                             headers=auth(tokens, "qe01")).json()
        assert machine_code in {row["machine_code"]
                                for row in ranking["ranking"]}

        # -- Shift handover for the completed shift instance carries the
        #    alert, NG checkpoint, attention machine and pending reviews.
        r = client.post(f"{QI}/handovers/generate",
                        headers=auth(tokens, "qe01"),
                        json={"shift_id": shift["id"],
                              "shift_date": shift_date.isoformat()})
        assert r.status_code == 200, r.text
        handover = r.json()
        assert handover["status"] == "GENERATED"
        summary = handover["summary"]
        assert summary["total_inspections"] >= 5, summary
        assert {"checkpoint_code": cp_code, "ng_count": 5} in \
            summary["ng_checkpoint_summary"]
        assert summary["repeat_defect_alerts_open"] >= 1
        assert machine_code in {m["machine_code"] for m in
                                summary["machines_requiring_attention"]}
        item_types = {(i["item_type"], i["title"])
                      for i in handover["items"]}
        assert any(t == "REPEAT_DEFECT_ALERT" and machine_code in title
                   and cp_code in title for t, title in item_types)
        assert any(t == "MACHINE_ATTENTION" and machine_code in title
                   for t, title in item_types)
        assert sum(1 for i in handover["items"]
                   if i["item_type"] == "PENDING_REVIEW") >= 5
        # Regeneration is idempotent.
        r = client.post(f"{QI}/handovers/generate",
                        headers=auth(tokens, "qe01"),
                        json={"shift_id": shift["id"],
                              "shift_date": shift_date.isoformat()})
        assert r.json()["id"] == handover["id"]
        assert r.json()["created"] is False

        hid = handover["id"]
        # Incoming before outgoing -> 409; outgoing then incoming
        # (different users) completes it.
        assert client.post(f"{QI}/handovers/{hid}/acknowledge",
                           headers=auth(tokens, "qm01"),
                           json={"ack_role": "INCOMING"}).status_code == 409
        r = client.post(f"{QI}/handovers/{hid}/acknowledge",
                        headers=auth(tokens, "qe01"),
                        json={"ack_role": "OUTGOING",
                              "remarks": "DEMO outgoing review"})
        assert r.json()["status"] == "OUTGOING_REVIEWED", r.text
        assert client.post(f"{QI}/handovers/{hid}/acknowledge",
                           headers=auth(tokens, "qe01"),
                           json={"ack_role": "INCOMING"}).status_code == 422
        r = client.post(f"{QI}/handovers/{hid}/acknowledge",
                        headers=auth(tokens, "qm01"),
                        json={"ack_role": "INCOMING",
                              "remarks": "DEMO incoming ack"})
        assert r.json()["status"] == "COMPLETED", r.text
        assert {a["ack_role"] for a in r.json()["acknowledgements"]} == \
            {"OUTGOING", "INCOMING"}

        # PDF: deterministic bytes, carries machine/checkpoint/status.
        pdf1 = client.get(f"{QI}/handovers/{hid}/pdf",
                          headers=auth(tokens, "qe01"))
        pdf2 = client.get(f"{QI}/handovers/{hid}/pdf",
                          headers=auth(tokens, "qm01"))
        assert pdf1.status_code == pdf2.status_code == 200
        assert pdf1.content.startswith(b"%PDF")
        assert pdf1.content == pdf2.content
        text = _pdf_text(pdf1.content)
        assert machine_code.encode() in text
        assert cp_code.encode() in text
        assert b"COMPLETED" in text

        # -- Full alert lifecycle: assign -> ack -> escalate -> resolve
        #    -> close, each step versioned and in the ack history.
        db = db_session()
        try:
            qe_id = str(db.query(models.User).filter_by(
                username="qe01").one().id)
        finally:
            db.close()
        aid = alert["id"]

        def act(action, user="qe01", **body):
            return client.post(f"{QI}/alerts/{aid}/{action}",
                               headers=auth(tokens, user), json=body)

        r = act("assign", responsible_user_id=qe_id, remarks="QE owns it")
        assert r.status_code == 200 and r.json()["status"] == "OPEN", r.text
        assert r.json()["responsible_user_id"] == qe_id
        assert act("close", remarks="too early").status_code == 409
        r = act("acknowledge", remarks="seen")
        assert r.json()["status"] == "ACKNOWLEDGED", r.text
        r = act("escalate", remarks="line stopped")
        assert r.json()["status"] == "ESCALATED" and r.json()["escalated_at"]
        assert act("resolve", remarks="   ").status_code == 422
        r = act("resolve", remarks="DEMO fixture replaced")
        assert r.json()["status"] == "RESOLVED", r.text
        r = act("close", user="qm01", remarks="verified closed")
        assert r.json()["status"] == "CLOSED" and r.json()["closed_at"]
        assert r.json()["resolution_remarks"] == "DEMO fixture replaced"
        detail = client.get(f"{QI}/alerts/{aid}",
                            headers=auth(tokens, "qe01")).json()
        assert [a["action"] for a in detail["acknowledgements"]] == [
            "ASSIGN", "ACKNOWLEDGE", "ESCALATE", "RESOLVE", "CLOSE"]

        # Health improves once no alert is unresolved (90 -> 100 on the
        # 10% component: 63.4 -> 64.4), history records the change.
        r = client.get(f"{QI}/machine-health/{mine['id']}?period_type=WEEKLY",
                       headers=auth(tokens, "qe01"))
        assert r.json()["score"] == 64.4, r.json()
        history = client.get(f"{QI}/machine-health/{mine['id']}/history",
                             headers=auth(tokens, "qe01")).json()
        assert {row["score"] for row in history} >= {63.4, 64.4}
    finally:
        deactivate_machine(client, tokens, machine_code)


# ---------------- 2: parts mid-commit rollback ----------------
def test_flow4_parts_commit_rollback(client, tokens):
    """Failure after the real parts apply flushed must roll back the
    part + revision, mark the job FAILED (retry 409, no committed
    audit), and the same file must then re-upload and commit cleanly."""
    from app import bulk_import as bulk_module
    from app import models
    from app.bulk_import_models import ImportJob

    s = suffix()
    # DEMO-prefixed codes are the template example rows and are
    # rejected, so synthetic codes here carry DEMO in the name only.
    demo = preview(client, tokens, "parts", make_xlsx(PART_HEADERS, [[
        f"DEMO-F4-{s}", "DEMO example", "A", "", "", "ACTIVE"]])).json()
    assert demo["counts"]["invalid"] == 1
    assert "DEMO" in demo["rows"][0]["errors"][0]
    number = f"F4-{s}-RB"
    content = make_xlsx(PART_HEADERS, [[
        number, "DEMO Rollback Part", "A", "Cat", "Ref", "INACTIVE"]])
    job = preview(client, tokens, "parts", content).json()
    assert job["counts"]["valid"] == 1

    real_apply = bulk_module._apply_parts

    def apply_then_fail(db, rows, mode, user, summary):
        real_apply(db, rows, mode, user, summary)
        raise RuntimeError("injected mid-commit failure")

    with patch.object(bulk_module, "_apply_parts", apply_then_fail):
        r = commit(client, tokens, "parts", job["job_id"])
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "IMPORT_FAILED"
    assert "injected" not in r.text

    db = db_session()
    try:
        assert db.query(models.Part).filter_by(
            part_number=number).count() == 0
        assert db.query(ImportJob).filter_by(
            id=uuid.UUID(job["job_id"])).one().status == "FAILED"
        assert db.query(models.AuditLog).filter_by(
            action="IMPORT_COMMITTED",
            entity_id=uuid.UUID(job["job_id"])).count() == 0
    finally:
        db.close()
    assert commit(client, tokens, "parts", job["job_id"]).status_code == 409

    job2 = preview(client, tokens, "parts", content).json()
    r = commit(client, tokens, "parts", job2["job_id"])
    assert r.status_code == 200 and r.json()["summary"]["created"] == 1
    db = db_session()
    try:
        part = db.query(models.Part).filter_by(part_number=number).one()
        assert db.query(models.PartRevision).filter_by(
            part_id=part.id).count() == 1
    finally:
        db.close()


# ---------------- 3: QR labels for all 41, graphic decode ----------------
def test_flow4_qr_41_labels_graphic_decode(client, tokens):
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
    pdf = r.content
    assert pdf.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page[^s]", pdf)) == 6  # ceil(41/8)

    # Decode the QR graphics themselves, in label order: 41 unique
    # payloads, each resolving to the machine printed on that label,
    # and matching the payload text printed under the graphic.
    decoded = decode_label_pdf_qrs(pdf)
    assert len(decoded) == 41, len(decoded)
    assert len(set(decoded)) == 41
    printed = [p.decode() for p in
               re.findall(rb"FPA1:[0-9a-f-]{36}:[0-9a-f]+", pdf)]
    assert decoded == printed
    db = db_session()
    try:
        for code, payload in zip(SEEDED_CODES, decoded):
            qr = db.query(models.MachineQrCode).filter_by(
                payload_token=parse_qr_payload(payload),
                status="ACTIVE").one()
            assert str(qr.machine_id) == ids[code], code
    finally:
        db.close()


# ---------------- regressions: handover timing, deleted health ----------------
def test_flow4_handover_future_and_inprogress_rejected(client, tokens):
    """Regression: manual generation used to accept in-progress and
    future shift instances (a 2099 handover could be generated and
    acknowledged to COMPLETED), freezing an empty/partial snapshot
    that idempotent regeneration would return forever. Only completed
    instances may generate; rejected attempts create no record."""
    from app.intelligence import models as im

    ist = ZoneInfo("Asia/Kolkata")
    now_ist = datetime.now(timezone.utc).astimezone(ist)
    shifts = client.get(f"{QI}/shifts", headers=auth(tokens, "qe01")).json()
    demo_shift = next(sh for sh in shifts if sh["area_code"] == "MOULDING")

    r = client.post(f"{QI}/handovers/generate", headers=auth(tokens, "qe01"),
                    json={"shift_id": demo_shift["id"],
                          "shift_date": "2099-01-01"})
    assert r.status_code == 422, r.text
    assert "not completed" in r.text

    # In-progress custom shift (started 1h ago, ends 1h from now).
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "qm01")).json()
    moulding = next(a for a in areas if a["code"] == "MOULDING")
    start_ist = now_ist - timedelta(hours=1)
    r = client.post(f"{QI}/shifts", headers=auth(tokens, "qm01"), json={
        "area_id": moulding["id"], "name": f"F4 Live Shift {suffix()}",
        "start_time": start_ist.strftime("%H:%M"),
        "end_time": (now_ist + timedelta(hours=1)).strftime("%H:%M"),
        "timezone": "Asia/Kolkata"})
    assert r.status_code == 201, r.text
    live_shift = r.json()
    r = client.post(f"{QI}/handovers/generate", headers=auth(tokens, "qe01"),
                    json={"shift_id": live_shift["id"],
                          "shift_date": start_ist.date().isoformat()})
    assert r.status_code == 422, r.text

    db = db_session()
    try:
        assert db.query(im.ShiftHandoverRecord).filter_by(
            shift_id=uuid.UUID(live_shift["id"])).count() == 0
        assert db.query(im.ShiftHandoverRecord).filter(
            im.ShiftHandoverRecord.period_start
            >= datetime(2099, 1, 1, tzinfo=timezone.utc)).count() == 0
    finally:
        db.close()

    # No-date generation (latest completed instance, what the UI sends)
    # still works.
    r = client.post(f"{QI}/handovers/generate", headers=auth(tokens, "qe01"),
                    json={"shift_id": demo_shift["id"]})
    assert r.status_code == 200, r.text


def test_flow4_deleted_machine_health_404(client, tokens):
    """Regression: machine-health detail/history ignored soft deletion
    (200 + fresh score rows for a deleted machine) while machine
    detail and QR labels 404. Inactive-but-not-deleted stays readable."""
    from app import models

    db = db_session()
    try:
        machine = db.query(models.Machine).filter_by(code="MLD-29").one()
        machine_id = str(machine.id)
        machine.is_active = False
        db.commit()
    finally:
        db.close()
    try:
        # Inactive: health history remains readable.
        r = client.get(f"{QI}/machine-health/{machine_id}",
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text

        db = db_session()
        try:
            machine = db.query(models.Machine).filter_by(
                code="MLD-29").one()
            machine.deleted_at = datetime.now(timezone.utc)
            db.commit()
        finally:
            db.close()
        assert client.get(f"{QI}/machine-health/{machine_id}",
                          headers=auth(tokens, "qe01")).status_code == 404
        assert client.get(f"{QI}/machine-health/{machine_id}/history",
                          headers=auth(tokens, "qe01")).status_code == 404
    finally:
        db = db_session()
        try:
            machine = db.query(models.Machine).filter_by(
                code="MLD-29").one()
            machine.deleted_at = None
            machine.is_active = True
            db.commit()
        finally:
            db.close()
