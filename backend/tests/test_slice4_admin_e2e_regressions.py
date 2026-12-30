"""Slice 4 Admin E2E regressions (UAT sandbox probe, isolated DB):
bulk optional columns, QR inactive listing, employee_id case-dup,
settings sanity bounds, admin never quality-approves."""
import io
import uuid

from openpyxl import Workbook

from tests.conftest import auth


def _xlsx(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _preview(client, tokens, entity, content):
    return client.post(
        f"/api/v1/imports/{entity}/preview", headers=auth(tokens, "admin"),
        files={"file": ("import.xlsx", io.BytesIO(content),
                        "application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet")},
        data={"mode": "create_only"})


def test_bulk_required_columns_only_and_reordered(client, tokens):
    s = uuid.uuid4().hex[:6].upper()
    code = f"S4-{s}-MC"
    # Optional columns omitted entirely + required columns reordered.
    content = _xlsx(
        ["machine_name", "production_area", "machine_code"],
        [["Slice4 Machine", "MOULDING", code]])
    r = _preview(client, tokens, "machines", content)
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["valid"] == 1, r.json()
    r = client.post("/api/v1/imports/machines/commit",
                    headers=auth(tokens, "admin"),
                    json={"job_id": r.json()["id"]})
    assert r.status_code == 200, r.text
    listing = client.get("/api/v1/machines", headers=auth(tokens, "admin"),
                         params={"q": code}).json()
    assert listing["total"] == 1
    # Keep seeded area counts pristine for other modules.
    client.patch(f"/api/v1/machines/{listing['data'][0]['id']}",
                 headers=auth(tokens, "admin"), json={"is_active": False})


def test_bulk_missing_required_column_still_422(client, tokens):
    content = _xlsx(["machine_name", "production_area"],
                    [["No Code", "MOULDING"]])
    r = _preview(client, tokens, "machines", content)
    assert r.status_code == 422, r.text
    assert "machine_code" in r.text
    assert "machine_type" not in r.text  # optional, not "required"


def test_qr_list_includes_inactive_not_deleted(client, tokens):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "admin")).json()
    code = f"S4-{uuid.uuid4().hex[:6].upper()}-QR"
    m = client.post("/api/v1/machines", headers=auth(tokens, "admin"),
                    json={"area_id": areas[0]["id"], "code": code,
                          "name": "Slice4 QR"}).json()
    client.patch(f"/api/v1/machines/{m['id']}",
                 headers=auth(tokens, "admin"), json={"is_active": False})
    rows = client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, "admin")).json()["data"]
    row = next(r for r in rows if r["id"] == m["id"])
    assert row["is_active"] is False
    client.delete(f"/api/v1/machines/{m['id']}",
                  headers=auth(tokens, "admin"))
    rows = client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, "admin")).json()["data"]
    assert m["id"] not in {r["id"] for r in rows}


def test_employee_id_case_insensitive_duplicate(client, tokens):
    s = uuid.uuid4().hex[:6].upper()
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": f"s4emp{s.lower()}", "full_name": "S4 Emp",
        "password": "TempPass@1234", "employee_id": f"E-{s}",
        "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": f"s4emp{s.lower()}b", "full_name": "S4 Emp B",
        "password": "TempPass@1234", "employee_id": f"e-{s.lower()}",
        "roles": ["INSPECTOR"]})
    assert r.status_code == 422, r.text


def test_settings_sanity_bounds(client, tokens):
    for key, bad in [("retention.years", 999999),
                     ("photos.max_bytes", 1),
                     ("photos.max_bytes", 10 ** 15),
                     ("sync.reference_stale_hours", 999999),
                     ("reports.retention_days", 999999),
                     ("gauges.reminder_window_days", 999999),
                     ("company.name", "x" * 5000)]:
        r = client.patch(f"/api/v1/settings/{key}",
                         headers=auth(tokens, "admin"), json={"value": bad})
        assert r.status_code == 422, (key, bad, r.text)
    # In-range values still save (restore defaults afterwards).
    for key, good, restore in [("retention.years", 7, 7),
                               ("gauges.reminder_window_days", 30, None),
                               ("company.name", "Slice4 Co", "")]:
        r = client.patch(f"/api/v1/settings/{key}",
                         headers=auth(tokens, "admin"), json={"value": good})
        assert r.status_code == 200, (key, r.text)
        client.patch(f"/api/v1/settings/{key}",
                     headers=auth(tokens, "admin"), json={"value": restore})


def test_admin_never_quality_approves(client, tokens):
    fake = str(uuid.uuid4())
    for method, path, body in [
            ("POST", f"/api/v1/inspections/{fake}/reviews",
             {"action": "APPROVE"}),
            ("POST", f"/api/v1/inspections/{fake}/reviews",
             {"action": "REJECT"}),
            ("POST", f"/api/v1/inspections/{fake}/close",
             {"action": "CLOSE"}),
            ("POST", "/api/v1/inspections", {}),
            ("POST", f"/api/v1/inspections/{fake}/submit", {}),
            ("POST", f"/api/v1/template-versions/{fake}/publish", {})]:
        r = client.request(method, path, headers=auth(tokens, "admin"),
                           json=body)
        assert r.status_code == 403, (method, path, r.status_code, r.text)
    # ...but the read-only queue view stays available.
    assert client.get("/api/v1/reviews/queue",
                      headers=auth(tokens, "admin")).status_code == 200
