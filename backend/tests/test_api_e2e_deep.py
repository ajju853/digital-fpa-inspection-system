"""Deep end-to-end API negative/edge testing (2026-12-26).

Complements test_api_contract_full.py (81/81 route shapes) with hostile
inputs: malformed bodies, token confusion, envelope compliance on
unknown routes/methods, out-of-range pagination, settings type
confusion, deactivation semantics, idempotency races, object-level
authorization and state-transition matrix. Every error must use the
{error:{code,message,details,request_id}} envelope; no 500s.
"""
import threading
import uuid

from fastapi.testclient import TestClient

from tests.conftest import auth, login


def assert_envelope(r, status):
    assert r.status_code == status, r.text
    assert r.headers.get("X-Request-Id")
    body = r.json()
    assert set(body) == {"error"}, body
    err = body["error"]
    assert set(err) == {"code", "message", "details", "request_id"}
    assert err["code"] and err["message"]
    assert isinstance(err["details"], dict)
    return err


def _machine_part(client, tokens):
    machines = client.get("/api/v1/machines", headers=auth(tokens, "admin")).json()["data"]
    pn = "PN-DEEP-" + uuid.uuid4().hex[:8]
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": pn, "name": "deep part"})
    assert r.status_code == 201, r.text
    return machines[0], r.json()


# --- malformed bodies -------------------------------------------------

def test_malformed_bodies_envelope(client):
    for kwargs in (
        dict(content=b"{not json", headers={"Content-Type": "application/json"}),
        dict(content=b"", headers={"Content-Type": "application/json"}),
        dict(content=b"null", headers={"Content-Type": "application/json"}),
        dict(content=b"[1,2]", headers={"Content-Type": "application/json"}),
        dict(content=b"username=admin", headers={"Content-Type": "text/plain"}),
    ):
        assert_envelope(client.post("/api/v1/auth/login", **kwargs), 422)


def test_huge_credentials_no_500(client):
    # SEC-FPA-025: oversized credentials are capped at schema level
    # (422) before Argon2 ever sees them — still never a 500.
    assert_envelope(client.post("/api/v1/auth/login",
                    json={"username": "x" * 200_000, "password": "y"}), 422)
    assert_envelope(client.post("/api/v1/auth/login",
                    json={"username": "admin", "password": "y" * 200_000}), 422)


# --- envelope on unknown route / wrong method -------------------------

def test_unknown_route_and_method_use_envelope(client, tokens):
    err = assert_envelope(client.get("/api/v1/nope", headers=auth(tokens, "admin")), 404)
    assert err["code"] == "NOT_FOUND"
    r = client.request("DELETE", "/api/v1/auth/login")
    err = assert_envelope(r, 405)
    assert err["code"] == "METHOD_NOT_ALLOWED"
    assert "POST" in r.headers.get("Allow", "")


def test_long_request_id_not_reflected(client):
    r = client.get("/api/v1/health", headers={"X-Request-Id": "x" * 5000})
    assert r.status_code == 200
    assert len(r.headers["X-Request-Id"]) <= 128


# --- token confusion ----------------------------------------------------

def test_token_type_confusion(client, tokens):
    refresh = tokens["admin"]["refresh_token"]
    access = tokens["admin"]["access_token"]
    assert_envelope(client.get("/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {refresh}"}), 401)
    assert_envelope(client.post("/api/v1/auth/refresh",
                    json={"refresh_token": access}), 401)
    assert_envelope(client.get("/api/v1/auth/me",
                    headers={"Authorization": "Bearer"}), 401)
    assert_envelope(client.get("/api/v1/auth/me",
                    headers={"Authorization": "Basic YWRtaW46eA=="}), 401)
    assert_envelope(client.get("/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {access}x"}), 401)


# --- pagination abuse ---------------------------------------------------

