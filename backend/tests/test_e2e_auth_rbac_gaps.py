"""E2E auth/RBAC/session gap coverage (area 1/10).

Pins behaviour the earlier suites did not exercise:
- deactivation (PATCH and /deactivate) must kill sessions permanently:
  reactivating the account must not resurrect old access/refresh tokens
- must_change_password cannot be cleared by "changing" to the same
  (admin-known temporary) password
- username/email uniqueness is case-insensitive (no impersonation
  look-alikes, no ambiguous password-reset target)
- a user cannot be created with zero roles
- role downgrade applies immediately to an already-issued access token
- 4-role RBAC matrix over representative read/write endpoints,
  incl. Administrator separation-of-duties on inspection review
- reset-password endpoint rate limiting; deactivated-account reset
- object-level authz: another user's notification is invisible (404)
"""
import uuid

import jwt as pyjwt

from tests.conftest import auth, login

ADMIN = "admin"
INSPECTOR = "inspector01"
QE = "qe01"
QM = "qm01"


def _create_user(client, tokens, username, roles=("INSPECTOR",),
                 email=None, password="TempPass@123"):
    body = {"username": username, "full_name": username.title(),
            "password": password, "roles": list(roles)}
    if email:
        body["email"] = email
    r = client.post("/api/v1/users", headers=auth(tokens, ADMIN), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _bearer(session):
    return {"Authorization": f"Bearer {session['access_token']}"}


# ---------------------------------------------------------------- sessions

def test_patch_deactivate_then_reactivate_does_not_resurrect_session(
        client, tokens):
    user = _create_user(client, tokens, "gap_patch_deact")
    session = login(client, "gap_patch_deact", "TempPass@123")
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 200

    r = client.patch(f"/api/v1/users/{user['id']}",
                     headers=auth(tokens, ADMIN), json={"is_active": False})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={
        "refresh_token": session["refresh_token"]}).status_code == 401
    assert client.post("/api/v1/auth/login", json={
        "username": "gap_patch_deact",
        "password": "TempPass@123!9"}).status_code == 401

    r = client.patch(f"/api/v1/users/{user['id']}",
                     headers=auth(tokens, ADMIN), json={"is_active": True})
    assert r.status_code == 200, r.text
    # Old credentials stay dead after reactivation; only a fresh login works.
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={
        "refresh_token": session["refresh_token"]}).status_code == 401
    fresh = login(client, "gap_patch_deact", "TempPass@123")
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(fresh)).status_code == 200


def test_deactivate_endpoint_then_reactivate_access_token_stays_dead(
        client, tokens):
    user = _create_user(client, tokens, "gap_deact_ep")
    session = login(client, "gap_deact_ep", "TempPass@123")

    r = client.post(f"/api/v1/users/{user['id']}/deactivate",
                    headers=auth(tokens, ADMIN))
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 401

    r = client.patch(f"/api/v1/users/{user['id']}",
                     headers=auth(tokens, ADMIN), json={"is_active": True})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={
        "refresh_token": session["refresh_token"]}).status_code == 401


def test_access_token_claims_and_second_session_isolation(client, tokens):
    first = login(client, INSPECTOR)
    second = login(client, INSPECTOR)
    claims = pyjwt.decode(first["access_token"],
                          options={"verify_signature": False})
    assert claims["type"] == "access"
    assert claims["jti"]
    assert claims["exp"] - claims["iat"] == first["expires_in"] == 900
    assert first["access_token"] != second["access_token"]

    out = client.post("/api/v1/auth/logout", headers=_bearer(first),
                      json={"refresh_token": first["refresh_token"]})
    assert out.status_code == 200, out.text
    # jti denylist: logged-out access token dies immediately...
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(first)).status_code == 401
    # ...while the independent second session is untouched.
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(second)).status_code == 200


# ------------------------------------------------------- must_change_password

