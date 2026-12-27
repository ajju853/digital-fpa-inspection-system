"""E2E flow 2: mandatory NG -> REJECTED (+remark/photo evidence, QE queue,
QE+QM notified per PRD FR-120) -> QE review -> QM close, four-eyes;
incomplete submits blocked 422 with zero side effects, then recoverable.
Realistic synthetic DEMO data only, through the public API (DB access
only to simulate a QE-configured photo_required checkpoint snapshot,
same technique as test_e2e_lifecycle approve-gate tests)."""
import io
import uuid

from app import models
from app.database import SessionLocal
from tests.conftest import PNG_1PX, attach_barcode_photos, auth
from tests.test_e2e_lifecycle import (_complete, _detail, _draft, _fill,
                                      _grade_barcodes, _notifs, _queue_ids,
                                      _review, _submit)


def _attach_checkpoint_photo(client, tokens, insp, code, user="inspector01"):
    cp = next(c for c in insp["checkpoints"] if c["code"] == code)
    headers = auth(tokens, user)
    p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=headers,
                    json={"photo_type": "CHECKPOINT",
                          "checkpoint_id": cp["checkpoint_id"],
                          "content_type": "image/png"})
    assert p.status_code == 201, p.text
    up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                     headers=headers,
                     files={"file": ("ng-evidence.png", io.BytesIO(PNG_1PX),
                                     "image/png")})
    assert up.status_code == 200, up.text
    assert up.json()["upload_status"] == "READY"
    return p.json()["id"]


def _types(client, tokens, user, insp_id):
    return [n["type"] for n in _notifs(client, tokens, user, insp_id)]


# ------------------------------------------------- 1. full NG journey