def test_huge_page_is_422_not_500(client, tokens):
    for path in ("/api/v1/machines", "/api/v1/parts", "/api/v1/users"):
        assert_envelope(client.get(f"{path}?page=99999999999999999999",
                        headers=auth(tokens, "admin")), 422)
    for q in ("page=-1", "page=0", "page_size=0", "page=abc", "page=1.5"):
        assert_envelope(client.get(f"/api/v1/machines?{q}",
                        headers=auth(tokens, "admin")), 422)
    r = client.get("/api/v1/machines?page=9999&page_size=10",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200 and r.json()["data"] == []


def test_cursor_tampering_422(client, tokens):
    for cursor in ("!!!tampered!!!", "eyJmb28iOiJiYXIifQ==", "a" * 5000):
        assert_envelope(client.get(f"/api/v1/inspections?cursor={cursor}",
                        headers=auth(tokens, "admin")), 422)


# --- injection-ish filters ----------------------------------------------

def test_sqli_strings_inert(client, tokens):
    r = client.get("/api/v1/machines?search=' OR 1=1--", headers=auth(tokens, "admin"))
    assert r.status_code == 200
    assert_envelope(client.get("/api/v1/inspections?status=' OR '1'='1",
                    headers=auth(tokens, "admin")), 422)
    assert_envelope(client.post("/api/v1/auth/login",
                    json={"username": "admin'--", "password": "x"}), 401)


# --- duplicates -----------------------------------------------------------

def test_duplicate_unique_codes_422(client, tokens):
    machine, part = _machine_part(client, tokens)
    assert_envelope(client.post("/api/v1/machines", headers=auth(tokens, "admin"),
                    json={"code": machine["code"], "name": "dup",
                          "area_id": machine["area"]["id"]}), 422)
    assert_envelope(client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": part["part_number"], "name": "dup"}), 422)
    assert_envelope(client.post("/api/v1/users", headers=auth(tokens, "admin"),
                    json={"username": "admin", "full_name": "dup",
                          "password": "Whatever@123", "roles": ["INSPECTOR"]}), 422)


# --- settings type confusion ----------------------------------------------

def test_settings_type_confusion_rejected(client, tokens):
    key = "/api/v1/settings/auth.lockout_threshold"
    for bad in ("notanint", 3.7, -5, True, None, [5], {"v": 5}):
        assert_envelope(client.patch(key, headers=auth(tokens, "admin"),
                        json={"value": bad}), 422)
    assert_envelope(client.patch("/api/v1/settings/no.such.key",
                    headers=auth(tokens, "admin"), json={"value": 1}), 404)
    assert_envelope(client.patch(key, headers=auth(tokens, "inspector01"),
                    json={"value": 5}), 403)
    # value untouched by the attacks
    rows = client.get("/api/v1/settings", headers=auth(tokens, "admin")).json()
    row = next(s for s in rows if s["key"] == "auth.lockout_threshold")
    assert isinstance(row["value"], int) and row["value"] >= 0


# --- deactivation semantics -------------------------------------------------

def test_deactivated_user_tokens_dead_and_self_deactivate_blocked(client, tokens):
    uname = "deep_" + uuid.uuid4().hex[:8]
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"),
                    json={"username": uname, "full_name": "Deep",
                          "password": "Probe@123456", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    mine = login(client, uname, "Probe@123456",
                 change_password_if_required=False)
    h = {"Authorization": f"Bearer {mine['access_token']}"}
    # must_change_password blocks every data route (incl. /auth/me).
    blocked = client.get("/api/v1/auth/me", headers=h)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    assert client.post(f"/api/v1/users/{uid}/deactivate",
                       headers=auth(tokens, "admin")).status_code == 200
    assert_envelope(client.get("/api/v1/auth/me", headers=h), 401)
    assert_envelope(client.post("/api/v1/auth/refresh",
                    json={"refresh_token": mine["refresh_token"]}), 401)
    assert_envelope(client.post("/api/v1/auth/login",
                    json={"username": uname, "password": "Probe@123456"}), 401)
    admin_id = client.get("/api/v1/auth/me", headers=auth(tokens, "admin")).json()["id"]
    assert_envelope(client.post(f"/api/v1/users/{admin_id}/deactivate",
                    headers=auth(tokens, "admin")), 409)


# --- idempotency --------------------------------------------------------------

def test_idempotency_key_reuse_different_payload(client, tokens):
    machine, part = _machine_part(client, tokens)
    machines = client.get("/api/v1/machines", headers=auth(tokens, "admin")).json()["data"]
    key = "deep-" + uuid.uuid4().hex
    h = {**auth(tokens, "inspector01"), "Idempotency-Key": key}
    body = {"machine_id": machine["id"],
            "part_revision_id": part["revisions"][0]["id"]}
    r1 = client.post("/api/v1/inspections", headers=h, json=body)
    assert r1.status_code == 201, r1.text
    r2 = client.post("/api/v1/inspections", headers=h, json=body)
    assert r2.status_code == 201 and r2.json()["id"] == r1.json()["id"]
    other = next(m for m in machines if m["id"] != machine["id"])
    assert_envelope(client.post("/api/v1/inspections", headers=h,
                    json={"machine_id": other["id"],
                          "part_revision_id": part["revisions"][0]["id"]}), 422)


def test_concurrent_idempotent_create_no_500(client, tokens):
    from app.main import app
    machine, part = _machine_part(client, tokens)
    key = "deep-conc-" + uuid.uuid4().hex
    h = {**auth(tokens, "inspector01"), "Idempotency-Key": key}
    body = {"machine_id": machine["id"],
            "part_revision_id": part["revisions"][0]["id"]}
    results = []

    def worker():
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.post("/api/v1/inspections", headers=h, json=body)
            results.append(r.status_code)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 500 not in results, results
    assert 201 in results, results
    assert set(results) <= {201, 409}, results


# --- object-level authorization + state matrix --------------------------------

def test_other_inspector_cannot_touch_draft(client, tokens):
    machine, part = _machine_part(client, tokens)
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"]})
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    uname = "deep2_" + uuid.uuid4().hex[:8]
    client.post("/api/v1/users", headers=auth(tokens, "admin"),
                json={"username": uname, "full_name": "Deep2",
                      "password": "Probe@123456", "roles": ["INSPECTOR"]})
    other = login(client, uname, "Probe@123456")
    h = {"Authorization": f"Bearer {other['access_token']}"}
    assert_envelope(client.get(f"/api/v1/inspections/{iid}", headers=h), 404)
    assert_envelope(client.delete(f"/api/v1/inspections/{iid}", headers=h), 404)
    # owner draft untouched; invalid transitions on DRAFT rejected
    assert client.get(f"/api/v1/inspections/{iid}",
                      headers=auth(tokens, "inspector01")).status_code == 200
    assert_envelope(client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "APPROVE", "comment": "x"}), 409)
    assert_envelope(client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "admin"),
                    json={"action": "APPROVE", "comment": "x"}), 403)


def test_dashboard_totals_reconcile(client, tokens):
    r = client.get("/api/v1/dashboard/summary", headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    body = r.json()
    by_status = body["by_status"]
    assert body["total"] == sum(by_status.values())
    assert set(by_status) == {"DRAFT", "PENDING", "SUBMITTED", "APPROVED",
                              "REJECTED", "UNDER_REVIEW", "CLOSED"}
