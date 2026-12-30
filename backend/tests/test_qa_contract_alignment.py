"""QA/Integration: mobile + web API-call alignment against backend routes.

Statically extracts every api()/apiBlob()/fetch() call site from
mobile/app, mobile/src and web/src (excluding *.test.*), normalizes
template-literal params, and asserts each (method, path) exists in the
FastAPI route table. Payload/response-shape mismatches that static route
matching cannot see are covered by the API tests below (gaps QA-04..QA-08
and QA-11, fixed 2026-12-26; see docs/QA-REPORT.md).
"""
import re
import uuid
from pathlib import Path

import pytest

from app.main import app
from tests.conftest import auth

REPO = Path(__file__).resolve().parents[2]
FRONTEND_DIRS = [REPO / "mobile" / "app", REPO / "mobile" / "src",
                 REPO / "web" / "src"]

CALL_RE = re.compile(
    r"""(?:api|apiBlob|apiMultipart)(?:<[^>]*>)?\(\s*(['"`])(/[^'"`]*)\1"""
    r"""|fetch\(\s*`\$?\{?\w*\}?(/[^`]*?)`""")
METHOD_RE = re.compile(r"""method:\s*['"](GET|POST|PUT|PATCH|DELETE)['"]""")


def _normalize(raw: str) -> str:
    path = raw.split("?")[0]
    # `/inspections${qs(...)}`, `/dashboard/summary${params}` -> base path
    path = re.split(r"\$\{(?:qs\(|params|q\.)", path)[0]
    segments = []
    for segment in path.split("/"):
        if "${" in segment:
            segments.append("{param}")
        elif segment:
            segments.append(segment)
    return "/" + "/".join(segments)


def _frontend_calls():
    calls = []
    for root in FRONTEND_DIRS:
        if not root.exists():
            continue
        for file in sorted(root.rglob("*")):
            if file.suffix not in (".ts", ".tsx") or ".test." in file.name:
                continue
            text = file.read_text(errors="ignore")
            for match in CALL_RE.finditer(text):
                raw = match.group(2) or match.group(3)
                if not raw or raw == "/" or "${path}" in raw:
                    continue
                window = text[match.end():match.end() + 400]
                # Do not bleed into the next call site / hook definition.
                window = re.split(r"api(?:Blob|Multipart)?(?:<[^>]*>)?\(|useQuery|"
                                  r"useMutation|queryFn|mutationFn",
                                  window)[0]
                method_match = METHOD_RE.search(window)
                if match.group(0).startswith("apiMultipart"):
                    method = "POST"  # apiMultipart is POST-only
                else:
                    method = method_match.group(1) if method_match else "GET"
                calls.append((method, _normalize(raw),
                              str(file.relative_to(REPO))))
    return calls


def _backend_routes():
    # NOTE: this FastAPI version registers included routers lazily, so
    # app.routes contains no /api/v1 entries (which also makes the older
    # test_contract.py route enumeration vacuous - gap QA-10). The
    # OpenAPI document is the reliable route table.
    routes = []
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/v1"):
            continue
        pattern = re.sub(r"\{[^}]+\}", r"[^/]+", path)
        for method in operations:
            if method.lower() in ("head", "options"):
                continue
            routes.append((method.upper(), re.compile(f"^{pattern}$"), path))
    assert len(routes) >= 60, f"only {len(routes)} backend routes found"
    return routes


@pytest.mark.skipif(not (REPO / "mobile").exists() or not (REPO / "web").exists(),
                    reason="mobile/web sources not in this checkout")
def test_every_frontend_api_call_matches_a_backend_route(client):
    calls = _frontend_calls()
    assert len(calls) >= 55, f"parser found only {len(calls)} call sites"
    routes = _backend_routes()
    unmatched = []
    for method, path, source in calls:
        full = f"/api/v1{path}"
        concrete = full.replace("{param}", "00000000-0000-0000-0000-000000000001")
        # A frontend {param} may also be a dynamic action segment
        # (e.g. /intelligence/alerts/{id}/${action} -> .../acknowledge),
        # so fall back to segment-wise matching where {param} matches
        # any single backend segment, literal or parameterised.
        def segment_match(route_path):
            front = full.split("/")
            back = route_path.split("/")
            return len(front) == len(back) and all(
                f == "{param}" or f == b or b.startswith("{")
                for f, b in zip(front, back))
        if not any(m == method and (rx.match(concrete) or segment_match(rp))
                   for m, rx, rp in routes):
            unmatched.append(f"{method} {full}  <- {source}")
    assert unmatched == [], "Frontend calls with no backend route:\n" + \
        "\n".join(sorted(set(unmatched)))


