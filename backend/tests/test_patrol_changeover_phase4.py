"""Phase 4: 2-hourly Patrol + Changeover Clearance.

Patrol: slots only for RUNNING machines in the active IST shift
(idle/off/unknown excluded), DB outbox dedupe + restart-safe
dispatch, skip RBAC (Inspector never skips), PATROL inspections
never pollute FPA KPIs or satisfy the release gate.
Changeover: barcode guard rejects from-part (PART_MIXING_RISK),
duplicate, unregistered and revision-mismatch barcodes (audited);
clear needs 5 checks + barcode + EMPTY_LINE/NEW_LABEL photos +
four-eyes; open clearance blocks the gate as CHANGEOVER_OPEN and
clearing raises an FpaRequirement. Synthetic data only.
"""
import io
import itertools
import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from tests.conftest import auth
from tests.test_containment_quarantine_phase2 import audit_actions, fresh
from tests.test_repeat_defect_warning_change_trigger import (
    _db, make_inspection)

IST = ZoneInfo("Asia/Kolkata")
ALL_CHECKS = {
    "old_stock_removed": True, "bins_labels_purged": True,
    "mould_tool_verified": True, "material_verified": True,
    "poka_yoke_checked": True,
}


def set_running(client, tokens, who, machine_id, status="RUNNING"):
    return client.put(
        f"/api/v1/patrol/machines/{machine_id}/running-status",
        headers=auth(tokens, who), json={"status": status})


def board_machine(client, tokens, machine_id, who="qe01"):
    board = client.get("/api/v1/patrol/board",
                       headers=auth(tokens, who)).json()
    row = next(m for m in board["machines"]
               if m["machine_id"] == str(machine_id))
    return board, row


def due_slot(client, tokens, machine_id):
    _board, row = board_machine(client, tokens, machine_id)
    due = [s for s in row["slots"] if s["status"] == "DUE"]
    assert due, row
    return due[0]


def backdate_running(machine_id, hours=3):
    db = _db()
    try:
        from app import patrol_models as pm
        row = (db.query(pm.MachineRunningState)
               .filter_by(machine_id=machine_id).first())
        row.running_since = (datetime.now(timezone.utc)
                             - timedelta(hours=hours))
        db.commit()
    finally:
        db.close()


# ---------------- Patrol: running-only + active shift ----------------

def test_patrol_slots_only_for_running_machines(client, tokens):
    running_id, _p, _r, _a = fresh("PATRUN")
    idle_id, _p, _r, _a = fresh("PATIDLE")
    off_id, _p, _r, _a = fresh("PATOFF")
    unknown_id, _p, _r, _a = fresh("PATUNK")
    assert set_running(client, tokens, "inspector01",
                       running_id).status_code == 200
    assert set_running(client, tokens, "qe01", idle_id,
                       "IDLE").status_code == 200
    assert set_running(client, tokens, "qe01", off_id,
                       "OFF").status_code == 200
    board, row = board_machine(client, tokens, running_id)
    assert board["active_shift"] is not None
    assert board["config"]["interval_minutes"] == 120
    assert board["config"]["grace_minutes"] == 20
    assert board["config"]["reminder_before_minutes"] == 15
    assert board["config"]["is_demo"] is True
    assert "DEMO" in board["disclaimer"]
    assert row["running_status"] == "RUNNING" and row["slots"]
    assert any(s["status"] == "DUE" for s in row["slots"])
    for machine_id, expected in ((idle_id, "IDLE"), (off_id, "OFF"),
                                 (unknown_id, "UNKNOWN")):
        _b, other = board_machine(client, tokens, machine_id)
        assert other["running_status"] == expected
        assert other["slots"] == [], other
    # Admin is view-only: board yes, running-status no (audited).
    assert client.get("/api/v1/patrol/board",
                      headers=auth(tokens, "admin")).status_code == 200
    denied = set_running(client, tokens, "admin", idle_id)
    assert denied.status_code == 403, denied.text


