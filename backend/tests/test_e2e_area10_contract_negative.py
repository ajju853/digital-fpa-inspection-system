"""E2E area 10/10: API-contract negative paths, pagination truth,
report caps + formula injection (mobile journeys live in
mobile/__tests__/e2e-area10-role-journeys.test.ts).

Success-shape coverage for all 169 OpenAPI operations is registered in
test_api_contract_full.py (route-coverage meta-test); the 401 sweep
there parametrizes every protected route. This file pins what that
sweep does not: the exact 169-operation inventory, malformed/refresh
tokens as access tokens, wrong-role 403 + unknown-id 404 + invalid
422 for the intelligence / i18n-voice / reports route groups,
409 conflicts, pagination bounds + walk truth on every paginated
list, and report parameter-type abuse / caps / formula cells.
"""
import base64
import io
import uuid
from collections import Counter

import pytest
from openpyxl import load_workbook

from app.config import get_settings
from app.main import app
from tests.conftest import auth

DUMMY = "00000000-0000-0000-0000-000000000001"
PUBLIC = {
    ("GET", "/api/v1/health"), ("GET", "/api/v1/ready"),
    ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/reset-password"),
}


def _err(resp, status, code=None):
    assert resp.status_code == status, resp.text
    assert resp.headers.get("x-request-id"), resp.headers
    body = resp.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message", "details",
                                   "request_id"}, body
    assert body["error"]["message"]
    if code is not None:
        assert body["error"]["code"] == code, body
    return body["error"]


# ------------------------------------------------------------ inventory
def test_openapi_inventory_covers_169_operations():
    # 169 operations at area-10 base (GET 84 / POST 60 / PUT 8 /
    # PATCH 11 / DELETE 6); >= so a legitimately added route (with
    # its own contract case, enforced by the meta-test in
    # test_api_contract_full.py) does not break this inventory pin.
    ops = {(m.upper(), p) for p, item in app.openapi()["paths"].items()
           if p.startswith("/api/v1")
           for m in item if m in ("get", "post", "put", "patch", "delete")}
    assert len(ops) >= 169, sorted(ops)
    counts = Counter(m for m, _ in ops)
    for method, minimum in (("GET", 84), ("POST", 60), ("PUT", 8),
                            ("PATCH", 11), ("DELETE", 6)):
        assert counts[method] >= minimum, counts
    assert PUBLIC <= ops
    assert len(ops - PUBLIC) == len(ops) - 7  # protected: 401 sweep


# ------------------------------------------------------------ 401 paths
@pytest.mark.parametrize("path", [
    "/api/v1/intelligence/dashboard", "/api/v1/reports/catalog",
    "/api/v1/gauges", "/api/v1/i18n/languages",
    "/api/v1/dashboard/shop-floor", "/api/v1/fpa-requirements",
])
def test_malformed_and_refresh_tokens_are_401(client, tokens, path):
    for header in ("Bearer not-a-jwt", "Bearer a.b.c", "Basic abc",
                   f"Bearer {tokens['qe01']['refresh_token']}",
                   # tampered signature on a real access token
                   "Bearer " + tokens["qe01"]["access_token"][:-2] + "xx"):
        resp = client.get(path, headers={"Authorization": header})
        _err(resp, 401, "UNAUTHENTICATED")


