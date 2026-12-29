"""Phase 3: NCR + 8D/CAPA, severity-based discipline.

MINOR = correction/containment + verification only (no 8D/5-Why/
effectiveness). MAJOR/CRITICAL = full 8D + >=3 five-whys + verified
CORRECTIVE + effectiveness PASS + D7 note before QM closure.
Synthetic data in the isolated test DB only.
"""
import io
import re
import uuid

from tests.conftest import PNG_1PX, auth
from tests.test_containment_quarantine_phase2 import audit_actions, fresh


def uid(tokens, who):
    return tokens[who]["user"]["id"]


def create_ncr(client, tokens, who, machine_id, part_id, rev_id, **over):
    body = {
        "client_event_id": f"evt-{uuid.uuid4().hex}",
        "machine_id": str(machine_id), "part_id": str(part_id),
        "part_revision_id": str(rev_id), "severity": "MAJOR",
        "problem_statement": "Flash on moulded edge, batch NG",
    }
    body.update(over)
    return client.post("/api/v1/ncr", headers=auth(tokens, who),
                       json=body), body


def add_action(client, tokens, who, ncr_id, action_type, owner_id,
               description="Do the thing"):
    r = client.post(f"/api/v1/ncr/{ncr_id}/actions",
                    headers=auth(tokens, who), json={
                        "action_type": action_type,
                        "description": description,
                        "owner_id": owner_id, "due_date": "2099-01-01"})
    assert r.status_code == 201, r.text
    return r.json()


def complete(client, tokens, who, action_id, **kw):
    # CORRECTIVE proof requires note + photo; send both always.
    return client.post(f"/api/v1/ncr/actions/{action_id}/complete",
                       headers=auth(tokens, who),
                       files={"file": ("proof.png",
                                       io.BytesIO(PNG_1PX),
                                       "image/png")},
                       data={"completion_note": "done", **kw})


def verify(client, tokens, who, action_id, **kw):
    return client.post(f"/api/v1/ncr/actions/{action_id}/verify",
                       headers=auth(tokens, who),
                       json={"outcome": "VERIFIED",
                             "verification_note": "checked", **kw})


def stage(client, tokens, who, ncr_id, target, **kw):
    return client.patch(f"/api/v1/ncr/{ncr_id}/stage",
                        headers=auth(tokens, who),
                        json={"stage": target, **kw})


def whys(client, tokens, who, ncr_id, count=3):
    return client.put(f"/api/v1/ncr/{ncr_id}/five-whys",
                      headers=auth(tokens, who), json={
                          "five_whys": [
                              {"level": i, "question": f"Why {i}?",
                               "answer": f"cause {i}",
                               "is_root_cause": i == count}
                              for i in range(1, count + 1)]})


