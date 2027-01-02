"""AI V2 backend tests: SOP Vault, Radar, Dossier, feedback queue,
DLQ retry, deep links, streaming wiring, migration.

Temp DB + mock Ollama only (conftest). Never touches backend/fpa.db.
"""
import hashlib
import io
import json
import sqlite3
import sys
import types
import uuid
from datetime import datetime, timezone

import pytest

from tests.conftest import auth, login


@pytest.fixture()
def ai_settings():
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ollama_base_url",
              "ai_rate_limit_per_minute", "ai_min_score",
              "ai_outbox_poll_seconds", "ai_outbox_grace_seconds")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 200
    # Background worker must not race explicit process_outbox calls.
    settings.ai_outbox_grace_seconds = 3600
    yield settings
    for key, value in saved.items():
        setattr(settings, key, value)


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _store(client):
    return {"Authorization":
            f"Bearer {login(client, 'store01')['access_token']}"}


def _pdf(text):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for line in [text[i:i + 90] for i in range(0, len(text), 90)]:
        pdf.drawString(40, y, line)
        y -= 16
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _upload(client, headers, data, doc_code, rev="A", **form):
    form.setdefault("title", f"{doc_code} title")
    return client.post(
        "/api/v1/ai/sop-vault/upload", headers=headers,
        files={"file": ("sop.pdf", io.BytesIO(data),
                        "application/pdf")},
        data={"doc_code": doc_code, "rev_code": rev, **form})


def _chat(client, headers, message):
    r = client.post("/api/v1/ai/chat", headers=headers,
                    json={"message": message})
    assert r.status_code == 200, r.text
    events = {}
    for block in r.text.split("\n\n"):
        if block.startswith("event: "):
            name, _, payload = block.partition("\n")
            events.setdefault(name[7:], []).append(
                json.loads(payload.split("data: ", 1)[1]))
    return events


def _process():
    from app.ai.outbox_worker import process_outbox
    db = _db()
    try:
        return process_outbox(db, limit=50)
    finally:
        db.close()


SOP_TEXT_A = ("SOP sink mark surface finish ALPHAMARKER: compare "
              "cavity matte gloss with golden sample, verify cooling "
              "time and holding pressure on the moulding machine, "
              "quarantine suspect lot and escalate to Quality "
              "Engineer. Contact qa@example.com or 9876543210.")
SOP_TEXT_B = ("SOP sink mark surface finish BETAMARKER: compare "
              "cavity matte gloss with golden sample, verify cooling "
              "time and holding pressure on the moulding machine, "
              "quarantine suspect lot and escalate to Quality "
              "Engineer immediately.")


# ---- migration -------------------------------------------------------

