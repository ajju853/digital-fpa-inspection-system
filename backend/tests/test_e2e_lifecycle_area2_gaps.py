"""E2E area 2/10 gap coverage: inspection lifecycle.

Complements test_e2e_lifecycle / test_mandatory_gates /
test_placeholder_checkpoints / test_e2e_concurrency_submit with the
combinations those suites do not pin down:

- configured-template all-OK happy path auto-APPROVED with exact
  status_reasons (test-fixture labels/rules only, part-scoped);
- combined incomplete gate: every missing class listed once, draft
  untouched (version / number / status);
- exact status_reasons for placeholder all-OK (no auto-approve) and
  mandatory-NG + grade-C, persisted identically on detail;
- idempotency: a 422 attempt must not burn the key, replay after a QE
  decision returns the original submit body, key reuse on another
  inspection is refused;
- parallel submits of the SAME inspection (same key / no key) and
  submit-vs-delete race: exactly one effect, no 5xx;
- draft/delete rules: non-owner cannot delete, owner delete removes
  the draft everywhere (detail/list/photo/submit), audit survives,
  second delete is a clean 404.
"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import attach_barcode_photos, auth
from tests.test_e2e_lifecycle import (_complete, _detail, _draft, _review,
                                      _submit)

# TEST FIXTURE ONLY: part-scoped template + rules chosen to exercise the
# status engine. Not company checkpoint names/limits or grade rules;
# production placeholders/rules remain unconfigured (covered elsewhere).
FIXTURE_RULES = {"ng_policy": "REJECT",
                 "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
                 "barcode_policy": {"invalid_format": "BLOCK",
                                    "duplicate": "WARN"},
                 "required_photo_policy": "BLOCK",
                 "rules_configured": True}


def _configured_part(client, tokens):
    suffix = uuid.uuid4().hex[:8]
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"A2-{suffix}", "name": "Area2 Fixture Part",
        "revision_code": "A"})
    assert part.status_code == 201, part.text
    part = part.json()
    template = client.post("/api/v1/inspection-templates",
                           headers=auth(tokens, "qm01"), json={
                               "code": f"A2-TPL-{suffix}",
                               "name": "Area2 fixture template",
                               "part_id": part["id"]})
    assert template.status_code == 201, template.text
    version = client.post(
        f"/api/v1/inspection-templates/{template.json()['id']}/versions",
        headers=auth(tokens, "qm01"))
    assert version.status_code == 201, version.text
    version = version.json()
    checkpoints = client.get("/api/v1/checkpoints",
                             headers=auth(tokens, "qe01")).json()
    items = [{"checkpoint_id": cp["id"],
              "label": f"Area2 configured checkpoint {cp['code']} (fixture)",
              "result_type": "PASS_FAIL", "is_required": True,
              "is_enabled": True, "sort_order": i + 1,
              "ng_values": ["NG"], "config": {}}
             for i, cp in enumerate(
                 sorted(checkpoints, key=lambda c: c["code"]))]
    bulk = client.put(f"/api/v1/template-versions/{version['id']}/checkpoints",
                      headers=auth(tokens, "qm01"),
                      json={"checkpoints": items})
    assert bulk.status_code == 200, bulk.text
    patched = client.patch(f"/api/v1/template-versions/{version['id']}",
                           headers=auth(tokens, "qm01"),
                           json={"rule_set": FIXTURE_RULES})
    assert patched.status_code == 200, patched.text
    published = client.post(f"/api/v1/template-versions/{version['id']}/publish",
                            headers=auth(tokens, "qm01"))
    assert published.status_code == 200, published.text
    return part


def _parallel(jobs):
    barrier = threading.Barrier(len(jobs))

    def run(job):
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait(timeout=60)
            return job(c)

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        return list(ex.map(run, jobs))


def _audit(client, tokens, insp_id, action):
    r = client.get(
        f"/api/v1/audit-logs?entity_type=inspection&entity_id={insp_id}"
        f"&action={action}&limit=50", headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ------------------------------------------------------------ happy path

def test_configured_all_ok_auto_approved_exact_reasons(client, tokens):
    part = _configured_part(client, tokens)
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-10")
    r = client.post("/api/v1/inspections",
                    headers=auth(tokens, "inspector01"), json={
                        "machine_id": machine["id"],
                        "part_revision_id": part["revisions"][0]["id"],
                        "batch_lot": "A2-HAPPY"})
    assert r.status_code == 201, r.text
    insp = r.json()
    version = _complete(client, tokens, insp)
    submitted = _submit(client, tokens, insp, version)
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "APPROVED"
    assert body["inspection_number"].startswith("FPA-")
    assert body["status_reasons"] == [
        {"code": "ALL_RULES_PASSED",
         "message": "All configured rules passed"}]
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "APPROVED"
    assert detail["status_reasons"] == body["status_reasons"]
    assert {c["verdict"] for c in detail["checkpoints"]} == {"PASS"}
    assert detail["submitted_at"] is not None


def test_placeholder_all_ok_never_auto_approves_exact_reasons(client, tokens):
    # Seeded global template = DEMO/UNAPPROVED [QE TO CONFIGURE]
    # placeholders + unconfigured rules: all-OK must route to review.
    insp = _draft(client, tokens, "MLD-11")
    assert all("QE TO CONFIGURE" in c["label"] for c in insp["checkpoints"])
    version = _complete(client, tokens, insp)
    submitted = _submit(client, tokens, insp, version)
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "UNDER_REVIEW"
    # Seeded manual-review rules: grade A itself routes to REVIEW and
    # the unconfigured placeholder criteria add RULES_NOT_CONFIGURED.
    assert [r["code"] for r in body["status_reasons"]] == [
        "GRADE_OUTCOME", "RULES_NOT_CONFIGURED"]
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "UNDER_REVIEW"
    assert detail["status_reasons"] == body["status_reasons"]


def test_mandatory_ng_plus_grade_c_reasons_complete_and_persisted(
        client, tokens):
    insp = _draft(client, tokens, "MLD-12")
    version = _complete(client, tokens, insp, ng_code="CP-03",
                        ng_remark="area2 crack", grade="C")
    submitted = _submit(client, tokens, insp, version)
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "REJECTED"
    codes = [r["code"] for r in body["status_reasons"]]
    assert codes == ["NG_CHECKPOINT", "GRADE_OUTCOME", "RULES_NOT_CONFIGURED"]
    ng = body["status_reasons"][0]
    assert ng["checkpoint"] == "CP-03" and ng["mandatory"] is True
    assert body["status_reasons"][1]["grade"] == "C"
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "REJECTED"
    assert detail["status_reasons"] == body["status_reasons"]


# ---------------------------------------------------------- incomplete gate

def test_combined_incomplete_lists_every_missing_once_draft_untouched(
        client, tokens):
    insp = _draft(client, tokens, "MLD-13")
    resp = _submit(client, tokens, insp, insp["version"])
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "INCOMPLETE_INSPECTION"
    missing = resp.json()["error"]["details"]["missing"]
    assert len(missing) == len(set(missing)), missing  # no duplicates
    expected = ({f"checkpoint:CP-{i:02d}" for i in range(1, 21)}
                | {"barcode:INTERNAL", "barcode:EXTERNAL", "barcode:BIN_CARD",
                   "surface_grade",
                   "barcode_photo:INTERNAL", "barcode_photo:EXTERNAL",
                   "barcode_photo:BIN_CARD"})
    assert set(missing) == expected, missing
    detail = _detail(client, tokens, insp["id"], user="inspector01")
    assert detail["status"] == "DRAFT"
    assert detail["version"] == insp["version"]
    assert detail["inspection_number"] is None
    assert detail["submitted_at"] is None
    assert _audit(client, tokens, insp["id"], "INSPECTION_SUBMITTED") == []


def test_barcode_photos_missing_only_gate(client, tokens):
    # Everything complete except the 3 barcode photos: exactly those
    # three gates, nothing else; attaching them unblocks the same draft.
    insp = _draft(client, tokens, "MLD-14")
    version = _complete(client, tokens, insp, photos=False)
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert set(resp.json()["error"]["details"]["missing"]) == {
        "barcode_photo:INTERNAL", "barcode_photo:EXTERNAL",
        "barcode_photo:BIN_CARD"}
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text


# -------------------------------------------------------------- idempotency

def test_failed_submit_does_not_burn_idempotency_key(client, tokens):
    insp = _draft(client, tokens, "MLD-15")
    version = _complete(client, tokens, insp, photos=False)
    key = f"a2-retry-{uuid.uuid4().hex}"
    blocked = _submit(client, tokens, insp, version, key=key)
    assert blocked.status_code == 422, blocked.text
    # Photo upload does not bump the draft version, so the retry is the
    # identical payload under the identical key: it must execute, not
    # replay the 422 and not 422 IDEMPOTENCY_KEY_REUSE.
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    retried = _submit(client, tokens, insp, version, key=key)
    assert retried.status_code == 200, retried.text
    replay = _submit(client, tokens, insp, version, key=key)
    assert replay.status_code == 200, replay.text
    assert replay.json() == retried.json()
    assert len(_audit(client, tokens, insp["id"],
                      "INSPECTION_SUBMITTED")) == 1


def test_replay_after_qe_decision_returns_original_submit_body(
        client, tokens):
    insp = _draft(client, tokens, "MLD-16")
    version = _complete(client, tokens, insp)
    key = f"a2-replay-{uuid.uuid4().hex}"
    first = _submit(client, tokens, insp, version, key=key)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "UNDER_REVIEW"
    approved = _review(client, tokens, insp["id"], "APPROVE",
                       comment="area2 verified")
    assert approved.status_code == 200, approved.text
    replay = _submit(client, tokens, insp, version, key=key)
    assert replay.status_code == 200, replay.text
    # Idempotent replay is the original response, not current state.
    assert replay.json() == first.json()
    assert _detail(client, tokens, insp["id"])["status"] == "APPROVED"
    assert len(_audit(client, tokens, insp["id"],
                      "INSPECTION_SUBMITTED")) == 1


def test_idempotency_key_reuse_on_other_inspection_refused(client, tokens):
    insp = _draft(client, tokens, "MLD-17")
    version = _complete(client, tokens, insp)
    key = f"a2-cross-{uuid.uuid4().hex}"
    assert _submit(client, tokens, insp, version, key=key).status_code == 200
    insp2 = _draft(client, tokens, "MLD-18")
    version2 = _complete(client, tokens, insp2)
    reused = _submit(client, tokens, insp2, version2, key=key)
    assert reused.status_code == 422, reused.text
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
    # The refused reuse must not have submitted the second draft.
    assert _detail(client, tokens, insp2["id"],
                   user="inspector01")["status"] == "DRAFT"


# --------------------------------------------------------- parallel submits

def test_parallel_same_inspection_same_key_one_effect(client, tokens):
    insp = _draft(client, tokens, "MLD-19")
    version = _complete(client, tokens, insp)
    headers = {**auth(tokens, "inspector01"),
               "Idempotency-Key": f"a2-par-{uuid.uuid4().hex}"}
    jobs = [lambda c: c.post(f"/api/v1/inspections/{insp['id']}/submit",
                             headers=headers,
                             json={"expected_version": version})
            for _ in range(8)]
    responses = _parallel(jobs)
    codes = [r.status_code for r in responses]
    assert all(c < 500 for c in codes), [(c, r.text[:200])
                                         for c, r in zip(codes, responses)]
    ok = [r for r in responses if r.status_code == 200]
    # Same key + same payload: every parallel retry replays the one
    # submission, byte-identical — never a second submit, never a 409
    # the offline client would have to reconcile.
    assert codes == [200] * 8, [(c, r.text[:200])
                                for c, r in zip(codes, responses)]
    assert all(r.json() == ok[0].json() for r in ok)
    assert len(_audit(client, tokens, insp["id"],
                      "INSPECTION_SUBMITTED")) == 1
    detail = _detail(client, tokens, insp["id"])
    assert detail["inspection_number"] == ok[0].json()["inspection_number"]
    assert detail["version"] == ok[0].json()["version"]


def test_parallel_same_inspection_no_key_exactly_one_wins(client, tokens):
    insp = _draft(client, tokens, "MLD-20")
    version = _complete(client, tokens, insp)
    headers = auth(tokens, "inspector01")
    jobs = [lambda c: c.post(f"/api/v1/inspections/{insp['id']}/submit",
                             headers=headers,
                             json={"expected_version": version})
            for _ in range(8)]
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200] + [409] * 7, [(r.status_code, r.text[:200])
                                        for r in responses]
    assert len(_audit(client, tokens, insp["id"],
                      "INSPECTION_SUBMITTED")) == 1


def test_parallel_submit_vs_delete_exactly_one_wins(client, tokens):
    insp = _draft(client, tokens, "MLD-21")
    version = _complete(client, tokens, insp)
    headers = auth(tokens, "inspector01")
    jobs = [
        lambda c: c.post(f"/api/v1/inspections/{insp['id']}/submit",
                         headers=headers,
                         json={"expected_version": version}),
        lambda c: c.delete(f"/api/v1/inspections/{insp['id']}",
                           headers=headers),
    ]
    submit_resp, delete_resp = _parallel(jobs)
    assert submit_resp.status_code < 500, submit_resp.text
    assert delete_resp.status_code < 500, delete_resp.text
    winners = [r for r in (submit_resp, delete_resp)
               if r.status_code == 200]
    assert len(winners) == 1, (submit_resp.status_code,
                               delete_resp.status_code)
    loser = delete_resp if submit_resp.status_code == 200 else submit_resp
    assert loser.status_code in (404, 409), loser.text
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01"))
    if submit_resp.status_code == 200:
        assert detail.status_code == 200
        assert detail.json()["status"] == submit_resp.json()["status"]
    else:
        assert detail.status_code == 404


# ------------------------------------------------------------- draft/delete

def test_draft_delete_rules_owner_only_and_fully_removed(client, tokens):
    insp = _draft(client, tokens, "ASM-01")
    version = _complete(client, tokens, insp)
    detail = _detail(client, tokens, insp["id"], user="inspector01")
    photo_id = detail["photos"][0]["id"]
    assert version  # complete draft, still deletable (not submitted)

    # Non-owner reviewer (visible, has delete permission) is refused;
    # the draft is untouched.
    refused = client.delete(f"/api/v1/inspections/{insp['id']}",
                            headers=auth(tokens, "qe01"))
    assert refused.status_code == 403, refused.text
    assert _detail(client, tokens, insp["id"],
                   user="inspector01")["status"] == "DRAFT"
    # Administrator likewise cannot delete another user's draft.
    refused = client.delete(f"/api/v1/inspections/{insp['id']}",
                            headers=auth(tokens, "admin"))
    assert refused.status_code == 403, refused.text

    deleted = client.delete(f"/api/v1/inspections/{insp['id']}",
                            headers=auth(tokens, "inspector01"))
    assert deleted.status_code == 200, deleted.text
    # Gone everywhere: detail (owner + QE), list, photo content, submit,
    # and a second delete is a clean 404, never a 500.
    for user in ("inspector01", "qe01"):
        gone = client.get(f"/api/v1/inspections/{insp['id']}",
                          headers=auth(tokens, user))
        assert gone.status_code == 404, (user, gone.text)
    listed = client.get("/api/v1/inspections?status=DRAFT&page_size=100",
                        headers=auth(tokens, "inspector01"))
    assert listed.status_code == 200, listed.text
    assert insp["id"] not in {i["id"] for i in listed.json()["data"]}
    photo = client.get(f"/api/v1/photos/{photo_id}/content",
                       headers=auth(tokens, "inspector01"))
    assert photo.status_code == 404, photo.text
    assert _submit(client, tokens, insp, version).status_code == 404
    again = client.delete(f"/api/v1/inspections/{insp['id']}",
                          headers=auth(tokens, "inspector01"))
    assert again.status_code == 404, again.text
    # Audit trail of the deletion survives the draft.
    assert len(_audit(client, tokens, insp["id"],
                      "INSPECTION_DRAFT_DELETED")) == 1
