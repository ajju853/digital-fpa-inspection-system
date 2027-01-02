"""Load-test fixes (agent F): QR bulk PDF N+1 + cap + compression,
gauge-reminder dedupe storm, reports._safe speed, machine-health
ranking N+1, ensure_defaults per-request queries, QI dashboard alert
counts, shop-floor TV cache.

Each test uses its own throwaway SQLite DB (temp file) so the seeded
shared DB is untouched; query counts are measured with a
before_cursor_execute listener on that engine.
"""
import base64
import re
import time
import zlib
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401  (registers every table on Base.metadata)
from app import models, shop_floor
from app.database import Base
from app.deps import ApiError
from app.gauge_models import Gauge
from app.intelligence import models as im
from app.intelligence.analytics import intelligence_dashboard
from app.intelligence.common import ensure_defaults, health_out
from app.intelligence.machine_health import compute_all_health
from app.qr_labels import MAX_LABELS_PER_PDF, generate_labels_pdf
from app.reports import _safe
from app.routers_gauges import ReminderRun, run_expiry_reminders
from app.shop_floor import shop_floor_payload


@contextmanager
def temp_db(tmp_path, name="t.db"):
    engine = create_engine(f"sqlite:///{tmp_path / name}")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False,
                           expire_on_commit=False)
    db = factory()
    try:
        yield engine, factory, db
    finally:
        db.close()
        engine.dispose()


@contextmanager
def count_queries(engine):
    counter = {"n": 0, "stmts": []}

    def listener(conn, cursor, statement, parameters, context,
                 executemany):
        counter["n"] += 1
        counter["stmts"].append(statement)

    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield counter
    finally:
        event.remove(engine, "before_cursor_execute", listener)


def _area(db, code="A1"):
    area = models.ProductionArea(id=uuid.uuid4(), code=code,
                                 name=f"Area {code}", sort_order=1)
    db.add(area)
    db.flush()
    return area


def _user(db, username="actor"):
    user = models.User(id=uuid.uuid4(), username=username,
                       full_name="Actor", password_hash="x")
    db.add(user)
    db.flush()
    return user


def _machines(db, area, n, prefix="M"):
    rows = [models.Machine(id=uuid.uuid4(), area_id=area.id,
                           code=f"{prefix}-{i:04d}",
                           name=f"Machine {i}", is_active=True)
            for i in range(n)]
    db.add_all(rows)
    db.flush()
    return rows


# ---------------- 1. QR bulk PDF ----------------

def test_qr_bulk_pdf_query_count_and_bytes_per_label(tmp_path):
    with temp_db(tmp_path) as (engine, _factory, db):
        area = _area(db)
        user = _user(db)
        machines = _machines(db, area, 200)
        db.add_all([models.MachineQrCode(
            id=uuid.uuid4(), machine_id=m.id,
            payload_token=uuid.uuid4(), status="ACTIVE",
            issued_by=user.id) for m in machines])
        db.commit()
        with count_queries(engine) as q:
            pdf, out = generate_labels_pdf(
                db, user, machine_ids=[m.id for m in machines])
        assert len(out) == 200
        assert pdf.startswith(b"%PDF")
        # Was 407 queries @200 (2 SELECTs/label); batched = machines
        # + QRs + download/audit writes only.
        assert q["n"] < 20, q["stmts"]
        # Was ~18.2KB/label uncompressed.
        assert len(pdf) / 200 < 6000, len(pdf)
        # Payloads/codes are still in the PDF, inside the compressed
        # content streams (raw-byte assertions no longer apply).
        # ReportLab pageCompression = ASCII85 + FlateDecode streams.
        streams = b"".join(
            zlib.decompress(base64.a85decode(m.group(1).strip(),
                                             adobe=True))
            for m in re.finditer(rb"stream\r?\n(.*?)endstream",
                                 pdf, re.S)
            if m.group(1).strip())
        assert streams.count(b"FPA1:") == 200
        assert b"M-0000" in streams and b"M-0199" in streams


def test_qr_no_ids_cap_501_machines_422(tmp_path):
    with temp_db(tmp_path) as (_engine, _factory, db):
        area = _area(db)
        user = _user(db)
        _machines(db, area, MAX_LABELS_PER_PDF + 1)
        db.commit()
        with pytest.raises(ApiError) as exc:
            generate_labels_pdf(db, user)  # omit ids = "all"
        assert exc.value.status_code == 422
        # Explicit path over the cap is the same 422.
        with pytest.raises(ApiError) as exc2:
            generate_labels_pdf(
                db, user,
                machine_ids=[uuid.uuid4()
                             for _ in range(MAX_LABELS_PER_PDF + 1)])
        assert exc2.value.status_code == 422


