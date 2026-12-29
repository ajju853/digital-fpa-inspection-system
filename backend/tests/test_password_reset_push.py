"""FPA-QA-016: password reset end-to-end + push registration/dispatch.

Push assertions are about the SANDBOX sender recording dispatches —
no real FCM/APNs delivery exists or is claimed.
"""
import logging
from datetime import timedelta

import pytest

from tests.conftest import login


@pytest.fixture(autouse=True)
def _clear_reset_attempts():
    from app.routers_auth import _reset_attempts
    _reset_attempts.clear()
    yield
    _reset_attempts.clear()


def _make_user(username="reset.user", email="reset.user@example.com",
               password="OldPassword@1", active=True):
    from app import models
    from app.database import SessionLocal
    from app.security import hash_password
    db = SessionLocal()
    try:
        # Module-scoped DB reset: clear leftovers from earlier tests.
        # Reuse the stale row instead of deleting it: with SQLite
        # foreign_keys=ON, audit/other FK children block user deletion.
        role = db.query(models.Role).filter_by(code="INSPECTOR").first()
        user = db.query(models.User).filter(
            models.User.username == username).first()
        if user is not None:
            db.query(models.PasswordResetToken).filter_by(user_id=user.id).delete()
            db.query(models.PushDispatchLog).filter_by(user_id=user.id).delete()
            db.query(models.Notification).filter_by(user_id=user.id).delete()
            db.query(models.PushDevice).filter_by(user_id=user.id).delete()
            db.query(models.RefreshToken).filter_by(user_id=user.id).delete()
            user.full_name = "Reset User"
            user.email = email
            user.password_hash = hash_password(password)
            user.is_active = active
            user.must_change_password = False
            user.roles = [role]
        else:
            user = models.User(username=username, full_name="Reset User",
                               email=email,
                               password_hash=hash_password(password),
                               is_active=active, must_change_password=False)
            user.roles = [role]
            db.add(user)
        db.commit()
        return user.id
    finally:
        db.close()


def _capture_email(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.routers_auth.send_password_reset_email",
        lambda to, token: sent.append((to, token)) or "console")
    return sent


def test_full_reset_flow_revokes_sessions_and_token_is_single_use(client, monkeypatch):
    from app import models
    from app.database import SessionLocal
    from app.security import hash_token
    _make_user()
    sent = _capture_email(monkeypatch)
    session = login(client, "reset.user", "OldPassword@1",
                    change_password_if_required=False)
    old_access, old_refresh = session["access_token"], session["refresh_token"]
    assert client.get("/api/v1/auth/me",
                      headers={"Authorization": f"Bearer {old_access}"}).status_code == 200

    r = client.post("/api/v1/auth/forgot-password",
                    json={"email": "Reset.User@Example.com"})
    assert r.status_code == 200, r.text
    assert len(sent) == 1 and sent[0][0] == "reset.user@example.com"
    raw_token = sent[0][1]
    db = SessionLocal()
    try:
        row = db.query(models.PasswordResetToken).one()
        assert row.token_hash == hash_token(raw_token)
        assert row.token_hash != raw_token and row.used_at is None
    finally:
        db.close()

    r = client.post("/api/v1/auth/reset-password",
                    json={"token": raw_token, "new_password": "NewPassword@2"})
    assert r.status_code == 200, r.text

    # Reused token rejected with the generic error.
    r = client.post("/api/v1/auth/reset-password",
                    json={"token": raw_token, "new_password": "Another@3456"})
    assert r.status_code == 422
    # Old access token revoked immediately (token_version), old refresh
    # family revoked, old password dead, new password works.
    assert client.get("/api/v1/auth/me",
                      headers={"Authorization": f"Bearer {old_access}"}).status_code == 401
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": old_refresh}).status_code == 401
    assert client.post("/api/v1/auth/login", json={
        "username": "reset.user", "password": "OldPassword@1"}).status_code == 401
    fresh = login(client, "reset.user", "NewPassword@2",
                  change_password_if_required=False)
    assert client.get("/api/v1/auth/me", headers={
        "Authorization": f"Bearer {fresh['access_token']}"}).status_code == 200


