"""Advanced AI V2 backend infra: stream guard, worker loop,
vector store, reranker, chat_stream, config defaults.

Temp SQLite / in-memory only; never touches backend/fpa.db, never
calls the network (fake openers), AI stays off by default.
"""
import io
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai import outbox_worker, worker_loop
from app.ai.models import AiChunk, AiIndexOutbox
from app.ai.ollama_client import (AiUnavailable, AiUnavailableError,
                                  MockOllamaClient, OllamaClient)
from app.ai.reranker import (HttpReranker, IdentityReranker,
                             get_reranker, rerank_candidates)
from app.ai.stream_guard import TagBufferFilter
from app.ai.vector_store import (PgVectorStore, QdrantVectorStore,
                                 SqliteNumpyVectorStore,
                                 VectorStoreNotConfigured,
                                 get_vector_store)
from app.config import Settings
from app.database import Base


def fake_settings(**overrides):
    base = dict(
        ai_enabled=False, ai_worker_poll_seconds=5.0,
        ai_index_dir="./ai_index", ai_vector_backend="sqlite_numpy",
        ai_reranker_enabled=False, ai_reranker_url="",
        ai_reranker_model="", ai_qdrant_url="",
        database_url="sqlite:///./fpa.db")
    base.update(overrides)
    return SimpleNamespace(**base)


def run_guard(tokens, max_citations=3):
    guard = TagBufferFilter(max_citations=max_citations)
    flushed = [guard.feed(t) for t in tokens]
    tail, count = guard.finish()
    return "".join(flushed) + tail, count, flushed


# ------------------------------------------------------------------
# stream_guard
# ------------------------------------------------------------------
def test_guard_normal_prose_flushes_immediately():
    guard = TagBufferFilter(max_citations=3)
    assert guard.feed("Torque the bolt to spec. ") == \
        "Torque the bolt to spec. "
    # Trailing word is held one token: it could still grow into an
    # email ("gauge" + "@x.com") with the next token.
    assert guard.feed("Check the gauge.") == "Check the "
    tail, count = guard.finish()
    assert tail == "gauge." and count == 0


def test_guard_streamed_pii_never_flushes_raw_split_tokens():
    text, count, flushed = run_guard(
        ["Mail ajim@", "gmail.com now [SRC-1]."])
    assert "ajim" not in text and "gmail" not in text
    assert "[redacted-email]" in text and count == 1
    assert all("ajim" not in f and "gmail" not in f for f in flushed)
    text, _, flushed = run_guard(
        ["Call 98765 ", "43210 please [SRC-1]"])
    assert "98765" not in text and "43210" not in text
    assert "[redacted-phone]" in text
    assert all("98765" not in f for f in flushed)
    # Dates are not phone numbers and survive.
    text, _, _ = run_guard(["date 2026-12-31 ok"])
    assert "2026-12-31" in text


def test_guard_valid_citation_kept_and_counted_distinct():
    text, count, _ = run_guard(
        ["Use Rev B [SRC-1] and again [SRC-1] plus [SRC-2]."])
    assert text == "Use Rev B [SRC-1] and again [SRC-1] plus [SRC-2]."
    assert count == 2


def test_guard_out_of_range_citation_stripped():
    text, count, _ = run_guard(["Fabricated [SRC-99] claim [SRC-1]."])
    assert "[SRC-99]" not in text
    assert "[SRC-1]" in text and count == 1


def test_guard_split_token_citation_attack():
    text, count, flushed = run_guard(["Claim ", "[SR", "C-99]", " end"])
    assert "SRC-99" not in text and count == 0
    assert all("SRC" not in f for f in flushed)


def test_guard_split_valid_citation():
    text, count, _ = run_guard(["See ", "[S", "RC-", "2", "]", "."])
    assert text == "See [SRC-2]." and count == 1


def test_guard_zero_citation_detection():
    _, count, _ = run_guard(["No evidence cited at all."])
    assert count == 0
    _, count, _ = run_guard(["Only fake [SRC-7] here."], max_citations=6)
    assert count == 0


def test_guard_html_and_script_stripped_split_tokens():
    text, _, flushed = run_guard(
        ["Hi <b>bold</b> ", "<scr", "ipt>", "alert(1)",
         "</scr", "ipt>", " bye"])
    assert text == "Hi bold  bye"
    assert "alert" not in text and "<" not in text
    assert all("scr" not in f for f in flushed)