def test_qr_duplicate_heal_and_regenerate_semantics(tmp_path):
    with temp_db(tmp_path) as (_engine, _factory, db):
        area = _area(db)
        user = _user(db)
        (machine,) = _machines(db, area, 1)
        now = datetime.now(timezone.utc)
        old = models.MachineQrCode(
            id=uuid.uuid4(), machine_id=machine.id,
            payload_token=uuid.uuid4(), status="ACTIVE",
            issued_at=now - timedelta(days=1))
        new = models.MachineQrCode(
            id=uuid.uuid4(), machine_id=machine.id,
            payload_token=uuid.uuid4(), status="ACTIVE", issued_at=now)
        db.add_all([old, new])
        db.commit()
        generate_labels_pdf(db, user, machine_ids=[machine.id])
        actives = db.query(models.MachineQrCode).filter_by(
            machine_id=machine.id, status="ACTIVE").all()
        assert [a.id for a in actives] == [new.id]  # newest kept
        generate_labels_pdf(db, user, machine_ids=[machine.id],
                            regenerate=True)
        actives = db.query(models.MachineQrCode).filter_by(
            machine_id=machine.id, status="ACTIVE").all()
        assert len(actives) == 1
        assert actives[0].id != new.id  # every prior active replaced


# ---------------- 2. Gauge reminders ----------------

def test_gauge_reminders_dedupe_rerun_query_bound_and_cap(tmp_path):
    with temp_db(tmp_path) as (engine, _factory, db):
        actor = _user(db, "qm-actor")
        role = models.Role(id=uuid.uuid4(), code="QUALITY_MANAGER",
                           name="QM")
        db.add(role)
        db.flush()
        db.add(models.UserRole(user_id=actor.id, role_id=role.id))
        db.add_all([Gauge(
            id=uuid.uuid4(), code=f"G-{i:04d}", name=f"Gauge {i}",
            gauge_type="micrometer", is_active=True,
            certificate_number=f"C{i}",
            last_calibration_date=date(2025, 1, 1),
            calibration_due_date=date(2025, 6, 1))
            for i in range(210)])
        db.commit()
        first = run_expiry_reminders(ReminderRun(within_days=30),
                                     user=actor, db=db)
        assert first["notifications_created"] == 210
        assert first["gauges_flagged_count"] == 210
        assert len(first["gauges_flagged"]) == 200  # bounded list
        assert first["gauges_flagged_truncated"] is True
        with count_queries(engine) as q:
            rerun = run_expiry_reminders(ReminderRun(within_days=30),
                                         user=actor, db=db)
        assert rerun["notifications_created"] == 0
        assert rerun["gauges_flagged_count"] == 210
        # Was ~2 queries per gauge x recipient on rerun (4007 @2000);
        # now gauges + recipients + 1 prefetch chunk + audit write.
        assert q["n"] < 15, q["stmts"]


# ---------------- 3. reports._safe ----------------

def _safe_reference(value):
    if isinstance(value, str):
        value = "".join(ch for ch in value
                        if (ch in "\t\n\r" or ord(ch) >= 0x20)
                        and ord(ch) != 0x7f and ch != "\ufeff")
        if value[:1] in ("\t", "\r") or \
                value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@",
                                                "|", "%"):
            return "'" + value
    return value


@pytest.mark.parametrize("value", [
    "=cmd", "+2+2", "-2+3", "@SUM(1+1)", "|calc", "%2+2",
    "  =HYPERLINK(\"x\")", "\t=2+2", "\r=cmd", "\x7f=cmd",
    "\ufeff=cmd", "\x01=cmd", "\x0b=cmd", "\x0c+cmd", " \t -cmd",
    "Machine-1", "normal text", "", " ", "\n=cmd", "a=b",
    "x\x00y\x1fz", "héllo ₹", "\x85=cmd", 42, None, 3.5,
])
def test_safe_injection_semantics_unchanged(value):
    assert _safe(value) == _safe_reference(value)


def test_safe_long_cells_fast():
    cells = ["Inspection remark " + "x" * 2000 for _ in range(5000)]
    start = time.perf_counter()
    out = [_safe(c) for c in cells]
    elapsed = time.perf_counter() - start
    assert out == cells
    # Per-char Python loop over 10M chars took >1s; C scan is ~ms.
    assert elapsed < 0.5, elapsed


# ---------------- 4+5. Health ranking + ensure_defaults ----------------