def test_create_major_number_idempotent_and_list(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCR1")
    r, body = create_ncr(client, tokens, "qe01", machine_id, part_id,
                         rev_id)
    assert r.status_code == 201, r.text
    ncr = r.json()
    assert re.fullmatch(r"NCR-\d{4}-\d{4}", ncr["ncr_number"])
    assert ncr["severity"] == "MAJOR" and ncr["requires_full_8d"]
    assert ncr["current_stage"] == "D1" and ncr["status"] == "OPEN"
    assert ncr["can_close"] is False and ncr["close_blockers"]
    assert r.headers["location"] == f"/api/v1/ncr/{ncr['id']}"

    replay = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                         json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == ncr["id"]
    assert replay.json()["duplicate"] is True

    listing = client.get(
        f"/api/v1/ncr?machine_id={machine_id}&severity=MAJOR"
        "&status=OPEN", headers=auth(tokens, "admin")).json()
    assert listing["total"] == 1
    assert listing["summary"]["open_major_critical"] >= 1
    assert "NCR_CREATED" in audit_actions(uuid.UUID(ncr["id"]))


def test_minor_closes_with_correction_only_no_8d(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRMIN")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR",
                      problem_statement="Label slightly skewed")
    ncr = r.json()
    assert ncr["requires_full_8d"] is False

    # Close blocked before any verified correction.
    blocked = client.post(f"/api/v1/ncr/{ncr['id']}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text
    assert "MINOR" in str(blocked.json()["error"]["details"])

    action = add_action(client, tokens, "qe01", ncr["id"],
                        "CORRECTION", uid(tokens, "inspector01"),
                        "Re-label the bin")
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    # Still blocked: done is not verified.
    blocked = client.post(f"/api/v1/ncr/{ncr['id']}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text
    assert verify(client, tokens, "qe01",
                  action["id"]).status_code == 200

    # No stage advance, no five-whys, no effectiveness needed.
    closed = client.post(f"/api/v1/ncr/{ncr['id']}/close",
                         headers=auth(tokens, "qm01"),
                         json={"closure_note": "corrected"})
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["status"] == "CLOSED"
    assert body["current_stage"] == "D1"
    assert body["five_whys"] == []
    assert body["effectiveness_status"] == "NOT_CHECKED"


def test_major_full_8d_gates_and_close(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRMAJ")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="CRITICAL")
    ncr = r.json()
    nid = ncr["id"]

    # Cannot skip stages, cannot close early.
    assert stage(client, tokens, "qe01", nid, "D3").status_code == 409
    assert stage(client, tokens, "qe01", nid, "D2").status_code == 200
    # D4 needs containment first.
    assert stage(client, tokens, "qe01", nid, "D3").status_code == 200
    blocked = stage(client, tokens, "qe01", nid, "D4")
    assert blocked.status_code == 409, blocked.text
    ok = stage(client, tokens, "qe01", nid, "D4",
               containment_summary="Lot quarantined in Red Cage")
    assert ok.status_code == 200, ok.text
    # D5 needs >=3 whys.
    assert stage(client, tokens, "qe01", nid, "D5").status_code == 409
    assert whys(client, tokens, "qe01", nid, 2).status_code == 200
    assert stage(client, tokens, "qe01", nid, "D5").status_code == 409
    assert whys(client, tokens, "qe01", nid, 3).status_code == 200
    assert stage(client, tokens, "qe01", nid, "D5").status_code == 200
    # D6 needs a corrective action; D7 needs it done.
    assert stage(client, tokens, "qe01", nid, "D6").status_code == 409
    action = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                        uid(tokens, "inspector01"),
                        "Replace worn mould insert")
    assert stage(client, tokens, "qe01", nid, "D6").status_code == 200
    assert stage(client, tokens, "qe01", nid, "D7").status_code == 409
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    assert stage(client, tokens, "qe01", nid, "D7").status_code == 200
    # D8 blocked: corrective unverified, no effectiveness, no D7 note.
    blocked = stage(client, tokens, "qe01", nid, "D8")
    assert blocked.status_code == 409, blocked.text
    assert verify(client, tokens, "qm01", action["id"]).status_code == 200
    # Effectiveness: owner (qe01 created+owns) cannot check own NCR.
    own = client.post(f"/api/v1/ncr/{nid}/effectiveness",
                      headers=auth(tokens, "qe01"),
                      json={"result": "PASS", "note": "looks fine"})
    assert own.status_code == 403, own.text
    eff = client.post(f"/api/v1/ncr/{nid}/effectiveness",
                      headers=auth(tokens, "qm01"),
                      json={"result": "PASS",
                            "note": "3 shifts, zero flash NG"})
    assert eff.status_code == 200, eff.text
    assert eff.json()["effectiveness_status"] == "PASS"
    # Still needs D7 preventive note to enter D8.
    assert stage(client, tokens, "qe01", nid, "D8").status_code == 409
    ok = stage(client, tokens, "qe01", nid, "D8",
               preventive_summary="CP updated: insert life check")
    assert ok.status_code == 200, ok.text
    assert ok.json()["can_close"] is True
    # QE cannot close (QM only); QM closes.
    assert client.post(f"/api/v1/ncr/{nid}/close",
                       headers=auth(tokens, "qe01"),
                       json={}).status_code == 403
    closed = client.post(f"/api/v1/ncr/{nid}/close",
                         headers=auth(tokens, "qm01"),
                         json={"closure_note": "8D complete"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "CLOSED"
    assert closed.json()["current_stage"] == "D8"
    # Closed NCR is immutable.
    assert stage(client, tokens, "qe01", nid, "D8").status_code == 409


def test_effectiveness_fail_regresses_and_blocks_close(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCREFF")
    r, _ = create_ncr(client, tokens, "qm01", machine_id, part_id,
                      rev_id, severity="MAJOR",
                      containment_summary="held",
                      preventive_summary="SOP updated")
    nid = r.json()["id"]
    for target in ("D2", "D3", "D4"):
        assert stage(client, tokens, "qm01", nid,
                     target).status_code == 200
    assert whys(client, tokens, "qm01", nid, 4).status_code == 200
    assert stage(client, tokens, "qm01", nid, "D5").status_code == 200
    action = add_action(client, tokens, "qm01", nid, "CORRECTIVE",
                        uid(tokens, "inspector01"))
    assert stage(client, tokens, "qm01", nid, "D6").status_code == 200
    # Effectiveness PASS before corrective done -> 409.
    early = client.post(f"/api/v1/ncr/{nid}/effectiveness",
                        headers=auth(tokens, "qe01"),
                        json={"result": "PASS", "note": "early"})
    assert early.status_code == 409, early.text
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  action["id"]).status_code == 200
    assert stage(client, tokens, "qm01", nid, "D7").status_code == 200
    fail = client.post(f"/api/v1/ncr/{nid}/effectiveness",
                       headers=auth(tokens, "qe01"),
                       json={"result": "FAIL",
                             "note": "flash recurred on shift B"})
    assert fail.status_code == 200, fail.text
    assert fail.json()["effectiveness_status"] == "FAIL"
    assert fail.json()["current_stage"] == "D5"  # regressed
    blocked = client.post(f"/api/v1/ncr/{nid}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text
    assert "effectiveness" in str(
        blocked.json()["error"]["details"]).lower()


def test_severity_escalation_applies_stricter_gates(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRESC")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR")
    nid = r.json()["id"]
    action = add_action(client, tokens, "qe01", nid, "CORRECTION",
                        uid(tokens, "inspector01"))
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  action["id"]).status_code == 200
    # Escalate: now full 8D gates apply, correction alone cannot close.
    esc = client.patch(f"/api/v1/ncr/{nid}/severity",
                       headers=auth(tokens, "qe01"),
                       json={"severity": "MAJOR",
                             "reason": "repeat on 3 machines"})
    assert esc.status_code == 200, esc.text
    assert esc.json()["requires_full_8d"] is True
    blocked = client.post(f"/api/v1/ncr/{nid}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text
    # Downgrade is denied and audited.
    down = client.patch(f"/api/v1/ncr/{nid}/severity",
                        headers=auth(tokens, "qm01"),
                        json={"severity": "MINOR"})
    assert down.status_code == 409, down.text
    actions = audit_actions(uuid.UUID(nid))
    assert "NCR_SEVERITY_ESCALATED" in actions
    assert "NCR_DENIED" in actions


def test_four_eyes_action_verify_and_rbac(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRRBAC")
    # Inspector + Admin cannot create/manage.
    for who in ("inspector01", "admin"):
        r, _ = create_ncr(client, tokens, who, machine_id, part_id,
                          rev_id)
        assert r.status_code == 403, (who, r.text)
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR")
    nid = r.json()["id"]
    # Action owned by QE: QE completes, QE cannot verify own.
    action = add_action(client, tokens, "qm01", nid, "CORRECTION",
                        uid(tokens, "qe01"))
    # Non-owner cannot complete.
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 403
    assert complete(client, tokens, "qe01",
                    action["id"]).status_code == 200
    own = verify(client, tokens, "qe01", action["id"])
    assert own.status_code == 403, own.text
    # Inspector + Admin cannot verify; Admin cannot close.
    assert verify(client, tokens, "inspector01",
                  action["id"]).status_code == 403
    assert verify(client, tokens, "admin",
                  action["id"]).status_code == 403
    assert client.post(f"/api/v1/ncr/{nid}/close",
                       headers=auth(tokens, "admin"),
                       json={}).status_code == 403
    assert client.post(f"/api/v1/ncr/{nid}/close",
                       headers=auth(tokens, "inspector01"),
                       json={}).status_code == 403
    assert verify(client, tokens, "qm01",
                  action["id"]).status_code == 200
    # Denied attempts were audit-logged before the 403s.
    assert audit_actions(uuid.UUID(nid)).count("NCR_DENIED") >= 3
    # Admin can still read (view-only).
    assert client.get(f"/api/v1/ncr/{nid}",
                      headers=auth(tokens, "admin")).status_code == 200


def test_complete_with_photo_proof_validated(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRPHOTO")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR")
    nid = r.json()["id"]
    action = add_action(client, tokens, "qe01", nid, "CORRECTION",
                        uid(tokens, "inspector01"))
    # Garbage bytes declared as PNG are rejected by upload_validation.
    bad = client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        files={"file": ("proof.png", io.BytesIO(b"not an image"),
                        "image/png")},
        data={"completion_note": "done"})
    assert bad.status_code == 422, bad.text
    # Client-supplied photo key via JSON is rejected (no bypass).
    bypass = client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        json={"evidence_photo_key": "ncr-evidence/fake.jpg"})
    assert bypass.status_code == 422, bypass.text
    ok = client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        files={"file": ("proof.png", io.BytesIO(PNG_1PX),
                        "image/png")},
        data={"completion_note": "re-labelled, photo attached",
              "client_event_id": "evt-photo-1"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["status"] == "DONE"
    assert body["evidence_photo_key"].startswith("ncr-evidence/")
    assert len(body["evidence_sha256"]) == 64
    assert body["evidence_size_bytes"] > 0
    # Idempotent replay of the same completion event.
    replay = client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        json={"completion_note": "re-labelled",
              "client_event_id": "evt-photo-1"})
    assert replay.status_code == 200, replay.text
    assert replay.json()["duplicate"] is True
    # My-actions for the inspector no longer lists the DONE action.
    mine = client.get("/api/v1/ncr/my-actions",
                      headers=auth(tokens, "inspector01")).json()
    assert all(a["id"] != action["id"] for a in mine["data"])


def test_open_ncr_blocks_quarantine_release(client, tokens):
    from tests.test_containment_quarantine_phase2 import create
    machine_id, part_id, rev_id, _ = fresh("NCRHOLD")
    hold_r, _ = create(client, tokens, "inspector01", machine_id,
                       part_id, rev_id)
    assert hold_r.status_code == 201, hold_r.text
    hold = hold_r.json()
    # Raise NCR linked to the hold: link is written both ways.
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR",
                      quarantine_id=hold["id"])
    assert r.status_code == 201, r.text
    ncr = r.json()
    assert ncr["quarantine_id"] == hold["id"]
    assert ncr["hold_tag_no"] == hold["hold_tag_no"]
    hold_now = client.get(f"/api/v1/containment/{hold['id']}",
                          headers=auth(tokens, "qe01")).json()
    assert hold_now["ncr_id"] == ncr["id"]

    # QE (not holder) release is blocked by the open linked NCR.
    blocked = client.post(
        f"/api/v1/containment/{hold['id']}/dispose",
        headers=auth(tokens, "qe01"),
        json={"disposition": "RELEASE", "remarks": "sorted ok",
               "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": hold_now["version"]})
    assert blocked.status_code == 409, blocked.text
    assert "open NCR" in blocked.text
    # Close the MINOR NCR properly, then release succeeds.
    action = add_action(client, tokens, "qe01", ncr["id"],
                        "CONTAINMENT", uid(tokens, "inspector01"),
                        "Sorted and re-labelled")
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    assert verify(client, tokens, "qm01",
                  action["id"]).status_code == 200
    assert client.post(f"/api/v1/ncr/{ncr['id']}/close",
                       headers=auth(tokens, "qm01"),
                       json={}).status_code == 200
    released = client.post(
        f"/api/v1/containment/{hold['id']}/dispose",
        headers=auth(tokens, "qe01"),
        json={"disposition": "RELEASE", "remarks": "NCR closed",
               "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": client.get(
                   f"/api/v1/containment/{hold['id']}",
                   headers=auth(tokens, "qe01")).json()["version"]})
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "RELEASED"


def test_five_whys_unique_levels_and_upsert(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRWHY")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id)
    nid = r.json()["id"]
    dup = client.put(f"/api/v1/ncr/{nid}/five-whys",
                     headers=auth(tokens, "qe01"), json={
                         "five_whys": [
                             {"level": 1, "answer": "a"},
                             {"level": 1, "answer": "b"}]})
    assert dup.status_code == 422, dup.text
    assert whys(client, tokens, "qe01", nid, 5).status_code == 200
    # Upsert same level updates in place, still 5 rows.
    upd = client.put(f"/api/v1/ncr/{nid}/five-whys",
                     headers=auth(tokens, "qe01"), json={
                         "five_whys": [{"level": 5,
                                        "answer": "real root",
                                        "is_root_cause": True}]})
    assert upd.status_code == 200, upd.text
    rows = upd.json()["five_whys"]
    assert len(rows) == 5
    assert rows[-1]["answer"] == "real root"
    assert rows[-1]["is_root_cause"] is True