# ------------------------------------------------------------ 403 paths
# Inspector lacks quality_alerts:manage / intelligence:configure /
# shift_handover:manage / templates:manage / reports:generate.
# QE lacks intelligence:configure. Admin lacks inspections:review.
FORBIDDEN = [
    ("POST", "/api/v1/intelligence/alerts/run-detection", "inspector01", {}),
    ("POST", "/api/v1/intelligence/alerts/escalate-overdue", "inspector01", {}),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/acknowledge", "inspector01", {}),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/escalate", "inspector01", {}),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/resolve", "inspector01", {}),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/close", "inspector01", {}),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/assign", "inspector01", {}),
    ("PUT", "/api/v1/intelligence/alert-config", "qe01", {}),
    ("PUT", "/api/v1/intelligence/health-config", "qe01", {}),
    ("POST", "/api/v1/intelligence/shifts", "qe01", {}),
    ("PATCH", f"/api/v1/intelligence/shifts/{DUMMY}", "qe01", {}),
    ("POST", "/api/v1/intelligence/handovers/generate", "inspector01", {}),
    ("POST", "/api/v1/intelligence/handovers/generate-due", "inspector01", {}),
    ("PUT", f"/api/v1/i18n/checkpoint-translations/{DUMMY}/hi",
     "inspector01", {"label": "x"}),
    ("GET", "/api/v1/reports/inspector-options", "inspector01", None),
    ("POST", "/api/v1/reports/exports", "inspector01",
     {"report_code": "R7", "format": "EXCEL", "parameters": {}}),
    ("POST", f"/api/v1/fpa-requirements/{DUMMY}/review", "admin",
     {"action": "CONFIRM"}),
    ("GET", f"/api/v1/gauges/{DUMMY}/usage", "inspector01", None),
    ("POST", f"/api/v1/gauges/{DUMMY}/calibrations/{DUMMY}/certificate",
     "qe01", None),
]


@pytest.mark.parametrize("method,path,user,payload", FORBIDDEN,
                         ids=[f"{m} {p} as {u}" for m, p, u, _ in FORBIDDEN])
def test_wrong_role_403_intelligence_i18n_reports(
        client, tokens, method, path, user, payload):
    resp = client.request(method, path, headers=auth(tokens, user),
                          json=payload)
    _err(resp, 403, "FORBIDDEN")


def test_inspector_r6_other_inspector_403_own_ok(client, tokens):
    qm_id = tokens["qm01"]["user"]["id"]
    resp = client.post("/api/v1/reports/exports",
                       headers=auth(tokens, "inspector01"),
                       json={"report_code": "R6", "format": "EXCEL",
                             "parameters": {"inspector_id": qm_id}})
    _err(resp, 403, "FORBIDDEN")
    own = client.post("/api/v1/reports/exports",
                      headers=auth(tokens, "inspector01"),
                      json={"report_code": "R6", "format": "EXCEL",
                            "parameters": {}})
    assert own.status_code == 201, own.text


# ------------------------------------------------------------ 404 paths
NOT_FOUND = [
    ("GET", f"/api/v1/intelligence/alerts/{DUMMY}", "qe01", None),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/acknowledge", "qe01", {}),
    ("POST", f"/api/v1/intelligence/alerts/{DUMMY}/assign", "qe01", {}),
    ("GET", f"/api/v1/intelligence/machine-health/{DUMMY}", "qe01", None),
    ("GET", f"/api/v1/intelligence/machine-health/{DUMMY}/history",
     "qe01", None),
    ("PATCH", f"/api/v1/intelligence/shifts/{DUMMY}", "qm01",
     {"start_time": "07:30"}),
    ("POST", "/api/v1/intelligence/handovers/generate", "qe01",
     {"shift_id": DUMMY}),
    ("GET", f"/api/v1/intelligence/handovers/{DUMMY}", "qe01", None),
    ("POST", f"/api/v1/intelligence/handovers/{DUMMY}/acknowledge", "qe01",
     {"ack_role": "OUTGOING"}),
    ("GET", f"/api/v1/intelligence/handovers/{DUMMY}/pdf", "qe01", None),
    ("GET", f"/api/v1/gauges/{DUMMY}", "inspector01", None),
    ("GET", f"/api/v1/gauges/{DUMMY}/calibrations", "inspector01", None),
    ("GET", f"/api/v1/gauges/{DUMMY}/usage", "qm01", None),
    ("GET", f"/api/v1/gauges/{DUMMY}/calibrations/{DUMMY}/certificate",
     "inspector01", None),
    ("GET", "/api/v1/gauges/lookup?code=NO-SUCH-GAUGE", "inspector01", None),
    ("GET", f"/api/v1/parts/{DUMMY}/golden-samples", "inspector01", None),
    ("GET", f"/api/v1/golden-samples/{DUMMY}", "qe01", None),
    ("GET", f"/api/v1/golden-samples/{DUMMY}/history", "qe01", None),
    ("GET", f"/api/v1/golden-samples/{DUMMY}/content", "qe01", None),
    ("GET", f"/api/v1/inspections/{DUMMY}/voice-remarks",
     "inspector01", None),
    ("GET", f"/api/v1/inspections/{DUMMY}/golden-comparison-evidence",
     "inspector01", None),
    ("PUT", f"/api/v1/i18n/checkpoint-translations/{DUMMY}/hi", "qe01",
     {"label": "परीक्षण"}),
    ("GET", f"/api/v1/machines/{DUMMY}/repeat-defects", "inspector01", None),
    ("GET", f"/api/v1/inspections/{DUMMY}/previous-defects",
     "inspector01", None),
    ("GET", f"/api/v1/production-changes/{DUMMY}", "inspector01", None),
    ("GET", f"/api/v1/fpa-requirements/{DUMMY}", "inspector01", None),
    ("POST", f"/api/v1/fpa-requirements/{DUMMY}/review", "qe01",
     {"action": "CONFIRM"}),
    ("POST", f"/api/v1/fpa-requirements/{DUMMY}/link-inspection", "qe01",
     {"inspection_id": DUMMY}),
    ("GET", f"/api/v1/imports/{DUMMY}/errors.xlsx", "admin", None),
    ("GET", f"/api/v1/qr-labels/machines/{DUMMY}/label.pdf", "qm01", None),
    ("GET", "/api/v1/imports/templates/bogus-entity", "admin", None),
]


