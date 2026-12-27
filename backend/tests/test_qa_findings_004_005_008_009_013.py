"""Regression tests for QA findings 004/005/008/009/013.

- FPA-QA-004: logout with an expired access token still revokes the
  refresh-token family (refresh-token possession authenticates it).
- FPA-QA-005: access JWT dies immediately on logout / password
  change (jti denylist), other sessions unaffected by a logout.
- FPA-QA-008: audit hash chain cannot fork under concurrency
  (serialized append + unique prev_hash), v2 hash covers
  created_at/actor_role/IP, legacy v1 rows still verify, verifier
  paginates.
- FPA-QA-009: trusted-proxy client-IP resolution for rate limiting
  (forwarded headers only from configured proxies), login-limiter
  memory eviction.
- FPA-QA-013: production startup rejects CORS wildcard origins.

DEMO data only; runs on conftest's isolated throwaway SQLite DB.
"""
import threading
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt as pyjwt
import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import _CHANGED_PASSWORDS, auth, login

STRONG_SECRET = "qa013-strong-secret-value-0123456789abcdef"


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _refresh(client, refresh_token):
    return client.post("/api/v1/auth/refresh",
                       json={"refresh_token": refresh_token})


def _expired_access_token(user_id):
    from app.config import get_settings
    s = get_settings()
    now = datetime.now(timezone.utc)
    return pyjwt.encode(
        {"sub": str(user_id), "roles": ["INSPECTOR"],
         "iat": now - timedelta(minutes=30),
         "exp": now - timedelta(minutes=15),
         "jti": str(uuid.uuid4()), "type": "access"},
        s.jwt_secret, algorithm=s.jwt_algorithm)


# ---------------------------------------------------------------- 004/005
def test_logout_with_expired_access_token_revokes_family(client):
    session = login(client, "inspector01")
    expired = _expired_access_token(session["user"]["id"])
    # Sanity: the expired token really is expired on a data route.
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(expired)).status_code == 401
    out = client.post("/api/v1/auth/logout", headers=_bearer(expired),
                      json={"refresh_token": session["refresh_token"]})
    assert out.status_code == 200, out.text
    assert _refresh(client, session["refresh_token"]).status_code == 401


def test_access_token_dies_on_logout_other_session_unaffected(client):
    first = login(client, "inspector01")
    second = login(client, "inspector01")
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(first["access_token"])
                      ).status_code == 200
    out = client.post(
        "/api/v1/auth/logout", headers=_bearer(first["access_token"]),
        json={"refresh_token": first["refresh_token"]})
    assert out.status_code == 200, out.text
    # FPA-QA-005: the still-unexpired access token is dead NOW.
    dead = client.get("/api/v1/auth/me",
                      headers=_bearer(first["access_token"]))
    assert dead.status_code == 401, dead.text
    assert _refresh(client, first["refresh_token"]).status_code == 401
    # The independent second session is untouched.
    assert client.get("/api/v1/auth/me",
                      headers=_bearer(second["access_token"])
                      ).status_code == 200
    assert _refresh(client, second["refresh_token"]).status_code == 200


def test_access_tokens_die_on_password_change(client, tokens):
    # Fresh user so the shared demo passwords are not disturbed.
    username = f"qa005_{uuid.uuid4().hex[:8]}"
    created = client.post("/api/v1/users", headers=auth(tokens, "admin"),
                          json={"username": username,
                                "full_name": "QA005 User",
                                "password": "Initial@1234",
                                "roles": ["INSPECTOR"]})
    assert created.status_code == 201, created.text
    first = login(client, username, password="Initial@1234")
    # login() already performed the forced first change (SEC-FPA-005
    # min-12/denylist policy); conftest caches the effective password.
    # Open a second independent session.
    second = login(client, username, password="Initial@1234")
    changed = client.post(
        "/api/v1/auth/change-password",
        headers=_bearer(first["access_token"]),
        json={"current_password": _CHANGED_PASSWORDS[username],
              "new_password": "Changed@4567"})
    assert changed.status_code == 200, changed.text
    for session in (first, second):
        assert client.get("/api/v1/auth/me",
                          headers=_bearer(session["access_token"])
                          ).status_code == 401
        assert _refresh(client, session["refresh_token"]
                        ).status_code == 401
    # New password works and mints a live access token.
    fresh = client.post("/api/v1/auth/login",
                        json={"username": username,
                              "password": "Changed@4567"})
    assert fresh.status_code == 200, fresh.text
    assert client.get(
        "/api/v1/auth/me",
        headers=_bearer(fresh.json()["access_token"])).status_code == 200


