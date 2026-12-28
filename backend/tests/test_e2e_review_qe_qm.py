"""E2E testing area 4/10: Review / QE / QM.

Review queue (FIFO, filters, cursor), approve / reject-confirm /
escalate (under-review) / close rules, four-eyes, revision flow
audited end to end, notifications, and role gating 403s — all through
the public API with DEMO data only. Helpers are reused from the
lifecycle E2E module (real draft -> fill -> photos -> submit journeys).
"""
import uuid

from tests.conftest import auth
from tests.test_e2e_lifecycle import (_detail, _draft, _notifs, _review,
                                      _submit, _submitted)


def _queue(client, tokens, user="qe01", qs="limit=100"):
    r = client.get(f"/api/v1/reviews/queue?{qs}", headers=auth(tokens, user))
    assert r.status_code == 200, r.text
    return r.json()


def _audit(client, tokens, insp_id, action):
    r = client.get(
        f"/api/v1/audit-logs?entity_type=inspection&entity_id={insp_id}"
        f"&action={action}&limit=50", headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ------------------------------------------------------------------- queue

def test_queue_default_fifo_filter_and_cursor(client, tokens):
    first, b1 = _submitted(client, tokens, "MLD-10", ng_code="CP-03",
                           ng_remark="queue NG one")
    second, b2 = _submitted(client, tokens, "MLD-11", grade="B")
    assert b1["status"] == "REJECTED" and b2["status"] == "UNDER_REVIEW"
    draft = _draft(client, tokens, "MLD-12")

    page = _queue(client, tokens)
    ids = [i["id"] for i in page["data"]]
    assert first["id"] in ids and second["id"] in ids
    assert draft["id"] not in ids  # drafts never enter the review queue
    assert all(i["status"] in ("REJECTED", "UNDER_REVIEW")
               for i in page["data"])
    # FIFO: the earlier submission is ahead of the later one.
    assert ids.index(first["id"]) < ids.index(second["id"])

    # Single-status filter (case-insensitive) returns only that status.
    rejected = _queue(client, tokens, qs="status=rejected&limit=100")
    assert first["id"] in [i["id"] for i in rejected["data"]]
    assert all(i["status"] == "REJECTED" for i in rejected["data"])

    # Cursor pagination: walk limit=1 pages, no duplicates, no skips
    # of the two records created here.
    seen, cursor = [], None
    for _ in range(50):
        qs = "limit=1" + (f"&cursor={cursor}" if cursor else "")
        p = _queue(client, tokens, qs=qs)
        seen += [i["id"] for i in p["data"]]
        cursor = p.get("next_cursor")
        if not cursor:
            break
    assert len(seen) == len(set(seen)), "cursor pages duplicated rows"
    assert first["id"] in seen and second["id"] in seen

    # Unknown status is a loud 422, never a silently empty queue.
    bad = client.get("/api/v1/reviews/queue?status=BOGUS",
                     headers=auth(tokens, "qe01"))
    assert bad.status_code == 422, bad.text
    # Limit bounds are enforced.
    assert client.get("/api/v1/reviews/queue?limit=0",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get("/api/v1/reviews/queue?limit=101",
                      headers=auth(tokens, "qe01")).status_code == 422


def test_queue_excludes_decided_and_closed(client, tokens):
    insp, _ = _submitted(client, tokens, "MLD-13", grade="B")
    assert insp["id"] in [i["id"] for i in _queue(client, tokens)["data"]]
    assert _review(client, tokens, insp["id"], "APPROVE").status_code == 200
    assert insp["id"] not in [i["id"] for i in _queue(client, tokens)["data"]]
    # Explicit status filter can still list decided records for QE/QM.
    approved = _queue(client, tokens, qs="status=APPROVED&limit=100")
    assert insp["id"] in [i["id"] for i in approved["data"]]


# ------------------------------------------------------------- role gating

def test_role_gating_403s_queue_review_close(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-14", grade="B")
    assert body["status"] == "UNDER_REVIEW"
    # Inspector: no review area. Admin: queue View only (matrix
    # Review View) — deciding/closing stays 403 (separation of duties).
    assert client.get("/api/v1/reviews/queue",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/reviews/queue",
                      headers=auth(tokens, "admin")).status_code == 200
    for user in ("inspector01", "admin"):
        assert _review(client, tokens, insp["id"], "APPROVE",
                       user=user).status_code == 403
        assert client.post(f"/api/v1/inspections/{insp['id']}/close",
                           headers=auth(tokens, user),
                           json={"action": "CLOSE",
                                 "comment": "x"}).status_code == 403
    # Unauthenticated: 401 everywhere in the review area.
    assert client.get("/api/v1/reviews/queue").status_code == 401
    assert client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       json={"action": "APPROVE",
                             "comment": "x"}).status_code == 401
    assert client.post(f"/api/v1/inspections/{insp['id']}/close",
                       json={"comment": "x"}).status_code == 401
    # QE and QM both hold inspections:review.
    for user in ("qe01", "qm01"):
        assert client.get("/api/v1/reviews/queue",
                          headers=auth(tokens, user)).status_code == 200
    # Forbidden attempts changed nothing.
    assert _detail(client, tokens, insp["id"])["status"] == "UNDER_REVIEW"


# ------------------------------------------------------- approve / reject

def test_approve_under_review_audited_and_notified(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-15", grade="B")
    assert body["status"] == "UNDER_REVIEW"
    resp = client.post(
        f"/api/v1/inspections/{insp['id']}/reviews",
        headers=auth(tokens, "qm01"),
        json={"action": " approve ", "reason_code": "CONCESSION-1",
              "comment": "QM concession approved"})
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert (out["from_status"], out["to_status"]) == ("UNDER_REVIEW",
                                                      "APPROVED")
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "APPROVED"
    review = next(r for r in detail["reviews"] if r["id"] == out["review_id"])
    assert review["action"] == "APPROVE"
    assert review["reason_code"] == "CONCESSION-1"
    assert review["comment"] == "QM concession approved"
    # Inspector notified; audit carries the decision evidence.
    assert any(n["type"] == "INSPECTION_APPROVED"
               for n in _notifs(client, tokens, "inspector01", insp["id"]))
    rows = _audit(client, tokens, insp["id"], "REVIEW_APPROVE")
    assert len(rows) == 1
    after = rows[0]["after"] or {}
    assert after["status"] == "APPROVED"
    assert after["comment"] == "QM concession approved"
    assert after["reason_code"] == "CONCESSION-1"
    assert after["review_id"] == out["review_id"]


def test_reject_confirm_and_escalate_to_under_review(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-16", ng_code="CP-04",
                            ng_remark="escalation NG")
    assert body["status"] == "REJECTED"
    # Escalate needs a recorded reason (web enforces; backend must too).
    assert _review(client, tokens, insp["id"], "ESCALATE",
                   comment="  ").status_code == 422
    assert _review(client, tokens, insp["id"], "ESCALATE",
                   comment=None).status_code == 422
    resp = _review(client, tokens, insp["id"], "ESCALATE",
                   comment="borderline, QM to decide")
    assert resp.status_code == 200, resp.text
    assert (resp.json()["from_status"], resp.json()["to_status"]) == (
        "REJECTED", "UNDER_REVIEW")
    assert insp["id"] in [i["id"] for i in _queue(client, tokens)["data"]]
    # Escalation reaches the QM pool (and the inspector is kept informed).
    assert any(n["type"] == "ESCALATION"
               for n in _notifs(client, tokens, "qm01", insp["id"]))
    assert any(n["type"] in ("ESCALATION", "REVIEW_UPDATED")
               for n in _notifs(client, tokens, "inspector01", insp["id"]))
    # Escalating an already-under-review record is a state conflict.
    assert _review(client, tokens, insp["id"], "ESCALATE").status_code == 409
    # QM confirms the rejection from UNDER_REVIEW.
    resp = _review(client, tokens, insp["id"], "REJECT_CONFIRM", user="qm01",
                   comment="rejection upheld by QM")
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "REJECTED"
    assert any(n["type"] == "INSPECTION_REJECTED"
               for n in _notifs(client, tokens, "inspector01", insp["id"]))
    assert len(_audit(client, tokens, insp["id"],
                      "REVIEW_REJECT_CONFIRM")) == 1
    assert len(_audit(client, tokens, insp["id"], "REVIEW_ESCALATE")) == 1


def test_review_input_validation(client, tokens):
    insp, _ = _submitted(client, tokens, "MLD-17", grade="B")
    # Unknown action / missing action / unknown inspection / bad UUID.
    assert _review(client, tokens, insp["id"],
                   "DELETE_EVERYTHING").status_code == 422
    assert client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       headers=auth(tokens, "qe01"),
                       json={"comment": "no action"}).status_code == 422
    assert _review(client, tokens, str(uuid.uuid4()),
                   "APPROVE").status_code == 404
    assert _review(client, tokens, "not-a-uuid", "APPROVE").status_code == 422
    # reason_code longer than the DB column (64) is 422, never a 500.
    resp = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       headers=auth(tokens, "qe01"),
                       json={"action": "COMMENT", "comment": "note",
                             "reason_code": "X" * 65})
    assert resp.status_code == 422, resp.text
    # Blank comments are refused for every action, COMMENT included.
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION",
                   "CLOSE", "COMMENT"):
        assert _review(client, tokens, insp["id"], action,
                       comment="").status_code == 422, action
    assert _detail(client, tokens, insp["id"])["status"] == "UNDER_REVIEW"