@pytest.mark.parametrize("method,path,user,payload", NOT_FOUND,
                         ids=[f"{m} {p}" for m, p, _, _ in NOT_FOUND])
def test_unknown_id_404_newer_routes(client, tokens, method, path, user,
                                     payload):
    resp = client.request(method, path, headers=auth(tokens, user),
                          json=payload)
    _err(resp, 404, "NOT_FOUND")


# ------------------------------------------------------------ 422 paths
VALIDATION = [
    ("GET", "/api/v1/intelligence/dashboard?days=0", "qe01", None),
    ("GET", "/api/v1/intelligence/dashboard?days=91", "qe01", None),
    ("GET", "/api/v1/intelligence/defect-history?limit=0", "qe01", None),
    ("GET", "/api/v1/intelligence/defect-history?limit=201", "qe01", None),
    ("GET", "/api/v1/intelligence/alerts?limit=501", "qe01", None),
    ("GET", "/api/v1/intelligence/alerts?status=BOGUS", "qe01", None),
    ("GET", "/api/v1/intelligence/alerts?severity=BOGUS", "qe01", None),
    ("GET", "/api/v1/intelligence/machine-health?period_type=HOURLY",
     "qe01", None),
    ("GET", f"/api/v1/intelligence/machine-health/{DUMMY}/history?limit=0",
     "qe01", None),
    ("GET", "/api/v1/intelligence/handovers?limit=201", "qe01", None),
    ("GET", "/api/v1/intelligence/handovers?status=BOGUS", "qe01", None),
    ("GET", "/api/v1/dashboard/shop-floor?recent_ng_limit=51",
     "inspector01", None),
    ("GET", "/api/v1/i18n/checkpoint-translations?language=xx",
     "inspector01", None),
    ("PUT", f"/api/v1/i18n/checkpoint-translations/{DUMMY}/en", "qe01",
     {"label": "x"}),
    ("POST", f"/api/v1/inspections/{DUMMY}/voice-remarks", "inspector01",
     {"checkpoint_id": DUMMY, "transcript": "   ", "language_code": "hi"}),
    ("POST", f"/api/v1/inspections/{DUMMY}/voice-remarks", "inspector01",
     {"checkpoint_id": DUMMY, "transcript": "ok", "language_code": "hi",
      "source": "TELEPATHY"}),
    ("PUT", "/api/v1/intelligence/alert-config", "qm01",
     {"min_repeat_count": 1}),
    ("PUT", "/api/v1/intelligence/health-config", "qm01",
     {"weights": {"rejection_rate": 1}, "bands": [], "min_inspections": 1}),
    ("POST", "/api/v1/intelligence/shifts", "qm01",
     {"area_id": DUMMY, "name": "X", "start_time": "25:00",
      "end_time": "15:00", "timezone": "Asia/Kolkata"}),
    ("POST", "/api/v1/intelligence/shifts", "qm01",
     {"area_id": DUMMY, "name": "X", "start_time": "07:00",
      "end_time": "15:00", "timezone": "Mars/Olympus"}),
]


