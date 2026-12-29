"""Outbox/sweep poison + bounds hardening regressions.

- Patrol dispatch: a row whose relevance/recipient PRE-CHECK raises
  counts as one capped attempt and never blocks later rows (before:
  pre-checks ran outside the savepoint/try, so one poison row aborted
  every batch and head-of-line blocked the outbox forever).
- SQM SCAR-overdue sweep: poison rows roll back only themselves,
  attempts cap at FAILED (before: uncapped PENDING retry on every
  sweep/lazy list read, partial notifications kept).
- Push dispatch: fan-out capped per notification however many
  devices a user registered.
Synthetic data only, temp DB via conftest.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.test_containment_quarantine_phase2 import fresh
from tests.test_patrol_group_d import _outbox_row, _outbox_state, make_slot
from tests.test_repeat_defect_warning_change_trigger import _db


def test_patrol_precheck_poison_does_not_block_batch(
        client, tokens, monkeypatch):
    machine_id, _p, _r, _a = fresh("OHPRC")
    now = datetime.now(timezone.utc)
    poison_slot = make_slot(machine_id, now - timedelta(minutes=30))
    good_slot = make_slot(machine_id, now - timedelta(minutes=20))
    poison_id = _outbox_row(poison_slot, role="POISON_ROLE_X",
                            created=now - timedelta(minutes=10))
    good_id = _outbox_row(good_slot, created=now - timedelta(minutes=5))

    from app import patrol_service as svc
    real_count = svc._role_recipient_count

    def exploding(db, role):
        if role == "POISON_ROLE_X":
            raise RuntimeError("precheck poison")
        return real_count(db, role)

    monkeypatch.setattr(svc, "_role_recipient_count", exploding)
    for _ in range(svc.MAX_OUTBOX_ATTEMPTS + 2):
        db = _db()
        try:
            svc.dispatch_outbox(db)
            db.commit()
        finally:
            db.close()
    assert _outbox_state(good_id)[0] == "SENT"
    status, attempts, error, sent_at = _outbox_state(poison_id)
    assert status == "FAILED"
    assert attempts == svc.MAX_OUTBOX_ATTEMPTS
    assert "precheck poison" in error and sent_at is None


def test_push_dispatch_caps_device_fanout(client, tokens):
    from app import models
    from app.push_dispatch import (MAX_PUSH_DEVICES_PER_NOTIFICATION,
                                   dispatch_notification)
    tag = uuid.uuid4().hex[:8]
    db = _db()
    try:
        user = models.User(username=f"ohpush{tag}", full_name="OH Push",
                           password_hash="x", is_active=True)
        db.add(user)
        db.flush()
        for i in range(MAX_PUSH_DEVICES_PER_NOTIFICATION + 15):
            db.add(models.PushDevice(
                user_id=user.id, device_id=f"dev-{tag}-{i}",
                push_token="t", platform="android", is_active=True))
        note = models.Notification(
            user_id=user.id, type="TEST", title="t", body="b",
            dedupe_key=f"oh-push:{tag}", push_status="PENDING")
        db.add(note)
        db.flush()
        attempts = dispatch_notification(db, note)
        db.commit()
        assert attempts == MAX_PUSH_DEVICES_PER_NOTIFICATION
        assert note.push_attempts == MAX_PUSH_DEVICES_PER_NOTIFICATION
        logs = (db.query(models.PushDispatchLog)
                .filter_by(notification_id=note.id).count())
        assert logs == MAX_PUSH_DEVICES_PER_NOTIFICATION
    finally:
        db.close()


def test_sqm_sweep_poison_caps_and_rolls_back(
        client, tokens, monkeypatch):
    _m, part_id, _r, _a = fresh("OHSCAR")
    from app import models, sqm_models as sm, sqm_service as svc
    from app import ncr_models as nm
    tag = uuid.uuid4().hex[:8]
    db = _db()
    try:
        owner = db.query(models.User).first()
        record = nm.NcrRecord(
            ncr_number=f"OH-{tag}", client_event_id=f"oh-{tag}",
            part_id=part_id, problem_statement="overdue scar",
            owner_id=owner.id, created_by=owner.id,
            ncr_kind="SUPPLIER_SCAR", status="OPEN",
            supplier_response_due_at=(
                datetime.now(timezone.utc) - timedelta(days=2)))
        db.add(record)
        db.commit()
        record_id = record.id
    finally:
        db.close()

    real_notify = svc.notify

    def flaky(db, recipient_id, type_, title, body, entity_type=None,
              entity_id=None, dedupe_key=None):
        if entity_id == record_id:
            db.add(models.Notification(
                user_id=recipient_id, type=type_, title="partial",
                body="partial", dedupe_key=f"{dedupe_key}:partial"))
            db.flush()
            raise RuntimeError("sqm poison dispatch")
        return real_notify(db, recipient_id, type_, title, body,
                           entity_type=entity_type, entity_id=entity_id,
                           dedupe_key=dedupe_key)

    monkeypatch.setattr(svc, "notify", flaky)
    for _ in range(svc.SQM_OUTBOX_MAX_ATTEMPTS + 2):
        db = _db()
        try:
            svc.sweep_scar_overdue(db)
            db.commit()
        finally:
            db.close()
    db = _db()
    try:
        rows = (db.query(sm.SqmNotificationOutbox)
                .filter_by(ncr_id=record_id).all())
        assert len(rows) == 2  # QE + QM, deduped across sweeps
        assert all(r.status == "FAILED" for r in rows)
        assert all(r.attempts == svc.SQM_OUTBOX_MAX_ATTEMPTS
                   for r in rows)
        partial = (db.query(models.Notification)
                   .filter(models.Notification.dedupe_key.like(
                       f"%{record_id}%:partial")).count())
        assert partial == 0  # savepoint rolled partial work back
    finally:
        db.close()
