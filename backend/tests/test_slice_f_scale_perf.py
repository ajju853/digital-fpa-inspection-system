"""Slice F scale/perf regressions (200 machines / 1000 parts /
10,000 inspections probe on an isolated temp DB; see
perf/scale_slice_f.py).

- Dashboard fingerprint indexes exist (warm cache hit must not scan
  inspection_checkpoints for max(updated_at)).
- FPA-only checkpoint aggregates (dashboard OK/NG + NG pareto, no
  date range) exclude PATROL/CHANGEOVER via total-minus-non-FPA and
  give identical figures to the old join.
- Register search (id-set rewrite) matches machine/part/inspector/
  area/batch exactly as the old 5-table join did; page-mode
  ids-first pagination keeps total/order/has_more truthful.
- Dashboard cache still invalidates on a machine rename (label
  fingerprint is now count+max(updated_at), labels fetched on miss).
- TV patrol missed snapshot total == sum(per-machine).
"""
from sqlalchemy import inspect

from app.database import Base, SessionLocal, engine
from tests.conftest import auth

EXPECTED = {
    "inspections": {
        "ix_insp_updated_at": ["updated_at"],
        "ix_insp_kind_id": ["inspection_kind", "id"],
        "ix_insp_machine_created": ["machine_id", "created_at", "id",
                                    "inspection_kind"],
        "ix_insp_register_search": ["created_at", "id",
                                    "inspection_number", "batch_lot",
                                    "machine_id", "area_id",
                                    "part_revision_id", "inspector_id"],
    },
    "inspection_checkpoints": {
        "ix_insp_cp_updated_at": ["updated_at"],
    },
    "quality_reviews": {
        "ix_review_updated_at": ["updated_at"],
    },
}


def test_slice_f_indexes_in_metadata_and_db():
    inspector = inspect(engine)
    for table, indexes in EXPECTED.items():
        # DESC columns live in idx.expressions, plain ones in columns;
        # expressions preserves declared order for both.
        meta = {idx.name: [e.name if hasattr(e, "name")
                           else str(e.element)
                           for e in idx.expressions]
                for idx in Base.metadata.tables[table].indexes}
        live = {idx["name"]: idx["column_names"]
                for idx in inspector.get_indexes(table)}
        for name, columns in indexes.items():
            assert meta.get(name) == columns, (table, name, meta)
            assert live.get(name) == columns, (table, name, live)


def _insert(db, kind, number, verdict, batch=None, machine=None,
            part_rev=None, inspector=None):
    from app import models
    machine = machine or db.query(models.Machine).order_by(
        models.Machine.code).first()
    inspector = inspector or db.query(models.User).filter_by(
        username="inspector01").one()
    part_rev = part_rev or db.query(models.PartRevision).first()
    tmpl = db.query(models.InspectionTemplateVersion).first()
    checkpoint = (db.query(models.Checkpoint)
                  .order_by(models.Checkpoint.code).first())
    insp = models.Inspection(
        inspection_number=number, machine_id=machine.id,
        area_id=machine.area_id, part_revision_id=part_rev.id,
        template_version_id=tmpl.id, inspector_id=inspector.id,
        status="REJECTED", inspection_kind=kind, batch_lot=batch)
    db.add(insp)
    db.flush()
    if verdict:
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=checkpoint.id,
            verdict=verdict, snapshot={}))
    db.commit()
    return insp, checkpoint.code


def test_pareto_and_ok_ng_exclude_non_fpa(client, tokens):
    db = SessionLocal()
    try:
        _insert(db, "FPA", "SLF-FPA-1", "NG")
        _insert(db, "FPA", "SLF-FPA-2", "PASS")
        before_pareto = client.get(
            "/api/v1/dashboard/ng-pareto",
            headers=auth(tokens, "qm01")).json()
        before_summary = client.get(
            "/api/v1/dashboard/summary",
            headers=auth(tokens, "qm01")).json()
        _insert(db, "PATROL", "SLF-PAT-1", "NG")
        _insert(db, "CHANGEOVER", "SLF-CHG-1", "NG")
        _insert(db, "PATROL", "SLF-PAT-2", "PASS")
    finally:
        db.close()
    after_pareto = client.get("/api/v1/dashboard/ng-pareto",
                              headers=auth(tokens, "qm01")).json()
    after_summary = client.get("/api/v1/dashboard/summary",
                               headers=auth(tokens, "qm01")).json()
    assert after_pareto == before_pareto
    assert after_summary["ok_vs_ng"] == before_summary["ok_vs_ng"]
    assert sum(r["ng_count"] for r in after_pareto) >= 1


