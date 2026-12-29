"""Slice probe: patrol+changeover role matrix, negatives, suspects."""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_containment_quarantine_phase2 import audit_actions, fresh
from tests.test_patrol_changeover_phase4 import (
    ALL_CHECKS, board_machine, create_co, due_slot, part_number,
    set_running, unique_png, upload_photo)
from tests.test_repeat_defect_warning_change_trigger import _db

ROLES = ("admin", "inspector01", "qe01", "qm01")


def code(r):
    return r.json()["error"]["code"]


# ---------------- patrol ----------------

def test_patrol_role_matrix_and_negatives(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("SLP1")
    # unauth
    assert client.get("/api/v1/patrol/board").status_code == 401
    assert client.get("/api/v1/patrol/my-due").status_code == 401
    assert client.get("/api/v1/patrol/config").status_code == 401
    for who in ROLES:
        assert client.get("/api/v1/patrol/board",
                          headers=auth(tokens, who)).status_code == 200
        assert client.get("/api/v1/patrol/my-due",
                          headers=auth(tokens, who)).status_code == 200
        assert client.get("/api/v1/patrol/config",
                          headers=auth(tokens, who)).status_code == 200
    # running-status: admin denied, others ok; invalid + unknown
    assert set_running(client, tokens, "admin", machine_id).status_code == 403
    r = set_running(client, tokens, "inspector01", machine_id, "running")
    assert r.status_code == 200 and r.json()["status"] == "RUNNING"
    r = set_running(client, tokens, "qe01", machine_id, "BOGUS")
    assert r.status_code == 422, r.text
    r = set_running(client, tokens, "qe01", uuid.uuid4(), "RUNNING")
    assert r.status_code == 404, r.text
    slot = due_slot(client, tokens, machine_id)
    # start negatives: admin 403, bad revision 422
    r = client.post(f"/api/v1/patrol/{slot['id']}/start",
                    headers=auth(tokens, "admin"), json={})
    assert r.status_code == 403
    r = client.post(f"/api/v1/patrol/{slot['id']}/start",
                    headers=auth(tokens, "inspector01"),
                    json={"part_revision_id": str(uuid.uuid4())})
    assert r.status_code == 422, r.text
    # nonexistent slot start/skip
    r = client.post(f"/api/v1/patrol/{uuid.uuid4()}/start",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 404
    r = client.post(f"/api/v1/patrol/{uuid.uuid4()}/skip",
                    headers=auth(tokens, "qe01"), json={"reason": "x"})
    assert r.status_code == 404
    # skip: inspector/qm? inspector no, qm yes (use separate slot later)
    r = client.post(f"/api/v1/patrol/{slot['id']}/skip",
                    headers=auth(tokens, "inspector01"),
                    json={"reason": "  "})
    assert r.status_code == 403  # RBAC before reason validation
    # start ok + replay by another run-role user
    r = client.post(f"/api/v1/patrol/{slot['id']}/start",
                    headers=auth(tokens, "inspector01"),
                    json={"part_revision_id": str(rev_id),
                          "batch_lot": "LOT-SL1"})
    assert r.status_code == 201, r.text
    insp = r.json()["inspection_id"]
    r2 = client.post(f"/api/v1/patrol/{slot['id']}/start",
                     headers=auth(tokens, "qe01"), json={})
    assert r2.status_code == 200 and r2.json()["duplicate"] is True
    assert r2.json()["inspection_id"] == insp
    # skip IN_PROGRESS -> 409
    r = client.post(f"/api/v1/patrol/{slot['id']}/skip",
                    headers=auth(tokens, "qm01"), json={"reason": "x"})
    assert r.status_code == 409, r.text
    # SQL cross-check: kind + unique window
    db = _db()
    try:
        from sqlalchemy.exc import IntegrityError
        from app import models, patrol_models as pm
        row = db.get(models.Inspection, uuid.UUID(insp))
        assert row.inspection_kind == "PATROL"
        srow = db.get(pm.PatrolSchedule, uuid.UUID(slot["id"]))
        dup = pm.PatrolSchedule(
            machine_id=srow.machine_id, area_id=srow.area_id,
            shift_name="X", window_start=srow.window_start,
            window_end=srow.window_end, grace_end=srow.grace_end,
            status="UPCOMING")
        db.add(dup)
        try:
            db.commit()
            raise AssertionError("unique machine+window not enforced")
        except IntegrityError:
            db.rollback()
    finally:
        db.close()


def test_patrol_config_negatives(client, tokens):
    for who in ("admin", "inspector01", "qe01"):
        r = client.put("/api/v1/patrol/config", headers=auth(tokens, who),
                       json={"interval_minutes": 60})
        assert r.status_code == 403, (who, r.text)
    bad = [
        {"interval_minutes": 14}, {"interval_minutes": 721},
        {"grace_minutes": -1}, {"grace_minutes": 241},
        {"reminder_before_minutes": 120},  # == interval
        {"interval_minutes": 30, "reminder_before_minutes": 45},
        {"shifts": []},
        {"shifts": [{"name": "A", "start": "06:00", "end": "06:00"}]},
        {"shifts": [{"name": "A", "start": "25:00", "end": "14:00"}]},
        {"shifts": [{"name": "A", "start": "06:00", "end": "14:00"},
                    {"name": "A", "start": "14:00", "end": "22:00"}]},
        {"shifts": [{"name": "A", "start": "22:00", "end": "06:00"},
                    {"name": "B", "start": "05:00", "end": "09:00"}]},
        {"enabled_area_ids": [str(uuid.uuid4())]},
        {"excluded_machine_ids": [str(uuid.uuid4())]},
    ]
    for body in bad:
        r = client.put("/api/v1/patrol/config",
                       headers=auth(tokens, "qm01"), json=body)
        assert r.status_code == 422, (body, r.text)
    # config unchanged (still demo 120)
    cfg = client.get("/api/v1/patrol/config",
                     headers=auth(tokens, "qm01")).json()
    assert cfg["interval_minutes"] == 120


def test_patrol_idle_never_missed_and_outbox_dedupe(client, tokens):
    machine_id, _p, _r, _a = fresh("SLP2")
    assert set_running(client, tokens, "inspector01",
                       machine_id).status_code == 200
    slot = due_slot(client, tokens, machine_id)
    # go idle before grace end -> auto-cancelled, never MISSED
    r = set_running(client, tokens, "inspector01", machine_id, "IDLE")
    assert r.status_code == 200
    _b, row = board_machine(client, tokens, machine_id)
    s = next(x for x in row["slots"] if x["id"] == slot["id"])
    assert s["status"] == "SKIPPED", s
    assert s["skip_reason"].startswith("auto_cancelled:")
    # sync well past grace: still SKIPPED, no MISSED outbox
    db = _db()
    try:
        from app import patrol_models as pm
        from app import patrol_service as svc
        svc.sync_patrol_slots(
            db, now_utc=datetime.now(timezone.utc) + timedelta(days=1),
            force=True, source="test")
        db.commit()
        srow = db.get(pm.PatrolSchedule, uuid.UUID(slot["id"]))
        assert srow.status == "SKIPPED"
        assert db.query(pm.PatrolNotificationOutbox).filter_by(
            slot_id=srow.id, kind="MISSED").count() == 0
        due = db.query(pm.PatrolNotificationOutbox).filter_by(
            slot_id=srow.id, kind="DUE").all()
        assert len(due) == 1  # dedupe key
    finally:
        db.close()


def test_patrol_kpi_purity_sql(client, tokens):
    before = client.get("/api/v1/dashboard/summary",
                        headers=auth(tokens, "qe01")).json()
    machine_id, _p, rev_id, _a = fresh("SLP3")
    set_running(client, tokens, "inspector01", machine_id)
    slot = due_slot(client, tokens, machine_id)
    r = client.post(f"/api/v1/patrol/{slot['id']}/start",
                    headers=auth(tokens, "inspector01"),
                    json={"part_revision_id": str(rev_id)})
    assert r.status_code == 201
    db = _db()
    try:
        from app import models
        insp = db.get(models.Inspection,
                      uuid.UUID(r.json()["inspection_id"]))
        insp.status = "APPROVED"
        insp.submitted_at = datetime.now(timezone.utc)
        db.commit()
        fpa = db.query(models.Inspection).filter_by(
            inspection_kind="FPA").count()
    finally:
        db.close()
    after = client.get("/api/v1/dashboard/summary",
                       headers=auth(tokens, "qe01")).json()
    assert after["total"] == before["total"] == fpa
    assert after["submitted_count"] == before["submitted_count"]


# ---------------- changeover ----------------

def ready(client, tokens, record, to_part, preparer="inspector01"):
    r = client.post(f"/api/v1/changeovers/{record['id']}/verify-barcode",
                    headers=auth(tokens, preparer),
                    json={"barcode": f"{part_number(to_part)}|A"})
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/v1/changeovers/{record['id']}/checks",
                     headers=auth(tokens, preparer), json=ALL_CHECKS)
    assert r.status_code == 200, r.text
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        r = upload_photo(client, tokens, preparer, record["id"], kind)
        assert r.status_code == 201, r.text
    return r.json()


def test_changeover_role_matrix_and_barcode_negatives(client, tokens):
    machine_id, from_part, from_rev, _ = fresh("SLCFROM")
    _m, to_part, to_rev, _ = fresh("SLCTO")
    _m2, other_part, _or, _ = fresh("SLCOTHER")
    assert client.get("/api/v1/changeovers").status_code == 401
    # admin cannot create
    r, _ = create_co(client, tokens, "admin", machine_id,
                     from_part, from_rev, to_part, to_rev)
    assert r.status_code == 403, r.text
    r, body = create_co(client, tokens, "inspector01", machine_id,
                        from_part, from_rev, to_part, to_rev)
    assert r.status_code == 201, r.text
    rec = r.json()
    for who in ROLES:
        assert client.get("/api/v1/changeovers",
                          headers=auth(tokens, who)).status_code == 200
        assert client.get(f"/api/v1/changeovers/{rec['id']}",
                          headers=auth(tokens, who)).status_code == 200
    assert client.get(f"/api/v1/changeovers/{uuid.uuid4()}",
                      headers=auth(tokens, "qe01")).status_code == 404
    r = client.get("/api/v1/changeovers?status=BOGUS",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 422
    # barcode negatives, each audited
    cases = [
        (f"{part_number(from_part)}|A", "PART_MIXING_RISK"),
        (f"{part_number(other_part)}|A", "PART_MIXING_RISK"),
        (f"{part_number(to_part)}|Z", "BARCODE_REVISION_MISMATCH"),
        (part_number(to_part), "BARCODE_REVISION_MISMATCH"),
        ("NOPE-UNREGISTERED-123", "BARCODE_UNREGISTERED"),
        ("   ", None),  # schema min_length after? spaces pass schema
    ]
    for barcode, expected in cases:
        r = client.post(
            f"/api/v1/changeovers/{rec['id']}/verify-barcode",
            headers=auth(tokens, "inspector01"),
            json={"barcode": barcode})
        assert r.status_code == 422, (barcode, r.text)
        if expected:
            assert code(r) == expected, (barcode, r.text)
    actions = audit_actions(uuid.UUID(rec["id"]))
    assert actions.count("CHANGEOVER_BARCODE_REJECTED") >= 5, actions
    # admin verify/checks/photo/clear/block all 403
    assert client.post(f"/api/v1/changeovers/{rec['id']}/verify-barcode",
                       headers=auth(tokens, "admin"),
                       json={"barcode": "X|A"}).status_code == 403
    assert client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                        headers=auth(tokens, "admin"),
                        json=ALL_CHECKS).status_code == 403
    assert upload_photo(client, tokens, "admin", rec["id"],
                        "EMPTY_LINE").status_code == 403
    for who in ("admin", "inspector01"):
        assert client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                           headers=auth(tokens, who),
                           json={}).status_code == 403
        assert client.post(f"/api/v1/changeovers/{rec['id']}/block",
                           headers=auth(tokens, who),
                           json={"reason": "x"}).status_code == 403
    # clear with no gates met -> 409 blockers
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409 and code(r) == "CHANGEOVER_NOT_CLEARABLE"
    blockers = r.json()["error"]["details"]["blockers"]
    assert "barcode_match_ok" in blockers
    assert "photo:EMPTY_LINE" in blockers
    assert "photo:NEW_LABEL" in blockers
    assert sum(b.startswith("check:") for b in blockers) == 5
    # one photo only / wrong kinds still blocked
    assert upload_photo(client, tokens, "inspector01", rec["id"],
                        "EMPTY_LINE").status_code == 201
    assert upload_photo(client, tokens, "inspector01", rec["id"],
                        "TOOL_SETUP").status_code == 201
    got = client.get(f"/api/v1/changeovers/{rec['id']}",
                     headers=auth(tokens, "qe01")).json()
    assert "photo:NEW_LABEL" in got["clear_blockers"]
    assert got["can_clear"] is False
    # invalid photo kind / content
    r = upload_photo(client, tokens, "inspector01", rec["id"], "BOGUS")
    assert r.status_code == 422
    r = upload_photo(client, tokens, "inspector01", rec["id"],
                     "NEW_LABEL", content=b"not-an-image")
    assert r.status_code == 422, r.text


