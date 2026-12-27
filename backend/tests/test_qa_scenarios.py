"""QA/Integration workstream (2026-12-26): mock-data scenarios A-J,
negative cases, dashboard=DB cross-check, Excel/PDF report validation.

Scenario fixture design (honest, no invented quality rules):
- A part-scoped QA template is created through the real API by QE (manage)
  + QM (publish), exactly like Quality would configure it. It enables
  CP-01 (required, photo required), CP-02 (required), CP-03 (optional);
  CP-04..CP-20 stay disabled placeholders. Labels say "QA DEMO" — these
  are test-fixture definitions, NOT company checkpoint names/limits.
- The fixture rule_set (NG->REJECT, grade A PASS / B REVIEW / C REJECT)
  is a TEST-ONLY configuration chosen to exercise every status path.
  It is not a production Grade B/C rule; production rules remain
  unconfigured until Quality configures them (unconfigured -> UNDER_REVIEW,
  covered by test_status_engine.py and scenario A2 below).
- Part-scoped template precedence (part > global) means the global
  template and other workstreams' tests are untouched.

Gaps QA-01/02/03/09 found by this suite were fixed in the QA-gaps
workstream (2026-12-26); their tests now run as normal passes.
See docs/QA-REPORT.md.
"""
import base64
import hashlib
import io
import re
import uuid
import zlib

import pytest
from openpyxl import load_workbook
from sqlalchemy import func

from tests.conftest import (attach_barcode_photos,
                            attach_checkpoint_photo, auth, login)
from tests.test_api import PNG_1PX, _machine

QA_RULES = {"ng_policy": "REJECT",
            "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
            "barcode_policy": {"invalid_format": "BLOCK", "duplicate": "WARN"},
            "required_photo_policy": "BLOCK", "rules_configured": True,
            "_qa": "TEST FIXTURE ONLY - not a production quality rule"}


@pytest.fixture(scope="module")
def qa_env(client, tokens):
    """Part + published part-scoped QA template (CP-01/02 required,
    CP-03 optional, CP-01 photo required)."""
    suffix = uuid.uuid4().hex[:8]
    part = client.post("/api/v1/parts", headers=auth(tokens, "qm01"), json={
        "part_number": f"QA-PN-{suffix}", "name": "QA Scenario Part (DEMO)",
        "revision_code": "A"})
    assert part.status_code == 201, part.text
    part = part.json()

    template = client.post("/api/v1/inspection-templates",
                           headers=auth(tokens, "qe01"), json={
                               "code": f"QA-TPL-{suffix}",
                               "name": "QA scenario template (DEMO)",
                               "part_id": part["id"]})
    assert template.status_code == 201, template.text
    template = template.json()

    version = client.post(
        f"/api/v1/inspection-templates/{template['id']}/versions",
        headers=auth(tokens, "qe01"))
    assert version.status_code == 201, version.text
    version = version.json()

    checkpoints = client.get("/api/v1/checkpoints",
                             headers=auth(tokens, "qe01")).json()
    assert len(checkpoints) == 20
    items = []
    for i, cp in enumerate(sorted(checkpoints, key=lambda c: c["code"])):
        # Publish gate: all 20 required checkpoints enabled.
        items.append({
            "checkpoint_id": cp["id"],
            "label": f"QA DEMO checkpoint {cp['code']} (test fixture)",
            "instruction": None, "acceptance_criteria": None,
            "result_type": "PASS_FAIL",
            "is_required": True,
            "is_enabled": True, "sort_order": i + 1,
            "numeric_min": None, "numeric_max": None, "unit": None,
            "select_options": None, "ng_values": ["NG"],
            "photo_required": cp["code"] == "CP-01", "config": {}})
    bulk = client.put(f"/api/v1/template-versions/{version['id']}/checkpoints",
                      headers=auth(tokens, "qe01"), json={"checkpoints": items})
    assert bulk.status_code == 200, bulk.text
    patched = client.patch(f"/api/v1/template-versions/{version['id']}",
                           headers=auth(tokens, "qe01"),
                           json={"rule_set": QA_RULES})
    assert patched.status_code == 200, patched.text
    published = client.post(f"/api/v1/template-versions/{version['id']}/publish",
                            headers=auth(tokens, "qm01"))
    assert published.status_code == 200, published.text
    return {"part": part, "part_revision_id": part["revisions"][0]["id"],
            "template_id": template["id"]}


def _draft(client, tokens, qa_env, machine_code="MLD-01", who="inspector01"):
    machine = _machine(client, tokens, machine_code)
    r = client.post("/api/v1/inspections", headers=auth(tokens, who), json={
        "machine_id": machine["id"],
        "part_revision_id": qa_env["part_revision_id"],
        "batch_lot": f"QA-LOT-{uuid.uuid4().hex[:6]}"})
    assert r.status_code == 201, r.text
    insp = r.json()
    enabled = [c["code"] for c in insp["checkpoints"] if c["is_enabled"]]
    assert len(enabled) == 20, enabled
    return insp


