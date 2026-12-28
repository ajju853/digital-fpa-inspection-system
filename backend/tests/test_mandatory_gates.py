"""Mandatory-gate fixes: 20 required checkpoints, barcode photos,
mandatory-NG rejection, must_change_password enforcement, is_demo
preservation, UTC timestamps, _score_sum removal, negative cases
(401/403/409/422, duplicate submit/barcode, rejection flow, PDF export).
"""
import uuid

from tests.conftest import (attach_barcode_photos,
                            attach_checkpoint_photo, auth, login)
from tests.test_api import _create_draft


def _fill_all(client, tokens, insp, ng_code=None, ng_remark="gate test NG"):
    headers = auth(tokens, "inspector01")
    results = []
    for c in insp["checkpoints"]:
        if ng_code and c["code"] == ng_code:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "NG", "remark": ng_remark})
        else:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "OK"})
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=headers,
                   json={"results": results,
                         "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    return r.json()["version"]


def _grade_and_barcodes(client, tokens, insp, version, suffix=None):
    headers = auth(tokens, "inspector01")
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    suffix = suffix or uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers, json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": f"G-INT-{suffix}"},
                           {"barcode_type": "EXTERNAL", "value": f"G-EXT-{suffix}"},
                           {"barcode_type": "BIN_CARD", "value": f"G-BIN-{suffix}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    return r.json()["version"], suffix


def _submit(client, tokens, insp, version, key=None):
    headers = auth(tokens, "inspector01")
    if key:
        headers = {**headers, "Idempotency-Key": key}
    return client.post(f"/api/v1/inspections/{insp['id']}/submit",
                       headers=headers, json={"expected_version": version})


# ---- 1. publish gate + seed -------------------------------------------

def test_seed_global_template_20_required_enabled(client, tokens):
    templates = client.get("/api/v1/inspection-templates",
                           headers=auth(tokens, "qm01")).json()
    global_tpl = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    cps = global_tpl["published_version"]["checkpoints"]
    assert len(cps) == 20
    assert all(c["is_required"] and c["is_enabled"] for c in cps)


def test_publish_blocked_until_all_20_required_enabled(client, tokens):
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"GATE-{uuid.uuid4().hex[:8]}", "name": "Gate Part",
        "revision_code": "A"}).json()
    template = client.post("/api/v1/inspection-templates",
                           headers=auth(tokens, "qm01"), json={
                               "code": f"GATE-TPL-{uuid.uuid4().hex[:6]}",
                               "name": "Gate template",
                               "part_id": part["id"]}).json()
    version = client.post(
        f"/api/v1/inspection-templates/{template['id']}/versions",
        headers=auth(tokens, "qm01")).json()
    checkpoints = client.get("/api/v1/checkpoints",
                             headers=auth(tokens, "qe01")).json()
    items = [{"checkpoint_id": cp["id"],
              "label": f"Checkpoint {cp['code']} [QE TO CONFIGURE]",
              "result_type": "PASS_FAIL", "is_required": True,
              "is_enabled": cp["code"] != "CP-20",  # one disabled
              "sort_order": i + 1, "ng_values": ["NG"], "config": {}}
             for i, cp in enumerate(sorted(checkpoints, key=lambda c: c["code"]))]
    bulk = client.put(f"/api/v1/template-versions/{version['id']}/checkpoints",
                      headers=auth(tokens, "qm01"),
                      json={"checkpoints": items})
    assert bulk.status_code == 200, bulk.text
    blocked = client.post(f"/api/v1/template-versions/{version['id']}/publish",
                          headers=auth(tokens, "qm01"))
    assert blocked.status_code == 422, blocked.text
    details = blocked.json()["error"]["details"]
    assert details["enabled_required"] == 19
    assert details["disabled_required"] == ["CP-20"]
    for item in items:
        item["is_enabled"] = True
    assert client.put(f"/api/v1/template-versions/{version['id']}/checkpoints",
                      headers=auth(tokens, "qm01"),
                      json={"checkpoints": items}).status_code == 200
    published = client.post(f"/api/v1/template-versions/{version['id']}/publish",
                            headers=auth(tokens, "qm01"))
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "PUBLISHED"


# ---- 2 + 4. submit gates ------------------------------------------------