def test_health_ranking_serialization_no_per_machine_queries(tmp_path):
    with temp_db(tmp_path) as (engine, _factory, db):
        area = _area(db)
        machines = _machines(db, area, 50)
        db.commit()
        rows = compute_all_health(db, "WEEKLY")
        db.commit()
        assert len(rows) == 50
        with count_queries(engine) as q:
            out = [health_out(r) for r in rows]
        assert q["n"] == 0, q["stmts"]
        assert {o["machine_code"] for o in out} == {
            m.code for m in machines}
        assert all(o["area_code"] == "A1" for o in out)


def test_ensure_defaults_second_session_one_query_and_reseed(tmp_path):
    with temp_db(tmp_path) as (engine, factory, db):
        _area(db, "A1")
        _area(db, "A2")
        db.commit()
        with count_queries(engine) as first_q:
            ensure_defaults(db)
            db.commit()
        assert db.query(im.ProductionShift).count() == 6
        db2 = factory()
        try:
            with count_queries(engine) as second_q:
                ensure_defaults(db2)
            # Process memo + 1 fingerprint validation query, vs the
            # full existence-check path on first call.
            assert second_q["n"] == 1, second_q["stmts"]
            assert second_q["n"] < first_q["n"]
            # New area -> fingerprint changes -> its shifts seed.
            _area(db2, "A3")
            db2.commit()
            db3 = factory()
            try:
                ensure_defaults(db3)
                db3.commit()
                assert db3.query(im.ProductionShift).count() == 9
                # DB reset under the same engine (conftest pattern):
                # configs/shifts wiped -> must reseed, not trust memo.
                db3.query(im.ProductionShift).delete()
                db3.query(im.QualityAlertConfig).delete()
                db3.query(im.HealthScoreConfig).delete()
                db3.commit()
                db4 = factory()
                try:
                    ensure_defaults(db4)
                    db4.commit()
                    assert db4.query(
                        im.QualityAlertConfig).count() == 1
                    assert db4.query(im.ProductionShift).count() == 9
                finally:
                    db4.close()
            finally:
                db3.close()
        finally:
            db2.close()


# ---------------- 6. QI dashboard counts ----------------

def test_qi_dashboard_alert_counts_grouped(tmp_path):
    with temp_db(tmp_path) as (_engine, _factory, db):
        now = datetime.now(timezone.utc)
        specs = [("HIGH", "OPEN"), ("HIGH", "ESCALATED"),
                 ("LOW", "OPEN"), ("CRITICAL", "ACKNOWLEDGED"),
                 ("LOW", "RESOLVED"), ("HIGH", "CLOSED")]
        for severity, status in specs:
            db.add(im.RepeatDefectAlert(
                id=uuid.uuid4(), pattern_id=uuid.uuid4(), scope="MACHINE",
                machine_id=None, area_id=uuid.uuid4(),
                checkpoint_id=uuid.uuid4(), trigger="REPEAT_COUNT",
                severity=severity, status=status, repeat_count=3,
                threshold_count=3, window_hours=8,
                window_start=now, window_end=now, config_version=1))
        db.commit()
        out = intelligence_dashboard(db, days=7)
        assert out["active_alerts"] == 4
        assert out["alerts_by_severity"] == {
            "HIGH": 2, "LOW": 1, "CRITICAL": 1}
        assert out["escalated_alerts"] == 1


# ---------------- 7. TV cache ----------------

def test_shop_floor_cache_hit_mutation_and_expiry(tmp_path):
    shop_floor._clear_shop_floor_cache()
    with temp_db(tmp_path) as (engine, _factory, db):
        area = _area(db)
        _machines(db, area, 3)
        db.commit()
        with count_queries(engine) as first_q:
            first = shop_floor_payload(db)
        assert first["machine_total"] == 3
        assert first_q["n"] > 5
        with count_queries(engine) as second_q:
            second = shop_floor_payload(db)
        # Cache hit: only the 1-query fingerprint validation runs,
        # not the ~15-query payload build.
        assert second_q["n"] == 1, second_q["stmts"]
        assert second == first
        # Mutation is visible on the next poll (fingerprint change),
        # not hidden until TTL expiry.
        _machines(db, area, 1, prefix="NEW")
        db.commit()
        third = shop_floor_payload(db)
        assert third["machine_total"] == 4
        # Expiry: force the entry stale -> full rebuild.
        for key in list(shop_floor._SHOP_FLOOR_CACHE):
            expiry, fp, payload = shop_floor._SHOP_FLOOR_CACHE[key]
            shop_floor._SHOP_FLOOR_CACHE[key] = (0.0, fp, payload)
        with count_queries(engine) as expired_q:
            fourth = shop_floor_payload(db)
        assert fourth["machine_total"] == 4
        assert expired_q["n"] > 5
    shop_floor._clear_shop_floor_cache()