def test_forgot_password_no_user_enumeration(client, monkeypatch):
    from app import models
    from app.database import SessionLocal
    _make_user()
    _make_user("inactive.user", "inactive@example.com", active=False)
    sent = _capture_email(monkeypatch)
    responses = [
        client.post("/api/v1/auth/forgot-password", json={"email": e})
        for e in ("reset.user@example.com", "nobody@example.com",
                  "inactive@example.com", "not-an-email")]
    assert {r.status_code for r in responses} == {200}
    assert len({r.text for r in responses}) == 1  # byte-identical body
    assert [to for to, _ in sent] == ["reset.user@example.com"]
    db = SessionLocal()
    try:
        assert db.query(models.PasswordResetToken).count() == 1
    finally:
        db.close()


def test_expired_and_superseded_tokens_rejected(client, monkeypatch):
    from app import models
    from app.database import SessionLocal
    from app.security import hash_token
    from app.services import utcnow
    user_id = _make_user()
    sent = _capture_email(monkeypatch)
    # Expired token row (raw value known to the test only).
    db = SessionLocal()
    try:
        db.add(models.PasswordResetToken(
            user_id=user_id, token_hash=hash_token("expired-raw-token-value"),
            expires_at=utcnow() - timedelta(minutes=1)))
        db.commit()
    finally:
        db.close()
    r = client.post("/api/v1/auth/reset-password", json={
        "token": "expired-raw-token-value", "new_password": "NewPassword@2"})
    assert r.status_code == 422
    # Unknown token: identical generic error shape.
    r2 = client.post("/api/v1/auth/reset-password", json={
        "token": "totally-unknown-token", "new_password": "NewPassword@2"})
    assert r2.status_code == 422
    assert r.json()["error"]["message"] == r2.json()["error"]["message"]
    # A second request supersedes the first token.
    client.post("/api/v1/auth/forgot-password",
                json={"email": "reset.user@example.com"})
    client.post("/api/v1/auth/forgot-password",
                json={"email": "reset.user@example.com"})
    first, second = sent[0][1], sent[1][1]
    assert client.post("/api/v1/auth/reset-password", json={
        "token": first, "new_password": "NewPassword@2"}).status_code == 422
    assert client.post("/api/v1/auth/reset-password", json={
        "token": second, "new_password": "NewPassword@2"}).status_code == 200


def test_forgot_password_rate_limited(client, monkeypatch):
    _make_user()
    _capture_email(monkeypatch)
    monkeypatch.setenv("PASSWORD_RESET_RATE_LIMIT_PER_EMAIL", "2")
    monkeypatch.setenv("PASSWORD_RESET_RATE_LIMIT_PER_IP", "100")
    for _ in range(2):
        assert client.post("/api/v1/auth/forgot-password", json={
            "email": "reset.user@example.com"}).status_code == 200
    r = client.post("/api/v1/auth/forgot-password",
                    json={"email": "reset.user@example.com"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"


def test_email_delivery_modes_never_log_token_in_production(caplog, monkeypatch):
    from app.email_delivery import send_password_reset_email
    token = "super-secret-raw-token"
    with caplog.at_level(logging.WARNING, logger="fpa.email"):
        assert send_password_reset_email(
            "a@example.com", token, env={"APP_ENV": "development"}) == "console"
    assert token in caplog.text  # dev console stub only
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="fpa.email"):
        assert send_password_reset_email(
            "a@example.com", token, env={"APP_ENV": "production"}) == "not_configured"
    assert token not in caplog.text
    # SMTP path: fake transport, token goes in the message, not the log.
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"], sent["port"] = host, port

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent["tls"] = True

        def login(self, u, p):
            sent["login"] = u

        def send_message(self, msg):
            sent["msg"] = msg

    monkeypatch.setattr("app.email_delivery.smtplib.SMTP", FakeSMTP)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="fpa.email"):
        mode = send_password_reset_email("a@example.com", token, env={
            "APP_ENV": "production", "SMTP_HOST": "mail.example.com",
            "SMTP_USERNAME": "fpa", "SMTP_PASSWORD": "x",
            "SMTP_FROM": "fpa@example.com"})
    assert mode == "smtp" and sent["tls"] and sent["login"] == "fpa"
    assert token in sent["msg"].get_content()
    assert token not in caplog.text