@pytest.mark.skipif(not (REPO / "mobile").exists(),
                    reason="mobile sources not in this checkout")
def test_known_critical_calls_are_parsed(client):
    calls = {(m, p) for m, p, _ in _frontend_calls()}
    for expected in [("POST", "/auth/login"), ("POST", "/auth/refresh"),
                     ("POST", "/machines/qr/validate"),
                     ("POST", "/inspections"),
                     ("PUT", "/inspections/{param}/checkpoints"),
                     ("PUT", "/inspections/{param}/barcodes"),
                     ("POST", "/inspections/{param}/submit"),
                     ("POST", "/inspections/{param}/photos"),
                     ("POST", "/photos/{param}/upload"),
                     ("POST", "/inspections/{param}/reviews"),
                     ("GET", "/reviews/queue"),
                     ("GET", "/dashboard/summary"),
                     ("POST", "/reports/exports"),
                     ("POST", "/sync/sessions")]:
        assert expected in calls, expected


# ---- Former mismatches, now regression tests (QA-04..QA-08, QA-11) ----

def test_mobile_sync_session_payload_accepted(client, tokens):
    # Current mobile payload (device_id) and legacy {device, pending}
    # alias from older builds must both be recorded, not 422.
    r = client.post("/api/v1/sync/sessions", headers=auth(tokens, "inspector01"),
                    json={"device_id": "qa-device-1", "platform": "android",
                          "operations_applied": 0})
    assert r.status_code == 200
    r = client.post("/api/v1/sync/sessions", headers=auth(tokens, "inspector01"),
                    json={"device": "mobile", "pending": 0})
    assert r.status_code == 200


def test_web_users_page_size_accepted(client, tokens):
    r = client.get("/api/v1/users?page_size=200", headers=auth(tokens, "admin"))
    assert r.status_code == 200


def test_mobile_inspection_shape_fields(client, tokens):
    from tests.test_api import _complete_and_submit, _create_draft
    insp = _create_draft(client, tokens, "MLD-27")
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    version = insp["version"]
    if enabled:
        r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                       headers=auth(tokens, "inspector01"), json={
                           "results": [{"checkpoint_id": c["checkpoint_id"],
                                        "result_value": "OK"} for c in enabled],
                           "expected_version": version})
        version = r.json()["version"]
    submitted = _complete_and_submit(client, tokens,
                                     {**insp, "version": version})
    assert submitted.status_code == 200, submitted.text
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    assert detail["machine_name"] == detail["machine"]["name"]
    assert detail["inspector_name"] == detail["inspector"]["full_name"]
    assert detail["area_name"]
    assert detail["status_reasons"], "submitted inspection carries reasons"
    assert all(isinstance(x, dict) and x["code"] and x["message"]
               for x in detail["status_reasons"])


def test_mobile_checkpoint_photo_sends_checkpoint_id():
    camera = REPO / "mobile" / "app" / "camera.tsx"
    if not camera.exists():
        pytest.skip("mobile sources not in this checkout")
    assert "checkpoint_id" in camera.read_text(errors="ignore")


def test_audit_logs_cursor_pagination(client, tokens):
    # Guarantee at least 2 audit rows exist.
    client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"QA-AUDIT-{uuid.uuid4().hex[:8]}",
        "name": "QA audit pagination part", "revision_code": "A"})
    page = client.get("/api/v1/audit-logs?limit=1",
                      headers=auth(tokens, "qm01")).json()
    assert len(page["data"]) == 1
    assert page["has_more"] is True and page["next_cursor"]


def test_mobile_camera_scan_source_accepted(client, tokens):
    from tests.test_api import _create_draft
    insp = _create_draft(client, tokens, "MLD-28")
    value = f"QA-CAM-{uuid.uuid4().hex[:8]}"
    # Legacy mobile "CAMERA" is normalized to the DB enum "SCAN" (QA-11).
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [{"barcode_type": "INTERNAL",
                                     "value": value,
                                     "scan_source": "CAMERA"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    stored = next(b for b in r.json()["barcodes"] if b["value"] == value)
    assert stored["scan_source"] == "SCAN"
    # A truly invalid enum is 422 and commits nothing (no poisoned row):
    # the inspection still loads and keeps the previous barcode.
    bad_value = f"QA-BAD-{uuid.uuid4().hex[:8]}"
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [{"barcode_type": "EXTERNAL",
                                     "value": bad_value,
                                     "scan_source": "TELEPATHY"}],
                       "expected_version": version})
    assert r.status_code == 422, r.text
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01"))
    assert detail.status_code == 200, detail.text
    assert all(b["value"] != bad_value for b in detail.json()["barcodes"])
