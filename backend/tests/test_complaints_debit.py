"""Module 4 — Customer Complaints & Debit Notes.

Auto-8D link, SLA dues, server total calc, QM four-eyes approval,
COPQ emit guard (absent + reflected-table), locked approved DN,
evidence magic bytes, RBAC/object scope, AI extractor scopes.
Synthetic data in the isolated test DB only.
"""
import io
import re
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import PNG_1PX, auth, login
from tests.test_containment_quarantine_phase2 import fresh


def _part_id(client, tokens):
    r = client.get("/api/v1/parts?page_size=5",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    return r.json()["data"][0]["id"]


def create_complaint(client, tokens, who="qe01", **over):
    body = {"customer_name": "OEM Alpha",
            "part_id": _part_id(client, tokens),
            "affected_lot_code": "LOT-2027-0117",
            "reported_qty": 120, "severity": "HIGH",
            "description": "Flash on sealing face at customer line"}
    body.update(over)
    return client.post("/api/v1/complaints",
                       headers=auth(tokens, who), json=body)


def create_debit(client, tokens, complaint_id, who="qe01", **over):
    body = {"complaint_id": complaint_id,
            "tax_note": "GST as applicable in ERP",
            "lines": [
                {"charge_type": "SORTING",
                 "description": "100% sorting at customer",
                 "qty": 2.5, "rate_inr": 1000},
                {"charge_type": "FREIGHT",
                 "description": "Replacement freight",
                 "qty": 1, "rate_inr": 499.99}]}
    body.update(over)
    return client.post("/api/v1/debit-notes",
                       headers=auth(tokens, who), json=body)


def test_create_complaint_atomically_links_full_8d_ncr(client,
                                                       tokens):
    r = create_complaint(client, tokens)
    assert r.status_code == 201, r.text
    body = r.json()
    assert re.fullmatch(r"CC-\d{4}-\d{4}", body["complaint_no"])
    assert body["requires_full_8d"] is True
    assert body["discipline"] == "FULL_8D"
    assert body["ncr_number"].startswith("NCR-")
    assert body["ncr_severity"] == "MAJOR"  # HIGH -> FULL_8D gate
    assert body["ncr_status"] == "OPEN"
    created = datetime.fromisoformat(body["created_at"])
    for field, hours in (("d3_due_at", 24), ("d4_due_at", 7 * 24),
                         ("d6_due_at", 14 * 24),
                         ("d8_due_at", 30 * 24)):
        due = datetime.fromisoformat(body[field])
        assert abs((due - created).total_seconds()
                   - hours * 3600) < 120, field
    assert body["sla"]["D3"]["overdue"] is False
    # Linked NCR is a real record in the existing engine.
    ncr = client.get(f"/api/v1/ncr/{body['ncr_id']}",
                     headers=auth(tokens, "qe01"))
    assert ncr.status_code == 200, ncr.text
    assert ncr.json()["requires_full_8d"] is True


def test_low_severity_is_quick_capa_minor(client, tokens):
    r = create_complaint(client, tokens, severity="LOW")
    assert r.status_code == 201, r.text
    assert r.json()["discipline"] == "QUICK_CAPA"
    assert r.json()["ncr_severity"] == "MINOR"


def test_rbac_and_inspector_object_scope(client, tokens):
    assert create_complaint(client, tokens,
                            who="inspector01").status_code == 403
    assert create_complaint(client, tokens,
                            who="admin").status_code == 403
    store = login(client, "store01")
    r = client.get("/api/v1/complaints",
                   headers={"Authorization":
                            f"Bearer {store['access_token']}"})
    assert r.status_code == 403, r.text
    # Unassigned inspector cannot read; assigned inspector can.
    complaint = create_complaint(client, tokens).json()
    r = client.get(f"/api/v1/complaints/{complaint['id']}",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
    inspector_id = tokens["inspector01"]["user"]["id"]
    assigned = create_complaint(
        client, tokens, assigned_to=inspector_id).json()
    r = client.get(f"/api/v1/complaints/{assigned['id']}",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    listed = client.get("/api/v1/complaints",
                        headers=auth(tokens, "inspector01")).json()
    ids = {row["id"] for row in listed["data"]}
    assert assigned["id"] in ids and complaint["id"] not in ids
    # Admin view-only read works.
    r = client.get(f"/api/v1/complaints/{complaint['id']}",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text


def test_evidence_magic_bytes_and_replay_dedupe(client, tokens):
    complaint = create_complaint(client, tokens).json()
    url = f"/api/v1/complaints/{complaint['id']}/evidence"
    bad = client.post(url, headers=auth(tokens, "qe01"),
                      files={"file": ("fake.png",
                                      io.BytesIO(b"not an image"),
                                      "image/png")})
    assert bad.status_code == 422, bad.text
    ok = client.post(url, headers=auth(tokens, "qe01"),
                     files={"file": ("sort.png",
                                     io.BytesIO(PNG_1PX),
                                     "image/png")},
                     data={"client_event_id": "evt-evidence-1"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["evidence_count"] == 1
    assert "key" not in ok.json()["evidence"]
    replay = client.post(url, headers=auth(tokens, "qe01"),
                         files={"file": ("sort.png",
                                         io.BytesIO(PNG_1PX),
                                         "image/png")},
                         data={"client_event_id": "evt-evidence-1"})
    assert replay.status_code == 201, replay.text
    assert replay.json()["duplicate"] is True
    assert replay.json()["evidence_count"] == 1


def test_close_blocked_while_ncr_open_then_closes(client, tokens):
    complaint = create_complaint(client, tokens).json()
    r = client.post(f"/api/v1/complaints/{complaint['id']}/close",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["details"]["blockers"]
    # Simulate the 8D engine finishing: NCR closed + PASS.
    from app.database import SessionLocal
    from app.ncr_models import NcrRecord
    db = SessionLocal()
    try:
        ncr = db.get(NcrRecord, uuid.UUID(complaint["ncr_id"]))
        ncr.status = "CLOSED"
        ncr.current_stage = "D8"
        ncr.effectiveness_status = "PASS"
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/complaints/{complaint['id']}/close",
                    headers=auth(tokens, "qm01"),
                    json={"closure_note": "D8 done"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED"


def test_debit_server_totals_and_client_total_rejected(client,
                                                       tokens):
    complaint = create_complaint(client, tokens).json()
    r = create_debit(client, tokens, complaint["id"],
                     total_inr=1)
    assert r.status_code == 422, r.text  # extra=forbid
    r = create_debit(client, tokens, complaint["id"])
    assert r.status_code == 201, r.text
    note = r.json()
    assert re.fullmatch(r"DN-\d{4}-\d{4}", note["dn_number"])
    assert note["subtotal_inr"] == 2999.99  # 2.5*1000 + 499.99
    assert note["total_inr"] == 2999.99
    assert note["total_formatted"] == "₹2,999.99"
    assert note["status"] == "DRAFT"
    assert note["erp_ref_no"] is None


def test_debit_four_eyes_qm_only_and_lock(client, tokens):
    complaint = create_complaint(client, tokens).json()
    note = create_debit(client, tokens, complaint["id"]).json()
    url = f"/api/v1/debit-notes/{note['id']}/approve"
    # QE (creator, no approve perm), Admin (view-only), Inspector.
    for who in ("qe01", "admin", "inspector01"):
        r = client.post(url, headers=auth(tokens, who))
        assert r.status_code == 403, (who, r.text)
    # QM-created note: QM cannot approve own (four-eyes).
    own = create_debit(client, tokens, complaint["id"],
                       who="qm01").json()
    r = client.post(f"/api/v1/debit-notes/{own['id']}/approve",
                    headers=auth(tokens, "qm01"))
    assert r.status_code == 403, r.text
    # PDF before approval is blocked.
    r = client.get(f"/api/v1/debit-notes/{note['id']}/pdf",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 409, r.text
    # QM approves QE's note; integrated Module 3 ledger emits.
    r = client.post(url, headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
    assert r.json()["copq_emitted"] is True, r.json()["copq_reason"]
    # Approved lines immutable.
    r = client.put(f"/api/v1/debit-notes/{note['id']}/lines",
                   headers=auth(tokens, "qe01"), json={"lines": [
                       {"charge_type": "PENALTY",
                        "description": "late", "qty": 1,
                        "rate_inr": 10}]})
    assert r.status_code == 409, r.text
    # ERP ref + signed PDF.
    r = client.patch(f"/api/v1/debit-notes/{note['id']}/erp-ref",
                     headers=auth(tokens, "qe01"),
                     json={"erp_ref_no": "TALLY-DN-7781"})
    assert r.status_code == 200, r.text
    r = client.get(f"/api/v1/debit-notes/{note['id']}/pdf",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    assert note["dn_number"] in r.headers["content-disposition"]


def test_copq_emit_via_reflected_table_idempotent(client, tokens):
    """Module 3 integration shape: ledger table present, no ORM
    model in this tree -> reflected insert, unique-guarded."""
    import sqlalchemy as sa
    from app.database import SessionLocal, engine
    from app import complaint_service as svc
    complaint = create_complaint(client, tokens).json()
    note = create_debit(client, tokens, complaint["id"]).json()
    meta = sa.MetaData()
    table = sa.Table(
        "copq_ledger_entries", meta,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source_type", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(128), nullable=False),
        sa.Column("cost_category", sa.String(64), nullable=False),
        sa.Column("failure_bucket", sa.String(32), nullable=False),
        sa.Column("total_inr", sa.Numeric(14, 2), nullable=False),
        sa.Column("qty", sa.Numeric(14, 3), nullable=False),
        sa.Column("cost_status", sa.String(32), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.UniqueConstraint("source_type", "source_id",
                            "cost_category",
                            name="uq_copq_source"))
    table.create(bind=engine, checkfirst=True)
    try:
        r = client.post(f"/api/v1/debit-notes/{note['id']}/approve",
                        headers=auth(tokens, "qm01"))
        assert r.status_code == 200, r.text
        assert r.json()["copq_emitted"] is True, r.json()["copq_reason"]
        db = SessionLocal()
        try:
            rows = db.execute(table.select().where(
                table.c.source_id == note["id"])).mappings().all()
            assert len(rows) == 1
            assert rows[0]["failure_bucket"] == "EXTERNAL"
            assert rows[0]["cost_category"] == "DEBIT_NOTE"
            assert float(rows[0]["total_inr"]) == 2999.99
            # Re-emit is a no-op (unique source guard).
            loaded = svc._load_debit(db, uuid.UUID(note["id"]))
            again = svc.emit_copq_debit(db, loaded)
            db.commit()
            assert again == {"emitted": True,
                             "reason": "already_emitted"}
            assert len(db.execute(table.select().where(
                table.c.source_id == note["id"])).all()) == 1
        finally:
            db.close()
    finally:
        pass  # integrated: real Module 3 table, never drop it


def test_sla_notifications_deduped(client, tokens):
    from app.database import SessionLocal
    from app import complaint_service as svc
    from app import models
    complaint = create_complaint(client, tokens).json()
    db = SessionLocal()
    try:
        created = svc._load(db, uuid.UUID(complaint["id"])) \
            .created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        at_50 = created + timedelta(hours=13)  # past D3 50% (12h)
        first = svc.run_sla_notifications(db, now=at_50)
        db.commit()
        second = svc.run_sla_notifications(db, now=at_50)
        db.commit()
        assert first > 0 and second == 0
        keys = [n.dedupe_key for n in db.query(models.Notification)
                .filter(models.Notification.type
                        == "COMPLAINT_SLA").all()]
        assert keys and all(":D3:50:" in k for k in keys)
        assert len(keys) == len(set(keys))
    finally:
        db.close()


def test_ai_extractor_scopes(client, tokens):
    from app.ai.extractors import EXTRACTORS, ENTITY_SOURCE_TYPE
    from app.ai.models import ROLE_SCOPE_BY_SOURCE
    from app.database import SessionLocal
    assert ROLE_SCOPE_BY_SOURCE["DEBIT_NOTE"] == (
        "QUALITY_MANAGER", "ADMINISTRATOR")
    assert "INSPECTOR" not in \
        ROLE_SCOPE_BY_SOURCE["CUSTOMER_COMPLAINT"]
    assert "STORE_RECEIVER" not in \
        ROLE_SCOPE_BY_SOURCE["CUSTOMER_COMPLAINT"]
    complaint = create_complaint(client, tokens).json()
    note = create_debit(client, tokens, complaint["id"]).json()
    db = SessionLocal()
    try:
        doc = EXTRACTORS["customer_complaint"](db, complaint["id"])
        assert doc.source_type == "CUSTOMER_COMPLAINT"
        assert "INSPECTOR" not in doc.role_scope
        assert "STORE_RECEIVER" not in doc.role_scope
        assert complaint["complaint_no"] in doc.text  # not redacted
        dn = EXTRACTORS["debit_note"](db, note["id"])
        assert dn.source_type == "DEBIT_NOTE"
        for blocked in ("INSPECTOR", "STORE_RECEIVER",
                        "QUALITY_ENGINEER"):
            assert blocked not in dn.role_scope
        assert "QUALITY_MANAGER" in dn.role_scope
        assert ENTITY_SOURCE_TYPE["debit_note"] == "DEBIT_NOTE"
    finally:
        db.close()


def test_migration_chain_and_status_flow(client, tokens):
    import pathlib
    text = pathlib.Path(
        "alembic/versions/mod4_complaints_debit.py").read_text() \
        if pathlib.Path(
            "alembic/versions/mod4_complaints_debit.py").exists() \
        else pathlib.Path(
            "backend/alembic/versions/"
            "mod4_complaints_debit.py").read_text()
    assert 'revision = "mod4_complaints_debit"' in text
    assert 'down_revision = "mod3_copq_cockpit"' in text
    complaint = create_complaint(client, tokens).json()
    r = client.patch(f"/api/v1/complaints/{complaint['id']}/status",
                     headers=auth(tokens, "qe01"),
                     json={"status": "CONTAINED"})
    assert r.status_code == 200 and r.json()["status"] == "CONTAINED"
    r = client.patch(f"/api/v1/complaints/{complaint['id']}/status",
                     headers=auth(tokens, "admin"),
                     json={"status": "CAPA"})
    assert r.status_code == 403, r.text