def test_patrol_no_slots_outside_active_shift(client, tokens):
    machine_id, _p, _r, _a = fresh("PATSHIFT")
    db = _db()
    try:
        from app import models, patrol_models as pm
        from app import patrol_service as svc
        config = svc.ensure_config(db)
        original = config.shifts_json
        # Single 06:00-14:00 IST shift; sync at 20:00 IST (no shift).
        config.shifts_json = [{"name": "Shift A", "start": "06:00",
                               "end": "14:00"}]
        machine = db.get(models.Machine, machine_id)
        db.add(pm.MachineRunningState(
            machine_id=machine.id, status="RUNNING",
            running_since=datetime(2026, 12, 28, 0, 30,
                                   tzinfo=timezone.utc)))
        db.commit()
        evening_ist = datetime(2026, 12, 28, 20, 0, tzinfo=IST)
        stats = svc.sync_patrol_slots(
            db, now_utc=evening_ist.astimezone(timezone.utc),
            force=True, source="test")
        db.commit()
        assert stats["active_shift"] is None
        assert db.query(pm.PatrolSchedule).filter_by(
            machine_id=machine_id).count() == 0
        # Inside the shift the same running machine gets 2h slots.
        morning_ist = datetime(2026, 12, 28, 9, 0, tzinfo=IST)
        stats = svc.sync_patrol_slots(
            db, now_utc=morning_ist.astimezone(timezone.utc),
            force=True, source="test")
        db.commit()
        assert stats["active_shift"] == "Shift A"
        slots = (db.query(pm.PatrolSchedule)
                 .filter_by(machine_id=machine_id)
                 .order_by(pm.PatrolSchedule.window_start).all())
        assert len(slots) == 4  # 06-08, 08-10, 10-12, 12-14 IST
        # SQLite returns naive UTC; attach UTC before IST conversion
        # (Windows local-tz assumption otherwise shifts labels).
        labels = [(s.window_start.replace(tzinfo=timezone.utc)
                   if s.window_start.tzinfo is None
                   else s.window_start).astimezone(IST).strftime("%H:%M")
                  for s in slots]
        assert labels == ["06:00", "08:00", "10:00", "12:00"]
    finally:
        # Always restore shift config, even on assertion failure,
        # so later tests don't cascade-fail without Shift B.
        try:
            config.shifts_json = original
            db.commit()
        except Exception:
            db.rollback()
        db.close()


def test_patrol_outbox_dedupe_and_restart_dispatch(client, tokens):
    machine_id, _p, _r, _a = fresh("PATOUT")
    assert set_running(client, tokens, "inspector01",
                       machine_id).status_code == 200
    backdate_running(machine_id, hours=5)
    # Deterministic future slot (wall-clock independent).
    window_start = (datetime.now(timezone.utc)
                    + timedelta(days=1)).replace(minute=0, second=0,
                                                 microsecond=0)
    db = _db()
    try:
        from app import models, patrol_models as pm
        machine = db.get(models.Machine, machine_id)
        slot_row = pm.PatrolSchedule(
            machine_id=machine.id, area_id=machine.area_id,
            shift_name="Shift A", window_start=window_start,
            window_end=window_start + timedelta(hours=2),
            grace_end=window_start + timedelta(hours=2, minutes=20),
            status="UPCOMING", version=1)
        db.add(slot_row)
        db.commit()
        slot_id = slot_row.id
    finally:
        db.close()
    db = _db()
    try:
        from app import models, patrol_models as pm
        from app import patrol_service as svc
        # Enqueue without dispatch (simulates crash before send).
        svc.sync_patrol_slots(db, now_utc=window_start
                              + timedelta(minutes=1),
                              force=True, source="test",
                              dispatch=False)
        db.commit()
        pending = (db.query(pm.PatrolNotificationOutbox)
                   .filter_by(slot_id=slot_id, kind="DUE",
                              status="PENDING").count())
        assert pending == 1
    finally:
        db.close()
    # "Restart": a fresh session syncs and dispatches exactly once.
    for _ in range(2):
        db = _db()
        try:
            from app import models, patrol_models as pm
            from app import patrol_service as svc
            svc.sync_patrol_slots(db, now_utc=window_start
                                  + timedelta(minutes=2),
                                  force=True, source="test")
            db.commit()
            rows = (db.query(pm.PatrolNotificationOutbox)
                    .filter_by(slot_id=slot_id, kind="DUE").all())
            assert len(rows) == 1 and rows[0].status == "SENT"
            assert rows[0].dedupe_key == (
                f"patrol:{slot_id}:DUE:INSPECTOR")
            notif = (db.query(models.Notification)
                     .filter(models.Notification.dedupe_key.like(
                         f"patrol:{slot_id}:DUE:INSPECTOR:%"))
                     .count())
            assert notif >= 1
            first_count = notif
        finally:
            db.close()
    assert notif == first_count  # second sync sent nothing new