def test_changeover_clear_links_requirement_and_freezes(client, tokens):
    machine_id, from_part, from_rev, _ = fresh("SLC2FROM")
    _m, to_part, to_rev, _ = fresh("SLC2TO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    rec = r.json()
    ready(client, tokens, rec, to_part)
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "CLEARED" and out["fpa_requirement_id"]
    db = _db()
    try:
        from app import fpa_trigger_models as tm
        req = db.get(tm.FpaRequirement,
                     uuid.UUID(out["fpa_requirement_id"]))
        assert req.status == "PENDING"
        assert req.machine_id == machine_id and req.part_id == to_part
        assert req.part_revision_id == to_rev
    finally:
        db.close()
    # frozen
    assert client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                        headers=auth(tokens, "inspector01"),
                        json=ALL_CHECKS).status_code == 409
    assert client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                       headers=auth(tokens, "qm01"),
                       json={}).status_code == 409
    # duplicate barcode on second clearance
    machine2, _p, _r, _a = fresh("SLC2M2")
    r2, _ = create_co(client, tokens, "inspector01", machine2,
                      from_part, from_rev, to_part, to_rev)
    r = client.post(f"/api/v1/changeovers/{r2.json()['id']}/verify-barcode",
                    headers=auth(tokens, "inspector01"),
                    json={"barcode": f"{part_number(to_part)}|A"})
    assert r.status_code == 422 and code(r) == "BARCODE_DUPLICATE"