def test_flow2_mandatory_ng_rejected_qe_review_qm_close(client, tokens):
    insp = _draft(client, tokens, "MLD-01")
    version = _complete(client, tokens, insp, ng_code="CP-04",
                        ng_remark="DEMO: flash on parting line, 0.4mm")
    photo_id = _attach_checkpoint_photo(client, tokens, insp, "CP-04")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Mandatory NG -> REJECTED by backend, never client-chosen.
    assert body["status"] == "REJECTED"
    assert body["inspection_number"].startswith("FPA-")
    assert any(r["code"] == "NG_CHECKPOINT" and r["mandatory"]
               and r["checkpoint"] == "CP-04"
               for r in body["status_reasons"])

    # QE sees the NG remark + READY checkpoint photo evidence in detail.
    detail = _detail(client, tokens, insp["id"])
    ng = next(c for c in detail["checkpoints"] if c["code"] == "CP-04")
    assert ng["result_value"] == "NG" and ng["verdict"] == "NG"
    assert ng["remark"] == "DEMO: flash on parting line, 0.4mm"
    ev = [p for p in detail["photos"] if p["id"] == photo_id]
    assert len(ev) == 1 and ev[0]["photo_type"] == "CHECKPOINT"
    assert ev[0]["upload_status"] == "READY"
    assert ev[0]["checkpoint_id"] == ng["checkpoint_id"]
    # Photo bytes are actually served to the reviewer.
    content = client.get(f"/api/v1/photos/{photo_id}/content",
                         headers=auth(tokens, "qe01"))
    assert content.status_code == 200 and content.content == PNG_1PX

    # In QE queue; QE *and* QM notified exactly once (PRD FR-120:
    # review-required/rejected -> QE/QM); inspector got submission ack.
    assert insp["id"] in _queue_ids(client, tokens)
    assert _types(client, tokens, "qe01", insp["id"]).count(
        "INSPECTION_REJECTED") == 1
    assert _types(client, tokens, "qm01", insp["id"]).count(
        "INSPECTION_REJECTED") == 1
    assert "INSPECTION_SUBMITTED" in _types(
        client, tokens, "inspector01", insp["id"])

    # Inspector/admin cannot review or close (role separation).
    for user in ("inspector01", "admin"):
        assert _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                       user=user).status_code == 403
        assert client.post(f"/api/v1/inspections/{insp['id']}/close",
                           headers=auth(tokens, user),
                           json={"comment": "x"}).status_code == 403

    # QE review: uphold rejection with recorded remarks.
    resp = _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   comment="DEMO: defect confirmed, hold lot")
    assert resp.status_code == 200, resp.text
    assert (resp.json()["from_status"], resp.json()["to_status"]) == (
        "REJECTED", "REJECTED")
    assert _types(client, tokens, "inspector01", insp["id"]).count(
        "INSPECTION_REJECTED") == 1

    # QM close (different person from inspector and QE reviewer).
    resp = client.post(f"/api/v1/inspections/{insp['id']}/close",
                       headers=auth(tokens, "qm01"),
                       json={"comment": "DEMO: disposition complete"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "CLOSED"
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "CLOSED" and detail["closed_at"]
    assert insp["id"] not in _queue_ids(client, tokens)
    assert _types(client, tokens, "inspector01", insp["id"]).count(
        "INSPECTION_CLOSED") == 1
    # Review chain preserved: QE decision then QM close, NG unchanged.
    chain = [(r["action"], r["reviewer_id"]) for r in detail["reviews"]]
    assert [a for a, _ in chain] == ["REJECT_CONFIRM", "CLOSE"]
    assert chain[0][1] != chain[1][1]
    ng = next(c for c in detail["checkpoints"] if c["code"] == "CP-04")
    assert ng["verdict"] == "NG" and "flash" in ng["remark"]
    # CLOSED is terminal: second close / late approve are 409.
    assert client.post(f"/api/v1/inspections/{insp['id']}/close",
                       headers=auth(tokens, "qm01"),
                       json={"comment": "again"}).status_code == 409
    assert _review(client, tokens, insp["id"], "APPROVE",
                   user="qm01").status_code == 409


def test_flow2_multiple_mandatory_ng_all_reasons_one_queue_entry(
        client, tokens):
    insp = _draft(client, tokens, "MLD-02")
    version = _fill(client, tokens, insp, overrides={
        "CP-03": {"result_value": "NG", "remark": "DEMO: sink mark"},
        "CP-07": {"result_value": "NG", "remark": "DEMO: short shot"}})
    version = _grade_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    # DEF-002: every NG checkpoint needs its own READY checkpoint photo.
    _attach_checkpoint_photo(client, tokens, insp, "CP-03")
    _attach_checkpoint_photo(client, tokens, insp, "CP-07")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "REJECTED"
    ng_reasons = {r["checkpoint"] for r in resp.json()["status_reasons"]
                  if r["code"] == "NG_CHECKPOINT" and r["mandatory"]}
    assert ng_reasons == {"CP-03", "CP-07"}
    queue = client.get("/api/v1/reviews/queue?limit=100",
                       headers=auth(tokens, "qe01")).json()["data"]
    assert [i["id"] for i in queue].count(insp["id"]) == 1


def test_flow2_qe_concession_approve_preserves_ng_then_qm_close(
        client, tokens):
    insp = _draft(client, tokens, "MLD-03")
    version = _complete(client, tokens, insp, ng_code="CP-05",
                        ng_remark="DEMO: cosmetic NG within concession")
    _attach_checkpoint_photo(client, tokens, insp, "CP-05")
    assert _submit(client, tokens, insp, version).json()["status"] == "REJECTED"
    # Blank-comment override is refused; recorded concession approves.
    assert _review(client, tokens, insp["id"], "APPROVE",
                   comment="  ").status_code == 422
    resp = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       headers=auth(tokens, "qe01"),
                       json={"action": "APPROVE",
                             "reason_code": "CONCESSION-DEMO",
                             "comment": "DEMO: use-as-is per concession"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "APPROVED"
    detail = _detail(client, tokens, insp["id"])
    ng = next(c for c in detail["checkpoints"] if c["code"] == "CP-05")
    assert ng["verdict"] == "NG"  # override never rewrites the NG
    assert "INSPECTION_APPROVED" in _types(
        client, tokens, "inspector01", insp["id"])
    assert client.post(f"/api/v1/inspections/{insp['id']}/close",
                       headers=auth(tokens, "qm01"),
                       json={"comment": "DEMO: closed"}).status_code == 200
    assert _detail(client, tokens, insp["id"])["status"] == "CLOSED"


# ------------------------------------------- 2. incomplete -> 422, clean

def _assert_blocked_clean(client, tokens, insp, version, missing_item):
    before = _detail(client, tokens, insp["id"], user="inspector01")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    err = resp.json()["error"]
    assert err["code"] == "INCOMPLETE_INSPECTION"
    assert missing_item in err["details"]["missing"], err
    after = _detail(client, tokens, insp["id"], user="inspector01")
    # Zero side effects: still DRAFT, same version, no number, not
    # queued, and nobody was notified about a non-submission.
    assert after["status"] == "DRAFT"
    assert after["version"] == before["version"]
    assert not after["inspection_number"]
    assert insp["id"] not in _queue_ids(client, tokens)
    for user in ("qe01", "qm01", "inspector01"):
        assert _notifs(client, tokens, user, insp["id"]) == [], user
    return resp


def test_flow2_incomplete_unset_checkpoint_422_then_recovery(client, tokens):
    insp = _draft(client, tokens, "MLD-04")
    version = _complete(client, tokens, insp, skip_code="CP-11")
    _assert_blocked_clean(client, tokens, insp, version, "checkpoint:CP-11")
    # Completing the missing item unblocks the very same draft.
    cp = next(c for c in insp["checkpoints"] if c["code"] == "CP-11")
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"),
                   json={"results": [{"checkpoint_id": cp["checkpoint_id"],
                                      "result_value": "OK"}],
                         "expected_version": version})
    assert r.status_code == 200, r.text
    resp = _submit(client, tokens, insp, r.json()["version"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] in ("APPROVED", "UNDER_REVIEW")


def test_flow2_incomplete_ng_without_remark_422(client, tokens):
    for machine, remark in (("MLD-05", None), ("MLD-06", "   ")):
        insp = _draft(client, tokens, machine)
        version = _complete(client, tokens, insp, ng_code="CP-06",
                            ng_remark=remark)
        _attach_checkpoint_photo(client, tokens, insp, "CP-06")
        _assert_blocked_clean(client, tokens, insp, version, "remark:CP-06")


def test_flow2_incomplete_ng_plus_unset_is_422_not_rejected(client, tokens):
    # NG present but another checkpoint unset: incomplete wins — the
    # record must NOT be rejected/notified half-filled.
    insp = _draft(client, tokens, "MLD-07")
    version = _complete(client, tokens, insp, ng_code="CP-08",
                        ng_remark="DEMO: burr", skip_code="CP-12")
    _assert_blocked_clean(client, tokens, insp, version, "checkpoint:CP-12")


def test_flow2_incomplete_missing_grade_barcode_and_photos_422(
        client, tokens):
    # No surface grade.
    insp = _draft(client, tokens, "MLD-08")
    version = _fill(client, tokens, insp)
    suffix = uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [
                       {"barcode_type": t, "value": f"F2-{t}-{suffix}"}
                       for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    _assert_blocked_clean(client, tokens, insp, r.json()["version"],
                          "surface_grade")

    # Missing BIN_CARD barcode (grade + photos present).
    insp = _draft(client, tokens, "MLD-09")
    version = _fill(client, tokens, insp)
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "inspector01")).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    assert r.status_code == 200, r.text
    suffix = uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [
                       {"barcode_type": t, "value": f"F2-{t}-{suffix}"}
                       for t in ("INTERNAL", "EXTERNAL")],
                       "expected_version": r.json()["version"]})
    assert r.status_code == 200, r.text
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    _assert_blocked_clean(client, tokens, insp, r.json()["version"],
                          "barcode:BIN_CARD")

    # No barcode evidence photos at all.
    insp = _draft(client, tokens, "MLD-10")
    version = _complete(client, tokens, insp, photos=False)
    resp = _assert_blocked_clean(client, tokens, insp, version,
                                 "barcode_photo:INTERNAL")
    missing = resp.json()["error"]["details"]["missing"]
    assert "barcode_photo:EXTERNAL" in missing
    assert "barcode_photo:BIN_CARD" in missing


