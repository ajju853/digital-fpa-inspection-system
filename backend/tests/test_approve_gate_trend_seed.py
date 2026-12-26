"""APPROVE completeness gate (same as submit), dashboard trend zero-fill
to today, and fresh DEMO seed dates / 41-machine purity."""
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

from app import models
from app.database import Base, SessionLocal
from tests.conftest import attach_barcode_photos, auth
from tests.test_api import _create_draft
from tests.test_mandatory_gates import _fill_all, _grade_and_barcodes, _submit


def _under_review(client, tokens, machine_code):
    insp = _create_draft(client, tokens, machine_code)
    version = _fill_all(client, tokens, insp)
    version, _ = _grade_and_barcodes(client, tokens, insp, version)
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "UNDER_REVIEW", resp.text
    return insp


def _approve(client, tokens, insp):
    return client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       headers=auth(tokens, "qe01"),
                       json={"action": "APPROVE", "comment": "gate check"})


def _status(client, tokens, insp):
    return client.get(f"/api/v1/inspections/{insp['id']}",
                      headers=auth(tokens, "qe01")).json()["status"]


def test_approve_succeeds_when_complete(client, tokens):
    insp = _under_review(client, tokens, "MLD-16")
    resp = _approve(client, tokens, insp)
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "APPROVED"


def test_approve_blocked_unset_required_verdict(client, tokens):
    insp = _under_review(client, tokens, "MLD-17")
    db = SessionLocal()
    try:
        row = (db.query(models.InspectionCheckpoint)
               .join(models.Checkpoint)
               .filter(models.InspectionCheckpoint.inspection_id == uuid.UUID(insp["id"]),
                       models.Checkpoint.code == "CP-03").first())
        row.verdict = "UNSET"
        db.commit()
    finally:
        db.close()
    resp = _approve(client, tokens, insp)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "INCOMPLETE_INSPECTION"
    assert "checkpoint:CP-03" in resp.json()["error"]["details"]["missing"]
    assert _status(client, tokens, insp) == "UNDER_REVIEW"


def test_approve_blocked_missing_required_checkpoint_row(client, tokens):
    insp = _under_review(client, tokens, "MLD-18")
    db = SessionLocal()
    try:
        row = (db.query(models.InspectionCheckpoint)
               .join(models.Checkpoint)
               .filter(models.InspectionCheckpoint.inspection_id == uuid.UUID(insp["id"]),
                       models.Checkpoint.code == "CP-07").first())
        db.delete(row)
        db.commit()
    finally:
        db.close()
    resp = _approve(client, tokens, insp)
    assert resp.status_code == 422, resp.text
    assert "checkpoint:CP-07" in resp.json()["error"]["details"]["missing"]
    assert _status(client, tokens, insp) == "UNDER_REVIEW"


@pytest.mark.parametrize("btype,machine", [
    ("INTERNAL", "MLD-19"), ("EXTERNAL", "MLD-20"), ("BIN_CARD", "MLD-21")])
def test_approve_blocked_missing_each_barcode_photo(client, tokens, btype, machine):
    insp = _under_review(client, tokens, machine)
    db = SessionLocal()
    try:
        photo = (db.query(models.InspectionPhoto)
                 .filter_by(inspection_id=uuid.UUID(insp["id"]),
                            photo_type=f"BARCODE_{btype}").first())
        assert photo is not None and photo.upload_status == "READY"
        db.delete(photo)
        db.commit()
    finally:
        db.close()
    resp = _approve(client, tokens, insp)
    assert resp.status_code == 422, resp.text
    assert f"barcode_photo:{btype}" in resp.json()["error"]["details"]["missing"]
    assert _status(client, tokens, insp) == "UNDER_REVIEW"


def test_dashboard_trend_zero_filled_through_today(client, tokens):
    summary = client.get("/api/v1/dashboard/summary",
                         headers=auth(tokens, "qm01"))
    assert summary.status_code == 200, summary.text
    trend = summary.json()["trend"]
    # Trend buckets are IST calendar dates (UI displays DD/MM/YYYY IST).
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    assert trend[-1]["date"] == today.isoformat()
    dates = [datetime.fromisoformat(t["date"]).date() for t in trend]
    assert dates == sorted(dates)
    assert all((b - a).days == 1 for a, b in zip(dates, dates[1:]))
    assert len(trend) >= 31


