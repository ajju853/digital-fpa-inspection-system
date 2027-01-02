"""Load-test fixes (agent E): SQM S4 cap/N+1, list_iqc/list_batches
N+1, patrol sync terminal-slot starvation, board truncation flag,
dispatch recipient preload.

Isolated temp SQLite DB per test (own engine, never the conftest
app DB); synthetic rows only. Query counts via SQLAlchemy cursor
events, with the session expired before each measured call so
identity-map hits cannot hide lazy loads.
"""
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import main as _main  # noqa: F401  (registers all tables)
from app import models, patrol_models as pm, patrol_service
from app import sqm_models as sm, sqm_service
from app.database import Base
from app.deps import ApiError

UTC = timezone.utc


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/loadfix.db")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    session.info["engine"] = engine
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@contextmanager
def counted_selects(db):
    """Collect SELECT statements executed inside the block."""
    statements = []

    def listener(_conn, _cursor, statement, _params, _ctx, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    db.expire_all()
    event.listen(db.info["engine"], "before_cursor_execute", listener)
    try:
        yield statements
    finally:
        event.remove(db.info["engine"], "before_cursor_execute",
                     listener)


def _user(db, name="loadfix"):
    user = models.User(username=f"{name}-{uuid.uuid4().hex[:8]}",
                       full_name="Load Fix", password_hash="x",
                       is_active=True)
    db.add(user)
    db.flush()
    return user


def _lot(db, user, i, *, mode="SKIP_LOT"):
    """Supplier+part+ASL+GRN+batch, all distinct per i so lazy
    loads cannot hide behind the identity map."""
    supplier = sm.Supplier(supplier_code=f"SUP{i:04d}",
                           legal_name=f"Supplier {i}")
    part = models.Part(part_number=f"PN-{i:04d}", name=f"Part {i}")
    db.add_all([supplier, part])
    db.flush()
    mapping = sm.SupplierMaterial(
        supplier_id=supplier.id, part_id=part.id,
        material_category="RAW_MATERIAL", inspection_mode=mode)
    grn = sm.GrnReceipt(grn_number=f"GRN-{i:04d}",
                        client_event_id=f"grn-{i}-{uuid.uuid4().hex}",
                        supplier_id=supplier.id, received_by=user.id)
    db.add_all([mapping, grn])
    db.flush()
    batch = sm.MaterialBatch(
        internal_lot_code=f"MAT-2026-{i:04d}", grn_id=grn.id,
        supplier_id=supplier.id, supplier_material_id=mapping.id,
        part_id=part.id, material_category="RAW_MATERIAL",
        supplier_batch_no=f"SB-{i}", qty_received=10,
        qty_quarantined=10, iqc_status="PENDING_IQC")
    db.add(batch)
    db.flush()
    return supplier, part, batch


# ---------------- list_batches / list_iqc N+1 ----------------

def test_list_batches_query_count_constant_vs_page_size(db):
    user = _user(db)
    for i in range(50):
        _lot(db, user, i)
    db.commit()
    with counted_selects(db) as small:
        page5 = sqm_service.list_batches(db, page=1, page_size=5)
    with counted_selects(db) as large:
        page50 = sqm_service.list_batches(db, page=1, page_size=50)
    assert len(page5["data"]) == 5 and len(page50["data"]) == 50
    assert page50["total"] == 50
    # mode_for_batch really read each lot's ASL mapping.
    assert {r["inspection_mode"] for r in page50["data"]} == {"SKIP_LOT"}
    # Count + one joined page query, independent of page size
    # (was: +1 supplier_material lazy load per mapped lot).
    assert len(small) == len(large) <= 3, (len(small), len(large))


def test_list_iqc_query_count_constant_vs_page_size(db):
    user = _user(db)
    for i in range(50):
        supplier, _part, batch = _lot(db, user, i)
        iqc = sm.IqcInspection(
            iqc_number=f"IQC-{i:04d}", batch_id=batch.id,
            supplier_id=supplier.id, inspector_id=user.id,
            inspection_mode="NORMAL", sample_qty=1, inspected_qty=1,
            rejected_qty=0, verdict="ACCEPTED")
        db.add(iqc)
        db.flush()
        db.add(sm.IqcPhoto(
            iqc_id=iqc.id, kind="COA" if i % 2 == 0 else "LABEL",
            object_key=f"obj-{i}", content_type="image/png",
            size_bytes=10, sha256="0" * 64, uploaded_by=user.id))
    db.commit()
    with counted_selects(db) as small:
        page5 = sqm_service.list_iqc(db, page=1, page_size=5)
    with counted_selects(db) as large:
        page50 = sqm_service.list_iqc(db, page=1, page_size=50)
    assert len(page5["data"]) == 5 and len(page50["data"]) == 50
    # COA flag identical to the old per-row photos lazy load.
    by_number = {r["iqc_number"]: r["coa_present"]
                 for r in page50["data"]}
    assert by_number["IQC-0000"] is True
    assert by_number["IQC-0001"] is False
    assert sum(by_number.values()) == 25
    # Count + joined page + one selectinload for photos.
    assert len(small) == len(large) <= 4, (len(small), len(large))


# ---------------- S4 report cap + joins ----------------

def _scar(db, user, i, supplier, part, batch):
    from app import ncr_models as nm
    record = nm.NcrRecord(
        ncr_number=f"SCAR-{i:04d}",
        client_event_id=f"scar-{i}-{uuid.uuid4().hex}",
        ncr_kind="SUPPLIER_SCAR", part_id=part.id, severity="MAJOR",
        status="OPEN", problem_statement="load fix",
        owner_id=user.id, created_by=user.id,
        supplier_id=supplier.id, material_batch_id=batch.id,
        supplier_response_due_at=datetime(2026, 2, 1, tzinfo=UTC))
    db.add(record)
    db.flush()
    return record


def _hold(db, user, i, part, batch):
    from app import containment_models as cm
    hold = cm.QuarantineRecord(
        hold_tag_no=f"HOLD-{i:04d}",
        client_event_id=f"hold-{i}-{uuid.uuid4().hex}",
        material_batch_id=batch.id, part_id=part.id,
        batch_lot=batch.internal_lot_code, qty_initial=5,
        qty_remaining=5, qty_unit="PCS", status="HOLD",
        current_location="STORE", reason="load fix",
        held_by=user.id)
    db.add(hold)
    db.flush()
    return hold


def test_s4_over_cap_422_and_bounded_queries(db, monkeypatch):
    user = _user(db)
    for i in range(30):
        supplier, part, batch = _lot(db, user, i)
        _hold(db, user, i, part, batch)
        if i < 4:
            _scar(db, user, i, supplier, part, batch)
    db.commit()

    # 34 matching rows over a cap of 5: same 422 contract as the
    # FPA reports, no silent truncation.
    monkeypatch.setattr(sqm_service.settings, "report_max_rows", 5)
    with pytest.raises(ApiError) as exc:
        sqm_service.report_data(db, "S4")
    assert exc.value.status_code == 422
    assert exc.value.code == "REPORT_ROW_LIMIT_EXCEEDED"
    assert exc.value.details["limit_rows"] == 5
    assert exc.value.details["matching_rows"] == 34

    # Under the cap: joined batch/supplier, bounded query count
    # (was: db.get(MaterialBatch) + supplier lazy load per hold).
    monkeypatch.setattr(sqm_service.settings, "report_max_rows", 100)
    with counted_selects(db) as selects:
        report = sqm_service.report_data(db, "S4")
    assert len(report["rows"]) == 34
    assert report["summary"]["hold_lots"] == 30
    assert report["summary"]["scars"] == 4
    holds = [r for r in report["rows"] if r["kind"] == "HOLD_LOT"]
    assert all(r["supplier_code"] and r["lot"] for r in holds)
    assert len(selects) <= 8, len(selects)

    # Category filter still applies to both kinds (SQL-side now).
    report = sqm_service.report_data(db, "S4",
                                     category="RAW_MATERIAL")
    assert len(report["rows"]) == 34
    report = sqm_service.report_data(db, "S4", category="BOUGHT_OUT")
    assert report["rows"] == []


# ---------------- patrol sync starvation ----------------

# 2026-01-05 04:00 UTC = 09:30 IST, inside demo Shift A
# (06:00-14:00 IST = 00:30-08:30 UTC, 120-min windows).
NOW = datetime(2026, 1, 5, 4, 0, tzinfo=UTC)


def _machine(db, code="M-LOAD"):
    area = models.ProductionArea(code=f"A-{code}", name="Area")
    db.add(area)
    db.flush()
    machine = models.Machine(area_id=area.id, code=code, name=code)
    db.add(machine)
    db.flush()
    return area, machine


def _slot(db, area, machine, start, status, **kw):
    slot = pm.PatrolSchedule(
        machine_id=machine.id, area_id=area.id, shift_name="Shift A",
        window_start=start, window_end=start + timedelta(hours=2),
        grace_end=start + timedelta(hours=2, minutes=20),
        status=status, **kw)
    db.add(slot)
    db.flush()
    return slot


def test_patrol_sync_due_transitions_despite_5000_old_missed(db):
    area, machine = _machine(db)
    db.add(pm.MachineRunningState(
        machine_id=machine.id, status="RUNNING",
        running_since=NOW - timedelta(days=30)))
    # 5,000 terminal, already-alerted MISSED slots in the 7-day
    # lookback, all older than the current window: these filled
    # the old single oldest-1000 candidate cap forever.
    base = NOW - timedelta(days=6)
    db.bulk_insert_mappings(pm.PatrolSchedule, [{
        "id": uuid.uuid4(), "machine_id": machine.id,
        "area_id": area.id, "shift_name": "Shift A",
        "window_start": base + timedelta(minutes=i),
        "window_end": base + timedelta(minutes=i, hours=2),
        "grace_end": base + timedelta(minutes=i + 140),
        "status": "MISSED",
        "missed_alerted_at": base + timedelta(minutes=i, hours=3),
        "version": 1,
        "created_at": base, "updated_at": base,
    } for i in range(5000)])
    # Current window (02:30-04:30 UTC) not yet transitioned.
    due_slot = _slot(db, area, machine,
                     datetime(2026, 1, 5, 2, 30, tzinfo=UTC),
                     "UPCOMING")
    # Heal case that must survive the terminal exclusion: MISSED
    # but never alerted.
    heal_slot = _slot(db, area, machine, NOW - timedelta(hours=3),
                      "MISSED")
    db.commit()
    due_id, heal_id = due_slot.id, heal_slot.id

    stats = patrol_service.sync_patrol_slots(
        db, now_utc=NOW, force=True, dispatch=False)
    db.commit()
    db.expire_all()
    assert db.get(pm.PatrolSchedule, due_id).status == "DUE"
    assert stats["due"] >= 1
    healed = db.get(pm.PatrolSchedule, heal_id)
    assert healed.status == "MISSED"
    assert healed.missed_alerted_at is not None
    assert db.query(pm.PatrolNotificationOutbox).filter_by(
        slot_id=heal_id, kind="MISSED").count() == 2  # QE + QM


def test_patrol_board_truncated_flag_additive(db):
    area, machine = _machine(db)
    db.commit()
    board = patrol_service.board(db, now_utc=NOW)
    assert board["truncated"] is False
    assert board["slots_returned"] == board["slots_total"]

    # 1,005 slots in the active-shift scope: flat cap was 1000
    # with cells silently dropped. SKIPPED/manual so sync does
    # not revive or transition them.
    start = datetime(2026, 1, 5, 0, 30, tzinfo=UTC)
    db.bulk_insert_mappings(pm.PatrolSchedule, [{
        "id": uuid.uuid4(), "machine_id": machine.id,
        "area_id": area.id, "shift_name": "Shift A",
        "window_start": start + timedelta(seconds=i),
        "window_end": start + timedelta(seconds=i, hours=2),
        "grace_end": start + timedelta(seconds=i, minutes=140),
        "status": "SKIPPED", "skip_reason": "manual:test",
        "version": 1, "created_at": start, "updated_at": start,
    } for i in range(1005)])
    db.commit()
    board = patrol_service.board(db, now_utc=NOW)
    assert board["truncated"] is True
    assert board["slots_total"] >= 1005
    assert board["slots_returned"] == 1000
    assert board["summary"]["SKIPPED"] >= 1005  # counts stay exact


# ---------------- dispatch preload ----------------

def test_dispatch_recipient_queries_bounded_by_role(db):
    user = _user(db, "inspector")
    role = models.Role(code="INSPECTOR", name="Inspector")
    db.add(role)
    db.flush()
    db.add(models.UserRole(user_id=user.id, role_id=role.id))
    area, machine = _machine(db)
    now = datetime.now(UTC)
    row_ids = []
    for i in range(20):
        slot = _slot(db, area, machine,
                     now - timedelta(minutes=30 - i), "DUE")
        row = pm.PatrolNotificationOutbox(
            dedupe_key=f"patrol:{slot.id}:DUE:INSPECTOR",
            slot_id=slot.id, kind="DUE", target_role="INSPECTOR",
            title="Patrol due", body="due", status="PENDING",
            created_at=now + timedelta(seconds=i))
        db.add(row)
        db.flush()
        row_ids.append(row.id)
    db.commit()

    with counted_selects(db) as selects:
        sent = patrol_service.dispatch_outbox(db)
    db.commit()
    assert sent == 20
    # Recipient lookups touch user_roles twice for the whole
    # batch (count pre-check + user preload for the one distinct
    # role); per-row it was 2 x 20. Remaining per-row SELECTs are
    # the notification dedupe check + push-device lookup.
    role_selects = [s for s in selects if "user_roles" in s]
    assert len(role_selects) == 2, len(role_selects)
    assert db.query(models.Notification).filter_by(
        user_id=user.id).count() == 20
    db.expire_all()
    assert {db.get(pm.PatrolNotificationOutbox, r).status
            for r in row_ids} == {"SENT"}
    # Replay sends nothing twice (dedupe preserved).
    assert patrol_service.dispatch_outbox(db) == 0
    db.commit()
    assert db.query(models.Notification).filter_by(
        user_id=user.id).count() == 20