def _cp(insp, code):
    return next(c for c in insp["checkpoints"] if c["code"] == code)


def _fill(client, tokens, insp, results=None, grade="A", photo=True,
          barcodes=True, who="inspector01"):
    """results: {code: (value, remark)}. Returns latest version."""
    version = insp["version"]
    if results:
        merged = {c["code"]: ("OK", None) for c in insp["checkpoints"]}
        merged.update(results)
        r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                       headers=auth(tokens, who), json={
                           "results": [{"checkpoint_id": _cp(insp, code)["checkpoint_id"],
                                        "result_value": value, "remark": remark}
                                       for code, (value, remark) in merged.items()],
                           "expected_version": version})
        assert r.status_code == 200, r.text
        version = r.json()["version"]
    if barcodes:
        s = uuid.uuid4().hex[:8]
        r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                       headers=auth(tokens, who), json={
                           "barcodes": [
                               {"barcode_type": "INTERNAL", "value": f"QA-INT-{s}"},
                               {"barcode_type": "EXTERNAL", "value": f"QA-EXT-{s}"},
                               {"barcode_type": "BIN_CARD", "value": f"QA-BIN-{s}"}],
                           "expected_version": version})
        assert r.status_code == 200, r.text
        version = r.json()["version"]
        insp["_barcode_suffix"] = s
    if grade:
        grades = client.get("/api/v1/surface-grades",
                            headers=auth(tokens, who)).json()
        grade_id = next(g["id"] for g in grades if g["code"] == grade)
        r = client.patch(f"/api/v1/inspections/{insp['id']}",
                         headers=auth(tokens, who), json={
                             "surface_grade_id": grade_id,
                             "expected_version": version})
        assert r.status_code == 200, r.text
        version = r.json()["version"]
    if photo:
        p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=auth(tokens, who), json={
                            "photo_type": "CHECKPOINT",
                            "checkpoint_id": _cp(insp, "CP-01")["checkpoint_id"],
                            "content_type": "image/png"})
        assert p.status_code == 201, p.text
        up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                         headers=auth(tokens, who),
                         files={"file": ("qa.png", io.BytesIO(PNG_1PX),
                                         "image/png")})
        assert up.status_code == 200, up.text
        assert up.json()["upload_status"] == "READY"
        insp["_photo_id"] = p.json()["id"]
        attach_barcode_photos(client, auth(tokens, who), insp["id"])
        # DEF-002: every NG checkpoint needs a READY CHECKPOINT photo,
        # not only photo_required CP-01 attached above.
        for code, (value, _remark) in (results or {}).items():
            if value == "NG" and code != "CP-01":
                attach_checkpoint_photo(
                    client, auth(tokens, who), insp["id"],
                    _cp(insp, code)["checkpoint_id"])
    return version


def _submit(client, tokens, insp, version, who="inspector01", key=None):
    headers = auth(tokens, who)
    if key:
        headers = {**headers, "Idempotency-Key": key}
    return client.post(f"/api/v1/inspections/{insp['id']}/submit",
                       headers=headers, json={"expected_version": version})


ALL_OK = {"CP-01": ("OK", None), "CP-02": ("OK", None), "CP-03": ("OK", None)}


def _submitted(client, tokens, qa_env, results=ALL_OK, grade="A",
               machine_code="MLD-01"):
    insp = _draft(client, tokens, qa_env, machine_code)
    version = _fill(client, tokens, insp, results=results, grade=grade)
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 200, r.text
    return insp, r.json()


# ================= Scenarios A-J =================

def test_scenario_a_all_ok_approved(client, tokens, qa_env):
    insp, body = _submitted(client, tokens, qa_env)
    assert body["status"] == "APPROVED"
    assert body["inspection_number"].startswith("FPA-")
    assert any(x["code"] == "ALL_RULES_PASSED" for x in body["status_reasons"])
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["status"] == "APPROVED"
    verdicts = {c["code"]: c["verdict"] for c in detail["checkpoints"]
                if c["is_enabled"]}
    assert len(verdicts) == 20 and set(verdicts.values()) == {"PASS"}


