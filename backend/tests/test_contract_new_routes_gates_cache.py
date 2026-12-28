"""Ajju's five asks (2026-12-26 night):

1. Negative contract cases (403/409/422) for the ~55 new routes
   (gauges, golden-samples, imports, QR labels, shop-floor,
   production-changes / FPA requirements, repeat-defect-warning,
   change-trigger). Success-shape cases live in
   test_api_contract_full.py (route-coverage meta-test); the 401 sweep
   there already parametrizes every protected route. This file adds
   the wrong-role / invalid-payload / conflict cases per route group.
2. Submit gate proof: 1 of 20 required checkpoints UNSET -> 422;
   each missing barcode photo type -> 422 (approve equivalents are in
   test_approve_gate_trend_seed.py).
3. Mandatory NG -> REJECTED + QE review queue (also pinned in
   test_mandatory_gates.py; re-proved here end-to-end with the
   dashboard figures moving, see 4).
4. Dashboard cache invalidation: create -> submit -> approve/reject,
   dashboard summary must show the new figures immediately, inside
   the 15s TTL. Mechanism (app/routers_platform.py): in-process cache
   keyed by (date_from, date_to); every request recomputes a cheap
   fingerprint = (inspection count, max inspection updated_at,
   checkpoint count, max checkpoint updated_at) and only serves the
   cached payload if TTL unexpired AND fingerprint unchanged. Any
   write that changes figures (create/submit/review/checkpoint save)
   changes count or max(updated_at), so the next read recomputes.
   TTL only bounds how long an *unchanged* payload is reused.
5. Pillow advisory is documented in docs/DEPENDENCY-AUDIT.md
   (CVE-2026-137940, pillow 13.0.0, no fix published; mitigation:
   magic-byte validation + quarantine before processing). The test
   below pins that the lockfile/audit doc stay consistent.
"""
import io
import uuid

import pytest

from tests.conftest import (PNG_1PX, attach_barcode_photos,
                            attach_checkpoint_photo, auth)
from tests.test_api import _create_draft
from tests.test_mandatory_gates import _fill_all, _grade_and_barcodes, _submit

DUMMY = "00000000-0000-0000-0000-000000000001"


def _err(resp, status):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message", "details", "request_id"}
    assert resp.headers.get("x-request-id")
    return body["error"]


# ============================================================ 1. negatives
# Wrong role -> 403 envelope, per new route group (matrix: Inspector
# lacks every manage grant; QE lacks QR/bulk; Admin lacks review).
FORBIDDEN_NEW = [
    ("POST", "/api/v1/gauges", "inspector01"),
    ("PATCH", f"/api/v1/gauges/{DUMMY}", "inspector01"),
    ("DELETE", f"/api/v1/gauges/{DUMMY}", "inspector01"),
    ("GET", "/api/v1/gauges/expired", "inspector01"),
    ("GET", "/api/v1/gauges/upcoming", "inspector01"),
    ("POST", "/api/v1/gauges/reminders/run", "inspector01"),
    ("POST", f"/api/v1/gauges/{DUMMY}/calibrations", "inspector01"),
    ("POST", f"/api/v1/parts/{DUMMY}/golden-samples", "inspector01"),
    ("PATCH", f"/api/v1/golden-samples/{DUMMY}", "inspector01"),
    ("DELETE", f"/api/v1/golden-samples/{DUMMY}", "inspector01"),
    ("POST", f"/api/v1/golden-samples/{DUMMY}/approve", "inspector01"),
    ("POST", f"/api/v1/golden-samples/{DUMMY}/supersede", "inspector01"),
    ("GET", "/api/v1/imports/templates/machines", "inspector01"),
    ("GET", "/api/v1/imports/history", "inspector01"),
    ("GET", "/api/v1/qr-labels/machines", "inspector01"),
    ("GET", "/api/v1/qr-labels/history", "qe01"),
    ("POST", "/api/v1/qr-labels/pdf", "inspector01"),
    ("GET", f"/api/v1/qr-labels/machines/{DUMMY}/label.pdf", "inspector01"),
    ("PUT", "/api/v1/repeat-defect-warning/config", "inspector01"),
    ("PUT", "/api/v1/change-trigger-config", "inspector01"),
    ("POST", f"/api/v1/fpa-requirements/{DUMMY}/review", "inspector01"),
]


@pytest.mark.parametrize("method,path,user", FORBIDDEN_NEW,
                         ids=[f"{m} {p} as {u}" for m, p, u in FORBIDDEN_NEW])
def test_new_routes_wrong_role_403(client, tokens, method, path, user):
    resp = client.request(method, path, headers=auth(tokens, user), json={})
    assert _err(resp, 403)["code"] == "FORBIDDEN"


