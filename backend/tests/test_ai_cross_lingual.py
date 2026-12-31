"""Cross-lingual (Hindi / Hinglish / Marathi) retrieval regressions.

Bug: a Hindi question against English SOP chunks got the "no
evidence" refusal — BM25 and the mock embedding are lexical, so
Devanagari tokens had zero overlap with English chunks and the
AI_MIN_SCORE gate refused answerable questions before the LLM ran.

Fix under test: deterministic query-side expansion of HI/Hinglish/MR
quality-domain terms to English SOP terms (app/ai/cross_lingual.py),
Devanagari tokenizer normalisation, answer-language detection in
prompts, and localised refusal text. Gate threshold and RBAC
prefilter are unchanged: unanswerable Hindi still refuses and a
store receiver asking in Hindi still cannot leak the quality corpus.
Temp DB + mock Ollama only (conftest throwaway SQLite).
"""
import hashlib
import json
import uuid

import pytest

from tests.conftest import auth, login

GAUGE_TEXT = (
    "Gauge calibration checkpoint: verify the torque gauge "
    "calibration due date before inspection. Tighten the bolt to "
    "the specified torque, record the gauge reading at the "
    "checkpoint, and obtain Quality Engineer approval. Expired "
    "gauge calibration means stop inspection and quarantine the "
    "batch.")
SINK_TEXT = (
    "Sink mark surface finish checkpoint: compare cavity matte "
    "gloss with the golden sample, verify cushion setting and "
    "cooling time, check holding pressure on the moulding machine. "
    "Sink marks near rib boss mean quarantine the lot and escalate "
    "to Quality Engineer.")
GRN_TEXT = (
    "GRN material receiving SOP: store receiver creates the goods "
    "receipt note, checks invoice and lot quantity, labels "
    "material batches and waits for IQC inspection.")
FILLER_TEXTS = [
    "Colour shade checkpoint: compare part colour against the "
    "master shade card under daylight lamp, record deviation.",
    "Dimension checkpoint: measure length width and hole diameter "
    "with vernier caliper against drawing tolerance limits.",
    "Packing checkpoint: count parts per bin, apply bin card label "
    "with part number revision and batch code before dispatch.",
    "Flash defect checkpoint: excess material at the parting line "
    "of the mould cavity indicates clamp force problems.",
]

HI_GAUGE_Q = ("गेज कैलिब्रेशन और टॉर्क चेकपॉइंट पर स्वीकृति से पहले "
              "क्या जांच करनी चाहिए?")
HI_SINK_Q = "सिंक मार्क आए तो क्या चेक करना है?"
HINGLISH_Q = ("mapak ka anshankan aur kasav ki jaanch manjuri se "
              "pehle kaise karein?")
MR_GAUGE_Q = ("गेज कॅलिब्रेशन आणि टॉर्क तपासणी बिंदूवर मंजुरीपूर्वी "
              "काय तपासावे?")
MR_SINK_Q = "सिंक मार्क आल्यावर काय तपासायचे आहे?"
HI_UNANSWERABLE_Q = ("कैंटीन में आज दोपहर के खाने का मेनू क्या है "
                     "और छुट्टी कैसे मिलेगी?")
EN_GAUGE_Q = ("What gauge calibration and torque check is needed "
              "at the checkpoint before approval?")


@pytest.fixture()
def ai_settings():
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ai_rate_limit_per_minute",
              "ai_min_score")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 100
    yield settings
    for key, value in saved.items():
        setattr(settings, key, value)


def _seed(source_type, title, text):
    from app.ai.models import (ROLE_SCOPE_BY_SOURCE, AiChunk,
                               AiDocument, role_scope_str)
    from app.ai.ollama_client import MockOllamaClient
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        doc = AiDocument(
            source_type=source_type, source_id=str(uuid.uuid4()),
            title=title, rev_code="v1",
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            role_scope=role_scope_str(
                ROLE_SCOPE_BY_SOURCE[source_type]),
            internal_route="/templates", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=0, text=text,
            section_ref="CP-01", token_count=len(text.split()),
            embed_model="bge-m3 (mock)",
            embedding=MockOllamaClient().embed([text])[0]))
        db.commit()
        return doc.id
    finally:
        db.close()


