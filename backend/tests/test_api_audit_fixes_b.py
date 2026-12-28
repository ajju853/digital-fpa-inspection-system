"""API audit fixes, slice B (inspections / triggers / intelligence).

1. change_reason redacted for non-recorder/non-reviewer inspectors.
2. defect-history excludes superseded inspections.
3. Inspection list/queue carry real nested counts + grade code/label.
4. Photo-create idempotent replay returns upload_url until READY.
5. Notification titles have no double "FPA FPA-..." prefix.
6. Escalation QM-pool notification excludes actor AND submitter.

Synthetic rows in the isolated temp test DB only (conftest); each test
creates its own machine/part/users with unique codes.
"""
import io
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import PNG_1PX, auth, login

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _machine_part(db, tag):
    from app import models
    suffix = uuid.uuid4().hex[:8]
    area = db.query(models.ProductionArea).filter_by(code="FIREWALL").first()
    machine = models.Machine(area_id=area.id, code=f"AB-{tag}-{suffix}",
                             name=f"Audit B machine {tag}")
    part = models.Part(part_number=f"AB-PART-{tag}-{suffix}",
                       name="Audit B synthetic part")
    db.add_all([machine, part])
    db.flush()
    revision = models.PartRevision(part_id=part.id, revision_code="A",
                                   is_current=True)
    db.add(revision)
    db.flush()
    return machine, part, revision


def _user(db, username):
    from app import models
    return db.query(models.User).filter_by(username=username).first()


def _inspection(db, machine, revision, *, inspector_id, status="UNDER_REVIEW",
                submitted_at=None, number=None, grade_code=None):
    from app import models
    grade = (db.query(models.SurfaceGrade).filter_by(code=grade_code).first()
             if grade_code else None)
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(status="PUBLISHED").first())
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id, template_version_id=tv.id,
        inspector_id=inspector_id, status=status,
        submitted_at=submitted_at,
        surface_grade_id=grade.id if grade else None,
        inspection_number=number or f"FPA-2026-{uuid.uuid4().hex[:6]}")
    db.add(insp)
    db.flush()
    return insp


def _ng_checkpoint(db, insp, code="CP-04"):
    from app import models
    cp = db.query(models.Checkpoint).filter_by(code=code).first()
    db.add(models.InspectionCheckpoint(
        inspection_id=insp.id, checkpoint_id=cp.id, verdict="NG",
        result_value="NG", remark="synthetic NG",
        snapshot={"is_enabled": True, "label": code}))
    db.flush()
    return cp


def _create_user(client, tokens, roles):
    username = f"ab_{uuid.uuid4().hex[:10]}"
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": username, "full_name": "Audit B User",
        "password": "ChangeMe@123", "roles": list(roles)})
    assert r.status_code == 201, r.text
    session = login(client, username)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    return username, headers, uuid.UUID(session["user"]["id"])


def _notifications(entity_id, type_=None):
    from app import models
    db = _db()
    try:
        q = db.query(models.Notification).filter(
            models.Notification.entity_id == entity_id)
        if type_:
            q = q.filter(models.Notification.type == type_)
        return [(n.user_id, n.type, n.title) for n in q.all()]
    finally:
        db.close()


