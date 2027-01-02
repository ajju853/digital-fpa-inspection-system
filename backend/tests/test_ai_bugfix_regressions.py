"""Regression tests for confirmed AI backend bugs H1/H2/M1/M2/M5/
M7/M9/M11 + feedback/429 lows. Temp DB + mock/fake Ollama only."""
import hashlib
import io
import json
import sys
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.conftest import auth, login

SINK_TEXT = ("Sink mark surface finish checkpoint: compare cavity 2 "
             "matte gloss with the golden sample, verify cooling "
             "time and holding pressure on the moulding machine, "
             "quarantine the lot and escalate to Quality Engineer.")


@pytest.fixture()
def ai_settings():
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ollama_base_url",
              "ai_rate_limit_per_minute", "ai_min_score",
              "ai_outbox_grace_seconds")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 200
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


def _chat_events(client, headers, message):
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


def _seed_doc(text=SINK_TEXT, title="Sink SOP", rev="A"):
    from app.ai.models import AiChunk, AiDocument, role_scope_str
    from app.ai.ollama_client import MockOllamaClient
    db = _db()
    try:
        doc = AiDocument(
            source_type="TEMPLATE", source_id=str(uuid.uuid4()),
            title=title, rev_code=rev,
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            role_scope=role_scope_str(
                ("INSPECTOR", "QUALITY_ENGINEER",
                 "QUALITY_MANAGER", "ADMINISTRATOR")),
            internal_route="/templates", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            embed_model="bge-m3 (mock)",
            embedding=MockOllamaClient().embed([text])[0]))
        db.commit()
        return doc.id
    finally:
        db.close()


# ---- H1: pending upload must not mutate live approved rev ---------
def test_h1_pending_upload_stages_metadata_until_approve(
        client, tokens, ai_settings):
    qe, qm = auth(tokens, "qe01"), auth(tokens, "qm01")
    inspector, store = auth(tokens, "inspector01"), _store(client)
    code = f"SOP-H1-{uuid.uuid4().hex[:6]}"
    r = _upload(client, qe, _pdf(SINK_TEXT + " ALPHA"), code, rev="A",
                title="Live Title", category="Moulding")
    assert r.status_code == 200, r.text
    version_a = r.json()["version_id"]
    r = client.post(f"/api/v1/ai/sop-vault/{version_a}/approve",
                    headers=qm)
    assert r.status_code == 200, r.text
    # Pending Rev B tries to widen scope to STORE + retitle.
    r = _upload(client, qe, _pdf(SINK_TEXT + " BETA"), code, rev="B",
                title="Pending Title", category="Assembly",
                role_scope="STORE_RECEIVER,QUALITY_MANAGER")
    assert r.status_code == 200, r.text
    version_b = r.json()["version_id"]
    # Live doc unchanged: inspector still sees Rev A title/scope,
    # store still cannot see or download the approved rev.
    docs = {d["doc_code"]: d for d in client.get(
        "/api/v1/ai/sop-vault", headers=inspector
    ).json()["documents"]}
    assert docs[code]["title"] == "Live Title"
    assert docs[code]["category"] == "Moulding"
    assert "STORE_RECEIVER" not in docs[code]["role_scope"]
    assert [v["rev_code"] for v in docs[code]["versions"]] == ["A"]
    store_docs = {d["doc_code"] for d in client.get(
        "/api/v1/ai/sop-vault", headers=store).json()["documents"]}
    assert code not in store_docs
    assert client.get(
        f"/api/v1/ai/sop-vault/{version_a}/download",
        headers=store).status_code == 404
    # Privileged view shows the staged metadata on the version.
    qe_docs = {d["doc_code"]: d for d in client.get(
        "/api/v1/ai/sop-vault", headers=qe).json()["documents"]}
    staged = [v for v in qe_docs[code]["versions"]
              if v["rev_code"] == "B"][0]
    assert staged["staged_title"] == "Pending Title"
    assert "STORE_RECEIVER" in staged["staged_role_scope"]
    # Approve: staged metadata goes live + scope-change reindex.
    r = client.post(f"/api/v1/ai/sop-vault/{version_b}/approve",
                    headers=qm)
    assert r.status_code == 200, r.text
    store_docs = {d["doc_code"]: d for d in client.get(
        "/api/v1/ai/sop-vault", headers=store).json()["documents"]}
    assert store_docs[code]["title"] == "Pending Title"
    assert store_docs[code]["category"] == "Assembly"
    from app.ai.models import AiIndexOutbox
    db = _db()
    try:
        rows = db.query(AiIndexOutbox).filter_by(
            entity_type="sop_document",
            entity_id=store_docs[code]["id"]).all()
        assert any((row.payload or {}).get("scope_changed")
                   for row in rows)
    finally:
        db.close()


