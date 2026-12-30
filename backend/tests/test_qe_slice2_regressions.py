"""Slice 2 QE regressions (UAT sandbox E2E findings).

- CLOSE is a valid QE disposition from UNDER_REVIEW (web action list
  omitted it, so a superseded UNDER_REVIEW original could never be
  closed from the portal) and still requires a comment.
- ESCALATE from REJECTED with the mobile payload shape
  (expected_version + Idempotency-Key) re-arms re-review.
- NCR severity escalation restarts 8D at D1 and effectiveness is
  four-eyes (NCR owner cannot record it).
"""
import uuid

from tests.conftest import auth
from tests.test_e2e_lifecycle import _detail, _review, _submitted


def test_qe_close_from_under_review_requires_comment(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-18", grade="B")
    assert body["status"] == "UNDER_REVIEW"
    no_comment = _review(client, tokens, insp["id"], "CLOSE", comment="")
    assert no_comment.status_code == 422, no_comment.text
    resp = _review(client, tokens, insp["id"], "CLOSE",
                   comment="superseded by corrected revision")
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "CLOSED"
    queue = client.get("/api/v1/reviews/queue?limit=100",
                       headers=auth(tokens, "qe01")).json()
    assert insp["id"] not in [i["id"] for i in queue["data"]]


def test_qe_escalate_mobile_shape_then_reject(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-19", ng_code="CP-05",
                            ng_remark="slice2 escalate NG")
    assert body["status"] == "REJECTED"
    version = _detail(client, tokens, insp["id"])["version"]
    headers = {**auth(tokens, "qe01"),
               "Idempotency-Key": f"{insp['id']}-ESCALATE-1"}
    resp = client.post(
        f"/api/v1/inspections/{insp['id']}/reviews", headers=headers,
        json={"action": "ESCALATE", "comment": "QM re-review please",
              "expected_version": version})
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "UNDER_REVIEW"
    resp = _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   user="qm01", comment="QM confirms NG")
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "REJECTED"


def test_ncr_severity_escalation_restarts_and_effectiveness_four_eyes(
        client, tokens):
    machines = client.get("/api/v1/machines?page_size=5",
                          headers=auth(tokens, "qe01")).json()["data"]
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                       json={"part_number": f"QE2-{uuid.uuid4().hex[:8]}",
                             "name": "Slice2 Part",
                             "revision_code": "A"}).json()
    me = client.get("/api/v1/auth/me",
                    headers=auth(tokens, "qe01")).json()
    qe_id = me["id"] if "id" in me else me["user"]["id"]
    ncr = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"), json={
        "client_event_id": f"qe2-{uuid.uuid4().hex}",
        "machine_id": machines[0]["id"], "part_id": part["id"],
        "part_revision_id": part["revisions"][0]["id"],
        "severity": "MAJOR", "problem_statement": "slice2 flash",
        "containment_summary": "lot held", "owner_id": qe_id})
    assert ncr.status_code == 201, ncr.text
    nid = ncr.json()["id"]
    for stage in ("D2", "D3", "D4"):
        r = client.patch(f"/api/v1/ncr/{nid}/stage",
                         headers=auth(tokens, "qe01"),
                         json={"stage": stage})
        assert r.status_code == 200, r.text
    esc = client.patch(f"/api/v1/ncr/{nid}/severity",
                       headers=auth(tokens, "qe01"),
                       json={"severity": "CRITICAL", "reason": "repeat"})
    assert esc.status_code == 200, esc.text
    # Escalation restarts the discipline: D4 progress does not carry.
    assert esc.json()["current_stage"] == "D1"
    assert esc.json()["containment_summary"] is None
    # Owner cannot record effectiveness on own NCR (four-eyes).
    eff = client.post(f"/api/v1/ncr/{nid}/effectiveness",
                      headers=auth(tokens, "qe01"),
                      json={"result": "PASS", "note": "self check"})
    assert eff.status_code == 403, eff.text
    # QE cannot close; QM-only sign-off.
    close = client.post(f"/api/v1/ncr/{nid}/close",
                        headers=auth(tokens, "qe01"),
                        json={"closure_note": "qe close"})
    assert close.status_code == 403, close.text