# ---------------- 1. change_reason redaction ----------------
def test_change_reason_redacted_for_non_owner_non_reviewer(client, tokens):
    db = _db()
    try:
        machine, part, _rev = _machine_part(db, "REASON")
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    _other_name, other_headers, _other_id = _create_user(
        client, tokens, ("INSPECTOR",))

    r = client.post("/api/v1/production-changes",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"evt-{uuid.uuid4().hex}",
                        "machine_id": str(machine_id),
                        "part_id": str(part_id),
                        "change_types": ["MOULD"],
                        "previous_mould": "MOULD-A", "new_mould": "MOULD-B",
                        "reason": "recorder-only mould change reason"})
    assert r.status_code == 201, r.text
    req = r.json()["requirement"]
    assert req["status"] == "PENDING"
    # Recorder sees their own reason in the create response.
    assert req["change_reason"] == "recorder-only mould change reason"

    def listed(headers):
        rows = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                          headers=headers)
        assert rows.status_code == 200, rows.text
        assert [x["id"] for x in rows.json()["data"]] == [req["id"]]
        return rows.json()["data"][0]

    def detail(headers):
        resp = client.get(f"/api/v1/fpa-requirements/{req['id']}",
                          headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    # Other inspector: work-queue row visible, reason + event redacted.
    assert listed(other_headers)["change_reason"] is None
    other_detail = detail(other_headers)
    assert other_detail["change_reason"] is None
    assert other_detail["change_event"] is None
    # Recorder and reviewer (QE; Admin via review_queue:read) still see it.
    for headers in (auth(tokens, "inspector01"), auth(tokens, "qe01"),
                    auth(tokens, "admin")):
        assert listed(headers)["change_reason"] == \
            "recorder-only mould change reason"
        body = detail(headers)
        assert body["change_reason"] == "recorder-only mould change reason"
        assert body["change_event"]["reason"] == \
            "recorder-only mould change reason"


# ---------------- 2. defect-history superseded ----------------
def test_defect_history_excludes_superseded_inspection(client, tokens):
    db = _db()
    try:
        machine, _part, rev = _machine_part(db, "SUPERSEDED")
        inspector_id = _user(db, "inspector01").id
        old = _inspection(db, machine, rev, inspector_id=inspector_id,
                          status="REJECTED",
                          submitted_at=NOW() - timedelta(hours=2))
        _ng_checkpoint(db, old)
        new = _inspection(db, machine, rev, inspector_id=inspector_id,
                          status="UNDER_REVIEW",
                          submitted_at=NOW() - timedelta(hours=1))
        _ng_checkpoint(db, new)
        control = _inspection(db, machine, rev, inspector_id=inspector_id,
                              status="REJECTED", submitted_at=NOW())
        _ng_checkpoint(db, control)
        from app import models
        db.add(models.InspectionRevision(
            inspection_id=old.id, superseding_inspection_id=new.id,
            revision_number=2, requested_by=_user(db, "qe01").id,
            reason="correction", status="COMPLETED",
            completed_at=NOW()))
        db.commit()
        machine_id = machine.id
        old_id, new_id, control_id = str(old.id), str(new.id), str(control.id)
    finally:
        db.close()

    r = client.get("/api/v1/intelligence/defect-history"
                   f"?machine_id={machine_id}&checkpoint_code=CP-04&limit=200",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    ids = {row["inspection_id"] for row in r.json()}
    assert old_id not in ids          # superseded: no double-count
    assert new_id in ids and control_id in ids


# ---------------- 3. counts + grade in list/queue/detail ----------------
def test_inspection_counts_and_grade_list_queue_detail(client, tokens):
    db = _db()
    try:
        from app import models
        machine, _part, rev = _machine_part(db, "COUNTS")
        inspector_id = _user(db, "inspector01").id
        rich = _inspection(db, machine, rev, inspector_id=inspector_id,
                           status="UNDER_REVIEW", submitted_at=NOW(),
                           grade_code="B")
        for code in ("CP-01", "CP-02"):
            cp = db.query(models.Checkpoint).filter_by(code=code).first()
            db.add(models.InspectionCheckpoint(
                inspection_id=rich.id, checkpoint_id=cp.id, verdict="PASS",
                result_value="OK",
                snapshot={"is_enabled": True, "label": code}))
        suffix = uuid.uuid4().hex[:8]
        for btype in ("INTERNAL", "EXTERNAL"):
            db.add(models.InspectionBarcode(
                inspection_id=rich.id, barcode_type=btype,
                value=f"AB-{btype}-{suffix}",
                normalized_value=f"AB-{btype}-{suffix}",
                scan_source="SCAN", validation_status="VALID"))
        for _ in range(2):
            db.add(models.InspectionPhoto(
                inspection_id=rich.id, photo_type="GENERAL",
                object_key=f"ab/{uuid.uuid4().hex}.png",
                content_type="image/png", size_bytes=10,
                upload_status="READY"))
        db.add(models.QualityReview(
            inspection_id=rich.id, reviewer_id=_user(db, "qe01").id,
            action="COMMENT", from_status="UNDER_REVIEW",
            to_status="UNDER_REVIEW", comment="counts seed"))
        empty = _inspection(db, machine, rev, inspector_id=inspector_id,
                            status="DRAFT", submitted_at=None, number=None)
        empty.inspection_number = None
        db.commit()
        machine_id, rich_id, empty_id = machine.id, str(rich.id), str(empty.id)
        grade_id = str(rich.surface_grade_id)
    finally:
        db.close()

    expected = {"checkpoint_count": 2, "barcode_count": 2,
                "photo_count": 2, "review_count": 1}

    def check_rich(row):
        assert {k: row[k] for k in expected} == expected, row
        assert row["surface_grade_id"] == grade_id
        assert row["grade_code"] == "B" and row["grade_label"] == "Grade B"
        assert row["surface_grade"] == {"id": grade_id, "code": "B",
                                        "label": "Grade B"}

    # Cursor list mode: arrays stay [], counts/grade are real.
    r = client.get(f"/api/v1/inspections?machine_id={machine_id}&limit=100",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    rows = {x["id"]: x for x in r.json()["data"]}
    check_rich(rows[rich_id])
    assert rows[rich_id]["checkpoints"] == []
    assert rows[rich_id]["barcodes"] == [] and rows[rich_id]["photos"] == []
    assert rows[rich_id]["reviews"] == []
    empty_row = rows[empty_id]
    assert {k: empty_row[k] for k in expected} == {
        k: 0 for k in expected}
    assert empty_row["surface_grade"] is None
    assert empty_row["grade_code"] is None
    assert empty_row["grade_label"] is None

    # Page mode carries the same counts.
    r = client.get("/api/v1/inspections"
                   f"?machine_id={machine_id}&page=1&page_size=100",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    check_rich({x["id"]: x for x in r.json()["data"]}[rich_id])

    # Review queue (detail=False) too.
    r = client.get("/api/v1/reviews/queue?status=UNDER_REVIEW&limit=100",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    queue_rows = {x["id"]: x for x in r.json()["data"]}
    assert rich_id in queue_rows
    check_rich(queue_rows[rich_id])
    assert queue_rows[rich_id]["checkpoints"] == []

    # Detail mode: counts equal the array lengths, grade present
    # (and InspectionOut does not filter the new fields out).
    r = client.get(f"/api/v1/inspections/{rich_id}",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    detail = r.json()
    check_rich(detail)
    assert detail["checkpoint_count"] == len(detail["checkpoints"]) == 2
    assert detail["barcode_count"] == len(detail["barcodes"]) == 2
    assert detail["photo_count"] == len(detail["photos"]) == 2
    assert detail["review_count"] == len(detail["reviews"]) == 1


# ---------------- 4. photo replay upload_url ----------------
def test_photo_create_replay_returns_upload_url_until_ready(client, tokens):
    db = _db()
    try:
        machine, _part, rev = _machine_part(db, "PHOTO")
        draft = _inspection(db, machine, rev,
                            inspector_id=_user(db, "inspector01").id,
                            status="DRAFT", submitted_at=None)
        draft.inspection_number = None
        db.commit()
        draft_id = draft.id
    finally:
        db.close()

    photo_id = str(uuid.uuid4())
    body = {"id": photo_id, "photo_type": "GENERAL",
            "content_type": "image/png"}
    headers = auth(tokens, "inspector01")
    first = client.post(f"/api/v1/inspections/{draft_id}/photos",
                        headers=headers, json=body)
    assert first.status_code == 201, first.text
    assert first.json()["upload_url"] == f"/api/v1/photos/{photo_id}/upload"

    replay = client.post(f"/api/v1/inspections/{draft_id}/photos",
                         headers=headers, json=body)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == photo_id
    assert replay.json()["upload_status"] == "PENDING_UPLOAD"
    assert replay.json()["upload_url"] == f"/api/v1/photos/{photo_id}/upload"

    up = client.post(f"/api/v1/photos/{photo_id}/upload", headers=headers,
                     files={"file": ("general.png", io.BytesIO(PNG_1PX),
                                     "image/png")})
    assert up.status_code == 200 and up.json()["upload_status"] == "READY", \
        up.text
    ready_replay = client.post(f"/api/v1/inspections/{draft_id}/photos",
                               headers=headers, json=body)
    assert ready_replay.status_code == 201, ready_replay.text
    assert ready_replay.json()["upload_status"] == "READY"
    assert ready_replay.json()["upload_url"] is None


# ---------------- 5. submit notification titles ----------------
def test_submit_notification_titles_have_no_double_fpa(client, tokens):
    from tests.test_e2e_lifecycle import _submitted
    insp, submitted = _submitted(client, tokens, "MLD-10",
                                 ng_code="CP-03",
                                 ng_remark="audit B title NG")
    assert submitted["status"] == "REJECTED", submitted
    number = submitted["inspection_number"]
    assert number.startswith("FPA-"), number

    notes = _notifications(uuid.UUID(insp["id"]))
    titles = {(type_, title) for _uid, type_, title in notes}
    assert ("INSPECTION_REJECTED", f"{number} rejected") in titles
    assert ("INSPECTION_SUBMITTED", f"{number} submitted") in titles
    assert not any(title.startswith("FPA FPA-") for _t, title in titles)


# ---------------- 5+6. escalation titles + QM pool exclusion ----------------
def test_escalation_excludes_actor_and_submitter_from_qm_pool(client, tokens):
    _name, _headers, submitter_qm_id = _create_user(
        client, tokens, ("INSPECTOR", "QUALITY_MANAGER"))
    db = _db()
    try:
        machine, _part, rev = _machine_part(db, "ESCALATE")
        qm01_id = _user(db, "qm01").id
        inspector01_id = _user(db, "inspector01").id
        # Submitter also holds QM: QE escalates.
        first = _inspection(db, machine, rev, inspector_id=submitter_qm_id,
                            status="REJECTED", submitted_at=NOW(),
                            number=f"FPA-2026-{uuid.uuid4().hex[:6]}")
        # Normal submitter: QM01 is the actor.
        second = _inspection(db, machine, rev, inspector_id=inspector01_id,
                             status="REJECTED", submitted_at=NOW(),
                             number=f"FPA-2026-{uuid.uuid4().hex[:6]}")
        db.commit()
        first_id, first_number = first.id, first.inspection_number
        second_id, second_number = second.id, second.inspection_number
    finally:
        db.close()

    r = client.post(f"/api/v1/inspections/{first_id}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "ESCALATE", "comment": "QM to decide"})
    assert r.status_code == 200, r.text
    escalation = _notifications(first_id, "ESCALATION")
    recipients = {uid for uid, _t, _title in escalation}
    assert qm01_id in recipients                 # QM pool still notified
    assert submitter_qm_id not in recipients     # submitter != reviewer
    assert {title for _u, _t, title in escalation} == \
        {f"{first_number} escalated for QM review"}
    # Submitter is still informed as the inspector, with a clean title.
    inspector_notes = [(t, title) for uid, t, title
                       in _notifications(first_id) if uid == submitter_qm_id]
    assert ("REVIEW_UPDATED", f"{first_number}: under review") in \
        inspector_notes

    r = client.post(f"/api/v1/inspections/{second_id}/reviews",
                    headers=auth(tokens, "qm01"),
                    json={"action": "ESCALATE", "comment": "QM actor case"})
    assert r.status_code == 200, r.text
    escalation = _notifications(second_id, "ESCALATION")
    recipients = {uid for uid, _t, _title in escalation}
    assert submitter_qm_id in recipients         # other QM notified
    assert qm01_id not in recipients             # actor excluded
    assert inspector01_id not in recipients      # submitter excluded
    assert {title for _u, _t, title in escalation} == \
        {f"{second_number} escalated for QM review"}
    assert not any(title.startswith("FPA FPA-")
                   for _u, _t, title in _notifications(second_id))