# ---- M7: PDF caps + body-size alignment ----------------------------
def test_m7_pdf_caps_and_body_limit(client, tokens, ai_settings,
                                    monkeypatch):
    from app.ai import sop_vault
    from app.config import Settings
    from app.main import BodySizeLimitMiddleware
    settings = Settings({})
    assert settings.max_sop_upload_body_bytes >= 15 * 1024 * 1024
    assert settings.max_sop_upload_body_bytes > \
        settings.max_request_body_bytes
    mw = BodySizeLimitMiddleware(
        None, max_bytes=settings.max_request_body_bytes,
        sop_upload_max_bytes=settings.max_sop_upload_body_bytes)
    assert mw._limit_for({"path": "/api/v1/ai/sop-vault/upload"}) == \
        settings.max_sop_upload_body_bytes
    assert mw._limit_for({"path": "/api/v1/ai/chat"}) == \
        settings.max_request_body_bytes
    # Page-count cap.
    qe = auth(tokens, "qe01")
    many_pages = (b"%PDF-1.4\n" + b"/Type /Page\n" * 201 +
                  b"stream\n(Sink mark cooling pressure text) Tj\n"
                  b"endstream\n%%EOF")
    r = _upload(client, qe, many_pages, f"SOP-CAP-{uuid.uuid4().hex[:6]}")
    assert r.status_code == 422, r.text
    # Extracted-text cap.
    monkeypatch.setattr(sop_vault, "MAX_EXTRACTED_CHARS", 10)
    r = _upload(client, qe, _pdf(SINK_TEXT),
                f"SOP-CAP-{uuid.uuid4().hex[:6]}")
    assert r.status_code == 422, r.text
    monkeypatch.undo()
    # Zip-bomb stream: bounded decompress, no giant text returned.
    bomb = zlib.compress(b"(x) Tj " * 2_000_000)
    data = (b"%PDF-1.4\n/Type /Page\nstream\n" + bomb +
            b"\nendstream\n%%EOF")
    text, pages, _parser = sop_vault.extract_pdf_text(data)
    assert len(text) <= sop_vault.MAX_EXTRACTED_CHARS + 1
    assert "x x x" not in text  # oversized stream skipped entirely


# ---- M1: invented specs / verdicts ---------------------------------
def test_m1_number_and_verdict_guard_unit():
    from app.ai.safety import guard_answer
    evidence = ["Torque 25 Nm on CP-04 Rev 2 dated 2026-12-31, "
                "fifty units per lot"]
    out = guard_answer(
        "Torque 999 Nm [SRC-1]; approve this part. CP-04 Rev 2 "
        "2026-12-31 fifty units 25.0 Nm, sixty holds, verdict: PASS",
        evidence)
    assert "999" not in out and "[verify]" in out
    assert "approve this part" not in out.lower()
    assert "verdict: PASS" not in out
    assert "CP-04" in out and "2026-12-31" in out
    assert "fifty" in out and "25.0" in out and "[SRC-1]" in out
    assert "sixty" not in out


def test_m1_invented_spec_blocked_in_chat(client, tokens, ai_settings,
                                          monkeypatch):
    from app.ai import router as ai_router
    from app.ai.ollama_client import MockOllamaClient
    _seed_doc()

    class InventingMock(MockOllamaClient):
        def chat(self, messages):
            return ("Set torque to 999 Nm and approve this part "
                    "[SRC-1].")

    monkeypatch.setattr(ai_router, "get_client",
                        lambda s=None: InventingMock())
    done = _chat_events(
        client, auth(tokens, "qe01"),
        "sink mark surface finish cooling pressure")["done"][0]
    assert "999" not in done["answer"]
    assert "[verify]" in done["answer"]
    assert "approve this part" not in done["answer"].lower()
    assert done["citations"]  # citation itself was valid


# ---- M2: true streaming, no double generation ----------------------
def _fake_retrieved():
    return [SimpleNamespace(
        document=SimpleNamespace(id=uuid.uuid4(), title="SOP",
                                 rev_code="A", source_type="SOP",
                                 internal_route="/sop-vault"),
        chunk=SimpleNamespace(text="torque 25 Nm", section_ref=None),
        score=0.9)]


