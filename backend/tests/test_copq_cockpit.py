"""Module 3 COPQ Cockpit: honest money, snapshot pricing, RBAC.

Synthetic data in the isolated test DB only. Each test uses its own
machine/part so shared module state cannot create false history;
summary assertions are scoped through pareto/ledger filters or
deltas where the module DB is shared.
"""
import importlib.util
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from tests.conftest import auth, login
from tests.test_repeat_defect_warning_change_trigger import (
    _db, _machine_part)


def fresh(tag):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, tag)
        db.commit()
        return machine.id, part.id, rev.id, machine.area_id
    finally:
        db.close()


def hold(client, tokens, machine_id, part_id, rev_id, qty=40,
         reason="NG flash on first piece"):
    r = client.post("/api/v1/containment",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"evt-{uuid.uuid4().hex}",
                        "machine_id": str(machine_id),
                        "part_id": str(part_id),
                        "part_revision_id": str(rev_id),
                        "batch_lot": "LOT-COPQ-1", "qty_initial": qty,
                        "qty_unit": "PCS",
                        "current_location": "Red Cage B2",
                        "reason": reason})
    assert r.status_code == 201, r.text
    return r.json()


def dispose(client, tokens, who, hold_id, disposition, version=1,
            **over):
    body = {"disposition": disposition,
            "client_event_id": f"evt-{uuid.uuid4().hex}",
            "expected_version": version, "remarks": "disposed"}
    body.update(over)
    return client.post(f"/api/v1/containment/{hold_id}/dispose",
                       headers=auth(tokens, who), json=body), body