def test_guard_external_url_replaced_split_tokens():
    text, _, flushed = run_guard(
        ["See ", "ht", "tps://evil.test/x", " now"])
    assert text == "See [external link removed] now"
    assert all("evil" not in f for f in flushed)


def test_guard_www_and_protocol_relative_and_scheme_urls():
    text, _, _ = run_guard(
        ["a www.evil.test b //evil.test/c d javascript:alert(1) e"])
    assert "evil" not in text and "javascript" not in text
    assert text.count("[external link removed]") == 3


def test_guard_markdown_link_keeps_text_drops_target():
    text, count, _ = run_guard(
        ["Read [the SOP](https://evil.test) and ![img](www.evil.test)"])
    assert text == "Read the SOP and img"
    assert "evil" not in text and count == 0


def test_guard_unclosed_fragments_fail_closed_at_finish():
    text, count, _ = run_guard(["Claim [SRC-99"])
    assert "SRC" not in text and count == 0
    text, _, _ = run_guard(["Hi <scr"])
    assert text == "Hi "
    text, _, _ = run_guard(["Hi <script>alert(1)"])
    assert "alert" not in text


def test_guard_harmless_partials_and_math_flush_at_finish():
    text, _, _ = run_guard(["value < 3 and ht"])
    assert text == "value < 3 and ht"
    text, _, _ = run_guard(["the data is file ready"])
    assert text == "the data is file ready"


def test_guard_citation_budget_zero_strips_all():
    text, count, _ = run_guard(["[SRC-1]"], max_citations=0)
    assert text == "" and count == 0


# ------------------------------------------------------------------
# config defaults (V2 env vars, fail-safe parsing)
# ------------------------------------------------------------------
def test_config_v2_defaults_off_and_safe():
    s = Settings({})
    assert s.ai_enabled is False
    assert s.ai_worker_poll_seconds == 5
    assert s.ai_ocr_enabled is False
    assert s.ai_reranker_enabled is False
    assert s.ai_vector_backend == "sqlite_numpy"


def test_config_v2_malformed_values_fall_back():
    s = Settings({"AI_WORKER_POLL_SECONDS": "nan",
                  "AI_VECTOR_BACKEND": "bogus-backend",
                  "AI_OCR_ENABLED": "1", "AI_RERANKER_ENABLED": "yes"})
    assert s.ai_worker_poll_seconds == 5
    assert s.ai_vector_backend == "sqlite_numpy"
    assert s.ai_ocr_enabled is True and s.ai_reranker_enabled is True
    assert Settings({"AI_VECTOR_BACKEND": "pgvector"}
                    ).ai_vector_backend == "pgvector"
    assert Settings({"AI_WORKER_POLL_SECONDS": "99999"}
                    ).ai_worker_poll_seconds == 3600.0


# ------------------------------------------------------------------
# chat_stream
# ------------------------------------------------------------------
def _mock_messages():
    return [{"role": "user", "content":
             "<retrieved_context>\n[SRC-1] Torque is 25 Nm.\n"
             "</retrieved_context>\nMODE: CHAT\nquestion"}]


def test_mock_chat_stream_deterministic_same_as_chat():
    client = MockOllamaClient(Settings({"AI_MOCK": "1"}))
    tokens = list(client.chat_stream(_mock_messages()))
    assert "".join(tokens) == client.chat(_mock_messages())
    assert any("[SRC-1]" in t for t in tokens)
    assert list(client.chat_stream(_mock_messages())) == tokens


def test_ollama_chat_stream_rejects_non_loopback_eagerly():
    client = OllamaClient(Settings(
        {"OLLAMA_BASE_URL": "http://example.com:11434"}))
    with pytest.raises(AiUnavailableError):
        client.chat_stream([])      # raises at call, not on iteration