def test_scenario_a2_global_template_status_matches_published_rules(
        client, tokens):
    """All-OK on the GLOBAL template: APPROVED only if Quality rules are
    actually configured in the published version; otherwise the backend
    must route to UNDER_REVIEW (never auto-approve unconfigured)."""
    templates = client.get("/api/v1/inspection-templates",
                           headers=auth(tokens, "qe01")).json()
    global_tpl = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    rules = (global_tpl["published_version"] or {}).get("rule_set") or {}
    configured = bool(rules.get("rules_configured"))

    from tests.test_api import _complete_and_submit, _create_draft
    insp = _create_draft(client, tokens, "MLD-06")
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    version = insp["version"]
    if enabled:
        r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                       headers=auth(tokens, "inspector01"), json={
                           "results": [{"checkpoint_id": c["checkpoint_id"],
                                        "result_value": "OK"} for c in enabled],
                           "expected_version": version})
        assert r.status_code == 200, r.text
        version = r.json()["version"]
    r = _complete_and_submit(client, tokens, {**insp, "version": version})
    assert r.status_code == 200, r.text
    if configured:
        assert r.json()["status"] == "APPROVED"
    else:
        assert r.json()["status"] == "UNDER_REVIEW"
        assert any(x["code"] == "RULES_NOT_CONFIGURED"
                   for x in r.json()["status_reasons"])


def test_scenario_b_single_ng_rejected(client, tokens, qa_env):
    results = dict(ALL_OK, **{"CP-01": ("NG", "QA DEMO defect observed")})
    insp, body = _submitted(client, tokens, qa_env, results=results,
                            machine_code="MLD-02")
    assert body["status"] == "REJECTED"  # fixture ng_policy=REJECT
    ng = [x for x in body["status_reasons"] if x["code"] == "NG_CHECKPOINT"]
    assert [x["checkpoint"] for x in ng] == ["CP-01"]
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01")).json()
    cp01 = _cp(detail, "CP-01")
    assert cp01["verdict"] == "NG" and cp01["remark"] == "QA DEMO defect observed"
    queue = client.get("/api/v1/reviews/queue?limit=100",
                       headers=auth(tokens, "qe01")).json()
    assert any(i["id"] == insp["id"] for i in queue["data"])


def test_scenario_c_multiple_ng_rejected(client, tokens, qa_env):
    results = {"CP-01": ("NG", "QA DEMO defect 1"),
               "CP-02": ("NG", "QA DEMO defect 2"),
               "CP-03": ("OK", None)}
    _, body = _submitted(client, tokens, qa_env, results=results,
                         machine_code="MLD-03")
    assert body["status"] == "REJECTED"
    ng = sorted(x["checkpoint"] for x in body["status_reasons"]
                if x["code"] == "NG_CHECKPOINT")
    assert ng == ["CP-01", "CP-02"]


def test_scenario_d_missing_evidence_rejected_then_fixed(
        client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "MLD-04")
    version = _fill(client, tokens, insp, results=ALL_OK, photo=False)
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "INCOMPLETE_INSPECTION"
    assert "photo:required" in r.json()["error"]["details"]["missing"]
    # still DRAFT, not silently submitted
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    assert detail["status"] == "DRAFT" and detail["inspection_number"] is None
    # attach required evidence -> submit succeeds
    _fill(client, tokens, insp, results=None, grade=None, barcodes=False)
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"


def test_scenario_e_incomplete_submit_lists_missing(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "ASM-01")
    r = _submit(client, tokens, insp, insp["version"])
    assert r.status_code == 422
    missing = r.json()["error"]["details"]["missing"]
    for expected in ("checkpoint:CP-01", "checkpoint:CP-02",
                     "barcode:INTERNAL", "barcode:EXTERNAL",
                     "barcode:BIN_CARD", "surface_grade", "photo:required"):
        assert expected in missing, missing
    assert "checkpoint:CP-03" in missing  # all 20 required now
    assert "barcode_photo:INTERNAL" in missing


