"""Advanced Quality Intelligence tests: repeat-defect detection, machine
health score, shift handover. Synthetic data in the isolated test DB only.
Each test uses its own machine/checkpoint combination so shared-DB state
from other tests cannot create false patterns."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import auth


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _fixtures(db):
    from app import models
    part = db.query(models.Part).filter_by(part_number="QI-TEST-PART").first()
    if not part:
        part = models.Part(part_number="QI-TEST-PART", name="QI synthetic test part")
        db.add(part)
        db.flush()
        db.add(models.PartRevision(part_id=part.id, revision_code="A", is_current=True))
        db.flush()
    revision = db.query(models.PartRevision).filter_by(part_id=part.id).first()
    template_version = (db.query(models.InspectionTemplateVersion)
                        .filter_by(status="PUBLISHED").first())
    inspector = db.query(models.User).filter_by(username="inspector01").first()
    return revision, template_version, inspector


def make_inspection(db, machine_code, ng_checkpoint_codes, submitted_at,
                    status="UNDER_REVIEW"):
    from app import models
    revision, template_version, inspector = _fixtures(db)
    machine = db.query(models.Machine).filter_by(code=machine_code).first()
    assert machine, machine_code
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id, template_version_id=template_version.id,
        inspector_id=inspector.id, status=status, submitted_at=submitted_at,
        inspection_number=f"QI-{uuid.uuid4().hex[:10]}")
    db.add(insp)
    db.flush()
    for code in ng_checkpoint_codes:
        cp = db.query(models.Checkpoint).filter_by(code=code).first()
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cp.id, verdict="NG",
            result_value="NG", remark="synthetic NG for intelligence tests",
            snapshot={"is_enabled": True, "label": code}))
    db.flush()
    return insp


def seed_ng(machine_code, checkpoint_code, count, when=None, status="UNDER_REVIEW"):
    db = _db()
    try:
        when = when or datetime.now(timezone.utc)
        ids = [make_inspection(db, machine_code, [checkpoint_code],
                               when - timedelta(minutes=i * 10), status=status).id
               for i in range(count)]
        db.commit()
        return ids
    finally:
        db.close()


def run_detection(client, tokens):
    r = client.post("/api/v1/intelligence/alerts/run-detection",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    return r.json()


def alerts_for(client, tokens, machine_code=None, checkpoint_code=None, scope=None):
    r = client.get("/api/v1/intelligence/alerts?limit=500",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    rows = r.json()
    if machine_code:
        rows = [a for a in rows if a["machine_code"] == machine_code]
    if checkpoint_code:
        rows = [a for a in rows if a["checkpoint_code"] == checkpoint_code]
    if scope:
        rows = [a for a in rows if a["scope"] == scope]
    return rows


# ---------------- Phase 1: repeat-defect detection ----------------
def test_repeat_ng_same_machine_checkpoint_raises_alert_and_dedupes(client, tokens):
    seed_ng("MLD-08", "CP-04", 5)  # prompt example: NG 5x within 8h
    result = run_detection(client, tokens)
    mine = [a for a in result["alerts_created"] + result["alerts_updated"]
            if a["machine_code"] == "MLD-08" and a["checkpoint_code"] == "CP-04"]
    assert len(mine) == 1
    alert = mine[0]
    assert alert["repeat_count"] == 5
    assert alert["status"] == "OPEN"
    assert alert["severity"] == "MEDIUM"  # DEMO thresholds: MEDIUM>=4, HIGH>=6
    assert alert["responsible_role"] == "QUALITY_ENGINEER"
    assert alert["escalation_deadline"]
    # Re-running detection must not create a duplicate unresolved alert.
    run_detection(client, tokens)
    open_alerts = [a for a in alerts_for(client, tokens, "MLD-08", "CP-04")
                   if a["status"] in ("OPEN", "ACKNOWLEDGED", "ESCALATED")]
    assert len(open_alerts) == 1
    # QE + QM were notified (in-app; no external notifications).
    r = client.get("/api/v1/notifications?limit=100", headers=auth(tokens, "qm01"))
    assert any(n["type"] == "REPEAT_DEFECT_ALERT" for n in r.json()["data"])


def test_different_checkpoints_same_machine_separate_alerts(client, tokens):
    seed_ng("MLD-09", "CP-04", 3)
    seed_ng("MLD-09", "CP-07", 3)
    run_detection(client, tokens)
    rows = [a for a in alerts_for(client, tokens, "MLD-09", scope="MACHINE")
            if a["status"] == "OPEN"]
    assert {a["checkpoint_code"] for a in rows} == {"CP-04", "CP-07"}


def test_same_checkpoint_different_machines_separate_alerts(client, tokens):
    seed_ng("MLD-10", "CP-05", 3)
    seed_ng("MLD-11", "CP-05", 3)
    run_detection(client, tokens)
    rows = [a for a in alerts_for(client, tokens, checkpoint_code="CP-05", scope="MACHINE")
            if a["machine_code"] in ("MLD-10", "MLD-11") and a["status"] == "OPEN"]
    assert {a["machine_code"] for a in rows} == {"MLD-10", "MLD-11"}


def test_below_threshold_and_outside_window_no_alert(client, tokens):
    seed_ng("MLD-12", "CP-06", 2)  # below DEMO min_repeat_count=3
    old = datetime.now(timezone.utc) - timedelta(hours=30)
    seed_ng("MLD-12", "CP-08", 4, when=old)  # outside 8h window
    run_detection(client, tokens)
    assert alerts_for(client, tokens, "MLD-12", scope="MACHINE") == []


def test_area_wise_detection_across_machines(client, tokens):
    seed_ng("ASM-01", "CP-09", 2)
    seed_ng("ASM-02", "CP-09", 2)
    run_detection(client, tokens)
    area_alerts = [a for a in alerts_for(client, tokens, checkpoint_code="CP-09", scope="AREA")
                   if a["status"] == "OPEN"]
    assert len(area_alerts) == 1
    assert area_alerts[0]["repeat_count"] == 4
    assert area_alerts[0]["machine_code"] is None
    # Neither machine alone reached the threshold.
    assert alerts_for(client, tokens, "ASM-01", "CP-09", scope="MACHINE") == []


def test_alert_lifecycle_rbac_remarks_and_recurrence(client, tokens):
    seed_ng("MLD-13", "CP-10", 3)
    run_detection(client, tokens)
    alert = alerts_for(client, tokens, "MLD-13", "CP-10")[0]
    # Inspector cannot transition alerts.
    r = client.post(f"/api/v1/intelligence/alerts/{alert['id']}/acknowledge",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 403, r.text
    # QE acknowledges.
    r = client.post(f"/api/v1/intelligence/alerts/{alert['id']}/acknowledge",
                    headers=auth(tokens, "qe01"), json={"remarks": "looking into it"})
    assert r.status_code == 200 and r.json()["status"] == "ACKNOWLEDGED", r.text
    # Resolve without remarks is rejected.
    r = client.post(f"/api/v1/intelligence/alerts/{alert['id']}/resolve",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 422, r.text
    r = client.post(f"/api/v1/intelligence/alerts/{alert['id']}/resolve",
                    headers=auth(tokens, "qe01"),
                    json={"remarks": "fixture cleaned, verified OK"})
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED", r.text
    assert r.json()["resolved_at"] and r.json()["resolution_remarks"]
    r = client.post(f"/api/v1/intelligence/alerts/{alert['id']}/close",
                    headers=auth(tokens, "qm01"), json={"remarks": "closed by QM"})
    assert r.status_code == 200 and r.json()["status"] == "CLOSED", r.text
    assert r.json()["closed_at"]
    # Closed alert cannot be acknowledged again.
    r = client.post(f"/api/v1/intelligence/alerts/{alert['id']}/acknowledge",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409, r.text
    # A genuine recurrence after closure raises a fresh alert.
    seed_ng("MLD-13", "CP-10", 1)
    run_detection(client, tokens)
    open_alerts = [a for a in alerts_for(client, tokens, "MLD-13", "CP-10")
                   if a["status"] == "OPEN"]
    assert len(open_alerts) == 1 and open_alerts[0]["id"] != alert["id"]


def test_duplicate_open_alert_blocked_by_db_constraint(client, tokens):
    """Concurrency guard: two racing detection runs cannot both insert an
    unresolved alert for the same pattern (unique open_pattern_key)."""
    from app.intelligence import models as im
    seed_ng("MLD-14", "CP-11", 3)
    run_detection(client, tokens)
    db = _db()
    try:
        existing = (db.query(im.RepeatDefectAlert)
                    .filter(im.RepeatDefectAlert.open_pattern_key.isnot(None))
                    .order_by(im.RepeatDefectAlert.created_at.desc()).first())
        clone = im.RepeatDefectAlert(
            pattern_id=existing.pattern_id,
            open_pattern_key=existing.open_pattern_key, scope=existing.scope,
            machine_id=existing.machine_id, area_id=existing.area_id,
            checkpoint_id=existing.checkpoint_id, severity="LOW", status="OPEN",
            repeat_count=3, threshold_count=3, window_hours=8,
            window_start=existing.window_start, window_end=existing.window_end,
            config_version=existing.config_version)
        db.add(clone)
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
    finally:
        db.close()


def test_superseded_inspection_not_double_counted(client, tokens):
    from app import models
    db = _db()
    try:
        now = datetime.now(timezone.utc)
        originals = [make_inspection(db, "MLD-15", ["CP-12"], now - timedelta(minutes=i * 5))
                     for i in range(3)]
        qe = db.query(models.User).filter_by(username="qe01").first()
        for original in originals[:2]:
            superseding = make_inspection(db, "MLD-15", [], now, status="APPROVED")
            db.add(models.InspectionRevision(
                inspection_id=original.id, superseding_inspection_id=superseding.id,
                revision_number=2, requested_by=qe.id,
                reason="synthetic revision", status="COMPLETED"))
        db.commit()
    finally:
        db.close()
    run_detection(client, tokens)
    # Only 1 non-superseded NG remains -> below threshold, no alert.
    assert alerts_for(client, tokens, "MLD-15", "CP-12", scope="MACHINE") == []


def test_surge_detection_with_configured_thresholds(client, tokens):
    # Configure: repeat threshold 5, surge min 3 at 2x previous window.
    cfg = client.get("/api/v1/intelligence/alert-config",
                     headers=auth(tokens, "qm01")).json()
    body = {k: cfg[k] for k in ("min_repeat_count", "window_hours",
                                "severity_thresholds", "escalation_hours",
                                "surge_multiplier", "surge_min_count",
                                "area_detection_enabled", "responsible_role")}
    # Admin is QI view-only and cannot configure (QE/QM configure).
    r = client.put("/api/v1/intelligence/alert-config",
                   headers=auth(tokens, "admin"), json=body)
    assert r.status_code == 403, r.text
    body.update({"min_repeat_count": 5, "surge_min_count": 3,
                 "surge_multiplier": 2.0, "note": "test surge config"})
    r = client.put("/api/v1/intelligence/alert-config",
                   headers=auth(tokens, "qm01"), json=body)
    assert r.status_code == 200 and r.json()["version"] == cfg["version"] + 1, r.text
    try:
        now = datetime.now(timezone.utc)
        # Previous window (8-16h ago): 2 NG. Current window: 4 NG (<5 repeat
        # threshold, but 2x surge) -> SURGE alert.
        seed_ng("MLD-16", "CP-13", 2, when=now - timedelta(hours=10))
        seed_ng("MLD-16", "CP-13", 4, when=now)
        run_detection(client, tokens)
        rows = alerts_for(client, tokens, "MLD-16", "CP-13", scope="MACHINE")
        assert len(rows) == 1 and rows[0]["trigger"] == "SURGE", rows
    finally:
        body.update({"min_repeat_count": 3, "note": "restored DEMO thresholds"})
        r = client.put("/api/v1/intelligence/alert-config",
                       headers=auth(tokens, "qm01"), json=body)
        assert r.status_code == 200, r.text


def test_dashboard_analytics_match_database(client, tokens):
    from app.intelligence import models as im
    run_detection(client, tokens)
    r = client.get("/api/v1/intelligence/dashboard?days=7",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    data = r.json()
    db = _db()
    try:
        open_count = (db.query(im.RepeatDefectAlert)
                      .filter(im.RepeatDefectAlert.status.in_(im.OPEN_ALERT_STATUSES))
                      .count())
    finally:
        db.close()
    assert data["active_alerts"] == open_count
    assert sum(data["alerts_by_severity"].values()) == open_count
    assert any(row["checkpoint_code"] == "CP-04"
               for row in data["most_frequent_ng_checkpoints"])
    assert len(data["historical_trends"]) == 7


# ---------------- Phase 2: machine health score ----------------
def _machine_id(client, tokens, code):
    r = client.get("/api/v1/machines?page_size=200", headers=auth(tokens, "qe01"))
    rows = r.json()["data"] if isinstance(r.json(), dict) else r.json()
    return next(m["id"] for m in rows if m["code"] == code)


def test_machine_health_score_calculation_and_explanation(client, tokens):
    now = datetime.now(timezone.utc)
    # MLD-20: 10 submitted, 2 rejected, CP-14 NG x4 (repeat), CP-15 NG x1.
    db = _db()
    try:
        for i in range(10):
            ng = []
            if i < 4:
                ng.append("CP-14")
            if i == 4:
                ng.append("CP-15")
            make_inspection(db, "MLD-20", ng, now - timedelta(hours=i),
                            status="REJECTED" if i < 2 else "APPROVED")
        db.commit()
    finally:
        db.close()
    machine_id = _machine_id(client, tokens, "MLD-20")
    r = client.get(f"/api/v1/intelligence/machine-health/{machine_id}?period_type=WEEKLY",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["data_sufficiency"] == "SUFFICIENT"
    assert data["inspection_count"] >= 10
    assert 0 <= data["score"] <= 100
    assert data["category"] in ("EXCELLENT", "GOOD", "NEEDS_ATTENTION", "POOR", "CRITICAL")
    components = data["components"]
    assert set(components) == {"rejection_rate", "repeat_defect_frequency",
                               "ng_checkpoint_severity", "unresolved_alerts"}
    expected = round(sum(c["score"] * c["weight"] for c in components.values())
                     / sum(c["weight"] for c in components.values()), 2)
    assert data["score"] == expected
    assert any("CP-14" in line for line in data["explanation"])
    assert "not a certified predictive" in data["disclaimer"]
    # History recorded for the computation.
    r = client.get(f"/api/v1/intelligence/machine-health/{machine_id}/history",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200 and len(r.json()) >= 1


def test_machine_health_insufficient_data_never_healthy(client, tokens):
    seed_ng("MLD-21", "CP-16", 1, status="APPROVED")
    machine_id = _machine_id(client, tokens, "MLD-21")
    r = client.get(f"/api/v1/intelligence/machine-health/{machine_id}?period_type=DAILY",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["score"] is None
    assert data["category"] == "INSUFFICIENT_DATA"
    assert data["data_sufficiency"] == "INSUFFICIENT"


def test_machine_health_ranking_and_area_comparison(client, tokens):
    r = client.get("/api/v1/intelligence/machine-health?period_type=MONTHLY",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    ranking = r.json()["ranking"]
    assert len(ranking) >= 41
    scored = [row["score"] for row in ranking if row["score"] is not None]
    assert scored == sorted(scored, reverse=True)
    # Insufficient-data machines rank last, never as healthy.
    assert all(row["category"] == "INSUFFICIENT_DATA"
               for row in ranking[len(scored):])
    r = client.get("/api/v1/intelligence/machine-health/areas/comparison?period_type=WEEKLY",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    areas = {a["area_code"]: a for a in r.json()["areas"]}
    assert areas["MOULDING"]["machines"] == 29
    assert areas["ASSEMBLY_ONLINE"]["machines"] == 7
    assert areas["FIREWALL"]["machines"] == 5


def test_health_config_versioned_and_validated(client, tokens):
    cfg = client.get("/api/v1/intelligence/health-config",
                     headers=auth(tokens, "qm01")).json()
    bad = {"weights": {"rejection_rate": 0.9, "repeat_defect_frequency": 0.3,
                       "ng_checkpoint_severity": 0.2, "unresolved_alerts": 0.1},
           "bands": cfg["bands"], "min_inspections": 5}
    r = client.put("/api/v1/intelligence/health-config",
                   headers=auth(tokens, "qm01"), json=bad)
    assert r.status_code == 422, r.text  # weights must sum to 1.0
    r = client.put("/api/v1/intelligence/health-config",
                   headers=auth(tokens, "admin"),
                   json={"weights": cfg["weights"], "bands": cfg["bands"],
                         "min_inspections": 5})
    assert r.status_code == 403, r.text
    r = client.put("/api/v1/intelligence/health-config",
                   headers=auth(tokens, "qm01"),
                   json={"weights": cfg["weights"], "bands": cfg["bands"],
                         "min_inspections": cfg["min_inspections"],
                         "note": "re-published proposed model"})
    assert r.status_code == 200 and r.json()["version"] == cfg["version"] + 1, r.text


# ---------------- Phase 3: shift handover ----------------
def test_shift_period_overnight_and_dst():
    from datetime import date
    from app.intelligence.common import shift_period
    from app.intelligence.models import ProductionShift
    overnight = ProductionShift(name="C", start_time="22:00", end_time="06:00",
                                timezone="Asia/Kolkata")
    start, end = shift_period(overnight, date(2026, 12, 26))
    assert start.hour == 16 and start.minute == 30  # 22:00 IST = 16:30 UTC
    assert end.day == 27 and end.hour == 0 and end.minute == 30
    # DST spring-forward in America/New_York: 01:00-03:00 wall = 1 real hour.
    dst_shift = ProductionShift(name="DST", start_time="01:00", end_time="03:00",
                                timezone="America/New_York")
    start, end = shift_period(dst_shift, date(2026, 3, 8))
    assert (end - start) == timedelta(hours=1)


def test_handover_generation_ack_workflow_and_pdf(client, tokens):
    from zoneinfo import ZoneInfo
    # DEMO shifts are seeded and clearly marked.
    r = client.get("/api/v1/intelligence/shifts", headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    shifts = r.json()
    assert shifts and all(s["is_demo"] for s in shifts if "DEMO" in s["name"])
    moulding_shift = next(s for s in shifts if s["area_code"] == "MOULDING")
    # Inspector cannot generate handovers.
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "inspector01"),
                    json={"shift_id": moulding_shift["id"]})
    assert r.status_code == 403, r.text
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "qe01"),
                    json={"shift_id": moulding_shift["id"]})
    assert r.status_code == 200, r.text
    handover = r.json()
    assert handover["status"] == "GENERATED"
    summary = handover["summary"]
    for key in ("total_inspections", "approved", "rejected", "pending",
                "under_review", "ng_checkpoint_summary",
                "repeat_defect_alerts_open", "machines_requiring_attention",
                "unresolved_quality_issues", "pending_quality_reviews",
                "open_escalations"):
        assert key in summary, key
    # Summary total cross-checked against DB for the same period/area.
    from app import models
    db = _db()
    try:
        start = datetime.fromisoformat(handover["period_start"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(handover["period_end"].replace("Z", "+00:00"))
        expected = (db.query(models.Inspection)
                    .filter(models.Inspection.area_id == uuid.UUID(handover["area_id"]),
                            models.Inspection.submitted_at.isnot(None),
                            models.Inspection.submitted_at >= start,
                            models.Inspection.submitted_at < end,
                            models.Inspection.status != "DRAFT").count())
    finally:
        db.close()
    assert summary["total_inspections"] <= expected  # superseded excluded
    # Duplicate generation returns the same record, created=False.
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "qe01"),
                    json={"shift_id": moulding_shift["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == handover["id"] and r.json()["created"] is False
    hid = handover["id"]
    # Incoming before outgoing -> 409.
    r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qm01"), json={"ack_role": "INCOMING"})
    assert r.status_code == 409, r.text
    # Outgoing review by QE.
    r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qe01"),
                    json={"ack_role": "OUTGOING", "remarks": "reviewed"})
    assert r.status_code == 200 and r.json()["status"] == "OUTGOING_REVIEWED", r.text
    # Same user cannot also acknowledge as incoming.
    r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qe01"), json={"ack_role": "INCOMING"})
    assert r.status_code == 422, r.text
    # Incoming acknowledgement by QM completes the handover.
    r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qm01"),
                    json={"ack_role": "INCOMING", "remarks": "received"})
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED", r.text
    acks = r.json()["acknowledgements"]
    assert {a["ack_role"] for a in acks} == {"OUTGOING", "INCOMING"}
    assert all(a["acknowledged_at"] for a in acks)
    # Second acknowledgement of same role -> 409.
    r = client.post(f"/api/v1/intelligence/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qm01"), json={"ack_role": "INCOMING"})
    assert r.status_code == 409, r.text
    # PDF export.
    r = client.get(f"/api/v1/intelligence/handovers/{hid}/pdf",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200 and r.content.startswith(b"%PDF"), r.text[:200]
    assert ZoneInfo("Asia/Kolkata") is not None


def test_handover_generate_due_all_areas_idempotent(client, tokens):
    r = client.post("/api/v1/intelligence/handovers/generate-due",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    generated = r.json()["generated"]
    assert len(generated) >= 9  # 3 areas x 3 DEMO shifts (+ any configured)
    r2 = client.post("/api/v1/intelligence/handovers/generate-due",
                     headers=auth(tokens, "qe01"))
    assert all(not g["created"] for g in r2.json()["generated"])
    assert {g["handover_id"] for g in generated} == \
        {g["handover_id"] for g in r2.json()["generated"]}


def test_intelligence_rbac_and_auth(client, tokens):
    r = client.get("/api/v1/intelligence/alerts")
    assert r.status_code == 401, r.text
    r = client.post("/api/v1/intelligence/alerts/run-detection",
                    headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
    # Matrix QI No for Inspector: no hub/alerts/defect-history (the
    # operational repeat-defect warning is a separate permission).
    r = client.get("/api/v1/intelligence/alerts",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
    r = client.get("/api/v1/intelligence/defect-history?checkpoint_code=CP-04",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
    # Admin QI View: reads allowed, manage/configure denied.
    assert client.get("/api/v1/intelligence/alerts",
                      headers=auth(tokens, "admin")).status_code == 200
    assert client.post("/api/v1/intelligence/alerts/run-detection",
                       headers=auth(tokens, "admin")).status_code == 403


def test_ng_result_with_unset_verdict_still_detected(client, tokens):
    """Legacy/demo-seeded rows may carry result_value='NG' with verdict
    never persisted (UNSET). Detection must not be blind to them."""
    from app import models
    db = _db()
    try:
        now = datetime.now(timezone.utc)
        for i in range(3):
            insp = make_inspection(db, "MLD-17", ["CP-18"],
                                   now - timedelta(minutes=i * 5))
            for row in insp.checkpoint_results:
                row.verdict = "UNSET"  # result_value stays "NG"
        db.commit()
    finally:
        db.close()
    run_detection(client, tokens)
    rows = alerts_for(client, tokens, "MLD-17", "CP-18", scope="MACHINE")
    assert len(rows) == 1 and rows[0]["repeat_count"] == 3
