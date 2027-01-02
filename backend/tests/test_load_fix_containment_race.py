"""Load-test fix regressions (agent A).

P0 race: dispose_hold / move_hold were check-then-act with no atomic
claim — 10 concurrent RELEASE-all with the same expected_version
produced up to 9 winners and destroyed the custody ledger. These
barrier-thread tests pin exactly-one-winner semantics (losers get an
audited 409, or a replay success for the same client_event_id) plus
ledger consistency. Summary tests pin SQL-aggregate output to the
old load-all-rows-in-Python computation over the same seeded rows.
"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import auth
from tests.test_containment_quarantine_phase2 import create, fresh
from tests.test_repeat_defect_warning_change_trigger import _db

N = 10


def _parallel(jobs):
    barrier = threading.Barrier(len(jobs))

    def run(job):
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait(timeout=60)
            return job(c)

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        return list(ex.map(run, jobs))


def _hold_100(client, tokens, tag):
    machine_id, part_id, rev_id, _ = fresh(tag)
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=100)
    assert r.status_code == 201, r.text
    assert r.json()["version"] == 1
    return r.json()["id"]


def _ledger(hold_id):
    db = _db()
    try:
        from app import containment_models as cm
        record = db.get(cm.QuarantineRecord, uuid.UUID(hold_id))
        movements = (db.query(cm.QuarantineMovement)
                     .filter_by(quarantine_id=record.id)
                     .order_by(cm.QuarantineMovement.created_at,
                               cm.QuarantineMovement.id).all())
        return {
            "status": record.status,
            "version": record.version,
            "qty_remaining": Decimal(str(record.qty_remaining)),
            "location": record.current_location,
            "movements": [(m.movement_type, Decimal(str(m.qty_delta)),
                           Decimal(str(m.qty_after)))
                          for m in movements],
        }
    finally:
        db.close()


def _dispose_jobs(tokens, hold_id, *, event_ids, **over):
    h = auth(tokens, "qe01")
    jobs = []
    for event_id in event_ids:
        body = {"disposition": "RELEASE", "client_event_id": event_id,
                "expected_version": 1, "remarks": "race release"}
        body.update(over)
        jobs.append(
            (lambda b: lambda c: c.post(
                f"/api/v1/containment/{hold_id}/dispose",
                headers=h, json=b))(body))
    return jobs


def test_concurrent_release_all_exactly_one_winner(client, tokens):
    hold_id = _hold_100(client, tokens, "RACE-REL")
    jobs = _dispose_jobs(
        tokens, hold_id,
        event_ids=[f"evt-race-rel-{i}-{uuid.uuid4().hex}"
                   for i in range(N)])
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200] + [409] * (N - 1), [
        (r.status_code, r.text[:200]) for r in responses]
    state = _ledger(hold_id)
    assert state["status"] == "RELEASED"
    assert state["version"] == 2
    assert state["qty_remaining"] == 0
    releases = [m for m in state["movements"] if m[0] == "RELEASE_OUT"]
    assert len(releases) == 1, state["movements"]
    assert releases[0][1] == Decimal("-100")
    assert releases[0][1] == state["qty_remaining"] - 100
    # Ledger reconciles: sum of all deltas == qty_remaining.
    assert sum(m[1] for m in state["movements"]) \
        == state["qty_remaining"]


def test_concurrent_partial_release_exactly_one_winner(client, tokens):
    hold_id = _hold_100(client, tokens, "RACE-PART")
    jobs = _dispose_jobs(
        tokens, hold_id,
        event_ids=[f"evt-race-part-{i}-{uuid.uuid4().hex}"
                   for i in range(N)],
        disposition="PARTIAL_RELEASE", qty=60,
        remarks="race partial")
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200] + [409] * (N - 1), [
        (r.status_code, r.text[:200]) for r in responses]
    state = _ledger(hold_id)
    assert state["status"] == "PARTIAL_RELEASE"
    assert state["version"] == 2
    assert state["qty_remaining"] == 40
    releases = [m for m in state["movements"] if m[0] == "RELEASE_OUT"]
    assert len(releases) == 1, state["movements"]
    assert releases[0][1] == Decimal("-60")
    assert releases[0][2] == Decimal("40")
    assert sum(m[1] for m in state["movements"]) \
        == state["qty_remaining"]


def test_concurrent_move_exactly_one_winner(client, tokens):
    hold_id = _hold_100(client, tokens, "RACE-MOVE")
    h = auth(tokens, "qe01")
    jobs = []
    for i in range(N):
        body = {"to_location": "Red Cage C9",
                "client_event_id":
                    f"evt-race-move-{i}-{uuid.uuid4().hex}",
                "expected_version": 1, "remarks": "race move"}
        jobs.append(
            (lambda b: lambda c: c.post(
                f"/api/v1/containment/{hold_id}/move",
                headers=h, json=b))(body))
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200] + [409] * (N - 1), [
        (r.status_code, r.text[:200]) for r in responses]
    state = _ledger(hold_id)
    assert state["version"] == 2
    assert state["location"] == "Red Cage C9"
    assert state["qty_remaining"] == 100
    moves = [m for m in state["movements"] if m[0] == "MOVE_LOCATION"]
    assert len(moves) == 1, state["movements"]
    assert sum(m[1] for m in state["movements"]) \
        == state["qty_remaining"]


def test_concurrent_same_event_id_replays_not_double_applies(
        client, tokens):
    hold_id = _hold_100(client, tokens, "RACE-REPLAY")
    event_id = f"evt-race-replay-{uuid.uuid4().hex}"
    jobs = _dispose_jobs(tokens, hold_id, event_ids=[event_id] * N)
    responses = _parallel(jobs)
    codes = [r.status_code for r in responses]
    assert codes == [200] * N, [
        (r.status_code, r.text[:200]) for r in responses]
    duplicates = [r.json()["duplicate"] for r in responses]
    assert duplicates.count(False) == 1, duplicates
    assert duplicates.count(True) == N - 1, duplicates
    state = _ledger(hold_id)
    assert state["version"] == 2
    assert state["qty_remaining"] == 0
    releases = [m for m in state["movements"] if m[0] == "RELEASE_OUT"]
    assert len(releases) == 1, state["movements"]


# --- Summary equivalence: SQL aggregates vs old Python computation ---

def _seed_summary_rows():
    """Seed holds / NCRs / batches covering every summary branch.
    Returns (part_id, user_id). Expected values are recomputed from
    ALL rows in the DB (module DB is shared), so other tests' rows
    cannot skew the comparison."""
    from app import containment_models as cm
    from app import models
    from app import ncr_models as nm
    from app import sqm_models as sm

    db = _db()
    try:
        qe = db.query(models.User).filter_by(username="qe01").first()
        tag = uuid.uuid4().hex[:8]
        part = models.Part(part_number=f"SUM-PART-{tag}",
                           name="summary equivalence part")
        db.add(part)
        db.flush()
        part_id = part.id
        now = datetime.now(timezone.utc)
        # Holds: open fresh, open aging, partial, released recent,
        # released old, scrapped (released_at set, >7d), reworked.
        holds = [
            ("HOLD", "10.500", now - timedelta(hours=1), None),
            ("HOLD", "20", now - timedelta(hours=49), None),
            ("PARTIAL_RELEASE", "7.250", now - timedelta(hours=25),
             None),
            ("RELEASED", "0", now - timedelta(days=3),
             now - timedelta(days=1)),
            ("RELEASED", "0", now - timedelta(days=30),
             now - timedelta(days=20)),
            ("SCRAPPED", "0", now - timedelta(days=2),
             now - timedelta(days=2)),
            ("REWORKED", "0", now - timedelta(days=9),
             now - timedelta(days=8)),
        ]
        for i, (status, qty, created, released) in enumerate(holds):
            db.add(cm.QuarantineRecord(
                hold_tag_no=f"HLD-2099-{tag[:4]}{i}",
                client_event_id=f"sum-hold-{tag}-{i}",
                part_id=part_id, batch_lot=f"SUM-LOT-{tag}",
                qty_initial=Decimal("100"),
                qty_remaining=Decimal(qty), qty_unit="KG",
                status=status, current_location="Red Cage S1",
                reason="summary seed", held_by=qe.id, version=1,
                created_at=created, updated_at=created,
                released_at=released,
                released_by=qe.id if released else None))
        # NCRs: open minor/major/critical, SCAR minor+FULL_8D,
        # SCAR minor+QUICK_CAPA, closed with TAT, closed no
        # closed_at, cancelled.
        ncrs = [
            ("MINOR", "OPEN", "INTERNAL_NCR", None, None),
            ("MAJOR", "OPEN", "INTERNAL_NCR", None, None),
            ("CRITICAL", "OPEN", "INTERNAL_NCR", None, None),
            ("MINOR", "OPEN", "SUPPLIER_SCAR", "FULL_8D", None),
            ("MINOR", "OPEN", "SUPPLIER_SCAR", "QUICK_CAPA", None),
            ("MAJOR", "CLOSED", "INTERNAL_NCR", None,
             now - timedelta(days=4)),
            ("MINOR", "CLOSED", "SUPPLIER_SCAR", "QUICK_CAPA",
             now - timedelta(hours=36)),
            ("MAJOR", "CLOSED", "INTERNAL_NCR", None, None),
            ("MINOR", "CANCELLED", "INTERNAL_NCR", None, None),
        ]
        for i, (severity, status, kind, discipline, closed) in \
                enumerate(ncrs):
            created = (closed - timedelta(days=2, hours=12)
                       if closed else now - timedelta(days=1))
            db.add(nm.NcrRecord(
                ncr_number=f"NCR-2099-{tag[:4]}{i}",
                client_event_id=f"sum-ncr-{tag}-{i}",
                source_type="MANUAL", ncr_kind=kind,
                scar_discipline=discipline, part_id=part_id,
                severity=severity, status=status,
                problem_statement="summary seed",
                owner_id=qe.id, created_by=qe.id,
                created_at=created, updated_at=created,
                closed_at=closed,
                closed_by=qe.id if closed else None))
        # Batches: every iqc_status, plus expiry-effective flips
        # (past-expiry PENDING/ON_HOLD/ACCEPTED/RELEASED -> EXPIRED;
        # past-expiry CONSUMED/REJECTED/RETURNED keep status;
        # expiry today IST is NOT expired).
        from zoneinfo import ZoneInfo
        ist_today = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
        past = ist_today - timedelta(days=1)
        future = ist_today + timedelta(days=30)
        batches = [
            ("PENDING_IQC", None), ("PENDING_IQC", past),
            ("PENDING_IQC", ist_today), ("ON_HOLD", future),
            ("ON_HOLD", past), ("ACCEPTED", future),
            ("ACCEPTED", past), ("RELEASED", None),
            ("RELEASED", past), ("CONSUMED", past),
            ("REJECTED", past), ("RETURNED", None),
            ("EXPIRED", None),
        ]
        supplier = sm.Supplier(supplier_code=f"SUP-{tag}",
                               legal_name=f"Supplier {tag}")
        db.add(supplier)
        db.flush()
        grn = sm.GrnReceipt(grn_number=f"GRN-{tag}",
                            client_event_id=f"grn-{tag}",
                            supplier_id=supplier.id,
                            received_by=qe.id)
        db.add(grn)
        db.flush()
        for i, (status, expiry) in enumerate(batches):
            db.add(sm.MaterialBatch(
                internal_lot_code=f"SUM-{tag[:4]}-{i}",
                grn_id=grn.id, supplier_id=supplier.id,
                part_id=part_id, material_category="RAW_MATERIAL",
                supplier_batch_no=f"SUM-LOT-{tag}-{i}",
                qty_received=Decimal("10"),
                qty_quarantined=Decimal("10"),
                iqc_status=status, expiry_date=expiry))
        db.commit()
        return part_id, qe.id
    finally:
        db.close()


def test_containment_summary_matches_python_computation(client, tokens):
    _seed_summary_rows()
    from app import containment_models as cm
    from app import containment_service as svc

    db = _db()
    try:
        now = datetime.now(timezone.utc)
        open_rows = (db.query(cm.QuarantineRecord)
                     .filter(cm.QuarantineRecord.status.in_(
                         cm.OPEN_QUARANTINE_STATUSES)).all())
        expected = {
            "open_holds": len(open_rows),
            "qty_held": float(sum(
                (Decimal(str(r.qty_remaining)) for r in open_rows),
                Decimal("0"))),
            "aging_over_24h": sum(
                1 for r in open_rows
                if r.created_at is not None
                and (r.created_at.replace(tzinfo=timezone.utc)
                     if r.created_at.tzinfo is None else r.created_at)
                < now - timedelta(hours=24)),
            "released_7d": sum(
                1 for r in db.query(cm.QuarantineRecord).all()
                if r.released_at is not None
                and (r.released_at.replace(tzinfo=timezone.utc)
                     if r.released_at.tzinfo is None
                     else r.released_at) >= now - timedelta(days=7)),
        }
        assert svc.summary(db) == expected
    finally:
        db.close()


def test_ncr_summary_matches_python_computation(client, tokens):
    _seed_summary_rows()
    from app import ncr_models as nm
    from app import ncr_service as svc

    db = _db()
    try:
        for exclude_scar in (False, True):
            open_rows = (db.query(nm.NcrRecord)
                         .filter(nm.NcrRecord.status == "OPEN")
                         .all())
            if exclude_scar:
                open_rows = [r for r in open_rows
                             if r.ncr_kind != "SUPPLIER_SCAR"]
            closed = (db.query(nm.NcrRecord)
                      .filter(nm.NcrRecord.status == "CLOSED",
                              nm.NcrRecord.closed_at.isnot(None))
                      .all())
            days = []
            for r in closed:
                created = r.created_at
                closed_at = r.closed_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if closed_at.tzinfo is None:
                    closed_at = closed_at.replace(tzinfo=timezone.utc)
                days.append(
                    (closed_at - created).total_seconds() / 86400)
            tat = round(sum(days) / len(days), 2) if days else None
            result = svc.summary(db, exclude_scar=exclude_scar)
            assert result["open_ncrs"] == len(open_rows)
            assert result["open_major_critical"] == sum(
                1 for r in open_rows if svc._requires_full(r))
            assert result["open_minor"] == sum(
                1 for r in open_rows if not svc._requires_full(r))
            assert result["avg_closure_days"] == tat
            assert set(result) == {
                "open_ncrs", "open_major_critical", "open_minor",
                "overdue_capas", "avg_closure_days",
                "repeat_root_causes"}
    finally:
        db.close()


def test_incoming_dashboard_matches_python_computation(client, tokens):
    _seed_summary_rows()
    from app import sqm_models as sm
    from app import sqm_service as svc

    db = _db()
    try:
        now = svc._now()
        eff = [svc._effective_lot_status(b, now)
               for b in db.query(sm.MaterialBatch).all()]
        decided = sum(1 for e in eff
                      if e in svc.DECIDED_LOT_STATUSES)
        accepted = sum(1 for e in eff
                       if e in svc.ACCEPTED_LOT_STATUSES)
        result = svc.incoming_dashboard(db)
        assert result["iqc_pending_count"] == sum(
            1 for e in eff if e == "PENDING_IQC")
        assert result["iqc_on_hold_count"] == sum(
            1 for e in eff if e == "ON_HOLD")
        assert result["expired_lots"] == sum(
            1 for e in eff if e == "EXPIRED")
        assert result["decided_lots"] == decided
        assert result["acceptance_rate"] == svc._round(
            accepted / decided * 100 if decided else None)
    finally:
        db.close()
