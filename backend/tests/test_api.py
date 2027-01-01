"""End-to-end API tests: seed counts, auth/RBAC, QR, inspection lifecycle,
status calculation, review, revision, photos, reports, dashboard, audit,
idempotency, barcode rules."""
import io
import uuid

from tests.conftest import (attach_barcode_photos,
                            attach_checkpoint_photo, auth,
                            fill_unset_checkpoints, login)

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")


def test_health_and_seed_counts(client, tokens):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    areas = client.get("/api/v1/production-areas", headers=auth(tokens, "inspector01")).json()
    counts = {a["code"]: a["machine_count"] for a in areas}
    assert counts == {"MOULDING": 29, "ASSEMBLY_ONLINE": 7, "FIREWALL": 5}
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()
    assert machines["total"] == 41
    # SEC-FPA-021: read-only inspector gets no QR payloads.
    assert all(m["qr_payload"] is None for m in machines["data"])
    managed = client.get("/api/v1/machines?page_size=200",
                         headers=auth(tokens, "admin")).json()
    assert all(m["qr_payload"].startswith("FPA1:") for m in managed["data"])
    grades = client.get("/api/v1/surface-grades", headers=auth(tokens, "inspector01")).json()
    assert [g["code"] for g in grades] == ["A", "B", "C"]


def test_auth_failures_and_rbac(client, tokens):
    bad = client.post("/api/v1/auth/login",
                      json={"username": "inspector01", "password": "wrong-password"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "UNAUTHENTICATED"
    assert client.get("/api/v1/machines").status_code == 401
    # Inspector cannot manage users / review; dashboard is View.
    assert client.get("/api/v1/users", headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/reviews/queue",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/dashboard/summary",
                      headers=auth(tokens, "inspector01")).status_code == 200
    # Audit View for QE/QM/Admin (matrix), No for Inspector.
    assert client.get("/api/v1/audit-logs", headers=auth(tokens, "qe01")).status_code == 200
    assert client.get("/api/v1/audit-logs", headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=auth(tokens, "qm01")).status_code == 200


def test_refresh_rotation_and_reuse_detection(client):
    tokens = login(client, "inspector01")
    refreshed = client.post("/api/v1/auth/refresh",
                            json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    reuse = client.post("/api/v1/auth/refresh",
                        json={"refresh_token": tokens["refresh_token"]})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "TOKEN_REUSE_DETECTED"
    # family revoked: the new token is dead too
    dead = client.post("/api/v1/auth/refresh",
                       json={"refresh_token": refreshed.json()["refresh_token"]})
    assert dead.status_code == 401


def _setup_part(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"PN-{uuid.uuid4().hex[:8]}",
                          "name": "Test Bracket", "revision_code": "A"})
    assert r.status_code == 201, r.text
    return r.json()


def _machine(client, tokens, code="MLD-01"):
    # admin (qr_labels:manage) so qr_payload is present (SEC-FPA-021)
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "admin")).json()["data"]
    return next(m for m in machines if m["code"] == code)


def test_qr_validate(client, tokens):
    machine = _machine(client, tokens)
    ok = client.post("/api/v1/machines/qr/validate", headers=auth(tokens, "inspector01"),
                     json={"qr_payload": machine["qr_payload"]})
    assert ok.status_code == 200
    assert ok.json()["machine"]["code"] == "MLD-01"
    assert ok.json()["applicable_template"]["version_number"] >= 1
    malformed = client.post("/api/v1/machines/qr/validate",
                            headers=auth(tokens, "inspector01"),
                            json={"qr_payload": "FPA1:not-a-uuid:0000"})
    assert malformed.status_code == 422
    unknown = client.post("/api/v1/machines/qr/validate",
                          headers=auth(tokens, "inspector01"),
                          json={"qr_payload": f"FPA1:{uuid.uuid4()}:0000"})
    assert unknown.status_code in (404, 422)


def _create_draft(client, tokens, machine_code="MLD-01"):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, machine_code)
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"],
                          "batch_lot": "LOT-1"})
    assert r.status_code == 201, r.text
    return r.json()


