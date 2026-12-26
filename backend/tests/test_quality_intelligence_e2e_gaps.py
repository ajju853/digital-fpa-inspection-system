"""E2E gap tests for Quality Intelligence (agent 5/10).

Covers areas the original QI suites did not pin: severity boundaries +
escalation deadline, assign/escalate/auto-escalate lifecycle + audit,
close preserving resolution remarks, severity-threshold config validation,
machine-health legacy-NG + missing-checkpoint-data handling, exact
weights/bands, health trend history, shift timezone validation, handover
PDF DEMO labelling, single-NG warning, combined change types, and
configurable detection window/threshold effect.

Synthetic DEMO data in the isolated test DB only. Each test uses its own
machine/checkpoint combination; config mutations are restored.
"""
import re
import uuid
import zlib
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_quality_intelligence import (alerts_for, make_inspection,
                                             run_detection, seed_ng, _db,
                                             _machine_id)


def _alert(client, tokens, machine, checkpoint):
    rows = [a for a in alerts_for(client, tokens, machine, checkpoint,
                                  scope="MACHINE")
            if a["status"] in ("OPEN", "ACKNOWLEDGED", "ESCALATED")]
    assert len(rows) == 1, rows
    return rows[0]


def _act(client, tokens, alert_id, action, who="qe01", **body):
    return client.post(f"/api/v1/intelligence/alerts/{alert_id}/{action}",
                       headers=auth(tokens, who), json=body)


# ---------------- alerts: severity, deadline, lifecycle ----------------
def test_severity_boundaries_deadline_and_responsible_role(client, tokens):
    seed_ng("MLD-01", "CP-01", 3)   # LOW boundary (DEMO LOW>=3)
    seed_ng("MLD-02", "CP-01", 6)   # HIGH boundary (HIGH>=6)
    seed_ng("MLD-03", "CP-01", 9)   # CRITICAL boundary (CRITICAL>=9)
    run_detection(client, tokens)
    low = _alert(client, tokens, "MLD-01", "CP-01")
    high = _alert(client, tokens, "MLD-02", "CP-01")
    crit = _alert(client, tokens, "MLD-03", "CP-01")
    assert (low["severity"], high["severity"], crit["severity"]) == \
        ("LOW", "HIGH", "CRITICAL")
    for alert in (low, high, crit):
        assert alert["responsible_role"] == "QUALITY_ENGINEER"
        assert alert["responsible_user_id"] is None
        window_end = datetime.fromisoformat(
            alert["window_end"].replace("Z", "+00:00"))
        deadline = datetime.fromisoformat(
            alert["escalation_deadline"].replace("Z", "+00:00"))
        # DEMO escalation_hours=4 from window end.
        assert deadline - window_end == timedelta(hours=4)


def test_assign_escalate_acknowledge_lifecycle_audit_and_notify(client, tokens):
    seed_ng("MLD-04", "CP-02", 3)
    run_detection(client, tokens)
    alert = _alert(client, tokens, "MLD-04", "CP-02")
    qe_id = tokens["qe01"]["user"]["id"]
    # Assign to a nonexistent user is rejected.
    r = _act(client, tokens, alert["id"], "assign",
             responsible_user_id=str(uuid.uuid4()))
    assert r.status_code == 422, r.text
    # Assign to QE: responsible person recorded, audited, notified.
    r = _act(client, tokens, alert["id"], "assign",
             responsible_user_id=qe_id, remarks="taking this one")
    assert r.status_code == 200, r.text
    assert r.json()["responsible_user_id"] == qe_id
    assert r.json()["status"] == "OPEN"  # assign does not change status
    from app import models
    db = _db()
    try:
        actions = [a.action for a in db.query(models.AuditLog).filter(
            models.AuditLog.entity_id == uuid.UUID(alert["id"])).all()]
    finally:
        db.close()
    assert "REPEAT_DEFECT_ALERT_ASSIGN" in actions, actions
    notes = client.get("/api/v1/notifications?limit=100",
                       headers=auth(tokens, "qe01")).json()["data"]
    assert any(n["type"] == "REPEAT_DEFECT_ASSIGNED"
               and n["entity_id"] == alert["id"] for n in notes)
    # Escalate, then acknowledge from ESCALATED.
    r = _act(client, tokens, alert["id"], "escalate", remarks="needs QM")
    assert r.status_code == 200 and r.json()["status"] == "ESCALATED", r.text
    assert r.json()["escalated_at"]
    # Double-escalate is an invalid transition.
    assert _act(client, tokens, alert["id"], "escalate").status_code == 409
    r = _act(client, tokens, alert["id"], "acknowledge", who="qm01")
    assert r.status_code == 200 and r.json()["status"] == "ACKNOWLEDGED", r.text
    assert r.json()["acknowledged_at"]
    # Resolve, then assign must be refused.
    r = _act(client, tokens, alert["id"], "resolve", remarks="fixed")
    assert r.status_code == 200, r.text
    assert _act(client, tokens, alert["id"], "assign",
                responsible_user_id=qe_id).status_code == 409


