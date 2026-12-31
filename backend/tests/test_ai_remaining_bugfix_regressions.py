"""Regressions for the remaining backend AI bugs (2026-12-31):
outbox lease fencing, reindex reconcile, SOP role_scope content
gate, retrieval cap/order/weak-doc/coverage, missing index hooks,
health indexed count, PII forms, AI_MIN_SCORE floor.
Temp DB + mock/fake Ollama only."""
import hashlib
import io
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from tests.conftest import auth, login


@pytest.fixture()
def ai_settings():
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ai_rate_limit_per_minute",
              "ai_min_score", "ai_outbox_grace_seconds")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 200
    settings.ai_outbox_grace_seconds = 3600  # no background race
    yield settings
    for key, value in saved.items():
        setattr(settings, key, value)


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _store(client):
    return {"Authorization":
            f"Bearer {login(client, 'store01')['access_token']}"}


def _make_gauge(notes="vernier calibration notes alpha"):
    from app.gauge_models import Gauge
    db = _db()
    try:
        gauge = Gauge(code=f"G-{uuid.uuid4().hex[:8].upper()}",
                      name="Fence gauge", gauge_type="Vernier",
                      is_active=True, notes=notes)
        db.add(gauge)
        db.commit()
        return gauge.id
    finally:
        db.close()


def _outbox_rows(entity_id):
    from app.ai.models import AiIndexOutbox
    db = _db()
    try:
        return [(r.event_type, r.status, r.attempts)
                for r in db.query(AiIndexOutbox)
                .filter_by(entity_id=str(entity_id))
                .order_by(AiIndexOutbox.created_at).all()]
    finally:
        db.close()


# ---- 1. outbox lease fencing ---------------------------------------

def test_stale_worker_cannot_swap_or_mark_done(client, tokens,
                                               ai_settings):
    """Embed takes so long the lease is reclaimed + finished by a
    newer worker: the stale worker must neither make its revision
    current nor touch the row state."""
    from app.ai.models import AiDocument, AiIndexOutbox
    from app.ai.ollama_client import MockOllamaClient
    from app.ai.outbox_worker import enqueue_ai_event, process_outbox
    gauge_id = _make_gauge()
    db = _db()
    try:
        assert enqueue_ai_event(db, "GAUGE_UPSERT", "gauge", gauge_id)
        db.commit()
    finally:
        db.close()

    class ReclaimingClient(MockOllamaClient):
        def embed(self, texts):
            # Newer worker reclaims (attempts+1) and finishes DONE
            # while this worker is still embedding.
            other = _db()
            try:
                row = other.query(AiIndexOutbox).filter_by(
                    entity_id=str(gauge_id)).first()
                row.attempts += 1
                row.status = "DONE"
                row.locked_until = None
                other.commit()
            finally:
                other.close()
            return super().embed(texts)

    db = _db()
    try:
        result = process_outbox(db, client=ReclaimingClient())
        assert result["lease_lost"] == 1 and result["done"] == 0
        row = db.query(AiIndexOutbox).filter_by(
            entity_id=str(gauge_id)).populate_existing().first()
        assert row.status == "DONE" and row.attempts == 2
        assert db.query(AiDocument).filter_by(
            source_type="GAUGE", source_id=str(gauge_id),
            is_current=True).first() is None
    finally:
        db.close()