def test_scenario_f_required_checkpoint_skipped_blocks(client, tokens, qa_env):
    # Answer only CP-01/CP-02 directly (no auto-fill): the other required
    # checkpoints are UNSET, so submit must be blocked listing them.
    insp = _draft(client, tokens, qa_env, "ASM-02")
    version = _fill(client, tokens, insp, results=None, grade="A")
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [
                           {"checkpoint_id": _cp(insp, "CP-01")["checkpoint_id"],
                            "result_value": "OK"},
                           {"checkpoint_id": _cp(insp, "CP-02")["checkpoint_id"],
                            "result_value": "OK"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    resp = _submit(client, tokens, insp, r.json()["version"])
    assert resp.status_code == 422, resp.text
    missing = resp.json()["error"]["details"]["missing"]
    assert "checkpoint:CP-03" in missing and "checkpoint:CP-20" in missing


def test_scenario_g_review_required_grade_policy(client, tokens, qa_env):
    """Grade B under the QA fixture policy (B->REVIEW) routes to review.
    Fixture rule only; production Grade B rule is Quality's to configure."""
    insp, body = _submitted(client, tokens, qa_env, grade="B",
                            machine_code="FWL-01")
    assert body["status"] == "UNDER_REVIEW"
    assert any(x["code"] == "GRADE_OUTCOME" for x in body["status_reasons"])
    queue = client.get("/api/v1/reviews/queue?limit=100",
                       headers=auth(tokens, "qe01")).json()
    assert any(i["id"] == insp["id"] for i in queue["data"])


def test_scenario_h_correction_requested_original_preserved(
        client, tokens, qa_env):
    results = dict(ALL_OK, **{"CP-02": ("NG", "QA DEMO defect")})
    insp, body = _submitted(client, tokens, qa_env, results=results,
                            machine_code="FWL-02")
    assert body["status"] == "REJECTED"
    before = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01")).json()

    review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"), json={
                             "action": "REQUEST_REVISION",
                             "comment": "QA: re-inspect after correction"})
    assert review.status_code == 200, review.text
    revision_id = review.json()["revision_inspection_id"]
    assert revision_id and revision_id != insp["id"]

    after = client.get(f"/api/v1/inspections/{insp['id']}",
                       headers=auth(tokens, "qe01")).json()
    assert after["status"] == before["status"] == "REJECTED"
    assert after["inspection_number"] == before["inspection_number"]
    assert _cp(after, "CP-02")["result_value"] == "NG"  # NG never flipped
    assert _cp(after, "CP-02")["verdict"] == "NG"
    assert sorted(b["value"] for b in after["barcodes"]) == \
        sorted(b["value"] for b in before["barcodes"])

    revision = client.get(f"/api/v1/inspections/{revision_id}",
                          headers=auth(tokens, "inspector01")).json()
    assert revision["status"] == "DRAFT"
    assert revision["revision_number"] == before["revision_number"] + 1
    assert len(revision["barcodes"]) == 3
    revisions = client.get(f"/api/v1/inspections/{insp['id']}/revisions",
                           headers=auth(tokens, "qe01")).json()
    assert any(r["superseding_inspection_id"] == revision_id for r in revisions)


def test_scenario_i_approved_after_review(client, tokens, qa_env):
    insp, body = _submitted(client, tokens, qa_env, grade="B",
                            machine_code="MLD-05")
    assert body["status"] == "UNDER_REVIEW"
    review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"), json={
                             "action": "APPROVE",
                             "comment": "QA: verified acceptable after review"})
    assert review.status_code == 200, review.text
    assert review.json()["from_status"] == "UNDER_REVIEW"
    assert review.json()["to_status"] == "APPROVED"
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["status"] == "APPROVED"
    assert any(r["action"] == "APPROVE" for r in detail["reviews"])


def test_scenario_j_rejected_after_review(client, tokens, qa_env):
    insp, body = _submitted(client, tokens, qa_env, grade="B",
                            machine_code="MLD-07")
    assert body["status"] == "UNDER_REVIEW"
    review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qm01"), json={
                             "action": "REJECT_CONFIRM",
                             "comment": "QA: rejection confirmed after review"})
    assert review.status_code == 200, review.text
    assert review.json()["to_status"] == "REJECTED"
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["status"] == "REJECTED"


# ================= Negative cases =================

def test_negative_unknown_machine_and_part(client, tokens, qa_env):
    machine = _machine(client, tokens, "MLD-01")
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": str(uuid.uuid4()),
                          "part_revision_id": qa_env["part_revision_id"]})
    assert r.status_code == 422
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": str(uuid.uuid4())})
    assert r.status_code == 422


def test_negative_inactive_machine_create_and_qr(client, tokens, qa_env):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "qm01")).json()
    code = f"QA-{uuid.uuid4().hex[:6].upper()}"
    created = client.post("/api/v1/machines", headers=auth(tokens, "qm01"),
                          json={"code": code, "name": "QA Inactive Machine",
                                "area_id": areas[0]["id"]})
    assert created.status_code == 201, created.text
    machine = created.json()
    try:
        qr = client.post(f"/api/v1/machines/{machine['id']}/qr-codes",
                         headers=auth(tokens, "qm01"), json={})
        assert qr.status_code == 200, qr.text
        payload = qr.json()["qr_payload"]
        ok = client.post("/api/v1/machines/qr/validate",
                         headers=auth(tokens, "inspector01"),
                         json={"qr_payload": payload})
        assert ok.status_code == 200, ok.text
        patched = client.patch(f"/api/v1/machines/{machine['id']}",
                               headers=auth(tokens, "qm01"),
                               json={"is_active": False})
        assert patched.status_code == 200
        r = client.post("/api/v1/inspections",
                        headers=auth(tokens, "inspector01"), json={
                            "machine_id": machine["id"],
                            "part_revision_id": qa_env["part_revision_id"]})
        assert r.status_code == 422  # inactive machine cannot start FPA
        r = client.post("/api/v1/machines/qr/validate",
                        headers=auth(tokens, "inspector01"),
                        json={"qr_payload": payload})
        assert r.status_code == 404  # QR of inactive machine not recognized
    finally:
        client.delete(f"/api/v1/machines/{machine['id']}",
                      headers=auth(tokens, "qm01"))


