"""Slice H live E2E (dashboard/QI/reports/gauges/golden/templates/
grades/settings/bulk/QR/notifications/audit) — adversarial edges on an
isolated temp DB (conftest). Each assert is the sane contract; a failure
is a real bug to fix, not a test to weaken."""
import io
import uuid
from datetime import date, timedelta

from tests.conftest import PNG_1PX, auth

TODAY = date.today()


def _sfx():
    return uuid.uuid4().hex[:8].upper()


def _part(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"SLH-{_sfx()}", "name": "Slice H Part",
        "revision_code": "A"})
    assert r.status_code == 201, r.text
    return r.json()


def _gauge(client, tokens, **over):
    body = {"code": f"GH-{_sfx()}", "name": "Gauge H",
            "gauge_type": "Micrometer", "serial_number": f"SN-{_sfx()}",
            "range_min": 0, "range_max": 25, "range_unit": "mm",
            "certificate_number": f"CERT-{_sfx()}",
            "last_calibration_date": (TODAY - timedelta(days=30)).isoformat(),
            "calibration_due_date": (TODAY + timedelta(days=180)).isoformat()}
    body.update(over)
    return client.post("/api/v1/gauges", headers=auth(tokens, "qm01"),
                       json=body)


# ---------------- dashboard / reports ----------------
def test_dashboard_and_pareto_aging_rbac_and_bounds(client, tokens):
    for who in ("qe01", "qm01", "admin"):
        r = client.get("/api/v1/dashboard/summary", headers=auth(tokens, who))
        assert r.status_code == 200, (who, r.text)
        body = r.json()
        assert body["total"] == sum(body["by_status"].values())
        assert sum(a["total"] for a in body["by_area"]) == body["total"]
    assert client.get("/api/v1/dashboard/summary",
                      headers=auth(tokens, "inspector01")).status_code in (200, 403)
    assert client.get("/api/v1/dashboard/summary").status_code == 401
    for path in ("/api/v1/dashboard/summary", "/api/v1/dashboard/ng-pareto"):
        r = client.get(f"{path}?date_from=2026-12-21&date_to=2026-12-20",
                       headers=auth(tokens, "qm01"))
        assert r.status_code == 422, (path, r.text)
        r = client.get(f"{path}?date_from=not-a-date",
                       headers=auth(tokens, "qm01"))
        assert r.status_code == 422, (path, r.text)
        # Extreme-but-parseable dates must not 500 (overflow).
        r = client.get(f"{path}?date_from=0001-01-01&date_to=9999-12-31",
                       headers=auth(tokens, "qm01"))
        assert r.status_code in (200, 422), (path, r.status_code, r.text)
    r = client.get("/api/v1/dashboard/aging", headers=auth(tokens, "qm01"))
    assert r.status_code == 200 and isinstance(r.json(), list)