def _complete_and_submit(client, tokens, insp, grade="A", barcode_suffix=None):
    suffix = barcode_suffix or uuid.uuid4().hex[:6]
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "inspector01")).json()
    grade_id = next(g["id"] for g in grades if g["code"] == grade)
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": grade_id,
                           "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": f"INT-{suffix}"},
                       {"barcode_type": "EXTERNAL", "value": f"EXT-{suffix}"},
                       {"barcode_type": "BIN_CARD", "value": f"BIN-{suffix}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    headers = auth(tokens, "inspector01")
    version = fill_unset_checkpoints(client, headers, insp["id"], version)
    attach_barcode_photos(client, headers, insp["id"])
    # DEF-002: every NG checkpoint needs a READY CHECKPOINT photo.
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=headers).json()
    for c in detail["checkpoints"]:
        if c["verdict"] == "NG" or c["result_value"] == "NG":
            attach_checkpoint_photo(client, headers, insp["id"],
                                    c["checkpoint_id"])
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers=auth(tokens, "inspector01"),
                    json={"expected_version": version})
    return r


def test_inspection_lifecycle_unconfigured_goes_to_review(client, tokens):
    insp = _create_draft(client, tokens)
    assert insp["status"] == "DRAFT"
    assert len(insp["checkpoints"]) == 20
    assert all(c["is_enabled"] is True and c["is_required"] is True
               for c in insp["checkpoints"])  # seeded enabled, labels QE TO CONFIGURE
    r = _complete_and_submit(client, tokens, insp)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "UNDER_REVIEW"  # never auto-approve unconfigured
    assert body["inspection_number"].startswith("FPA-")
    assert any(x["code"] == "RULES_NOT_CONFIGURED" for x in body["status_reasons"])
    # submitted record immutable
    patch = client.patch(f"/api/v1/inspections/{insp['id']}",
                         headers=auth(tokens, "inspector01"),
                         json={"batch_lot": "HACK"})
    assert patch.status_code == 409
    # QE queue contains it; QE approves with comment
    queue = client.get("/api/v1/reviews/queue", headers=auth(tokens, "qe01")).json()
    assert any(i["id"] == insp["id"] for i in queue["data"])
    review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"),
                         json={"action": "APPROVE", "comment": "Verified OK"})
    assert review.status_code == 200, review.text
    assert review.json()["to_status"] == "APPROVED"
    # inspector notified
    notifs = client.get("/api/v1/notifications", headers=auth(tokens, "inspector01")).json()
    assert any(n["type"] == "INSPECTION_APPROVED" for n in notifs["data"])


def test_incomplete_submit_and_barcode_rules(client, tokens):
    insp = _create_draft(client, tokens, "ASM-01")
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INCOMPLETE_INSPECTION"
    missing = r.json()["error"]["details"]["missing"]
    assert "barcode:INTERNAL" in missing and "surface_grade" in missing
    # manual entry without reason rejected
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [{"barcode_type": "INTERNAL", "value": "X1",
                                        "scan_source": "MANUAL"}]})
    assert r.status_code == 422
    # same value for two types rejected
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [{"barcode_type": "INTERNAL", "value": "SAME1"},
                                       {"barcode_type": "EXTERNAL", "value": "same1"}]})
    assert r.status_code == 422


def test_duplicate_barcode_warning_and_lookup(client, tokens):
    insp1 = _create_draft(client, tokens, "FWL-01")
    suffix = uuid.uuid4().hex[:6]
    assert _complete_and_submit(client, tokens, insp1, barcode_suffix=suffix).status_code == 200
    insp2 = _create_draft(client, tokens, "FWL-02")
    r = client.put(f"/api/v1/inspections/{insp2['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [{"barcode_type": "INTERNAL", "value": f"INT-{suffix}"}],
                         "expected_version": insp2["version"]})
    assert r.status_code == 200
    assert r.json()["barcodes"][0]["validation_status"] == "DUPLICATE_WARNING"
    lookup = client.post(f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}",
                         headers=auth(tokens, "qe01"))
    assert lookup.status_code == 200
    assert len(lookup.json()["data"]) >= 2