# -------------------------------------------------------------------- close

def test_close_rules_from_each_decided_state(client, tokens):
    # APPROVED -> CLOSED via the dedicated endpoint (no action field).
    insp, _ = _submitted(client, tokens, "MLD-18", grade="B")
    assert _review(client, tokens, insp["id"], "APPROVE").status_code == 200
    resp = client.post(f"/api/v1/inspections/{insp['id']}/close",
                       headers=auth(tokens, "qm01"),
                       json={"comment": "review complete, closing"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "CLOSED"
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "CLOSED" and detail["closed_at"]
    assert any(n["type"] == "INSPECTION_CLOSED"
               for n in _notifs(client, tokens, "inspector01", insp["id"]))
    assert len(_audit(client, tokens, insp["id"], "REVIEW_CLOSE")) == 1
    # CLOSED is terminal for decisions; only COMMENT remains.
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION",
                   "ESCALATE", "CLOSE"):
        assert _review(client, tokens, insp["id"], action).status_code == 409, action
    assert _review(client, tokens, insp["id"], "COMMENT",
                   comment="post-close note").status_code == 200

    # REJECTED -> CLOSED (disposition recorded).
    insp2, b2 = _submitted(client, tokens, "MLD-19", ng_code="CP-08",
                           ng_remark="close rejected NG")
    assert b2["status"] == "REJECTED"
    assert _review(client, tokens, insp2["id"], "CLOSE",
                   comment="scrapped per disposition").status_code == 200
    assert _detail(client, tokens, insp2["id"])["status"] == "CLOSED"

    # UNDER_REVIEW -> CLOSED is allowed by PRD §10.2 (closed with reason).
    insp3, b3 = _submitted(client, tokens, "MLD-20", grade="B")
    assert b3["status"] == "UNDER_REVIEW"
    assert _review(client, tokens, insp3["id"], "CLOSE", user="qm01",
                   comment="superseded by re-inspection").status_code == 200
    assert _detail(client, tokens, insp3["id"])["status"] == "CLOSED"

    # DRAFT can never be closed / approved directly (prohibited transition).
    draft = _draft(client, tokens, "MLD-21")
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION",
                   "ESCALATE", "CLOSE"):
        assert _review(client, tokens, draft["id"],
                       action).status_code == 409, action
    assert _detail(client, tokens, draft["id"], user="inspector01")["status"] == "DRAFT"


