"""E2E agent 1/10 — Auth & sessions.

Covers gaps not already pinned elsewhere (logout family revocation:
test_auth_logout_revocation.py; basic rotation/reuse + wrong password:
test_api.py; lockout + signature tamper + alg=none: test_security_attacks.py):

- login for all 4 roles, role codes, JWT claims (type/exp window)
- must_change_password: 403 PASSWORD_CHANGE_REQUIRED on data routes AND
  /auth/me, while change-password, logout and refresh stay reachable;
  after change, old refresh tokens are dead and data routes open
- JWT expiry -> 401 TOKEN_EXPIRED
- refresh rotation chain A->B->C; reuse of A revokes the whole family
- expired refresh token -> 401 TOKEN_EXPIRED
- login rate limit -> 429 RATE_LIMITED (per IP+username)
- brute-force lockout rejects even the correct password
- payload tampering (role escalation, original signature kept) -> 401
- token-type confusion: refresh token as Bearer, access token as refresh,
  and a correctly-signed JWT whose type is not "access" -> 401
- malformed signed JWTs (missing / non-UUID sub) -> 401, never 500
- deactivated user cannot log in, refresh, or use a live access token
- change-password revokes every session of the user

DEMO data only; runs on conftest's isolated throwaway SQLite DB.
"""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import jwt as pyjwt

from tests.conftest import auth, login

ROLES = {
    "admin": "ADMINISTRATOR",
    "inspector01": "INSPECTOR",
    "qe01": "QUALITY_ENGINEER",
    "qm01": "QUALITY_MANAGER",
}


def _create_user(client, tokens, username, role="INSPECTOR",
                 password="E2ePass@1234"):
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": username, "full_name": f"E2E {username}",
        "password": password, "roles": [role]})
    assert r.status_code == 201, r.text
    return r.json()


def _raw_login(client, username, password="E2ePass@1234"):
    return client.post("/api/v1/auth/login",
                       json={"username": username, "password": password})


def _refresh(client, refresh_token):
    return client.post("/api/v1/auth/refresh",
                       json={"refresh_token": refresh_token})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _craft_token(claims):
    """Correctly-signed JWT with attacker-chosen claims (dev secret from
    settings — DEMO/test only). Proves the server validates claim shape,
    not just the signature."""
    from app.config import get_settings
    s = get_settings()
    return pyjwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)


def _base_claims(user_id, **overrides):
    now = datetime.now(timezone.utc)
    claims = {"sub": str(user_id), "roles": ["INSPECTOR"], "iat": now,
              "exp": now + timedelta(minutes=15), "jti": str(uuid.uuid4()),
              "type": "access"}
    claims.update(overrides)
    return claims


# ---------------------------------------------------------------- login/roles
def test_login_all_four_roles(client, tokens):
    for username, role_code in ROLES.items():
        session = tokens[username]
        assert session["token_type"] == "bearer"
        assert session["expires_in"] == 15 * 60
        assert session["user"]["username"] == username
        assert session["user"]["roles"] == [role_code]
        assert session["user"]["must_change_password"] is False
        assert session["access_token"] and session["refresh_token"]
        assert session["access_token"] != session["refresh_token"]
        me = client.get("/api/v1/auth/me",
                        headers=_bearer(session["access_token"]))
        assert me.status_code == 200, me.text
        assert me.json()["roles"] == [role_code]
        # JWT shape: access type, 15-minute exp window
        claims = pyjwt.decode(session["access_token"],
                              options={"verify_signature": False})
        assert claims["type"] == "access"
        assert claims["sub"] == session["user"]["id"]
        assert claims["exp"] - claims["iat"] == 15 * 60


