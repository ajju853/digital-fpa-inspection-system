"""Master testing scope 1+9: Auth/RBAC/security backend APIs.

Regression probes for gaps found auditing the already-hardened auth
surface: password-denylist suffix/leet bypasses, JWTs missing
exp/iat/jti or carrying another user's jti, logout leaving the access
token alive when the refresh token is garbage, unthrottled
change-password guessing, security headers on error/413/CORS paths,
upload type spoofing, and header injection via a machine code in the
QR-label download filename.
"""
import io
import uuid
from datetime import datetime, timedelta, timezone

import jwt as pyjwt
import pytest

from tests.conftest import PNG_1PX, auth, login

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
    "strict-transport-security": "max-age=31536000; includeSubDomains",
}


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _craft(claims, algorithm=None, key=None):
    from app.config import get_settings
    s = get_settings()
    return pyjwt.encode(claims, s.jwt_secret if key is None else key,
                        algorithm=algorithm or s.jwt_algorithm)


def _claims(user_id, **overrides):
    now = datetime.now(timezone.utc)
    claims = {"sub": str(user_id), "roles": ["ADMINISTRATOR"],
              "iat": now, "exp": now + timedelta(minutes=15),
              "jti": str(uuid.uuid4()), "type": "access", "tv": 0}
    claims.update(overrides)
    return claims


# ---------------------------------------------------------- password12
def test_password_policy_denylist_suffix_and_leet_bypasses():
    from app.security import password_policy_error
    # 11 chars always rejected; a strong 12-char password passes.
    assert password_policy_error("Tr7!wqZ9#mK") is not None
    assert password_policy_error("Tr7!wqZ9#mKp") is None
    # Denylisted bases with a numeric suffix are still denylisted,
    # for every base (not only password/changeme/welcome/qwerty/admin).
    for weak in ("Company@12345", "Inspector@123", "Quality@12345",
                 "Nexvitech@123", "Monkey@123456", "Football@1234",
                 "Fpa@123456789", "Sunshine@2026", "Dragon@123456",
                 "Administrator1", "Welcome@12345", "Password1234"):
        assert password_policy_error(weak) is not None, weak
    # Leet spellings of a denylisted base do not slip through.
    for weak in ("P@ssw0rd1234", "L3tmein@12345", "Ch@ngeme1234"):
        assert password_policy_error(weak) is not None, weak
    # A denylist word inside a longer passphrase is not a false positive.
    assert password_policy_error("Quality!Inspector-7392-zx") is None


# ------------------------------------------------------------------ JWT
def test_jwt_missing_claims_and_foreign_jti_rejected(client, tokens):
    inspector_id = tokens["inspector01"]["user"]["id"]
    # tv must match the live user; read it from a real token.
    real = pyjwt.decode(tokens["inspector01"]["access_token"],
                        options={"verify_signature": False})
    tv = real.get("tv", 0)
    for drop in ("exp", "iat", "jti", "sub", "type"):
        claims = _claims(inspector_id, tv=tv)
        claims.pop(drop)
        r = client.get("/api/v1/auth/me", headers=_bearer(_craft(claims)))
        assert r.status_code == 401, (drop, r.text)
    # Future iat (token "issued" tomorrow) is not a live session.
    now = datetime.now(timezone.utc)
    r = client.get("/api/v1/auth/me", headers=_bearer(_craft(_claims(
        inspector_id, tv=tv, iat=now + timedelta(days=1),
        exp=now + timedelta(days=1, minutes=15)))))
    assert r.status_code == 401, r.text
    # alg=none and a tampered payload (role escalation, stale signature).
    none_token = pyjwt.encode(_claims(inspector_id, tv=tv), key="",
                              algorithm="none")
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(none_token)).status_code == 401
    head, payload, sig = tokens["inspector01"]["access_token"].split(".")
    forged = _craft(_claims(inspector_id, tv=tv)).split(".")[1]
    assert client.get(
        "/api/v1/users",
        headers=_bearer(f"{head}.{forged}.{sig}")).status_code == 401
    # A jti registered to a different user must not authenticate as
    # this subject (denylist row ownership is part of the check).
    other_jti = real["jti"]
    qm_id = tokens["qm01"]["user"]["id"]
    qm_real = pyjwt.decode(tokens["qm01"]["access_token"],
                           options={"verify_signature": False})
    r = client.get("/api/v1/auth/me", headers=_bearer(_craft(_claims(
        qm_id, tv=qm_real.get("tv", 0), jti=other_jti))))
    assert r.status_code == 401, r.text