def _temp_db():
    tmp = tempfile.mkdtemp()
    engine = create_engine(f"sqlite:///{tmp}/demo.db")
    Base.metadata.create_all(bind=engine)
    return tmp, sessionmaker(bind=engine)()


def test_demo_seed_fresh_dates_41_machines_no_e2e_and_trend_current():
    from app.routers_platform import dashboard_summary
    from seed.demo import generate
    from seed.validation import validate

    tmp, db = _temp_db()
    now = datetime.now(timezone.utc)
    summary = generate(db, target_inspections=210,
                       storage_dir=f"{tmp}/storage", now=now)
    assert summary["created"] == 210
    assert summary["machines"] == 41
    assert db.query(models.Machine).count() == 41
    assert not [m for m in db.query(models.Machine).all()
                if m.code.upper().startswith("E2E")
                or "E2E" in (m.name or "").upper()]
    by_area = dict(db.query(models.ProductionArea.code,
                            func.count(models.Machine.id))
                   .join(models.Machine,
                         models.Machine.area_id == models.ProductionArea.id)
                   .group_by(models.ProductionArea.code).all())
    assert by_area == {"MOULDING": 29, "ASSEMBLY_ONLINE": 7, "FIREWALL": 5}
    latest = db.query(func.max(models.Inspection.created_at)).scalar()
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    assert latest >= now - timedelta(days=2), latest
    # Every day of the last 30 days has demo inspections.
    days = {d for (d,) in db.query(func.date(models.Inspection.created_at))
            .filter(models.Inspection.created_at >= now - timedelta(days=30))
            .distinct().all()}
    expected = {(now.date() - timedelta(days=i)).isoformat()
                for i in range(30)}
    assert expected.issubset({str(d) for d in days}), expected - {str(d) for d in days}
    report = validate(db)
    assert report["passed"], report["checks"]
    # Trend endpoint logic on this seeded DB runs through today.
    dash = dashboard_summary(date_from=None, date_to=None, user=None, db=db)
    assert dash["trend"][-1]["date"] == now.astimezone(
        ZoneInfo("Asia/Kolkata")).date().isoformat()
    assert sum(t["total"] for t in dash["trend"]) > 0
    # Idempotent same-day re-run creates nothing.
    again = generate(db, target_inspections=210,
                     storage_dir=f"{tmp}/storage", now=now)
    assert again["created"] == 0 and not again["freshness_topup"]
    db.close()


def test_demo_seed_stale_db_gets_freshness_topup_and_skips_e2e_machine():
    from app.seed import seed as base_seed
    from seed.demo import generate
    from seed.validation import validate

    tmp, db = _temp_db()
    base_seed(db, demo_users=False)
    area = db.query(models.ProductionArea).filter_by(code="MOULDING").first()
    e2e = models.Machine(area_id=area.id, code="E2E-999999",
                         name="E2E Test Machine (DEMO)", is_active=False)
    db.add(e2e)
    db.commit()

    now = datetime.now(timezone.utc)
    stale = generate(db, target_inspections=70, storage_dir=f"{tmp}/storage",
                     now=now - timedelta(days=10))
    assert stale["machines"] == 41  # E2E machine never seeded onto
    assert db.query(models.Inspection).filter_by(machine_id=e2e.id).count() == 0

    fresh = generate(db, target_inspections=70, storage_dir=f"{tmp}/storage",
                     now=now)
    assert fresh["freshness_topup"] and fresh["created"] == 350
    latest = db.query(func.max(models.Inspection.created_at)).scalar()
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    assert latest >= now - timedelta(days=2), latest
    # Validation flags the pre-existing E2E pollution instead of hiding it.
    report = validate(db)
    assert not report["checks"]["no_e2e_machines"]["ok"]
    db.close()