def test_wrong_password_and_unknown_user_same_401(client, tokens):
    _create_user(client, tokens, "e2e_wrongpw")
    wrong = _raw_login(client, "e2e_wrongpw", "WrongPass@999")
    unknown = _raw_login(client, "e2e_no_such_user", "WrongPass@999")
    for r in (wrong, unknown):
        assert r.status_code == 401, r.text
        assert r.json()["error"]["code"] == "UNAUTHENTICATED"
    # No user-enumeration leak: identical message either way.
    assert (wrong.json()["error"]["message"]
            == unknown.json()["error"]["message"])


def test_missing_and_garbage_token_401(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    for bad in ("not-a-jwt", "a.b.c", ""):
        r = client.get("/api/v1/auth/me", headers=_bearer(bad))
        assert r.status_code == 401, (bad, r.text)


# ------------------------------------------------------- must_change_password
def test_must_change_password_blocks_data_until_changed(client, tokens):
    _create_user(client, tokens, "e2e_mcp")
    r = _raw_login(client, "e2e_mcp")
    assert r.status_code == 200, r.text
    session = r.json()
    assert session["user"]["must_change_password"] is True
    headers = _bearer(session["access_token"])

    # Every data route (and /auth/me) is blocked with the exact code.
    for path in ("/api/v1/machines", "/api/v1/auth/me",
                 "/api/v1/inspections", "/api/v1/dashboard/summary"):
        blocked = client.get(path, headers=headers)
        assert blocked.status_code == 403, (path, blocked.text)
        assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

    # Refresh stays reachable (renew access in order to change password),
    # but the renewed access token is still blocked on data routes.
    refreshed = _refresh(client, session["refresh_token"])
    assert refreshed.status_code == 200, refreshed.text
    still_blocked = client.get(
        "/api/v1/machines",
        headers=_bearer(refreshed.json()["access_token"]))
    assert still_blocked.status_code == 403
    assert (still_blocked.json()["error"]["code"]
            == "PASSWORD_CHANGE_REQUIRED")

    # Wrong current password does not clear the flag.
    bad = client.post("/api/v1/auth/change-password", headers=headers, json={
        "current_password": "WrongPass@999", "new_password": "NewPass@4567"})
    assert bad.status_code == 422, bad.text
    assert client.get("/api/v1/machines", headers=headers).status_code == 403

    # Correct change-password is reachable and clears the flag.
    changed = client.post("/api/v1/auth/change-password", headers=headers,
                          json={"current_password": "E2ePass@1234",
                                "new_password": "NewPass@4567"})
    assert changed.status_code == 200, changed.text

    # All pre-change refresh tokens are revoked.
    assert _refresh(client, refreshed.json()["refresh_token"]).status_code == 401

    # Old password dead, new password works, data routes open.
    assert _raw_login(client, "e2e_mcp", "E2ePass@1234").status_code == 401
    relogin = _raw_login(client, "e2e_mcp", "NewPass@4567")
    assert relogin.status_code == 200, relogin.text
    assert relogin.json()["user"]["must_change_password"] is False
    ok = client.get("/api/v1/machines",
                    headers=_bearer(relogin.json()["access_token"]))
    assert ok.status_code == 200, ok.text


def test_must_change_password_logout_still_allowed(client, tokens):
    _create_user(client, tokens, "e2e_mcp_logout")
    session = _raw_login(client, "e2e_mcp_logout").json()
    assert session["user"]["must_change_password"] is True
    out = client.post("/api/v1/auth/logout",
                      headers=_bearer(session["access_token"]),
                      json={"refresh_token": session["refresh_token"]})
    assert out.status_code == 200, out.text
    assert _refresh(client, session["refresh_token"]).status_code == 401


# ------------------------------------------------------------------ JWT expiry
def test_expired_access_token_401_token_expired(client, tokens):
    user_id = tokens["inspector01"]["user"]["id"]
    now = datetime.now(timezone.utc)
    expired = _craft_token(_base_claims(
        user_id, iat=now - timedelta(minutes=30),
        exp=now - timedelta(minutes=15)))
    r = client.get("/api/v1/auth/me", headers=_bearer(expired))
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"


# ------------------------------------------------------------- refresh rotation
def test_refresh_rotation_chain_and_reuse_kills_family(client, tokens):
    _create_user(client, tokens, "e2e_rotate")
    session_a = login(client, "e2e_rotate", password="E2ePass@1234")
    r_b = _refresh(client, session_a["refresh_token"])
    assert r_b.status_code == 200, r_b.text
    session_b = r_b.json()
    assert session_b["refresh_token"] != session_a["refresh_token"]
    r_c = _refresh(client, session_b["refresh_token"])
    assert r_c.status_code == 200, r_c.text
    session_c = r_c.json()

    # Reusing the rotated-out A is reuse: 401 and the whole family dies,
    # including the currently-valid C.
    reuse = _refresh(client, session_a["refresh_token"])
    assert reuse.status_code == 401, reuse.text
    assert reuse.json()["error"]["code"] == "TOKEN_REUSE_DETECTED"
    assert _refresh(client, session_c["refresh_token"]).status_code == 401


def test_expired_refresh_token_401(client, tokens):
    _create_user(client, tokens, "e2e_refresh_exp")
    session = login(client, "e2e_refresh_exp", password="E2ePass@1234")
    # Age the stored refresh token past its expiry (isolated test DB).
    from app.database import SessionLocal
    from app import models
    from app.security import hash_token
    from app.services import utcnow
    db = SessionLocal()
    try:
        rt = db.query(models.RefreshToken).filter_by(
            token_hash=hash_token(session["refresh_token"])).first()
        assert rt is not None
        rt.expires_at = utcnow() - timedelta(days=1)
        db.commit()
    finally:
        db.close()
    r = _refresh(client, session["refresh_token"])
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_logout_revokes_own_session_only(client, tokens):
    """Web + mobile semantics: two independent sessions, logout of one
    kills only its refresh family; the other session keeps working."""
    _create_user(client, tokens, "e2e_two_sessions")
    web = login(client, "e2e_two_sessions", password="E2ePass@1234")
    mobile = login(client, "e2e_two_sessions", password="E2ePass@1234")
    out = client.post("/api/v1/auth/logout",
                      headers=_bearer(web["access_token"]),
                      json={"refresh_token": web["refresh_token"]})
    assert out.status_code == 200, out.text
    assert _refresh(client, web["refresh_token"]).status_code == 401
    alive = _refresh(client, mobile["refresh_token"])
    assert alive.status_code == 200, alive.text


# -------------------------------------------------------- rate limit / lockout
def test_login_rate_limit_429_per_username(client, monkeypatch):
    # Unique nonexistent username: no lockout interference, fresh bucket.
    # Widen the sliding window for this test only: each attempt pays a
    # dummy bcrypt verify, so on a slow/loaded machine 21 attempts can
    # span >60s and the earliest hits legitimately expire before the
    # 21st, making the production window (not the limit) decide the
    # result. The limit itself (20) is still exercised unchanged.
    from app import routers_auth
    monkeypatch.setattr(routers_auth, "_LOGIN_WINDOW_SECONDS", 3600)
    statuses = []
    for _ in range(21):
        r = _raw_login(client, "e2e_rate_probe", "WrongPass@999")
        statuses.append(r.status_code)
    assert statuses[:20] == [401] * 20, statuses
    assert statuses[20] == 429, statuses
    r = _raw_login(client, "e2e_rate_probe", "WrongPass@999")
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    # A different username from the same IP is not rate-limited.
    other = _raw_login(client, "e2e_rate_other", "WrongPass@999")
    assert other.status_code == 401, other.text


def test_brute_force_lockout_rejects_correct_password(client, tokens):
    _create_user(client, tokens, "e2e_lockout")
    for _ in range(5):  # seeded auth.lockout_threshold = 5
        assert _raw_login(client, "e2e_lockout",
                          "WrongPass@999").status_code == 401
    locked = _raw_login(client, "e2e_lockout", "E2ePass@1234")
    assert locked.status_code == 401, locked.text
    # SEC-FPA-023: locked response is indistinguishable from bad
    # credentials (no account-existence/lockout oracle).
    assert locked.json()["error"]["message"] == \
        "Invalid username or password"


# ------------------------------------------------------------ tampering / type
def test_payload_tampering_role_escalation_401(client, tokens):
    token = tokens["inspector01"]["access_token"]
    header_b64, payload_b64, signature_b64 = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(
        payload_b64 + "=" * (-len(payload_b64) % 4)))
    payload["roles"] = ["ADMINISTRATOR"]
    forged_payload = base64.urlsafe_b64encode(
        json.dumps(payload).encode()).rstrip(b"=").decode()
    tampered = f"{header_b64}.{forged_payload}.{signature_b64}"
    r = client.get("/api/v1/users", headers=_bearer(tampered))
    assert r.status_code == 401, r.text
    # Signature tampering on the genuine payload also fails.
    flipped = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    r = client.get("/api/v1/auth/me", headers=_bearer(flipped))
    assert r.status_code == 401, r.text