def test_negative_invalid_qr_variants(client, tokens):
    unknown_token = uuid.uuid4()
    checksum = hashlib.sha256(f"FPA1:{unknown_token}".encode()).hexdigest()[:4]
    cases = [("", 422), ("not-a-qr", 422), ("FPA1:not-a-uuid:0000", 422),
             (f"FPA1:{uuid.uuid4()}:0000", 422),          # bad checksum
             (f"FPA1:{unknown_token}:{checksum}", 404)]  # unknown machine QR
    for payload, expected in cases:
        r = client.post("/api/v1/machines/qr/validate",
                        headers=auth(tokens, "inspector01"),
                        json={"qr_payload": payload})
        assert r.status_code == expected, (payload, r.text)


def test_negative_unauthorized_role_actions(client, tokens, qa_env):
    insp, _ = _submitted(client, tokens, qa_env, grade="B",
                         machine_code="MLD-08")
    # Inspector cannot review/approve, publish templates, or read dashboard
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, "inspector01"),
                    json={"action": "APPROVE", "comment": "self approve"})
    assert r.status_code == 403
    assert client.get("/api/v1/dashboard/summary",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/users",
                      headers=auth(tokens, "inspector01")).status_code == 403
    # No token at all
    assert client.get("/api/v1/inspections").status_code == 401
    assert client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       json={"action": "APPROVE", "comment": "x"}
                       ).status_code == 401


def test_negative_admin_cannot_approve_inspection(client, tokens, qa_env):
    insp, _ = _submitted(client, tokens, qa_env, grade="B",
                         machine_code="MLD-09")
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, "admin"),
                    json={"action": "APPROVE", "comment": "admin approve"})
    assert r.status_code == 403


def test_negative_self_review_four_eyes(client, tokens, qa_env):
    # QE creates + submits own inspection, then tries to review it.
    insp = _draft(client, tokens, qa_env, "MLD-10", who="qe01")
    version = _fill(client, tokens, insp, results=ALL_OK, grade="B", who="qe01")
    r = _submit(client, tokens, insp, version, who="qe01")
    assert r.status_code == 200 and r.json()["status"] == "UNDER_REVIEW"
    review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"),
                         json={"action": "APPROVE", "comment": "my own work"})
    assert review.status_code == 403


def test_negative_duplicate_submission_idempotency(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "MLD-11")
    version = _fill(client, tokens, insp, results=ALL_OK)
    key = str(uuid.uuid4())
    r1 = _submit(client, tokens, insp, version, key=key)
    r2 = _submit(client, tokens, insp, version, key=key)
    assert r1.status_code == r2.status_code == 200
    # Replay: same record/status/version. (submitted_at format differs
    # Z vs +00:00 between live and replayed response - minor, QA-REPORT.)
    for field in ("id", "inspection_number", "status", "version"):
        assert r1.json()[field] == r2.json()[field]
    # Without the key, re-submit of a submitted record is a state error.
    r3 = _submit(client, tokens, insp, r1.json()["version"])
    assert r3.status_code == 409
    # Same key, different payload -> reuse error.
    r4 = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                     headers={**auth(tokens, "inspector01"),
                              "Idempotency-Key": key},
                     json={"expected_version": 999})
    assert r4.status_code == 422
    assert r4.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"


def test_negative_missing_and_invalid_barcode(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "MLD-12")
    version = _fill(client, tokens, insp, results=ALL_OK, barcodes=False)
    s = uuid.uuid4().hex[:6]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": f"QA-INT-{s}"},
                           {"barcode_type": "EXTERNAL", "value": f"QA-EXT-{s}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    submit = _submit(client, tokens, insp, version)
    assert submit.status_code == 422
    assert "barcode:BIN_CARD" in submit.json()["error"]["details"]["missing"]

    # Overlong (>128 chars) is rejected at PUT with 422 (String(128)
    # column; PostgreSQL would 500) and never stored — pinned by
    # test_e2e_barcode_qr_photo. Submit still reports BIN_CARD missing.
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [{"barcode_type": "BIN_CARD",
                                     "value": "X" * 200}],
                       "expected_version": version})
    assert r.status_code == 422, r.text
    submit = _submit(client, tokens, insp, version)
    assert submit.status_code == 422
    assert "barcode:BIN_CARD" in submit.json()["error"]["details"]["missing"]

    # Unknown barcode type + manual entry without reason.
    for payload in ({"barcode_type": "FOURTH", "value": "ABC"},
                    {"barcode_type": "BIN_CARD", "value": "ABC",
                     "scan_source": "MANUAL"}):
        r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                       headers=auth(tokens, "inspector01"),
                       json={"barcodes": [payload]})
        assert r.status_code == 422, payload


