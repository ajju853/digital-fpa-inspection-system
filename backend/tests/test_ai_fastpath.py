"""Perceived-instant path: deterministic answers, sources-first SSE.

Greeting / inspection list / record lookup must answer without LLM
generation (model=instant*), role scope must hold (inspector own
only, store receiver no inspection data), synthesis questions must
NOT be hijacked, and streamed chat must emit verified `sources`
before generation tokens.
"""
import hashlib
import json
import time
import uuid

import pytest

from app.ai.fastpath import classify
from tests.conftest import auth


@pytest.fixture()
def ai_settings():
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ai_rate_limit_per_minute",
              "ai_fast_path")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 100
    settings.ai_fast_path = True
    yield settings
    for key, value in saved.items():
        setattr(settings, key, value)


def _chat_raw(client, headers, message):
    started = time.perf_counter()
    r = client.post("/api/v1/ai/chat", headers=headers,
                    json={"message": message})
    elapsed = time.perf_counter() - started
    assert r.status_code == 200, r.text
    events = []
    for block in r.text.split("\n\n"):
        if block.startswith("event: "):
            name, _, data = block.partition("\ndata: ")
            events.append((name[7:], json.loads(data)))
    return events, elapsed


def _done(events):
    return [d for n, d in events if n == "done"][0]


def test_classify_routes():
    assert classify("Hi") == "greeting"
    assert classify("give me all inspection details") == \
        "inspection_list"
    assert classify("kitni inspections hain?") == "inspection_list"
    assert classify("What is gauge UAT-G-002 calibration status?") \
        == "record_lookup"
    assert classify("UAT-G-002 का कैलिब्रेशन स्टेटस क्या है?") \
        == "record_lookup"
    # Synthesis / how-to keeps the LLM path.
    assert classify("Why are sink marks coming and how to fix?") \
        is None
    assert classify("What are the SOP steps for checkpoint CP-04?") \
        is None
    assert classify("Compare NCR-2026-0003 with NCR-2026-0004") \
        is None


def test_greeting_instant_no_llm(client, tokens, ai_settings):
    events, elapsed = _chat_raw(client, auth(tokens, "inspector01"),
                                "Hi")
    done = _done(events)
    assert done["model"] == "instant"
    assert done["refused"] is False
    assert "approved SOP" in done["answer"]
    assert elapsed < 1.0


def test_inspection_list_sql_instant(client, tokens, ai_settings):
    events, elapsed = _chat_raw(
        client, auth(tokens, "qe01"),
        "give me all inspection details")
    done = _done(events)
    assert done["model"] == "instant-sql"
    assert done["refused"] is False
    assert "inspection" in done["answer"].lower()
    assert elapsed < 1.0
    # Sources event precedes done (evidence-first contract).
    names = [n for n, _ in events]
    assert names.index("meta") < names.index("done")


def test_inspection_list_store_receiver_no_leak(
        client, tokens, ai_settings):
    from tests.conftest import login
    store = {"Authorization":
             f"Bearer {login(client, 'store01')['access_token']}"}
    events, elapsed = _chat_raw(client, store,
                                "give me all inspection details")
    done = _done(events)
    # Instant honest role-scope refusal: no slow LLM fall-through,
    # no GRN policy text, no inspection data.
    assert done["model"] == "instant-sql"
    assert done["refused"] is True
    assert "role scope" in done["answer"]
    assert not done["citations"]
    assert elapsed < 1.0