def test_reports_extreme_dates_and_params_never_500(client, tokens):
    h = auth(tokens, "qm01")
    assert client.get("/api/v1/reports/catalog", headers=h).status_code == 200
    cases = [
        {"report_code": "R7", "format": "EXCEL",
         "parameters": {"date_from": "0001-01-01"}},
        {"report_code": "R7", "format": "PDF",
         "parameters": {"date_from": "0001-01-01", "date_to": "9999-12-31"}},
        {"report_code": "R10", "format": "EXCEL",
         "parameters": {"month": "9999-12"}},
        {"report_code": "R10", "format": "EXCEL",
         "parameters": {"month": "2026-13"}},
        {"report_code": "R10", "format": "EXCEL",
         "parameters": {"month": 202612}},
        {"report_code": "R2", "format": "EXCEL",
         "parameters": {"machine_id": "not-a-uuid"}},
        {"report_code": "R4", "format": "EXCEL",
         "parameters": {"part_number": 123}},
        {"report_code": "R5", "format": "EXCEL",
         "parameters": {"barcode": ["x"]}},
        {"report_code": "R7", "format": "EXCEL",
         "parameters": {"date_from": ["2026-01-01"]}},
        {"report_code": "R99", "format": "EXCEL", "parameters": {}},
        {"report_code": "R7", "format": "CSV", "parameters": {}},
        {"report_code": "R7", "format": "EXCEL",
         "parameters": {"date_fromm": "2026-01-01"}},
    ]
    for body in cases:
        r = client.post("/api/v1/reports/exports", headers=h, json=body)
        assert r.status_code == 422, (body, r.status_code, r.text[:300])
    # Inspector cannot generate; unknown export 404; tampered sig 401/403/404.
    r = client.post("/api/v1/reports/exports",
                    headers=auth(tokens, "inspector01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {}})
    assert r.status_code == 403, r.text
    ok = client.post("/api/v1/reports/exports", headers=h,
                     json={"report_code": "R7", "format": "EXCEL",
                           "parameters": {}})
    assert ok.status_code == 201, ok.text
    eid = ok.json()["id"]
    # Another user cannot read/download it (owner-scoped).
    assert client.get(f"/api/v1/reports/exports/{eid}",
                      headers=auth(tokens, "qe01")).status_code == 404
    assert client.get(f"/api/v1/reports/exports/{eid}/download",
                      headers=auth(tokens, "qe01")).status_code == 404
    url = client.get(f"/api/v1/reports/exports/{eid}/download-url",
                     headers=h).json()["url"]
    assert client.get(url).status_code == 200
    assert client.get(url + "tamper").status_code in (401, 403, 404)
    assert client.get(
        f"/api/v1/reports/exports/{uuid.uuid4()}/download").status_code in (
            401, 404)


# ---------------- QI ----------------
def test_qi_bounds_and_config(client, tokens):
    h = auth(tokens, "qm01")
    assert client.get("/api/v1/intelligence/dashboard?days=7",
                      headers=h).status_code == 200
    assert client.get("/api/v1/intelligence/dashboard?days=0",
                      headers=h).status_code == 422
    assert client.get("/api/v1/intelligence/dashboard?days=9999",
                      headers=h).status_code == 422
    assert client.get("/api/v1/intelligence/dashboard",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/intelligence/alerts?status=BOGUS",
                      headers=h).status_code == 422
    assert client.get("/api/v1/intelligence/alerts?severity=BOGUS",
                      headers=h).status_code == 422
    assert client.get(
        f"/api/v1/intelligence/machine-health/{uuid.uuid4()}",
        headers=h).status_code == 404
    assert client.get(
        f"/api/v1/intelligence/machine-health/{uuid.uuid4()}/history",
        headers=h).status_code == 404
    assert client.get("/api/v1/intelligence/machine-health?period_type=HOURLY",
                      headers=h).status_code == 422
    # Alert config: non-monotonic thresholds rejected.
    cfg = client.get("/api/v1/intelligence/alert-config", headers=h).json()
    bad = {k: cfg[k] for k in ("min_repeat_count", "window_hours",
                               "severity_thresholds", "escalation_hours",
                               "surge_multiplier", "surge_min_count",
                               "area_detection_enabled", "responsible_role")}
    bad["severity_thresholds"] = {"LOW": 9, "MEDIUM": 3, "HIGH": 5,
                                  "CRITICAL": 7}
    assert client.put("/api/v1/intelligence/alert-config", headers=h,
                      json=bad).status_code == 422
    # Health config: weights not summing to 1 rejected.
    hcfg = client.get("/api/v1/intelligence/health-config", headers=h).json()
    bad_h = {"weights": {k: 0.9 for k in hcfg["weights"]},
             "bands": hcfg["bands"], "min_inspections": hcfg["min_inspections"]}
    assert client.put("/api/v1/intelligence/health-config", headers=h,
                      json=bad_h).status_code == 422
    # Shift: blank/whitespace name and zero-length rejected.
    shifts = client.get("/api/v1/intelligence/shifts", headers=h).json()
    assert shifts, "seeded shifts expected"
    area_id = shifts[0]["area_id"]
    for body in ({"area_id": area_id, "name": "   ",
                  "start_time": "06:00", "end_time": "14:00"},
                 {"area_id": area_id, "name": f"SLH-{_sfx()}",
                  "start_time": "06:00", "end_time": "06:00"},
                 {"area_id": area_id, "name": f"SLH-{_sfx()}",
                  "start_time": "25:00", "end_time": "14:00"},
                 {"area_id": area_id, "name": f"SLH-{_sfx()}",
                  "start_time": "06:00", "end_time": "14:00",
                  "timezone": "Not/AZone"}):
        r = client.post("/api/v1/intelligence/shifts", headers=h, json=body)
        assert r.status_code == 422, (body, r.status_code, r.text[:200])
    # Handover for far-future shift date must not 500.
    r = client.post("/api/v1/intelligence/handovers/generate", headers=h,
                    json={"shift_id": shifts[0]["id"],
                          "shift_date": "9999-12-31"})
    assert r.status_code in (200, 422), (r.status_code, r.text[:200])
    assert client.get("/api/v1/intelligence/handovers?status=BOGUS",
                      headers=h).status_code == 422


# ---------------- gauges ----------------
def test_gauges_edges(client, tokens):
    h = auth(tokens, "qm01")
    g = _gauge(client, tokens)
    assert g.status_code == 201, g.text
    g = g.json()
    # is_active null must be 422, never a DB 500.
    r = client.patch(f"/api/v1/gauges/{g['id']}", headers=h,
                     json={"is_active": None})
    assert r.status_code == 422, (r.status_code, r.text[:300])
    r = client.patch(f"/api/v1/gauges/{g['id']}", headers=h,
                     json={"name": "   "})
    assert r.status_code == 422, r.text
    # Future calibration date: a calibration not yet performed cannot
    # make the gauge VALID today.
    r = _gauge(client, tokens,
               last_calibration_date=(TODAY + timedelta(days=30)).isoformat(),
               calibration_due_date=(TODAY + timedelta(days=395)).isoformat())
    assert r.status_code == 422, (r.status_code, r.text[:300])
    r = client.post(f"/api/v1/gauges/{g['id']}/calibrations", headers=h,
                    json={"certificate_number": f"C-{_sfx()}",
                          "calibration_date":
                              (TODAY + timedelta(days=10)).isoformat(),
                          "due_date":
                              (TODAY + timedelta(days=375)).isoformat()})
    assert r.status_code == 422, (r.status_code, r.text[:300])
    # Lookup case/whitespace-insensitive; unknown 404; bounds.
    assert client.get(f"/api/v1/gauges/lookup?code= {g['code'].lower()} ",
                      headers=auth(tokens, "inspector01")).status_code == 200
    assert client.get("/api/v1/gauges/upcoming?within_days=-1",
                      headers=h).status_code == 422
    assert client.get("/api/v1/gauges/upcoming?within_days=99999",
                      headers=h).status_code == 422
    assert client.get("/api/v1/gauges?status=BOGUS",
                      headers=h).status_code == 422
    # Reminders idempotent.
    exp = _gauge(client, tokens,
                 last_calibration_date=(TODAY - timedelta(days=400)).isoformat(),
                 calibration_due_date=(TODAY - timedelta(days=1)).isoformat())
    assert exp.status_code == 201, exp.text
    r1 = client.post("/api/v1/gauges/reminders/run", headers=h,
                     json={"within_days": 30})
    assert r1.status_code == 200, r1.text
    r2 = client.post("/api/v1/gauges/reminders/run", headers=h,
                     json={"within_days": 30})
    assert r2.json()["notifications_created"] == 0, r2.text


# ---------------- golden ----------------
def _golden(client, tokens, part, view="Front"):
    return client.post(
        f"/api/v1/parts/{part['id']}/golden-samples",
        headers=auth(tokens, "qm01"),
        files={"file": ("g.png", io.BytesIO(PNG_1PX), "image/png")},
        data={"part_revision_id": part["revisions"][0]["id"],
              "view_label": view})


def test_golden_edges(client, tokens):
    part = _part(client, tokens)
    r = _golden(client, tokens, part)
    assert r.status_code == 201, r.text
    sample = r.json()
    # Inspector cannot see draft; QE/QM can; inspector cannot create.
    assert client.get(f"/api/v1/golden-samples/{sample['id']}",
                      headers=auth(tokens, "inspector01")).status_code == 404
    assert client.get(f"/api/v1/golden-samples/{sample['id']}/content",
                      headers=auth(tokens, "inspector01")).status_code == 404
    # Uploader (qm01) cannot approve own sample (four-eyes).
    r = client.post(f"/api/v1/golden-samples/{sample['id']}/approve",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 403, r.text
    # Effective list for a revision of another part: empty, not leak/500.
    other = _part(client, tokens)
    r = client.get(
        f"/api/v1/parts/{part['id']}/golden-samples/effective"
        f"?part_revision_id={other['revisions'][0]['id']}",
        headers=auth(tokens, "inspector01"))
    assert r.status_code == 200 and r.json()["total"] == 0, r.text
    assert client.get(f"/api/v1/parts/{part['id']}/golden-samples?status=draft",
                      headers=auth(tokens, "qm01")).status_code == 422
    # Blank view label rejected.
    r = _golden(client, tokens, part, view="   ")
    assert r.status_code == 422, r.text
    # Tampered storage bytes fail closed (sha256 integrity), never
    # served as the approved master reference.
    import os
    from app.config import get_settings
    from app.database import SessionLocal
    from app.golden_sample_models import GoldenSample
    db = SessionLocal()
    try:
        row = db.query(GoldenSample).filter_by(
            id=uuid.UUID(sample["id"])).first()
        path = os.path.join(get_settings().storage_dir, row.object_key)
    finally:
        db.close()
    with open(path, "rb") as fh:
        original = fh.read()
    try:
        with open(path, "wb") as fh:
            fh.write(b"tampered-bytes")
        r = client.get(f"/api/v1/golden-samples/{sample['id']}/content",
                       headers=auth(tokens, "qm01"))
        assert r.status_code == 500, (r.status_code, r.text[:200])
    finally:
        with open(path, "wb") as fh:
            fh.write(original)


# ---------------- templates / grades / settings ----------------
def test_templates_grades_settings_edges(client, tokens):
    h = auth(tokens, "qm01")
    part = _part(client, tokens)
    r = client.post("/api/v1/inspection-templates", headers=h, json={
        "code": f"SLH-T-{_sfx()}", "name": "Slice H template",
        "part_id": part["id"]})
    assert r.status_code == 201, r.text
    tpl = r.json()
    # Duplicate code case-insensitive.
    r = client.post("/api/v1/inspection-templates", headers=h, json={
        "code": tpl["code"].lower(), "name": "Dup"})
    assert r.status_code == 422, r.text
    # Unknown part/area rejected.
    assert client.post("/api/v1/inspection-templates", headers=h, json={
        "code": f"SLH-T-{_sfx()}", "name": "X",
        "part_id": str(uuid.uuid4())}).status_code == 422
    v = client.post(f"/api/v1/inspection-templates/{tpl['id']}/versions",
                    headers=h)
    assert v.status_code == 201, v.text
    version = v.json()
    # Publish with no checkpoints -> 422 (20 required).
    assert client.post(f"/api/v1/template-versions/{version['id']}/publish",
                       headers=h).status_code == 422
    # Unknown rule_set key rejected.
    assert client.patch(f"/api/v1/template-versions/{version['id']}",
                        headers=h,
                        json={"rule_set": {"ng_polciy": "x"}}).status_code == 422
    # Grades: blank label / null label rejected; photo lifecycle.
    grades = client.get("/api/v1/surface-grades", headers=h).json()
    assert grades
    grade = grades[0]
    assert client.patch(f"/api/v1/surface-grades/{grade['id']}", headers=h,
                        json={"label": "  "}).status_code == 422
    assert client.patch(f"/api/v1/surface-grades/{grade['id']}", headers=h,
                        json={"label": None}).status_code == 422
    assert client.patch(f"/api/v1/surface-grades/{grade['id']}",
                        headers=auth(tokens, "inspector01"),
                        json={"label": "Hacked"}).status_code == 403
    up = client.post(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos",
        headers=h,
        files={"file": ("ref.png", io.BytesIO(PNG_1PX), "image/png")})
    assert up.status_code == 201, up.text
    photos = up.json()["reference_photos"]
    assert photos, up.text
    pid = photos[-1]["id"] if isinstance(photos[-1], dict) else photos[-1]
    assert client.get(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{pid}",
        headers=auth(tokens, "inspector01")).status_code == 200
    # Tampered reference bytes fail closed (sha256 integrity).
    import os
    from app import models as _models
    from app.config import get_settings
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = db.query(_models.ReferencePhoto).filter_by(
            id=uuid.UUID(pid)).first()
        path = os.path.join(get_settings().storage_dir, row.object_key)
    finally:
        db.close()
    with open(path, "rb") as fh:
        original = fh.read()
    try:
        with open(path, "wb") as fh:
            fh.write(b"tampered-bytes")
        assert client.get(
            f"/api/v1/surface-grades/{grade['id']}/reference-photos/{pid}",
            headers=h).status_code == 500
    finally:
        with open(path, "wb") as fh:
            fh.write(original)
    assert client.delete(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{pid}",
        headers=h).status_code == 200
    # Second delete of an already-deactivated photo: 404, not silent 200.
    assert client.delete(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{pid}",
        headers=h).status_code == 404
    # Settings: unknown key 404, type mismatch 422, four-eyes guard,
    # barcode pattern validation, bounds.
    admin = auth(tokens, "admin")
    assert client.get("/api/v1/settings", headers=admin).status_code == 200
    assert client.patch("/api/v1/settings/no.such.key", headers=admin,
                        json={"value": 1}).status_code == 404
    assert client.patch("/api/v1/settings/retention.years", headers=admin,
                        json={"value": "seven"}).status_code == 422
    assert client.patch("/api/v1/settings/retention.years", headers=admin,
                        json={"value": 0}).status_code == 422
    assert client.patch("/api/v1/settings/review.four_eyes", headers=admin,
                        json={"value": False}).status_code == 403
    assert client.patch("/api/v1/settings/barcode.patterns", headers=admin,
                        json={"value": {"INTERNAL": "[unclosed"}}).status_code == 422
    assert client.patch("/api/v1/settings/barcode.patterns", headers=admin,
                        json={"value": {"TYPO": "^x$"}}).status_code == 422
    assert client.patch("/api/v1/settings/barcode.patterns", headers=admin,
                        json={"value": {"INTERNAL": "^" + "a" * 300 + "$"}}
                        ).status_code == 422
    assert client.patch("/api/v1/settings/barcode.duplicate_policy",
                        headers=admin,
                        json={"value": "IGNORE"}).status_code == 422
    assert client.patch("/api/v1/settings/company.name",
                        headers=auth(tokens, "inspector01"),
                        json={"value": "Hacked"}).status_code == 403


# ---------------- bulk / QR ----------------
def test_bulk_and_qr_edges(client, tokens):
    admin = auth(tokens, "admin")
    assert client.get("/api/v1/imports/templates/machines",
                      headers=admin).status_code == 200
    assert client.get("/api/v1/imports/templates/widgets",
                      headers=admin).status_code == 404
    assert client.get("/api/v1/imports/templates/machines",
                      headers=auth(tokens, "inspector01")).status_code == 403
    # Garbage upload preview -> 422, not 500.
    r = client.post("/api/v1/imports/machines/preview", headers=admin,
                    files={"file": ("x.xlsx", io.BytesIO(b"not a zip"),
                                    "application/vnd.openxmlformats-"
                                    "officedocument.spreadsheetml.sheet")},
                    data={"mode": "create_only"})
    assert r.status_code == 422, (r.status_code, r.text[:300])
    r = client.post("/api/v1/imports/machines/preview", headers=admin,
                    files={"file": ("x.xlsx", io.BytesIO(b"not a zip"),
                                    "application/octet-stream")},
                    data={"mode": "bogus_mode"})
    assert r.status_code == 422, r.text
    # Commit unknown job 404; entity mismatch covered elsewhere.
    assert client.post("/api/v1/imports/machines/commit", headers=admin,
                       json={"job_id": str(uuid.uuid4())}).status_code == 404
    # QR: list RBAC, empty selection, unknown id, huge selection cap.
    assert client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, "inspector01")).status_code == 403
    machines = client.get("/api/v1/qr-labels/machines",
                          headers=admin).json()["data"]
    assert machines
    assert client.post("/api/v1/qr-labels/pdf", headers=admin,
                       json={"machine_ids": []}).status_code == 422
    assert client.post("/api/v1/qr-labels/pdf", headers=admin,
                       json={"machine_ids": [str(uuid.uuid4())]}
                       ).status_code == 422
    huge = [str(uuid.uuid4()) for _ in range(2000)]
    r = client.post("/api/v1/qr-labels/pdf", headers=admin,
                    json={"machine_ids": huge})
    assert r.status_code == 422, (r.status_code, r.text[:200])
    # Single label + validate + revoke flow.
    mid = machines[0]["id"]
    r = client.get(f"/api/v1/qr-labels/machines/{mid}/label.pdf",
                   headers=admin)
    assert r.status_code == 200 and r.content[:4] == b"%PDF", r.text[:200]
    listing = client.get("/api/v1/qr-labels/machines",
                         headers=admin).json()["data"]
    payload = next(m["qr_payload"] for m in listing if m["id"] == mid)
    assert payload
    ok = client.post("/api/v1/machines/qr/validate",
                     headers=auth(tokens, "inspector01"),
                     json={"qr_payload": payload})
    assert ok.status_code == 200, ok.text
    tampered = payload[:-1] + ("0" if payload[-1] != "0" else "1")
    bad = client.post("/api/v1/machines/qr/validate",
                      headers=auth(tokens, "inspector01"),
                      json={"qr_payload": tampered})
    assert bad.status_code in (404, 422), bad.text
    assert client.get("/api/v1/qr-labels/history",
                      headers=admin).status_code == 200


# ---------------- notifications / audit ----------------
def test_notifications_and_audit_edges(client, tokens):
    insp = auth(tokens, "inspector01")
    assert client.get("/api/v1/notifications?scope=everyone",
                      headers=insp).status_code == 422
    assert client.get("/api/v1/notifications?scope=all",
                      headers=insp).status_code == 403
    assert client.get("/api/v1/notifications?cursor=!!!bad!!!",
                      headers=insp).status_code == 422
    assert client.post(f"/api/v1/notifications/{uuid.uuid4()}/read",
                       headers=insp).status_code == 404
    assert client.post("/api/v1/notifications/read-all",
                       headers=insp).status_code == 200
    assert client.get("/api/v1/notifications/unread-count",
                      headers=insp).json()["unread_count"] == 0
    # Push token: whitespace device/token rejected.
    for body in ({"device_id": "   ", "push_token": "valid-token-123"},
                 {"device_id": "dev-1", "push_token": "            "}):
        r = client.post("/api/v1/devices/push-token", headers=insp, json=body)
        assert r.status_code == 422, (body, r.status_code, r.text[:200])
    # Audit: RBAC, search wildcard literal, inverted range, verify-chain.
    assert client.get("/api/v1/audit-logs",
                      headers=insp).status_code == 403
    h = auth(tokens, "qm01")
    r = client.get("/api/v1/audit-logs?search=%25", headers=h)
    assert r.status_code == 200, r.text
    # '%' must match literally, not return everything.
    assert r.json()["data"] == [], r.text[:300]
    r = client.get("/api/v1/audit-logs?date_from=2027-01-02T00:00:00Z"
                   "&date_to=2027-01-01T00:00:00Z", headers=h)
    assert r.status_code == 422, (r.status_code, r.text[:300])
    r = client.get("/api/v1/audit-logs/verify-chain", headers=h)
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    assert client.get("/api/v1/audit-logs?cursor=!!!bad!!!",
                      headers=h).status_code == 422