def test_flow2_ng_photo_required_configured_blocks_until_photo(
        client, tokens):
    # QE-configured photo_required checkpoint (snapshot simulated):
    # NG + remark but no checkpoint photo -> 422; photo unblocks.
    insp = _draft(client, tokens, "MLD-11")
    version = _complete(client, tokens, insp, ng_code="CP-09",
                        ng_remark="DEMO: crack near gate", ng_photo=False)
    db = SessionLocal()
    try:
        row = db.query(models.Inspection).filter_by(
            id=uuid.UUID(insp["id"])).first()
        for r in row.checkpoint_results:
            if r.checkpoint.code == "CP-09":
                snap = dict(r.snapshot or {})
                snap["photo_required"] = True
                r.snapshot = snap
        db.commit()
    finally:
        db.close()
    _assert_blocked_clean(client, tokens, insp, version, "photo:required")
    _attach_checkpoint_photo(client, tokens, insp, "CP-09")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "REJECTED"


# ------------------------------------------------------- 3. four-eyes

def test_flow2_four_eyes_qe_submitter_qm_reviews_and_closes(client, tokens):
    insp = _draft(client, tokens, "MLD-12", user="qe01")
    version = _complete(client, tokens, insp, user="qe01", ng_code="CP-10",
                        ng_remark="DEMO: QE own NG")
    _attach_checkpoint_photo(client, tokens, insp, "CP-10", user="qe01")
    resp = _submit(client, tokens, insp, version, user="qe01")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "REJECTED"
    # Submitter-QE is not notified as reviewer; QM is (FR-120 QE/QM).
    assert "INSPECTION_REJECTED" not in _types(
        client, tokens, "qe01", insp["id"])
    assert _types(client, tokens, "qm01", insp["id"]).count(
        "INSPECTION_REJECTED") == 1
    # Four-eyes: QE cannot review/close own record, in any action.
    for action in ("REJECT_CONFIRM", "APPROVE", "ESCALATE", "CLOSE"):
        r = _review(client, tokens, insp["id"], action, user="qe01",
                    comment="own work")
        assert r.status_code == 403, (action, r.text)
        assert "Four-eyes" in r.json()["error"]["message"]
    assert _detail(client, tokens, insp["id"])["status"] == "REJECTED"
    # QM (independent) reviews and closes.
    assert _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   user="qm01",
                   comment="DEMO: QM upholds").status_code == 200
    assert client.post(f"/api/v1/inspections/{insp['id']}/close",
                       headers=auth(tokens, "qm01"),
                       json={"comment": "DEMO: QM closes"}
                       ).status_code == 200
    assert _detail(client, tokens, insp["id"])["status"] == "CLOSED"