def test_must_change_password_rejects_same_password(client, tokens):
    _create_user(client, tokens, "gap_must_change")
    session = login(client, "gap_must_change", "TempPass@123",
                    change_password_if_required=False)
    assert session["user"]["must_change_password"] is True
    # Data routes blocked, refresh still available to renew access.
    me = client.get("/api/v1/auth/me", headers=_bearer(session))
    assert me.status_code == 403, me.text
    assert me.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    refreshed = client.post("/api/v1/auth/refresh", json={
        "refresh_token": session["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text
    session = refreshed.json()

    # "Changing" to the admin-known temporary password must not clear it.
    same = client.post("/api/v1/auth/change-password",
                       headers=_bearer(session),
                       json={"current_password": "TempPass@123",
                             "new_password": "TempPass@123"})
    assert same.status_code == 422, same.text
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 403

    # Wrong current password also leaves the gate in place.
    wrong = client.post("/api/v1/auth/change-password",
                        headers=_bearer(session),
                        json={"current_password": "WrongPass@123",
                              "new_password": "BrandNew@123"})
    assert wrong.status_code == 422, wrong.text
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(session)).status_code == 403

    ok = client.post("/api/v1/auth/change-password",
                     headers=_bearer(session),
                     json={"current_password": "TempPass@123",
                           "new_password": "BrandNew@123"})
    assert ok.status_code == 200, ok.text
    fresh = login(client, "gap_must_change", "BrandNew@123")
    assert fresh["user"]["must_change_password"] is False
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(fresh)).status_code == 200


# ------------------------------------------------------------- user admin

def test_create_user_case_variant_username_and_email_rejected(
        client, tokens):
    _create_user(client, tokens, "gap_case_user",
                 email="Gap.Case@Example.com")
    dup_email = client.post("/api/v1/users", headers=auth(tokens, ADMIN),
                            json={"username": "gap_case_other",
                                  "full_name": "Other",
                                  "password": "TempPass@123",
                                  "email": "gap.case@example.COM",
                                  "roles": ["INSPECTOR"]})
    assert dup_email.status_code == 422, dup_email.text
    dup_name = client.post("/api/v1/users", headers=auth(tokens, ADMIN),
                           json={"username": "GAP_CASE_USER",
                                 "full_name": "Impersonator",
                                 "password": "TempPass@123",
                                 "roles": ["ADMINISTRATOR"]})
    assert dup_name.status_code == 422, dup_name.text
    dup_seed = client.post("/api/v1/users", headers=auth(tokens, ADMIN),
                           json={"username": "Admin",
                                 "full_name": "Impersonator",
                                 "password": "TempPass@123",
                                 "roles": ["ADMINISTRATOR"]})
    assert dup_seed.status_code == 422, dup_seed.text


def test_patch_user_email_case_variant_of_another_rejected(client, tokens):
    _create_user(client, tokens, "gap_patch_mail_a",
                 email="patch.a@example.com")
    other = _create_user(client, tokens, "gap_patch_mail_b",
                         email="patch.b@example.com")
    r = client.patch(f"/api/v1/users/{other['id']}",
                     headers=auth(tokens, ADMIN),
                     json={"email": "PATCH.A@EXAMPLE.COM"})
    assert r.status_code == 422, r.text


def test_create_user_empty_roles_rejected(client, tokens):
    r = client.post("/api/v1/users", headers=auth(tokens, ADMIN),
                    json={"username": "gap_no_roles", "full_name": "No Roles",
                          "password": "TempPass@123", "roles": []})
    assert r.status_code == 422, r.text


def test_role_downgrade_applies_to_existing_access_token(client, tokens):
    user = _create_user(client, tokens, "gap_downgrade",
                        roles=("QUALITY_ENGINEER",))
    session = login(client, "gap_downgrade", "TempPass@123")
    assert client.get("/api/v1/inspection-templates",
                      headers=_bearer(session)).status_code == 200

    r = client.post(f"/api/v1/users/{user['id']}/roles",
                    headers=auth(tokens, ADMIN), json={"roles": ["INSPECTOR"]})
    assert r.status_code == 200, r.text
    # Same (unexpired) access token immediately loses QE-only access...
    assert client.get("/api/v1/inspection-templates",
                      headers=_bearer(session)).status_code == 403
    # ...but keeps Inspector access; /auth/me reflects the new role.
    assert client.get("/api/v1/machines",
                      headers=_bearer(session)).status_code == 200
    me = client.get("/api/v1/auth/me", headers=_bearer(session))
    assert me.json()["roles"] == ["INSPECTOR"]


# ------------------------------------------------------------------- RBAC

# (method, path, {role: expected_status}); write probes use bodies/ids that
# fail validation/not-found for permitted roles, so a 403 can only mean the
# permission gate fired.
_RBAC_MATRIX = [
    ("GET", "/api/v1/users",
     {ADMIN: 200, QM: 200, QE: 403, INSPECTOR: 403}),
    ("GET", "/api/v1/roles",
     {ADMIN: 200, QM: 200, QE: 403, INSPECTOR: 403}),
    ("GET", "/api/v1/permissions",
     {ADMIN: 200, QM: 200, QE: 403, INSPECTOR: 403}),
    ("GET", "/api/v1/settings",
     {ADMIN: 200, QM: 200, QE: 403, INSPECTOR: 403}),
    ("GET", "/api/v1/audit-logs",  # Audit No/View/Yes/Yes
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 403}),
    ("GET", "/api/v1/dashboard/summary",  # Dashboard View/Yes/Yes/Yes
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 200}),
    ("GET", "/api/v1/inspection-templates",
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 403}),
    ("GET", "/api/v1/machines",
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 200}),
    ("GET", "/api/v1/parts",
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 200}),
    ("GET", "/api/v1/gauges",
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 200}),
    ("GET", "/api/v1/reports/catalog",  # Reports No/Yes/Yes/Yes
     {ADMIN: 200, QM: 200, QE: 200, INSPECTOR: 403}),
    ("POST", "/api/v1/users",  # users:manage: Administrator only
     {ADMIN: 422, QM: 403, QE: 403, INSPECTOR: 403}),
    ("POST", "/api/v1/machines",  # Machines No/View/View/Yes
     {ADMIN: 422, QM: 403, QE: 403, INSPECTOR: 403}),
    ("POST", "/api/v1/parts",  # Parts No/View/View/Yes
     {ADMIN: 422, QM: 403, QE: 403, INSPECTOR: 403}),
    # inspections:review: QE + QM only — Administrator is excluded by
    # separation of duties, so admin gets 403 while QE/QM reach the
    # handler and 404 on the nonexistent inspection.
    ("POST", f"/api/v1/inspections/{uuid.uuid4()}/reviews",
     {ADMIN: 403, QM: 404, QE: 404, INSPECTOR: 403}),
]