class _FakeStreamResponse:
    def __init__(self, lines):
        self._lines = list(lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def readline(self, _limit=-1):
        return self._lines.pop(0) if self._lines else b""


def test_ollama_chat_stream_yields_tokens(monkeypatch):
    lines = [
        json.dumps({"message": {"content": "Torque "},
                    "done": False}).encode() + b"\n",
        json.dumps({"message": {"content": "25 Nm [SRC-1]"},
                    "done": True}).encode() + b"\n",
    ]
    fake = SimpleNamespace(
        open=lambda req, timeout=None: _FakeStreamResponse(lines))
    monkeypatch.setattr(OllamaClient, "_opener",
                        staticmethod(lambda: fake))
    client = OllamaClient(Settings({}))
    assert list(client.chat_stream([])) == ["Torque ", "25 Nm [SRC-1]"]


def test_ollama_chat_and_stream_disable_thinking(monkeypatch):
    """Thinking models think by default when "think" is omitted,
    burning num_predict + timeout before any content (Gemma 4)."""
    seen = []

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_open(req, timeout=None):
        seen.append(json.loads(req.data.decode()))
        if seen[-1].get("stream"):
            return _FakeStreamResponse([
                json.dumps({"message": {"content": "ok [SRC-1]"},
                            "done": True}).encode() + b"\n"])
        return FakeResp(json.dumps(
            {"message": {"content": "ok [SRC-1]"}, "done": True}).encode())

    fake = SimpleNamespace(open=fake_open)
    monkeypatch.setattr(OllamaClient, "_opener",
                        staticmethod(lambda: fake))
    client = OllamaClient(Settings({}))
    assert client.chat([]) == "ok [SRC-1]"
    assert list(client.chat_stream([])) == ["ok [SRC-1]"]
    assert [p.get("think") for p in seen] == [False, False]


def test_ollama_chat_stream_malformed_raises(monkeypatch):
    fake = SimpleNamespace(open=lambda req, timeout=None:
                           _FakeStreamResponse([b"not json\n"]))
    monkeypatch.setattr(OllamaClient, "_opener",
                        staticmethod(lambda: fake))
    with pytest.raises(AiUnavailable):
        list(OllamaClient(Settings({})).chat_stream([]))


# ------------------------------------------------------------------
# vector store
# ------------------------------------------------------------------
def test_vector_factory_defaults_to_sqlite_numpy():
    store = get_vector_store(settings=fake_settings())
    assert isinstance(store, SqliteNumpyVectorStore)
    assert store.backend == "sqlite_numpy"
    assert isinstance(get_vector_store(backend="nonsense"),
                      SqliteNumpyVectorStore)


def test_vector_in_memory_search_and_candidate_filter():
    store = SqliteNumpyVectorStore()
    store.upsert("a", [1.0, 0.0], {"k": 1})
    store.upsert("b", [0.0, 1.0])
    store.upsert("c", [0.9, 0.1])
    hits = store.search([1.0, 0.0], limit=2)
    assert [h.chunk_id for h in hits] == ["a", "c"]
    assert hits[0].score == pytest.approx(1.0)
    hits = store.search([1.0, 0.0], candidate_ids=["b"])
    assert [h.chunk_id for h in hits] == ["b"]
    store.delete("a")
    assert store.count() == 2
    with pytest.raises(ValueError):
        store.upsert("bad", [float("nan"), 0.0])


def test_vector_sqlite_db_backed_roundtrip(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/vec.db")
    Base.metadata.create_all(engine, tables=[AiChunk.__table__])
    db = sessionmaker(bind=engine)()
    chunk = AiChunk(document_id=uuid.uuid4(), chunk_idx=0,
                    text="torque", embedding=[1.0, 0.0])
    db.add(chunk)
    db.commit()
    store = SqliteNumpyVectorStore(db=db)
    hits = store.search([1.0, 0.0], candidate_ids=[chunk.id])
    assert hits and hits[0].chunk_id == str(chunk.id)
    store.upsert(chunk.id, [0.0, 1.0], {"embed_model": "mock"})
    db.commit()
    assert store.search([0.0, 1.0])[0].score == pytest.approx(1.0)
    store.delete(chunk.id)
    db.commit()
    assert store.count() == 0
    db.close()


def test_pgvector_stub_not_configured_without_postgres():
    store = PgVectorStore(dsn="sqlite:///./fpa.db")
    assert any("hnsw" in s.lower() for s in store.ddl_statements())
    with pytest.raises(VectorStoreNotConfigured):
        store.search([1.0, 0.0])
    with pytest.raises(VectorStoreNotConfigured):
        store.upsert("x", [1.0])


def test_qdrant_payloads_and_fake_opener_no_network():
    store = QdrantVectorStore(base_url="http://127.0.0.1:6333")
    payload = store.search_payload([1.0, 0.0], limit=6,
                                   candidate_ids=["a", "b"])
    assert payload["filter"]["must"][0]["has_id"] == ["a", "b"]
    assert store.upsert_payload("a", [1.0], {"k": 1})["points"][0][
        "payload"] == {"k": 1}

    body = json.dumps({"result": [
        {"id": "a", "score": 0.9, "payload": {"k": 1}}]}).encode()

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    fake = SimpleNamespace(
        open=lambda req, timeout=None: FakeResp(body))
    store = QdrantVectorStore(opener=fake)
    hits = store.search([1.0, 0.0])
    assert hits[0].chunk_id == "a" and hits[0].score == 0.9


# ------------------------------------------------------------------
# reranker
# ------------------------------------------------------------------
def test_reranker_disabled_is_identity_rrf_order():
    candidates = [SimpleNamespace(rrf=0.1, text="low"),
                  SimpleNamespace(rrf=0.9, text="high")]
    reranker = get_reranker(fake_settings(ai_reranker_enabled=False))
    assert isinstance(reranker, IdentityReranker)
    assert [c.text for c in reranker.rerank("q", candidates)] == \
        ["high", "low"]
    assert reranker.rerank("q", ["a", "b", "c"], top_n=2) == ["a", "b"]


def test_reranker_enabled_but_unconfigured_falls_back():
    reranker = get_reranker(fake_settings(ai_reranker_enabled=True,
                                          ai_reranker_url=""))
    assert isinstance(reranker, IdentityReranker)
    reranker = get_reranker(fake_settings(
        ai_reranker_enabled=True,
        ai_reranker_url="http://example.com:8080"))
    assert isinstance(reranker, IdentityReranker)


def test_reranker_http_reorders_and_failure_falls_back():
    body = json.dumps([{"index": 1, "score": 0.9},
                       {"index": 0, "score": 0.1}]).encode()

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    ok = HttpReranker("http://127.0.0.1:8080", opener=SimpleNamespace(
        open=lambda req, timeout=None: FakeResp(body)))
    assert ok.rerank("q", ["a", "b"]) == ["b", "a"]

    def boom(req, timeout=None):
        raise OSError("connection refused")

    down = HttpReranker("http://127.0.0.1:8080",
                        opener=SimpleNamespace(open=boom))
    assert down.rerank("q", ["a", "b"]) == ["a", "b"]   # never crashes


def test_rerank_candidates_top30_to_top6():
    candidates = [f"c{i}" for i in range(50)]
    out = rerank_candidates("q", candidates,
                            settings=fake_settings())
    assert out == [f"c{i}" for i in range(6)]


# ------------------------------------------------------------------
# worker loop: helpers, heartbeat, disabled behaviour
# ------------------------------------------------------------------
def test_worker_backoff_lease_dlq_helpers():
    now = datetime(2026, 12, 31, tzinfo=timezone.utc)
    assert worker_loop.lease_until(now) == now + timedelta(minutes=5)
    assert worker_loop.backoff_seconds(1) == 120
    assert worker_loop.backoff_seconds(10) == 60 * 30   # capped
    assert worker_loop.backoff_seconds(3, ollama_unavailable=False) == 10
    assert worker_loop.should_dead_letter(5) is True
    assert worker_loop.should_dead_letter(4) is False
    assert worker_loop.should_dead_letter(1, retryable=False) is True
    summary = worker_loop.safe_error_summary(
        "failed for admin@example.com call 9876543210")
    assert "admin@example.com" not in summary
    assert "9876543210" not in summary


def test_worker_heartbeat_health_states(tmp_path):
    path = tmp_path / "worker_heartbeat.json"
    settings = fake_settings(ai_index_dir=str(tmp_path))
    assert worker_loop.worker_health(settings)["status"] == "stopped"
    assert worker_loop.write_heartbeat(
        "running", {"done": 1}, settings=settings)
    health = worker_loop.worker_health(settings)
    assert health["status"] == "healthy"
    assert health["last_result"] == {"done": 1}
    stale = worker_loop.worker_health(settings, now=time.time() + 3600)
    assert stale["status"] == "stale"
    worker_loop.write_heartbeat("stopped", {}, settings=settings)
    assert worker_loop.worker_health(settings)["status"] == "stopped"
    assert path.exists()


def test_worker_disabled_never_opens_db(tmp_path):
    settings = fake_settings(ai_enabled=False,
                             ai_index_dir=str(tmp_path))

    def forbidden_factory():
        raise AssertionError("DB must not be touched while disabled")

    result = worker_loop.run_once(session_factory=forbidden_factory,
                                  settings=settings)
    assert result["skipped_disabled"] is True
    assert worker_loop.run_forever(settings=settings) == 0


def test_worker_run_once_wiring_and_heartbeat(tmp_path, monkeypatch):
    settings = fake_settings(ai_enabled=True,
                             ai_index_dir=str(tmp_path))
    monkeypatch.setattr(worker_loop, "process_outbox",
                        lambda db, client=None, limit=50: {
                            "processed": 2, "done": 2, "failed": 0})
    monkeypatch.setattr(worker_loop, "register_all_models",
                        lambda: None)
    session = SimpleNamespace(close=lambda: None)
    result = worker_loop.run_once(session_factory=lambda: session,
                                  settings=settings)
    assert result["done"] == 2
    assert worker_loop.worker_health(settings)["status"] == "healthy"


# ------------------------------------------------------------------
# worker/outbox integration on temp SQLite: lease, backoff, DLQ
# ------------------------------------------------------------------
@pytest.fixture()
def outbox_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/outbox.db")
    Base.metadata.create_all(engine, tables=[AiIndexOutbox.__table__])
    db = sessionmaker(bind=engine)()
    monkeypatch.setattr(outbox_worker, "get_settings",
                        lambda: fake_settings(ai_enabled=True))
    yield db
    db.close()


def _add_row(db, **overrides):
    row = AiIndexOutbox(event_type="TEST", entity_type="gauge",
                        entity_id="g1", status="PENDING", attempts=0,
                        payload={})
    for key, value in overrides.items():
        setattr(row, key, value)
    db.add(row)
    db.commit()
    return row


def _naive(dt):
    return dt.replace(tzinfo=None) if dt and dt.tzinfo else dt


def test_outbox_lease_blocks_then_crash_reclaim(outbox_db, monkeypatch):
    monkeypatch.setitem(outbox_worker.EXTRACTORS, "gauge",
                        lambda db, eid: None)
    now = datetime.now(timezone.utc)
    row = _add_row(outbox_db, status="PROCESSING",
                   locked_until=now + timedelta(minutes=5))
    result = outbox_worker.process_outbox(outbox_db, client=object())
    assert result["processed"] == 0        # lease held by live worker
    row.locked_until = now - timedelta(minutes=1)   # crashed worker
    outbox_db.commit()
    # Archive path needs ENTITY_SOURCE_TYPE + AiDocument table; the
    # reclaim itself is proven by the claim incrementing attempts.
    monkeypatch.setitem(
        outbox_worker.EXTRACTORS, "gauge",
        lambda db, eid: (_ for _ in ()).throw(
            AiUnavailable("ollama down")))
    result = outbox_worker.process_outbox(outbox_db, client=object())
    assert result["processed"] == 1
    outbox_db.refresh(row)
    assert row.attempts == 1 and row.status == "PENDING"


def test_outbox_exponential_backoff_then_dead_letter(outbox_db,
                                                    monkeypatch):
    def down(db, eid):
        raise AiUnavailable("ollama down")

    monkeypatch.setitem(outbox_worker.EXTRACTORS, "gauge", down)
    row = _add_row(outbox_db)
    before = _naive(datetime.now(timezone.utc))
    outbox_worker.process_outbox(outbox_db, client=object())
    outbox_db.refresh(row)
    assert row.status == "PENDING" and row.attempts == 1
    # backoff 60 * 2**1 = 120s via locked_until
    assert _naive(row.locked_until) >= before + timedelta(seconds=100)
    assert "ollama down" in row.last_error

    row.attempts = outbox_worker.MAX_ATTEMPTS - 1
    row.locked_until = datetime.now(timezone.utc) - timedelta(minutes=1)
    outbox_db.commit()
    result = outbox_worker.process_outbox(outbox_db, client=object())
    outbox_db.refresh(row)
    assert result["failed"] == 1
    assert row.status == "FAILED" and row.locked_until is None
    assert row.attempts == outbox_worker.MAX_ATTEMPTS


def test_outbox_non_retryable_dead_letters_immediately(outbox_db):
    row = _add_row(outbox_db, entity_type="not_allowlisted")
    result = outbox_worker.process_outbox(outbox_db, client=object())
    outbox_db.refresh(row)
    assert result["failed"] == 1 and row.status == "FAILED"
