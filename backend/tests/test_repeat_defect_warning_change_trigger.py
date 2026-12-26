"""Repeat-defect warning + change-trigger FPA tests.

Synthetic data in the isolated test DB only. Each test creates its own
machine/part (unique codes) so shared-DB state from other suites cannot
create false history, and most NG history is seeded >8h ago so the
intelligence detection window of other tests is unaffected.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _machine_part(db, tag):
    """Fresh machine (Firewall area) + part + revision, unique per test."""
    from app import models
    suffix = uuid.uuid4().hex[:8]
    area = db.query(models.ProductionArea).filter_by(code="FIREWALL").first()
    machine = models.Machine(area_id=area.id, code=f"RDW-{tag}-{suffix}",
                             name=f"RDW test machine {tag}")
    db.add(machine)
    part = models.Part(part_number=f"RDW-PART-{tag}-{suffix}",
                       name="RDW synthetic test part")
    db.add(part)
    db.flush()
    revision = models.PartRevision(part_id=part.id, revision_code="A",
                                   is_current=True)
    db.add(revision)
    db.flush()
    return machine, part, revision


def _template_version(db):
    from app import models
    return (db.query(models.InspectionTemplateVersion)
            .filter_by(status="PUBLISHED").first())


def _user(db, username):
    from app import models
    return db.query(models.User).filter_by(username=username).first()


def make_inspection(db, machine, revision, *, ng_codes=(), ok_codes=(),
                    submitted_at=None, status="UNDER_REVIEW",
                    inspector="inspector01", remark="synthetic NG remark",
                    photo_checkpoint=None):
    from app import models
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id,
        template_version_id=_template_version(db).id,
        inspector_id=_user(db, inspector).id, status=status,
        submitted_at=submitted_at,
        inspection_number=f"RDW-{uuid.uuid4().hex[:10]}")
    db.add(insp)
    db.flush()
    for code in ng_codes:
        cp = db.query(models.Checkpoint).filter_by(code=code).first()
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cp.id, verdict="NG",
            result_value="NG", remark=remark,
            snapshot={"is_enabled": True, "label": f"Checkpoint {code}"}))
        if photo_checkpoint == code:
            db.add(models.InspectionPhoto(
                inspection_id=insp.id, checkpoint_id=cp.id,
                photo_type="CHECKPOINT", object_key=f"rdw/{uuid.uuid4().hex}.jpg",
                content_type="image/jpeg", size_bytes=123,
                upload_status="READY", caption="NG evidence"))
    for code in ok_codes:
        cp = db.query(models.Checkpoint).filter_by(code=code).first()
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cp.id, verdict="PASS",
            result_value="OK", snapshot={"is_enabled": True, "label": code}))
    db.flush()
    return insp


def warning(client, tokens, machine_id, who="inspector01", **params):
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    r = client.get(f"/api/v1/machines/{machine_id}/repeat-defects"
                   + (f"?{qs}" if qs else ""), headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()


def checkpoint_row(scope, code):
    rows = [c for c in scope["checkpoints"] if c["checkpoint_code"] == code]
    assert len(rows) == 1, scope
    return rows[0]


# ---------------- Feature 1: repeat-defect warning ----------------
def test_empty_history_is_graceful_and_non_blocking(client, tokens):
    db = _db()
    try:
        machine, part, _rev = _machine_part(db, "EMPTY")
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    body = warning(client, tokens, machine_id, part_id=part_id)
    assert body["has_warning"] is False
    assert body["warning_only"] is True and body["blocking"] is False
    for scope in ("machine_history", "machine_part_history", "part_history"):
        assert body[scope]["has_previous_ng"] is False
        assert body[scope]["checkpoints"] == []
        assert body[scope]["last_inspections"] == []
        assert body[scope]["inspections_considered"] == 0


def test_previous_ng_detection_multiple_repeats_and_details(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "REPEAT")
        base = NOW() - timedelta(hours=30)
        for i in range(3):
            make_inspection(db, machine, rev, ng_codes=["CP-15"],
                            submitted_at=base - timedelta(hours=i * 5),
                            inspector="qe01",
                            remark=f"flash on edge #{i}",
                            photo_checkpoint="CP-15" if i == 0 else None)
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    body = warning(client, tokens, machine_id, part_id=part_id)
    assert body["has_warning"] is True
    row = checkpoint_row(body["machine_part_history"], "CP-15")
    assert row["ng_count"] == 3
    assert row["is_repeat"] is True  # default min_repeat_count=2
    assert row["consecutive_ng"] == 3
    assert row["frequency"] == 1.0
    assert row["last_remark"] == "flash on edge #0"
    assert row["last_inspector_name"] == "Demo Quality Engineer"
    assert row["last_ng_at"]
    assert row["resolution_state"] == "UNDER_REVIEW"
    assert len(row["occurrences"]) == 3
    # Photo identity is redacted for a non-owner inspector; count remains.
    latest = row["occurrences"][0]
    assert latest["photo_count"] == 1
    assert latest["photos"] == [] and latest["photos_redacted"] is True
    # QE (reviewer) may see photo metadata, never object keys.
    qe_body = warning(client, tokens, machine_id, who="qe01", part_id=part_id)
    qe_latest = checkpoint_row(qe_body["machine_part_history"], "CP-15")["occurrences"][0]
    assert len(qe_latest["photos"]) == 1
    assert "object_key" not in qe_latest["photos"][0]
    # Last-5 list is present and newest-first.
    last = body["machine_part_history"]["last_inspections"]
    assert len(last) == 3
    assert last[0]["ng_checkpoint_codes"] == ["CP-15"]
    assert last[0]["submitted_at"] > last[1]["submitted_at"]


def test_consecutive_ng_streak_breaks_on_pass(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "STREAK")
        base = NOW() - timedelta(hours=40)
        make_inspection(db, machine, rev, ng_codes=["CP-16"], submitted_at=base)
        make_inspection(db, machine, rev, ok_codes=["CP-16"],
                        submitted_at=base - timedelta(hours=2), status="APPROVED")
        make_inspection(db, machine, rev, ng_codes=["CP-16"],
                        submitted_at=base - timedelta(hours=4))
        db.commit()
        machine_id = machine.id
    finally:
        db.close()
    body = warning(client, tokens, machine_id)
    row = checkpoint_row(body["machine_history"], "CP-16")
    assert row["ng_count"] == 2
    assert row["consecutive_ng"] == 1  # PASS in between breaks the streak
    assert body["machine_history"]["inspections_considered"] == 3
    assert body["part_history"] is None  # no part selected yet


def test_different_parts_same_machine_scopes_are_separate(client, tokens):
    db = _db()
    try:
        machine, part_a, rev_a = _machine_part(db, "PARTA")
        _m2, part_b, rev_b = _machine_part(db, "PARTB")
        base = NOW() - timedelta(hours=50)
        make_inspection(db, machine, rev_a, ng_codes=["CP-17"],
                        submitted_at=base, remark="part A defect")
        make_inspection(db, machine, rev_b, ng_codes=["CP-17"],
                        submitted_at=base - timedelta(hours=1),
                        remark="part B defect")
        # Same part A on a different machine: part-level only.
        other_machine, _p, _r = _machine_part(db, "OTHER")
        make_inspection(db, other_machine, rev_a, ng_codes=["CP-18"],
                        submitted_at=base - timedelta(hours=2),
                        remark="part A elsewhere")
        db.commit()
        machine_id, part_a_id = machine.id, part_a.id
    finally:
        db.close()
    body = warning(client, tokens, machine_id, part_id=part_a_id)
    # Machine level: both parts on this machine.
    assert checkpoint_row(body["machine_history"], "CP-17")["ng_count"] == 2
    # Machine+part: only part A on this machine.
    mp = checkpoint_row(body["machine_part_history"], "CP-17")
    assert mp["ng_count"] == 1 and mp["last_remark"] == "part A defect"
    assert body["machine_part_history"]["inspections_considered"] == 1
    # Part level: part A across machines (CP-17 here + CP-18 elsewhere).
    assert checkpoint_row(body["part_history"], "CP-17")["ng_count"] == 1
    assert checkpoint_row(body["part_history"], "CP-18")["ng_count"] == 1


def test_window_and_lookback_limit_history(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "WINDOW")
        make_inspection(db, machine, rev, ng_codes=["CP-19"],
                        submitted_at=NOW() - timedelta(hours=2),
                        remark="recent NG")
        make_inspection(db, machine, rev, ng_codes=["CP-19"],
                        submitted_at=NOW() - timedelta(days=30),
                        remark="old NG")
        db.commit()
        machine_id = machine.id
    finally:
        db.close()
    # Default 168h window excludes the 30-day-old NG.
    row = checkpoint_row(warning(client, tokens, machine_id)["machine_history"],
                         "CP-19")
    assert row["ng_count"] == 1 and row["last_remark"] == "recent NG"
    # A wider explicit window includes it.
    wide = warning(client, tokens, machine_id, window_hours=24 * 60)
    assert checkpoint_row(wide["machine_history"], "CP-19")["ng_count"] == 2
    # A narrow window excludes everything -> graceful empty.
    narrow = warning(client, tokens, machine_id, window_hours=1)
    assert narrow["has_warning"] is False


def test_resolved_alert_state_is_reported(client, tokens):
    from app.intelligence import models as im
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "RESOLVED")
        ng_at = NOW() - timedelta(hours=60)
        make_inspection(db, machine, rev, ng_codes=["CP-20"],
                        submitted_at=ng_at, status="REJECTED",
                        remark="resolved defect")
        cp = db.query(__import__("app.models", fromlist=["Checkpoint"])
                      .Checkpoint).filter_by(code="CP-20").first()
        pattern = im.DefectPattern(
            pattern_key=f"MACHINE:{machine.id}:{cp.id}", scope="MACHINE",
            machine_id=machine.id, area_id=machine.area_id,
            checkpoint_id=cp.id, status="RESOLVED", total_ng_count=1,
            first_seen_at=ng_at, last_seen_at=ng_at)
        db.add(pattern)
        db.flush()
        db.add(im.RepeatDefectAlert(
            pattern_id=pattern.id, open_pattern_key=None, scope="MACHINE",
            machine_id=machine.id, area_id=machine.area_id,
            checkpoint_id=cp.id, trigger="REPEAT_COUNT", severity="LOW",
            status="RESOLVED", repeat_count=1, threshold_count=3,
            window_hours=8, window_start=ng_at - timedelta(hours=8),
            window_end=ng_at, config_version=1,
            responsible_role="QUALITY_ENGINEER",
            resolution_remarks="fixture corrected",
            resolved_at=ng_at + timedelta(hours=2), evidence={}))
        db.commit()
        machine_id = machine.id
    finally:
        db.close()
    row = checkpoint_row(warning(client, tokens, machine_id)["machine_history"],
                         "CP-20")
    assert row["alert_status"] == "RESOLVED"
    assert row["resolution_state"] == "RESOLVED"


def test_warning_never_marks_new_checkpoint_ng(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "NOMARK")
        make_inspection(db, machine, rev, ng_codes=["CP-15"],
                        submitted_at=NOW() - timedelta(hours=26))
        db.commit()
        machine_id, revision_id = machine.id, rev.id
    finally:
        db.close()
    # Start a real inspection through the API, then ask for its warning.
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": str(machine_id),
                          "part_revision_id": str(revision_id)})
    assert r.status_code == 201, r.text
    inspection_id = r.json()["id"]
    r = client.get(f"/api/v1/inspections/{inspection_id}/previous-defects",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    assert r.json()["has_warning"] is True
    assert r.json()["blocking"] is False
    # The draft is untouched: every checkpoint still UNSET, status DRAFT.
    detail = client.get(f"/api/v1/inspections/{inspection_id}",
                        headers=auth(tokens, "inspector01")).json()
    assert detail["status"] == "DRAFT"
    assert all(c["verdict"] == "UNSET" for c in detail["checkpoints"])
    assert all(not c["result_value"] for c in detail["checkpoints"])


def test_warning_authz_and_object_level(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "AUTHZ")
        insp = make_inspection(db, machine, rev, ng_codes=["CP-16"],
                               submitted_at=NOW() - timedelta(hours=28),
                               inspector="qe01")
        db.commit()
        machine_id, inspection_id = machine.id, insp.id
    finally:
        db.close()
    # Unauthenticated.
    assert client.get(f"/api/v1/machines/{machine_id}/repeat-defects").status_code == 401
    # Inspector cannot view another user's inspection warning context.
    r = client.get(f"/api/v1/inspections/{inspection_id}/previous-defects",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 404, r.text
    # Owner/QE can.
    r = client.get(f"/api/v1/inspections/{inspection_id}/previous-defects",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    # Unknown machine -> 404; unknown part -> 422.
    r = client.get(f"/api/v1/machines/{uuid.uuid4()}/repeat-defects",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 404
    r = client.get(f"/api/v1/machines/{machine_id}/repeat-defects"
                   f"?part_id={uuid.uuid4()}",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 422


def test_warning_config_is_qe_configurable(client, tokens):
    original = client.get("/api/v1/repeat-defect-warning/config",
                          headers=auth(tokens, "qe01")).json()
    try:
        # Inspector cannot configure thresholds.
        r = client.put("/api/v1/repeat-defect-warning/config",
                       headers=auth(tokens, "inspector01"),
                       json={"window_hours": 24, "min_repeat_count": 3,
                             "lookback_inspections": 5})
        assert r.status_code == 403, r.text
        # QE can; values take effect and are no longer DEMO.
        r = client.put("/api/v1/repeat-defect-warning/config",
                       headers=auth(tokens, "qe01"),
                       json={"window_hours": 72, "min_repeat_count": 4,
                             "lookback_inspections": 3,
                             "note": "QE configured for test"})
        assert r.status_code == 200, r.text
        assert r.json()["window_hours"] == 72
        assert r.json()["min_repeat_count"] == 4
        assert r.json()["is_demo"] is False
    finally:
        client.put("/api/v1/repeat-defect-warning/config",
                   headers=auth(tokens, "qe01"),
                   json={"window_hours": original["window_hours"],
                         "min_repeat_count": original["min_repeat_count"],
                         "lookback_inspections": original["lookback_inspections"],
                         "note": original.get("note")})


# ---------------- Feature 2: change-trigger FPA ----------------
def post_change(client, tokens, machine_id, part_id=None, who="inspector01",
                **overrides):
    body = {"client_event_id": f"evt-{uuid.uuid4().hex}",
            "machine_id": str(machine_id),
            "change_types": ["MOULD"], "previous_mould": "MOULD-A",
            "new_mould": "MOULD-B", "reason": "planned mould change",
            "operator_name": "Test Operator", "shift_name": "Shift A"}
    if part_id:
        body["part_id"] = str(part_id)
    body.update(overrides)
    return client.post("/api/v1/production-changes",
                       headers=auth(tokens, who), json=body), body


def fresh_machine_part(tag):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, tag)
        db.commit()
        return machine.id, part.id, rev.id
    finally:
        db.close()


def test_mould_change_creates_pending_requirement_and_notifies(client, tokens):
    machine_id, part_id, _ = fresh_machine_part("MOULD")
    r, _ = post_change(client, tokens, machine_id, part_id)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["fpa_required"] is True and body["duplicate"] is False
    assert body["evaluation"]["outcome"] == "REQUIREMENT_CREATED"
    req = body["requirement"]
    assert req["status"] == "PENDING"
    assert req["change_event_id"] == body["id"]
    assert any("MOULD" in reason for reason in req["reasons"])
    # Pending list shows it with reasons.
    r = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["data"]] == [req["id"]]
    # Inspector + QE notified in-app.
    for who in ("inspector01", "qe01"):
        notes = client.get("/api/v1/notifications?limit=100",
                           headers=auth(tokens, who)).json()["data"]
        assert any(n["type"] == "FPA_REQUIREMENT_CREATED"
                   and n["entity_id"] == req["id"] for n in notes), who
    # Audit trail exists.
    db = _db()
    try:
        from app import models
        actions = {a.action for a in db.query(models.AuditLog).filter(
            models.AuditLog.entity_id == uuid.UUID(req["id"])).all()}
        assert "FPA_REQUIREMENT_CREATED" in actions
    finally:
        db.close()


def test_material_and_operator_triggers(client, tokens):
    machine_id, part_id, _ = fresh_machine_part("MATOP")
    r, _ = post_change(client, tokens, machine_id, part_id,
                       change_types=["MATERIAL"], previous_mould=None,
                       new_mould=None, previous_material="MAT-1",
                       new_material="MAT-2", reason="material lot change")
    assert r.status_code == 201 and r.json()["fpa_required"] is True, r.text
    assert r.json()["requirement"]["status"] == "PENDING"

    machine_id2, part_id2, _ = fresh_machine_part("OPER")
    r, _ = post_change(client, tokens, machine_id2, part_id2,
                       change_types=["OPERATOR"], previous_mould=None,
                       new_mould=None, previous_operator="Operator One",
                       new_operator="Operator Two", reason="operator rotation")
    assert r.status_code == 201 and r.json()["fpa_required"] is True, r.text


def test_shift_change_does_not_trigger_by_default(client, tokens):
    cfg = client.get("/api/v1/change-trigger-config",
                     headers=auth(tokens, "qe01")).json()
    assert cfg["rules"]["SHIFT"]["enabled"] is False  # documented default
    machine_id, part_id, _ = fresh_machine_part("SHIFT")
    r, _ = post_change(client, tokens, machine_id, part_id,
                       change_types=["SHIFT"], previous_mould=None,
                       new_mould=None, previous_shift="Shift A",
                       new_shift="Shift B", reason="shift handover")
    assert r.status_code == 201, r.text
    assert r.json()["fpa_required"] is False
    assert r.json()["requirement"] is None
    assert r.json()["evaluation"]["outcome"] == "NO_ENABLED_TRIGGER"


def test_disabled_trigger_and_config_update(client, tokens):
    original = client.get("/api/v1/change-trigger-config",
                          headers=auth(tokens, "qe01")).json()
    try:
        # Inspector cannot change trigger rules.
        r = client.put("/api/v1/change-trigger-config",
                       headers=auth(tokens, "inspector01"),
                       json={"rules": {"MOULD": {"enabled": False}},
                             "exclusions": {}, "minimum_conditions": {}})
        assert r.status_code == 403, r.text
        # QE disables MOULD, enables SHIFT.
        r = client.put("/api/v1/change-trigger-config",
                       headers=auth(tokens, "qe01"),
                       json={"rules": {"MOULD": {"enabled": False},
                                       "MATERIAL": {"enabled": True},
                                       "OPERATOR": {"enabled": True},
                                       "SHIFT": {"enabled": True},
                                       "OTHER": {"enabled": False}},
                             "exclusions": original["exclusions"],
                             "minimum_conditions": original["minimum_conditions"],
                             "note": "QE configured for test"})
        assert r.status_code == 200, r.text
        assert r.json()["rules"]["MOULD"]["enabled"] is False
        assert r.json()["is_demo"] is False

        machine_id, part_id, _ = fresh_machine_part("DISABLED")
        r, _ = post_change(client, tokens, machine_id, part_id)
        assert r.json()["fpa_required"] is False
        assert r.json()["requirement"] is None

        machine_id2, part_id2, _ = fresh_machine_part("SHIFTSON")
        r, _ = post_change(client, tokens, machine_id2, part_id2,
                           change_types=["SHIFT"], previous_mould=None,
                           new_mould=None, previous_shift="Shift A",
                           new_shift="Shift B", reason="shift change")
        assert r.json()["fpa_required"] is True
        assert r.json()["requirement"]["status"] == "PENDING"
    finally:
        client.put("/api/v1/change-trigger-config",
                   headers=auth(tokens, "qe01"),
                   json={"rules": original["rules"],
                         "exclusions": original["exclusions"],
                         "minimum_conditions": original["minimum_conditions"],
                         "note": original.get("note")})


def test_duplicate_event_never_creates_twice(client, tokens):
    machine_id, part_id, _ = fresh_machine_part("DUPE")
    r1, body = post_change(client, tokens, machine_id, part_id)
    assert r1.status_code == 201, r1.text
    req_id = r1.json()["requirement"]["id"]
    # Exact replay (same client_event_id).
    r2 = client.post("/api/v1/production-changes",
                     headers=auth(tokens, "inspector01"), json=body)
    assert r2.status_code == 200, r2.text
    assert r2.json()["duplicate"] is True
    assert r2.json()["id"] == r1.json()["id"]
    assert r2.json()["requirement"]["id"] == req_id
    # Still exactly one requirement + one notification set.
    rows = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                      headers=auth(tokens, "qe01")).json()["data"]
    assert len(rows) == 1
    db = _db()
    try:
        from app import models
        notes = db.query(models.Notification).filter(
            models.Notification.entity_id == uuid.UUID(req_id)).all()
        assert len(notes) == len({n.user_id for n in notes})  # no dup per user
        assert notes
    finally:
        db.close()
    # Another user reusing the client_event_id conflicts.
    r3 = client.post("/api/v1/production-changes",
                     headers=auth(tokens, "qe01"), json=body)
    assert r3.status_code == 409, r3.text


def test_duplicate_pending_suppressed_for_second_event(client, tokens):
    machine_id, part_id, _ = fresh_machine_part("PENDING2")
    r1, _ = post_change(client, tokens, machine_id, part_id)
    assert r1.json()["requirement"]["status"] == "PENDING"
    r2, _ = post_change(client, tokens, machine_id, part_id,
                        change_types=["MATERIAL"], previous_mould=None,
                        new_mould=None, new_material="MAT-9",
                        reason="second change while FPA pending")
    assert r2.status_code == 201, r2.text
    assert r2.json()["fpa_required"] is True
    assert r2.json()["requirement"] is None
    assert r2.json()["evaluation"]["outcome"] == "PENDING_REQUIREMENT_ALREADY_OPEN"
    assert (r2.json()["evaluation"]["existing_requirement_id"]
            == r1.json()["requirement"]["id"])


def test_approved_fpa_preserved_and_suppresses_requirement(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "APPROVED")
        approved = make_inspection(db, machine, rev, ok_codes=["CP-15"],
                                   submitted_at=NOW(), status="APPROVED")
        db.commit()
        machine_id, part_id, approved_id = machine.id, part.id, approved.id
    finally:
        db.close()
    r, _ = post_change(client, tokens, machine_id, part_id,
                       occurred_at=(NOW() - timedelta(hours=1)).isoformat())
    assert r.status_code == 201, r.text
    assert r.json()["fpa_required"] is False
    assert r.json()["requirement"] is None
    assert r.json()["evaluation"]["outcome"] == "APPROVED_FPA_ALREADY_AFTER_CHANGE"
    # Approved inspection untouched.
    detail = client.get(f"/api/v1/inspections/{approved_id}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["status"] == "APPROVED"


def test_qe_review_confirm_waive_and_authz(client, tokens):
    machine_id, part_id, _ = fresh_machine_part("REVIEW")
    r, _ = post_change(client, tokens, machine_id, part_id)
    req_id = r.json()["requirement"]["id"]
    # Inspector cannot review; Admin cannot either (separation of duties).
    for who in ("inspector01", "admin"):
        rr = client.post(f"/api/v1/fpa-requirements/{req_id}/review",
                         headers=auth(tokens, who),
                         json={"action": "WAIVE", "remarks": "not needed"})
        assert rr.status_code == 403, (who, rr.text)
    # Waive without remarks is rejected.
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/review",
                     headers=auth(tokens, "qe01"), json={"action": "WAIVE"})
    assert rr.status_code == 422, rr.text
    # QE confirms, then waives with remarks. Record is never deleted.
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/review",
                     headers=auth(tokens, "qe01"),
                     json={"action": "CONFIRM", "remarks": "FPA stands"})
    assert rr.status_code == 200 and rr.json()["status"] == "CONFIRMED", rr.text
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/review",
                     headers=auth(tokens, "qm01"),
                     json={"action": "WAIVE", "remarks": "line stopped, no production"})
    assert rr.status_code == 200 and rr.json()["status"] == "WAIVED", rr.text
    assert rr.json()["review_remarks"] == "line stopped, no production"
    # Terminal state cannot be reviewed again; detail still readable.
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/review",
                     headers=auth(tokens, "qe01"),
                     json={"action": "CONFIRM"})
    assert rr.status_code == 409, rr.text
    detail = client.get(f"/api/v1/fpa-requirements/{req_id}",
                        headers=auth(tokens, "inspector01"))
    assert detail.status_code == 200
    assert detail.json()["change_event"]["id"] == r.json()["id"]


def test_link_inspection_fulfils_without_auto_approve(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "LINK")
        submitted = make_inspection(db, machine, rev, ok_codes=["CP-15"],
                                    submitted_at=NOW(), status="UNDER_REVIEW")
        draft = make_inspection(db, machine, rev, submitted_at=None,
                                status="DRAFT")
        other_machine, _p, other_rev = _machine_part(db, "LINKOTHER")
        wrong = make_inspection(db, other_machine, other_rev,
                                submitted_at=NOW(), status="UNDER_REVIEW")
        db.commit()
        machine_id, part_id = machine.id, part.id
        submitted_id, draft_id, wrong_id = submitted.id, draft.id, wrong.id
    finally:
        db.close()
    r, _ = post_change(client, tokens, machine_id, part_id)
    req_id = r.json()["requirement"]["id"]
    # Draft cannot fulfil.
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/link-inspection",
                     headers=auth(tokens, "inspector01"),
                     json={"inspection_id": str(draft_id)})
    assert rr.status_code == 422, rr.text
    # Wrong machine cannot fulfil.
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/link-inspection",
                     headers=auth(tokens, "inspector01"),
                     json={"inspection_id": str(wrong_id)})
    assert rr.status_code == 422, rr.text
    # Submitted inspection fulfils; its status is NOT changed (no auto-approve).
    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/link-inspection",
                     headers=auth(tokens, "inspector01"),
                     json={"inspection_id": str(submitted_id)})
    assert rr.status_code == 200, rr.text
    assert rr.json()["status"] == "FULFILLED"
    assert rr.json()["linked_inspection_status"] == "UNDER_REVIEW"
    detail = client.get(f"/api/v1/inspections/{submitted_id}",
                        headers=auth(tokens, "inspector01")).json()
    assert detail["status"] == "UNDER_REVIEW"


def test_change_validation_and_object_level_authz(client, tokens):
    machine_id, part_id, _ = fresh_machine_part("VALID")
    # Missing new mould value.
    r, _ = post_change(client, tokens, machine_id, part_id, new_mould=None)
    assert r.status_code == 422, r.text
    # Identical previous/new is not a change.
    r, _ = post_change(client, tokens, machine_id, part_id,
                       previous_mould="MOULD-B", new_mould="mould-b")
    assert r.status_code == 422, r.text
    # Reason required by default minimum conditions.
    r, _ = post_change(client, tokens, machine_id, part_id, reason="")
    assert r.status_code == 422, r.text
    # Unknown change type / unknown machine.
    r, _ = post_change(client, tokens, machine_id, part_id,
                       change_types=["MAGIC"])
    assert r.status_code == 422, r.text
    r, _ = post_change(client, tokens, uuid.uuid4(), part_id)
    assert r.status_code == 422, r.text
    # Unauthenticated cannot record.
    r = client.post("/api/v1/production-changes", json={})
    assert r.status_code in (401, 422)
    # Object-level: QE records a change; inspector cannot read its detail,
    # but can see the pending requirement work queue.
    r, _ = post_change(client, tokens, machine_id, part_id, who="qe01")
    assert r.status_code == 201, r.text
    event_id = r.json()["id"]
    assert client.get(f"/api/v1/production-changes/{event_id}",
                      headers=auth(tokens, "inspector01")).status_code == 404
    assert client.get(f"/api/v1/production-changes/{event_id}",
                      headers=auth(tokens, "qe01")).status_code == 200
    rows = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                      headers=auth(tokens, "inspector01")).json()["data"]
    assert len(rows) == 1
    # Exclusion: excluded machine never raises a requirement.
    original = client.get("/api/v1/change-trigger-config",
                          headers=auth(tokens, "qe01")).json()
    try:
        excl_machine, excl_part, _ = fresh_machine_part("EXCLUDED")
        rr = client.put("/api/v1/change-trigger-config",
                        headers=auth(tokens, "qe01"),
                        json={"rules": original["rules"],
                              "exclusions": {"machine_ids": [str(excl_machine)],
                                             "part_ids": [], "area_ids": []},
                              "minimum_conditions": original["minimum_conditions"],
                              "note": original.get("note")})
        assert rr.status_code == 200, rr.text
        r, _ = post_change(client, tokens, excl_machine, excl_part)
        assert r.json()["fpa_required"] is False
        assert r.json()["evaluation"]["outcome"] == "EXCLUDED_MACHINE"
        assert r.json()["requirement"] is None
    finally:
        client.put("/api/v1/change-trigger-config",
                   headers=auth(tokens, "qe01"),
                   json={"rules": original["rules"],
                         "exclusions": original["exclusions"],
                         "minimum_conditions": original["minimum_conditions"],
                         "note": original.get("note")})