def test_negative_ng_without_remarks_blocked(client, tokens, qa_env):
    results = dict(ALL_OK, **{"CP-01": ("NG", None)})
    insp = _draft(client, tokens, qa_env, "MLD-13")
    version = _fill(client, tokens, insp, results=results)
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 422


def test_negative_invalid_and_oversized_image(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "MLD-14")
    # Declared non-image content type rejected at create.
    r = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "SURFACE",
                          "content_type": "application/pdf"})
    assert r.status_code == 422
    # Fake image (magic-byte mismatch) rejected + quarantined.
    p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "SURFACE", "content_type": "image/png"})
    photo_id = p.json()["id"]
    bad = client.post(f"/api/v1/photos/{photo_id}/upload",
                      headers=auth(tokens, "inspector01"),
                      files={"file": ("evil.png", io.BytesIO(b"MZ not image"),
                                      "image/png")})
    assert bad.status_code == 422
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    quarantined = next(x for x in detail["photos"] if x["id"] == photo_id)
    assert quarantined["upload_status"] == "QUARANTINED"
    # Oversized (>10 MB) rejected even with a valid PNG header.
    p2 = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                     headers=auth(tokens, "inspector01"),
                     json={"photo_type": "SURFACE",
                           "content_type": "image/png"})
    big = PNG_1PX + b"\x00" * (10 * 1024 * 1024)
    over = client.post(f"/api/v1/photos/{p2.json()['id']}/upload",
                       headers=auth(tokens, "inspector01"),
                       files={"file": ("big.png", io.BytesIO(big),
                                       "image/png")})
    assert over.status_code == 422


def test_negative_expired_and_garbage_token(client, tokens):
    import app.security as security
    original = security.settings.access_token_minutes
    try:
        security.settings.access_token_minutes = -1  # already expired
        expired = login(client, "inspector01")
    finally:
        security.settings.access_token_minutes = original
    r = client.get("/api/v1/auth/me", headers={
        "Authorization": f"Bearer {expired['access_token']}"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"
    r = client.get("/api/v1/auth/me",
                   headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_negative_historical_record_modification(client, tokens, qa_env):
    insp, body = _submitted(client, tokens, qa_env, machine_code="MLD-15")
    assert body["status"] == "APPROVED"
    iid = insp["id"]
    attempts = [
        client.patch(f"/api/v1/inspections/{iid}",
                     headers=auth(tokens, "inspector01"),
                     json={"batch_lot": "HACKED"}),
        client.put(f"/api/v1/inspections/{iid}/checkpoints",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{"checkpoint_id":
                                    _cp(insp, "CP-01")["checkpoint_id"],
                                    "result_value": "NG"}]}),
        client.put(f"/api/v1/inspections/{iid}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [{"barcode_type": "INTERNAL",
                                     "value": "HACKED"}]}),
        client.delete(f"/api/v1/inspections/{iid}",
                      headers=auth(tokens, "inspector01")),
        client.post(f"/api/v1/inspections/{iid}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "SURFACE",
                          "content_type": "image/png"}),
        client.delete(f"/api/v1/photos/{insp['_photo_id']}",
                      headers=auth(tokens, "inspector01")),
        # Re-approve an already APPROVED record: invalid transition.
        client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "APPROVE", "comment": "again"}),
    ]
    assert [r.status_code for r in attempts] == [409] * len(attempts), \
        [r.text for r in attempts]
    detail = client.get(f"/api/v1/inspections/{iid}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["status"] == "APPROVED"
    assert detail["batch_lot"] != "HACKED"


def test_negative_review_on_draft_and_missing_comment(client, tokens, qa_env):
    draft = _draft(client, tokens, qa_env, "MLD-16")
    r = client.post(f"/api/v1/inspections/{draft['id']}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "APPROVE", "comment": "too early"})
    assert r.status_code == 409
    insp, _ = _submitted(client, tokens, qa_env, grade="B",
                         machine_code="MLD-17")
    for payload in ({"action": "APPROVE"},
                    {"action": "APPROVE", "comment": None},
                    {"action": "REJECT_CONFIRM", "comment": ""},
                    {"action": "REQUEST_REVISION"}):
        r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=auth(tokens, "qe01"), json=payload)
        assert r.status_code == 422, payload
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "FLY_TO_MOON", "comment": "x"})
    assert r.status_code == 422


def test_negative_version_conflict_returns_409(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "MLD-18")
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"batch_lot": "X", "expected_version": 999})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CONFLICT"


def test_negative_unknown_refs(client, tokens, qa_env):
    insp = _draft(client, tokens, qa_env, "MLD-18")
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{"checkpoint_id": str(uuid.uuid4()),
                                    "result_value": "OK"}]})
    assert r.status_code == 422  # checkpoint not part of this inspection
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": str(uuid.uuid4())})
    assert r.status_code == 422  # unknown grade


