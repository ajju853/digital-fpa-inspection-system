"""Regression tests for the 109-API capture review findings (verified
against current code): QR serialization, ng_values wipe, seed parts,
pagination aliases, nested area count, soft-delete shape, inspector
delete scope, deactivated-user tokens, no auto-approve when rules are
unconfigured, machine-health repeat-read write amplification."""
import uuid

from tests.conftest import attach_barcode_photos, auth
from tests.test_api import _create_draft, _machine


def test_get_machine_returns_active_qr_like_post_and_patch(client, tokens):
    admin = auth(tokens, "admin")
    areas = client.get("/api/v1/production-areas", headers=admin).json()
    r = client.post("/api/v1/machines", headers=admin, json={
        "area_id": areas[0]["id"], "code": "REV-QR-01", "name": "Review QR"})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["qr_payload"] and created["qr_id"]
    got = client.get(f"/api/v1/machines/{created['id']}", headers=admin).json()
    assert got["qr_payload"] == created["qr_payload"]
    assert got["qr_id"] == created["qr_id"]
    patched = client.patch(f"/api/v1/machines/{created['id']}", headers=admin,
                           json={"name": "Review QR 2"}).json()
    assert patched["qr_payload"] == created["qr_payload"]


def test_nested_area_machine_count_matches_production_areas(client, tokens):
    admin = auth(tokens, "admin")
    areas = {a["code"]: a for a in
             client.get("/api/v1/production-areas", headers=admin).json()}
    machines = client.get("/api/v1/machines", headers=admin,
                          params={"page_size": 200}).json()["data"]
    for m in machines:
        assert m["area"]["machine_count"] == areas[m["area"]["code"]]["machine_count"], m
        assert m["area"]["machine_count"] > 0


def test_put_checkpoints_without_ng_values_preserves_or_defaults(client, tokens):
    admin = auth(tokens, "qm01")  # templates:manage is QM-only
    templates = client.get("/api/v1/inspection-templates", headers=admin).json()
    global_t = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    r = client.post(f"/api/v1/inspection-templates/{global_t['id']}/versions",
                    headers=admin)
    assert r.status_code == 201, r.text
    tv = r.json()
    payload = {"checkpoints": [
        {"checkpoint_id": c["checkpoint_id"], "label": c["label"],
         "result_type": "PASS_FAIL", "is_required": True, "is_enabled": True,
         "sort_order": c["sort_order"]}  # ng_values omitted on purpose
        for c in tv["checkpoints"]]}
    r = client.put(f"/api/v1/template-versions/{tv['id']}/checkpoints",
                   headers=admin, json=payload)
    assert r.status_code == 200, r.text
    for c in r.json()["checkpoints"]:
        assert c["ng_values"] == ["NG"], c


def test_demo_seed_includes_parts_with_current_revisions(client, tokens):
    r = client.get("/api/v1/parts", headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    parts = r.json()["data"]
    demo = [p for p in parts if p["part_number"].startswith("DEMO-PN-")]
    assert len(demo) >= 1
    assert all(any(rev["is_current"] for rev in p["revisions"]) for p in demo)
    assert all("DEMO" in p["name"] for p in demo)


def test_pagination_aliases_page_and_limit(client, tokens):
    insp = auth(tokens, "inspector01")
    _create_draft(client, tokens)
    # cursor mode unchanged
    r = client.get("/api/v1/inspections", headers=insp, params={"limit": 5})
    assert r.status_code == 200 and "next_cursor" in r.json()
    # page/page_size mode on inspections
    r = client.get("/api/v1/inspections", headers=insp,
                   params={"page": 1, "page_size": 5})
    body = r.json()
    assert r.status_code == 200 and body["page"] == 1 and body["page_size"] == 5
    assert body["total"] >= 1 and len(body["data"]) <= 5
    # limit alias on page-based machines list
    r = client.get("/api/v1/machines", headers=insp, params={"limit": 3})
    body = r.json()
    assert body["page_size"] == 3 and len(body["data"]) == 3


def test_machine_soft_delete_returns_object_with_message(client, tokens):
    admin = auth(tokens, "admin")
    areas = client.get("/api/v1/production-areas", headers=admin).json()
    m = client.post("/api/v1/machines", headers=admin, json={
        "area_id": areas[0]["id"], "code": "REV-DEL-01", "name": "To Delete"}).json()
    r = client.delete(f"/api/v1/machines/{m['id']}", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == m["id"] and body["is_active"] is False
    assert "soft delete" in body["message"]


def test_inspector_delete_only_own_draft(client, tokens):
    insp = _create_draft(client, tokens)
    # QE has inspections:delete too but is not the owner -> 403
    r = client.delete(f"/api/v1/inspections/{insp['id']}",
                      headers=auth(tokens, "qe01"))
    assert r.status_code == 403, r.text
    # Owner deletes own DRAFT -> 200
    r = client.delete(f"/api/v1/inspections/{insp['id']}",
                      headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text


def test_inspector_cannot_delete_submitted(client, tokens):
    from tests.test_mandatory_gates import _fill_all, _grade_and_barcodes, _submit
    insp = _create_draft(client, tokens)
    version = _fill_all(client, tokens, insp)
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/v1/inspections/{insp['id']}",
                      headers=auth(tokens, "inspector01"))
    assert r.status_code == 409, r.text


def test_deactivated_user_token_rejected(client, tokens):
    admin = auth(tokens, "admin")
    username = f"rev-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/users", headers=admin, json={
        "username": username, "full_name": "Review Temp",
        "password": "TempPass@123", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    user_id = r.json()["id"]
    from tests.conftest import login
    body = login(client, username, password="TempPass@123")
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    r = client.post(f"/api/v1/users/{user_id}/deactivate", headers=admin)
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    r = client.post("/api/v1/auth/refresh",
                    json={"refresh_token": body["refresh_token"]})
    assert r.status_code == 401, r.text


def test_submit_never_auto_approves_when_rules_unconfigured(client, tokens):
    """Seeded GLOBAL-FPA rule_set has rules_configured=false; a complete
    all-OK inspection must route to Quality, never APPROVED."""
    from tests.test_mandatory_gates import _fill_all, _grade_and_barcodes, _submit
    insp = _create_draft(client, tokens)
    version = _fill_all(client, tokens, insp)
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    r = _submit(client, tokens, insp, version)
    assert r.status_code == 200, r.text
    assert r.json()["status"] != "APPROVED", r.json()
    assert r.json()["status"] in ("SUBMITTED", "PENDING", "UNDER_REVIEW")


def test_machine_health_repeat_read_does_not_append_history(client, tokens):
    qe = auth(tokens, "qe01")
    machine = _machine(client, tokens, "MLD-01")
    client.get("/api/v1/intelligence/machine-health", headers=qe)
    first = client.get(
        f"/api/v1/intelligence/machine-health/{machine['id']}/history",
        headers=qe).json()
    client.get("/api/v1/intelligence/machine-health", headers=qe)
    client.get("/api/v1/intelligence/machine-health/areas/comparison", headers=qe)
    second = client.get(
        f"/api/v1/intelligence/machine-health/{machine['id']}/history",
        headers=qe).json()
    assert len(second) == len(first)