def test_token_type_confusion(client, tokens):
    session = tokens["qe01"]
    # Opaque refresh token presented as a Bearer access token.
    r = client.get("/api/v1/auth/me", headers=_bearer(session["refresh_token"]))
    assert r.status_code == 401, r.text
    # Access JWT presented as a refresh token.
    r = _refresh(client, session["access_token"])
    assert r.status_code == 401, r.text
    # Garbage refresh token.
    assert _refresh(client, "garbage-refresh-token").status_code == 401
    # Correctly-signed JWT that is NOT an access token must not authenticate.
    user_id = session["user"]["id"]
    for bad_type in ("refresh", "password_reset", None):
        claims = _base_claims(user_id)
        if bad_type is None:
            claims.pop("type")
        else:
            claims["type"] = bad_type
        r = client.get("/api/v1/auth/me", headers=_bearer(_craft_token(claims)))
        assert r.status_code == 401, (bad_type, r.text)


def test_malformed_signed_jwt_claims_401_not_500(client, tokens):
    user_id = tokens["inspector01"]["user"]["id"]
    cases = []
    claims = _base_claims(user_id)
    claims.pop("sub")
    cases.append(claims)
    cases.append(_base_claims("not-a-uuid"))
    cases.append(_base_claims(str(uuid.uuid4())))  # unknown user
    for claims in cases:
        r = client.get("/api/v1/auth/me", headers=_bearer(_craft_token(claims)))
        assert r.status_code == 401, r.text