# Invalid payload / params -> 422 envelope, per new route group.
VALIDATION_NEW = [
    ("POST", "/api/v1/gauges", "qm01", {"code": 123}),
    ("POST", "/api/v1/gauges", "qm01",
     {"code": f"G-{uuid.uuid4().hex[:6]}", "name": "x",
      "gauge_type": "Micrometer", "range_min": 25, "range_max": 0}),
    ("PATCH", f"/api/v1/gauges/{DUMMY}", "qm01", {"range_min": "wide"}),
    ("GET", "/api/v1/gauges/lookup", "inspector01", None),  # no code/serial
    ("GET", "/api/v1/gauges/upcoming?within_days=-1", "qm01", None),
    ("POST", f"/api/v1/gauges/{DUMMY}/calibrations", "qm01",
     {"last_calibration_date": "not-a-date"}),
    ("GET", f"/api/v1/parts/{DUMMY}/golden-samples/effective",
     "inspector01", None),  # part_revision_id required
    ("POST", "/api/v1/imports/machines/commit", "admin", {}),
    ("POST", "/api/v1/qr-labels/pdf", "admin", {"machine_ids": "not-a-list"}),
    ("PUT", "/api/v1/repeat-defect-warning/config", "qe01",
     {"window_hours": -5}),
    ("PUT", "/api/v1/change-trigger-config", "qe01",
     {"rules": ["MOULD"]}),
    ("POST", "/api/v1/production-changes", "inspector01", {}),
    ("POST", f"/api/v1/fpa-requirements/{DUMMY}/review", "qe01",
     {"action": "MAYBE"}),
    ("POST", f"/api/v1/fpa-requirements/{DUMMY}/link-inspection", "qe01", {}),
    ("GET", f"/api/v1/machines/{DUMMY}/repeat-defects?window_hours=0",
     "inspector01", None),
]


@pytest.mark.parametrize("method,path,user,payload", VALIDATION_NEW,
                         ids=[f"{c[0]} {c[1]} #{i}"
                              for i, c in enumerate(VALIDATION_NEW)])
def test_new_routes_invalid_payload_422(client, tokens, method, path, user,
                                        payload):
    resp = client.request(method, path, headers=auth(tokens, user),
                          json=payload)
    _err(resp, 422)


def test_imports_wrong_role_403_with_valid_payload(client, tokens):
    """Preview/commit check entity permission after body parsing, so a
    well-formed request from a wrong role must still get 403; the
    error-report download is owner-scoped (unknown/other job -> 404,
    never leaking existence)."""
    xlsx = ("application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet")
    prev = client.post("/api/v1/imports/machines/preview",
                       headers=auth(tokens, "inspector01"),
                       files={"file": ("i.xlsx", io.BytesIO(b"x"), xlsx)},
                       data={"mode": "create_only"})
    assert _err(prev, 403)["code"] == "FORBIDDEN"
    # Commit is owner-scoped first: unknown/other job -> 404 (no
    # existence leak), even for a role without bulk_import:manage.
    commit = client.post("/api/v1/imports/machines/commit",
                         headers=auth(tokens, "inspector01"),
                         json={"job_id": DUMMY})
    assert _err(commit, 404)["code"] == "NOT_FOUND"
    errors = client.get(f"/api/v1/imports/{DUMMY}/errors.xlsx",
                        headers=auth(tokens, "inspector01"))
    _err(errors, 404)


def test_new_routes_conflict_409(client, tokens):
    """409 cases: re-approve an approved golden sample; re-preview /
    re-commit an already-committed import job."""
    # Golden sample: approve twice -> second is 409.
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"CT409-{uuid.uuid4().hex[:8]}", "name": "CT Part",
        "revision_code": "A"}).json()
    up = client.post(
        f"/api/v1/parts/{part['id']}/golden-samples",
        headers=auth(tokens, "qm01"),
        data={"part_revision_id": part["revisions"][0]["id"],
              "view_label": "Front",
              "reference_description": "contract 409 probe"},
        files={"file": ("m.png", io.BytesIO(PNG_1PX), "image/png")})
    assert up.status_code == 201, up.text
    sample = up.json()
    from tests.test_golden_samples import _qm2
    ok = client.post(f"/api/v1/golden-samples/{sample['id']}/approve",
                     headers=_qm2(client, tokens), json={})
    assert ok.status_code == 200, ok.text
    again = client.post(f"/api/v1/golden-samples/{sample['id']}/approve",
                        headers=_qm2(client, tokens), json={})
    _err(again, 409)

    # Import: commit same job twice -> 409.
    from tests.test_bulk_import_qr import MACHINE_HEADERS, make_xlsx, suffix
    content = make_xlsx(MACHINE_HEADERS, [[
        f"CT-{suffix()}-409", "Contract409", "MOULDING", "", "", "",
        "INACTIVE"]])
    xlsx = ("application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet")
    prev = client.post("/api/v1/imports/machines/preview",
                       headers=auth(tokens, "admin"),
                       files={"file": ("i.xlsx", io.BytesIO(content), xlsx)},
                       data={"mode": "create_only"})
    assert prev.status_code in (200, 201), prev.text
    job_id = prev.json()["job_id"]
    first = client.post("/api/v1/imports/machines/commit",
                        headers=auth(tokens, "admin"),
                        json={"job_id": job_id})
    assert first.status_code in (200, 201), first.text
    second = client.post("/api/v1/imports/machines/commit",
                         headers=auth(tokens, "admin"),
                         json={"job_id": job_id})
    _err(second, 409)