def test_patrol_missed_transition_and_alerts(client, tokens):
    machine_id, _p, _r, _a = fresh("PATMISS")
    assert set_running(client, tokens, "inspector01",
                       machine_id).status_code == 200
    backdate_running(machine_id, hours=5)
    slot = due_slot(client, tokens, machine_id)
    slot_id = uuid.UUID(slot["id"])
    grace_end = datetime.fromisoformat(
        slot["grace_end"].replace("Z", "+00:00"))
    db = _db()
    try:
        from app import patrol_models as pm
        from app import patrol_service as svc
        svc.sync_patrol_slots(db, now_utc=grace_end
                              + timedelta(minutes=1),
                              force=True, source="test")
        db.commit()
        row = db.get(pm.PatrolSchedule, slot_id)
        assert row.status == "MISSED"
        assert row.missed_alerted_at is not None
        missed = (db.query(pm.PatrolNotificationOutbox)
                  .filter_by(slot_id=slot_id, kind="MISSED").all())
        assert {r.target_role for r in missed} == {
            "QUALITY_ENGINEER", "QUALITY_MANAGER"}
        assert all(r.status == "SENT" for r in missed)
        # Replay: no duplicate missed alerts.
        svc.sync_patrol_slots(db, now_utc=grace_end
                              + timedelta(minutes=30),
                              force=True, source="test")
        db.commit()
        assert (db.query(pm.PatrolNotificationOutbox)
                .filter_by(slot_id=slot_id, kind="MISSED")
                .count()) == 2
    finally:
        db.close()
    assert "PATROL_SLOT_MISSED" in audit_actions(slot_id)
    tv = client.get("/api/v1/dashboard/shop-floor/public").json()
    assert tv["patrol_missed_count"] >= 1
    assert "skip_reason" not in str(tv)
    assert "inspector" not in str(tv).lower()


def test_patrol_skip_rbac_and_config(client, tokens):
    machine_id, _p, _r, _a = fresh("PATSKIP")
    assert set_running(client, tokens, "inspector01",
                       machine_id).status_code == 200
    slot = due_slot(client, tokens, machine_id)
    # Inspector cannot skip (403, audited before the denial).
    denied = client.post(f"/api/v1/patrol/{slot['id']}/skip",
                         headers=auth(tokens, "inspector01"),
                         json={"reason": "machine breakdown"})
    assert denied.status_code == 403, denied.text
    assert "PATROL_DENIED" in audit_actions(uuid.UUID(slot["id"]))
    # Admin cannot skip either.
    denied = client.post(f"/api/v1/patrol/{slot['id']}/skip",
                         headers=auth(tokens, "admin"),
                         json={"reason": "x"})
    assert denied.status_code == 403
    # QE skip requires a reason (audited 422).
    denied = client.post(f"/api/v1/patrol/{slot['id']}/skip",
                         headers=auth(tokens, "qe01"), json={})
    assert denied.status_code == 422, denied.text
    skipped = client.post(f"/api/v1/patrol/{slot['id']}/skip",
                          headers=auth(tokens, "qe01"),
                          json={"reason": "machine breakdown"})
    assert skipped.status_code == 200, skipped.text
    assert skipped.json()["status"] == "SKIPPED"
    assert skipped.json()["skip_reason"] == "machine breakdown"
    assert "PATROL_SKIPPED" in audit_actions(uuid.UUID(slot["id"]))
    # Config: QE cannot, QM can; unchanged demo values keep is_demo.
    denied = client.put("/api/v1/patrol/config",
                        headers=auth(tokens, "qe01"),
                        json={"interval_minutes": 120})
    assert denied.status_code == 403
    config = client.get("/api/v1/patrol/config",
                        headers=auth(tokens, "inspector01")).json()
    assert config["is_demo"] is True
    updated = client.put("/api/v1/patrol/config",
                         headers=auth(tokens, "qm01"),
                         json={"interval_minutes": 120,
                               "grace_minutes": 20,
                               "reminder_before_minutes": 15})
    assert updated.status_code == 200, updated.text
    assert updated.json()["is_demo"] is True
    assert updated.json()["version"] > config["version"]