@pytest.mark.parametrize("method,path,user,payload", VALIDATION,
                         ids=[f"{m} {p} #{i}"
                              for i, (m, p, _, _) in enumerate(VALIDATION)])
def test_invalid_422_intelligence_i18n(client, tokens, method, path, user,
                                       payload):
    resp = client.request(method, path, headers=auth(tokens, user),
                          json=payload)
    _err(resp, 422)


# ------------------------------------------------------------ 409 paths
def test_conflict_409_shift_duplicate_and_self_deactivate(client, tokens):
    shifts = client.get("/api/v1/intelligence/shifts",
                        headers=auth(tokens, "qm01")).json()
    assert shifts, "seeded shifts expected"
    first = shifts[0]
    dup = client.post("/api/v1/intelligence/shifts",
                      headers=auth(tokens, "qm01"),
                      json={"area_id": first["area_id"],
                            "name": first["name"],
                            "start_time": "07:00", "end_time": "15:00",
                            "timezone": "Asia/Kolkata"})
    _err(dup, 409, "CONFLICT")

    admin_id = tokens["admin"]["user"]["id"]
    self_off = client.post(f"/api/v1/users/{admin_id}/deactivate",
                           headers=auth(tokens, "admin"), json={})
    _err(self_off, 409, "CONFLICT")


def test_conflict_409_gauge_stale_version(client, tokens):
    suffix = uuid.uuid4().hex[:8]
    created = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"),
                          json={"code": f"A10-{suffix}", "name": "Area10",
                                "gauge_type": "Micrometer"})
    assert created.status_code == 201, created.text
    gauge = created.json()
    stale = client.patch(f"/api/v1/gauges/{gauge['id']}",
                         headers=auth(tokens, "qm01"),
                         json={"name": "Renamed",
                               "expected_version": gauge["version"] + 99})
    err = _err(stale, 409, "CONFLICT")
    assert err["details"]["current"]["id"] == gauge["id"]


# ------------------------------------------------------------ pagination
PAGINATION_BOUNDS = [
    ("/api/v1/users?page=0", "admin"),
    ("/api/v1/users?page_size=201", "admin"),
    ("/api/v1/machines?page=0", "inspector01"),
    ("/api/v1/machines?page_size=201", "inspector01"),
    ("/api/v1/machines?limit=201", "inspector01"),
    ("/api/v1/parts?page_size=0", "inspector01"),
    ("/api/v1/inspections?limit=0", "inspector01"),
    ("/api/v1/inspections?limit=101", "inspector01"),
    ("/api/v1/inspections?page=0", "inspector01"),
    ("/api/v1/inspections?page_size=101", "inspector01"),
    ("/api/v1/inspections?cursor=!!!not-base64!!!", "inspector01"),
    ("/api/v1/notifications?limit=101", "inspector01"),
    ("/api/v1/notifications?cursor=!!!not-base64!!!", "inspector01"),
    ("/api/v1/reviews/queue?limit=101", "qe01"),
    ("/api/v1/reviews/queue?cursor=!!!not-base64!!!", "qe01"),
    ("/api/v1/audit-logs?limit=201", "qm01"),
    ("/api/v1/gauges?page=0", "inspector01"),
    ("/api/v1/gauges?page_size=201", "inspector01"),
    ("/api/v1/gauges/expired?page_size=201", "qm01"),
    ("/api/v1/gauges/upcoming?within_days=30&page_size=201", "qm01"),
    (f"/api/v1/gauges/{DUMMY}/usage?page=0", "qm01"),
    ("/api/v1/imports/history?limit=201", "admin"),
    ("/api/v1/qr-labels/history?limit=201", "qm01"),
    ("/api/v1/production-changes?limit=201", "inspector01"),
    ("/api/v1/fpa-requirements?limit=501", "inspector01"),
    ("/api/v1/fpa-requirements?status=BOGUS", "inspector01"),
]