def test_register_search_and_page_mode(client, tokens):
    from app import models
    db = SessionLocal()
    try:
        area = db.query(models.ProductionArea).order_by(
            models.ProductionArea.code).first()
        machine = models.Machine(area_id=area.id, code="SLF-MACH-99",
                                 name="SliceF Unique Machine")
        part = models.Part(part_number="SLF-PART-99",
                           name="SliceF Unique Part")
        db.add_all([machine, part])
        db.flush()
        rev = models.PartRevision(part_id=part.id, revision_code="A",
                                  is_current=True)
        db.add(rev)
        db.commit()
        for i in range(3):
            _insert(db, "FPA", f"SLF-SRCH-{i}", None,
                    batch="SLF-LOT-77", machine=machine, part_rev=rev)
    finally:
        db.close()

    def search(term, **extra):
        r = client.get("/api/v1/inspections",
                       params={"search": term, "limit": 25, **extra},
                       headers=auth(tokens, "qm01"))
        assert r.status_code == 200, r.text
        return r.json()

    for term in ("SLF-LOT-77", "SLF-MACH-99", "Unique Machine",
                 "SLF-PART-99", "Unique Part", "SLF-SRCH-1"):
        body = search(term)
        numbers = {row["inspection_number"] for row in body["data"]}
        expected = ({"SLF-SRCH-1"} if term == "SLF-SRCH-1" else
                    {"SLF-SRCH-0", "SLF-SRCH-1", "SLF-SRCH-2"})
        assert numbers == expected, (term, numbers)
    assert search("no-such-thing-xyz")["data"] == []

    # Page mode: ids-first offset paging, truthful total/order.
    page1 = search("SLF-LOT-77", page=1, page_size=2)
    page2 = search("SLF-LOT-77", page=2, page_size=2)
    assert page1["total"] == 3 and page1["has_more"] is True
    assert page2["total"] == 3 and page2["has_more"] is False
    assert len(page1["data"]) == 2 and len(page2["data"]) == 1
    ids = [r["id"] for r in page1["data"] + page2["data"]]
    assert len(set(ids)) == 3
    cursor_ids = [r["id"] for r in search("SLF-LOT-77")["data"]]
    assert ids == cursor_ids


def test_dashboard_cache_invalidates_on_machine_rename(client, tokens):
    from app import models
    db = SessionLocal()
    try:
        _insert(db, "FPA", "SLF-RENAME-1", "PASS")
        machine = db.query(models.Machine).order_by(
            models.Machine.code).first()
        old_code = machine.code
    finally:
        db.close()
    before = client.get("/api/v1/dashboard/summary",
                        headers=auth(tokens, "qm01")).json()
    assert any(m["machine_code"] == old_code for m in before["by_machine"])
    db = SessionLocal()
    try:
        machine = db.query(models.Machine).filter_by(
            code=old_code).one()
        machine.code = "SLF-RENAMED-1"
        db.commit()
    finally:
        db.close()
    after = client.get("/api/v1/dashboard/summary",
                       headers=auth(tokens, "qm01")).json()
    codes = {m["machine_code"] for m in after["by_machine"]}
    assert "SLF-RENAMED-1" in codes
    assert old_code not in codes


def test_patrol_missed_snapshot_total_matches_by_machine(client, tokens):
    from app.patrol_service import patrol_missed_snapshot
    db = SessionLocal()
    try:
        total, by_machine = patrol_missed_snapshot(db)
    finally:
        db.close()
    assert total == sum(by_machine.values())
    tv = client.get("/api/v1/dashboard/shop-floor/public")
    assert tv.status_code == 200, tv.text
    assert tv.json()["patrol_missed_count"] == total
