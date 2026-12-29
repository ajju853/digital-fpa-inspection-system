"""Regression tests: auth/users/settings slice audit (2026-12-29).

Confirmed live on an isolated temp DB before fixing:
- login did not strip the username while user creation did, so
  " admin " 401'd;
- user create/patch stored blank usernames (""), blank full names,
  invalid/empty emails and empty employee IDs verbatim — an invalid
  email silently breaks password-reset delivery for the account;
- password reset accepted the CURRENT password, clearing
  must_change_password while the admin-known temporary password stayed
  valid (change-password already forbade this);
- settings accepted barcode.patterns as a JSON list (consumers call
  .get() -> 500 on barcode PUT/submit), unknown pattern keys, empty
  regexes, a bogus barcode.duplicate_policy, and 0 for positive-only
  integer settings (retention.years, photos.max_bytes, ...).
"""
from tests.conftest import auth, login


def _create(client, tokens, **over):
    body = {"username": "sliceuser", "full_name": "Slice User",
            "password": "TempPass@12345", "roles": ["INSPECTOR"]}
    body.update(over)
    return client.post("/api/v1/users", headers=auth(tokens, "admin"),
                       json=body)


def test_login_username_whitespace_stripped(client, tokens):
    from tests.conftest import _CHANGED_PASSWORDS
    # tokens fixture logged admin in via conftest login(), which
    # changed the demo password and cached the effective one.
    password = _CHANGED_PASSWORDS["admin"]
    r = client.post("/api/v1/auth/login",
                    json={"username": "  ADMIN  ", "password": password})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["username"] == "admin"


def test_create_user_rejects_blank_username_and_full_name(client, tokens):
    assert _create(client, tokens, username="   ").status_code == 422
    assert _create(client, tokens, username=" ab ").status_code == 422
    assert _create(client, tokens, full_name="   ").status_code == 422
    assert _create(client, tokens, full_name="").status_code == 422


def test_create_user_email_validated_and_blank_normalized(client, tokens):
    assert _create(client, tokens,
                   email="not-an-email").status_code == 422
    assert _create(client, tokens, email="a b@c.com").status_code == 422
    r = _create(client, tokens, email="   ", employee_id="  ")
    assert r.status_code == 201, r.text
    assert r.json()["email"] is None
    assert r.json()["employee_id"] is None


def test_patch_user_blank_fields(client, tokens):
    r = _create(client, tokens, username="patchme",
                email="patchme@example.com", employee_id="E900")
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    admin = auth(tokens, "admin")
    assert client.patch(f"/api/v1/users/{uid}", headers=admin,
                        json={"full_name": "  "}).status_code == 422
    assert client.patch(f"/api/v1/users/{uid}", headers=admin,
                        json={"email": "bogus"}).status_code == 422
    r = client.patch(f"/api/v1/users/{uid}", headers=admin,
                     json={"email": "", "employee_id": ""})
    assert r.status_code == 200, r.text
    assert r.json()["email"] is None
    assert r.json()["employee_id"] is None


def test_reset_password_rejects_current_password(client, tokens,
                                                 monkeypatch):
    sent = {}
    monkeypatch.setattr(
        "app.routers_auth.send_password_reset_email",
        lambda email, raw: sent.__setitem__(email, raw) or "console")
    r = _create(client, tokens, username="resetme",
                email="resetme@example.com")
    assert r.status_code == 201, r.text
    client.post("/api/v1/auth/forgot-password",
                json={"email": "resetme@example.com"})
    token = sent["resetme@example.com"]
    # Resetting to the admin-known temporary password must not clear
    # must_change_password; token stays usable for a real change.
    r = client.post("/api/v1/auth/reset-password",
                    json={"token": token,
                          "new_password": "TempPass@12345"})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/auth/reset-password",
                    json={"token": token,
                          "new_password": "BrandNew@12345"})
    assert r.status_code == 200, r.text
    body = login(client, "resetme", "BrandNew@12345",
                 change_password_if_required=False)
    assert body["user"]["must_change_password"] is False


def test_settings_barcode_patterns_shape(client, tokens):
    admin = auth(tokens, "admin")
    url = "/api/v1/settings/barcode.patterns"
    assert client.patch(url, headers=admin,
                        json={"value": ["INTERNAL"]}).status_code == 422
    assert client.patch(
        url, headers=admin,
        json={"value": {"EXTRA": "^A+$"}}).status_code == 422
    assert client.patch(
        url, headers=admin,
        json={"value": {"INTERNAL": ""}}).status_code == 422
    assert client.patch(
        url, headers=admin,
        json={"value": {"INTERNAL": 123}}).status_code == 422
    r = client.patch(url, headers=admin,
                     json={"value": {"INTERNAL": "^A+$",
                                     "EXTERNAL": None}})
    assert r.status_code == 200, r.text
    # Restore the seeded unconfigured state for other tests.
    client.patch(url, headers=admin,
                 json={"value": {"INTERNAL": None, "EXTERNAL": None,
                                 "BIN_CARD": None}})


def test_settings_duplicate_policy_and_positive_ints(client, tokens):
    admin = auth(tokens, "admin")
    assert client.patch("/api/v1/settings/barcode.duplicate_policy",
                        headers=admin,
                        json={"value": "BOGUS"}).status_code == 422
    assert client.patch("/api/v1/settings/barcode.duplicate_policy",
                        headers=admin,
                        json={"value": "BLOCK"}).status_code == 200
    client.patch("/api/v1/settings/barcode.duplicate_policy",
                 headers=admin, json={"value": "WARN"})
    for key in ("retention.years", "sync.reference_stale_hours",
                "photos.max_bytes", "reports.retention_days"):
        assert client.patch(f"/api/v1/settings/{key}", headers=admin,
                            json={"value": 0}).status_code == 422, key