def _seed_corpus():
    _seed("TEMPLATE", "Gauge Torque SOP", GAUGE_TEXT)
    _seed("TEMPLATE", "Sink Mark SOP", SINK_TEXT)
    _seed("GRN", "GRN SOP", GRN_TEXT)
    for i, text in enumerate(FILLER_TEXTS):
        _seed("TEMPLATE", f"Filler SOP {i}", text)


def _chat(client, headers, message, language=None):
    body = {"message": message}
    if language:
        body["language"] = language
    r = client.post("/api/v1/ai/chat", headers=headers, json=body)
    assert r.status_code == 200, r.text
    for block in r.text.split("\n\n"):
        if block.startswith("event: done"):
            return json.loads(block.split("data: ", 1)[1])
    raise AssertionError(f"no done event in SSE: {r.text[:500]}")


# ---- unit: expansion / tokenizer / language detection -------------

def test_expansion_maps_domain_terms_only():
    from app.ai.cross_lingual import expand_query, expansion_terms
    assert set(expansion_terms(HI_GAUGE_Q)) >= {
        "gauge", "calibration", "torque", "checkpoint", "approval"}
    assert set(expansion_terms(MR_GAUGE_Q)) >= {
        "gauge", "calibration", "torque", "approval", "inspection"}
    assert set(expansion_terms(HINGLISH_Q)) >= {
        "gauge", "calibration", "torque", "approval", "inspection"}
    assert set(expansion_terms(HI_SINK_Q)) >= {"sink", "mark"}
    # Truly unanswerable / non-domain: no expansion at all, so the
    # gate sees exactly what it saw before and still refuses.
    assert expansion_terms(HI_UNANSWERABLE_Q) == []
    assert expand_query(HI_UNANSWERABLE_Q) == HI_UNANSWERABLE_Q
    # Plain English is byte-identical (no silent reinterpretation).
    assert expand_query(EN_GAUGE_Q) == EN_GAUGE_Q
    # Marathi attached postpositions resolve to the stem.
    assert "approval" in expansion_terms("मंजुरीपूर्वी")
    assert "point" in expansion_terms("बिंदूवर")


def test_tokenizer_devanagari_normalisation():
    from app.ai.ollama_client import tokenize
    # Danda no longer glues to the last word.
    assert tokenize("टॉर्क।") == ["टॉर्क"]
    # Nukta / chandrabindu / candra-sign variants meet.
    assert tokenize("गेज़") == tokenize("गेज")
    assert tokenize("जाँच") == tokenize("जांच")
    assert tokenize("कॅलिब्रेशन") == tokenize("कैलिब्रेशन")
    # Devanagari digits overlap ASCII digits in chunks.
    assert tokenize("कैविटी २") == ["कैविटी", "2"]
    # English unchanged.
    assert tokenize("Gauge CP-04 rev A") == ["gauge", "cp", "04",
                                             "rev", "a"]


def test_detect_language_and_prompt_instruction():
    from app.ai import prompts
    from app.ai.cross_lingual import detect_language
    assert detect_language(HI_GAUGE_Q) == "hi"
    assert detect_language(MR_GAUGE_Q) == "mr"
    assert detect_language(HINGLISH_Q) == "hinglish"
    assert detect_language(EN_GAUGE_Q) is None

    class _Doc:
        title, rev_code = "SOP", "v1"

    class _Chunk:
        text, section_ref = "gauge calibration", "CP-01"

    class _Item:
        document, chunk = _Doc(), _Chunk()

    # No language param: detected from the question.
    msg = prompts.build_messages("CHAT", HI_GAUGE_Q, [_Item()])
    assert "Answer in Hindi (Devanagari)" in msg[1]["content"]
    msg = prompts.build_messages("CHAT", MR_GAUGE_Q, [_Item()])
    assert "Answer in Marathi (Devanagari)" in msg[1]["content"]
    msg = prompts.build_messages("CHAT", HINGLISH_Q, [_Item()])
    assert "Answer in Hinglish" in msg[1]["content"]
    # English UI default must not force an English answer to a
    # Hindi question; explicit hi/mr still wins over detection.
    msg = prompts.build_messages("CHAT", HI_GAUGE_Q, [_Item()],
                                 language="en")
    assert "Answer in Hindi (Devanagari)" in msg[1]["content"]
    msg = prompts.build_messages("CHAT", HI_GAUGE_Q, [_Item()],
                                 language="mr")
    assert "Answer in Marathi (Devanagari)" in msg[1]["content"]