def test_regression_checks_preparer_can_clear_own_attestation(client, tokens):
    """QE attests all 5 checks, inspector scans+photos, QE clears."""
    machine_id, from_part, from_rev, _ = fresh("SLC3FROM")
    _m, to_part, to_rev, _ = fresh("SLC3TO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    rec = r.json()
    r = client.post(f"/api/v1/changeovers/{rec['id']}/verify-barcode",
                    headers=auth(tokens, "inspector01"),
                    json={"barcode": f"{part_number(to_part)}|A"})
    assert r.status_code == 200
    r = client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                     headers=auth(tokens, "qe01"), json=ALL_CHECKS)
    assert r.status_code == 200
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        assert upload_photo(client, tokens, "inspector01",
                            rec["id"], kind).status_code == 201
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 403, r.text  # four-eyes preparer != clearer
    assert code(r) == "FOUR_EYES_VIOLATION"
    assert "PATROL_DENIED" not in audit_actions(uuid.UUID(rec["id"]))
    assert "CHANGEOVER_DENIED" in audit_actions(uuid.UUID(rec["id"]))
    # A genuinely second QE/QM can still clear (no deadlock).
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 200, r.text


def test_regression_change_event_wrong_part_link(client, tokens):
    """change_event_id for a different part must not link its req."""
    machine_id, from_part, from_rev, area_id = fresh("SLC4FROM")
    _m, to_part, to_rev, _ = fresh("SLC4TO")
    db = _db()
    try:
        from app import fpa_trigger_models as tm, models
        qe = db.query(models.User).filter_by(username="qe01").first()
        event = tm.ProductionChangeEvent(
            client_event_id=f"probe-{uuid.uuid4().hex}",
            machine_id=machine_id, area_id=area_id,
            part_id=from_part, part_revision_id=from_rev,
            change_types=["OTHER"], reason="probe", changed_by=qe.id,
            fpa_required=True, evaluation={})
        db.add(event)
        db.flush()
        req = tm.FpaRequirement(
            change_event_id=event.id, machine_id=machine_id,
            area_id=area_id, part_id=from_part,
            part_revision_id=from_rev, status="PENDING", reasons=["x"])
        db.add(req)
        db.commit()
        event_id, req_id = event.id, req.id
    finally:
        db.close()
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev,
                     change_event_id=str(event_id))
    assert r.status_code == 422, r.text