def test_idempotent_create_and_submit(client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-02")
    client_uuid = str(uuid.uuid4())
    headers = {**auth(tokens, "inspector01"), "Idempotency-Key": str(uuid.uuid4())}
    payload = {"id": client_uuid, "machine_id": machine["id"],
               "part_revision_id": part["revisions"][0]["id"]}
    r1 = client.post("/api/v1/inspections", headers=headers, json=payload)
    r2 = client.post("/api/v1/inspections", headers=headers, json=payload)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"] == client_uuid
    # same key, different payload -> 422
    r3 = client.post("/api/v1/inspections", headers=headers,
                     json={**payload, "batch_lot": "DIFFERENT"})
    assert r3.status_code == 422
    assert r3.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"


def test_photo_upload_flow_and_magic_bytes(client, tokens):
    insp = _create_draft(client, tokens, "MLD-03")
    r = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "SURFACE", "content_type": "image/png"})
    assert r.status_code == 201, r.text
    photo_id = r.json()["id"]
    up = client.post(f"/api/v1/photos/{photo_id}/upload",
                     headers=auth(tokens, "inspector01"),
                     files={"file": ("evidence.png", io.BytesIO(PNG_1PX), "image/png")})
    assert up.status_code == 200, up.text
    assert up.json()["upload_status"] == "READY"
    assert up.json()["sha256"]
    content = client.get(f"/api/v1/photos/{photo_id}/content",
                         headers=auth(tokens, "qe01"))
    assert content.status_code == 200 and content.content == PNG_1PX
    # fake image rejected + quarantined
    r2 = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                     headers=auth(tokens, "inspector01"),
                     json={"photo_type": "SURFACE", "content_type": "image/png"})
    bad = client.post(f"/api/v1/photos/{r2.json()['id']}/upload",
                      headers=auth(tokens, "inspector01"),
                      files={"file": ("evil.png", io.BytesIO(b"not an image"), "image/png")})
    assert bad.status_code == 422


def test_revision_flow_preserves_original(client, tokens):
    insp = _create_draft(client, tokens, "ASM-02")
    assert _complete_and_submit(client, tokens, insp).status_code == 200
    review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"),
                         json={"action": "REQUEST_REVISION",
                               "comment": "Barcode photo unclear, redo"})
    assert review.status_code == 200, review.text
    revision_id = review.json()["revision_inspection_id"]
    assert revision_id
    original = client.get(f"/api/v1/inspections/{insp['id']}",
                          headers=auth(tokens, "qe01")).json()
    assert original["status"] == "UNDER_REVIEW"  # unchanged
    revision = client.get(f"/api/v1/inspections/{revision_id}",
                          headers=auth(tokens, "inspector01")).json()
    assert revision["status"] == "DRAFT"
    assert revision["revision_number"] == 2
    assert len(revision["barcodes"]) == 3  # pre-filled


def test_template_configuration_enables_auto_decision(client, tokens):
    templates = client.get("/api/v1/inspection-templates",
                           headers=auth(tokens, "qe01")).json()
    global_template = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    # QM creates draft version, configures all 20 checkpoints with real
    # (non-placeholder) labels, QM publishes. Configuring only some would
    # leave unapproved placeholders enabled, which must never auto-approve
    # (audit finding 3; see test_placeholder_checkpoints.py).
    draft = client.post(
        f"/api/v1/inspection-templates/{global_template['id']}/versions",
        headers=auth(tokens, "qm01"))
    assert draft.status_code == 201, draft.text
    draft = draft.json()
    checkpoints = draft["checkpoints"]
    for cp in checkpoints:
        cp.update({"is_enabled": True, "is_required": True, "ng_values": ["NG"],
                   "label": f"Configured checkpoint {cp['code']}",
                   "acceptance_criteria": "QE-supplied criterion (test fixture)",
                   "config": {}})
        if cp["code"] == "CP-01":
            cp.update({"label": "Surface finish visual",
                       "acceptance_criteria": "No visible scratches"})
    bulk = client.put(f"/api/v1/template-versions/{draft['id']}/checkpoints",
                      headers=auth(tokens, "qm01"),
                      json={"checkpoints": [{k: cp[k] for k in (
                          "checkpoint_id", "label", "instruction", "acceptance_criteria",
                          "result_type", "is_required", "is_enabled", "sort_order",
                          "numeric_min", "numeric_max", "unit", "select_options",
                          "ng_values", "photo_required", "config")} for cp in checkpoints]})
    assert bulk.status_code == 200, bulk.text
    rules = {"ng_policy": "REJECT",
             "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
             "barcode_policy": {"invalid_format": "BLOCK", "duplicate": "WARN"},
             "required_photo_policy": "BLOCK", "rules_configured": True}
    patched = client.patch(f"/api/v1/template-versions/{draft['id']}",
                           headers=auth(tokens, "qm01"), json={"rule_set": rules})
    assert patched.status_code == 200
    # QE cannot publish; QM can
    assert client.post(f"/api/v1/template-versions/{draft['id']}/publish",
                       headers=auth(tokens, "qe01")).status_code == 403
    published = client.post(f"/api/v1/template-versions/{draft['id']}/publish",
                            headers=auth(tokens, "qm01"))
    assert published.status_code == 200, published.text

    # Now: all OK + grade A => APPROVED automatically
    insp = _create_draft(client, tokens, "MLD-04")
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    assert len(enabled) == 20  # publish gate: all 20 required enabled
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"),
                   json={"results": [{"checkpoint_id": enabled[0]["checkpoint_id"],
                                       "result_value": "OK"}],
                         "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    insp2 = {**insp, "version": r.json()["version"]}
    submitted = _complete_and_submit(client, tokens, insp2, grade="A")
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "APPROVED"

    # NG => REJECTED automatically
    insp = _create_draft(client, tokens, "MLD-05")
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"),
                   json={"results": [{"checkpoint_id": enabled[0]["checkpoint_id"],
                                       "result_value": "NG", "remark": "Scratches"}],
                         "expected_version": insp["version"]})
    insp2 = {**insp, "version": r.json()["version"]}
    submitted = _complete_and_submit(client, tokens, insp2, grade="A")
    assert submitted.json()["status"] == "REJECTED"