def test_expired_jti_rows_are_cleaned_up_on_issue(client):
    from app import models
    from app.database import SessionLocal
    session = login(client, "qe01")
    db = SessionLocal()
    try:
        db.add(models.IssuedAccessToken(
            jti=str(uuid.uuid4()), user_id=uuid.UUID(session["user"]["id"]),
            family_id=uuid.uuid4(),
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
            revoked_at=datetime.now(timezone.utc)))
        db.commit()
        before = db.query(models.IssuedAccessToken).filter(
            models.IssuedAccessToken.expires_at
            < datetime.now(timezone.utc)).count()
        assert before >= 1
    finally:
        db.close()
    login(client, "qe01")  # issuing tokens sweeps expired registry rows
    db = SessionLocal()
    try:
        after = db.query(models.IssuedAccessToken).filter(
            models.IssuedAccessToken.expires_at
            < datetime.now(timezone.utc)).count()
        assert after == 0
    finally:
        db.close()


# -------------------------------------------------------------------- 008
def _audit_rows(db):
    from app import models
    return (db.query(models.AuditLog)
            .order_by(models.AuditLog.created_at.asc(),
                      models.AuditLog.id.asc()).all())


def test_concurrent_audit_appends_single_chain(client):
    from app.audit_verify import verify_audit_chain
    from app.database import SessionLocal
    from app.services import audit

    login(client, "admin")  # ensure chain exists
    errors = []

    def append(i):
        db = SessionLocal()
        try:
            audit(db, None, "QA008_CONCURRENT", "qa008", uuid.uuid4(),
                  after={"i": i}, ip="10.0.0.1")
            db.commit()
        except Exception as exc:  # collected, asserted below
            errors.append(exc)
            db.rollback()
        finally:
            db.close()

    threads = [threading.Thread(target=append, args=(i,))
               for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    db = SessionLocal()
    try:
        rows = _audit_rows(db)
        prevs = [r.prev_hash for r in rows if r.prev_hash]
        assert len(prevs) == len(set(prevs)), "chain forked"
        assert sum(1 for r in rows
                   if r.action == "QA008_CONCURRENT") == 8
        report = verify_audit_chain(db, page_size=3)  # paginated walk
        assert report["ok"] is True, report
        assert report["checked"] == len(rows)
    finally:
        db.close()


def test_same_transaction_double_audit_chains(client):
    from app.audit_verify import verify_audit_chain
    from app.database import SessionLocal
    from app.services import audit

    login(client, "admin")
    db = SessionLocal()
    try:
        first = audit(db, None, "QA008_TXN_A", "qa008", uuid.uuid4())
        second = audit(db, None, "QA008_TXN_B", "qa008", uuid.uuid4())
        assert first != second
        db.commit()
        rows = [r for r in _audit_rows(db)
                if r.action.startswith("QA008_TXN")]
        assert rows[1].prev_hash == rows[0].entry_hash == first
        assert verify_audit_chain(db)["ok"] is True
    finally:
        db.close()


def test_audit_v2_hash_covers_role_ip_and_timestamp(client):
    from app import models
    from app.audit_verify import verify_audit_chain
    from app.database import SessionLocal
    from app.services import audit

    login(client, "admin")
    db = SessionLocal()
    try:
        audit(db, None, "QA008_V2", "qa008", uuid.uuid4(),
              ip="10.1.2.3")
        db.commit()
        row = (db.query(models.AuditLog)
               .filter_by(action="QA008_V2").one())
        assert row.hash_version == 2
        row_id = row.id
        original = (row.actor_role, row.ip_address, row.created_at)
        for field, value in (("actor_role", "ADMINISTRATOR"),
                             ("ip_address", "10.9.9.9"),
                             ("created_at",
                              original[2] + timedelta(seconds=5))):
            target = db.query(models.AuditLog).filter_by(id=row_id).one()
            setattr(target, field, value)
            db.commit()
            report = verify_audit_chain(db)
            assert report["ok"] is False, (field, report)
            assert report["first_broken"]["id"] == str(row_id)
            assert (report["first_broken"]["reason"]
                    == "ENTRY_HASH_MISMATCH")
            target = db.query(models.AuditLog).filter_by(id=row_id).one()
            (target.actor_role, target.ip_address,
             target.created_at) = original
            db.commit()
        assert verify_audit_chain(db)["ok"] is True
    finally:
        db.close()


def test_legacy_v1_row_still_verifies_and_chain_continues(client):
    from app import models
    from app.audit_verify import compute_entry_hash, verify_audit_chain
    from app.database import SessionLocal
    from app.services import audit

    login(client, "admin")
    db = SessionLocal()
    try:
        head = _audit_rows(db)[-1]
        entity_id = uuid.uuid4()
        entry = compute_entry_hash(head.entry_hash, None, "QA008_V1",
                                   "qa008", entity_id, None,
                                   {"legacy": True})
        db.add(models.AuditLog(
            actor_id=None, actor_role="INSPECTOR", action="QA008_V1",
            entity_type="qa008", entity_id=entity_id, before=None,
            after={"legacy": True}, ip_address="10.0.0.9",
            prev_hash=head.entry_hash, entry_hash=entry, hash_version=1,
            created_at=head.created_at + timedelta(microseconds=1)))
        db.commit()
        assert verify_audit_chain(db)["ok"] is True
        # New v2 appends chain onto the legacy row.
        audit(db, None, "QA008_AFTER_V1", "qa008", uuid.uuid4())
        db.commit()
        rows = _audit_rows(db)
        assert rows[-1].prev_hash == entry
        assert rows[-1].hash_version == 2
        assert verify_audit_chain(db)["ok"] is True
    finally:
        db.close()


def test_duplicate_prev_hash_rejected_by_unique_index(client):
    from app import models
    from app.database import SessionLocal

    login(client, "admin")
    db = SessionLocal()
    try:
        head = _audit_rows(db)[-1]
        db.add(models.AuditLog(
            action="QA008_FORK", entity_type="qa008",
            prev_hash=head.prev_hash, entry_hash="f" * 64,
            hash_version=2,
            created_at=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
    finally:
        db.close()


# -------------------------------------------------------------------- 009
def _request(peer, headers=None):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer) if peer else None,
        headers=headers or {})


def _settings(trusted):
    return SimpleNamespace(trusted_proxies=trusted)


def test_client_ip_untrusted_peer_ignores_forwarded_headers():
    from app.rate_limit import client_ip
    req = _request("203.0.113.9", {"x-forwarded-for": "198.51.100.7",
                                   "x-real-ip": "198.51.100.8"})
    assert client_ip(req, _settings([])) == "203.0.113.9"
    assert client_ip(req, _settings(["10.0.0.0/8"])) == "203.0.113.9"


def test_client_ip_trusted_proxy_uses_real_client():
    from app.rate_limit import client_ip
    trusted = _settings(["172.18.0.0/16"])
    # nginx peer, one client hop.
    req = _request("172.18.0.5", {"x-forwarded-for": "198.51.100.7"})
    assert client_ip(req, trusted) == "198.51.100.7"
    # Client-prepended spoof sits left of the real client: ignored.
    req = _request("172.18.0.5",
                   {"x-forwarded-for": "1.2.3.4, 198.51.100.7"})
    assert client_ip(req, trusted) == "198.51.100.7"
    # Two trusted hops then the client.
    req = _request("172.18.0.5",
                   {"x-forwarded-for":
                    "198.51.100.7, 172.18.0.9, 172.18.0.10"})
    assert client_ip(req, trusted) == "198.51.100.7"
    # Exact-IP trust + X-Real-IP fallback.
    req = _request("10.0.0.2", {"x-real-ip": "198.51.100.7"})
    assert client_ip(req, _settings(["10.0.0.2"])) == "198.51.100.7"
    # No forwarded headers: peer itself.
    assert client_ip(_request("172.18.0.5"), trusted) == "172.18.0.5"
    # Malformed forwarded value: fall back to peer, never spoofed.
    req = _request("172.18.0.5", {"x-forwarded-for": "not-an-ip"})
    assert client_ip(req, trusted) == "172.18.0.5"


def test_rate_limit_buckets_key_on_forwarded_client_ip():
    from starlette.requests import Request

    from app.config import Settings
    from app.rate_limit import buckets_for

    settings = Settings(environ={"TRUSTED_PROXIES": "172.18.0.0/16"})
    scope = {"type": "http", "method": "GET", "path": "/api/v1/machines",
             "headers": [(b"x-forwarded-for", b"198.51.100.7")],
             "client": ("172.18.0.5", 12345), "query_string": b""}
    buckets = buckets_for(Request(scope), settings)
    assert ("global_ip", "global:ip:198.51.100.7",
            settings.rate_limit_global_per_ip) in buckets
    # Same request without trust configured keys on the proxy peer.
    untrusted = Settings(environ={})
    buckets = buckets_for(Request(scope), untrusted)
    assert any(key == "global:ip:172.18.0.5" for _n, key, _l in buckets)


def test_login_limiter_evicts_expired_keys(monkeypatch):
    from app import routers_auth

    monkeypatch.setattr(routers_auth, "_MAX_LOGIN_ATTEMPT_KEYS", 5)
    now = datetime.now(timezone.utc)
    stale = now - timedelta(minutes=5)
    with routers_auth._login_attempts_lock:
        routers_auth._login_attempts.clear()
        for i in range(20):
            routers_auth._login_attempts[f"10.0.0.{i}:user{i}"] = [stale]
    try:
        assert routers_auth._login_rate_limited("10.0.0.99:new", now) \
            is False
        assert len(routers_auth._login_attempts) <= 5
        # Limit still enforced for a hot key.
        for _ in range(routers_auth.settings.login_rate_limit):
            routers_auth._login_rate_limited("10.0.0.1:hot", now)
        assert routers_auth._login_rate_limited("10.0.0.1:hot", now) \
            is True
    finally:
        with routers_auth._login_attempts_lock:
            routers_auth._login_attempts.clear()


# -------------------------------------------------------------------- 013
def test_production_rejects_cors_wildcard():
    from app.config import Settings, validate_production_settings
    prod = {"APP_ENV": "production", "JWT_SECRET": STRONG_SECRET}
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_production_settings(
            Settings(environ={**prod, "CORS_ORIGINS": "*"}))
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_production_settings(
            Settings(environ={**prod,
                              "CORS_ORIGINS": "https://fpa.example.com,*"}))
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_production_settings(
            Settings(environ={**prod, "CORS_ORIGINS": ""}))
    # Explicit origins boot fine; whitespace is trimmed.
    settings = validate_production_settings(Settings(environ={
        **prod, "CORS_ORIGINS": " https://fpa.example.com , "
                                "http://localhost "}))
    assert settings.cors_origins == ["https://fpa.example.com",
                                     "http://localhost"]
    # SEC-FPA-032: wildcard is refused in EVERY environment now
    # (credentialed CORS; a copied dev .env must not boot anywhere).
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_production_settings(Settings(environ={
            "APP_ENV": "development", "JWT_SECRET": STRONG_SECRET,
            "CORS_ORIGINS": "*"}))