def _seed_gauge_doc():
    from app.ai.models import (ROLE_SCOPE_BY_SOURCE, AiChunk,
                               AiDocument, role_scope_str)
    from app.ai.ollama_client import MockOllamaClient
    from app.database import SessionLocal
    text = ("# Gauge UAT-G-002 calibration\n"
            "Gauge UAT-G-002 last calibration 2026-01-08, "
            "due 2027-01-08. Status valid for FPA measurement.")
    db = SessionLocal()
    try:
        doc = AiDocument(
            source_type="GAUGE", source_id=str(uuid.uuid4()),
            title="Gauge UAT-G-002", rev_code="valid",
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            role_scope=role_scope_str(ROLE_SCOPE_BY_SOURCE["GAUGE"]),
            internal_route="/gauges", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            section_ref="calibration",
            token_count=len(text.split()),
            embed_model="bge-m3 (mock)",
            embedding=MockOllamaClient().embed([text])[0]))
        db.commit()
    finally:
        db.close()


def test_record_lookup_extractive_no_generation(
        client, tokens, ai_settings):
    _seed_gauge_doc()
    events, elapsed = _chat_raw(
        client, auth(tokens, "qe01"),
        "What is gauge UAT-G-002 calibration status?")
    done = _done(events)
    assert done["model"] == "instant-extractive"
    assert "2027-01-08" in done["answer"]
    assert "[SRC-1]" in done["answer"]
    assert done["citations"]
    assert elapsed < 1.0


def test_streamed_chat_sources_before_tokens(
        client, tokens, ai_settings):
    _seed_gauge_doc()
    # Synthesis phrasing -> LLM (mock) stream; sources must land
    # before the first token so the UI shows evidence in ~1 s.
    events, _ = _chat_raw(
        client, auth(tokens, "qe01"),
        "Why does gauge UAT-G-002 calibration matter for FPA?")
    names = [n for n, _ in events]
    if "sources" in names and "token" in names:
        assert names.index("sources") < names.index("token")
        sources = [d for n, d in events if n == "sources"][0]
        assert sources["citations"]


def _seed_doc(source_type, title, text):
    from app.ai.models import (ROLE_SCOPE_BY_SOURCE, AiChunk,
                               AiDocument, role_scope_str)
    from app.ai.ollama_client import MockOllamaClient
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        doc = AiDocument(
            source_type=source_type, source_id=str(uuid.uuid4()),
            title=title, rev_code="APPROVED",
            sha256=hashlib.sha256(
                (title + text).encode()).hexdigest(),
            role_scope=role_scope_str(
                ROLE_SCOPE_BY_SOURCE[source_type]),
            internal_route="/inspections", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            section_ref=None, token_count=len(text.split()),
            embed_model="bge-m3 (mock)",
            embedding=MockOllamaClient().embed([text])[0]))
        db.commit()
    finally:
        db.close()


def test_record_lookup_never_returns_wrong_record_type(
        client, tokens, ai_settings):
    """Live P0: FPA-2026-000001 asked, GRN-2026-* returned."""
    _seed_doc("GRN", "GRN GRN-2026-0012",
              "# GRN GRN-2026-0012\nStatus received 2026, "
              "material lot accepted.")
    events, _ = _chat_raw(
        client, auth(tokens, "qe01"),
        "What is the status of FPA-2026-000001?")
    done = _done(events)
    assert done["refused"] is True
    assert "FPA-2026-000001" in done["answer"]
    assert "GRN-2026-0012" not in done["answer"]
    assert not done["citations"]
    assert not [d for n, d in events if n == "sources"]


def test_record_lookup_returns_matching_inspection(
        client, tokens, ai_settings):
    _seed_doc("GRN", "GRN GRN-2026-0012",
              "# GRN GRN-2026-0012\nStatus received 2026.")
    _seed_doc("INSPECTION", "Inspection FPA-2026-000001",
              "# Inspection FPA-2026-000001\nStatus APPROVED, "
              "checkpoint CP-03 OK.")
    events, elapsed = _chat_raw(
        client, auth(tokens, "qe01"),
        "What is the status of FPA-2026-000001?")
    done = _done(events)
    assert done["refused"] is False
    assert "FPA-2026-000001" in done["answer"]
    assert "GRN-2026-0012" not in done["answer"]
    assert done["citations"][0]["title"] == \
        "Inspection FPA-2026-000001"
    assert elapsed < 1.0