def test_four_role_rbac_matrix(client, tokens):
    failures = []
    for method, path, expected in _RBAC_MATRIX:
        for role, status in expected.items():
            body = ({"action": "APPROVE"} if path.endswith("/reviews")
                    else {} if method == "POST" else None)
            r = client.request(method, path, headers=auth(tokens, role),
                               json=body)
            if r.status_code != status:
                failures.append(
                    f"{role} {method} {path}: {r.status_code} != {status}")
    assert not failures, "\n".join(failures)


def test_unauthenticated_requests_401_on_protected_routes(client):
    for method, path, _ in _RBAC_MATRIX:
        r = client.request(method, path,
                           json={} if method == "POST" else None)
        assert r.status_code == 401, (method, path, r.status_code, r.text)


# ------------------------------------------------- forgot/reset + limiting

def test_reset_password_endpoint_rate_limited(client, monkeypatch):
    monkeypatch.setenv("PASSWORD_RESET_RATE_LIMIT_PER_IP", "1")
    # reset bucket allows 3x the per-IP forgot limit, then 429.
    statuses = []
    for _ in range(4):
        r = client.post("/api/v1/auth/reset-password",
                        json={"token": "x" * 32,
                              "new_password": "BrandNew@123"})
        statuses.append(r.status_code)
    assert statuses == [422, 422, 422, 429], statuses


def test_deactivated_user_reset_flow_rejected(client, tokens, monkeypatch):
    from app import routers_auth
    sent = []
    monkeypatch.setattr(
        routers_auth, "send_password_reset_email",
        lambda email, raw: sent.append((email, raw)) or "sent")
    user = _create_user(client, tokens, "gap_reset_deact",
                        email="gap.reset@example.com")
    login(client, "gap_reset_deact", "TempPass@123")

    r = client.post("/api/v1/auth/forgot-password",
                    json={"email": "GAP.RESET@example.com"})
    assert r.status_code == 200, r.text
    assert len(sent) == 1
    raw_token = sent[0][1]

    # Deactivate after the token was issued: reset must fail generically.
    assert client.post(f"/api/v1/users/{user['id']}/deactivate",
                       headers=auth(tokens, ADMIN)).status_code == 200
    r = client.post("/api/v1/auth/reset-password",
                    json={"token": raw_token,
                          "new_password": "BrandNew@123"})
    assert r.status_code == 422, r.text

    # Forgot-password for the deactivated account: identical generic
    # response, and no new token is emailed.
    r = client.post("/api/v1/auth/forgot-password",
                    json={"email": "gap.reset@example.com"})
    assert r.status_code == 200, r.text
    assert "If an account exists" in r.json()["message"]
    assert len(sent) == 1


# ------------------------------------------------------- object-level authz

def test_other_users_notification_is_404(client, tokens):
    from app import models
    from app.database import SessionLocal
    from app.services import utcnow

    db = SessionLocal()
    try:
        victim = db.query(models.User).filter_by(username=QE).first()
        note = models.Notification(
            user_id=victim.id, type="TEST", title="private", body="secret",
            created_at=utcnow())
        db.add(note)
        db.commit()
        note_id = str(note.id)
    finally:
        db.close()

    r = client.post(f"/api/v1/notifications/{note_id}/read",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 404, r.text
    # Victim's unread count still sees it; attacker's list does not.
    assert client.get("/api/v1/notifications/unread-count",
                      headers=auth(tokens, QE)).json()["unread_count"] >= 1
    listed = client.get("/api/v1/notifications",
                        headers=auth(tokens, INSPECTOR)).json()["data"]
    assert all(n["id"] != note_id for n in listed)
    # Owner can mark it read.
    assert client.post(f"/api/v1/notifications/{note_id}/read",
                       headers=auth(tokens, QE)).status_code == 200
