"""Regression tests for audit defects DEF-001/002/005/009.

DEF-001 gauge calibration expiry judged on the Asia/Kolkata (plant)
        date, not UTC: a gauge due yesterday IST is EXPIRED during
        Shift C 00:00-05:30 IST even though UTC is still yesterday.
DEF-002 an NG checkpoint needs a READY CHECKPOINT photo at submit
        regardless of the checkpoint's photo_required flag (NG
        remark + photo are both mandatory).
DEF-005 golden-sample four-eyes: the uploader cannot approve their
        own sample; a different Quality user must approve.
DEF-009 reset_rate_limits() also clears the login-attempt buckets.
"""
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app import models
from app.database import SessionLocal
from app.deps import ApiError
from tests.conftest import auth
from tests.test_e2e_flow2_ng_incomplete_review import _attach_checkpoint_photo
from tests.test_e2e_lifecycle import _complete, _detail, _draft, _submit
from tests.test_golden_samples import _part, _qm2, _upload

IST = ZoneInfo("Asia/Kolkata")


# ---------------- DEF-001: IST calibration date ----------------

def test_def001_today_ist_shift_c_boundary():
    from app.gauge_service import today_ist

    # 00:30 IST on 2 Jan is still 1 Jan in UTC (19:00 UTC 1 Jan):
    # the plant date must already be 2 Jan.
    assert today_ist(datetime(2026, 1, 2, 0, 30, tzinfo=IST)) == date(2026, 1, 2)
    assert today_ist(datetime(2026, 1, 1, 19, 0,
                              tzinfo=timezone.utc)) == date(2026, 1, 2)
    # 05:29 IST (23:59 UTC previous day) is the last UTC-lag minute.
    assert today_ist(datetime(2026, 1, 2, 5, 29, tzinfo=IST)) == date(2026, 1, 2)
    # Late evening IST is the same date in both zones.
    assert today_ist(datetime(2026, 1, 1, 23, 30, tzinfo=IST)) == date(2026, 1, 1)


def test_def001_gauge_expired_during_shift_c_blocks():
    from app.gauge_models import Gauge
    from app.gauge_service import (calibration_status, today_ist,
                                   validate_gauge_for_checkpoint)

    gauge = Gauge(code="DEF001-G", name="DEF-001 gauge",
                  gauge_type="Micrometer", is_active=True,
                  calibration_due_date=date(2026, 1, 1))
    # Valid through the due date inclusive (IST).
    assert calibration_status(
        gauge, as_of=today_ist(datetime(2026, 1, 1, 23, 59, tzinfo=IST))
    ) == "VALID"
    # 00:30 IST next day (Shift C): expired, even though UTC date is
    # still the due date. This is the exact window the UTC bug missed.
    shift_c = today_ist(datetime(2026, 1, 2, 0, 30, tzinfo=IST))
    assert calibration_status(gauge, as_of=shift_c) == "EXPIRED"
    with pytest.raises(ApiError) as exc:
        validate_gauge_for_checkpoint(gauge, {}, as_of=shift_c)
    assert exc.value.status_code == 422
    assert exc.value.code == "CALIBRATION_EXPIRED"


def test_def001_shop_floor_expired_section_uses_ist_date(client, tokens,
                                                          monkeypatch):
    from app import shop_floor
    from app.gauge_models import Gauge

    code = f"DEF001-{uuid.uuid4().hex[:8].upper()}"
    db = SessionLocal()
    try:
        db.add(Gauge(code=code, name="DEF-001 shop floor gauge",
                     gauge_type="Micrometer", is_active=True,
                     calibration_due_date=date(2026, 1, 1)))
        db.commit()
        # Freeze the plant date at 2 Jan IST (00:30 IST Shift C, when
        # UTC is still 1 Jan): the gauge must already show expired.
        monkeypatch.setattr(shop_floor, "today_ist", lambda: date(2026, 1, 2))
        section = shop_floor._expired_gauge_section(db)
    finally:
        db.close()
    item = next((i for i in section["items"] if i["gauge_code"] == code),
                None)
    assert item is not None, section
    assert item["days_overdue"] == 1