def test_push_registration_update_unregister(client):
    from app import models
    from app.database import SessionLocal
    _make_user()
    session = login(client, "reset.user", "OldPassword@1",
                    change_password_if_required=False)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    for token_value in ("device-token-aaaa", "device-token-bbbb"):
        r = client.post("/api/v1/devices/push-token", headers=headers, json={
            "device_id": "tablet-1", "push_token": token_value,
            "platform": "android"})
        assert r.status_code == 200, r.text
        assert "sandbox" in r.json()["message"]
    db = SessionLocal()
    try:
        rows = db.query(models.PushDevice).all()
        assert len(rows) == 1  # same device updated, not duplicated
        assert rows[0].push_token == "device-token-bbbb" and rows[0].is_active
    finally:
        db.close()
    r = client.post("/api/v1/devices/push-token/unregister", headers=headers,
                    json={"device_id": "tablet-1"})
    assert r.status_code == 200
    # Idempotent for unknown devices.
    assert client.post("/api/v1/devices/push-token/unregister",
                       headers=headers,
                       json={"device_id": "nope"}).status_code == 200
    db = SessionLocal()
    try:
        assert db.query(models.PushDevice).one().is_active is False
    finally:
        db.close()
    # Unauthenticated registration is rejected.
    assert client.post("/api/v1/devices/push-token", json={
        "device_id": "x", "push_token": "device-token-cccc"}).status_code == 401


def test_sandbox_dispatch_recording_and_no_device(client, monkeypatch):
    from app import models
    from app.database import SessionLocal
    from app.services import notify
    user_id = _make_user()
    other_id = _make_user("nodevice.user", "nodevice@example.com")
    session = login(client, "reset.user", "OldPassword@1",
                    change_password_if_required=False)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    assert client.post("/api/v1/devices/push-token", headers=headers, json={
        "device_id": "tablet-1", "push_token": "device-token-aaaa",
        "platform": "android"}).status_code == 200

    db = SessionLocal()
    try:
        n = notify(db, user_id, "TEST", "Title", "Body")
        n2 = notify(db, other_id, "TEST", "Title", "Body")
        db.commit()
        assert n.push_status == "SENT_SANDBOX" and n.push_attempts == 1
        assert n2.push_status == "NOT_REQUIRED" and n2.push_attempts == 0
        logs = db.query(models.PushDispatchLog).all()
        assert len(logs) == 1
        assert logs[0].provider == "sandbox"
        assert logs[0].status == "SENT_SANDBOX"
        assert logs[0].notification_id == n.id
        assert "no FCM/APNs" in logs[0].detail
    finally:
        db.close()

    # Selecting an unimplemented real provider fails loudly, recorded.
    monkeypatch.setenv("PUSH_PROVIDER", "fcm")
    db = SessionLocal()
    try:
        n3 = notify(db, user_id, "TEST", "Title", "Body")
        db.commit()
        assert n3.push_status == "FAILED"
        log = (db.query(models.PushDispatchLog)
               .filter_by(notification_id=n3.id).one())
        assert log.provider == "fcm" and log.status == "FAILED"
    finally:
        db.close()


def test_change_password_revokes_access_token(client):
    _make_user()
    session = login(client, "reset.user", "OldPassword@1",
                    change_password_if_required=False)
    headers = {"Authorization": f"Bearer {session['access_token']}"}
    r = client.post("/api/v1/auth/change-password", headers=headers, json={
        "current_password": "OldPassword@1", "new_password": "Changed@1234"})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