def test_ai_v2_migration_up_down_up(tmp_path):
    from alembic import command
    from app.schema_guard import alembic_config, run_alembic_upgrade
    db_path = tmp_path / "ai_v2_migration.db"
    url = f"sqlite:///{db_path}"
    v2_tables = {"sop_documents", "sop_versions",
                 "ai_feedback_tickets"}

    def _tables():
        conn = sqlite3.connect(str(db_path))
        try:
            return {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()

    def _head():
        conn = sqlite3.connect(str(db_path))
        try:
            return {r[0] for r in conn.execute(
                "SELECT version_num FROM alembic_version")}
        finally:
            conn.close()

    run_alembic_upgrade(url)
    assert v2_tables <= _tables()
    assert _head() == {"loadfix_ai_indexes"}
    command.check(alembic_config(url))  # no model/migration drift
    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] \
            == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() \
            == []
        # 'SOP' source_type accepted at head.
        conn.execute(
            "INSERT INTO ai_documents (id, source_type, source_id,"
            " title, sha256, role_scope, is_current, created_at,"
            " updated_at) VALUES (?, 'SOP', 'x', 't', ?, ',INSPECTOR,',"
            " 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (uuid.uuid4().hex, "a" * 64))
        conn.commit()
    finally:
        conn.close()
    command.downgrade(alembic_config(url), "a1b2c3d4e5f6")
    assert not (v2_tables & _tables())
    assert _head() == {"a1b2c3d4e5f6"}
    conn = sqlite3.connect(str(db_path))
    try:
        # SOP index row removed by downgrade; old CHECK restored.
        assert conn.execute(
            "SELECT COUNT(*) FROM ai_documents"
            " WHERE source_type='SOP'").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO ai_documents (id, source_type,"
                " source_id, title, sha256, role_scope, is_current,"
                " created_at, updated_at) VALUES (?, 'SOP', 'x', 't',"
                " ?, ',INSPECTOR,', 1, CURRENT_TIMESTAMP,"
                " CURRENT_TIMESTAMP)", (uuid.uuid4().hex, "b" * 64))
    finally:
        conn.close()
    run_alembic_upgrade(url)
    assert v2_tables <= _tables()
    assert _head() == {"loadfix_ai_indexes"}


# ---- SOP Vault -------------------------------------------------------

def test_sop_upload_validation(client, tokens, ai_settings):
    qe = auth(tokens, "qe01")
    r = _upload(client, qe, b"not a pdf at all", "SOP-BAD-1")
    assert r.status_code == 422, r.text
    big = b"%PDF-" + b"x" * (15 * 1024 * 1024)
    r = _upload(client, qe, big, "SOP-BAD-2")
    assert r.status_code == 413, r.text
    # Inspector / store cannot upload.
    r = _upload(client, auth(tokens, "inspector01"),
                _pdf(SOP_TEXT_A), "SOP-BAD-3")
    assert r.status_code == 403
    r = _upload(client, _store(client), _pdf(SOP_TEXT_A), "SOP-BAD-4")
    assert r.status_code == 403
    # Scanned/empty PDF -> OCR_CHECK, approve blocked with 409.
    # Structurally valid blank PDF (magic-only bytes are now 422
    # via validate_pdf_bytes, same as gauge certificates).
    r = _upload(client, qe, _pdf(""), "SOP-SCAN-1")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "OCR_CHECK"
    r = client.post(
        f"/api/v1/ai/sop-vault/{r.json()['version_id']}/approve",
        headers=auth(tokens, "qm01"))
    assert r.status_code == 409, r.text


def test_sop_vault_lifecycle_rbac_and_rev_swap(
        client, tokens, ai_settings):
    qe, qm = auth(tokens, "qe01"), auth(tokens, "qm01")
    inspector, store = auth(tokens, "inspector01"), _store(client)
    code = f"SOP-QA-{uuid.uuid4().hex[:6]}"
    r = _upload(client, qe, _pdf(SOP_TEXT_A), code, rev="A")
    assert r.status_code == 200, r.text
    version_a = r.json()["version_id"]
    assert r.json()["status"] == "PENDING"
    # Pending hidden from inspector/store; visible to QE.
    for headers in (inspector, store):
        docs = client.get("/api/v1/ai/sop-vault",
                          headers=headers).json()["documents"]
        assert code not in {d["doc_code"] for d in docs}
    docs = client.get("/api/v1/ai/sop-vault",
                      headers=qe).json()["documents"]
    assert code in {d["doc_code"] for d in docs}
    # QE cannot approve (QM only).
    r = client.post(f"/api/v1/ai/sop-vault/{version_a}/approve",
                    headers=qe)
    assert r.status_code == 403
    # QM approves -> outbox queued same transaction -> index.
    r = client.post(f"/api/v1/ai/sop-vault/{version_a}/approve",
                    headers=qm)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
    _process()
    events = _chat(client, inspector,
                   "sink mark surface finish ALPHAMARKER cooling "
                   "time holding pressure")
    done = events["done"][0]
    assert done["refused"] is False, done
    assert done["citations"][0]["source_type"] == "SOP"
    assert done["citations"][0]["internal_route"].startswith(
        "/sop-vault?doc=")
    assert "qa@example.com" not in done["answer"]
    assert "9876543210" not in done["answer"]
    # Store blocked from non-store SOP: list, download, chat.
    docs = client.get("/api/v1/ai/sop-vault",
                      headers=store).json()["documents"]
    assert code not in {d["doc_code"] for d in docs}
    r = client.get(f"/api/v1/ai/sop-vault/{version_a}/download",
                   headers=store)
    assert r.status_code == 404
    done = _chat(client, store,
                 "sink mark surface finish ALPHAMARKER cooling")[
                     "done"][0]
    assert done["refused"] is True
    assert "ALPHAMARKER" not in done["answer"]
    # Inspector download of approved original works (sha verified).
    r = client.get(f"/api/v1/ai/sop-vault/{version_a}/download",
                   headers=inspector)
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF-")
    # Rev B swap: 0 stale current revisions.
    r = _upload(client, qe, _pdf(SOP_TEXT_B), code, rev="B")
    version_b = r.json()["version_id"]
    assert client.post(
        f"/api/v1/ai/sop-vault/{version_b}/approve",
        headers=qm).status_code == 200
    _process()
    from app.ai.models import AiDocument, SopVersion
    db = _db()
    try:
        current = db.query(AiDocument).filter_by(
            source_type="SOP", is_current=True).all()
        mine = [d for d in current if code in d.title]
        assert len(mine) == 1 and mine[0].rev_code == "B"
        statuses = {v.rev_code: v.status for v in db.query(SopVersion)
                    .filter(SopVersion.sop_document_id
                            == uuid.UUID(mine[0].source_id)).all()}
        assert statuses == {"A": "ARCHIVED", "B": "APPROVED"}
    finally:
        db.close()
    done = _chat(client, inspector,
                 "sink mark surface finish BETAMARKER cooling time")[
                     "done"][0]
    assert done["refused"] is False
    assert done["citations"][0]["rev_code"] == "B"


def test_sop_four_eyes_and_store_scoped(client, tokens, ai_settings):
    qm, store = auth(tokens, "qm01"), _store(client)
    code = f"SOP-EYES-{uuid.uuid4().hex[:6]}"
    r = _upload(client, qm, _pdf(SOP_TEXT_A), code, rev="A")
    assert r.status_code == 200, r.text
    # QM uploaded it: QM cannot approve own revision.
    r = client.post(
        f"/api/v1/ai/sop-vault/{r.json()['version_id']}/approve",
        headers=qm)
    assert r.status_code == 403, r.text
    # Explicitly store-scoped SOP is visible/downloadable by store.
    code2 = f"SOP-STORE-{uuid.uuid4().hex[:6]}"
    r = _upload(client, auth(tokens, "qe01"), _pdf(SOP_TEXT_B),
                code2, rev="A",
                role_scope="STORE_RECEIVER,QUALITY_ENGINEER,"
                           "QUALITY_MANAGER")
    version_id = r.json()["version_id"]
    assert client.post(
        f"/api/v1/ai/sop-vault/{version_id}/approve",
        headers=qm).status_code == 200
    docs = client.get("/api/v1/ai/sop-vault",
                      headers=store).json()["documents"]
    assert code2 in {d["doc_code"] for d in docs}
    r = client.get(f"/api/v1/ai/sop-vault/{version_id}/download",
                   headers=store)
    assert r.status_code == 200


# ---- Radar -----------------------------------------------------------

def _seed_closed_ncr(marker="sink mark rib boss cooling"):
    from app import models
    from app.ai.models import AiChunk, AiDocument, role_scope_str
    from app.ai.ollama_client import MockOllamaClient
    from app.ncr_models import NcrRecord
    db = _db()
    try:
        part = db.query(models.Part).first()
        machine = db.query(models.Machine).first()
        user = db.query(models.User).filter_by(
            username="qe01").first()
        rec = NcrRecord(
            ncr_number=f"NCR-TEST-{uuid.uuid4().hex[:8]}",
            client_event_id=str(uuid.uuid4()), machine_id=machine.id,
            part_id=part.id, severity="MAJOR", status="CLOSED",
            problem_statement=f"Closed lesson {marker} quarantine",
            owner_id=user.id, created_by=user.id,
            closed_at=datetime.now(timezone.utc))
        db.add(rec)
        db.flush()
        text = (f"# {rec.ncr_number} closed NCR Problem: {marker} "
                "quarantine lot escalate cooling pressure")
        doc = AiDocument(
            source_type="NCR", source_id=str(rec.id),
            title=rec.ncr_number, rev_code="CLOSED",
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            role_scope=role_scope_str(
                ("INSPECTOR", "QUALITY_ENGINEER",
                 "QUALITY_MANAGER", "ADMINISTRATOR")),
            machine_id=machine.id, part_id=part.id,
            internal_route=f"/ncr?id={rec.id}", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            embed_model="bge-m3 (mock)",
            embedding=MockOllamaClient().embed([text])[0]))
        db.commit()
        return rec.id, machine.id, part.id
    finally:
        db.close()