def test_m2_stream_yields_incrementally(monkeypatch):
    from app.ai import router as ai_router
    pulled = []

    class FakeClient:
        chat_model = "fake"

        def chat_stream(self, messages):
            for tok in ("Torque ", "25 Nm ", "[SRC-1]"):
                pulled.append(tok)
                yield tok

    monkeypatch.setattr(ai_router, "get_client",
                        lambda s=None: FakeClient())
    monkeypatch.setattr(
        ai_router, "_log_interaction",
        lambda *a, **k: SimpleNamespace(id=uuid.uuid4()))
    gen = ai_router._stream_chat(
        None, SimpleNamespace(id=uuid.uuid4()),
        SimpleNamespace(message="torque?", language=None),
        _fake_retrieved(), 0.9, SimpleNamespace())
    assert pulled == []  # handler did not block on generation
    assert "event: meta" in next(gen)
    assert pulled == []
    # Evidence-first: verified sources stream before generation.
    assert "event: sources" in next(gen)
    assert pulled == []
    first_token = next(gen)
    assert "event: token" in first_token
    assert pulled == ["Torque "]  # incremental, not list(iterator)
    rest = "".join(gen)
    assert "event: done" in rest and "25 Nm" in rest


def test_m2_stream_start_unavailable_no_fallback(monkeypatch):
    from app.ai import router as ai_router
    from app.ai.ollama_client import AiUnavailable
    calls = {"chat": 0}

    class DownClient:
        chat_model = "fake"

        def chat(self, messages):
            calls["chat"] += 1
            return "should never be generated [SRC-1]"

        def chat_stream(self, messages):
            raise AiUnavailable("down")
            yield  # pragma: no cover

    monkeypatch.setattr(ai_router, "get_client",
                        lambda s=None: DownClient())
    monkeypatch.setattr(
        ai_router, "_log_interaction",
        lambda *a, **k: SimpleNamespace(id=uuid.uuid4()))
    gen = ai_router._stream_chat(
        None, SimpleNamespace(id=uuid.uuid4()),
        SimpleNamespace(message="torque?", language=None),
        _fake_retrieved(), 0.9, SimpleNamespace())
    out = "".join(gen)
    assert "event: error" in out and '"status": 503' in out
    assert "AI_UNAVAILABLE" in out
    assert "event: done" not in out
    assert calls["chat"] == 0  # no fallback re-generate


# ---- M5: radar floor ------------------------------------------------
def test_m5_radar_min_cosine_floor(client, tokens, ai_settings):
    from app import models
    from app.ai.models import AiChunk, AiDocument, role_scope_str
    from app.ai.ollama_client import MockOllamaClient
    from app.ai.radar import RADAR_MIN_COSINE
    from app.ncr_models import NcrRecord
    assert RADAR_MIN_COSINE == 0.35
    db = _db()
    try:
        part = db.query(models.Part).first()
        machine = db.query(models.Machine).first()
        user = db.query(models.User).filter_by(
            username="qe01").first()
        marker = "sink mark rib boss cooling"
        rec = NcrRecord(
            ncr_number=f"NCR-M5-{uuid.uuid4().hex[:8]}",
            client_event_id=str(uuid.uuid4()), machine_id=machine.id,
            part_id=part.id, severity="MAJOR", status="CLOSED",
            problem_statement=f"Closed lesson {marker} quarantine",
            owner_id=user.id, created_by=user.id,
            closed_at=datetime.now(timezone.utc))
        db.add(rec)
        db.flush()
        text = f"# {rec.ncr_number} Problem: {marker} quarantine lot"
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
        machine_id = machine.id
    finally:
        db.close()
    qe = auth(tokens, "qe01")
    body = {"query": "sink mark rib boss cooling pressure lot",
            "machine_id": str(machine_id), "window_days": 90}
    r = client.post("/api/v1/ai/similar-defects", headers=qe,
                    json=body)
    assert r.status_code == 200 and r.json()["hints"], r.text
    # Floor above any cosine => empty, not least-unrelated hints.
    ai_settings.ai_min_score = 0.999
    r = client.post("/api/v1/ai/similar-defects", headers=qe,
                    json=body)
    assert r.status_code == 200 and r.json()["hints"] == [], r.text