# ================= Dashboard = DB cross-check =================

def _db_counts():
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        total = db.query(func.count(models.Inspection.id)).scalar()
        by_status = dict(db.query(models.Inspection.status,
                                  func.count(models.Inspection.id))
                         .group_by(models.Inspection.status).all())
        by_area = dict(db.query(models.ProductionArea.code,
                                func.count(models.Inspection.id))
                       .join(models.Inspection,
                             models.Inspection.area_id ==
                             models.ProductionArea.id)
                       .group_by(models.ProductionArea.code).all())
        verdicts = dict(db.query(models.InspectionCheckpoint.verdict,
                                 func.count(models.InspectionCheckpoint.id))
                        .group_by(models.InspectionCheckpoint.verdict).all())
        ng_by_cp = dict(db.query(models.Checkpoint.code,
                                 func.count(models.InspectionCheckpoint.id))
                        .join(models.InspectionCheckpoint,
                              models.InspectionCheckpoint.checkpoint_id ==
                              models.Checkpoint.id)
                        .filter(models.InspectionCheckpoint.verdict == "NG")
                        .group_by(models.Checkpoint.code).all())
        return total, by_status, by_area, verdicts, ng_by_cp
    finally:
        db.close()


def test_dashboard_figures_match_database(client, tokens, qa_env):
    # Ensure at least one of each key status exists in this DB.
    _submitted(client, tokens, qa_env, machine_code="MLD-19")
    _submitted(client, tokens, qa_env,
               results=dict(ALL_OK, **{"CP-01": ("NG", "QA DEMO")}),
               machine_code="MLD-20")
    _submitted(client, tokens, qa_env, grade="B", machine_code="MLD-21")
    _draft(client, tokens, qa_env, "MLD-22")

    summary = client.get("/api/v1/dashboard/summary",
                         headers=auth(tokens, "qm01"))
    assert summary.status_code == 200, summary.text
    summary = summary.json()
    total, by_status, by_area, verdicts, ng_by_cp = _db_counts()

    assert summary["total"] == total
    for status, count in by_status.items():
        assert summary["by_status"][status] == count, status
    assert sum(summary["by_status"].values()) == total
    for area in summary["by_area"]:
        assert area["total"] == by_area.get(area["code"], 0), area["code"]
        assert sum(area["by_status"].values()) == area["total"]
    # by_machine is capped at 41 rows; in the test DB fewer machines have
    # inspections, so it must reconcile exactly (cap noted in QA-REPORT).
    assert sum(m["total"] for m in summary["by_machine"]) == total
    assert sum(i["total"] for i in summary["by_inspector"]) == total
    assert summary["ok_vs_ng"]["OK"] == verdicts.get("PASS", 0)
    assert summary["ok_vs_ng"]["NG"] == verdicts.get("NG", 0)
    decided = by_status.get("APPROVED", 0) + by_status.get("REJECTED", 0)
    expected_rate = round(by_status.get("APPROVED", 0) / decided, 4) \
        if decided else None
    assert summary["approval_rate"] == expected_rate

    pareto = client.get("/api/v1/dashboard/ng-pareto",
                        headers=auth(tokens, "qm01")).json()
    assert {p["checkpoint_code"]: p["ng_count"] for p in pareto} == ng_by_cp
    if pareto:
        assert pareto[-1]["cumulative_share"] == 1.0


def test_dashboard_date_filter_applies_to_all_figures(client, tokens):
    summary = client.get(
        "/api/v1/dashboard/summary?date_from=2999-01-01T00:00:00Z",
        headers=auth(tokens, "qm01")).json()
    assert summary["total"] == 0
    assert all(a["total"] == 0 for a in summary["by_area"])
    assert summary["ok_vs_ng"] == {"OK": 0, "NG": 0}
    assert summary["by_machine"] == [] and summary["recent"] == []


# ================= Excel / PDF report validation =================

def _export(client, tokens, code, fmt, parameters, who="qm01"):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, who),
                    json={"report_code": code, "format": fmt,
                          "parameters": parameters})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "COMPLETED", r.text
    download = client.get(f"/api/v1/reports/exports/{r.json()['id']}/download",
                          headers=auth(tokens, who))
    assert download.status_code == 200
    return r.json(), download.content


def _pdf_text(content: bytes) -> str:
    # ReportLab streams are ASCII85 + Flate encoded.
    text = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", content, re.S):
        try:
            decoded = zlib.decompress(base64.a85decode(stream.strip(),
                                                       adobe=True))
            text.append(decoded.decode("latin-1"))
        except Exception:
            text.append(stream.decode("latin-1", "ignore"))
    return "\n".join(text)