def test_heartbeat_extends_lease_and_fences(client, tokens,
                                            ai_settings):
    from app.ai.models import AiIndexOutbox
    from app.ai.outbox_worker import LeaseLost, _Claim
    gauge_id = _make_gauge()
    db = _db()
    try:
        row = AiIndexOutbox(event_type="GAUGE_UPSERT",
                            entity_type="gauge",
                            entity_id=str(gauge_id),
                            status="PROCESSING", attempts=3,
                            locked_until=datetime.now(timezone.utc)
                            + timedelta(seconds=30), payload={})
        db.add(row)
        db.commit()
        fence = _Claim(db, row.id, 3, row.locked_until)
        before = fence.locked_until
        fence.heartbeat()
        assert fence.locked_until > before
        # A newer claim (attempts bumped) fences this worker out.
        other = _db()
        try:
            fresh = other.query(AiIndexOutbox).filter_by(
                id=row.id).first()
            fresh.attempts = 4
            other.commit()
        finally:
            other.close()
        with pytest.raises(LeaseLost):
            fence.heartbeat()
        assert fence.finish(db, "DONE", None, None) is False
        db.rollback()
    finally:
        db.close()


# ---- 2. reindex reconcile ------------------------------------------

def test_reconcile_archives_stale_rev_and_rescopes(
        client, tokens, ai_settings):
    from app.ai.models import AiDocument
    from app.ai.outbox_worker import (_archive_stale_current,
                                      enqueue_ai_event,
                                      process_outbox,
                                      stale_current_count)
    from app.gauge_models import Gauge
    gauge_id = _make_gauge()
    db = _db()
    try:
        enqueue_ai_event(db, "GAUGE_UPSERT", "gauge", gauge_id)
        db.commit()
        assert process_outbox(db)["done"] >= 1
        doc = db.query(AiDocument).filter_by(
            source_type="GAUGE", source_id=str(gauge_id),
            is_current=True).first()
        assert doc is not None
        # Scope-only drift: re-scoped in place, stays current.
        doc.role_scope = ",STORE_RECEIVER,"
        db.commit()
        assert stale_current_count(db) >= 1
        _archive_stale_current(db)
        db.commit()
        doc = db.query(AiDocument).filter_by(id=doc.id) \
            .populate_existing().first()
        assert doc.is_current and "STORE_RECEIVER" not in \
            doc.role_scope and "QUALITY_ENGINEER" in doc.role_scope
        # Content drift: stale revision archived immediately.
        gauge = db.query(Gauge).filter_by(id=gauge_id).first()
        gauge.notes = "completely revised calibration notes beta"
        db.commit()
        assert stale_current_count(db) >= 1
        _archive_stale_current(db)
        db.commit()
        doc = db.query(AiDocument).filter_by(id=doc.id) \
            .populate_existing().first()
        assert doc.is_current is False
    finally:
        db.close()
    # Admin status surfaces the stale count.
    status = client.get("/api/v1/ai/admin/status",
                        headers=auth(tokens, "qm01")).json()
    assert "indexed_documents_stale" in status


# ---- 3. SOP role_scope content gate --------------------------------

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


def test_sop_privileged_metadata_not_out_of_scope_content(
        client, tokens, ai_settings):
    qe, qm, admin = (auth(tokens, "qe01"), auth(tokens, "qm01"),
                     auth(tokens, "admin"))
    store = _store(client)
    code = f"SOP-STOREONLY-{uuid.uuid4().hex[:6]}"
    text = ("Store receiving quarantine procedure: segregate the "
            "lot, apply hold tag, inform Quality Engineer and "
            "record the batch in the register before IQC. " * 3)
    r = client.post(
        "/api/v1/ai/sop-vault/upload", headers=qe,
        files={"file": ("sop.pdf", _pdf(text), "application/pdf")},
        data={"doc_code": code, "title": "Store only SOP",
              "rev_code": "A", "role_scope": "STORE_RECEIVER"})
    assert r.status_code == 200, r.text
    version_id = r.json()["version_id"]
    # QM approve still works (authority is role-based) even though
    # QM is outside the content scope.
    r = client.post(f"/api/v1/ai/sop-vault/{version_id}/approve",
                    headers=qm)
    assert r.status_code == 200, r.text
    from app.ai.outbox_worker import process_outbox
    db = _db()
    try:
        process_outbox(db, limit=50)
    finally:
        db.close()
    for headers in (qe, qm, admin):
        docs = {d["doc_code"]: d for d in client.get(
            "/api/v1/ai/sop-vault", headers=headers
        ).json()["documents"]}
        assert code in docs  # pending/metadata queue visible
        version = docs[code]["versions"][0]
        assert version["chunk_preview"] == []
        assert version["chunk_count"] is None
        assert version["download_route"] is None
        r = client.get(f"/api/v1/ai/sop-vault/{version_id}/download",
                       headers=headers)
        assert r.status_code == 404
    # In-scope store receiver gets content.
    docs = {d["doc_code"]: d for d in client.get(
        "/api/v1/ai/sop-vault", headers=store).json()["documents"]}
    assert docs[code]["versions"][0]["chunk_preview"]
    r = client.get(f"/api/v1/ai/sop-vault/{version_id}/download",
                   headers=store)
    assert r.status_code == 200