def test_prohibited_transition_attempts_are_audit_logged(client, tokens):
    # PRD §10.2: prohibited transitions must be rejected AND audit-logged.
    draft = _draft(client, tokens, "MLD-22")
    assert _review(client, tokens, draft["id"], "APPROVE",
                   comment="skip the queue").status_code == 409
    rows = _audit(client, tokens, draft["id"], "REVIEW_ATTEMPT_REJECTED")
    assert len(rows) == 1
    after = rows[0]["after"] or {}
    assert after["action"] == "APPROVE" and after["status"] == "DRAFT"


# --------------------------------------------------------------- four-eyes

def test_four_eyes_qe_and_qm_own_records(client, tokens):
    # QE submits an NG record: every decision on it is four-eyes blocked,
    # ESCALATE included; the attempt is audit-logged.
    insp, body = _submitted(client, tokens, "ASM-01", user="qe01",
                            ng_code="CP-09", ng_remark="own NG")
    assert body["status"] == "REJECTED"
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION",
                   "ESCALATE", "CLOSE"):
        resp = _review(client, tokens, insp["id"], action, user="qe01",
                       comment="own work")
        assert resp.status_code == 403, (action, resp.text)
        assert "Four-eyes" in resp.json()["error"]["message"]
    assert len(_audit(client, tokens, insp["id"],
                      "REVIEW_ATTEMPT_REJECTED")) == 5
    assert _detail(client, tokens, insp["id"])["status"] == "REJECTED"
    # QM (not the submitter) can decide it.
    assert _review(client, tokens, insp["id"], "ESCALATE", user="qm01",
                   comment="QM taking this up").status_code == 200

    # QM's own submission is equally blocked for QM (no silent override).
    insp2, _ = _submitted(client, tokens, "ASM-02", user="qm01", grade="B")
    resp = _review(client, tokens, insp2["id"], "APPROVE", user="qm01",
                   comment="I checked it myself")
    assert resp.status_code == 403, resp.text
    assert _review(client, tokens, insp2["id"], "APPROVE", user="qe01",
                   comment="independent QE review").status_code == 200