def test_regression_fulfilled_requirement_reused(client, tokens):
    """Clearing must raise a fresh PENDING req, not reuse FULFILLED."""
    machine_id, from_part, from_rev, area_id = fresh("SLC5FROM")
    _m, to_part, to_rev, _ = fresh("SLC5TO")
    db = _db()
    try:
        from app import fpa_trigger_models as tm, models
        qe = db.query(models.User).filter_by(username="qe01").first()
        event = tm.ProductionChangeEvent(
            client_event_id=f"probe-{uuid.uuid4().hex}",
            machine_id=machine_id, area_id=area_id,
            part_id=to_part, part_revision_id=to_rev,
            change_types=["OTHER"], reason="probe", changed_by=qe.id,
            fpa_required=True, evaluation={})
        db.add(event)
        db.flush()
        req = tm.FpaRequirement(
            change_event_id=event.id, machine_id=machine_id,
            area_id=area_id, part_id=to_part,
            part_revision_id=to_rev, status="FULFILLED", reasons=["x"])
        db.add(req)
        db.commit()
        event_id, req_id = event.id, req.id
    finally:
        db.close()
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev,
                     change_event_id=str(event_id))
    assert r.status_code == 201, r.text
    rec = r.json()
    ready(client, tokens, rec, to_part)
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["fpa_requirement_id"] != str(req_id)
    db = _db()
    try:
        from app import fpa_trigger_models as tm
        req = db.get(tm.FpaRequirement,
                     uuid.UUID(out["fpa_requirement_id"]))
        assert req.status == "PENDING" and req.part_id == to_part
    finally:
        db.close()
