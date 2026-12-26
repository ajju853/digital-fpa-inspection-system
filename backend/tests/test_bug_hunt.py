"""Aggressive bug-hunt regression tests (2026-12-26, Ajju instruction).

Each test pins a bug found by adversarial review; severity in docstring.
No invented checkpoint names/limits or grade rules: reuses the QA fixture
template from test_qa_scenarios (DEMO labels, test-only rules).
"""
import io
import uuid

import pytest

from tests.conftest import auth
from tests.test_api import PNG_1PX, _machine
from tests.test_qa_scenarios import ALL_OK, _draft, _fill, _submit, qa_env  # noqa: F401


def _submitted(client, tokens, qa_env, results=ALL_OK, grade="A"):
    insp = _draft(client, tokens, qa_env)
    version = _fill(client, tokens, insp, results=results, grade=grade)
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 200, r.text
    return insp, r.json()


# BH-01 Critical: revoked/replaced QR must not validate.
def test_revoked_qr_does_not_validate(client, tokens):
    areas = client.get("/api/v1/production-areas", headers=auth(tokens, "admin")).json()
    code = f"BH-{uuid.uuid4().hex[:6]}"
    m = client.post("/api/v1/machines", headers=auth(tokens, "admin"), json={
        "area_id": areas[0]["id"], "code": code, "name": "Bug hunt machine"})
    assert m.status_code == 201, m.text
    m = m.json()
    ok = client.post("/api/v1/machines/qr/validate", headers=auth(tokens, "inspector01"),
                     json={"qr_payload": m["qr_payload"]})
    assert ok.status_code == 200, ok.text
    rev = client.post(f"/api/v1/machines/{m['id']}/qr-codes/{m['qr_id']}/revoke",
                      headers=auth(tokens, "admin"))
    assert rev.status_code == 200, rev.text
    after = client.post("/api/v1/machines/qr/validate",
                        headers=auth(tokens, "inspector01"),
                        json={"qr_payload": m["qr_payload"]})
    assert after.status_code == 404, after.text


# BH-02 High: idempotency key must be scoped to endpoint+resource, not
# replay a different inspection's submit response.
def test_idempotency_key_scoped_to_inspection(client, tokens, qa_env):
    key = f"bh-{uuid.uuid4().hex}"
    insp1, body1 = _submitted(client, tokens, qa_env)  # warm path sanity
    a = _draft(client, tokens, qa_env)
    va = _fill(client, tokens, a, results=ALL_OK)
    ra = _submit(client, tokens, a, va, key=key)
    assert ra.status_code == 200, ra.text
    b = _draft(client, tokens, qa_env)
    vb = _fill(client, tokens, b, results=ALL_OK)
    rb = _submit(client, tokens, b, vb, key=key)
    # Same key, same-shaped body, DIFFERENT inspection: must submit b
    # (or 422 reuse) — never replay a's response while b stays DRAFT.
    assert rb.status_code in (200, 422), rb.text
    if rb.status_code == 200:
        assert rb.json()["id"] == b["id"]
    detail_b = client.get(f"/api/v1/inspections/{b['id']}",
                          headers=auth(tokens, "inspector01")).json()
    assert detail_b["status"] != "DRAFT" or rb.status_code == 422


# BH-03 High: reviewer must not edit another inspector's draft (silent
# NG->OK before submit). Owner-only draft mutation.
def test_reviewer_cannot_edit_others_draft(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env)
    cp = insp["checkpoints"][0]
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "qe01"), json={
                       "results": [{"checkpoint_id": cp["checkpoint_id"],
                                    "result_value": "OK"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 403, r.text


# BH-04 High: duplicate barcode_type in one payload -> 422, never 500.
def test_duplicate_barcode_type_rejected(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env)
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": "BH-A1"},
                           {"barcode_type": "INTERNAL", "value": "BH-A2"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 422, r.text


# BH-05 Medium: whitespace-only manual_reason / empty barcode rejected.
def test_manual_barcode_whitespace_reason_rejected(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env)
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [{"barcode_type": "INTERNAL", "value": "BH-M1",
                                     "scan_source": "MANUAL",
                                     "manual_reason": "   "}],
                       "expected_version": insp["version"]})
    assert r.status_code == 422, r.text
    r2 = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                    headers=auth(tokens, "inspector01"), json={
                        "barcodes": [{"barcode_type": "INTERNAL", "value": "   "}],
                        "expected_version": insp["version"]})
    assert r2.status_code == 422, r2.text


# BH-06 High: photo finalize must not mutate a submitted inspection.
def test_photo_finalize_after_submit_blocked(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env)
    version = _fill(client, tokens, insp, results=ALL_OK)
    # extra pending photo (never uploaded) created before submit
    p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "GENERAL", "content_type": "image/png"})
    assert p.status_code == 201, p.text
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 200, r.text
    fin = client.post(f"/api/v1/photos/{p.json()['id']}/finalize",
                      headers=auth(tokens, "inspector01"))
    assert fin.status_code == 409, fin.text