def ledger(client, tokens, who="qm01", status="ALL"):
    r = client.get(f"/api/v1/copq/ledger?status={status}&limit=200",
                   headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def entries_for(client, tokens, part_id):
    return [e for e in ledger(client, tokens)
            if e["part_id"] == str(part_id)]


def test_rbac_read_qe_qm_admin_configure_qm_only(client, tokens):
    for who in ("qe01", "qm01", "admin"):
        r = client.get("/api/v1/copq/summary?period=30d",
                       headers=auth(tokens, who))
        assert r.status_code == 200, (who, r.text)
    r = client.get("/api/v1/copq/summary",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
    store = {"Authorization":
             f"Bearer {login(client, 'store01')['access_token']}"}
    assert client.get("/api/v1/copq/summary",
                      headers=store).status_code == 403
    _, part_id, _, _ = fresh("COPQRBAC")
    body = {"part_id": str(part_id), "standard_cost_inr": 100}
    for who in ("qe01", "admin", "inspector01"):
        r = client.post("/api/v1/copq/cost-master",
                        headers=auth(tokens, who), json=body)
        assert r.status_code == 403, (who, r.text)
    r = client.post("/api/v1/copq/cost-master",
                    headers=auth(tokens, "qm01"), json=body)
    assert r.status_code == 201, r.text
    assert r.json()["standard_cost_inr"] == "100.00"
    assert r.json()["is_demo"] is False


def test_scrap_unpriced_then_reprice_never_fake_zero(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("COPQUNP")
    h = hold(client, tokens, machine_id, part_id, rev_id, qty=10)
    r, _ = dispose(client, tokens, "qe01", h["id"], "SCRAP", qty=10)
    assert r.status_code == 200, r.text
    rows = entries_for(client, tokens, part_id)
    assert len(rows) == 1
    assert rows[0]["cost_status"] == "UNPRICED"
    assert rows[0]["total_inr"] is None
    assert rows[0]["failure_bucket"] == "INTERNAL"
    # QM adds the cost master with audited re-price of UNPRICED.
    r = client.post("/api/v1/copq/cost-master",
                    headers=auth(tokens, "qm01"), json={
                        "part_id": str(part_id),
                        "standard_cost_inr": 250, "salvage_value_inr": 50,
                        "is_demo": True, "reprice_unpriced": True})
    assert r.status_code == 201, r.text
    assert r.json()["repriced_unpriced"] == 1
    rows = entries_for(client, tokens, part_id)
    assert rows[0]["cost_status"] == "PRICED"
    assert rows[0]["unit_cost_snapshot"] == "200.00"  # 250 - 50
    assert rows[0]["total_inr"] == "2000.00"  # 10 x 200
    assert rows[0]["is_demo"] is True
    # A later cost change never rewrites priced history.
    r = client.post("/api/v1/copq/cost-master",
                    headers=auth(tokens, "qm01"), json={
                        "part_id": str(part_id),
                        "standard_cost_inr": 999,
                        "reprice_unpriced": True})
    assert r.json()["repriced_unpriced"] == 0
    rows = entries_for(client, tokens, part_id)
    assert rows[0]["total_inr"] == "2000.00"
    # Audit trail carries both mutations.
    db = _db()
    try:
        from app import models
        actions = [a.action for a in db.query(models.AuditLog)
                   .filter_by(entity_type="part_cost_master").all()]
        assert actions.count("COPQ_COST_MASTER_CREATED") >= 2
    finally:
        db.close()


def test_scrap_priced_at_disposal_and_replay_idempotent(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("COPQSCR")
    r = client.post("/api/v1/copq/cost-master",
                    headers=auth(tokens, "qm01"), json={
                        "part_id": str(part_id),
                        "standard_cost_inr": 342.80,
                        "salvage_value_inr": 0})
    assert r.status_code == 201, r.text
    h = hold(client, tokens, machine_id, part_id, rev_id, qty=1000)
    event = f"evt-{uuid.uuid4().hex}"
    r, body = dispose(client, tokens, "qe01", h["id"], "SCRAP",
                      qty=1000, client_event_id=event)
    assert r.status_code == 200, r.text
    rows = entries_for(client, tokens, part_id)
    assert len(rows) == 1 and rows[0]["total_inr"] == "342800.00"
    # Replay of the same disposition event: no second ledger entry.
    r2 = client.post(f"/api/v1/containment/{h['id']}/dispose",
                     headers=auth(tokens, "qe01"), json=body)
    assert r2.status_code == 200, r2.text
    assert len(entries_for(client, tokens, part_id)) == 1


def test_rework_hours_times_rate_and_missing_hours_unpriced(
        client, tokens):
    machine_id, part_id, rev_id, area_id = fresh("COPQRWK")
    r = client.post("/api/v1/copq/rates", headers=auth(tokens, "qm01"),
                    json={"rate_type": "REWORK_HR",
                          "rate_inr_per_hr": 450})
    assert r.status_code == 201, r.text
    h = hold(client, tokens, machine_id, part_id, rev_id, qty=20)
    r, _ = dispose(client, tokens, "qe01", h["id"], "REWORK", qty=20,
                   rework_hours=2.5)
    assert r.status_code == 200, r.text
    rows = entries_for(client, tokens, part_id)
    assert len(rows) == 1
    assert rows[0]["cost_category"] == "REWORK"
    assert rows[0]["hours"] == "2.5"
    assert rows[0]["total_inr"] == "1125.00"  # 2.5h x 450
    # No hours recorded -> UNPRICED even though a rate exists.
    machine2, part2, rev2, _ = fresh("COPQRW2")
    h2 = hold(client, tokens, machine2, part2, rev2, qty=5)
    r, _ = dispose(client, tokens, "qe01", h2["id"], "REWORK", qty=5)
    assert r.status_code == 200, r.text
    rows2 = entries_for(client, tokens, part2)
    assert rows2[0]["cost_status"] == "UNPRICED"
    assert rows2[0]["total_inr"] is None
    # Bogus hours are rejected before any disposal happens.
    machine3, part3, rev3, _ = fresh("COPQRW3")
    h3 = hold(client, tokens, machine3, part3, rev3, qty=5)
    r, _ = dispose(client, tokens, "qe01", h3["id"], "REWORK", qty=5,
                   rework_hours=0)
    assert r.status_code == 422, r.text
    assert entries_for(client, tokens, part3) == []


def test_summary_pareto_periods_and_honest_no_data(client, tokens):
    from app.copq_service import fy_label, period_bounds
    assert period_bounds("fy", date(2027, 1, 2))[1] == date(2026, 4, 1)
    assert period_bounds("quarter", date(2027, 1, 2))[1] == \
        date(2027, 1, 1)  # FY Q4 Jan-Mar
    assert period_bounds("quarter", date(2026, 5, 15))[1] == \
        date(2026, 4, 1)  # FY Q1 Apr-Jun
    assert period_bounds("7d", date(2027, 1, 2))[1] == date(2026, 12, 27)
    assert fy_label(date(2027, 1, 2)) == "FY 2026-27"
    assert fy_label(date(2026, 4, 1)) == "FY 2026-27"

    machine_id, part_id, rev_id, _ = fresh("COPQSUM")
    client.post("/api/v1/copq/cost-master",
                headers=auth(tokens, "qm01"), json={
                    "part_id": str(part_id), "standard_cost_inr": 100,
                    "is_demo": True})
    h = hold(client, tokens, machine_id, part_id, rev_id, qty=30,
             reason="COPQSUM burr defect")
    dispose(client, tokens, "qe01", h["id"], "SCRAP", qty=30)
    r = client.get("/api/v1/copq/summary?period=fy",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["timezone"] == "Asia/Kolkata"
    assert body["by_category"]["SCRAP"]["priced_count"] >= 1
    assert body["demo_costs"] is True
    assert Decimal(body["total_inr"]) >= Decimal("3000")
    pareto = client.get(
        "/api/v1/copq/pareto?period=fy&group_by=defect&limit=50",
        headers=auth(tokens, "qm01")).json()
    mine = [row for row in pareto["rows"]
            if row["label"] == "COPQSUM burr defect"]
    assert mine and mine[0]["total_inr"] == "3000.00"
    assert mine[0]["share_pct"] is not None
    for group_by in ("machine", "part"):
        r = client.get(
            f"/api/v1/copq/pareto?period=30d&group_by={group_by}",
            headers=auth(tokens, "admin"))
        assert r.status_code == 200, r.text
    assert client.get("/api/v1/copq/summary?period=year",
                      headers=auth(tokens, "qm01")).status_code == 422
    assert client.get("/api/v1/copq/pareto?group_by=shift",
                      headers=auth(tokens, "qm01")).status_code == 422


def test_cost_master_validation_and_ledger_cursor(client, tokens):
    _, part_id, _, _ = fresh("COPQVAL")
    for body in ({"part_id": str(part_id), "standard_cost_inr": 0},
                 {"part_id": str(part_id), "standard_cost_inr": 100,
                  "salvage_value_inr": 101},
                 {"part_id": str(part_id), "standard_cost_inr": 100,
                  "salvage_value_inr": -1},
                 {"part_id": str(uuid.uuid4()),
                  "standard_cost_inr": 100},
                 {"part_id": str(part_id), "standard_cost_inr": "100"}):
        r = client.post("/api/v1/copq/cost-master",
                        headers=auth(tokens, "qm01"), json=body)
        assert r.status_code == 422, (body, r.text)
    r = client.post("/api/v1/copq/rates", headers=auth(tokens, "qm01"),
                    json={"rate_type": "OVERTIME_HR",
                          "rate_inr_per_hr": 100})
    assert r.status_code == 422, r.text
    # Cursor pagination walks without repeats.
    seen, cursor = [], None
    for _ in range(20):
        url = "/api/v1/copq/ledger?status=ALL&limit=2"
        if cursor:
            url += f"&cursor={cursor}"
        page = client.get(url, headers=auth(tokens, "qm01")).json()
        seen.extend(e["id"] for e in page["data"])
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert len(seen) == len(set(seen)) and len(seen) >= 2
    assert client.get("/api/v1/copq/ledger?status=BOGUS",
                      headers=auth(tokens, "qm01")).status_code == 422
    assert client.get("/api/v1/copq/ledger?cursor=garbage",
                      headers=auth(tokens, "qm01")).status_code == 422


def test_export_pdf_xlsx_and_rbac(client, tokens):
    for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF")):
        r = client.get(f"/api/v1/copq/export?format={fmt}&period=fy",
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text
        assert r.content.startswith(magic)
        assert f"copq-fy.{fmt}" in \
            r.headers["content-disposition"]
    assert client.get("/api/v1/copq/export?format=csv",
                      headers=auth(tokens, "qm01")).status_code == 422
    assert client.get("/api/v1/copq/export?format=pdf",
                      headers=auth(tokens,
                                   "inspector01")).status_code == 403


def test_no_ai_extractor_for_copq():
    # Financial data must not leak into the AI corpus: no copq
    # extractor/registration exists in the AI package.
    ai_dir = Path(__file__).resolve().parents[1] / "app" / "ai"
    for path in ai_dir.glob("*.py"):
        text = path.read_text()
        assert "copq" not in text.lower(), path
        assert "part_cost_masters" not in text, path


def test_migration_up_down_sqlite(tmp_path):
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    spec = importlib.util.spec_from_file_location(
        "mod3_copq_cockpit",
        Path(__file__).resolve().parents[1] / "alembic" / "versions"
        / "mod3_copq_cockpit.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.revision == "mod3_copq_cockpit"
    assert migration.down_revision == "mod2_skill_matrix"

    engine = sa.create_engine(f"sqlite:///{tmp_path}/mig.db")
    with engine.begin() as conn:
        # Stub parents the FKs point at (mod1/mod2 + base schema).
        for table in ("parts", "users", "production_areas", "machines"):
            conn.execute(sa.text(
                f"CREATE TABLE {table} (id CHAR(32) PRIMARY KEY)"))
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            migration.upgrade()
        tables = set(sa.inspect(conn).get_table_names())
        assert {"part_cost_masters", "copq_cost_rates",
                "copq_ledger_entries"} <= tables
        indexes = {i["name"] for i in sa.inspect(conn).get_indexes(
            "copq_ledger_entries")}
        assert "ix_copq_ledger_date_bucket_status" in indexes
        with Operations.context(ctx):
            migration.downgrade()
        tables = set(sa.inspect(conn).get_table_names())
        assert not ({"part_cost_masters", "copq_cost_rates",
                     "copq_ledger_entries"} & tables)
        # Re-upgrade after downgrade works (enum/table cleanup).
        with Operations.context(ctx):
            migration.upgrade()
        assert "copq_ledger_entries" in \
            sa.inspect(conn).get_table_names()