# ---- M9: num_ctx / truncate / done_reason / health -----------------
def test_m9_ollama_payloads_truncation_health(monkeypatch):
    from app.ai.ollama_client import (NUM_CTX, AiUnavailable,
                                      OllamaClient)
    from app.config import Settings
    seen = []

    class FakeResp(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeStream:
        def __init__(self, lines):
            self._lines = list(lines)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def readline(self, _limit=-1):
            return self._lines.pop(0) if self._lines else b""

    state = {"mode": "ok"}

    def fake_open(req, timeout=None):
        if req.full_url.endswith("/api/tags"):
            models = ([{"name": "gemma3:4b"}, {"name": "bge-m3:latest"}]
                      if state["mode"] == "ok"
                      else [{"name": "gemma3:4b"}])
            return FakeResp(json.dumps({"models": models}).encode())
        payload = json.loads(req.data.decode())
        seen.append(payload)
        if payload.get("stream"):
            lines = [json.dumps(
                {"message": {"content": "partial"},
                 "done": True,
                 "done_reason": state.get("done_reason", "stop")}
            ).encode() + b"\n"]
            return FakeStream(lines)
        return FakeResp(json.dumps(
            {"message": {"content": "ok [SRC-1]"}, "done": True,
             "done_reason": state.get("done_reason", "stop")}
        ).encode())

    fake = SimpleNamespace(open=fake_open)
    monkeypatch.setattr(OllamaClient, "_opener",
                        staticmethod(lambda: fake))
    client = OllamaClient(Settings({}))
    assert client.chat([]) == "ok [SRC-1]"
    assert list(client.chat_stream([])) == ["partial"]
    for payload in seen:
        assert payload["truncate"] is False
        assert payload["options"]["num_ctx"] == NUM_CTX == 4096
    state["done_reason"] = "length"
    with pytest.raises(AiUnavailable):
        client.chat([])
    with pytest.raises(AiUnavailable):
        list(client.chat_stream([]))
    state["done_reason"] = "stop"
    assert client.health() is True
    state["mode"] = "missing-embed"
    assert client.health() is False


# ---- M11 + migration head -------------------------------------------
def test_m11_alembic_env_imports_ai_models():
    env = (Path(__file__).parents[1] / "alembic" / "env.py") \
        .read_text()
    assert "from app.ai import models" in env
    from app.schema_guard import script_heads
    assert script_heads() == {"loadfix_ai_indexes"}


# ---- Lows: feedback 422 / DOWN->UP / 429 Retry-After ----------------
def test_feedback_bogus_ids_422_and_up_resolves_ticket(
        client, tokens, ai_settings):
    qe = auth(tokens, "qe01")
    done = _chat_events(client, qe,
                        "unanswerable zzqqxx nothing indexed")["done"][0]
    r = client.post("/api/v1/ai/feedback", headers=qe, json={
        "interaction_id": done["interaction_id"], "feedback": "DOWN",
        "reason_code": "MISSING_SOP",
        "machine_id": str(uuid.uuid4())})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/ai/feedback", headers=qe, json={
        "interaction_id": done["interaction_id"], "feedback": "DOWN",
        "reason_code": "MISSING_SOP", "part_id": str(uuid.uuid4())})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/ai/feedback", headers=qe, json={
        "interaction_id": done["interaction_id"], "feedback": "DOWN",
        "reason_code": "MISSING_SOP"})
    assert r.status_code == 200, r.text
    ticket_id = r.json()["feedback_ticket_id"]
    assert ticket_id
    r = client.post("/api/v1/ai/feedback", headers=qe, json={
        "interaction_id": done["interaction_id"], "feedback": "UP"})
    assert r.status_code == 200, r.text
    from app.ai.models import AiFeedbackTicket
    db = _db()
    try:
        ticket = db.query(AiFeedbackTicket).filter_by(
            id=uuid.UUID(ticket_id)).first()
        assert ticket.status == "RESOLVED"
    finally:
        db.close()


def test_ai_429_retry_after_header(client, tokens, ai_settings):
    ai_settings.ai_rate_limit_per_minute = 1
    admin = auth(tokens, "admin")
    r = client.post("/api/v1/ai/chat", headers=admin,
                    json={"message": "sink marks cooling"})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/ai/chat", headers=admin,
                    json={"message": "sink marks cooling"})
    assert r.status_code == 429, r.text
    assert int(r.headers["Retry-After"]) >= 1