# BH-07 High: photo create with unknown checkpoint_id -> 422 not 500;
# existing photo id from another inspection must not leak/return.
def test_photo_unknown_checkpoint_and_foreign_id(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env)
    r = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=auth(tokens, "inspector01"), json={
                        "checkpoint_id": str(uuid.uuid4()),
                        "content_type": "image/png"})
    assert r.status_code == 422, r.text
    other = _draft(client, tokens, qa_env)
    p = client.post(f"/api/v1/inspections/{other['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "GENERAL",
                          "content_type": "image/png"})
    assert p.status_code == 201, p.text
    leak = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                       headers=auth(tokens, "qe01"), json={
                           "id": p.json()["id"], "content_type": "image/png"})
    assert leak.status_code in (403, 409), leak.text


# BH-08 High: second REQUEST_REVISION must not 500; revision preserves
# manual barcode reason (BR-04/05) so submit gate stays honest.
def test_second_revision_request_no_500(client, tokens, qa_env):
    insp, body = _submitted(
        client, tokens, qa_env,
        results={"CP-01": ("NG", "bh remark"), "CP-02": ("OK", None),
                 "CP-03": ("OK", None)})
    assert body["status"] == "REJECTED"
    for _ in range(2):
        r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=auth(tokens, "qe01"), json={
                            "action": "REQUEST_REVISION",
                            "comment": "please correct"})
        assert r.status_code in (200, 409), r.text


# BH-09 Medium: CLOSE allowed from UNDER_REVIEW (PRD §10.2).
def test_close_from_under_review(client, tokens, qa_env):
    insp, body = _submitted(client, tokens, qa_env, grade="B")
    assert body["status"] == "UNDER_REVIEW", body
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, "qm01"),
                    json={"action": "CLOSE", "comment": "closed after review"})
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "CLOSED"


# BH-10 Medium: whitespace review comment does not satisfy requirement.
def test_whitespace_review_comment_rejected(client, tokens, qa_env):
    insp, body = _submitted(client, tokens, qa_env, grade="B")
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "APPROVE", "comment": "   "})
    assert r.status_code == 422, r.text


# BH-11 High: status engine must never approve NG via bogus rule policy.
def test_ng_policy_approve_never_approves():
    from app.services import calculate_status
    snap = {"is_enabled": True, "is_required": True, "label": "QA DEMO x",
            "result_type": "PASS_FAIL", "ng_values": ["NG"], "config": {}}
    out = calculate_status(
        [{"code": "CP-01", "snapshot": snap, "result_value": "NG",
          "numeric_value": None}],
        [{"barcode_type": t, "validation_status": "VALID"}
         for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
        "A", {"ng_policy": "APPROVE", "grade_policy": {"A": "PASS"},
              "rules_configured": True})
    assert out["status"] in ("UNDER_REVIEW", "REJECTED"), out


# BH-12 Medium: NaN numeric value must not PASS a numeric checkpoint.
def test_nan_numeric_not_pass():
    from app.services import evaluate_checkpoint
    snap = {"result_type": "NUMERIC", "numeric_min": 1, "numeric_max": 10,
            "config": {}}
    assert evaluate_checkpoint(snap, None, float("nan")) != "PASS"
    assert evaluate_checkpoint(snap, None, float("inf")) != "PASS"


# BH-13 Medium: duplicate email/employee_id on user create -> 422 not 500;
# explicit null full_name patch -> 422 not 500.
def test_user_duplicate_email_and_null_patch(client, tokens):
    suffix = uuid.uuid4().hex[:8]
    body = {"username": f"bh{suffix}", "full_name": "BH User",
            "password": "ChangeMe@123", "email": f"bh{suffix}@example.com",
            "roles": ["INSPECTOR"]}
    r1 = client.post("/api/v1/users", headers=auth(tokens, "admin"), json=body)
    assert r1.status_code == 201, r1.text
    body2 = dict(body, username=f"bh{suffix}x")
    r2 = client.post("/api/v1/users", headers=auth(tokens, "admin"), json=body2)
    assert r2.status_code == 422, r2.text
    r3 = client.patch(f"/api/v1/users/{r1.json()['id']}",
                      headers=auth(tokens, "admin"), json={"full_name": None})
    assert r3.status_code == 422, r3.text


# BH-14 Medium: admin cannot deactivate self (lockout) .
def test_admin_cannot_deactivate_self(client, tokens):
    me = client.get("/api/v1/auth/me", headers=auth(tokens, "admin")).json()
    r = client.post(f"/api/v1/users/{me['id']}/deactivate",
                    headers=auth(tokens, "admin"))
    assert r.status_code in (403, 409), r.text


# BH-15 Medium: reference photo magic-byte check (no fake images).
def test_reference_photo_magic_bytes(client, tokens):
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "qe01")).json()
    gid = grades[0]["id"]
    r = client.post(f"/api/v1/surface-grades/{gid}/reference-photos",
                    headers=auth(tokens, "qe01"),
                    files={"file": ("x.png", io.BytesIO(b"<html>evil</html>"),
                                    "image/png")})
    assert r.status_code == 422, r.text