# ---- 4. retrieval ---------------------------------------------------

def _seed_ai_doc(text, source_id=None, updated_at=None,
                 embedding=None):
    from app.ai.models import AiChunk, AiDocument, role_scope_str
    from app.ai.ollama_client import MockOllamaClient
    db = _db()
    try:
        doc = AiDocument(
            source_type="TEMPLATE",
            source_id=str(source_id or uuid.uuid4()),
            title="Seed SOP", rev_code="v1",
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            role_scope=role_scope_str(
                ("INSPECTOR", "QUALITY_ENGINEER",
                 "QUALITY_MANAGER", "ADMINISTRATOR")),
            internal_route="/templates", is_current=True)
        if updated_at is not None:
            doc.updated_at = updated_at
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            token_count=len(text.split()),
            embed_model="bge-m3 (mock)",
            embedding=embedding
            if embedding is not None
            else MockOllamaClient().embed([text])[0]))
        db.commit()
        return doc.id, doc.source_id
    finally:
        db.close()


def _qe_user():
    from app import models
    db = _db()
    try:
        return db.query(models.User).filter_by(
            username="qe01").first().id
    finally:
        db.close()


def test_retrieval_exclude_before_cap_and_weak_doc_dropped(
        client, tokens, ai_settings, monkeypatch):
    from app.ai import retriever
    from app.ai.ollama_client import MockOllamaClient
    strong = ("sink mark surface finish cavity cooling pressure "
              "holding moulding quarantine escalate quality")
    weak = "canteen menu lunch tea snacks holiday picnic cricket"
    now = datetime.now(timezone.utc)
    _seed_ai_doc(strong, updated_at=now - timedelta(hours=1))
    _seed_ai_doc(weak, updated_at=now - timedelta(days=2))
    user = SimpleNamespace(
        id=_qe_user(),
        roles=[SimpleNamespace(code="QUALITY_ENGINEER")])
    db = _db()
    try:
        kept, best = retriever.retrieve(
            db, user, "sink mark cavity cooling pressure",
            MockOllamaClient(), min_score=0.35)
        assert best >= 0.35 and kept
        assert all(r.score >= 0.35 for r in kept)
        assert all("canteen" not in r.chunk.text for r in kept)
        # Exclusion in SQL before LIMIT: cap=1, newest doc excluded
        # -> the older permitted doc must still be found.
        _, newest_source = _seed_ai_doc(
            strong + " newest", updated_at=now)
        monkeypatch.setattr(retriever, "CANDIDATE_CAP", 1)
        kept, best = retriever.retrieve(
            db, user, "sink mark cavity cooling pressure",
            MockOllamaClient(), min_score=0.35,
            exclude_source_ids=[newest_source])
        assert kept and kept[0].document.source_id != newest_source
    finally:
        db.close()


