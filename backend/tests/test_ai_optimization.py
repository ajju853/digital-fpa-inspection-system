"""Industry-optimization regressions: serving profile, caches,
context packing, structure-aware chunking, observability fields.
"""
from types import SimpleNamespace

from app.ai import cache as ai_cache
from app.ai.chunker import chunk_text, contextual_header
from app.ai.ollama_client import OllamaClient
from app.ai.prompts import PROMPT_VERSION
from app.ai.retriever import pack_context
from app.config import Settings


def test_serving_profile_defaults_cpu_friendly():
    s = Settings({})
    assert s.ai_num_ctx == 4096
    assert s.ai_max_output_tokens == 256
    assert s.ai_context_max_chars == 6000
    assert s.ai_keep_alive == "30m"
    assert s.ai_max_concurrent == 1
    assert s.ai_cache_ttl_seconds == 1800
    assert s.ai_fast_path is True


def test_serving_profile_env_clamped():
    s = Settings({"AI_NUM_CTX": "999999", "AI_MAX_CONCURRENT": "0",
                  "AI_CACHE_TTL_SECONDS": "-5"})
    assert s.ai_num_ctx == 32768
    assert s.ai_max_concurrent == 1
    assert s.ai_cache_ttl_seconds == 0


def test_ollama_payload_pinned_profile():
    client = OllamaClient(Settings({}))
    payload = client._chat_payload(
        [{"role": "user", "content": "hi"}], True)
    assert payload["keep_alive"] == "30m"
    assert payload["think"] is False
    assert payload["options"]["num_ctx"] == 4096
    assert payload["options"]["num_predict"] == 256
    assert payload["options"]["temperature"] == 0.1


def test_exact_cache_user_scoped_and_fingerprinted():
    ai_cache.clear_caches()
    base = dict(roles=["INSPECTOR"], context="M1", language="en",
                question="Gauge check?", chat_model="g",
                embed_model="b", prompt_version=PROMPT_VERSION,
                fingerprint="1:2:t:0")
    k1 = ai_cache.answer_key(user_id="u1", **base)
    k2 = ai_cache.answer_key(user_id="u2", **base)
    k3 = ai_cache.answer_key(user_id="u1",
                             **{**base, "fingerprint": "1:3:t:0"})
    assert len({k1, k2, k3}) == 3  # no cross-user / stale-corpus hit
    ai_cache.put_answer(k1, {"answer": "x"}, ttl_seconds=300)
    assert ai_cache.get_answer(k1, ttl_seconds=300)["answer"] == "x"
    assert ai_cache.get_answer(k2, ttl_seconds=300) is None
    assert ai_cache.get_answer(k1, ttl_seconds=0) is None


def _item(score, chars=100):
    return SimpleNamespace(
        score=score,
        chunk=SimpleNamespace(text="x" * chars),
        document=SimpleNamespace(id=str(score)))


def test_pack_context_fewer_better_edge_order():
    items = [_item(0.9), _item(0.8), _item(0.7), _item(0.6),
             _item(0.2), _item(0.1)]
    packed = pack_context(items, max_chars=9000)
    scores = [i.score for i in packed]
    assert scores[0] == 0.9          # best first
    assert scores[-1] == 0.8         # second-best last
    assert 0.2 not in scores and 0.1 not in scores  # weak tail cut
    assert len(packed) <= 5


def test_pack_context_char_cap_keeps_best():
    items = [_item(0.9, 8000), _item(0.8, 8000)]
    packed = pack_context(items, max_chars=9000)
    assert [i.score for i in packed] == [0.9]


def test_chunker_structure_aware_table_and_sections():
    text = ("# Gauge\nCheck due date.\n\n"
            "| Checkpoint | LSL | USL |\n| bore | 10.0 | 10.2 |\n\n"
            "# Moulding\n" + "word " * 700)
    chunks = chunk_text(text)
    assert any("| bore | 10.0 | 10.2 |" in c["text"]
               and "| Checkpoint |" in c["text"] for c in chunks)
    assert chunks[0]["section_ref"] == "Gauge"
    assert all(c["token_count"] <= 340 for c in chunks)


def test_contextual_header_breadcrumb():
    header = contextual_header("Gauge SOP", "Rev C", "Calibration",
                               "SOP")
    assert header == "Gauge SOP | Calibration"


def test_stream_guard_truncated_bracket_before_citation():
    from app.ai.stream_guard import TagBufferFilter
    f = TagBufferFilter(max_citations=1)
    out = "".join(f.feed(t + " ") for t in
                  "Contact [ [SRC-1]".split(" "))
    tail, valid = f.finish()
    assert valid == 1
    assert "[SRC-1]" in out + tail
