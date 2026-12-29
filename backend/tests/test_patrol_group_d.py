"""GROUP D patrol hardening.

Idle/off/maintenance/excluded after generation auto-cancels (never
MISSED), interval change reconciles without overlap, outbox poison
rows cap at FAILED without blocking later rows, dispatch savepoint
rollback, running_since NULL fail-closed, no-recipient alerts never
SENT, grace/reminder config snapshot, shift-overlap + area/machine
existence validation, COMPLETED_NG only on final verdict, missed
counts one scope everywhere, my_due and sync date-bounded.
Synthetic data only, temp DB via conftest.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_containment_quarantine_phase2 import fresh
from tests.test_patrol_changeover_phase4 import (
    backdate_running, board_machine, due_slot, set_running)
from tests.test_repeat_defect_warning_change_trigger import _db

DEMO_SHIFTS = [
    {"name": "Shift A", "start": "06:00", "end": "14:00"},
    {"name": "Shift B", "start": "14:00", "end": "22:00"},
    {"name": "Shift C", "start": "22:00", "end": "06:00"},
]


def put_config(client, tokens, body):
    return client.put("/api/v1/patrol/config",
                      headers=auth(tokens, "qm01"), json=body)


def restore_config(client, tokens):
    r = put_config(client, tokens, {
        "interval_minutes": 120, "grace_minutes": 20,
        "reminder_before_minutes": 15, "shifts": DEMO_SHIFTS,
        "enabled_area_ids": [], "excluded_machine_ids": []})
    assert r.status_code == 200, r.text
    return r


def slots_for(machine_id):
    db = _db()
    try:
        from app import patrol_models as pm
        rows = (db.query(pm.PatrolSchedule)
                .filter_by(machine_id=machine_id)
                .order_by(pm.PatrolSchedule.window_start).all())
        return [(r.id, r.status, r.window_start, r.window_end,
                 r.grace_end, r.skip_reason) for r in rows]
    finally:
        db.close()


def make_slot(machine_id, window_start, status="DUE", hours=2,
              grace_minutes=20):
    db = _db()
    try:
        from app import models, patrol_models as pm
        machine = db.get(models.Machine, machine_id)
        slot = pm.PatrolSchedule(
            machine_id=machine.id, area_id=machine.area_id,
            shift_name="Shift A", window_start=window_start,
            window_end=window_start + timedelta(hours=hours),
            grace_end=window_start + timedelta(
                hours=hours, minutes=grace_minutes),
            status=status, version=1)
        db.add(slot)
        db.commit()
        return slot.id
    finally:
        db.close()


def sync(now=None, dispatch=False):
    db = _db()
    try:
        from app import patrol_service as svc
        stats = svc.sync_patrol_slots(
            db, now_utc=now, force=True, source="test-group-d",
            dispatch=dispatch)
        db.commit()
        return stats
    finally:
        db.close()


# ---- 1. idle/off/maintenance/excluded after generation ----

def test_idle_off_maintenance_cancel_not_missed_and_revive(
        client, tokens):
    for tag, status in (("GDIDLE", "IDLE"), ("GDOFF", "OFF"),
                        ("GDMAINT", "MAINTENANCE")):
        machine_id, _p, _r, _a = fresh(tag)
        assert set_running(client, tokens, "qe01",
                           machine_id).status_code == 200
        backdate_running(machine_id, hours=1)
        slot = due_slot(client, tokens, machine_id)
        r = set_running(client, tokens, "qe01", machine_id, status)
        assert r.status_code == 200, r.text
        assert r.json()["cancelled_slots"] >= 1
        rows = slots_for(machine_id)
        assert rows and all(s == "SKIPPED" for _i, s, *_ in rows), rows
        assert all((reason or "").startswith("auto_cancelled:")
                   for *_x, reason in rows)
        # Well past every grace deadline: still never MISSED, and no
        # missed alert was ever queued for the cancelled slot.
        grace_end = datetime.fromisoformat(
            slot["grace_end"].replace("Z", "+00:00"))
        sync(now=grace_end + timedelta(hours=3))
        assert all(s == "SKIPPED" for _i, s, *_ in slots_for(machine_id))
        db = _db()
        try:
            from app import patrol_models as pm
            assert db.query(pm.PatrolNotificationOutbox).filter_by(
                slot_id=uuid.UUID(slot["id"]), kind="MISSED").count() == 0
        finally:
            db.close()
        # Running again revives the auto-cancelled current window.
        assert set_running(client, tokens, "qe01",
                           machine_id).status_code == 200
        _board, row = board_machine(client, tokens, machine_id)
        assert any(s["status"] in ("DUE", "UPCOMING")
                   for s in row["slots"]), row


def test_excluded_and_area_disabled_cancel_not_missed(client, tokens):
    machine_id, _p, _r, area_id = fresh("GDEXCL")
    try:
        assert set_running(client, tokens, "qe01",
                           machine_id).status_code == 200
        due_slot(client, tokens, machine_id)
        r = put_config(client, tokens,
                       {"excluded_machine_ids": [str(machine_id)]})
        assert r.status_code == 200, r.text
        assert all(s == "SKIPPED" for _i, s, *_ in slots_for(machine_id))
        # Un-exclude: revived.
        restore_config(client, tokens)
        _b, row = board_machine(client, tokens, machine_id)
        assert any(s["status"] == "DUE" for s in row["slots"])
        # Enable only a different area: this machine's area disabled.
        db = _db()
        try:
            from app import models
            other = (db.query(models.ProductionArea)
                     .filter(models.ProductionArea.id != area_id)
                     .first())
            other_id = other.id
        finally:
            db.close()
        r = put_config(client, tokens,
                       {"enabled_area_ids": [str(other_id)]})
        assert r.status_code == 200, r.text
        open_rows = [s for _i, s, *_ in slots_for(machine_id)
                     if s in ("UPCOMING", "DUE")]
        assert open_rows == []
        assert not any(s == "MISSED"
                       for _i, s, *_ in slots_for(machine_id))
    finally:
        restore_config(client, tokens)


# ---- 2. interval change: no overlap ----

def test_interval_change_reconciles_without_overlap(client, tokens):
    machine_id, _p, _r, _a = fresh("GDINT")
    try:
        assert set_running(client, tokens, "qe01",
                           machine_id).status_code == 200
        backdate_running(machine_id, hours=5)
        due_slot(client, tokens, machine_id)
        r = put_config(client, tokens, {"interval_minutes": 60})
        assert r.status_code == 200, r.text
        sync()
        rows = [(s, ws, we) for _i, s, ws, we, _g, _r
                in slots_for(machine_id)
                if s in ("UPCOMING", "DUE", "IN_PROGRESS")]
        assert rows, "expected reconciled 60-min slots"
        for status, ws, we in rows:
            assert (we - ws) <= timedelta(minutes=60), (status, ws, we)
        ordered = sorted(rows, key=lambda x: x[1])
        for (_s1, _ws1, we1), (_s2, ws2, _we2) in zip(
                ordered, ordered[1:]):
            assert we1 <= ws2, f"overlapping open slots {ordered}"
    finally:
        restore_config(client, tokens)


# ---- 3/4/6. outbox poison, savepoint, no recipients, ordering ----

def _outbox_row(slot_id, kind="DUE", role="INSPECTOR", created=None):
    db = _db()
    try:
        from app import patrol_models as pm
        row = pm.PatrolNotificationOutbox(
            dedupe_key=f"patrol:{slot_id}:{kind}:{role}:{uuid.uuid4().hex[:8]}",
            slot_id=slot_id, kind=kind, target_role=role,
            title="t", body="b", status="PENDING")
        if created is not None:
            row.created_at = created
            row.updated_at = created
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def _outbox_state(row_id):
    db = _db()
    try:
        from app import patrol_models as pm
        row = db.get(pm.PatrolNotificationOutbox, row_id)
        return row.status, row.attempts, row.last_error, row.sent_at
    finally:
        db.close()


def test_outbox_poison_savepoint_ordering_and_max_attempts(
        client, tokens, monkeypatch):
    machine_id, _p, _r, _a = fresh("GDOUT")
    now = datetime.now(timezone.utc)
    poison_slot = make_slot(machine_id, now - timedelta(minutes=30))
    good_slot = make_slot(machine_id, now - timedelta(minutes=20))
    poison_id = _outbox_row(poison_slot,
                            created=now - timedelta(minutes=10))
    good_id = _outbox_row(good_slot, created=now - timedelta(minutes=5))

    from app import models, patrol_service as svc
    real_notify = svc.notify_role

    def flaky(db, role, type_, title, body, entity_type=None,
              entity_id=None, dedupe_prefix=None, **kw):
        if entity_id == poison_slot:
            # Partial work, then blow up: savepoint must undo this.
            user = db.query(models.User).first()
            db.add(models.Notification(
                user_id=user.id, type=type_, title="partial",
                body="partial", dedupe_key=f"{dedupe_prefix}:partial"))
            db.flush()
            raise RuntimeError("poison dispatch")
        return real_notify(db, role, type_, title, body,
                           entity_type=entity_type, entity_id=entity_id,
                           dedupe_prefix=dedupe_prefix, **kw)

    monkeypatch.setattr(svc, "notify_role", flaky)
    db = _db()
    try:
        sent = svc.dispatch_outbox(db)
        db.commit()
    finally:
        db.close()
    # Poison (older) did not block the later good row.
    assert sent >= 1
    assert _outbox_state(good_id)[0] == "SENT"
    status, attempts, error, _sent_at = _outbox_state(poison_id)
    assert (status, attempts) == ("PENDING", 1)
    assert "poison dispatch" in error
    # Partial notification from the poison row was rolled back.
    db = _db()
    try:
        partial = (db.query(models.Notification)
                   .filter(models.Notification.dedupe_key.like(
                       f"%{poison_slot}%:partial")).count())
        assert partial == 0
    finally:
        db.close()
    # Retries cap out at FAILED; terminal rows are not retried.
    for _ in range(svc.MAX_OUTBOX_ATTEMPTS + 2):
        db = _db()
        try:
            svc.dispatch_outbox(db)
            db.commit()
        finally:
            db.close()
    status, attempts, _e, sent_at = _outbox_state(poison_id)
    assert status == "FAILED"
    assert attempts == svc.MAX_OUTBOX_ATTEMPTS
    assert sent_at is None


def test_outbox_no_recipients_never_sent(client, tokens):
    machine_id, _p, _r, _a = fresh("GDNORCPT")
    slot_id = make_slot(machine_id,
                        datetime.now(timezone.utc)
                        - timedelta(minutes=10))
    row_id = _outbox_row(slot_id, role="NO_SUCH_ROLE_XYZ")
    from app import patrol_service as svc
    for _ in range(svc.MAX_OUTBOX_ATTEMPTS + 1):
        db = _db()
        try:
            svc.dispatch_outbox(db)
            db.commit()
        finally:
            db.close()
        status, _a2, error, sent_at = _outbox_state(row_id)
        assert status != "SENT" and sent_at is None
    status, attempts, error, _s = _outbox_state(row_id)
    assert status == "FAILED"
    assert attempts == svc.MAX_OUTBOX_ATTEMPTS
    assert "no_recipients" in error


def test_outbox_stale_alert_for_cancelled_slot_not_sent(client, tokens):
    machine_id, _p, _r, _a = fresh("GDSTALE")
    slot_id = make_slot(machine_id,
                        datetime.now(timezone.utc)
                        - timedelta(minutes=10), status="SKIPPED")
    row_id = _outbox_row(slot_id)
    from app import patrol_service as svc
    db = _db()
    try:
        svc.dispatch_outbox(db)
        db.commit()
    finally:
        db.close()
    status, _attempts, error, sent_at = _outbox_state(row_id)
    assert status == "FAILED" and sent_at is None
    assert "slot_no_longer_open" in error


# ---- 5. running_since NULL fail-closed ----

def test_running_since_null_no_retro_missed(client, tokens):
    machine_id, _p, _r, _a = fresh("GDNULL")
    db = _db()
    try:
        from app import patrol_models as pm
        db.add(pm.MachineRunningState(
            machine_id=machine_id, status="RUNNING",
            running_since=None))
        db.commit()
    finally:
        db.close()
    now = datetime.now(timezone.utc)
    sync(now=now)
    rows = slots_for(machine_id)
    assert rows, "current window should still be generated"
    for _i, status, _ws, we, _g, _r in rows:
        assert we.replace(tzinfo=timezone.utc) > now, rows
        assert status in ("DUE", "UPCOMING"), rows


# ---- 7. grace/reminder snapshot ----

def test_config_grace_reminder_snapshot_for_existing_slot(
        client, tokens):
    machine_id, _p, _r, _a = fresh("GDSNAP")
    try:
        assert set_running(client, tokens, "qe01",
                           machine_id).status_code == 200
        slot = due_slot(client, tokens, machine_id)
        slot_id = uuid.UUID(slot["id"])
        window_end = datetime.fromisoformat(
            slot["window_end"].replace("Z", "+00:00"))
        grace_end = datetime.fromisoformat(
            slot["grace_end"].replace("Z", "+00:00"))
        assert grace_end - window_end == timedelta(minutes=20)
        # Shrink grace/reminder: existing slot keeps its snapshot.
        r = put_config(client, tokens, {"grace_minutes": 5,
                                        "reminder_before_minutes": 1})
        assert r.status_code == 200, r.text
        rows = {i: (s, g) for i, s, _ws, _we, g, _r
                in slots_for(machine_id)}
        assert rows[slot_id][1].replace(
            tzinfo=timezone.utc) == grace_end
        # Reminder fires on the OLD 15-min snapshot (at end-10 the
        # new 1-min reminder would not fire yet).
        sync(now=window_end - timedelta(minutes=10))
        db = _db()
        try:
            from app import patrol_models as pm
            assert db.query(pm.PatrolNotificationOutbox).filter_by(
                slot_id=slot_id, kind="REMINDER").count() == 1
        finally:
            db.close()
        # Past the NEW grace (end+10) but inside the OLD grace
        # (end+20): not MISSED.
        sync(now=window_end + timedelta(minutes=10))
        rows = {i: s for i, s, *_ in slots_for(machine_id)}
        assert rows[slot_id] == "DUE"
    finally:
        restore_config(client, tokens)


# ---- 8. shift overlap + area/machine existence ----

def test_config_shift_overlap_and_existence_validation(client, tokens):
    try:
        overlapping = [
            {"name": "A", "start": "06:00", "end": "14:00"},
            {"name": "B", "start": "13:00", "end": "22:00"}]
        r = put_config(client, tokens, {"shifts": overlapping})
        assert r.status_code == 422, r.text
        overnight_overlap = [
            {"name": "C", "start": "22:00", "end": "06:00"},
            {"name": "D", "start": "05:00", "end": "07:00"}]
        r = put_config(client, tokens, {"shifts": overnight_overlap})
        assert r.status_code == 422, r.text
        # Adjacent (end == start) is fine.
        r = put_config(client, tokens, {"shifts": DEMO_SHIFTS})
        assert r.status_code == 200, r.text
        unknown = str(uuid.uuid4())
        r = put_config(client, tokens, {"enabled_area_ids": [unknown]})
        assert r.status_code == 422, r.text
        r = put_config(client, tokens,
                       {"excluded_machine_ids": [unknown]})
        assert r.status_code == 422, r.text
        machine_id, _p, _r, area_id = fresh("GDVAL")
        r = put_config(client, tokens, {
            "enabled_area_ids": [str(area_id), str(area_id)],
            "excluded_machine_ids": [str(machine_id),
                                     str(machine_id)]})
        assert r.status_code == 200, r.text
        assert r.json()["enabled_area_ids"] == [str(area_id)]
        assert r.json()["excluded_machine_ids"] == [str(machine_id)]
    finally:
        restore_config(client, tokens)


# ---- 9. premature COMPLETED_NG only final verdict ----

def test_completed_ng_only_on_final_verdict(client, tokens):
    machine_id, _p, rev_id, _a = fresh("GDVERDICT")
    assert set_running(client, tokens, "qe01",
                       machine_id).status_code == 200
    slot = due_slot(client, tokens, machine_id)
    started = client.post(f"/api/v1/patrol/{slot['id']}/start",
                          headers=auth(tokens, "inspector01"),
                          json={"part_revision_id": str(rev_id)})
    assert started.status_code == 201, started.text
    inspection_id = uuid.UUID(started.json()["inspection_id"])
    slot_id = uuid.UUID(slot["id"])
    grace_end = datetime.fromisoformat(
        slot["grace_end"].replace("Z", "+00:00"))

    def set_inspection(status, slot_status=None):
        db = _db()
        try:
            from app import models, patrol_models as pm
            insp = db.get(models.Inspection, inspection_id)
            insp.status = status
            insp.submitted_at = datetime.now(timezone.utc)
            if slot_status:
                db.get(pm.PatrolSchedule, slot_id).status = slot_status
            db.commit()
        finally:
            db.close()

    def slot_status():
        return {i: s for i, s, *_ in slots_for(machine_id)}[slot_id]

    # Submitted, awaiting QE: not COMPLETED_NG, not MISSED past grace.
    set_inspection("UNDER_REVIEW")
    sync(now=grace_end + timedelta(hours=1))
    assert slot_status() == "IN_PROGRESS"
    # Auto-rejected NG, unconfirmed: still no final verdict.
    set_inspection("REJECTED")
    sync(now=grace_end + timedelta(hours=2))
    assert slot_status() == "IN_PROGRESS"
    # Premature COMPLETED_NG stamped by old code heals back.
    set_inspection("UNDER_REVIEW", slot_status="COMPLETED_NG")
    sync(now=grace_end + timedelta(hours=3))
    assert slot_status() == "IN_PROGRESS"
    # QE confirms the rejection: final verdict -> COMPLETED_NG.
    db = _db()
    try:
        from app import models
        qe = db.query(models.User).filter_by(username="qe01").first()
        insp = db.get(models.Inspection, inspection_id)
        insp.status = "REJECTED"
        db.add(models.QualityReview(
            inspection_id=inspection_id, reviewer_id=qe.id,
            action="REJECT_CONFIRM", from_status="REJECTED",
            to_status="REJECTED", comment="confirmed NG"))
        db.commit()
    finally:
        db.close()
    sync(now=grace_end + timedelta(hours=4))
    assert slot_status() == "COMPLETED_NG"


# ---- 10/11. missed scope consistent + my_due bounded ----

def test_missed_counts_one_scope_and_my_due_bounded(client, tokens):
    machine_id, _p, _r, _a = fresh("GDSCOPE")
    assert set_running(client, tokens, "qe01",
                       machine_id).status_code == 200
    due_slot(client, tokens, machine_id)
    now = datetime.now(timezone.utc)
    from app import patrol_service as svc
    db = _db()
    try:
        config = svc.ensure_config(db)
        scope_start, scope_end, _active = svc._patrol_scope(config, now)
    finally:
        db.close()
    # One missed inside scope, one before scope, one after scope.
    in_id = make_slot(machine_id, scope_start + timedelta(minutes=5),
                      status="MISSED", hours=0, grace_minutes=0)
    make_slot(machine_id, scope_start - timedelta(hours=3),
              status="MISSED", hours=0, grace_minutes=0)
    make_slot(machine_id, scope_end + timedelta(hours=3),
              status="MISSED", hours=0, grace_minutes=0)
    # in-scope slot window may collide with a generated slot start;
    # if so it is still exactly one extra missed row in scope.
    db = _db()
    try:
        total = svc.patrol_missed_count(db)
        db.commit()
        by_machine = svc.patrol_missed_by_machine(db)
        board = svc.board(db)
        mine = svc.my_due(db, None, limit=1)
    finally:
        db.close()
    assert total == sum(by_machine.values())
    assert board["missed_count"] == total
    assert mine["missed_count"] == total
    assert by_machine.get(machine_id, 0) >= 1
    # my_due bounded: capped items, full-scope counts, truncation flag.
    assert len(mine["items"]) <= 1
    assert mine["limit"] == 1
    assert mine["total_count"] >= mine["missed_count"]
    if mine["total_count"] > 1:
        assert mine["truncated"] is True
    assert mine["scope_start"] == board["scope_start"]
    assert mine["scope_end"] == board["scope_end"]
    _ = in_id


# ---- 12. sync bounded date ----

def test_sync_bounded_date_window(client, tokens):
    machine_id, _p, _r, _a = fresh("GDBOUND")
    assert set_running(client, tokens, "qe01",
                       machine_id).status_code == 200
    now = datetime.now(timezone.utc)
    ancient_id = make_slot(machine_id, now - timedelta(days=30),
                           status="DUE")
    far_future_id = make_slot(machine_id, now + timedelta(days=30),
                              status="UPCOMING")
    recent_id = make_slot(machine_id, now - timedelta(hours=4),
                          status="DUE")
    sync(now=now)
    rows = {i: s for i, s, *_ in slots_for(machine_id)}
    # Outside the bounded scan: untouched (no unbounded history scan,
    # no retro transition of ancient/far-future rows).
    assert rows[ancient_id] == "DUE"
    assert rows[far_future_id] == "UPCOMING"
    # Inside the window: past-grace DUE becomes MISSED as before.
    assert rows[recent_id] == "MISSED"