def test_patrol_start_kind_and_kpi_purity(client, tokens):
    machine_id, part_id, rev_id, _a = fresh("PATKPI")
    assert set_running(client, tokens, "inspector01",
                       machine_id).status_code == 200
    slot = due_slot(client, tokens, machine_id)
    before = client.get("/api/v1/dashboard/summary",
                        headers=auth(tokens, "qe01")).json()
    started = client.post(f"/api/v1/patrol/{slot['id']}/start",
                          headers=auth(tokens, "inspector01"),
                          json={"part_revision_id": str(rev_id)})
    assert started.status_code == 201, started.text
    inspection_id = started.json()["inspection_id"]
    assert started.json()["status"] == "IN_PROGRESS"
    detail = client.get(f"/api/v1/inspections/{inspection_id}",
                        headers=auth(tokens, "inspector01")).json()
    assert detail["inspection_kind"] == "PATROL"
    # Idempotent restart returns the same inspection.
    again = client.post(f"/api/v1/patrol/{slot['id']}/start",
                        headers=auth(tokens, "inspector01"), json={})
    assert again.status_code == 200
    assert again.json()["inspection_id"] == inspection_id
    # Even an APPROVED patrol never pollutes FPA KPI / release gate.
    db = _db()
    try:
        from app import models
        insp = db.get(models.Inspection, uuid.UUID(inspection_id))
        insp.status = "APPROVED"
        insp.submitted_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()
    _board, row = board_machine(client, tokens, machine_id)
    completed = [s for s in row["slots"] if s["id"] == slot["id"]]
    assert completed[0]["status"] == "COMPLETED_OK"
    after = client.get("/api/v1/dashboard/summary",
                       headers=auth(tokens, "qe01")).json()
    assert after["submitted_count"] == before["submitted_count"]
    assert (after["first_pass_approved"]
            == before["first_pass_approved"])
    gate = client.get(
        f"/api/v1/machines/{machine_id}/release-gate"
        f"?part_id={part_id}",
        headers=auth(tokens, "qe01")).json()
    assert gate["can_release"] is False
    assert "NO_APPROVED_FPA" in {
        r["code"] for r in gate["blocking_reasons"]}
    # Admin cannot start a patrol.
    machine2, _p, rev2, _a = fresh("PATADM")
    assert set_running(client, tokens, "qe01",
                       machine2).status_code == 200
    slot2 = due_slot(client, tokens, machine2)
    denied = client.post(f"/api/v1/patrol/{slot2['id']}/start",
                         headers=auth(tokens, "admin"),
                         json={"part_revision_id": str(rev2)})
    assert denied.status_code == 403


# ---------------- Changeover ----------------

def part_number(part_id):
    db = _db()
    try:
        from app import models
        return db.get(models.Part, part_id).part_number
    finally:
        db.close()


def create_co(client, tokens, who, machine_id, from_part, from_rev,
              to_part, to_rev, **over):
    body = {
        "client_event_id": f"evt-{uuid.uuid4().hex}",
        "machine_id": str(machine_id),
        "from_part_id": str(from_part) if from_part else None,
        "from_part_rev_id": str(from_rev) if from_rev else None,
        "to_part_id": str(to_part), "to_part_rev_id": str(to_rev),
    }
    body.update(over)
    return client.post("/api/v1/changeovers",
                       headers=auth(tokens, who), json=body), body


_photo_seq = itertools.count(1)