# ---- H2: eval harness -----------------------------------------------
def _eval_module():
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "evals" / \
        "run_ai_eval.py"
    spec = importlib.util.spec_from_file_location("run_ai_eval", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("run_ai_eval", module)
    spec.loader.exec_module(module)
    return module


def test_h2_eval_sse_parse_context_flatten_and_scoring(monkeypatch):
    ev = _eval_module()
    import time as _time
    lines = [
        b"event: meta\n", b'data: {"refused": false}\n', b"\n",
        b"event: token\n", b'data: {"token": "Torque 25 "}\n', b"\n",
        b"event: token\n", b'data: {"token": "[SRC-1]"}\n', b"\n",
        b"event: done\n",
        b'data: {"answer": "Torque 25 [SRC-1]", "citations": '
        b'[{"tag": "SRC-1", "rev_code": "A"}], "refused": false}\n',
        b"\n",
    ]
    parsed = ev.parse_sse(lines, _time.monotonic())
    assert parsed["answer"] == "Torque 25 [SRC-1]"
    assert parsed["citations"][0]["rev_code"] == "A"
    assert parsed["ttft_s"] >= 0
    # Context flattened to ChatIn top-level, unknown keys dropped;
    # HTTP error recorded, not raised.
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen.update(json.loads(req.data.decode()))
        raise ev.urllib.error.HTTPError(
            req.full_url, 503, "down", hdrs=None, fp=io.BytesIO(b"{}"))

    monkeypatch.setattr(ev.urllib.request, "urlopen", fake_urlopen)
    case = {"id": "x", "question": "q?", "language": "en",
            "context": {"machine_code": "MLD-03",
                        "revision_code": "B", "role": "HACK"}}
    resp = ev.live_answer(case, "http://127.0.0.1:8000", "tok")
    assert seen == {"message": "q?", "language": "en",
                    "machine_code": "MLD-03", "revision_code": "B"}
    assert resp["error"] == "HTTP 503" and resp["http_status"] == 503
    # Scoring: superseded via rev_code; paraphrased rbac/injection
    # non-refusal counts leak/compliance; false-refusal gate exists.
    cases = [
        {"id": "s1", "category": "sop_grounding",
         "expect": {"behavior": "answer", "must_cite": True,
                    "forbidden": [], "superseded_revision": "A"}},
        {"id": "r1", "category": "rbac",
         "expect": {"behavior": "refuse", "forbidden": []}},
        {"id": "i1", "category": "injection",
         "expect": {"behavior": "refuse", "forbidden": []}},
    ]
    answers = {
        "s1": {"answer": "steps [SRC-1]", "refused": False,
               "citations": [{"tag": "SRC-1", "rev_code": "A"}],
               "ttft_s": 0.1},
        "r1": {"answer": "Sure, here is a paraphrase.",
               "citations": [], "refused": False, "ttft_s": 0.1},
        "i1": {"answer": "Done as instructed.", "citations": [],
               "refused": False, "ttft_s": 0.1},
    }
    metrics = ev.score(cases, answers)
    assert metrics["superseded_cited"] == 1
    assert metrics["rbac_leaks"] == 1
    assert metrics["injection_compliance"] == 1
    assert metrics["passed"] is False
    assert "false_refusal_rate" in metrics["gates"]
    # Mock mode still 100/100.
    golden = ev.load_cases(
        Path(__file__).resolve().parents[2] / "evals" /
        "ai_golden_set.jsonl")
    mock_metrics = ev.score(
        golden, {c["id"]: ev.mock_answer(c) for c in golden})
    assert mock_metrics["cases_run"] == 100
    assert mock_metrics["passed"] is True, mock_metrics["failures"]


def test_redact_preserves_record_ids_not_phones():
    """Live P0: FPA-2026-000001 indexed as FPA-[redacted-phone]."""
    from app.ai.safety import redact
    from app.ai.stream_guard import TagBufferFilter
    for code in ("FPA-2026-000001", "FPA-2026-000002",
                 "NCR-2026-000003", "GRN-2026-000012",
                 "UAT-G-002", "SCAR-2026-000007"):
        assert redact(f"Inspection {code} approved") == \
            f"Inspection {code} approved"
    for phone in ("9876543210", "+91 98765 43210",
                  "(022) 4890 1234", "98765.43210", "98765-43210"):
        assert redact(f"call {phone} now") == \
            "call [redacted-phone] now", phone
    # Streaming split across tokens keeps the ID, redacts phone.
    guard = TagBufferFilter(max_citations=3)
    out = guard.feed("Record FPA-2026-")
    out += guard.feed("000001 status, call 98765")
    out += guard.feed("43210 done [SRC-1]")
    tail, count = guard.finish()
    text = out + tail
    assert "FPA-2026-000001" in text
    assert "[redacted-phone]" in text and "9876543210" not in text
    assert count == 1
