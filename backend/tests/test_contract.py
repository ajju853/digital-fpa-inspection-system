"""API contract meta-tests (docs/API-CONTRACT-AND-PERFORMANCE.md):
every /api/v1 route must declare a response schema (or be a documented
binary download), auth must be required except public routes, error envelope
shape is stable, and permission registry matches seeded DB."""
from app.main import app
from app.permissions import PERMISSIONS
from tests.conftest import auth

PUBLIC_PATHS = {"/api/v1/health", "/api/v1/ready", "/api/v1/auth/login",
                "/api/v1/auth/refresh"}
BINARY_PATHS = {"/api/v1/machines/{machine_id}/qr-label.pdf",
                "/api/v1/photos/{photo_id}/content",
                "/api/v1/reports/exports/{export_id}/download"}


def _api_routes():
    return [r for r in app.routes if getattr(r, "path", "").startswith("/api/v1")]


def test_every_route_declares_response_schema():
    missing = []
    for route in _api_routes():
        if route.path in BINARY_PATHS:
            continue
        if getattr(route, "response_model", None) is None:
            missing.append(f"{sorted(route.methods)} {route.path}")
    assert missing == [], f"Routes without response_model: {missing}"


def test_openapi_covers_all_routes_with_schemas():
    schema = app.openapi()
    for route in _api_routes():
        if route.path in BINARY_PATHS:
            continue
        assert route.path in schema["paths"], f"{route.path} missing from OpenAPI"
        for method in route.methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            op = schema["paths"][route.path][method.lower()]
            responses = op.get("responses", {})
            assert any(code.startswith("2") for code in responses), \
                f"{method} {route.path} has no 2xx response in OpenAPI"


def test_protected_routes_require_auth(client):
    failures = []
    for route in _api_routes():
        if route.path in PUBLIC_PATHS:
            continue
        for method in route.methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            path = route.path
            for param in ("{machine_id}", "{qr_id}", "{part_id}", "{template_id}",
                          "{version_id}", "{grade_id}", "{photo_id}", "{inspection_id}",
                          "{user_id}", "{notification_id}", "{export_id}", "{key}"):
                path = path.replace(param, "00000000-0000-0000-0000-000000000001"
                                    if param != "{key}" else "retention.years")
            response = client.request(method, path)
            if response.status_code != 401:
                failures.append(f"{method} {route.path} -> {response.status_code}")
    assert failures == [], f"Routes reachable without auth: {failures}"


def test_error_envelope_shape(client, tokens):
    r = client.get("/api/v1/inspections/00000000-0000-0000-0000-000000000001",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 404
    body = r.json()
    assert set(body.keys()) == {"error"}
    assert set(body["error"].keys()) == {"code", "message", "details", "request_id"}
    assert body["error"]["code"] == "NOT_FOUND"
    assert r.headers.get("x-request-id")


def test_permission_registry_matches_seed(client, tokens):
    perms = client.get("/api/v1/permissions", headers=auth(tokens, "admin")).json()
    assert sorted(p["code"] for p in perms) == sorted(PERMISSIONS)
    roles = client.get("/api/v1/roles", headers=auth(tokens, "admin")).json()
    assert sorted(r["code"] for r in roles) == [
        "ADMINISTRATOR", "INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER"]


def test_security_headers(client):
    r = client.get("/api/v1/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