def unique_png():
    """Distinct proof-photo bytes per upload (sha dedupe rejects
    identical bytes across kinds/clearances)."""
    from PIL import Image
    n = next(_photo_seq)
    buf = io.BytesIO()
    Image.new("RGB", (2, 2),
              (n % 256, (n // 256) % 256, (n * 37) % 256)).save(
                  buf, format="PNG")
    return buf.getvalue()


def upload_photo(client, tokens, who, record_id, kind, content=None,
                 **data):
    return client.post(
        f"/api/v1/changeovers/{record_id}/photos",
        headers=auth(tokens, who),
        data={"photo_kind": kind, **data},
        files={"file": (f"{kind.lower()}.png",
                        io.BytesIO(content or unique_png()),
                        "image/png")})


def ready_co(client, tokens, who, record, to_part_id):
    barcode = f"{part_number(to_part_id)}|A"
    r = client.post(f"/api/v1/changeovers/{record['id']}/verify-barcode",
                    headers=auth(tokens, who),
                    json={"barcode": barcode})
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/v1/changeovers/{record['id']}/checks",
                     headers=auth(tokens, who), json=ALL_CHECKS)
    assert r.status_code == 200, r.text
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        r = upload_photo(client, tokens, who, record["id"], kind)
        assert r.status_code == 201, r.text
    return r.json()


def test_changeover_barcode_four_rejections(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COFROM")
    _m, to_part, to_rev, _a = fresh("COTO")
    r, body = create_co(client, tokens, "inspector01", machine_id,
                        from_part, from_rev, to_part, to_rev)
    assert r.status_code == 201, r.text
    record = r.json()
    assert re.fullmatch(r"CO-\d{4}-\d{4}",
                        record["clearance_number"])
    assert record["status"] == "DRAFT"
    replay = client.post("/api/v1/changeovers",
                         headers=auth(tokens, "inspector01"), json=body)
    assert replay.status_code == 200
    assert replay.json()["id"] == record["id"]

    def verify(barcode):
        return client.post(
            f"/api/v1/changeovers/{record['id']}/verify-barcode",
            headers=auth(tokens, "inspector01"),
            json={"barcode": barcode})

    # 1. From-part barcode -> PART_MIXING_RISK (audited).
    r = verify(f"{part_number(from_part)}|A")
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "PART_MIXING_RISK"
    # 2. Unregistered barcode.
    r = verify("ZZZ-UNKNOWN-999")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "BARCODE_UNREGISTERED"
    # 3. Right part, wrong revision.
    r = verify(f"{part_number(to_part)}|ZZ")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "BARCODE_REVISION_MISMATCH"
    # Bare part number cannot prove revision either.
    r = verify(part_number(to_part))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "BARCODE_REVISION_MISMATCH"
    actions = audit_actions(uuid.UUID(record["id"]))
    assert actions.count("CHANGEOVER_BARCODE_REJECTED") == 4
    # Correct label passes.
    r = verify(f"{part_number(to_part)}|A")
    assert r.status_code == 200, r.text
    assert r.json()["barcode_match_ok"] is True
    # 4. Same label on a second clearance -> BARCODE_DUPLICATE.
    machine2, _p, _r, _a = fresh("CODUP")
    r2, _ = create_co(client, tokens, "inspector01", machine2,
                      from_part, from_rev, to_part, to_rev)
    assert r2.status_code == 201, r2.text
    dup = client.post(
        f"/api/v1/changeovers/{r2.json()['id']}/verify-barcode",
        headers=auth(tokens, "inspector01"),
        json={"barcode": f"{part_number(to_part)}|A"})
    assert dup.status_code == 422, dup.text
    assert dup.json()["error"]["code"] == "BARCODE_DUPLICATE"
    assert "CHANGEOVER_BARCODE_REJECTED" in audit_actions(
        uuid.UUID(r2.json()["id"]))


def test_changeover_clear_gates_four_eyes_and_gate(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COCLR")
    _m, to_part, to_rev, _a = fresh("COCLRTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    # Open clearance blocks the release gate as CHANGEOVER_OPEN.
    gate = client.get(
        f"/api/v1/machines/{machine_id}/release-gate"
        f"?part_id={to_part}", headers=auth(tokens, "qe01")).json()
    assert gate["state"] == "CHANGEOVER_OPEN", gate
    assert gate["can_release"] is False
    assert gate["active_changeover_id"] == record["id"]
    # Inspector cannot clear; Admin cannot create or clear.
    denied = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                         headers=auth(tokens, "inspector01"), json={})
    assert denied.status_code == 403
    assert "CHANGEOVER_DENIED" in audit_actions(
        uuid.UUID(record["id"]))
    denied, _ = create_co(client, tokens, "admin", machine_id,
                          from_part, from_rev, to_part, to_rev)
    assert denied.status_code == 403
    assert client.get("/api/v1/changeovers",
                      headers=auth(tokens, "admin")).status_code == 200
    denied = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                         headers=auth(tokens, "admin"), json={})
    assert denied.status_code == 403
    # QE clear before gates are met -> 409 with blockers (audited).
    denied = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                         headers=auth(tokens, "qe01"), json={})
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["code"] == (
        "CHANGEOVER_NOT_CLEARABLE")
    blockers = denied.json()["error"]["details"]["blockers"]
    assert "barcode_match_ok" in blockers
    assert "photo:EMPTY_LINE" in blockers
    assert "photo:NEW_LABEL" in blockers
    assert any(b.startswith("check:") for b in blockers)
    # Checks + barcode alone still need both proof photos.
    r = client.post(f"/api/v1/changeovers/{record['id']}/verify-barcode",
                    headers=auth(tokens, "inspector01"),
                    json={"barcode": f"{part_number(to_part)}|A"})
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/v1/changeovers/{record['id']}/checks",
                     headers=auth(tokens, "inspector01"),
                     json=ALL_CHECKS)
    assert r.json()["status"] == "SETUP_VERIFIED"
    denied = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                         headers=auth(tokens, "qe01"), json={})
    assert denied.status_code == 409
    assert upload_photo(client, tokens, "inspector01", record["id"],
                        "EMPTY_LINE").status_code == 201
    denied = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                         headers=auth(tokens, "qe01"), json={})
    assert denied.status_code == 409  # NEW_LABEL still missing
    assert upload_photo(client, tokens, "inspector01", record["id"],
                        "NEW_LABEL").status_code == 201
    cleared = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                          headers=auth(tokens, "qe01"),
                          json={"remarks": "line verified"})
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["status"] == "CLEARED"
    assert body["fpa_requirement_id"]
    assert "CHANGEOVER_CLEARED" in audit_actions(
        uuid.UUID(record["id"]))
    # Clearance alone never releases: gate now FPA_REQUIRED.
    gate = client.get(
        f"/api/v1/machines/{machine_id}/release-gate"
        f"?part_id={to_part}", headers=auth(tokens, "qe01")).json()
    assert gate["state"] == "FPA_REQUIRED", gate
    assert gate["can_release"] is False
    assert gate["active_changeover_id"] is None
    assert gate["open_requirement_id"] == body["fpa_requirement_id"]