# ------------------------------------------------------- deactivation / revoke
def test_deactivated_user_cannot_login_refresh_or_use_access(client, tokens):
    user = _create_user(client, tokens, "e2e_deactivated")
    session = login(client, "e2e_deactivated", password="E2ePass@1234")
    r = client.post(f"/api/v1/users/{user['id']}/deactivate",
                    headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert _raw_login(client, "e2e_deactivated",
                      "E2ePass@12344!9").status_code == 401
    assert _refresh(client, session["refresh_token"]).status_code == 401
    me = client.get("/api/v1/auth/me",
                    headers=_bearer(session["access_token"]))
    assert me.status_code == 401, me.text


def test_change_password_revokes_all_sessions(client, tokens):
    _create_user(client, tokens, "e2e_pw_revoke")
    first = _raw_login(client, "e2e_pw_revoke").json()
    second = _raw_login(client, "e2e_pw_revoke").json()
    changed = client.post(
        "/api/v1/auth/change-password",
        headers=_bearer(first["access_token"]),
        json={"current_password": "E2ePass@1234",
              "new_password": "NewPass@4567"})
    assert changed.status_code == 200, changed.text
    assert _refresh(client, first["refresh_token"]).status_code == 401
    assert _refresh(client, second["refresh_token"]).status_code == 401
    assert _raw_login(client, "e2e_pw_revoke",
                      "NewPass@4567").status_code == 200