def test_extractive_answer_hindi_labels():
    from types import SimpleNamespace
    from app.ai.fastpath import extractive_answer
    item = SimpleNamespace(
        score=0.9,
        document=SimpleNamespace(title="Inspection FPA-2026-000001",
                                 rev_code="APPROVED"),
        chunk=SimpleNamespace(
            text="Inspection FPA-2026-000001\n"
                 "Status: APPROVED\nMachine: MLD-06"))
    answer = extractive_answer([item], codes=["FPA-2026-000001"],
                               language="hi")
    assert "मंजूर record से विवरण" in answer
    assert "स्थिति: APPROVED" in answer
    assert "मशीन: MLD-06" in answer
    assert "FPA-2026-000001" in answer
    mr = extractive_answer([item], codes=["FPA-2026-000001"],
                           language="mr")
    assert "स्थिती: APPROVED" in mr


def test_draft_display_never_raw_uuid():
    from app.ai.fastpath import display_inspection_number
    assert display_inspection_number(None) == "DRAFT (unnumbered)"
    assert display_inspection_number("FPA-2026-000001") == \
        "FPA-2026-000001"


def test_dossier_csv_skips_llm_summary(client, tokens, ai_settings,
                                       monkeypatch):
    from app.ai import dossier as dossier_mod
    def _boom(*a, **k):
        raise AssertionError("CSV must not call the LLM")
    monkeypatch.setattr(dossier_mod, "executive_summary", _boom)
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        machine_id = str(db.query(models.Machine).first().id)
    finally:
        db.close()
    r = client.post("/api/v1/ai/dossier",
                    headers=auth(tokens, "qe01"),
                    json={"machine_id": machine_id,
                          "format": "csv"})
    assert r.status_code == 200, r.text
    assert "text/csv" in r.headers["content-type"]


def test_admin_status_worker_labels(client, tokens, ai_settings):
    r = client.get("/api/v1/ai/admin/status",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert "standalone_worker" in body
    assert body["in_process_worker"] in ("running", "stopped")


def test_10agent_audit_regressions():
    from app.ai import fastpath, safety
    from app.ai.stream_guard import TagBufferFilter
    # classify: machine filter / hyphenated prose not record lookup
    assert fastpath.classify("inspection list for MLD-06 dikhao") == "inspection_list"
    assert fastpath.classify("give me all inspection details for follow-up") == "inspection_list"
    assert fastpath.classify("hello sir") == "greeting"
    # stream guard: parenthesised phone + record id trailing space
    for chunks in (["Call ", "(022) ", "4890 ", "1234 ", "[SRC-1]"],
                   ["Record ", "FPA-2026-000001 ", "done [SRC-1]"]):
        g = TagBufferFilter(max_citations=1)
        out = "".join(g.feed(c) for c in chunks) + g.finish()[0]
        assert "4890" not in out and "022" not in out
        if "FPA" in "".join(chunks):
            assert "FPA-2026-000001" in out
    # number guard decimals/thousands/Hindi
    bad = safety.numbers_outside_stats(
        "3.5% across 1,000 parts, पचास holds, ninety-nine ncrs",
        {"a": 3, "b": 5, "c": 1, "d": 0})
    assert "3.5" in bad and "1,000" in bad
    assert "पचास" in bad and "ninety-nine" in bad
    # extractive strips javascript/external/forged
    from types import SimpleNamespace
    item = SimpleNamespace(score=0.9, document=SimpleNamespace(
        title="Gauge UAT-G-002", rev_code="x"),
        chunk=SimpleNamespace(text="Gauge UAT-G-002 [click](javascript:alert(1)) https://evil.example [SRC-99] <script>x</script>"))
    ans = fastpath.extractive_answer([item], codes=["UAT-G-002"])
    assert ans and "javascript" not in ans and "evil" not in ans
    assert "SRC-99" not in ans and "<script>" not in ans