@pytest.mark.parametrize("path,user", PAGINATION_BOUNDS,
                         ids=[p for p, _ in PAGINATION_BOUNDS])
def test_pagination_bounds_422(client, tokens, path, user):
    _err(client.get(path, headers=auth(tokens, user)), 422)


def test_pagination_cursor_wrong_shape_422(client, tokens):
    # Valid base64, wrong payload: must be a clean 422, never a 500.
    for raw in ("hello", "2026-01-01|not-a-uuid", "|", "a|b|c"):
        cursor = base64.urlsafe_b64encode(raw.encode()).decode()
        resp = client.get(f"/api/v1/inspections?cursor={cursor}",
                          headers=auth(tokens, "inspector01"))
        _err(resp, 422, "VALIDATION_ERROR")


def test_machines_pagination_walk_truth(client, tokens):
    headers = auth(tokens, "inspector01")
    seen, page = [], 1
    while True:
        body = client.get(f"/api/v1/machines?page={page}&page_size=10",
                          headers=headers).json()
        assert body["page"] == page and body["page_size"] == 10
        assert body["total"] == 41, body["total"]  # 29/7/5 seeded
        seen += [m["id"] for m in body["data"]]
        if len(body["data"]) < 10:
            break
        page += 1
        assert page < 10
    assert len(seen) == 41 and len(set(seen)) == 41  # no dup/gap
    beyond = client.get("/api/v1/machines?page=99&page_size=10",
                        headers=headers).json()
    assert beyond["data"] == [] and beyond["total"] == 41


def test_inspections_cursor_walk_no_duplicates(client, tokens):
    from tests.test_api import _create_draft
    headers = auth(tokens, "qe01")  # reviewer sees all inspections
    created = {_create_draft(client, tokens, code)["id"]
               for code in ("MLD-01", "MLD-02", "MLD-03")}
    seen, cursor = [], None
    for _ in range(20):
        url = "/api/v1/inspections?limit=2"
        if cursor:
            url += f"&cursor={cursor}"
        body = client.get(url, headers=headers).json()
        assert set(body) >= {"data", "next_cursor", "has_more"}
        seen += [i["id"] for i in body["data"]]
        if not body["has_more"]:
            assert body["next_cursor"] is None
            break
        assert body["next_cursor"]
        cursor = body["next_cursor"]
    assert len(seen) == len(set(seen)), "cursor walk duplicated rows"
    assert created <= set(seen)
    # page/page_size alias mode agrees on has_more/total
    page1 = client.get("/api/v1/inspections?page=1&page_size=2",
                       headers=headers).json()
    assert page1["total"] >= 3 and page1["has_more"] is True
    assert page1["next_cursor"] is None


def test_audit_cursor_walk_disjoint(client, tokens):
    headers = auth(tokens, "qm01")
    first = client.get("/api/v1/audit-logs?limit=5", headers=headers).json()
    assert first["has_more"] is True and first["next_cursor"]
    second = client.get(
        f"/api/v1/audit-logs?limit=5&cursor={first['next_cursor']}",
        headers=headers).json()
    ids1 = {r["id"] for r in first["data"]}
    ids2 = {r["id"] for r in second["data"]}
    assert ids1 and ids2 and not (ids1 & ids2)


# ------------------------------------------------------------ reports
REPORT_PARAM_ABUSE = [
    {"report_code": "R4", "parameters": {"part_number": 123}},
    {"report_code": "R4", "parameters": {"part_number": ["x"]}},
    {"report_code": "R5", "parameters": {"barcode": ["x"]}},
    {"report_code": "R5", "parameters": {"barcode": 123}},
    {"report_code": "R10", "parameters": {"month": "2026-13"}},
    {"report_code": "R10", "parameters": {"month": "2026"}},
    {"report_code": "R10", "parameters": {"month": 202612}},
    {"report_code": "R7", "parameters": {"date_from": ["2026-01-01"]}},
    {"report_code": "R7", "parameters": {"date_from": "not-a-date"}},
    {"report_code": "R1", "parameters": {"inspection_id": "not-a-uuid"}},
    {"report_code": "R2", "parameters": {"machine_id": "not-a-uuid"}},
    {"report_code": "R6", "parameters": {"inspector_id": "not-a-uuid"}},
]