def test_auto_escalate_overdue_alert_once(client, tokens):
    seed_ng("MLD-05", "CP-03", 3)
    run_detection(client, tokens)
    alert = _alert(client, tokens, "MLD-05", "CP-03")
    from app.intelligence import models as im
    db = _db()
    try:
        row = db.query(im.RepeatDefectAlert).filter_by(
            id=uuid.UUID(alert["id"])).first()
        row.escalation_deadline = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    finally:
        db.close()
    r = client.post("/api/v1/intelligence/alerts/escalate-overdue",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert alert["id"] in {a["id"] for a in r.json()["auto_escalated"]}
    after = _alert(client, tokens, "MLD-05", "CP-03")
    assert after["status"] == "ESCALATED" and after["escalated_at"]
    # Second run does not re-escalate the same alert.
    r = client.post("/api/v1/intelligence/alerts/escalate-overdue",
                    headers=auth(tokens, "qe01"))
    assert alert["id"] not in {a["id"] for a in r.json()["auto_escalated"]}
    # QM was notified about the escalation.
    notes = client.get("/api/v1/notifications?limit=100",
                       headers=auth(tokens, "qm01")).json()["data"]
    assert any(n["type"] == "REPEAT_DEFECT_ESCALATED"
               and n["entity_id"] == alert["id"] for n in notes)


def test_close_preserves_resolution_remarks(client, tokens):
    seed_ng("MLD-06", "CP-04", 3)
    run_detection(client, tokens)
    alert = _alert(client, tokens, "MLD-06", "CP-04")
    r = _act(client, tokens, alert["id"], "resolve",
             remarks="root cause: worn fixture, replaced")
    assert r.status_code == 200, r.text
    r = _act(client, tokens, alert["id"], "close", who="qm01",
             remarks="verified on line, closing")
    assert r.status_code == 200 and r.json()["status"] == "CLOSED", r.text
    # Closing must not erase why the defect was resolved.
    assert r.json()["resolution_remarks"] == "root cause: worn fixture, replaced"
    detail = client.get(f"/api/v1/intelligence/alerts/{alert['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["resolution_remarks"] == "root cause: worn fixture, replaced"
    assert any(a["action"] == "CLOSE" and a["remarks"] == "verified on line, closing"
               for a in detail["acknowledgements"])


def _alert_config_body(client, tokens):
    cfg = client.get("/api/v1/intelligence/alert-config",
                     headers=auth(tokens, "qm01")).json()
    body = {k: cfg[k] for k in ("min_repeat_count", "window_hours",
                                "severity_thresholds", "escalation_hours",
                                "surge_multiplier", "surge_min_count",
                                "area_detection_enabled", "responsible_role")}
    return cfg, body


def test_severity_threshold_config_validation(client, tokens):
    cfg, body = _alert_config_body(client, tokens)
    # Non-monotonic thresholds would label 9 NGs as LOW — must be rejected.
    bad = {**body, "severity_thresholds":
           {"LOW": 9, "MEDIUM": 3, "HIGH": 6, "CRITICAL": 4}}
    r = client.put("/api/v1/intelligence/alert-config",
                   headers=auth(tokens, "qm01"), json=bad)
    assert r.status_code == 422, r.text
    # Equal thresholds are ambiguous — rejected.
    bad = {**body, "severity_thresholds":
           {"LOW": 3, "MEDIUM": 3, "HIGH": 6, "CRITICAL": 9}}
    r = client.put("/api/v1/intelligence/alert-config",
                   headers=auth(tokens, "qm01"), json=bad)
    assert r.status_code == 422, r.text
    # Partial thresholds (missing severities) — rejected.
    bad = {**body, "severity_thresholds": {"CRITICAL": 2}}
    r = client.put("/api/v1/intelligence/alert-config",
                   headers=auth(tokens, "qm01"), json=bad)
    assert r.status_code == 422, r.text
    # Active config is untouched by the rejected writes.
    after = client.get("/api/v1/intelligence/alert-config",
                       headers=auth(tokens, "qm01")).json()
    assert after["version"] == cfg["version"]
    assert after["severity_thresholds"] == cfg["severity_thresholds"]


def test_configurable_window_and_threshold_take_effect(client, tokens):
    cfg, body = _alert_config_body(client, tokens)
    # 2 NGs 30 minutes ago: below DEMO min_repeat_count=3.
    seed_ng("MLD-11", "CP-07", 2,
            when=datetime.now(timezone.utc) - timedelta(minutes=30))
    run_detection(client, tokens)
    assert alerts_for(client, tokens, "MLD-11", "CP-07", scope="MACHINE") == []
    try:
        r = client.put("/api/v1/intelligence/alert-config",
                       headers=auth(tokens, "qm01"),
                       json={**body, "min_repeat_count": 2, "window_hours": 1,
                             "note": "gap test: tighter window/threshold"})
        assert r.status_code == 200, r.text
        run_detection(client, tokens)
        rows = alerts_for(client, tokens, "MLD-11", "CP-07", scope="MACHINE")
        assert len(rows) == 1 and rows[0]["repeat_count"] == 2
        assert rows[0]["window_hours"] == 1
        assert rows[0]["threshold_count"] == 2
    finally:
        r = client.put("/api/v1/intelligence/alert-config",
                       headers=auth(tokens, "qm01"),
                       json={**body, "note": "restored after gap test"})
        assert r.status_code == 200, r.text


# ---------------- machine health ----------------
def test_health_counts_legacy_unset_ng_rows(client, tokens):
    """result_value='NG' with verdict UNSET (legacy/demo rows) must count
    in health exactly as it counts in defect detection — never EXCELLENT."""
    from app import models
    db = _db()
    try:
        now = datetime.now(timezone.utc)
        for i in range(5):
            insp = make_inspection(db, "MLD-07", ["CP-05"],
                                   now - timedelta(hours=i + 1),
                                   status="APPROVED")
            for row in insp.checkpoint_results:
                row.verdict = "UNSET"  # result_value stays "NG"
        db.commit()
    finally:
        db.close()
    machine_id = _machine_id(client, tokens, "MLD-07")
    r = client.get(f"/api/v1/intelligence/machine-health/{machine_id}"
                   "?period_type=WEEKLY", headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["data_sufficiency"] == "SUFFICIENT"
    assert data["components"]["repeat_defect_frequency"]["ng_total"] == 5
    assert data["components"]["repeat_defect_frequency"]["repeat_events"] == 4
    assert data["components"]["ng_checkpoint_severity"][
        "distinct_ng_checkpoints"] == 1
    assert data["score"] < 100 and data["category"] != "EXCELLENT"
    assert any("CP-05" in line for line in data["explanation"])


def test_health_missing_checkpoint_data_never_healthy(client, tokens):
    now = datetime.now(timezone.utc)
    # 5 submitted inspections but ZERO checkpoint results: no evidence.
    db = _db()
    try:
        for i in range(5):
            make_inspection(db, "MLD-08", [], now - timedelta(hours=i + 1),
                            status="APPROVED")
        # Partial data: 5 inspections, only 2 with answered checkpoints.
        for i in range(5):
            insp = make_inspection(db, "MLD-09", ["CP-06"] if i < 2 else [],
                                   now - timedelta(hours=i + 1),
                                   status="APPROVED")
            for row in insp.checkpoint_results:
                row.verdict, row.result_value = "PASS", "OK"
        db.commit()
    finally:
        db.close()
    for code in ("MLD-08", "MLD-09"):
        machine_id = _machine_id(client, tokens, code)
        r = client.get(f"/api/v1/intelligence/machine-health/{machine_id}"
                       "?period_type=WEEKLY", headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["score"] is None, (code, data)
        assert data["category"] == "INSUFFICIENT_DATA", (code, data)
        assert data["data_sufficiency"] == "INSUFFICIENT"


def test_health_exact_weights_and_band_boundaries(client, tokens):
    cfg = client.get("/api/v1/intelligence/health-config",
                     headers=auth(tokens, "qm01")).json()
    assert cfg["weights"] == {"rejection_rate": 0.40,
                              "repeat_defect_frequency": 0.30,
                              "ng_checkpoint_severity": 0.20,
                              "unresolved_alerts": 0.10}
    from app.intelligence.common import DEMO_HEALTH_BANDS
    from app.intelligence.machine_health import category_for_score
    from app.intelligence import models as im
    demo_cfg = im.HealthScoreConfig(bands=list(DEMO_HEALTH_BANDS))
    expected = [(100, "EXCELLENT"), (90, "EXCELLENT"), (89.99, "GOOD"),
                (75, "GOOD"), (74.99, "NEEDS_ATTENTION"),
                (60, "NEEDS_ATTENTION"), (59.99, "POOR"), (40, "POOR"),
                (39.99, "CRITICAL"), (0, "CRITICAL")]
    for score, category in expected:
        assert category_for_score(demo_cfg, score) == category, score


def test_health_trend_history_records_worsening(client, tokens):
    now = datetime.now(timezone.utc)
    db = _db()
    try:
        for i in range(5):
            insp = make_inspection(db, "MLD-10", ["CP-08"],
                                   now - timedelta(hours=i + 2),
                                   status="APPROVED")
            for row in insp.checkpoint_results:
                row.verdict, row.result_value = "PASS", "OK"
        db.commit()
    finally:
        db.close()
    machine_id = _machine_id(client, tokens, "MLD-10")
    url = (f"/api/v1/intelligence/machine-health/{machine_id}"
           "?period_type=WEEKLY")
    first = client.get(url, headers=auth(tokens, "qe01")).json()
    assert first["score"] == 100.0 and first["category"] == "EXCELLENT"
    # Machine deteriorates: 5 rejected inspections, same checkpoint NG.
    db = _db()
    try:
        for i in range(5):
            make_inspection(db, "MLD-10", ["CP-08"],
                            now - timedelta(minutes=30 + i),
                            status="REJECTED")
        db.commit()
    finally:
        db.close()
    second = client.get(url, headers=auth(tokens, "qe01")).json()
    assert second["score"] < first["score"]
    assert any("CP-08" in line for line in second["explanation"])
    history = client.get(
        f"/api/v1/intelligence/machine-health/{machine_id}/history",
        headers=auth(tokens, "qe01")).json()
    scores = [h["score"] for h in history if h["period_type"] == "WEEKLY"]
    assert 100.0 in scores and second["score"] in scores
    assert all(h["recorded_at"] for h in history)


# ---------------- shift handover ----------------
def test_shift_patch_rejects_invalid_timezone(client, tokens):
    shifts = client.get("/api/v1/intelligence/shifts",
                        headers=auth(tokens, "qe01")).json()
    area_id = shifts[0]["area_id"]
    r = client.post("/api/v1/intelligence/shifts",
                    headers=auth(tokens, "qm01"),
                    json={"area_id": area_id,
                          "name": f"Gap Test Shift {uuid.uuid4().hex[:6]}",
                          "start_time": "07:00", "end_time": "15:00",
                          "timezone": "Asia/Kolkata"})
    assert r.status_code == 201, r.text
    shift = r.json()
    assert shift["is_demo"] is False  # custom timing is not DEMO-labelled
    # Invalid timezone must be rejected at write time, not crash handover.
    r = client.patch(f"/api/v1/intelligence/shifts/{shift['id']}",
                     headers=auth(tokens, "qm01"),
                     json={"timezone": "Not/AZone"})
    assert r.status_code == 422, r.text
    # Valid timezone patch works and handover generation still succeeds.
    r = client.patch(f"/api/v1/intelligence/shifts/{shift['id']}",
                     headers=auth(tokens, "qm01"),
                     json={"timezone": "Asia/Kolkata"})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "qe01"),
                    json={"shift_id": shift["id"],
                          "shift_date": "2026-12-20"})
    assert r.status_code == 200, r.text
    assert r.json()["shift_is_demo"] is False


def _pdf_text(content: bytes) -> str:
    import base64
    chunks = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", content, re.S):
        raw = match.group(1).strip()
        for decode in (lambda b: zlib.decompress(base64.a85decode(b, adobe=True)),
                       zlib.decompress):
            try:
                chunks.append(decode(raw).decode("latin-1"))
                break
            except Exception:
                continue
        else:
            chunks.append(raw.decode("latin-1", "ignore"))
    return "\n".join(chunks)


def test_handover_pdf_labels_demo_timing_and_acks(client, tokens):
    shifts = client.get("/api/v1/intelligence/shifts",
                        headers=auth(tokens, "qe01")).json()
    demo_shift = next(s for s in shifts if s["is_demo"])
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "qe01"),
                    json={"shift_id": demo_shift["id"],
                          "shift_date": "2026-12-19"})
    assert r.status_code == 200, r.text
    handover = r.json()
    assert handover["shift_is_demo"] is True
    # Duplicate generation for the same shift instance is idempotent.
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "qe01"),
                    json={"shift_id": demo_shift["id"],
                          "shift_date": "2026-12-19"})
    assert r.json()["id"] == handover["id"] and r.json()["created"] is False
    hid = handover["id"]
    if handover["status"] == "GENERATED":
        r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                        headers=auth(tokens, "qe01"),
                        json={"ack_role": "OUTGOING", "remarks": "reviewed"})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                        headers=auth(tokens, "qm01"),
                        json={"ack_role": "INCOMING", "remarks": "received"})
        assert r.status_code == 200 and r.json()["status"] == "COMPLETED", r.text
        acks = {a["ack_role"]: a for a in r.json()["acknowledgements"]}
        assert acks["OUTGOING"]["acknowledged_at"]
        assert acks["INCOMING"]["acknowledged_at"]
        assert acks["INCOMING"]["acknowledged_at"] >= \
            acks["OUTGOING"]["acknowledged_at"]
    r = client.get(f"/api/v1/intelligence/handovers/{hid}/pdf",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    text = _pdf_text(r.content)
    assert "DEMO timing" in text
    assert "OUTGOING" in text and "INCOMING" in text


# ---------------- warning + change triggers ----------------
def test_single_previous_ng_warns_without_repeat_flag(client, tokens):
    from tests.test_repeat_defect_warning_change_trigger import (
        _machine_part, checkpoint_row, make_inspection as rdw_make, warning)
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "SINGLE")
        rdw_make(db, machine, rev, ng_codes=["CP-15"],
                 submitted_at=datetime.now(timezone.utc) - timedelta(hours=30),
                 inspector="qe01", remark="single scratch observed")
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    body = warning(client, tokens, machine_id, part_id=part_id)
    # One previous NG still warns (warning_only, non-blocking) but is not
    # flagged as a repeat at the default min_repeat_count=2.
    assert body["has_warning"] is True
    assert body["warning_only"] is True and body["blocking"] is False
    row = checkpoint_row(body["machine_part_history"], "CP-15")
    assert row["ng_count"] == 1 and row["is_repeat"] is False
    assert row["last_remark"] == "single scratch observed"
    assert row["last_inspector_name"] == "Demo Quality Engineer"
    assert row["last_ng_at"]