def test_changeover_four_eyes_and_block(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COEYE")
    _m, to_part, to_rev, _a = fresh("COEYETO")
    r, _ = create_co(client, tokens, "qe01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    ready_co(client, tokens, "qe01", record, to_part)
    # Requester (QE) cannot clear own changeover.
    denied = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                         headers=auth(tokens, "qe01"), json={})
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
    assert "CHANGEOVER_DENIED" in audit_actions(
        uuid.UUID(record["id"]))
    cleared = client.post(f"/api/v1/changeovers/{record['id']}/clear",
                          headers=auth(tokens, "qm01"), json={})
    assert cleared.status_code == 200, cleared.text
    # Block flow: blocked clearance still blocks the gate.
    machine2, _p, _r, _a = fresh("COBLK")
    r, _ = create_co(client, tokens, "inspector01", machine2,
                     from_part, from_rev, to_part, to_rev)
    blocked_record = r.json()
    denied = client.post(
        f"/api/v1/changeovers/{blocked_record['id']}/block",
        headers=auth(tokens, "inspector01"),
        json={"reason": "wrong tool"})
    assert denied.status_code == 403
    blocked = client.post(
        f"/api/v1/changeovers/{blocked_record['id']}/block",
        headers=auth(tokens, "qe01"),
        json={"reason": "wrong tool fitted"})
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["status"] == "BLOCKED"
    gate = client.get(
        f"/api/v1/machines/{machine2}/release-gate"
        f"?part_id={to_part}", headers=auth(tokens, "qe01")).json()
    assert gate["state"] == "CHANGEOVER_OPEN"
    denied = client.post(
        f"/api/v1/changeovers/{blocked_record['id']}/clear",
        headers=auth(tokens, "qm01"), json={})
    assert denied.status_code == 409
    # QE/QM unblock resolves back to derived status; inspector cannot.
    denied = client.post(
        f"/api/v1/changeovers/{blocked_record['id']}/unblock",
        headers=auth(tokens, "inspector01"), json={})
    assert denied.status_code == 403
    unblocked = client.post(
        f"/api/v1/changeovers/{blocked_record['id']}/unblock",
        headers=auth(tokens, "qm01"),
        json={"remarks": "correct tool fitted"})
    assert unblocked.status_code == 200, unblocked.text
    assert unblocked.json()["status"] == "DRAFT"
    assert unblocked.json()["block_reason"] is None
    # Same from/to part+revision is not a changeover.
    denied, _ = create_co(client, tokens, "inspector01", machine2,
                          to_part, to_rev, to_part, to_rev)
    assert denied.status_code == 422
