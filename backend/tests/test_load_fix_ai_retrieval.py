"""Load-test fix C regression tests (AI retrieval).

Covers: derived-cache O(1) key (no sha256 on hit path), float32
unit vectors + 2048 cap, mutation correctness via updated_at,
exact-code identity vs text-mention vs fake code, corpus
fingerprint 5s TTL, and the loadfix_ai_indexes migration on a
temp DB. Mock/orthogonal embeddings only; no cloud, AI stays OFF
(retriever is called directly, no chat endpoint).
"""
import hashlib
import importlib.util
import math
import time
import uuid
from array import array
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _clear_derived():
    from app.ai import retriever
    with retriever._derived_lock:
        retriever._derived.clear()
    yield
    with retriever._derived_lock:
        retriever._derived.clear()


def _chunk(**kw):
    base = dict(
        id=uuid.uuid4(), text="gauge calibration certificate due date",
        section_ref="calibration", token_count=5,
        embed_model="bge-m3", embedding=[1.0] + [0.0] * 1023,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    base.update(kw)
    return SimpleNamespace(**base)


def _doc(**kw):
    base = dict(title="Gauge UAT-G-002", rev_code="valid",
                source_type="GAUGE")
    base.update(kw)
    return SimpleNamespace(**base)


def test_derived_cache_hit_no_sha256_and_fast(monkeypatch):
    from app.ai import retriever
    chunk, doc = _chunk(), _doc()
    first = retriever._derived_for(chunk, doc)

    calls = []
    real_sha256 = hashlib.sha256

    def spy(*args, **kwargs):
        calls.append(1)
        return real_sha256(*args, **kwargs)

    monkeypatch.setattr(hashlib, "sha256", spy)
    started = time.perf_counter()
    for _ in range(500):
        hit = retriever._derived_for(chunk, doc)
    elapsed = time.perf_counter() - started
    assert hit is first
    assert calls == [], "sha256 must not run on the cache-hit path"
    # Generous bound: old key hashed text+repr(1024-d embedding)
    # per candidate (~0.43ms/hit measured); O(1) key is ~us.
    assert elapsed < 1.0


def test_derived_unit_vector_float32_and_cap():
    from app.ai import retriever
    assert retriever._DERIVED_MAX == 2048
    _tf, _length, unit = retriever._derived_for(_chunk(), _doc())
    assert isinstance(unit, array) and unit.typecode == "f"
    assert unit.itemsize == 4 and len(unit) == 1024
    assert math.isclose(math.sqrt(sum(x * x for x in unit)), 1.0,
                        rel_tol=1e-6)
    # Cosine math unchanged on float32 storage.
    assert math.isclose(retriever._cosine(unit, unit), 1.0,
                        rel_tol=1e-6)
    # Cap enforced with LRU eviction of the oldest entry.
    ids = []
    for _ in range(retriever._DERIVED_MAX + 5):
        c = _chunk(embedding=[1.0, 0.0], text="x", token_count=1)
        ids.append(str(c.id))
        retriever._derived_for(c, _doc())
    assert len(retriever._derived) == retriever._DERIVED_MAX
    assert not any(k[0] == ids[0] for k in retriever._derived)


def test_derived_cache_mutation_via_updated_at_and_header():
    """vector_store mutates embedding in place under the same id;
    updated_at (ORM onupdate) must bust the cached derivation."""
    from app.ai import retriever
    chunk, doc = _chunk(embedding=[1.0, 0.0]), _doc()
    _tf, _len, unit1 = retriever._derived_for(chunk, doc)
    assert list(unit1) == [1.0, 0.0]
    chunk.embedding = [0.0, 1.0]
    chunk.updated_at = chunk.updated_at + timedelta(seconds=1)
    _tf, _len, unit2 = retriever._derived_for(chunk, doc)
    assert list(unit2) == [0.0, 1.0]
    # Header (title) change re-derives BM25 tokens for long chunks.
    long_text = " ".join(["filler"] * 70)
    chunk2 = _chunk(text=long_text, token_count=70,
                    embedding=[1.0, 0.0])
    tf1, _l, _u = retriever._derived_for(
        chunk2, _doc(title="Alphaunique report"))
    tf2, _l, _u = retriever._derived_for(
        chunk2, _doc(title="Betaunique report"))
    assert "alphaunique" in tf1 and "betaunique" not in tf1
    assert "betaunique" in tf2 and "alphaunique" not in tf2


# ---- exact-code gate -------------------------------------------------

class _Orthogonal:
    embed_model = "loadfix-test"

    def embed(self, texts):
        return [[0.0, 1.0] for _ in texts]  # cosine = 0 vs seeds


def _seed(source_type, title, text):
    from app.ai.models import (ROLE_SCOPE_BY_SOURCE, AiChunk,
                               AiDocument, role_scope_str)
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        doc = AiDocument(
            source_type=source_type, source_id=str(uuid.uuid4()),
            title=title, rev_code="APPROVED",
            sha256=hashlib.sha256(
                (title + text + uuid.uuid4().hex).encode()
            ).hexdigest(),
            role_scope=role_scope_str(
                ROLE_SCOPE_BY_SOURCE[source_type]),
            internal_route="/inspections", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            section_ref=None, token_count=len(text.split()),
            embed_model="loadfix-test", embedding=[1.0, 0.0]))
        db.commit()
        return doc.id
    finally:
        db.close()


def _retrieve(query):
    from app.ai import retriever
    from app.database import SessionLocal
    user = SimpleNamespace(
        id=uuid.uuid4(),
        roles=[SimpleNamespace(code="QUALITY_ENGINEER")])
    db = SessionLocal()
    try:
        return retriever.retrieve(db, user, query, _Orthogonal(),
                                  min_score=0.35)
    finally:
        db.close()


