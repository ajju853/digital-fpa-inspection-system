"""GROUP H: PATROL/CHANGEOVER inspections must never pollute FPA KPIs.

Quality Intelligence (detection, dashboard analytics, defect history,
machine health, shift handover) and the repeat-defect warning count
inspection_kind='FPA' only — the same rule routers_platform/shop_floor
already apply. Synthetic data in the isolated test DB only; each test
uses its own machine + checkpoint so shared state cannot leak in.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _setup(db, tag):
    """Fresh machine/part/revision/checkpoint, unique per test."""
    from app import models
    suffix = uuid.uuid4().hex[:8]
    area = db.query(models.ProductionArea).filter_by(code="FIREWALL").first()
    machine = models.Machine(area_id=area.id, code=f"GH-{tag}-{suffix}",
                             name=f"GROUP H test machine {tag}")
    part = models.Part(part_number=f"GH-PART-{tag}-{suffix}",
                       name="GROUP H synthetic test part")
    checkpoint = models.Checkpoint(code=f"GH-{suffix}"[:16])
    db.add_all([machine, part, checkpoint])
    db.flush()
    revision = models.PartRevision(part_id=part.id, revision_code="A",
                                   is_current=True)
    db.add(revision)
    db.flush()
    return machine, part, revision, checkpoint


def _inspection(db, machine, revision, checkpoint, *, kind, when,
                status="UNDER_REVIEW", ng=True):
    from app import models
    template_version = (db.query(models.InspectionTemplateVersion)
                        .filter_by(status="PUBLISHED").first())
    inspector = db.query(models.User).filter_by(username="inspector01").first()
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id,
        template_version_id=template_version.id,
        inspector_id=inspector.id, status=status, submitted_at=when,
        inspection_kind=kind,
        inspection_number=f"GH-{uuid.uuid4().hex[:10]}")
    db.add(insp)
    db.flush()
    db.add(models.InspectionCheckpoint(
        inspection_id=insp.id, checkpoint_id=checkpoint.id,
        verdict="NG" if ng else "PASS",
        result_value="NG" if ng else "OK",
        remark="synthetic GROUP H NG" if ng else None,
        snapshot={"is_enabled": True, "label": checkpoint.code}))
    db.flush()
    return insp


def _seed(tag, plan):
    """plan: list of (kind, count, status). Returns ids dict."""
    db = _db()
    try:
        machine, part, revision, checkpoint = _setup(db, tag)
        now = datetime.now(timezone.utc)
        minute = 0
        for kind, count, status in plan:
            for _ in range(count):
                minute += 5
                _inspection(db, machine, revision, checkpoint, kind=kind,
                            when=now - timedelta(minutes=minute),
                            status=status)
        db.commit()
        return {"machine_id": machine.id, "machine_code": machine.code,
                "area_id": machine.area_id, "part_id": part.id,
                "checkpoint_code": checkpoint.code}
    finally:
        db.close()


def test_detection_dashboard_and_defect_history_count_fpa_only(client, tokens):
    # 3 PATROL + 3 CHANGEOVER NG would each hit the DEMO threshold (3)
    # on their own; only 1 real FPA NG exists, so no alert may raise
    # and every KPI must show exactly that one FPA record.
    ids = _seed("DET", [("PATROL", 3, "UNDER_REVIEW"),
                        ("CHANGEOVER", 3, "UNDER_REVIEW"),
                        ("FPA", 1, "UNDER_REVIEW")])
    r = client.post("/api/v1/intelligence/alerts/run-detection",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    mine = [a for a in r.json()["alerts_created"] + r.json()["alerts_updated"]
            if a["checkpoint_code"] == ids["checkpoint_code"]]
    assert mine == []

    r = client.get("/api/v1/intelligence/dashboard?days=7",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    frequent = {row["checkpoint_code"]: row["ng_count"]
                for row in r.json()["most_frequent_ng_checkpoints"]}
    assert frequent.get(ids["checkpoint_code"]) == 1

    r = client.get(
        f"/api/v1/intelligence/defect-history?machine_id={ids['machine_id']}",
        headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert len(r.json()) == 1
    assert r.json()[0]["checkpoint_code"] == ids["checkpoint_code"]


def test_machine_health_counts_fpa_only(client, tokens):
    ids = _seed("HEALTH", [("PATROL", 4, "REJECTED"),
                           ("CHANGEOVER", 2, "REJECTED"),
                           ("FPA", 2, "APPROVED")])
    r = client.get(
        f"/api/v1/intelligence/machine-health/{ids['machine_id']}"
        "?period_type=WEEKLY", headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert r.json()["inspection_count"] == 2


def test_shift_handover_summary_and_pending_count_fpa_only(client, tokens):
    ids = _seed("HAND", [("PATROL", 2, "UNDER_REVIEW"),
                         ("CHANGEOVER", 1, "REJECTED"),
                         ("FPA", 1, "UNDER_REVIEW")])
    from app.intelligence.shift_handover import _summary_for_period
    db = _db()
    try:
        now = datetime.now(timezone.utc)
        summary, items = _summary_for_period(
            db, ids["area_id"], now - timedelta(days=1),
            now + timedelta(hours=1))
    finally:
        db.close()
    # Area may carry other tests' FPA rows, but this checkpoint's NG
    # summary and the pending items for this machine are FPA-only.
    ng = {row["checkpoint_code"]: row["ng_count"]
          for row in summary["ng_checkpoint_summary"]}
    assert ng.get(ids["checkpoint_code"]) == 1
    pending_mine = [i for i in items if i[0] == "PENDING_REVIEW"
                    and (i[4] or {}).get("machine_code") == ids["machine_code"]]
    assert len(pending_mine) == 1


def test_repeat_defect_warning_ignores_patrol_and_changeover(client, tokens):
    ids = _seed("RDW", [("PATROL", 3, "UNDER_REVIEW"),
                        ("CHANGEOVER", 2, "UNDER_REVIEW")])
    r = client.get(
        f"/api/v1/machines/{ids['machine_id']}/repeat-defects"
        f"?part_id={ids['part_id']}", headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["has_warning"] is False
    for scope in ("machine_history", "machine_part_history", "part_history"):
        assert body[scope]["inspections_considered"] == 0, scope
        assert body[scope]["checkpoints"] == [], scope