# ============================================================ 2. submit gate
def test_submit_fails_one_of_20_required_unset(client, tokens):
    insp = _create_draft(client, tokens, "MLD-22")
    assert len(insp["checkpoints"]) == 20
    # Mark 19 of 20; leave CP-20 UNSET.
    results = [{"checkpoint_id": c["checkpoint_id"], "result_value": "OK"}
               for c in insp["checkpoints"] if c["code"] != "CP-20"]
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"),
                   json={"results": results,
                         "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version, _ = _grade_and_barcodes(client, tokens, insp, r.json()["version"])
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    resp = _submit(client, tokens, insp, version)
    err = _err(resp, 422)
    assert err["details"]["missing"] == ["checkpoint:CP-20"], err


@pytest.mark.parametrize("missing_type,machine", [
    ("INTERNAL", "MLD-23"), ("EXTERNAL", "MLD-24"), ("BIN_CARD", "MLD-25")])
def test_submit_fails_missing_each_barcode_photo(client, tokens,
                                                 missing_type, machine):
    insp = _create_draft(client, tokens, machine)
    version = _fill_all(client, tokens, insp)
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    headers = auth(tokens, "inspector01")
    for btype in ("INTERNAL", "EXTERNAL", "BIN_CARD"):
        if btype == missing_type:
            continue
        p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=headers,
                        json={"photo_type": f"BARCODE_{btype}",
                              "content_type": "image/png"})
        assert p.status_code == 201, p.text
        up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                         headers=headers,
                         files={"file": ("b.png", io.BytesIO(PNG_1PX),
                                         "image/png")})
        assert up.status_code == 200, up.text
    resp = _submit(client, tokens, insp, version)
    err = _err(resp, 422)
    assert err["details"]["missing"] == [f"barcode_photo:{missing_type}"], err


# ============================================================ 3+4. NG + cache
def _summary(client, tokens):
    r = client.get("/api/v1/dashboard/summary", headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    return r.json()


def test_dashboard_cache_invalidates_on_create_submit_reject(client, tokens):
    """Within the 15s TTL: create -> figures move; mandatory-NG submit
    -> REJECTED count moves immediately and record is in QE queue;
    QE approve of a clean inspection -> APPROVED count moves."""
    before = _summary(client, tokens)
    base_total = before["total"]
    base_rejected = before["by_status"].get("REJECTED", 0)
    base_approved = before["by_status"].get("APPROVED", 0)

    # Create (fingerprint: inspection count changes).
    insp = _create_draft(client, tokens, "MLD-26")
    after_create = _summary(client, tokens)
    assert after_create["total"] == base_total + 1
    assert after_create["by_status"].get("DRAFT", 0) == \
        before["by_status"].get("DRAFT", 0) + 1

    # Mandatory NG submit -> REJECTED, QE queue, dashboard moves now.
    version = _fill_all(client, tokens, insp, ng_code="CP-04",
                        ng_remark="cache proof NG")
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    # DEF-002: NG checkpoint photo is mandatory at submit.
    cp04 = next(c for c in insp["checkpoints"] if c["code"] == "CP-04")
    attach_checkpoint_photo(client, auth(tokens, "inspector01"),
                            insp["id"], cp04["checkpoint_id"])
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "REJECTED"
    queue = client.get("/api/v1/reviews/queue?limit=100",
                       headers=auth(tokens, "qe01")).json()
    assert any(i["id"] == insp["id"] and i["status"] == "REJECTED"
               for i in queue["data"])
    after_reject = _summary(client, tokens)
    assert after_reject["by_status"].get("REJECTED", 0) == base_rejected + 1

    # Clean inspection -> UNDER_REVIEW -> QE approve -> APPROVED moves.
    insp2 = _create_draft(client, tokens, "MLD-27")
    version = _fill_all(client, tokens, insp2)
    version, _ = _grade_and_barcodes(client, tokens, insp2, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp2["id"])
    resp = _submit(client, tokens, insp2, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "UNDER_REVIEW"
    mid = _summary(client, tokens)
    assert mid["by_status"].get("APPROVED", 0) == base_approved
    review = client.post(f"/api/v1/inspections/{insp2['id']}/reviews",
                         headers=auth(tokens, "qe01"),
                         json={"action": "APPROVE", "comment": "cache proof"})
    assert review.status_code == 200, review.text
    after_approve = _summary(client, tokens)
    assert after_approve["by_status"].get("APPROVED", 0) == base_approved + 1


# ============================================================ 5. Pillow pin
def test_pillow_advisory_documented_and_lockfile_consistent():
    """CVE-2026-137940, pillow 13.0.0 (latest, no fix published).
    Mitigation: magic-byte validation + quarantine on photo upload
    (app/routers_inspections.py, routers_master.py, routers_golden.py,
    routers_gauges.py) — Pillow itself is only a reportlab transitive
    dep and never parses unvalidated user uploads."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    audit = (root / "docs" / "DEPENDENCY-AUDIT.md").read_text()
    assert "CVE-2026-137940" in audit
    assert "13.0.0" in audit
    lock = (root / "backend" / "requirements.lock.txt").read_text()
    assert "pillow==13.0.0" in lock