def test_four_eyes_setting_off_allows_self_review(client, tokens):
    # SEC-FPA-006: an Administrator alone can no longer disable
    # four-eyes (that was a plant-wide self-approval bypass); QM
    # cannot either (settings:read only). Self-review stays blocked.
    insp, _ = _submitted(client, tokens, "ASM-03", user="qe01", grade="B")
    assert client.patch("/api/v1/settings/review.four_eyes",
                        headers=auth(tokens, "qm01"),
                        json={"value": False}).status_code == 403
    r = client.patch("/api/v1/settings/review.four_eyes",
                     headers=auth(tokens, "admin"),
                     json={"value": False})
    assert r.status_code == 403, r.text
    resp = _review(client, tokens, insp["id"], "APPROVE", user="qe01",
                   comment="self review attempt")
    assert resp.status_code == 403, resp.text


# ------------------------------------------------------------------ comment

def test_comment_notifies_inspector_without_state_change(client, tokens):
    insp, _ = _submitted(client, tokens, "ASM-04", grade="B")
    before = _detail(client, tokens, insp["id"])
    resp = _review(client, tokens, insp["id"], "COMMENT",
                   comment="please attach traveller copy")
    assert resp.status_code == 200, resp.text
    assert resp.json()["from_status"] == resp.json()["to_status"]
    after = _detail(client, tokens, insp["id"])
    assert after["status"] == before["status"]
    assert after["version"] == before["version"]
    assert any(r["action"] == "COMMENT"
               and r["comment"] == "please attach traveller copy"
               for r in after["reviews"])
    notes = [n for n in _notifs(client, tokens, "inspector01", insp["id"])
             if n["type"] == "REVIEW_COMMENT"]
    assert len(notes) == 1 and "traveller" in notes[0]["body"]
    # Unread plumbing: the comment notification is unread, then readable.
    assert notes[0]["is_read"] is False
    r = client.post(f"/api/v1/notifications/{notes[0]['id']}/read",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200, r.text


# ----------------------------------------------------------------- revision

def test_revision_flow_audited_under_review_to_close(client, tokens):
    insp, body = _submitted(client, tokens, "ASM-05", grade="B")
    assert body["status"] == "UNDER_REVIEW"
    resp = _review(client, tokens, insp["id"], "REQUEST_REVISION",
                   comment="grade evidence unclear, re-inspect")
    assert resp.status_code == 200, resp.text
    revision_id = resp.json()["revision_inspection_id"]
    assert revision_id
    # Audit names the revision record + reason (traceable chain).
    rows = _audit(client, tokens, insp["id"], "REVIEW_REQUEST_REVISION")
    assert len(rows) == 1
    after = rows[0]["after"] or {}
    assert after["revision_inspection_id"] == revision_id
    assert after["comment"] == "grade evidence unclear, re-inspect"
    # Inspector notified against the new draft; original stays queued.
    assert any(n["type"] == "CORRECTION_REQUESTED"
               for n in _notifs(client, tokens, "inspector01", revision_id))
    assert insp["id"] in [i["id"] for i in _queue(client, tokens)["data"]]

    revision = _detail(client, tokens, revision_id, user="inspector01")
    assert revision["status"] == "DRAFT"
    submitted = _submit(client, tokens, {"id": revision_id},
                        revision["version"])
    assert submitted.status_code == 200, submitted.text
    chain = client.get(f"/api/v1/inspections/{insp['id']}/revisions",
                       headers=auth(tokens, "inspector01"))
    assert chain.status_code == 200, chain.text
    entry = next(r for r in chain.json()
                 if r["superseding_inspection_id"] == revision_id)
    assert entry["status"] == "COMPLETED"
    # Approve the correction, then close the superseded original.
    assert _review(client, tokens, revision_id, "APPROVE",
                   comment="correction verified").status_code == 200
    assert _review(client, tokens, insp["id"], "CLOSE", user="qm01",
                   comment="superseded by corrected revision").status_code == 200
    assert insp["id"] not in [i["id"] for i in _queue(client, tokens)["data"]]


def test_revisions_list_visibility(client, tokens):
    # QE-owned record: a plain inspector must not see its revision chain.
    insp, _ = _submitted(client, tokens, "ASM-06", user="qe01", grade="B")
    r = client.get(f"/api/v1/inspections/{insp['id']}/revisions",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code in (403, 404), r.text
    for user in ("qe01", "qm01"):
        assert client.get(f"/api/v1/inspections/{insp['id']}/revisions",
                          headers=auth(tokens, user)).status_code == 200
    assert client.get(f"/api/v1/inspections/{insp['id']}/revisions"
                      ).status_code == 401


def test_double_reject_confirm_409_but_escalate_rearms(client, tokens):
    """Sequential double-tap REJECT_CONFIRM (no idempotency key) must not
    duplicate the review; ESCALATE re-arms a legitimate re-confirm."""
    insp, body = _submitted(client, tokens, "MLD-17", ng_code="CP-05",
                            ng_remark="double confirm NG")
    assert body["status"] == "REJECTED"
    assert _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   comment="NG confirmed").status_code == 200
    assert _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   comment="double tap").status_code == 409
    detail = _detail(client, tokens, insp["id"])
    assert [r["action"] for r in detail["reviews"]] == ["REJECT_CONFIRM"]
    # Escalate -> UNDER_REVIEW -> confirm again is a new disposition.
    assert _review(client, tokens, insp["id"], "ESCALATE",
                   comment="QM to re-check").status_code == 200
    assert _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   user="qm01", comment="rejection upheld").status_code == 200
    assert _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   user="qm01", comment="double tap").status_code == 409