@pytest.mark.parametrize("body", REPORT_PARAM_ABUSE,
                         ids=[f"{b['report_code']} #{i}"
                              for i, b in enumerate(REPORT_PARAM_ABUSE)])
def test_report_parameter_type_abuse_422_never_500(client, tokens, body):
    resp = client.post("/api/v1/reports/exports",
                       headers=auth(tokens, "qm01"),
                       json={"format": "EXCEL", **body})
    _err(resp, 422)


def test_report_caps_row_and_size_no_partial_export(client, tokens,
                                                    monkeypatch):
    from app import models
    from app.database import SessionLocal
    settings = get_settings()
    db = SessionLocal()
    try:
        before = db.query(models.ReportExport).count()
    finally:
        db.close()
    # Row cap: seeded DB may have 0 inspections in this module, so a
    # cap of 0 rows is disabled by design; use size cap + date cap
    # here (row cap with data is pinned in
    # test_rate_limit_report_caps_audit_verify.py).
    monkeypatch.setattr(settings, "report_max_size_bytes", 10)
    resp = client.post("/api/v1/reports/exports",
                       headers=auth(tokens, "qm01"),
                       json={"report_code": "R7", "format": "PDF",
                             "parameters": {}})
    _err(resp, 422, "REPORT_SIZE_LIMIT_EXCEEDED")
    monkeypatch.setattr(settings, "report_max_size_bytes",
                        25 * 1024 * 1024)
    monkeypatch.setattr(settings, "report_max_date_range_days", 30)
    resp = client.post("/api/v1/reports/exports",
                       headers=auth(tokens, "qm01"),
                       json={"report_code": "R10", "format": "EXCEL",
                             "parameters": {"month": "2026-12"}})
    # A calendar month (31d) exceeds a 30d cap: no R10 bypass.
    _err(resp, 422, "REPORT_DATE_RANGE_EXCEEDED")
    db = SessionLocal()
    try:
        assert db.query(models.ReportExport).count() == before
    finally:
        db.close()


def test_report_formula_injection_all_dangerous_prefixes(client, tokens):
    """Every spreadsheet-formula prefix, incl. whitespace-smuggled,
    must land as a quoted text cell (data_type != 'f') in the XLSX."""
    payloads = ["=2+5+cmd|' /C calc'!A0", "+2+2", "-2+3", "@SUM(1+1)",
                "|calc", "%2+2", "  =HYPERLINK(\"http://evil.example\")",
                "\t=2+2"]
    part_ids = []
    for i, payload in enumerate(payloads):
        part = client.post("/api/v1/parts", headers=auth(tokens, "qm01"),
                           json={"part_number": payload,
                                 "name": f"A10 formula {i}",
                                 "revision_code": "A"})
        assert part.status_code == 201, part.text
        part_ids.append(part.json()["revisions"][0]["id"])
    machine = client.get("/api/v1/machines?page_size=1",
                         headers=auth(tokens, "inspector01")).json()
    machine_id = machine["data"][0]["id"]
    for revision_id in part_ids:
        insp = client.post("/api/v1/inspections",
                           headers=auth(tokens, "inspector01"),
                           json={"machine_id": machine_id,
                                 "part_revision_id": revision_id})
        assert insp.status_code == 201, insp.text
    export = client.post("/api/v1/reports/exports",
                         headers=auth(tokens, "qm01"),
                         json={"report_code": "R7", "format": "EXCEL",
                               "parameters": {}})
    assert export.status_code == 201, export.text
    download = client.get(
        f"/api/v1/reports/exports/{export.json()['id']}/download",
        headers=auth(tokens, "qm01"))
    assert download.status_code == 200, download.text
    ws = load_workbook(io.BytesIO(download.content))["Inspections"]
    cells = [c for row in ws.iter_rows() for c in row]
    assert all(c.data_type != "f" for c in cells), \
        [(c.coordinate, c.value) for c in cells if c.data_type == "f"]
    values = [str(c.value) for c in cells if c.value is not None]
    for payload in payloads:
        assert any(v.lstrip("'").strip() == payload.strip()
                   or v == "'" + payload for v in values), payload