def test_single_rare_word_bm25_capped_hindi_expansion_ok(
        client, tokens, ai_settings):
    from app.ai import retriever
    filler = " ".join(f"commonword{i % 7}" for i in range(40))
    for _ in range(40):
        _seed_ai_doc(filler, embedding=[1.0, 0.0])
    _seed_ai_doc("zebraquirk " + filler, embedding=[1.0, 0.0])
    _seed_ai_doc("gauge calibration gauge calibration certificate "
                 "due date gauge calibration record " + filler,
                 embedding=[1.0, 0.0])
    user = SimpleNamespace(
        id=_qe_user(),
        roles=[SimpleNamespace(code="QUALITY_ENGINEER")])

    class Orthogonal:
        embed_model = "bge-m3 (mock)"

        def embed(self, texts):
            return [[0.0, 1.0] for _ in texts]  # cosine = 0

    db = _db()
    try:
        # One rare word of a 4-term query: BM25 alone capped.
        kept, best = retriever.retrieve(
            db, user, "zebraquirk torque pressure temperature",
            Orthogonal(), min_score=0.35)
        assert kept == [] and best <= 0.2001
        # Hindi query expands to gauge+calibration (2 content
        # terms matched): not capped, clears the gate on BM25.
        kept, best = retriever.retrieve(
            db, user, "गेज कैलिब्रेशन कब है", Orthogonal(),
            min_score=0.35)
        assert kept and best > 0.35
        assert "gauge calibration" in kept[0].chunk.text
    finally:
        db.close()


# ---- 5. missing index hooks -----------------------------------------