def test_refusal_text_localised():
    from app.ai import safety
    assert safety.refusal_text(None) == safety.REFUSAL_TEXT
    assert safety.refusal_text("en") == safety.REFUSAL_TEXT
    assert "प्रमाण नहीं" in safety.refusal_text("hi")
    assert "पुरावा नाही" in safety.refusal_text("mr")
    assert "nahi mila" in safety.refusal_text("hinglish")


# ---- end-to-end chat (mock): answerable HI/Hinglish/MR ------------

@pytest.mark.parametrize("question,language,title", [
    (HI_GAUGE_Q, "hi", "Gauge Torque SOP"),
    (HI_GAUGE_Q, None, "Gauge Torque SOP"),      # no language param
    (HI_SINK_Q, "hi", "Sink Mark SOP"),
    (HINGLISH_Q, None, "Gauge Torque SOP"),
    (MR_GAUGE_Q, "mr", "Gauge Torque SOP"),
    (MR_SINK_Q, "mr", "Sink Mark SOP"),
])
def test_hindi_hinglish_marathi_answerable(
        client, tokens, ai_settings, question, language, title):
    _seed_corpus()
    done = _chat(client, auth(tokens, "qe01"), question, language)
    assert done["refused"] is False, done
    assert done["citations"], done
    assert done["citations"][0]["title"] == title, done


def test_hindi_unanswerable_still_refuses_in_hindi(
        client, tokens, ai_settings):
    _seed_corpus()
    done = _chat(client, auth(tokens, "qe01"), HI_UNANSWERABLE_Q,
                 "hi")
    assert done["refused"] is True
    assert done["citations"] == []
    # Refusal itself is in Hindi now, not an English wall.
    assert "प्रमाण नहीं" in done["answer"]


def test_marathi_unanswerable_refuses_in_marathi(
        client, tokens, ai_settings):
    _seed_corpus()
    done = _chat(client, auth(tokens, "qe01"),
                 "कॅन्टीनमध्ये आज दुपारच्या जेवणाचा मेनू काय आहे "
                 "आणि सुट्टी कशी मिळेल?", "mr")
    assert done["refused"] is True
    assert "पुरावा नाही" in done["answer"]


def test_english_unchanged(client, tokens, ai_settings):
    _seed_corpus()
    done = _chat(client, auth(tokens, "qe01"), EN_GAUGE_Q, "en")
    assert done["refused"] is False
    assert done["citations"][0]["title"] == "Gauge Torque SOP"
    done = _chat(client, auth(tokens, "qe01"),
                 "What is today's canteen lunch menu and how do "
                 "I apply for leave?", "en")
    assert done["refused"] is True
    assert done["citations"] == []


def test_hindi_question_does_not_weaken_rbac(
        client, tokens, ai_settings):
    """Expansion happens after the SQL RBAC prefilter: a store
    receiver asking in Hindi still cannot reach TEMPLATE/NCR
    quality corpus, but their own GRN corpus answers in Hindi."""
    _seed_corpus()
    store = {"Authorization":
             f"Bearer {login(client, 'store01')['access_token']}"}
    done = _chat(client, store, HI_GAUGE_Q, "hi")
    assert done["refused"] is True
    assert done["citations"] == []
    assert "torque gauge" not in done["answer"].lower()
    done = _chat(client, store,
                 "GRN में बिना लेबल वाला लॉट आए तो सामग्री की जांच "
                 "कैसे करनी है?", "hi")
    assert done["refused"] is False, done
    assert done["citations"][0]["source_type"] == "GRN"