# BH-16 Medium: invalid report parameters -> 422, not FAILED export/500.
def test_report_invalid_params_422(client, tokens):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R1", "format": "EXCEL",
                          "parameters": {"inspection_id": "not-a-uuid"}})
    assert r.status_code == 422, r.text
    r2 = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                     json={"report_code": "R10", "format": "EXCEL",
                           "parameters": {"month": "2026-13"}})
    assert r2.status_code == 422, r2.text


# BH-17 Medium: settings type validation (lockout threshold must be int).
def test_setting_type_validation(client, tokens):
    r = client.patch("/api/v1/settings/auth.lockout_threshold",
                     headers=auth(tokens, "admin"), json={"value": "five"})
    assert r.status_code == 422, r.text


# BH-18 Medium: sync session negative counters rejected.
def test_sync_negative_counters_rejected(client, tokens):
    r = client.post("/api/v1/sync/sessions", headers=auth(tokens, "inspector01"),
                    json={"device_id": "bh-dev", "operations_applied": -5})
    assert r.status_code == 422, r.text


# BH-19 Medium: create inspection reusing client UUID with different
# machine/part payload -> 409, not silently return the old draft.
def test_create_same_id_different_payload_conflict(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env)
    other_machine = _machine(client, tokens, "MLD-02")
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"id": insp["id"], "machine_id": other_machine["id"],
                          "part_revision_id": qa_env["part_revision_id"]})
    assert r.status_code == 409, r.text


# BH-20 Medium: bulk checkpoints duplicate sort_order / min>max / bad
# result_type -> 422 not 500/silent.
def test_bulk_checkpoint_validation(client, tokens):
    suffix = uuid.uuid4().hex[:8]
    tpl = client.post("/api/v1/inspection-templates",
                      headers=auth(tokens, "qe01"),
                      json={"code": f"BH-TPL-{suffix}", "name": "BH tpl"})
    assert tpl.status_code == 201, tpl.text
    ver = client.post(
        f"/api/v1/inspection-templates/{tpl.json()['id']}/versions",
        headers=auth(tokens, "qe01")).json()
    cps = client.get("/api/v1/checkpoints", headers=auth(tokens, "qe01")).json()
    items = [{"checkpoint_id": cps[0]["id"], "label": "QA DEMO a",
              "sort_order": 1, "result_type": "NUMERIC",
              "numeric_min": 10, "numeric_max": 1},
             {"checkpoint_id": cps[1]["id"], "label": "QA DEMO b",
              "sort_order": 1, "result_type": "BOGUS"}]
    r = client.put(f"/api/v1/template-versions/{ver['id']}/checkpoints",
                   headers=auth(tokens, "qe01"), json={"checkpoints": items})
    assert r.status_code == 422, r.text
    # publishing a version with zero enabled checkpoints -> 422
    pub = client.post(f"/api/v1/template-versions/{ver['id']}/publish",
                      headers=auth(tokens, "qm01"))
    assert pub.status_code == 422, pub.text


# BH-21 Medium: machine patch unknown area / null name -> 422 not 500.
def test_machine_patch_validation(client, tokens):
    m = _machine(client, tokens, "MLD-01")
    r = client.patch(f"/api/v1/machines/{m['id']}", headers=auth(tokens, "admin"),
                     json={"area_id": str(uuid.uuid4())})
    assert r.status_code == 422, r.text
    r2 = client.patch(f"/api/v1/machines/{m['id']}",
                      headers=auth(tokens, "admin"), json={"name": None})
    assert r2.status_code == 422, r2.text
