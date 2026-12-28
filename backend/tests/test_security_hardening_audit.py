"""Defensive regressions from the 2026-12-28 security audit."""
import uuid
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app import models
from app.bulk_import import _safe_cell
from app.database import SessionLocal
from app.routers_auth import _revoke_all_sessions
from app.schemas import MachineCreate, RefreshRequest
from app.seed import seed
from app.services import utcnow
from tests.conftest import login


def test_machine_code_rejects_header_injection_characters():
    with pytest.raises(ValidationError):
        MachineCreate(area_id=uuid.uuid4(), code="BAD\r\nX-Injected: 1",
                      name="Bad")
    with pytest.raises(ValidationError):
        MachineCreate(area_id=uuid.uuid4(), code='X"><svg', name="Bad")


def test_refresh_token_input_is_bounded():
    with pytest.raises(ValidationError):
        RefreshRequest(refresh_token="x" * 513)


def test_bulk_error_cell_control_char_formula_is_neutralized():
    assert _safe_cell("\x0b=2+5").startswith("'")
    assert _safe_cell("\x00=2+5").startswith("'")


def test_revoke_all_sessions_invalidates_reset_tokens():
    db = SessionLocal()
    try:
        user = db.query(models.User).filter_by(username="inspector01").one()
        original_version = user.token_version
        row = models.PasswordResetToken(
            user_id=user.id, token_hash="audit-test-hash",
            expires_at=utcnow() + timedelta(minutes=30))
        db.add(row)
        db.commit()
        _revoke_all_sessions(db, user)
        db.commit()
        db.refresh(row)
        assert row.used_at is not None
        user.token_version = original_version
        db.delete(row)
        db.commit()
    finally:
        db.close()


def test_production_seed_refuses_stale_demo_account(monkeypatch):
    db = SessionLocal()
    try:
        admin = db.query(models.User).filter_by(username="admin").one()
        admin.is_active = True
        admin.must_change_password = True
        db.commit()
        monkeypatch.setenv("APP_ENV", "production")
        with pytest.raises(RuntimeError, match="active demo account"):
            seed(db, demo_users=False, demo_placeholders=False)
        db.rollback()
    finally:
        db.close()


def test_machine_create_api_rejects_crlf_code(client):
    admin = login(client, "admin")
    headers = {"Authorization": f"Bearer {admin['access_token']}"}
    db = SessionLocal()
    try:
        area_id = str(db.query(models.ProductionArea).first().id)
    finally:
        db.close()
    r = client.post("/api/v1/machines", headers=headers, json={
        "area_id": area_id, "code": "BAD\r\nX-Injected: 1", "name": "Bad"})
    assert r.status_code == 422, r.text
