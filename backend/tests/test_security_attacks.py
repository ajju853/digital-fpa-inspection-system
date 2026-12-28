"""Attack tests (Ajju security instruction): auth bypass, IDOR/BOLA,
privilege escalation, mass assignment, brute force, token tampering,
upload abuse, formula injection, QR forgery, replay, SQLi/XSS payloads."""
import io
import uuid

import jwt as pyjwt

from app.reports import _safe
from tests.conftest import auth, login
from tests.test_api import PNG_1PX, _create_draft


def test_sql_injection_login_and_search(client, tokens):
    r = client.post("/api/v1/auth/login",
                    json={"username": "admin' OR '1'='1", "password": "x"})
    assert r.status_code == 401
    r = client.get("/api/v1/machines?q=' OR 1=1 --", headers=auth(tokens, "inspector01"))
    assert r.status_code == 200
    assert r.json()["total"] == 0  # treated as literal search, no dump


def test_token_tampering_and_forgery(client, tokens):
    token = tokens["inspector01"]["access_token"]
    tampered = token[:-4] + "AAAA"
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tampered}"})
    assert r.status_code == 401
    # Forged admin token signed with wrong secret
    forged = pyjwt.encode({"sub": str(uuid.uuid4()), "roles": ["ADMINISTRATOR"]},
                          "attacker-secret", algorithm="HS256")
    r = client.get("/api/v1/users", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401
    # alg=none attack
    none_token = pyjwt.encode({"sub": str(uuid.uuid4())}, key="", algorithm="none")
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {none_token}"})
    assert r.status_code == 401


def test_privilege_escalation_blocked(client, tokens):
    insp = auth(tokens, "inspector01")
    assert client.post("/api/v1/users", headers=insp, json={
        "username": "evil", "full_name": "Evil", "password": "ChangeMe@123",
        "roles": ["ADMINISTRATOR"]}).status_code == 403
    me = client.get("/api/v1/auth/me", headers=insp).json()
    assert client.post(f"/api/v1/users/{me['id']}/roles", headers=insp,
                       json={"roles": ["ADMINISTRATOR"]}).status_code == 403
    assert client.patch("/api/v1/settings/review.four_eyes", headers=insp,
                        json={"value": False}).status_code == 403
    assert client.post("/api/v1/machines", headers=insp, json={
        "area_id": str(uuid.uuid4()), "code": "EVIL-1", "name": "x"}).status_code == 403


def test_mass_assignment_ignored(client, tokens):
    insp = _create_draft(client, tokens, "MLD-06")
    # Client tries to set status/inspector directly. Since GAP-C3
    # (extra="forbid" on request models) this is rejected outright
    # with 422 instead of silently ignored — and nothing is applied.
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"batch_lot": "L2", "status": "APPROVED",
                           "inspector_id": str(uuid.uuid4()),
                           "inspection_number": "FPA-FAKE"})
    assert r.status_code == 422, r.text
    after = client.get(f"/api/v1/inspections/{insp['id']}",
                       headers=auth(tokens, "inspector01")).json()
    assert after["status"] == "DRAFT"
    assert after["inspection_number"] is None
    assert after["batch_lot"] != "L2"


def test_idor_photo_report_notification(client, tokens):
    # Second inspector cannot read first inspector's photo/report/notifications
    other = login(client, "inspector02") if _user_exists(client, tokens) else None
    if other is None:
        client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
            "username": "inspector02", "full_name": "Second",
            "password": "ChangeMe@123", "roles": ["INSPECTOR"]})
        other = login(client, "inspector02")
    other_h = {"Authorization": f"Bearer {other['access_token']}"}
    insp = _create_draft(client, tokens, "MLD-07")
    photo = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=auth(tokens, "inspector01"),
                        json={"photo_type": "SURFACE", "content_type": "image/png"}).json()
    client.post(f"/api/v1/photos/{photo['id']}/upload",
                headers=auth(tokens, "inspector01"),
                files={"file": ("e.png", io.BytesIO(PNG_1PX), "image/png")})
    assert client.get(f"/api/v1/photos/{photo['id']}/content",
                      headers=other_h).status_code == 404
    assert client.get(f"/api/v1/photos/{photo['id']}/download-url",
                      headers=other_h).status_code == 404
    # Inspector has no reports access at all (matrix Reports No).
    assert client.post("/api/v1/reports/exports",
                       headers=auth(tokens, "inspector01"),
                       json={"report_code": "R6", "format": "EXCEL",
                             "parameters": {}}).status_code == 403
    export = client.post("/api/v1/reports/exports", headers=auth(tokens, "qe01"),
                         json={"report_code": "R6", "format": "EXCEL",
                               "parameters": {}}).json()
    # Authenticated but no reports:read -> 403 (401 is unauthenticated only).
    assert client.get(f"/api/v1/reports/exports/{export['id']}/download",
                      headers=other_h).status_code == 403
    notifs = client.get("/api/v1/notifications",
                        headers=auth(tokens, "inspector01")).json()["data"]
    if notifs:
        assert client.post(f"/api/v1/notifications/{notifs[0]['id']}/read",
                           headers=other_h).status_code == 404


