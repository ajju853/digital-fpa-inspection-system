"""Scope 10+11 — data correctness + performance regressions.

- First-pass rate is PRD §12 (approved without review / submitted),
  not approval_rate (approved / decided).
- Intelligence trend buckets are IST calendar days (an inspection
  submitted 20:00 UTC = 01:30 IST next day belongs to the IST day),
  reconciled against raw SQL.
- Pagination: unbounded page is a 422 (offset overflow / scan DoS),
  cursor timestamps parse as UTC instants.
"""
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text

from tests.conftest import auth

IST = ZoneInfo("Asia/Kolkata")


def _refs(client, tokens):
    from app import models
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        machine = db.query(models.Machine).order_by(models.Machine.code).first()
        tv = db.query(models.InspectionTemplateVersion).first()
        revision = db.query(models.PartRevision).first()
        checkpoint = db.query(models.Checkpoint).order_by(
            models.Checkpoint.code).first()
        refs = {
            "machine_id": machine.id, "area_id": machine.area_id,
            "tv_id": tv.id,
            "revision_id": revision.id if revision else None,
            "checkpoint_id": checkpoint.id if checkpoint else None,
            "inspector_id": uuid.UUID(tokens["inspector01"]["user"]["id"]),
            "reviewer_id": uuid.UUID(tokens["qe01"]["user"]["id"]),
        }
    finally:
        db.close()
    if refs["revision_id"] is None:
        part = client.post(
            "/api/v1/parts", headers=auth(tokens, "admin"),
            json={"part_number": f"PN-S1011-{uuid.uuid4().hex[:6]}",
                  "name": "Scope1011 Bracket", "revision_code": "A"})
        assert part.status_code == 201, part.text
        refs["revision_id"] = uuid.UUID(part.json()["revisions"][0]["id"])
    return refs


def _insert(refs, status, created, submitted, reviews=()):
    from app import models
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        insp = models.Inspection(
            machine_id=refs["machine_id"], area_id=refs["area_id"],
            part_revision_id=refs["revision_id"],
            template_version_id=refs["tv_id"],
            inspector_id=refs["inspector_id"], status=status,
            created_at=created, updated_at=created,
            submitted_at=submitted)
        db.add(insp)
        db.flush()
        for action, from_status, to_status in reviews:
            db.add(models.QualityReview(
                inspection_id=insp.id, reviewer_id=refs["reviewer_id"],
                action=action, from_status=from_status,
                to_status=to_status, comment="scope10-11 test",
                created_at=created, updated_at=created))
        db.commit()
        return insp.id
    finally:
        db.close()


def test_first_pass_rate_is_approved_without_review_over_submitted(
        client, tokens):
    refs = _refs(client, tokens)
    # Isolated 2020 cohort so the date-ranged dashboard sees only these.
    base = datetime(2020, 1, 15, 10, 0, tzinfo=timezone.utc)
    sub = base + timedelta(hours=1)
    _insert(refs, "APPROVED", base, sub)                       # first pass
    _insert(refs, "APPROVED", base, sub,
            reviews=[("COMMENT", "APPROVED", "APPROVED")])     # first pass
    _insert(refs, "APPROVED", base, sub,
            reviews=[("APPROVE", "UNDER_REVIEW", "APPROVED")])  # reviewed
    _insert(refs, "CLOSED", base, sub,
            reviews=[("CLOSE", "APPROVED", "CLOSED")])         # first pass
    _insert(refs, "CLOSED", base, sub,
            reviews=[("CLOSE", "REJECTED", "CLOSED")])         # not
    _insert(refs, "REJECTED", base, sub)                       # not
    _insert(refs, "UNDER_REVIEW", base, sub)                   # not
    _insert(refs, "DRAFT", base, None)                         # not submitted
    _insert(refs, "PENDING", base, None)                       # not submitted

    r = client.get(
        "/api/v1/dashboard/summary"
        "?date_from=2020-01-15T00:00:00Z&date_to=2020-01-15T23:59:59Z",
        headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["total"] == 9
    assert d["submitted_count"] == 7
    assert d["first_pass_approved"] == 3
    assert d["first_pass_rate"] == round(3 / 7, 4)
    # approval_rate keeps its own (different) meaning: 3 / (3 + 1).
    assert d["approval_rate"] == round(3 / 4, 4)
    assert d["first_pass_rate"] != d["approval_rate"]


def test_intelligence_trend_buckets_are_ist_days(client, tokens):
    refs = _refs(client, tokens)
    assert refs["checkpoint_id"] is not None
    # 20:00 UTC yesterday = 01:30 IST today. UTC bucketing would put
    # this NG inspection in yesterday's bucket; IST puts it today.
    today_ist = datetime.now(timezone.utc).astimezone(IST).date()
    submitted = datetime(today_ist.year, today_ist.month, today_ist.day,
                         1, 30, tzinfo=IST).astimezone(timezone.utc)
    insp_id = _insert(refs, "REJECTED", submitted, submitted)

    from app import models
    from app.database import SessionLocal, engine
    db = SessionLocal()
    try:
        db.add(models.InspectionCheckpoint(
            inspection_id=insp_id, checkpoint_id=refs["checkpoint_id"],
            verdict="NG", result_value="NG"))
        db.commit()
    finally:
        db.close()

    r = client.get("/api/v1/intelligence/dashboard?days=7",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    trends = r.json()["historical_trends"]
    assert len(trends) == 7
    assert trends[-1]["date"] == today_ist.isoformat()
    # Reconcile today's bucket against raw SQL (IST day via +05:30).
    with engine.connect() as conn:
        expected = conn.execute(text(
            "SELECT count(DISTINCT i.id) FROM inspections i "
            "JOIN inspection_checkpoints c ON c.inspection_id = i.id "
            "WHERE (c.verdict = 'NG' OR (c.verdict = 'UNSET' "
            "AND upper(c.result_value) = 'NG')) "
            "AND i.submitted_at IS NOT NULL AND i.status != 'DRAFT' "
            "AND date(i.submitted_at, '+5 hours', '+30 minutes') = :day "
            "AND i.id NOT IN (SELECT inspection_id FROM "
            "inspection_revisions WHERE superseding_inspection_id "
            "IS NOT NULL AND status = 'COMPLETED')"),
            {"day": today_ist.isoformat()}).scalar()
    assert trends[-1]["inspections_with_ng"] == expected >= 1


def test_pagination_bounds_and_cursor_utc(client, tokens):
    headers = auth(tokens, "qm01")
    for path in ("/api/v1/inspections?page=100001",
                 "/api/v1/inspections?page=99999999999999999999",
                 "/api/v1/machines?page=100001",
                 "/api/v1/parts?page=100001",
                 "/api/v1/users?page=100001"):
        r = client.get(path, headers=headers)
        assert r.status_code == 422, (path, r.status_code, r.text[:200])
    # page=9999 stays a valid empty page (existing contract).
    r = client.get("/api/v1/machines?page=9999&page_size=10",
                   headers=headers)
    assert r.status_code == 200 and r.json()["data"] == []

    from app.deps import cursor_datetime
    naive = cursor_datetime("2026-12-27T01:30:00")
    assert naive == datetime(2026, 12, 27, 1, 30, tzinfo=timezone.utc)
    offset = cursor_datetime("2026-12-27T07:00:00+05:30")
    assert offset == datetime(2026, 12, 27, 1, 30, tzinfo=timezone.utc)