def test_report_r1_excel_content(client, tokens, qa_env):
    results = dict(ALL_OK, **{"CP-02": ("NG", "QA DEMO defect")})
    insp, body = _submitted(client, tokens, qa_env, results=results,
                            machine_code="MLD-23")
    export, content = _export(client, tokens, "R1", "EXCEL",
                              {"inspection_id": insp["id"]})
    assert export["row_count"] == 1
    wb = load_workbook(io.BytesIO(content))
    ws = wb["Inspections"]
    headers = [c.value for c in ws[4]]
    for expected in ("Inspection No", "Status", "Machine", "Part Number",
                     "Internal Barcode", "External Barcode",
                     "Bin Card Barcode", "NG Checkpoints"):
        assert expected in headers
    row = {headers[i]: ws[5][i].value for i in range(len(headers))}
    assert row["Inspection No"] == body["inspection_number"]
    assert row["Status"] == "REJECTED"
    assert row["Machine"] == "MLD-23"
    assert row["Part Number"] == qa_env["part"]["part_number"]
    s = insp["_barcode_suffix"]
    assert row["Internal Barcode"] == f"QA-INT-{s}"
    assert row["External Barcode"] == f"QA-EXT-{s}"
    assert row["Bin Card Barcode"] == f"QA-BIN-{s}"
    assert row["NG Checkpoints"] == "CP-02"
    assert row["Grade"] == "A"


def test_report_r1_pdf_content(client, tokens, qa_env):
    results = dict(ALL_OK, **{"CP-01": ("NG", "QA DEMO surface defect")})
    insp, body = _submitted(client, tokens, qa_env, results=results,
                            machine_code="MLD-24")
    export, content = _export(client, tokens, "R1", "PDF",
                              {"inspection_id": insp["id"]})
    assert export["row_count"] == 1
    assert content.startswith(b"%PDF")
    text = _pdf_text(content)
    s = insp["_barcode_suffix"]
    for expected in (body["inspection_number"], "REJECTED", "MLD-24",
                     qa_env["part"]["part_number"], f"QA-INT-{s}",
                     f"QA-EXT-{s}", f"QA-BIN-{s}", "CP-01", "CP-02", "CP-03",
                     "NG", "Photographs attached: 4"):
        assert expected in text, expected


def test_report_formula_injection_escaped(client, tokens, qa_env):
    # Hostile part number + barcode values must not become live formulas.
    evil_part = client.post("/api/v1/parts", headers=auth(tokens, "qm01"),
                            json={"part_number": "=2+5+cmd|' /C calc'!A0",
                                  "name": "QA formula part",
                                  "revision_code": "A"})
    assert evil_part.status_code == 201, evil_part.text
    machine = _machine(client, tokens, "MLD-25")
    insp = client.post("/api/v1/inspections",
                       headers=auth(tokens, "inspector01"), json={
                           "machine_id": machine["id"],
                           "part_revision_id":
                               evil_part.json()["revisions"][0]["id"]})
    assert insp.status_code == 201, insp.text
    insp = insp.json()
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL",
                            "value": "=HYPERLINK(\"http://evil.example\")"},
                           {"barcode_type": "EXTERNAL", "value": "+2+2"},
                           {"barcode_type": "BIN_CARD", "value": "@SUM(1+1)"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    _, content = _export(client, tokens, "R1", "EXCEL",
                         {"inspection_id": insp["id"]})
    ws = load_workbook(io.BytesIO(content))["Inspections"]
    headers = [c.value for c in ws[4]]
    row = {headers[i]: ws[5][i] for i in range(len(headers))}
    for column in ("Part Number", "Internal Barcode", "External Barcode",
                   "Bin Card Barcode"):
        cell = row[column]
        assert cell.data_type != "f", (column, cell.value)  # not a formula
        assert str(cell.value).startswith("'"), (column, cell.value)


def test_report_r9_ng_sheet_and_r5_barcode_trace(client, tokens, qa_env):
    insp, body = _submitted(
        client, tokens, qa_env,
        results=dict(ALL_OK, **{"CP-01": ("NG", "QA DEMO")}),
        machine_code="MLD-26")
    _, content = _export(client, tokens, "R9", "EXCEL", {})
    wb = load_workbook(io.BytesIO(content))
    assert "NG by checkpoint" in wb.sheetnames
    ng_sheet = wb["NG by checkpoint"]
    ng_rows = {r[0].value: r[1].value for r in ng_sheet.iter_rows(min_row=2)
               if r[0].value}
    _, _, _, _, ng_by_cp = _db_counts()
    assert ng_rows == ng_by_cp

    s = insp["_barcode_suffix"]
    export, content = _export(client, tokens, "R5", "EXCEL",
                              {"barcode": f"QA-INT-{s}"})
    assert export["row_count"] >= 1
    ws = load_workbook(io.BytesIO(content))["Inspections"]
    numbers = [ws.cell(row=r, column=1).value
               for r in range(5, 5 + export["row_count"])]
    assert body["inspection_number"] in numbers