def test_submit_blocked_unset_checkpoint_and_missing_barcode_photos(client, tokens):
    insp = _create_draft(client, tokens, "MLD-07")
    version = _fill_all(client, tokens, insp)
    # Un-answer CP-05 by clearing its result.
    cp05 = next(c for c in insp["checkpoints"] if c["code"] == "CP-05")
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{"checkpoint_id": cp05["checkpoint_id"],
                                    "result_value": None}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version, _ = _grade_and_barcodes(client, tokens, insp, r.json()["version"])
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    missing = resp.json()["error"]["details"]["missing"]
    assert "checkpoint:CP-05" in missing
    assert "barcode_photo:INTERNAL" in missing
    assert "barcode_photo:EXTERNAL" in missing
    assert "barcode_photo:BIN_CARD" in missing


def test_checkpoint_photo_requires_checkpoint_id(client, tokens):
    insp = _create_draft(client, tokens, "MLD-08")
    headers = auth(tokens, "inspector01")
    bad = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                      headers=headers,
                      json={"photo_type": "CHECKPOINT",
                            "content_type": "image/png"})
    assert bad.status_code == 422
    assert "checkpoint_id" in bad.json()["error"]["details"]["fields"]
    unknown_type = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                               headers=headers,
                               json={"photo_type": "WHATEVER",
                                     "content_type": "image/png"})
    assert unknown_type.status_code == 422
    cp = insp["checkpoints"][0]
    ok = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                     headers=headers,
                     json={"photo_type": "CHECKPOINT",
                           "checkpoint_id": cp["checkpoint_id"],
                           "content_type": "image/png"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["checkpoint_id"] == cp["checkpoint_id"]


# ---- 3. mandatory NG rejection flow -------------------------------------

def test_mandatory_ng_rejects_notifies_qe_and_enters_queue(client, tokens):
    insp = _create_draft(client, tokens, "MLD-09")
    version = _fill_all(client, tokens, insp, ng_code="CP-04",
                        ng_remark="gate: visible defect")
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    # DEF-002: the NG checkpoint needs its own READY checkpoint photo.
    cp04 = next(c for c in insp["checkpoints"] if c["code"] == "CP-04")
    attach_checkpoint_photo(client, auth(tokens, "inspector01"),
                            insp["id"], cp04["checkpoint_id"])
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "REJECTED"
    assert any(r["code"] == "NG_CHECKPOINT" and r["mandatory"]
               for r in resp.json()["status_reasons"])
    queue = client.get("/api/v1/reviews/queue?limit=100",
                       headers=auth(tokens, "qe01")).json()
    assert any(i["id"] == insp["id"] and i["status"] == "REJECTED"
               for i in queue["data"])
    notifs = client.get("/api/v1/notifications?limit=100",
                        headers=auth(tokens, "qe01")).json()
    assert any(n["type"] == "INSPECTION_REJECTED"
               and n["entity_id"] == insp["id"] for n in notifs["data"])


def test_mandatory_ng_without_remark_blocked_422(client, tokens):
    insp = _create_draft(client, tokens, "MLD-10")
    version = _fill_all(client, tokens, insp, ng_code="CP-04", ng_remark=None)
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert "remark:CP-04" in resp.json()["error"]["details"]["missing"]


# ---- 5. barcode-lookup detail -------------------------------------------

def test_barcode_lookup_returns_barcodes_checkpoints_photos(client, tokens):
    insp = _create_draft(client, tokens, "MLD-11")
    version = _fill_all(client, tokens, insp)
    version, suffix = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    assert _submit(client, tokens, insp, version).status_code == 200
    lookup = client.post(f"/api/v1/inspections/barcode-lookup?value=G-INT-{suffix}",
                         headers=auth(tokens, "qe01"))
    assert lookup.status_code == 200, lookup.text
    row = next(r for r in lookup.json()["data"] if r["id"] == insp["id"])
    assert {b["barcode_type"] for b in row["barcodes"]} == {
        "INTERNAL", "EXTERNAL", "BIN_CARD"}
    assert len(row["checkpoints"]) == 20
    assert {p["photo_type"] for p in row["photos"]} >= {
        "BARCODE_INTERNAL", "BARCODE_EXTERNAL", "BARCODE_BIN_CARD"}
    assert row["submitted_at"].endswith("Z")
    assert row["created_at"].endswith("Z")


# ---- 6. must_change_password ---------------------------------------------

def test_must_change_password_blocks_all_but_change_and_logout(client, tokens):
    username = f"gate_{uuid.uuid4().hex[:8]}"
    created = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": username, "full_name": "Gate User",
        "password": "TempPass@123", "roles": ["INSPECTOR"]})
    assert created.status_code == 201, created.text
    assert created.json()["must_change_password"] is True
    session = login(client, username, "TempPass@123",
                    change_password_if_required=False)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    for method, path in (("GET", "/api/v1/auth/me"),
                         ("GET", "/api/v1/machines"),
                         ("GET", "/api/v1/inspections"),
                         ("GET", "/api/v1/notifications")):
        r = client.request(method, path, headers=headers)
        assert r.status_code == 403, (path, r.text)
        assert r.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    changed = client.post("/api/v1/auth/change-password", headers=headers, json={
        "current_password": "TempPass@123", "new_password": "NewTemp@4567"})
    assert changed.status_code == 200, changed.text
    session2 = login(client, username, "NewTemp@4567")
    headers2 = {"Authorization": f"Bearer {session2['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=headers2).status_code == 200
    out = client.post("/api/v1/auth/logout", headers=headers2,
                      json={"refresh_token": session2["refresh_token"]})
    assert out.status_code == 200


# ---- 7. is_demo preservation ----------------------------------------------

def test_is_demo_kept_when_config_values_unchanged(client, tokens):
    headers = auth(tokens, "qm01")
    cfg = client.get("/api/v1/intelligence/alert-config", headers=headers).json()
    body = {k: cfg[k] for k in ("min_repeat_count", "window_hours",
                                 "severity_thresholds", "escalation_hours",
                                 "surge_multiplier", "surge_min_count",
                                 "area_detection_enabled", "responsible_role",
                                 "note")}
    saved = client.put("/api/v1/intelligence/alert-config",
                       headers=headers, json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["is_demo"] == cfg["is_demo"]

    hcfg = client.get("/api/v1/intelligence/health-config",
                      headers=headers).json()
    saved = client.put("/api/v1/intelligence/health-config", headers=headers,
                       json={"weights": hcfg["weights"], "bands": hcfg["bands"],
                             "min_inspections": hcfg["min_inspections"],
                             "note": hcfg["note"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["is_demo"] == hcfg["is_demo"]

    shifts = client.get("/api/v1/intelligence/shifts", headers=headers).json()
    shift = shifts[0]
    patched = client.patch(f"/api/v1/intelligence/shifts/{shift['id']}",
                           headers=headers, json={"name": shift["name"]})
    assert patched.status_code == 200, patched.text
    assert patched.json()["is_demo"] == shift["is_demo"]


# ---- 8 + 9. timestamps / _score_sum / health queries ----------------------

def test_timestamps_utc_z_and_no_score_sum(client, tokens):
    headers = auth(tokens, "qm01")
    comparison = client.get(
        "/api/v1/intelligence/machine-health/areas/comparison?period_type=WEEKLY",
        headers=headers)
    assert comparison.status_code == 200, comparison.text
    assert "_score_sum" not in comparison.text
    for area in comparison.json()["areas"]:
        assert "average_score" in area

    machines = client.get("/api/v1/machines?page_size=1",
                          headers=headers).json()["data"]
    history = client.get(
        f"/api/v1/intelligence/machine-health/{machines[0]['id']}/history",
        headers=headers)
    assert history.status_code == 200, history.text
    for row in history.json():
        assert row["period_start"].endswith("Z"), row
        assert row["recorded_at"].endswith("Z"), row

    defects = client.get("/api/v1/intelligence/defect-history?limit=5",
                         headers=headers)
    assert defects.status_code == 200, defects.text
    for row in defects.json():
        assert row["submitted_at"] is None or row["submitted_at"].endswith("Z")


def test_machine_health_ranking_query_count_bounded(client, tokens):
    from sqlalchemy import event

    from app.database import engine
    counter = {"n": 0}

    def count(conn, cursor, statement, parameters, context, executemany):
        counter["n"] += 1

    event.listen(engine, "before_cursor_execute", count)
    try:
        r = client.get("/api/v1/intelligence/machine-health?period_type=WEEKLY",
                       headers=auth(tokens, "qm01"))
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert r.status_code == 200, r.text
    ranking = r.json()["ranking"]
    assert len(ranking) >= 41
    # Batched stats: reads are O(1) grouped queries; remaining statements
    # are ~3 writes per machine (score/history/audit). The old per-machine
    # stats path needed ~6 extra reads per machine on top of the writes.
    assert counter["n"] < 60 + 4 * len(ranking), counter["n"]


# ---- 10. negative cases ----------------------------------------------------

def test_negative_401_403_409_422(client, tokens):
    assert client.get("/api/v1/machines").status_code == 401
    assert client.get("/api/v1/machines", headers={
        "Authorization": "Bearer not-a-token"}).status_code == 401
    assert client.get("/api/v1/users",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.post("/api/v1/inspections", headers=auth(tokens, "qe01"),
                       json={"machine_id": str(uuid.uuid4()),
                             "part_revision_id": str(uuid.uuid4())}).status_code in (403, 422)
    insp = _create_draft(client, tokens, "MLD-12")
    conflict = client.patch(f"/api/v1/inspections/{insp['id']}",
                            headers=auth(tokens, "inspector01"),
                            json={"batch_lot": "X",
                                  "expected_version": insp["version"] + 99})
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "CONFLICT"
    invalid = client.post("/api/v1/inspections",
                          headers=auth(tokens, "inspector01"),
                          json={"machine_id": "not-a-uuid",
                                "part_revision_id": str(uuid.uuid4())})
    assert invalid.status_code == 422


def test_duplicate_submit_idempotent_and_second_submit_409(client, tokens):
    insp = _create_draft(client, tokens, "MLD-13")
    version = _fill_all(client, tokens, insp)
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    key = f"gate-submit-{uuid.uuid4().hex}"
    first = _submit(client, tokens, insp, version, key=key)
    assert first.status_code == 200, first.text
    replay = _submit(client, tokens, insp, version, key=key)
    assert replay.status_code == 200, replay.text
    assert replay.json()["inspection_number"] == first.json()["inspection_number"]
    second = _submit(client, tokens, insp, first.json()["version"])
    assert second.status_code == 409, second.text


def test_duplicate_barcode_within_payload_and_across_inspections(client, tokens):
    insp = _create_draft(client, tokens, "MLD-14")
    version = _fill_all(client, tokens, insp)
    headers = auth(tokens, "inspector01")
    dup_payload = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                             headers=headers, json={
                                 "barcodes": [
                                     {"barcode_type": "INTERNAL", "value": "SAME-1"},
                                     {"barcode_type": "EXTERNAL", "value": "SAME-1"}],
                                 "expected_version": version})
    assert dup_payload.status_code == 422, dup_payload.text

    version, suffix = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, headers, insp["id"])
    assert _submit(client, tokens, insp, version).status_code == 200

    insp2 = _create_draft(client, tokens, "MLD-15")
    version2 = _fill_all(client, tokens, insp2)
    # Reuse the first inspection's INTERNAL value: flagged, never silent.
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp2['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "expected_version": version2})
    version2 = r.json()["version"]
    r = client.put(f"/api/v1/inspections/{insp2['id']}/barcodes",
                   headers=headers, json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": f"G-INT-{suffix}"},
                           {"barcode_type": "EXTERNAL",
                            "value": f"G2-EXT-{uuid.uuid4().hex[:6]}"},
                           {"barcode_type": "BIN_CARD",
                            "value": f"G2-BIN-{uuid.uuid4().hex[:6]}"}],
                       "expected_version": version2})
    assert r.status_code == 200, r.text
    internal = next(b for b in r.json()["barcodes"]
                    if b["barcode_type"] == "INTERNAL")
    assert internal["validation_status"] == "DUPLICATE_WARNING"


def test_pdf_export_download(client, tokens):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R8", "format": "PDF",
                          "parameters": {}})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "COMPLETED"
    assert r.json()["created_at"].endswith("Z")
    download = client.get(f"/api/v1/reports/exports/{r.json()['id']}/download",
                          headers=auth(tokens, "qm01"))
    assert download.status_code == 200
    assert download.content.startswith(b"%PDF")
    assert len(download.content) > 500