def test_combined_change_types_only_enabled_trigger_matches(client, tokens):
    from tests.test_repeat_defect_warning_change_trigger import (
        fresh_machine_part, post_change)
    machine_id, part_id, _ = fresh_machine_part("COMBO")
    # MOULD (enabled by default) + SHIFT (disabled by default) together:
    # exactly one PENDING requirement, reason cites MOULD only.
    r, _ = post_change(client, tokens, machine_id, part_id,
                       change_types=["MOULD", "SHIFT"],
                       previous_shift="Shift A", new_shift="Shift B")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["fpa_required"] is True
    assert body["evaluation"]["matched_change_types"] == ["MOULD"]
    assert body["evaluation"]["disabled_change_types"] == ["SHIFT"]
    assert body["requirement"]["status"] == "PENDING"
    assert all("SHIFT" not in reason
               for reason in body["requirement"]["reasons"])
    rows = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                      headers=auth(tokens, "inspector01")).json()["data"]
    assert len(rows) == 1
    # OTHER alone is disabled by default and raises nothing.
    machine_id2, part_id2, _ = fresh_machine_part("OTHER")
    r, _ = post_change(client, tokens, machine_id2, part_id2,
                       change_types=["OTHER"], previous_mould=None,
                       new_mould=None, reason="miscellaneous line event")
    assert r.status_code == 201, r.text
    assert r.json()["fpa_required"] is False
    assert r.json()["requirement"] is None
