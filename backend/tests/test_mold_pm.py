"""Module 5 Mold Life & Shot-Count PM: honest UNINITIALIZED totals,
atomic idempotent shot logs, PLC HMAC, CSV import, 4-eyes PM verify
(resets shots_since_pm only), threshold alerts, release-gate BLOCK,
RBAC, AI extractor allowlist."""
import hashlib
import hmac
import io
import os
import uuid

from tests.conftest import auth
from tests.test_api import _machine


def _suffix():
    return uuid.uuid4().hex[:8].upper()


def _make_mold(client, tokens, who="qm01", **over):
    body = {"mold_code": f"MOLD-{_suffix()}", "cavity_count": 4,
            "pm_interval_shots": 1000, "rated_life_shots": 100000}
    body.update(over)
    r = client.post("/api/v1/molds", headers=auth(tokens, who), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _log(client, tokens, mold_id, delta=100, who="inspector01", **over):
    body = {"shift_date": "2027-01-02", "shift_code": "A",
            "delta_shots": delta,
            "client_event_id": f"evt-{uuid.uuid4().hex}"}
    body.update(over)
    return client.post(f"/api/v1/molds/{mold_id}/shots",
                       headers=auth(tokens, who) if who else {},
                       json=body)


def test_uninitialized_total_is_null_never_zero(client, tokens):
    mold = _make_mold(client, tokens)
    assert mold["total_shots"] is None
    assert mold["total_shots_state"] == "UNINITIALIZED"
    assert mold["life_percent"] is None
    r = _log(client, tokens, mold["id"], delta=250)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["parts_produced"] == 1000  # 250 x 4 cavities
    assert body["mold"]["shots_since_pm"] == 250
    assert body["mold"]["pm_percent"] == 25.0
    # Lifetime stays UNINITIALIZED until QM/Admin sets a baseline.
    assert body["mold"]["total_shots"] is None
    r = client.put(f"/api/v1/molds/{mold['id']}",
                   headers=auth(tokens, "admin"),
                   json={"total_shots": 50000})
    assert r.status_code == 200, r.text
    r = _log(client, tokens, mold["id"], delta=100)
    assert r.json()["mold"]["total_shots"] == 50100
    assert r.json()["mold"]["shots_since_pm"] == 350


def test_shot_log_idempotent_replay(client, tokens):
    mold = _make_mold(client, tokens, total_shots=1000, shots_since_pm=0)
    evt = f"evt-{uuid.uuid4().hex}"
    r1 = _log(client, tokens, mold["id"], delta=80, client_event_id=evt)
    r2 = _log(client, tokens, mold["id"], delta=80, client_event_id=evt)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["duplicate"] is False
    assert r2.json()["duplicate"] is True
    assert r2.json()["mold"]["shots_since_pm"] == 80
    assert r2.json()["mold"]["total_shots"] == 1080


def test_rbac_master_lock_and_log(client, tokens):
    # Inspector/QE cannot create master data.
    for who in ("inspector01", "qe01"):
        r = client.post("/api/v1/molds", headers=auth(tokens, who),
                        json={"mold_code": f"M-{_suffix()}",
                              "cavity_count": 2})
        assert r.status_code == 403, (who, r.text)
    # Admin master ok, but lock mode is QM-only.
    r = client.post("/api/v1/molds", headers=auth(tokens, "admin"),
                    json={"mold_code": f"M-{_suffix()}", "cavity_count": 2,
                          "pm_lock_mode": "BLOCK"})
    assert r.status_code == 403
    mold = _make_mold(client, tokens, who="admin")
    r = client.put(f"/api/v1/molds/{mold['id']}",
                   headers=auth(tokens, "admin"),
                   json={"pm_lock_mode": "BLOCK"})
    assert r.status_code == 403
    r = client.put(f"/api/v1/molds/{mold['id']}",
                   headers=auth(tokens, "qm01"),
                   json={"pm_lock_mode": "BLOCK"})
    assert r.status_code == 200 and r.json()["pm_lock_mode"] == "BLOCK"
    # Admin cannot log shots (no molds:log_shots).
    assert _log(client, tokens, mold["id"], who="admin").status_code == 403
    # Unauthenticated manual log refused.
    assert _log(client, tokens, mold["id"], who=None).status_code == 401


def test_pm_four_eyes_resets_since_pm_never_total(client, tokens):
    mold = _make_mold(client, tokens, total_shots=90000,
                      shots_since_pm=1000)
    assert mold["status"] == "PM_DUE"
    # Admin cannot do PM work.
    r = client.post(f"/api/v1/molds/{mold['id']}/pm",
                    headers=auth(tokens, "admin"),
                    json={"pm_type": "CLEANING"})
    assert r.status_code == 403
    r = client.post(f"/api/v1/molds/{mold['id']}/pm",
                    headers=auth(tokens, "qe01"),
                    json={"pm_type": "VENTING",
                          "checklist": {"vents_cleaned": True}})
    assert r.status_code == 201, r.text
    pm = r.json()
    assert pm["shots_at_pm"] == 1000
    assert pm["mold"]["status"] == "IN_PM"
    assert pm["mold"]["shots_since_pm"] == 1000  # not reset pre-verify
    # Same person cannot verify (4-eyes).
    r = client.post(f"/api/v1/molds/{mold['id']}/pm/{pm['id']}/verify",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 403
    r = client.post(f"/api/v1/molds/{mold['id']}/pm/{pm['id']}/verify",
                    headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    assert r.json()["mold"]["shots_since_pm"] == 0
    assert r.json()["mold"]["total_shots"] == 90000  # never reset
    assert r.json()["mold"]["status"] == "ACTIVE"
    # Double verify refused.
    r = client.post(f"/api/v1/molds/{mold['id']}/pm/{pm['id']}/verify",
                    headers=auth(tokens, "qm01"))
    assert r.status_code == 409


def test_threshold_alerts_deduped(client, tokens):
    mold = _make_mold(client, tokens, shots_since_pm=0, total_shots=0)
    r = _log(client, tokens, mold["id"], delta=800)  # 80%
    assert r.json()["alert"] == "WARN"
    r = _log(client, tokens, mold["id"], delta=10)  # still 81%, deduped
    assert r.json()["alert"] == "WARN"
    from app.database import SessionLocal
    from app import models
    db = SessionLocal()
    try:
        notes = (db.query(models.Notification)
                 .filter(models.Notification.type == "MOLD_PM_WARN",
                         models.Notification.entity_id
                         == uuid.UUID(mold["id"])).all())
        # One per QE/QM user, not one per log.
        assert 1 <= len(notes) <= 4
        keys = [n.dedupe_key for n in notes]
        assert len(keys) == len(set(keys))
    finally:
        db.close()
    r = _log(client, tokens, mold["id"], delta=190)  # 100%
    assert r.json()["alert"] == "PM_OVERDUE"
    assert r.json()["mold"]["status"] == "PM_DUE"


def test_plc_webhook_hmac_fail_closed(client, tokens, monkeypatch):
    mold = _make_mold(client, tokens, shots_since_pm=0)
    evt = f"plc-{uuid.uuid4().hex}"
    body = {"shift_date": "2027-01-02", "shift_code": "B",
            "delta_shots": 500, "source": "PLC_WEBHOOK",
            "client_event_id": evt}
    monkeypatch.delenv("MOLD_PLC_HMAC_KEY", raising=False)
    r = client.post(f"/api/v1/molds/{mold['id']}/shots", json=body)
    assert r.status_code == 401  # no JWT/signature header at all
    monkeypatch.setenv("MOLD_PLC_HMAC_KEY", "test-plc-key")
    r = client.post(f"/api/v1/molds/{mold['id']}/shots", json=body,
                    headers={"X-Mold-Plc-Signature": "deadbeef"})
    assert r.status_code == 403
    canonical = f"{mold['id']}:{evt}:500:2027-01-02:B"
    sig = hmac.new(b"test-plc-key", canonical.encode(),
                   hashlib.sha256).hexdigest()
    r = client.post(f"/api/v1/molds/{mold['id']}/shots", json=body,
                    headers={"X-Mold-Plc-Signature": sig})
    assert r.status_code == 201, r.text
    assert r.json()["mold"]["shots_since_pm"] == 500
    assert r.json()["logged_by"] is None


def test_csv_import_row_errors_and_idempotent(client, tokens):
    mold = _make_mold(client, tokens, shots_since_pm=0)
    evt = f"csv-{uuid.uuid4().hex}"
    csv_text = (
        "mold_code,shift_date,shift_code,delta_shots,client_event_id,"
        "observation_tag\n"
        f"{mold['mold_code']},2027-01-02,A,300,{evt},FLASH\n"
        f"NOPE-{_suffix()},2027-01-02,A,10,csv-bad-1,OK\n"
        f"{mold['mold_code']},2027-01-02,A,-5,csv-bad-2,OK\n")
    files = {"file": ("shots.csv", io.BytesIO(csv_text.encode()),
                      "text/csv")}
    r = client.post("/api/v1/molds/import-shots-csv",
                    headers=auth(tokens, "qe01"), files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["imported"] == 1 and len(body["errors"]) == 2
    assert {e["line"] for e in body["errors"]} == {3, 4}
    files = {"file": ("shots.csv", io.BytesIO(csv_text.encode()),
                      "text/csv")}
    r = client.post("/api/v1/molds/import-shots-csv",
                    headers=auth(tokens, "qe01"), files=files)
    assert r.json()["duplicates"] == 1 and r.json()["imported"] == 0
    got = client.get(f"/api/v1/molds/{mold['id']}",
                     headers=auth(tokens, "inspector01")).json()
    assert got["shots_since_pm"] == 300


def test_release_gate_block_lock_overdue(client, tokens):
    machine = _machine(client, tokens, "MLD-02")
    mold = _make_mold(client, tokens, shots_since_pm=1000,
                      total_shots=5000, pm_lock_mode="BLOCK",
                      machine_id=machine["id"])
    assert mold["mounted_machine_code"] == "MLD-02"
    from app.database import SessionLocal
    from app.release_gate import evaluate_machine_release
    db = SessionLocal()
    try:
        result = evaluate_machine_release(db, uuid.UUID(machine["id"]))
    finally:
        db.close()
    codes = {r["code"] for r in result["blocking_reasons"]}
    assert "MOLD_PM_OVERDUE" in codes
    assert result["state"] == "BLOCKED"
    assert result["can_release"] is False
    # WARN mode does not block.
    client.put(f"/api/v1/molds/{mold['id']}",
               headers=auth(tokens, "qm01"), json={"pm_lock_mode": "WARN"})
    db = SessionLocal()
    try:
        result = evaluate_machine_release(db, uuid.UUID(machine["id"]))
    finally:
        db.close()
    assert "MOLD_PM_OVERDUE" not in {
        r["code"] for r in result["blocking_reasons"]}


def test_ai_extractor_mold_pm_allowlisted(client, tokens):
    mold = _make_mold(client, tokens)  # UNINITIALIZED total
    from app.ai.extractors import ENTITY_SOURCE_TYPE, EXTRACTORS
    from app.ai.models import ROLE_SCOPE_BY_SOURCE
    from app.database import SessionLocal
    assert "mold_pm" in EXTRACTORS
    assert ENTITY_SOURCE_TYPE["mold_pm"] == "MOLD_PM"
    assert "STORE_RECEIVER" not in ROLE_SCOPE_BY_SOURCE["MOLD_PM"]
    db = SessionLocal()
    try:
        doc = EXTRACTORS["mold_pm"](db, mold["id"])
    finally:
        db.close()
    assert doc is not None and doc.source_type == "MOLD_PM"
    assert "No Data (UNINITIALIZED)" in doc.text
    assert "STORE_RECEIVER" not in doc.role_scope
    assert doc.internal_route == "/molds"


def test_handover_unlogged_mld_reminder(client, tokens):
    machine = _machine(client, tokens, "MLD-03")
    _make_mold(client, tokens, machine_id=machine["id"])
    from datetime import datetime, timedelta, timezone
    from app.database import SessionLocal
    from app.mold_service import unlogged_mld_machines
    db = SessionLocal()
    try:
        from app import models
        area_id = db.query(models.Machine).filter_by(
            id=uuid.UUID(machine["id"])).first().area_id
        now = datetime.now(timezone.utc)
        rows = unlogged_mld_machines(db, area_id, now - timedelta(hours=8),
                                     now + timedelta(hours=1))
        assert any(r["machine_code"] == "MLD-03" for r in rows)
    finally:
        db.close()