# ------------------------------------------------------- logout revocation
def test_logout_with_garbage_refresh_still_revokes_access_token(client):
    session = login(client, "inspector01")
    other = login(client, "inspector01")
    out = client.post("/api/v1/auth/logout",
                      headers=_bearer(session["access_token"]),
                      json={"refresh_token": "garbage-refresh-token"})
    assert out.status_code == 200, out.text
    # The presented access token dies even though no family matched.
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session["access_token"])
                      ).status_code == 401
    # The independent second session is untouched.
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(other["access_token"])
                      ).status_code == 200


def test_change_password_attempts_are_rate_limited(client, tokens,
                                                   monkeypatch):
    monkeypatch.setenv("CHANGE_PASSWORD_RATE_LIMIT", "3")
    headers = auth(tokens, "qe01")
    statuses = []
    for _ in range(4):
        r = client.post("/api/v1/auth/change-password", headers=headers,
                        json={"current_password": "WrongPass@123",
                              "new_password": "BrandNew@12345"})
        statuses.append(r.status_code)
    assert statuses == [422, 422, 422, 429], statuses


# ------------------------------------------------------------- must_change
def test_must_change_gate_and_password12_on_change(client, tokens):
    admin = auth(tokens, "admin")
    username = f"scope19{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/users", headers=admin, json={
        "username": username, "full_name": "Scope 1+9",
        "password": "TempPass@123", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    session = login(client, username, "TempPass@123",
                    change_password_if_required=False)
    assert session["user"]["must_change_password"] is True
    headers = _bearer(session["access_token"])
    blocked = client.get("/api/v1/auth/me", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    assert client.get("/api/v1/machines", headers=headers).status_code == 403
    # 11-char and denylist-suffix replacements are rejected, gate stays.
    for weak in ("Short@12345", "Company@12345"):
        r = client.post("/api/v1/auth/change-password", headers=headers,
                        json={"current_password": "TempPass@123",
                              "new_password": weak})
        assert r.status_code == 422, (weak, r.text)
    r = client.post("/api/v1/auth/change-password", headers=headers,
                    json={"current_password": "TempPass@123",
                          "new_password": "Quokka!7392-zxW"})
    assert r.status_code == 200, r.text
    # Change revokes the pre-change access token; fresh login works.
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    fresh = login(client, username, "Quokka!7392-zxW")
    assert fresh["user"]["must_change_password"] is False


# ---------------------------------------------------- RBAC / IDOR / SQLi
def test_rbac_idor_sqli_xss_spot_checks(client, tokens):
    # Inspector cannot read users or export another inspector's R6.
    insp = auth(tokens, "inspector01")
    assert client.get("/api/v1/users", headers=insp).status_code == 403
    qm_id = tokens["qm01"]["user"]["id"]
    r = client.post("/api/v1/reports/exports", headers=insp, json={
        "report_code": "R6", "format": "PDF",
        "parameters": {"inspector_id": qm_id}})
    assert r.status_code == 403, r.text
    # Random notification id is a plain 404 (owner-scoped, no oracle).
    assert client.post(f"/api/v1/notifications/{uuid.uuid4()}/read",
                       headers=insp).status_code == 404
    # SQLi in login + LIKE wildcards in search match literally.
    r = client.post("/api/v1/auth/login", json={
        "username": "admin' OR '1'='1", "password": "whatever-123"})
    assert r.status_code == 401
    admin = auth(tokens, "admin")
    r = client.get("/api/v1/users", headers=admin, params={"q": "%_"})
    assert r.status_code == 200 and r.json()["total"] == 0
    r = client.get("/api/v1/users", headers=admin,
                   params={"q": "' OR 1=1 --"})
    assert r.status_code == 200 and r.json()["total"] == 0


def test_xss_machine_name_inert_and_qr_filename_sanitized(client, tokens):
    admin = auth(tokens, "admin")
    areas = client.get("/api/v1/production-areas", headers=admin).json()
    suffix = uuid.uuid4().hex[:6]
    # Machine codes are charset-validated (header-injection defense):
    # a code carrying quote/angle brackets is rejected outright.
    evil = client.post("/api/v1/machines", headers=admin, json={
        "area_id": areas[0]["id"], "code": f'X{suffix}"><svg',
        "name": "<script>alert(1)</script>"})
    assert evil.status_code == 422, evil.text
    r = client.post("/api/v1/machines", headers=admin, json={
        "area_id": areas[0]["id"], "code": f"X{suffix}",
        "name": "<script>alert(1)</script>"})
    assert r.status_code == 201, r.text
    machine = r.json()
    got = client.get(f"/api/v1/machines/{machine['id']}", headers=admin)
    assert got.headers["content-type"].startswith("application/json")
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.json()["name"] == "<script>alert(1)</script>"
    label = client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                       headers=admin)
    assert label.status_code == 200, label.text
    disposition = label.headers["content-disposition"]
    assert "<" not in disposition and ">" not in disposition
    assert disposition.count('"') == 2, disposition


# ------------------------------------------------------- headers / limits
def test_security_headers_on_success_error_413_and_cors(client):
    for r in (client.get("/api/v1/health"),
              client.get("/api/v1/no-such-route"),
              client.get("/api/v1/auth/me")):
        for name, value in SECURITY_HEADERS.items():
            assert r.headers.get(name) == value, (r.status_code, name)
        assert r.headers.get("x-request-id")
    big = client.post("/api/v1/auth/login",
                      content=b"x" * (12 * 1024 * 1024 + 1),
                      headers={"Content-Type": "application/json"})
    assert big.status_code == 413, big.text[:200]
    for name, value in SECURITY_HEADERS.items():
        assert big.headers.get(name) == value, name
    # Evil origin gets no CORS grant; a configured dev origin does.
    evil = client.options("/api/v1/auth/me", headers={
        "Origin": "https://evil.example",
        "Access-Control-Request-Method": "GET"})
    assert evil.headers.get("access-control-allow-origin") is None
    good = client.options("/api/v1/auth/me", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET"})
    assert good.headers.get("access-control-allow-origin") == \
        "http://localhost:5173"


def test_login_rate_limit_429_with_headers(client, monkeypatch):
    from app import routers_auth
    monkeypatch.setattr(routers_auth.settings, "login_rate_limit", 3)
    statuses = []
    last = None
    for _ in range(4):
        last = client.post("/api/v1/auth/login", json={
            "username": "scope19-rate-limit", "password": "WrongPass@123"})
        statuses.append(last.status_code)
    assert statuses == [401, 401, 401, 429], statuses
    assert last.headers["x-content-type-options"] == "nosniff"


# ------------------------------------------------------------ upload spoof
def test_upload_spoofing_rejected_and_polyglot_stripped():
    from app.upload_validation import (InvalidImageError,
                                       sanitize_image_bytes)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>'
    html = b"<html><script>alert(1)</script></html>"
    gif = b"GIF89a" + b"\x01\x00\x01\x00\x00\x00\x00;"
    for payload, declared in ((svg, "image/png"), (html, "image/jpeg"),
                              (gif, "image/png"), (PNG_1PX, "image/jpeg"),
                              (PNG_1PX, "image/svg+xml")):
        with pytest.raises(InvalidImageError):
            sanitize_image_bytes(payload, declared)
    # PNG with trailing script (polyglot) is re-encoded clean.
    cleaned = sanitize_image_bytes(PNG_1PX + b"<script>alert(1)</script>",
                                   "image/png")
    assert b"<script>" not in cleaned
    assert cleaned.startswith(b"\x89PNG")