# ---------------- DEF-002: NG photo mandatory at submit ----------------

def test_def002_ng_without_photo_blocked_even_if_photo_not_required(
        client, tokens):
    insp = _draft(client, tokens, "MLD-01")
    version = _complete(client, tokens, insp, ng_code="CP-04",
                        ng_remark="DEMO: flash on parting line",
                        ng_photo=False)
    # Explicitly pin photo_required=False on the NG checkpoint snapshot:
    # the NG-photo rule must not depend on that flag.
    db = SessionLocal()
    try:
        row = db.query(models.Inspection).filter_by(
            id=uuid.UUID(insp["id"])).first()
        for r in row.checkpoint_results:
            if r.checkpoint.code == "CP-04":
                snap = dict(r.snapshot or {})
                snap["photo_required"] = False
                r.snapshot = snap
        db.commit()
    finally:
        db.close()

    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    missing = resp.json()["error"]["details"]["missing"]
    assert "checkpoint_photo:CP-04" in missing, missing
    # Blocked submit has no side effects.
    after = _detail(client, tokens, insp["id"], user="inspector01")
    assert after["status"] == "DRAFT"
    assert not after["inspection_number"]

    # Attaching the READY CHECKPOINT photo unblocks the same draft.
    _attach_checkpoint_photo(client, tokens, insp, "CP-04")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "REJECTED"


def test_def002_approve_gate_mirrors_ng_photo_rule(client, tokens):
    """Defense in depth: a legacy/imported NG record that reached
    review without checkpoint photo evidence is not approvable."""
    from app.routers_inspections import _approval_missing, _load_inspection

    insp = _draft(client, tokens, "MLD-02")
    _complete(client, tokens, insp, ng_code="CP-05",
              ng_remark="DEMO: sink mark", ng_photo=False)
    db = SessionLocal()
    try:
        loaded = _load_inspection(db, uuid.UUID(insp["id"]))
        assert "checkpoint_photo:CP-05" in _approval_missing(db, loaded)
    finally:
        db.close()


# ---------------- DEF-005: golden-sample four-eyes ----------------

def test_def005_uploader_cannot_self_approve_golden_sample(client, tokens):
    part = _part(client, tokens)
    # Golden manage is QM-only: QE cannot even upload.
    assert _upload(client, tokens, "qe01", part).status_code == 403
    draft = _upload(client, tokens, "qm01", part).json()
    resp = client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=auth(tokens, "qm01"), json={})
    assert resp.status_code == 403, resp.text
    assert "Four-eyes" in resp.json()["error"]["message"]
    # Still a draft, not approved/superseded as a side effect.
    fetched = client.get(f"/api/v1/golden-samples/{draft['id']}",
                         headers=auth(tokens, "qe01")).json()
    assert fetched["status"] == "DRAFT"
    assert fetched["approved_by"] is None
    # A different Quality Manager can approve.
    resp = client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=_qm2(client, tokens), json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "APPROVED"
    assert resp.json()["approved_by"] != resp.json()["created_by"]


def test_def005_qm_uploader_also_cannot_self_approve(client, tokens):
    part = _part(client, tokens)
    draft = _upload(client, tokens, "qm01", part, view="Back").json()
    resp = client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=auth(tokens, "qm01"), json={})
    assert resp.status_code == 403, resp.text
    resp = client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=_qm2(client, tokens), json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["approved_by"] != resp.json()["created_by"]


# ---------------- DEF-009: reset clears login attempts ----------------

def test_def009_reset_rate_limits_clears_login_attempts(client, tokens):
    from app import routers_auth
    from app.rate_limit import limiter, reset_rate_limits

    with routers_auth._login_attempts_lock:
        routers_auth._login_attempts["10.0.0.1:def009"] = [
            datetime.now(timezone.utc)]
    limiter.acquire([("global_ip", "global:ip:10.0.0.1", 100)], 60)
    reset_rate_limits()
    with routers_auth._login_attempts_lock:
        assert routers_auth._login_attempts == {}
    assert limiter._hits == {}