def test_radar_rbac_min_length_and_hints(client, tokens, ai_settings):
    ncr_id, machine_id, _part = _seed_closed_ncr()
    qe = auth(tokens, "qe01")
    r = client.post("/api/v1/ai/similar-defects", headers=qe,
                    json={"query": "too short"})
    assert r.status_code == 422, r.text
    for headers in (auth(tokens, "inspector01"), _store(client),
                    auth(tokens, "admin")):
        r = client.post(
            "/api/v1/ai/similar-defects", headers=headers,
            json={"query": "sink mark rib boss cooling pressure"})
        assert r.status_code == 403, r.text
    r = client.post(
        "/api/v1/ai/similar-defects", headers=qe,
        json={"query": "sink mark rib boss cooling pressure lot",
              "machine_id": str(machine_id), "window_days": 90})
    assert r.status_code == 200, r.text
    hints = r.json()["hints"]
    assert hints and hints[0]["ncr_id"] == str(ncr_id)
    assert hints[0]["internal_route"] == f"/ncr?id={ncr_id}"
    assert hints[0]["hint_only"] is True
    assert r.json()["hint_only"] is True


# ---- Dossier ---------------------------------------------------------

def test_dossier_sql_numbers_no_data_and_exports(
        client, tokens, ai_settings):
    from app import models
    from app.ai.dossier import executive_summary
    from app.ai.models import SopDocument, SopVersion
    from app.containment_models import QuarantineRecord
    db = _db()
    try:
        area = db.query(models.ProductionArea).first()
        part = db.query(models.Part).first()
        qe_user = db.query(models.User).filter_by(
            username="qe01").first()
        machine = models.Machine(
            area_id=area.id, code=f"DSR-{uuid.uuid4().hex[:6]}",
            name="Dossier test machine")
        db.add(machine)
        db.flush()
        machine_id = machine.id
        area_id, part_id, qe_user_id = area.id, part.id, qe_user.id
        db.commit()
    finally:
        db.close()
    qe = auth(tokens, "qe01")
    # Fresh machine: honest No Data.
    r = client.post("/api/v1/ai/dossier", headers=qe,
                    json={"machine_id": str(machine_id),
                          "window_days": 90})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["data_status"] == "NO_DATA"
    assert "No Data" in body["summary"]
    assert body["stats"]["fpas_submitted"] == 0
    # Window cap + RBAC.
    r = client.post("/api/v1/ai/dossier", headers=qe,
                    json={"machine_id": str(machine_id),
                          "window_days": 367})
    assert r.status_code == 422
    r = client.post("/api/v1/ai/dossier",
                    headers=auth(tokens, "inspector01"),
                    json={"machine_id": str(machine_id)})
    assert r.status_code == 403
    # Seed one hold tag + one approved SOP rev: SQL numbers move.
    db = _db()
    try:
        db.add(QuarantineRecord(
            hold_tag_no=f"HLD-T-{uuid.uuid4().hex[:8]}",
            client_event_id=str(uuid.uuid4()), machine_id=machine_id,
            area_id=area_id, part_id=part_id, batch_lot="LOT-1",
            qty_initial=10, qty_remaining=10, qty_unit="PCS",
            status="HOLD", current_location="QA hold area",
            reason="dossier test", held_by=qe_user_id))
        doc = SopDocument(
            doc_code=f"SOP-DSR-{uuid.uuid4().hex[:6]}", title="D",
            machine_id=machine_id, role_scope=",QUALITY_ENGINEER,",
            is_active=True)
        db.add(doc)
        db.flush()
        db.add(SopVersion(
            sop_document_id=doc.id, rev_code="A", status="APPROVED",
            file_path="sop_vault/x.pdf", sha256="c" * 64,
            page_count=1, parser="PYPDF", extracted_text="x",
            uploaded_by=qe_user_id, approved_by=qe_user_id))
        db.commit()
    finally:
        db.close()
    r = client.post("/api/v1/ai/dossier", headers=qe,
                    json={"machine_id": str(machine_id),
                          "window_days": 90})
    body = r.json()
    assert body["data_status"] == "OK"
    assert body["stats"]["hold_tags"] == 1
    assert body["stats"]["hold_tags_open"] == 1
    assert body["stats"]["sop_documents"] == 1
    assert body["stats"]["sop_revisions_approved"] == 1
    assert body["source_links"]
    # CSV + PDF exports.
    r = client.post("/api/v1/ai/dossier", headers=qe,
                    json={"machine_id": str(machine_id),
                          "format": "csv"})
    assert r.status_code == 200 and "hold_tags,1" in r.text
    r = client.post("/api/v1/ai/dossier", headers=qe,
                    json={"machine_id": str(machine_id),
                          "format": "pdf"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    # Number guard: invented prose numbers become [verify].
    class _FakeClient:
        def chat(self, messages):
            return "There were 999 inspections and fifty holds."
    text, _src = executive_summary(
        "DSR-X", {"window_days": 90, "hold_tags": 1},
        client=_FakeClient())
    assert "999" not in text and "fifty" not in text
    assert "[verify]" in text


# ---- Feedback queue + DLQ -------------------------------------------

def test_feedback_ticket_queue_resolve_and_dlq(
        client, tokens, ai_settings):
    qe, qm, admin = (auth(tokens, "qe01"), auth(tokens, "qm01"),
                     auth(tokens, "admin"))
    done = _chat(client, qe, "unanswerable zzqqxx question about "
                             "nothing indexed")["done"][0]
    r = client.post("/api/v1/ai/feedback", headers=qe, json={
        "interaction_id": done["interaction_id"], "feedback": "DOWN",
        "reason_code": "MISSING_SOP"})
    assert r.status_code == 200, r.text
    ticket_id = r.json()["feedback_ticket_id"]
    assert ticket_id
    # Ticket stores zero raw prompt / PII columns.
    from app.ai.models import AiFeedbackTicket
    db = _db()
    try:
        ticket = db.query(AiFeedbackTicket).filter_by(
            id=uuid.UUID(ticket_id)).first()
        assert ticket.reason_code == "MISSING_SOP"
        assert ticket.status == "OPEN"
        columns = {c.name for c in AiFeedbackTicket.__table__.columns}
        assert not ({"prompt", "query", "query_text", "message",
                     "email", "phone"} & columns)
    finally:
        db.close()
    # Queue: QM/Admin yes, QE no.
    assert client.get("/api/v1/ai/admin/feedback-queue",
                      headers=qe).status_code == 403
    for headers in (qm, admin):
        r = client.get("/api/v1/ai/admin/feedback-queue",
                       headers=headers)
        assert r.status_code == 200
        assert ticket_id in {t["id"] for t in r.json()["tickets"]}
    # Resolve QM only.
    assert client.post(
        f"/api/v1/ai/admin/feedback/{ticket_id}/resolve",
        headers=admin).status_code == 403
    r = client.post(f"/api/v1/ai/admin/feedback/{ticket_id}/resolve",
                    headers=qm)
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED"
    r = client.post(f"/api/v1/ai/admin/feedback/{ticket_id}/resolve",
                    headers=qm)
    assert r.status_code == 409
    # DLQ retry requeues FAILED outbox rows (ai:admin only).
    from app.ai.models import AiIndexOutbox
    db = _db()
    try:
        row = AiIndexOutbox(event_type="X", entity_type="gauge",
                            entity_id=str(uuid.uuid4()),
                            status="FAILED", attempts=5,
                            last_error="boom", payload={})
        db.add(row)
        db.commit()
        row_id = row.id
    finally:
        db.close()
    assert client.post("/api/v1/ai/admin/dlq/retry", headers=qe,
                       json={}).status_code == 403
    r = client.post("/api/v1/ai/admin/dlq/retry", headers=admin,
                    json={"limit": 50})
    assert r.status_code == 200 and r.json()["requeued"] >= 1
    db = _db()
    try:
        row = db.query(AiIndexOutbox).filter_by(id=row_id).first()
        assert row.status == "PENDING" and row.attempts == 0
    finally:
        db.close()
    # Admin status carries worker health key (dict or None).
    r = client.get("/api/v1/ai/admin/status", headers=admin)
    assert r.status_code == 200 and "worker" in r.json()
    assert "feedback_open" in r.json()


# ---- Deep links ------------------------------------------------------

def test_deep_link_routes(client, tokens, ai_settings):
    from app.ai.extractors import (ENTITY_SOURCE_TYPE, EXTRACTORS,
                                   extract_gauge, extract_ncr,
                                   extract_scar, extract_sop_document)
    assert EXTRACTORS["sop_document"] is extract_sop_document
    assert ENTITY_SOURCE_TYPE["sop_document"] == "SOP"
    ncr_id, _m, _p = _seed_closed_ncr()
    from app.gauge_models import Gauge
    from app.ncr_models import NcrRecord
    db = _db()
    try:
        assert extract_ncr(db, ncr_id).internal_route == \
            f"/ncr?id={ncr_id}"
        gauge = Gauge(code=f"G-{uuid.uuid4().hex[:8]}", name="Gauge",
                      gauge_type="vernier", is_active=True)
        db.add(gauge)
        db.flush()
        assert extract_gauge(db, gauge.id).internal_route == \
            f"/gauges?id={gauge.id}"
        scar = db.query(NcrRecord).filter_by(id=ncr_id).first()
        scar.ncr_kind = "SUPPLIER_SCAR"
        scar.supplier_response_summary = "Supplier containment reply"
        db.flush()
        assert extract_scar(db, ncr_id).internal_route == \
            f"/suppliers/reports?scar={ncr_id}"
        db.rollback()
    finally:
        db.close()
    # GRN + inspection + SOP route shapes (extractor source contract).
    import pathlib
    src = pathlib.Path("app/ai/extractors.py").read_text() \
        if pathlib.Path("app/ai/extractors.py").exists() else \
        pathlib.Path(__file__).parents[1].joinpath(
            "app/ai/extractors.py").read_text()
    assert 'f"/suppliers?grn={grn.id}"' in src
    assert 'f"/inspections/{insp.id}"' in src
    assert 'f"/sop-vault?doc={doc.id}"' in src


# ---- Streaming -------------------------------------------------------

def test_streaming_replace_refusal_and_valid(
        client, tokens, ai_settings, monkeypatch):
    """Fake stream_guard + chat_stream: invalid citations at end of
    stream -> replace_refusal; valid citation -> cited done."""
    from app.ai import router as ai_router
    from app.ai.ollama_client import MockOllamaClient
    _seed_closed_ncr("streaming sink mark rib boss cooling")
    qe = auth(tokens, "qe01")

    class FakeFilter:
        def __init__(self, max_citations=None):
            self.max_citations = max_citations or 0
            self.buf = ""

        def feed(self, token):
            self.buf += token
            return token

        def finish(self):
            import re
            valid = [int(n) for n in
                     re.findall(r"\[SRC-(\d+)\]", self.buf)
                     if 1 <= int(n) <= self.max_citations]
            return "", len(set(valid))  # remainder-only contract

    fake_module = types.ModuleType("app.ai.stream_guard")
    fake_module.TagBufferFilter = FakeFilter
    monkeypatch.setitem(sys.modules, "app.ai.stream_guard",
                        fake_module)

    class FakeClient(MockOllamaClient):
        tokens_out = []

        def chat_stream(self, messages):
            yield from self.tokens_out

    fake = FakeClient()
    monkeypatch.setattr(ai_router, "get_client", lambda s=None: fake)

    fake.tokens_out = ["Fabricated answer ", "[SRC-99]"]
    events = _chat(client, qe,
                   "streaming sink mark rib boss cooling pressure")
    assert "replace_refusal" in events, events
    assert events["done"][0]["refused"] is True
    assert events["done"][0]["citations"] == []

    fake.tokens_out = ["Closed lesson applies ", "[SRC-1]"]
    events = _chat(client, qe,
                   "streaming sink mark rib boss cooling pressure")
    assert "replace_refusal" not in events
    assert events["done"][0]["refused"] is False
    assert events["done"][0]["citations"]

    fake.tokens_out = ["INSUFFICIENT_EVIDENCE", " but steps..."]
    events = _chat(client, qe,
                   "streaming sink mark rib boss cooling pressure")
    assert "replace_refusal" in events
    assert events["done"][0]["refused"] is True