def _user_exists(client, tokens):
    users = client.get("/api/v1/users?page_size=100", headers=auth(tokens, "admin")).json()
    return any(u["username"] == "inspector02" for u in users["data"])


def test_brute_force_lockout(client, tokens):
    client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": "locktest", "full_name": "Lock Test",
        "password": "ChangeMe@123", "roles": ["INSPECTOR"]})
    for _ in range(5):
        r = client.post("/api/v1/auth/login",
                        json={"username": "locktest", "password": "wrong-password"})
        assert r.status_code == 401
    # Even correct password now locked out
    r = client.post("/api/v1/auth/login",
                    json={"username": "locktest", "password": "ChangeMe@123"})
    assert r.status_code == 401
    # SEC-FPA-023: locked response is indistinguishable from bad
    # credentials (no account-existence oracle).
    assert r.json()["error"]["message"] == "Invalid username or password"


def test_qr_forgery_and_revoked(client, tokens):
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "qm01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-08")
    payload = machine["qr_payload"]
    forged = payload[:-1] + ("0" if payload[-1] != "0" else "1")
    r = client.post("/api/v1/machines/qr/validate",
                    headers=auth(tokens, "inspector01"), json={"qr_payload": forged})
    assert r.status_code == 422
    # Replace QR -> old payload revoked
    client.post(f"/api/v1/machines/{machine['id']}/qr-codes", headers=auth(tokens, "admin"))
    r = client.post("/api/v1/machines/qr/validate",
                    headers=auth(tokens, "inspector01"), json={"qr_payload": payload})
    assert r.status_code == 404


def test_upload_abuse(client, tokens):
    insp = _create_draft(client, tokens, "MLD-09")
    photo = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=auth(tokens, "inspector01"),
                        json={"photo_type": "SURFACE", "content_type": "image/png"}).json()
    # Oversized
    big = PNG_1PX + b"\x00" * (11 * 1024 * 1024)
    r = client.post(f"/api/v1/photos/{photo['id']}/upload",
                    headers=auth(tokens, "inspector01"),
                    files={"file": ("big.png", io.BytesIO(big), "image/png")})
    assert r.status_code == 422
    # Executable disguised
    r = client.post(f"/api/v1/photos/{photo['id']}/upload",
                    headers=auth(tokens, "inspector01"),
                    files={"file": ("shell.png", io.BytesIO(b"#!/bin/sh\nrm -rf /"),
                                    "image/png")})
    assert r.status_code == 422
    # Path traversal filename does not affect storage key
    photo2 = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                         headers=auth(tokens, "inspector01"),
                         json={"photo_type": "SURFACE", "content_type": "image/png"}).json()
    r = client.post(f"/api/v1/photos/{photo2['id']}/upload",
                    headers=auth(tokens, "inspector01"),
                    files={"file": ("../../evil.png", io.BytesIO(PNG_1PX), "image/png")})
    assert r.status_code == 200
    content = client.get(f"/api/v1/photos/{photo2['id']}/content",
                         headers=auth(tokens, "inspector01"))
    assert content.headers.get("x-content-type-options") == "nosniff"


def test_formula_injection_guard():
    assert _safe("=cmd|' /C calc'!A0").startswith("'=")
    assert _safe("+2+2").startswith("'+")
    assert _safe("@SUM(1+1)").startswith("'@")
    assert _safe("normal text") == "normal text"
    assert _safe(42) == 42


def test_xss_payload_stored_inert(client, tokens):
    insp = _create_draft(client, tokens, "MLD-10")
    payload = "<script>alert(1)</script>"
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"grade_note": payload,
                           "expected_version": insp["version"]})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers.get("content-security-policy") == \
        "default-src 'none'; frame-ancestors 'none'"


def test_audit_hash_chain(client, tokens):
    audit = client.get("/api/v1/audit-logs?limit=20", headers=auth(tokens, "qm01"))
    assert audit.status_code == 200
    # Chain fields exist in DB (verified via direct check in service layer)
    from app.database import SessionLocal
    from app import models
    db = SessionLocal()
    rows = (db.query(models.AuditLog)
            .order_by(models.AuditLog.created_at, models.AuditLog.id).all())
    chained = [r for r in rows if r.entry_hash]
    assert len(chained) >= 5
    assert all(len(r.entry_hash) == 64 for r in chained)
    db.close()


def test_error_no_stack_trace_leak(client, tokens):
    r = client.get("/api/v1/inspections/not-a-uuid", headers=auth(tokens, "qe01"))
    assert r.status_code == 422
    assert "Traceback" not in r.text
    assert "sqlalchemy" not in r.text.lower()