def test_exact_code_identity_beats_text_mention(client):
    suffix = uuid.uuid4().int % 900000 + 100000
    code = f"FPA-2099-{suffix}"
    _seed("INSPECTION", f"Inspection {code}",
          f"# Inspection {code}\nStatus APPROVED checkpoint OK.")
    # Mere body mention of the same code in another record.
    _seed("INSPECTION", f"Weekly summary {suffix}",
          f"Reference {code} was discussed in the weekly review "
          "meeting notes for quality planning.")
    kept, best = _retrieve(f"What is the status of {code}?")
    assert kept and kept[0].document.title == f"Inspection {code}"
    assert best >= 0.95 and kept[0].score >= 0.95
    # Text mention no longer earns the 0.9 boost once an identity
    # match exists (full-text scan skipped for that code).
    for item in kept[1:]:
        assert code not in item.document.title
        assert item.score < 0.9


def test_text_only_code_match_still_boosted(client):
    suffix = uuid.uuid4().int % 900000 + 100000
    code = f"NCR-2098-{suffix}"
    _seed("NCR", f"Quality lesson {suffix}",
          f"Lesson learned from {code}: containment verified and "
          "corrective action closed by quality engineering.")
    kept, best = _retrieve(f"What happened with {code}?")
    assert kept and kept[0].document.title == \
        f"Quality lesson {suffix}"
    assert best >= 0.9


def test_fake_code_gets_no_exact_boost(client):
    suffix = uuid.uuid4().int % 900000 + 100000
    _seed("GRN", f"GRN GRN-2097-{suffix}",
          f"# GRN GRN-2097-{suffix}\nStatus received material lot "
          "accepted into store quarantine area.")
    fake = f"FPA-2096-{suffix}"
    kept, best = _retrieve(f"What is the status of {fake}?")
    # No identity/text boost for a code that does not exist; the
    # router/fastpath exact gate therefore refuses (covered by
    # test_ai_fastpath) instead of returning the similar GRN.
    assert best < 0.9
    assert all(fake not in (r.document.title or "") for r in kept)


# ---- corpus fingerprint TTL ------------------------------------------

def test_corpus_fingerprint_ttl(client, monkeypatch):
    from sqlalchemy import event

    from app.ai import router as ai_router
    from app.database import SessionLocal

    ai_router._reset_corpus_fingerprint_cache()
    db = SessionLocal()
    queries = []

    def count(conn, cursor, statement, parameters, context,
              executemany):
        queries.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        first = ai_router._corpus_fingerprint(db)
        assert len(queries) == 3  # docs/latest, chunks, pending
        # Format docs:chunks:latest:pending (latest itself has
        # colons, so check the numeric head/tail only).
        assert first.split(":")[0].isdigit()
        assert first.rsplit(":", 1)[1].isdigit()
        queries.clear()
        second = ai_router._corpus_fingerprint(db)
        assert second == first
        assert queries == [], "TTL hit must run zero queries"
        # Expiry: TTL 0 forces a recount on the next call.
        monkeypatch.setattr(ai_router, "_FP_TTL_SECONDS", 0.0)
        third = ai_router._corpus_fingerprint(db)
        assert third == first and len(queries) == 3
        # Corpus change is picked up once the TTL has expired.
        _seed("GAUGE", f"Gauge LF-{uuid.uuid4().hex[:6]}",
              "gauge calibration record for fingerprint test")
        fourth = ai_router._corpus_fingerprint(db)
        assert fourth != first
    finally:
        event.remove(engine, "before_cursor_execute", count)
        db.close()
        ai_router._reset_corpus_fingerprint_cache()


# ---- migration --------------------------------------------------------

def test_loadfix_migration_upgrade_idempotent_and_downgrade(tmp_path):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect, text

    path = (Path(__file__).resolve().parents[1] / "alembic"
            / "versions" / "loadfix_ai_indexes.py")
    spec = importlib.util.spec_from_file_location(
        "loadfix_ai_indexes", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.revision == "loadfix_ai_indexes"
    assert migration.down_revision == "e7f8a9b0c1d2"

    engine = create_engine(f"sqlite:///{tmp_path}/mig.db")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE ai_documents (id VARCHAR(36) PRIMARY KEY,"
            " is_current BOOLEAN, source_type VARCHAR(32),"
            " updated_at DATETIME)"))
        conn.execute(text(
            "CREATE TABLE inspections (id VARCHAR(36) PRIMARY KEY,"
            " inspection_kind VARCHAR(16), status VARCHAR(32))"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()  # idempotent-ish: no duplicate error
        inspector = inspect(conn)
        ai_indexes = {ix["name"]: ix["column_names"] for ix in
                      inspector.get_indexes("ai_documents")}
        insp_indexes = {ix["name"]: ix["column_names"] for ix in
                        inspector.get_indexes("inspections")}
        assert ai_indexes["ix_ai_doc_current_source_updated"] == [
            "is_current", "source_type", "updated_at"]
        assert insp_indexes["ix_insp_kind_status"] == [
            "inspection_kind", "status"]
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
            migration.downgrade()  # drop-if-present
        inspector = inspect(conn)
        assert "ix_ai_doc_current_source_updated" not in {
            ix["name"] for ix in
            inspector.get_indexes("ai_documents")}
        assert "ix_insp_kind_status" not in {
            ix["name"] for ix in
            inspector.get_indexes("inspections")}