def test_reports_dashboard_audit_sync(client, tokens):
    summary = client.get("/api/v1/dashboard/summary", headers=auth(tokens, "qm01"))
    assert summary.status_code == 200
    body = summary.json()
    assert body["total"] >= 5
    assert len(body["by_area"]) == 3
    pareto = client.get("/api/v1/dashboard/ng-pareto", headers=auth(tokens, "qm01")).json()
    assert any(p["checkpoint_code"] == "CP-01" for p in pareto)

    catalog = client.get("/api/v1/reports/catalog", headers=auth(tokens, "qm01")).json()
    assert len(catalog) == 10
    # R10 (monthly summary) requires month=YYYY-MM.
    from datetime import datetime, timezone
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    for code, fmt, params in (("R7", "EXCEL", {}), ("R8", "PDF", {}),
                              ("R10", "EXCEL", {"month": month})):
        r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                        json={"report_code": code, "format": fmt,
                              "parameters": params})
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "COMPLETED", r.text
        download = client.get(f"/api/v1/reports/exports/{r.json()['id']}/download",
                              headers=auth(tokens, "qm01"))
        assert download.status_code == 200
        assert len(download.content) > 500
    # Matrix Reports No for Inspector: neither R7 nor own-activity R6.
    for code in ("R7", "R6"):
        assert client.post("/api/v1/reports/exports",
                           headers=auth(tokens, "inspector01"),
                           json={"report_code": code, "format": "EXCEL",
                                 "parameters": {}}).status_code == 403

    audit = client.get("/api/v1/audit-logs?limit=50", headers=auth(tokens, "qm01")).json()
    actions = {a["action"] for a in audit["data"]}
    assert "INSPECTION_SUBMITTED" in actions

    ref = client.get("/api/v1/sync/reference-data", headers=auth(tokens, "inspector01"))
    assert ref.status_code == 200
    assert len(ref.json()["machines"]) == 41
    sync = client.post("/api/v1/sync/sessions", headers=auth(tokens, "inspector01"),
                       json={"device_id": "test-device", "operations_applied": 3})
    assert sync.status_code == 200


def test_own_scope_visibility(client, tokens):
    # Create second inspector; first inspector's inspections not visible
    created = client.post("/api/v1/users", headers=auth(tokens, "admin"),
                          json={"username": "inspector02", "full_name": "Second Inspector",
                                "password": "ChangeMe@123", "roles": ["INSPECTOR"]})
    assert created.status_code == 201, created.text
    other = login(client, "inspector02")
    headers = {"Authorization": f"Bearer {other['access_token']}"}
    listing = client.get("/api/v1/inspections", headers=headers).json()
    assert listing["data"] == []
    mine = client.get("/api/v1/inspections?limit=5",
                      headers=auth(tokens, "inspector01")).json()["data"]
    assert mine
    assert client.get(f"/api/v1/inspections/{mine[0]['id']}",
                      headers=headers).status_code == 404  # no existence leak