def test_gauge_patch_and_golden_patch_delete_enqueue(
        client, tokens, ai_settings):
    suffix = uuid.uuid4().hex[:8].upper()
    r = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"),
                    json={"code": f"G-{suffix}", "name": "Hook gauge",
                          "gauge_type": "Vernier", "range_min": 0,
                          "range_max": 25, "range_unit": "mm",
                          "is_active": True})
    assert r.status_code == 201, r.text
    gauge_id = r.json()["id"]
    r = client.patch(f"/api/v1/gauges/{gauge_id}",
                     headers=auth(tokens, "qm01"),
                     json={"notes": "patched calibration note"})
    assert r.status_code == 200, r.text
    # A PENDING create row dedupes the patch event (extractor reads
    # latest state); either way a GAUGE_UPSERT row must exist and
    # the indexed doc must carry the PATCHED note, not the create.
    assert _outbox_rows(gauge_id)[-1][0] == "GAUGE_UPSERT"
    from app.ai.models import AiChunk, AiDocument
    from app.ai.outbox_worker import process_outbox
    db = _db()
    try:
        process_outbox(db, limit=50)
        doc = db.query(AiDocument).filter_by(
            source_type="GAUGE", source_id=gauge_id,
            is_current=True).first()
        assert doc is not None
        texts = [c.text for c in db.query(AiChunk)
                 .filter_by(document_id=doc.id).all()]
        assert any("patched calibration note" in t for t in texts)
    finally:
        db.close()

    from app import models
    from app.golden_sample_models import GoldenSample
    db = _db()
    try:
        revision = db.query(models.PartRevision).first()
        qm = db.query(models.User).filter_by(
            username="qm01").first()
        sample = GoldenSample(
            part_id=revision.part_id, part_revision_id=revision.id,
            view_label=f"Hook view {suffix}", revision_number=1,
            reference_description="draft reference", status="DRAFT",
            object_key=f"golden/hook-{suffix}.png",
            content_type="image/png", size_bytes=10,
            created_by=qm.id)
        db.add(sample)
        db.commit()
        sample_id = sample.id
    finally:
        db.close()
    r = client.patch(f"/api/v1/golden-samples/{sample_id}",
                     headers=auth(tokens, "qm01"),
                     json={"reference_description": "patched ref"})
    assert r.status_code == 200, r.text
    assert _outbox_rows(sample_id)[-1][0] == "GOLDEN_UPDATED"
    r = client.delete(f"/api/v1/golden-samples/{sample_id}",
                      headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    # PENDING update row dedupes the delete event; processing it
    # archives (extractor finds no sample) — no current doc remains.
    assert _outbox_rows(sample_id)
    from app.ai.models import AiDocument
    from app.ai.outbox_worker import process_outbox
    db = _db()
    try:
        process_outbox(db, limit=50)
        assert db.query(AiDocument).filter_by(
            source_type="GOLDEN", source_id=str(sample_id),
            is_current=True).first() is None
    finally:
        db.close()


def test_review_delete_iqc_hooks_present_in_routes():
    """Inspection review/close/delete + IQC submit/release enqueue
    in the same transaction (source-level, mirroring existing
    route-hook assertions; gauge/golden are behavioural above)."""
    import inspect

    from app import routers_inspections, routers_sqm
    from app.ai import extractors
    review_src = inspect.getsource(
        routers_inspections.review_inspection)
    assert "INSPECTION_REVIEWED" in review_src
    delete_src = inspect.getsource(
        routers_inspections.delete_inspection)
    assert "INSPECTION_DELETED" in delete_src
    assert "GRN_IQC_STATUS" in inspect.getsource(
        routers_sqm.submit_iqc)
    assert "GRN_IQC_STATUS" in inspect.getsource(
        routers_sqm.release_batch)
    assert "deleted_at" in inspect.getsource(
        extractors.extract_inspection)


# ---- 6/7/8. health, PII, min-score floor ----------------------------

def test_health_indexed_documents_current(client, tokens,
                                          ai_settings):
    _seed_ai_doc("health count sink mark cavity cooling pressure")
    health = client.get("/api/v1/ai/health",
                        headers=auth(tokens, "qe01")).json()
    assert health["indexed_documents_current"] >= 1
    ai_settings.ai_enabled = False
    health = client.get("/api/v1/ai/health",
                        headers=auth(tokens, "qe01")).json()
    assert health["enabled"] is False
    assert health["indexed_documents_current"] >= 1


def test_pii_dotted_paren_intranet_and_dates_safe():
    from app.ai.safety import redact
    from app.ai.stream_guard import TagBufferFilter
    for raw in ("call 98765.43210 now", "call (98765) 43210 now",
                "call (022) 4890 1234 now", "mail qa@nexvitech now",
                "mail qa@plant-server now"):
        out = redact(raw)
        assert "[redacted-" in out, raw
        assert "98765" not in out and "nexvitech" not in out
    for safe in ("date 2026-12-31 ok", "date 31.12.2026 ok",
                 "due 2026.12.31 ok", "torque 25.5 Nm"):
        assert redact(safe) == safe
    # Streamed split tokens never flush the PII raw.
    for tokens_in in (["call (987", "65) 43210 please [SRC-1]"],
                      ["call 98765.", "43210 please [SRC-1]"],
                      ["mail qa@nex", "vitech please [SRC-1]"]):
        guard = TagBufferFilter(max_citations=1)
        flushed = [guard.feed(t) for t in tokens_in]
        tail, _ = guard.finish()
        whole = "".join(flushed) + tail
        assert "98765" not in whole and "43210" not in whole
        assert "nexvitech" not in whole
        assert "[redacted-" in whole
        assert all("987" not in f and "nex" not in f
                   for f in flushed)
    guard = TagBufferFilter(max_citations=1)
    whole = guard.feed("date 2026-") + guard.feed(
        "12-31 ok [SRC-1]") + guard.finish()[0]
    assert "2026-12-31" in whole


def test_ai_min_score_floor():
    from app.config import Settings
    assert Settings({"AI_MIN_SCORE": "0"}).ai_min_score == 0.05
    assert Settings({"AI_MIN_SCORE": "-5"}).ai_min_score == 0.05
    assert Settings({"AI_MIN_SCORE": "0.2"}).ai_min_score == 0.2
    assert Settings({"AI_MIN_SCORE": "7"}).ai_min_score == 1.0
