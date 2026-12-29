"""API contract meta-tests (docs/API-CONTRACT-AND-PERFORMANCE.md):
every /api/v1 route must declare a response schema (or be a documented
binary download), auth must be required except public routes, error envelope
shape is stable, and permission registry matches seeded DB.

Route enumeration goes through the OpenAPI document (QA-10): on this
FastAPI version ``app.routes`` uses lazy router inclusion and exposes
zero /api/v1 routes, which made the previous version of these tests pass
vacuously. The count assertion below keeps that from regressing silently.
"""
import re

from app.main import app
from app.permissions import PERMISSIONS
from tests.conftest import auth

# Public by design: health/ready, credential issuance (login/refresh),
# password reset request/redeem (FPA-QA-016, token is the credential),
# logout (FPA-QA-004, refresh token is the credential), and the
# no-login shop-floor TV wallboard (allowlist-sanitized, zero PII).
PUBLIC_PATHS = {"/api/v1/health", "/api/v1/ready", "/api/v1/auth/login",
                "/api/v1/auth/refresh", "/api/v1/auth/forgot-password",
                "/api/v1/auth/reset-password", "/api/v1/auth/logout",
                "/api/v1/dashboard/shop-floor/public"}
BINARY_PATHS = {"/api/v1/machines/{machine_id}/qr-label.pdf",
                "/api/v1/photos/{photo_id}/content",
                "/api/v1/reports/exports/{export_id}/download",
                "/api/v1/containment/{record_id}/tag-pdf"}
HTTP_METHODS = ("get", "post", "put", "patch", "delete")


def _api_operations():
    """[(method, path, operation)] for every /api/v1 operation in OpenAPI."""
    paths = app.openapi()["paths"]
    operations = [(method.upper(), path, op)
                  for path, item in paths.items() if path.startswith("/api/v1")
                  for method, op in item.items() if method in HTTP_METHODS]
    assert len(operations) >= 60, (
        f"Only {len(operations)} /api/v1 operations enumerated — route "
        "enumeration is broken and these contract tests would be vacuous")
    return operations


def test_every_route_declares_response_schema():
    missing = []
    for method, path, op in _api_operations():
        if path in BINARY_PATHS:
            continue
        responses = op.get("responses", {})
        ok = [r for code, r in responses.items() if code.startswith("2")]
        has_schema = any(
            content.get("schema")
            for r in ok for content in (r.get("content") or {}).values())
        if not has_schema:
            missing.append(f"{method} {path}")
    assert missing == [], f"Routes without response schema: {missing}"


def test_openapi_covers_all_routes_with_schemas():
    for method, path, op in _api_operations():
        if path in BINARY_PATHS:
            continue
        responses = op.get("responses", {})
        assert any(code.startswith("2") for code in responses), \
            f"{method} {path} has no 2xx response in OpenAPI"


def test_protected_routes_require_auth(client):
    failures = []
    for method, path, _op in _api_operations():
        if path in PUBLIC_PATHS:
            continue
        # Any {param} gets a UUID-shaped value, except the settings key.
        concrete = re.sub(
            r"\{[^}]+\}",
            lambda m: ("retention.years" if m.group(0) == "{key}"
                       else "00000000-0000-0000-0000-000000000001"),
            path)
        response = client.request(method, concrete)
        # SEC-FPA-026: photo /content also accepts a signed expiring
        # URL; unauthenticated + unsigned + nonexistent photo is a
        # 404 (no existence oracle), never the bytes. A real photo
        # without auth/signature is 401 (covered in sec-fpa tests).
        expected = 404 if path == "/api/v1/photos/{photo_id}/content" \
            else 401
        if response.status_code != expected:
            failures.append(f"{method} {path} -> {response.status_code}")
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
        "ADMINISTRATOR", "INSPECTOR", "QUALITY_ENGINEER",
        "QUALITY_MANAGER", "STORE_RECEIVER"]
    # Separation of duties (QA-01): Administrator must not hold review.
    admin_role = next(r for r in roles if r["code"] == "ADMINISTRATOR")
    assert "inspections:review" not in admin_role["permissions"]


def test_security_headers(client):
    r = client.get("/api/v1/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
