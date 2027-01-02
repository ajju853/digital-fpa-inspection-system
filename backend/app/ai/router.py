""" /api/v1/ai/* — Copilot endpoints (draft-only, human decides).

Contract (blueprint p.10):
  GET  /ai/health              any authed; flag + Ollama status
  POST /ai/chat                ai:use; SSE stream, RBAC RAG + citations
  POST /ai/draft/ncr-5why      QE/QM; editable draft JSON, no mutation
  POST /ai/draft/shift-brief   QE/QM; SQL stats + prose draft
  POST /ai/draft/scar-triage   QE/QM; summary + missing-items flags
  POST /ai/feedback            caller; thumbs on own interaction
  GET  /ai/admin/status        ai:admin (QM/Admin); counts only
  POST /ai/admin/reindex       ai:admin; enqueue outbox rebuild

AI_ENABLED=0 => generation/admin routes 503 AI_DISABLED (health
still reports the flag so UIs can hide the Copilot). Ollama down =>
503 AI_UNAVAILABLE. Per-user rate limit => 429 RATE_LIMITED.
No endpoint here mutates inspections/NCR/SCAR/holds — ever.
"""
import hashlib
import json
import math
import inspect
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import (APIRouter, Depends, File, Form, Request, Response,
                     UploadFile)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..config import get_settings, ollama_url_is_loopback
from ..database import get_db
from ..deps import ApiError, get_current_user, require_permission
from ..rate_limit import limiter
from . import cache as ai_cache
from . import dossier as dossier_mod, fastpath
from . import prompts, radar as radar_mod, safety, sop_vault
from .cross_lingual import detect_language
from .models import (AiChunk, AiDocument, AiFeedbackTicket,
                     AiIndexOutbox, AiInteraction, SopDocument,
                     SopVersion)
from .ollama_client import AiUnavailable, get_client
from .outbox_worker import (process_outbox, reindex_all,
                            stale_current_count)
from .retriever import (pack_context, primary_role, retrieve,
                        user_role_codes)

router = APIRouter(prefix="/ai", tags=["ai-copilot"])

# Generation concurrency guard: one CPU generation at a time by
# default (AI_MAX_CONCURRENT). Parallel generations on a laptop
# do not add throughput, they multiply latency for everyone.
_gen_semaphore = None
_gen_semaphore_size = None
_gen_lock = threading.Lock()


def _acquire_generation(settings):
    global _gen_semaphore, _gen_semaphore_size
    size = max(1, int(getattr(settings, "ai_max_concurrent", 1)))
    with _gen_lock:
        if _gen_semaphore is None or _gen_semaphore_size != size:
            _gen_semaphore = threading.BoundedSemaphore(size)
            _gen_semaphore_size = size
        sem = _gen_semaphore
    wait = float(getattr(settings, "ai_queue_timeout_seconds", 5))
    if not sem.acquire(timeout=wait):
        raise ApiError(429, "AI_BUSY",
                       "AI Copilot is answering another question; "
                       "retry in a few seconds",
                       {"retry_after_seconds": 5})
    return sem


# Corpus-fingerprint TTL cache (load-test fix): the fingerprint is
# 3 linear count scans and ran on EVERY cache-eligible chat,
# including exact-cache hits (9.5ms @2k docs -> 40ms @10k). It is
# now memoised in-process for 5s. Staleness bound: a corpus change
# (reindex/supersession/outbox) may keep serving the previous
# fingerprint — and therefore previous exact-cache answers — for
# at most 5 seconds; after that the fingerprint is recomputed and
# cache keys change exactly as before. Cache-key semantics are
# unchanged (same string format, same inputs). Keyed by database
# bind so a second DB (tests/tools) never inherits another DB's
# fingerprint. Thread-safe: the lock is held across the recount,
# so concurrent chats share one recount instead of stampeding.
_FP_TTL_SECONDS = 5.0
_fp_lock = threading.Lock()
_fp_cache = None  # (db_key, stored_at_monotonic, fingerprint)


def _reset_corpus_fingerprint_cache():
    global _fp_cache
    with _fp_lock:
        _fp_cache = None


def _corpus_fingerprint(db):
    """Cheap index version for exact-cache invalidation (5s TTL)."""
    global _fp_cache
    try:
        bind = db.get_bind()
        db_key = str(getattr(bind, "url", None) or id(bind))
    except Exception:
        db_key = f"session:{id(db)}"
    with _fp_lock:
        now = time.monotonic()
        if _fp_cache is not None and _fp_cache[0] == db_key \
                and now - _fp_cache[1] < _FP_TTL_SECONDS:
            return _fp_cache[2]
        docs, latest = db.query(
            func.count(AiDocument.id),
            func.max(AiDocument.updated_at)).filter(
                AiDocument.is_current.is_(True)).first() or (0, None)
        chunks = db.query(func.count(AiChunk.id)).join(
            AiDocument, AiChunk.document_id == AiDocument.id).filter(
                AiDocument.is_current.is_(True)).scalar() or 0
        pending = db.query(func.count(AiIndexOutbox.id)).filter(
            AiIndexOutbox.status.in_(
                ("PENDING", "PROCESSING"))).scalar() or 0
        fingerprint = f"{docs}:{chunks}:{latest}:{pending}"
        _fp_cache = (db_key, time.monotonic(), fingerprint)
        return fingerprint


def _percentile(values, pct):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    idx = min(len(vals) - 1, max(0, int(round(
        pct / 100 * (len(vals) - 1)))))
    return vals[idx]


_CODE = r"^[A-Za-z0-9][A-Za-z0-9._\-/ ]{0,63}$"


class ChatIn(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _no_audio(cls, data):
        if isinstance(data, dict) and any(
                k in data for k in ("audio", "audio_base64", "voice")):
            raise ValueError("audio must never be sent; transcript only")
        return data

    message: str = Field(min_length=1, max_length=2000)
    machine_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None
    # Mobile locked context (checklist/Home): display codes are
    # resolved to ids server-side when UUIDs are absent; revision /
    # checkpoint codes only sharpen the retrieval query. Strict
    # pattern so context can never forge prompt blocks.
    machine_code: str | None = Field(default=None, pattern=_CODE)
    part_number: str | None = Field(default=None, pattern=_CODE)
    revision_code: str | None = Field(default=None, pattern=_CODE)
    checkpoint_code: str | None = Field(default=None, pattern=_CODE)
    inspection_id: uuid.UUID | None = None
    # Whitelisted EN/HI/MR only; the value selects a fixed prompt
    # phrase and never enters the prompt verbatim.
    language: str | None = Field(
        default=None, pattern="^(?i:en|hi|mr)$")

    @field_validator("message")
    @classmethod
    def _message_not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


class NcrDraftIn(BaseModel):
    ncr_id: uuid.UUID


class ShiftBriefIn(BaseModel):
    hours: int = Field(default=12, ge=1, le=72)
    shift_label: str | None = Field(default=None, max_length=64)
    language: str | None = Field(
        default=None, pattern="^(?i:en|hi|mr)$")

    @field_validator("shift_label")
    @classmethod
    def _label_single_line(cls, value):
        if value is None:
            return value
        # The label lands in the prompt question; keep it one line so
        # it cannot forge prompt blocks (sql_stats/retrieved_context).
        return " ".join(value.split())[:64] or None


class ScarTriageIn(BaseModel):
    scar_id: uuid.UUID


class FeedbackIn(BaseModel):
    interaction_id: uuid.UUID
    feedback: str = Field(pattern="^(UP|DOWN)$")
    # V2 triage: on DOWN, a reason-coded ticket (no raw prompt/PII).
    reason_code: str | None = Field(
        default=None,
        pattern="^(MISSING_SOP|OUTDATED_REV|LANGUAGE|UNHELPFUL)$")
    machine_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None


class SimilarDefectsIn(BaseModel):
    query: str = Field(min_length=15, max_length=2000)
    machine_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None
    window_days: int = Field(default=90, ge=1, le=366)
    limit: int = Field(default=10, ge=1, le=25)

    @field_validator("query")
    @classmethod
    def _query_min(cls, value):
        value = value.strip()
        if len(value) < 15:
            raise ValueError("query must be at least 15 characters")
        return value


class DossierIn(BaseModel):
    machine_id: uuid.UUID
    window_days: int = Field(default=90, ge=1, le=366)
    format: str = Field(default="json", pattern="^(json|csv|pdf)$")


class DlqRetryIn(BaseModel):
    limit: int = Field(default=100, ge=1, le=500)


def _require_enabled():
    settings = get_settings()
    if not settings.ai_enabled:
        raise ApiError(503, "AI_DISABLED",
                       "AI Copilot is disabled (AI_ENABLED=0); "
                       "core FPA is unaffected")
    if not settings.ai_mock and not ollama_url_is_loopback(
            settings.ollama_base_url):
        raise ApiError(503, "AI_UNAVAILABLE",
                       "OLLAMA_BASE_URL must be loopback-only")
    return settings


def _rate_limit(user):
    settings = get_settings()
    ok, info = limiter.acquire(
        [("ai", f"ai:user:{user.id}",
          settings.ai_rate_limit_per_minute)], 60)
    if not ok:
        raise ApiError(429, "RATE_LIMITED",
                       "AI rate limit exceeded; retry later",
                       {"bucket": "ai", "limit": info["limit"],
                        "window_seconds": 60,
                        "retry_after_seconds": info["retry_after_seconds"]})


def _require_roles(user, roles, what):
    if not (set(user_role_codes(user)) & set(roles)):
        raise ApiError(403, "FORBIDDEN",
                       f"{what} is restricted to "
                       f"{'/'.join(roles)}")


def _log_interaction(db, user, mode, query, cited_doc_ids, model,
                     refused, latency_ms, score=None, ttft_ms=None,
                     retrieval_ms=None, retrieved_count=0,
                     cache_hit=False):
    if score is not None and not math.isfinite(score):
        score = None  # NaN/inf must never reach the audit row/JSON
    row = AiInteraction(
        user_id=user.id, role=primary_role(user), mode=mode,
        query_hash=hashlib.sha256((query or "").encode()).hexdigest(),
        query_len=len(query or ""),
        cited_doc_ids=[str(d) for d in cited_doc_ids],
        model=model, refused=refused, latency_ms=int(latency_ms),
        score=score,
        ttft_ms=int(ttft_ms) if ttft_ms is not None else None,
        retrieval_ms=(int(retrieval_ms)
                      if retrieval_ms is not None else None),
        retrieved_count=int(retrieved_count or 0),
        cache_hit=bool(cache_hit),
        prompt_version=prompts.PROMPT_VERSION)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _citations(retrieved, cited_indexes):
    out = []
    for n in cited_indexes:
        item = retrieved[n - 1]
        out.append({
            "tag": f"SRC-{n}", "document_id": str(item.document.id),
            "source_type": item.document.source_type,
            "title": item.document.title,
            "rev_code": item.document.rev_code,
            "section_ref": item.chunk.section_ref,
            "internal_route": item.document.internal_route,
            "score": round(item.score, 4)})
    return out


def _evidence_texts(retrieved):
    """Chunk text + title + rev_code: the only sources an answer's
    numbers may come from (M1 grounded-number guard)."""
    texts = []
    for item in retrieved or []:
        texts.append(item.chunk.text or "")
        texts.append(item.document.title or "")
        texts.append(item.document.rev_code or "")
    return texts


def _answer_language(language, question):
    """Explicit hi/mr wins; a HI/MR/Hinglish question overrides an
    English UI default/absent language (prompts.py same rule)."""
    key = str(language or "").strip().lower()
    if key in ("hi", "mr"):
        return key
    return detect_language(question) or (key or None)


def _generate(db, user, mode, question, retrieved, best_score,
              settings, stats=None, language=None):
    """Score gate -> LLM -> citation verification. Returns dict."""
    # Draft source text (NCR problem statement, SCAR reply) is not
    # length-capped by a request schema like chat is; bound what
    # enters the prompt so one huge record cannot blow the context.
    question = (question or "")[:4000]
    started = time.perf_counter()
    client = get_client(settings)
    retrieved = pack_context(
        retrieved,
        max_chars=int(getattr(settings, "ai_context_max_chars", 6000)),
        max_chunks=3 if mode == "CHAT" else 5)
    answer_lang = _answer_language(language, question)
    if mode != "DRAFT_SHIFT_BRIEF" and (
            not retrieved or best_score < settings.ai_min_score):
        latency = (time.perf_counter() - started) * 1000
        row = _log_interaction(db, user, mode, question, [],
                               client.chat_model, True, latency,
                               best_score)
        return {"answer": safety.refusal_text(answer_lang),
                "citations": [],
                "refused": True, "interaction_id": str(row.id),
                "model": client.chat_model, "draft_only": True}
    sem = _acquire_generation(settings)
    try:
        messages = prompts.build_messages(
            mode, question, retrieved, stats=stats, language=language)
        max_tokens = (256 if mode == "DRAFT_SHIFT_BRIEF" else
                      512 if mode.startswith("DRAFT_") else None)
        if "max_tokens" in inspect.signature(client.chat).parameters:
            raw = client.chat(messages, max_tokens=max_tokens)
        else:  # older/custom client doubles
            raw = client.chat(messages)
    except AiUnavailable as exc:
        raise ApiError(503, "AI_UNAVAILABLE",
                       "Local AI service is unreachable; core FPA "
                       "screens stay fully operational") from exc
    finally:
        sem.release()
    if mode == "DRAFT_SHIFT_BRIEF" and safety.INSUFFICIENT in raw:
        # The refusal token is not a brief: deterministic stats
        # prose instead of leaking INSUFFICIENT_EVIDENCE to the UI.
        text = "; ".join(f"{k}: {v}" for k, v in (stats or {}).items())
        cited, refused = [], False
    elif mode == "DRAFT_SHIFT_BRIEF":
        # Same output safety as every other mode: fake citations,
        # external URLs, raw HTML and PII are stripped from the text
        # actually returned (previously only the citation list was
        # filtered and the raw prose went out untouched). Then
        # numbers: SQL only, invented counts become [verify].
        text, cited = safety.strip_invalid_citations(
            raw, len(retrieved))
        text = safety.replace_numbers_outside_stats(text, stats or {})
        text = safety.strip_verdict_phrases(text)
        refused = False
    else:
        text, cited, refused = safety.verify_answer(raw, len(retrieved))
        if refused:
            text = safety.refusal_text(answer_lang)
        if not refused:
            # M1: a valid citation must not launder invented specs
            # or an AI verdict (CHAT/NCR/SCAR all land here).
            text = safety.guard_answer(
                text, _evidence_texts(retrieved), stats)
    latency = (time.perf_counter() - started) * 1000
    cited_docs = [retrieved[n - 1].document.id for n in cited]
    row = _log_interaction(db, user, mode, question, cited_docs,
                           client.chat_model, refused, latency,
                           best_score,
                           retrieved_count=len(retrieved))
    return {"answer": text, "citations": _citations(retrieved, cited),
            "refused": refused, "interaction_id": str(row.id),
            "model": client.chat_model, "draft_only": True}


def _retrieve_or_503(db, user, query, settings, **kw):
    client = get_client(settings)
    try:
        return retrieve(db, user, (query or "")[:4000], client,
                        min_score=settings.ai_min_score, **kw)
    except AiUnavailable as exc:
        raise ApiError(503, "AI_UNAVAILABLE",
                       "Local AI service is unreachable; core FPA "
                       "screens stay fully operational") from exc


# Model warmup throttle: the sheet/drawer health probe fires when
# the operator opens Copilot — preload chat+embed in the background
# then, so the first question does not pay cold model load. At most
# one warmup per 10 minutes per process; never blocks health.
_warmup_lock = threading.Lock()
_warmup_last = -1e9


def _maybe_warmup(settings):
    global _warmup_last
    if getattr(settings, "ai_mock", False):
        return
    with _warmup_lock:
        if time.monotonic() - _warmup_last < 600:
            return
        _warmup_last = time.monotonic()

    def _run():
        try:
            client = get_client(settings)
            warm = getattr(client, "warmup", None)
            if warm:
                warm()
        except Exception:
            pass  # best-effort; chat surfaces AI_UNAVAILABLE honestly

    threading.Thread(target=_run, daemon=True,
                     name="ai-warmup").start()


@router.get("/health", response_model=dict)
def ai_health(user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    settings = get_settings()
    # Mobile Copilot subtitle reads this field; it must exist in
    # both states (count of citable, is_current documents).
    indexed_current = db.query(func.count(AiDocument.id)).filter(
        AiDocument.is_current.is_(True)).scalar() or 0
    if not settings.ai_enabled:
        return {"enabled": False, "ollama": "disabled",
                "chat_model": settings.ai_chat_model,
                "embed_model": settings.ai_embed_model,
                "indexed_documents_current": indexed_current,
                "draft_only": True}
    client = get_client(settings)
    _maybe_warmup(settings)
    return {"enabled": True,
            "ollama": "healthy" if client.health() else "unavailable",
            "mock": bool(settings.ai_mock),
            "chat_model": settings.ai_chat_model,
            "embed_model": settings.ai_embed_model,
            "min_score": settings.ai_min_score,
            "indexed_documents_current": indexed_current,
            "draft_only": True}


def _sse_event(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def _make_tag_filter(max_citations):
    """Parallel-agent stream_guard, coded defensively: any shape
    mismatch returns None and chat falls back to the verified
    non-stream path."""
    try:
        from .stream_guard import TagBufferFilter
    except Exception:
        return None
    for args, kwargs in (((), {"max_citations": max_citations}),
                         ((max_citations,), {}), ((), {})):
        try:
            return TagBufferFilter(*args, **kwargs)
        except TypeError:
            continue
    return None


def _stream_chat(db, user, body, retrieved, best, settings,
                 cache_key=None, retrieval_ms=None):
    """SSE generator using chat_stream + TagBufferFilter, or None
    when streaming is unavailable (caller falls back to the verified
    non-stream path). Tokens are yielded incrementally as Ollama
    produces them (M2: no list(iterator), no eager next() blocking
    the handler). A stream-start AiUnavailable emits an error/503
    event directly — it must NOT fall back to a second, non-stream
    generation (double Ollama call). End of stream with 0 valid
    citations / INSUFFICIENT_EVIDENCE / mid-stream error emits
    event: replace_refusal so the client swaps any partial text
    for the honest refusal."""
    client = get_client(settings)
    chat_stream = getattr(client, "chat_stream", None)
    if chat_stream is None:
        return None
    # Pack FIRST, then size the stream guard to the packed set:
    # sizing it to the pre-pack list (up to 6) let the model flush
    # a fabricated [SRC-6] token to the client when only 3 chunks
    # were actually in context / citable in the done frame.
    retrieved = pack_context(
        retrieved,
        max_chars=int(getattr(settings, "ai_context_max_chars", 6000)),
        max_chunks=3)
    tag_filter = _make_tag_filter(len(retrieved))
    if tag_filter is None:
        return None
    messages = prompts.build_messages(
        "CHAT", body.message, retrieved, language=body.language)
    _gen_sem_holder = {"sem": None}

    def _gen():
        started = time.perf_counter()
        ttft_ms = None
        sem = None
        try:
            sem = _acquire_generation(settings)
            _gen_sem_holder["sem"] = sem
        except ApiError:
            yield _sse_event("error", {
                "status": 429, "code": "AI_BUSY",
                "message": "AI Copilot is answering another "
                           "question; retry in a few seconds",
                "refused": True, "draft_only": True})
            return
        yield _sse_event("meta", {"refused": False,
                                  "model": client.chat_model,
                                  "draft_only": True,
                                  "streaming": True})
        # Evidence-first: verified sources reach the operator in
        # ~1 s (retrieval only), while CPU generation drafts the
        # prose. Citations here are the exact set the final answer
        # may cite — same RBAC prefilter, no preview of unverified
        # model text.
        yield _sse_event("sources", {
            "citations": _citations(
                retrieved, list(range(1, len(retrieved) + 1))),
            "draft_only": True})
        emitted, raw_parts = [], []
        stream_error = False
        unavailable_at_start = False
        try:
            for token in chat_stream(messages):
                if token is None:
                    continue
                if ttft_ms is None and str(token).strip():
                    ttft_ms = (time.perf_counter() - started) * 1000
                token = str(token)
                raw_parts.append(token)
                piece = tag_filter.feed(token)
                if piece:
                    emitted.append(piece)
                    yield _sse_event("token", {"token": piece})
        except AiUnavailable:
            # No token ever arrived => Ollama is down at stream
            # start: 503 event, no fallback re-generate. Partial
            # tokens already sent => replace_refusal below.
            if raw_parts:
                stream_error = True
            else:
                unavailable_at_start = True
        except Exception:
            stream_error = True
        if unavailable_at_start:
            latency = (time.perf_counter() - started) * 1000
            row = _log_interaction(db, user, "CHAT", body.message,
                                   [], client.chat_model, True,
                                   latency, best)
            yield _sse_event("error", {
                "status": 503, "code": "AI_UNAVAILABLE",
                "message": "Local AI service is unreachable; core "
                           "FPA screens stay fully operational",
                "refused": True,
                "interaction_id": str(row.id),
                "model": client.chat_model, "draft_only": True})
            return
        final_text, valid_count = "", None
        try:
            finished = tag_filter.finish()
            if isinstance(finished, (tuple, list)):
                final_text = str(finished[0]) if finished else ""
                if len(finished) > 1:
                    valid_count = finished[1]
            elif isinstance(finished, str):
                final_text = finished
        except Exception:
            stream_error = True
        if isinstance(valid_count, (list, tuple, set)):
            valid_count = len(valid_count)
        # finish() returns only the held remainder (stream_guard
        # contract); the full candidate is emitted + remainder.
        candidate = "".join(emitted) + final_text
        raw = "".join(raw_parts)
        text, cited, refused = safety.verify_answer(
            candidate, len(retrieved))
        if stream_error or valid_count == 0 or \
                safety.INSUFFICIENT in raw or \
                safety.INSUFFICIENT in candidate:
            text, cited, refused = safety.refusal_text(
                _answer_language(body.language, body.message)), [], True
        elif refused:
            text = safety.refusal_text(
                _answer_language(body.language, body.message))
        if not refused:
            # M1 on the final text too (done.answer replaces the
            # streamed partial on the client): invented numbers ->
            # [verify], verdict phrases stripped.
            text = safety.guard_answer(
                text, _evidence_texts(retrieved))
        latency = (time.perf_counter() - started) * 1000
        row = _log_interaction(
            db, user, "CHAT", body.message,
            [retrieved[n - 1].document.id for n in cited],
            client.chat_model, refused, latency, best,
            ttft_ms=ttft_ms, retrieval_ms=retrieval_ms,
            retrieved_count=len(retrieved))
        if cache_key and not refused:
            ai_cache.put_answer(cache_key, {
                "answer": text,
                "citations": _citations(retrieved, cited),
                "cited_doc_ids": [str(retrieved[n - 1].document.id)
                                  for n in cited],
                "refused": False, "model": client.chat_model,
                "score": best},
                ttl_seconds=getattr(settings,
                                    "ai_cache_ttl_seconds", 300))
        if refused:
            yield _sse_event("replace_refusal",
                             {"answer": text, "refused": True})
        yield _sse_event("done", {
            "answer": text,
            "citations": _citations(retrieved, cited),
            "refused": refused, "interaction_id": str(row.id),
            "model": client.chat_model, "draft_only": True})
    def _wrapped():
        # Release on completion, error AND client disconnect
        # (GeneratorExit at a yield): a leaked permit would wedge
        # the copilot at AI_BUSY until restart.
        try:
            yield from _gen()
        finally:
            sem = _gen_sem_holder.get("sem")
            if sem is not None:
                _gen_sem_holder["sem"] = None
                sem.release()

    return _wrapped()


def _instant_response(db, user, body, answer, citations, model,
                      started, score=None, cited_doc_ids=None,
                      refused=False):
    """Deterministic fast-path answer as the same SSE contract
    (meta/token/done) — clients need no special case, feedback and
    audit logging work identically, latency is SQL/extractive only."""
    row = _log_interaction(
        db, user, "CHAT", body.message, cited_doc_ids or [],
        model, refused, (time.perf_counter() - started) * 1000,
        score, ttft_ms=0, retrieval_ms=0,
        retrieved_count=len(citations or []))

    def _sse():
        yield _sse_event("meta", {"refused": refused, "model": model,
                                  "draft_only": True,
                                  "instant": True})
        if citations:
            yield _sse_event("sources", {"citations": citations,
                                         "draft_only": True})
        yield _sse_event("token", {"token": answer})
        yield _sse_event("done", {
            "answer": answer, "citations": citations or [],
            "refused": refused, "interaction_id": str(row.id),
            "model": model, "draft_only": True, "instant": True})

    return StreamingResponse(
        _sse(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache",
                 "X-Accel-Buffering": "no"})


@router.post("/chat", response_model=dict)
def ai_chat(body: ChatIn, request: Request,
            user: models.User = Depends(require_permission("ai:use")),
            db: Session = Depends(get_db)):
    settings = _require_enabled()
    _rate_limit(user)
    # Perceived-instant path: greeting / inspection list never touch
    # embedding or generation (SQL only, well under 1 s). Record
    # lookups are handled extractively after retrieval below.
    _fast_started = time.perf_counter()
    _fast_kind = (fastpath.classify(body.message)
                  if getattr(settings, "ai_fast_path", True) else None)
    if _fast_kind == "greeting":
        return _instant_response(
            db, user, body,
            fastpath.greeting_answer(
                _answer_language(body.language, body.message)),
            [], "instant", _fast_started)
    if _fast_kind == "inspection_list" and not (
            body.inspection_id is not None
            and body.machine_id is None and body.part_id is None
            and not body.machine_code and not body.part_number):
        # Locked machine/part context scopes the SQL answer; an
        # inspection-only context falls through (plant-wide counts
        # would answer the wrong scope).
        result = fastpath.inspection_list_answer(
            db, user,
            language=_answer_language(body.language, body.message),
            message=body.message, machine_id=body.machine_id,
            part_id=body.part_id, machine_code=body.machine_code,
            part_number=body.part_number)
        if result is not None:
            return _instant_response(
                db, user, body, result["answer"],
                result["citations"], "instant-sql", _fast_started,
                cited_doc_ids=[c["document_id"]
                               for c in result["citations"]],
                refused=bool(result.get("refused")))
    machine_id, part_id = body.machine_id, body.part_id
    if machine_id is None and body.machine_code:
        row = (db.query(models.Machine)
               .filter(func.upper(models.Machine.code)
                       == body.machine_code.strip().upper(),
                       models.Machine.deleted_at.is_(None)).first())
        machine_id = row.id if row else None
    if part_id is None and body.part_number:
        row = (db.query(models.Part)
               .filter(func.upper(models.Part.part_number)
                       == body.part_number.strip().upper(),
                       models.Part.deleted_at.is_(None)).first())
        part_id = row.id if row else None
    if body.inspection_id is not None and (
            machine_id is None or part_id is None):
        # Derive scope from the inspection ONLY when the caller may
        # see it (owner inspector, or QE/QM/Admin): another
        # inspector's draft must not even scope retrieval.
        insp = db.query(models.Inspection).filter_by(
            id=body.inspection_id).first()
        if insp is not None and (
                insp.inspector_id == user.id
                or set(user_role_codes(user)) & {
                    "QUALITY_ENGINEER", "QUALITY_MANAGER",
                    "ADMINISTRATOR"}):
            machine_id = machine_id or insp.machine_id
            if part_id is None:
                rev = db.query(models.PartRevision).filter_by(
                    id=insp.part_revision_id).first()
                part_id = rev.part_id if rev else None
    # Exact-answer cache (user-scoped, corpus-fingerprinted):
    # repeated chips/questions skip retrieval + generation.
    cache_key = None
    ttl = int(getattr(settings, "ai_cache_ttl_seconds", 300))
    if getattr(settings, "ai_mock", False):
        ttl = 0  # mock/demo answers must never be served as real
    if _fast_kind == "record_lookup":
        # Identity answers are never cache-served: a cached
        # wrong-record answer must not outlive an index fix.
        ttl = 0
    if ttl > 0:
        fingerprint = _corpus_fingerprint(db)
        cache_key = ai_cache.answer_key(
            user_id=user.id, roles=user_role_codes(user),
            context="|".join(str(x or "") for x in (
                machine_id, part_id, body.machine_code,
                body.part_number, body.revision_code,
                body.checkpoint_code, body.inspection_id)),
            language=body.language, question=body.message,
            chat_model=settings.ai_chat_model,
            embed_model=settings.ai_embed_model,
            prompt_version=prompts.PROMPT_VERSION,
            fingerprint=fingerprint)
        hit = ai_cache.get_answer(cache_key, ttl_seconds=ttl)
        if hit:
            started = time.perf_counter()
            row = _log_interaction(
                db, user, "CHAT", body.message,
                hit.get("cited_doc_ids") or [], hit.get("model"),
                False, (time.perf_counter() - started) * 1000,
                hit.get("score"), ttft_ms=0, retrieval_ms=0,
                retrieved_count=len(hit.get("citations") or []),
                cache_hit=True)

            def _cached_sse():
                yield _sse_event("meta", {
                    "refused": False, "model": hit.get("model"),
                    "draft_only": True, "cached": True})
                yield _sse_event("token",
                                 {"token": hit["answer"]})
                yield _sse_event("done", {
                    "answer": hit["answer"],
                    "citations": hit.get("citations") or [],
                    "refused": False,
                    "interaction_id": str(row.id),
                    "model": hit.get("model"),
                    "draft_only": True, "cached": True})

            return StreamingResponse(
                _cached_sse(), media_type="text/event-stream",
                headers={"Cache-Control": "no-cache",
                         "X-Accel-Buffering": "no"})
    query = body.message
    hints = [c for c in (body.machine_code, body.part_number,
                         body.revision_code, body.checkpoint_code) if c]
    if hints:
        query = f"{query} {' '.join(hints)}"
    _ret_started = time.perf_counter()
    retrieved, best = _retrieve_or_503(
        db, user, query, settings,
        machine_id=machine_id, part_id=part_id)
    retrieval_ms = (time.perf_counter() - _ret_started) * 1000
    # Record lookup ("gauge UAT-G-002 status?"): verbatim evidence
    # IS the answer — extractive composition skips 15-33 s of CPU
    # generation entirely. Weak evidence falls through to the LLM
    # path / honest refusal exactly as before.
    _codes = (fastpath.record_codes(body.message)
              if _fast_kind == "record_lookup" else [])
    if _codes:
        # Exact identity gate (live P0): similarity returned
        # GRN-2026-* for a missing FPA-2026-000001. Only chunks
        # containing the requested code are evidence; none =>
        # honest refusal naming the code, never wrong records
        # (and no sources event with unrelated citations).
        exact = fastpath.filter_exact_record_matches(
            retrieved, _codes)
        if not exact:
            _lang = _answer_language(body.language, body.message)
            return _instant_response(
                db, user, body,
                fastpath.missing_record_text(_codes, _lang)
                + " " + safety.refusal_text(_lang),
                [], "instant-refusal", _fast_started,
                score=best, refused=True)
        retrieved = exact
        best = max(r.score for r in retrieved)
    if _fast_kind == "record_lookup" and retrieved \
            and best >= settings.ai_min_score:
        packed = pack_context(retrieved, max_chunks=3)
        answer = fastpath.extractive_answer(
            packed, codes=_codes,
            language=_answer_language(body.language, body.message))
        if answer:
            _cited = sorted({int(n) for n in
                             re.findall(r"\[SRC-(\d+)\]", answer)})
            return _instant_response(
                db, user, body, answer,
                _citations(packed, _cited),
                "instant-extractive", _fast_started, score=best,
                cited_doc_ids=[packed[n-1].document.id
                               for n in _cited if n <= len(packed)])
    # True streaming when the parallel stream_guard/chat_stream are
    # present and the evidence gate passes; otherwise the existing
    # verified generate-then-stream contract, unchanged.
    if retrieved and best >= settings.ai_min_score:
        stream = _stream_chat(db, user, body, retrieved, best,
                              settings, cache_key=cache_key,
                              retrieval_ms=retrieval_ms)
        if stream is not None:
            return StreamingResponse(
                stream, media_type="text/event-stream",
                headers={"Cache-Control": "no-cache",
                         "X-Accel-Buffering": "no"})
    result = _generate(db, user, "CHAT", body.message, retrieved,
                       best, settings, language=body.language)
    if cache_key and not result["refused"]:
        # Non-stream path must populate the exact-answer cache too
        # (previously only streaming did, so repeat questions on
        # the fallback path regenerated every time).
        ai_cache.put_answer(cache_key, {
            "answer": result["answer"],
            "citations": result["citations"],
            "cited_doc_ids": [c["document_id"]
                              for c in result["citations"]],
            "refused": False, "model": result["model"],
            "score": best},
            ttl_seconds=getattr(settings,
                                "ai_cache_ttl_seconds", 300))

    def _sse():
        yield _sse_event("meta", {"refused": result["refused"],
                                  "model": result["model"],
                                  "draft_only": True})
        for token in result["answer"].split(" "):
            yield _sse_event("token", {"token": token + " "})
        if result["refused"]:
            # result["answer"] is already the refusal in the
            # asker's language; never swap it for English here.
            yield _sse_event("replace_refusal",
                             {"answer": result["answer"],
                              "refused": True})
        yield _sse_event("done", {
            "answer": result["answer"],
            "citations": result["citations"],
            "refused": result["refused"],
            "interaction_id": result["interaction_id"],
            "model": result["model"], "draft_only": True})

    return StreamingResponse(_sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.post("/draft/ncr-5why", response_model=dict)
def draft_ncr_5why(body: NcrDraftIn,
                   user: models.User = Depends(
                       require_permission("ai:use")),
                   db: Session = Depends(get_db)):
    settings = _require_enabled()
    _require_roles(user, ("QUALITY_ENGINEER", "QUALITY_MANAGER"),
                   "NCR 5-Why draft")
    _rate_limit(user)
    from ..ncr_models import NcrRecord
    rec = db.query(NcrRecord).filter_by(id=body.ncr_id).first()
    if rec is None or rec.ncr_kind != "INTERNAL_NCR":
        raise ApiError(404, "NOT_FOUND", "NCR not found")
    before_version = rec.version
    retrieved, best = _retrieve_or_503(
        db, user, rec.problem_statement, settings,
        machine_id=rec.machine_id, part_id=rec.part_id,
        exclude_source_ids=[rec.id])
    result = _generate(db, user, "DRAFT_NCR_5WHY",
                       rec.problem_statement, retrieved, best, settings)
    # Exactly levels 1..5, first occurrence wins: model output like
    # W0/W9/W10, duplicates or a lone W1 must not produce a malformed
    # "five" whys list. Missing levels are honest verify-prompts.
    found = {}
    if not result["refused"]:
        for line in result["answer"].splitlines():
            line = line.strip()
            if len(line) > 3 and line[0] == "W" \
                    and line[1] in "12345" \
                    and not line[2].isdigit():
                level = int(line[1])
                text = line[2:].strip(" .:-")
                if text and level not in found:
                    found[level] = text[:1000]
    whys = [{"level": i,
             "text": found.get(
                 i, "[Verify — insufficient evidence in approved "
                    "records]")} for i in range(1, 6)]
    assert rec.version == before_version  # draft never mutates the NCR
    return {"ncr_id": str(rec.id), "ncr_number": rec.ncr_number,
            "draft_only": True, "saved": False,
            "evidence_status": ("INSUFFICIENT_EVIDENCE"
                                if result["refused"] else "GROUNDED"),
            "five_whys": whys, "citations": result["citations"],
            "interaction_id": result["interaction_id"],
            "model": result["model"]}


def _shift_stats(db, hours):
    """Deterministic SQL counts. The LLM never counts (blueprint)."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    insp = models.Inspection
    base = db.query(func.count(insp.id)).filter(
        insp.inspection_kind == "FPA",
        insp.submitted_at.isnot(None), insp.submitted_at >= since)

    def _count(*statuses):
        return base.filter(insp.status.in_(statuses)).scalar() or 0

    from ..containment_models import (OPEN_QUARANTINE_STATUSES,
                                      QuarantineRecord)
    from ..patrol_models import PatrolSchedule
    holds = (db.query(func.count(QuarantineRecord.id))
             .filter(QuarantineRecord.status.in_(
                 OPEN_QUARANTINE_STATUSES)).scalar() or 0)
    patrol_due = (db.query(func.count(PatrolSchedule.id))
                  .filter(PatrolSchedule.status.in_(
                      ("DUE", "IN_PROGRESS"))).scalar() or 0)
    from sqlalchemy import exists as _exists
    closed_from_approved = _exists().where(
        models.QualityReview.inspection_id == insp.id,
        models.QualityReview.action == "CLOSE",
        models.QualityReview.from_status == "APPROVED")
    closed_approved = base.filter(
        insp.status == "CLOSED", closed_from_approved).scalar() or 0
    return {
        "window_hours": hours,
        "inspections_submitted": base.scalar() or 0,
        # Was-approved only: CLOSED-from-REJECTED is not OK.
        "ok_approved": _count("APPROVED") + closed_approved,
        "ng_rejected": _count("REJECTED"),
        "pending_review": _count("SUBMITTED", "UNDER_REVIEW"),
        # Holds/patrol are current-state counts, NOT window counts;
        # the _now labels say so (legacy keys kept for clients).
        "open_holds": holds,
        "open_holds_now": holds,
        "patrol_due": patrol_due,
        "patrol_due_now": patrol_due,
    }


@router.post("/draft/shift-brief", response_model=dict)
def draft_shift_brief(body: ShiftBriefIn,
                      user: models.User = Depends(
                          require_permission("ai:use")),
                      db: Session = Depends(get_db)):
    settings = _require_enabled()
    # Plant-wide SQL stats are a QE/QM handover surface: Inspector,
    # Administrator and Store Receiver are denied even though every
    # role holds ai:use for role-scoped chat.
    _require_roles(user, ("QUALITY_ENGINEER", "QUALITY_MANAGER"),
                   "Shift brief draft")
    _rate_limit(user)
    stats = _shift_stats(db, body.hours)
    label = body.shift_label or "current shift"
    result = _generate(db, user, "DRAFT_SHIFT_BRIEF",
                       f"Shift handover brief for {label}",
                       [], 1.0, settings, stats=stats,
                       language=body.language)
    return {"draft_only": True, "saved": False, "stats": stats,
            "brief": result["answer"],
            "interaction_id": result["interaction_id"],
            "model": result["model"]}


# Word-start stems, not bare substrings: "threshold" is not
# containment (hold), "because" is not a root cause, "transaction"
# is not a corrective action.
_SCAR_CHECKS = (
    ("containment", r"contain\w*|quarantin\w*|segregat\w*|hold\w*"),
    ("root_cause", r"root\s+cause|why|cause\w*"),
    ("corrective_action", r"corrective\w*|action\w*|fix\w*"),
    ("preventive_action", r"prevent\w*|systemic\w*"),
    ("evidence", r"evidence|photo\w*|report\w*|attach\w*|data"),
)


@router.post("/draft/scar-triage", response_model=dict)
def draft_scar_triage(body: ScarTriageIn,
                      user: models.User = Depends(
                          require_permission("ai:use")),
                      db: Session = Depends(get_db)):
    settings = _require_enabled()
    _require_roles(user, ("QUALITY_ENGINEER", "QUALITY_MANAGER"),
                   "SCAR triage")
    _rate_limit(user)
    from ..ncr_models import NcrRecord
    rec = db.query(NcrRecord).filter_by(id=body.scar_id).first()
    if rec is None or rec.ncr_kind != "SUPPLIER_SCAR":
        raise ApiError(404, "NOT_FOUND", "SCAR not found")
    reply = rec.supplier_response_summary or ""
    missing = [name for name, pattern in _SCAR_CHECKS
               if not re.search(rf"\b(?:{pattern})\b", reply, re.I)]
    retrieved, best = _retrieve_or_503(
        db, user, f"{rec.problem_statement} {reply}", settings,
        source_types=["SCAR", "NCR", "TEMPLATE"])
    result = _generate(db, user, "DRAFT_SCAR_TRIAGE",
                       rec.problem_statement, retrieved, best, settings)
    return {"scar_id": str(rec.id), "ncr_number": rec.ncr_number,
            "draft_only": True, "saved": False,
            "summary": result["answer"], "missing_items": missing,
            "citations": result["citations"],
            "refused": result["refused"],
            "interaction_id": result["interaction_id"],
            "model": result["model"]}


@router.post("/feedback", response_model=dict)
def ai_feedback(body: FeedbackIn,
                user: models.User = Depends(
                    require_permission("ai:use")),
                db: Session = Depends(get_db)):
    _require_enabled()
    _rate_limit(user)
    row = db.query(AiInteraction).filter_by(
        id=body.interaction_id).first()
    # Own interaction only — ai:admin manages the index, it does not
    # rewrite another user's feedback signal.
    if row is None or row.user_id != user.id:
        raise ApiError(404, "NOT_FOUND", "Interaction not found")
    # Bogus context ids are a client validation error (422), not a
    # 409 FK IntegrityError from the ticket insert.
    if body.machine_id is not None and db.query(models.Machine.id) \
            .filter_by(id=body.machine_id).first() is None:
        raise ApiError(422, "VALIDATION_ERROR", "machine_id not found")
    if body.part_id is not None and db.query(models.Part.id) \
            .filter_by(id=body.part_id).first() is None:
        raise ApiError(422, "VALIDATION_ERROR", "part_id not found")
    row.feedback = body.feedback
    if body.feedback == "UP":
        # DOWN->UP flip: the complaint is withdrawn, so any open
        # triage ticket for this interaction closes with it.
        for ticket in db.query(AiFeedbackTicket).filter_by(
                interaction_id=row.id, status="OPEN").all():
            ticket.status = "RESOLVED"
            ticket.resolved_by = user.id
    ticket_id = None
    if body.feedback == "DOWN" and body.reason_code:
        # Triage ticket: reason + role + machine/part ONLY. The raw
        # prompt was never stored (hash only) and is not copied here.
        # A changed reason supersedes the old OPEN ticket instead
        # of leaving two open tickets for one interaction.
        ticket = None
        for open_ticket in db.query(AiFeedbackTicket).filter_by(
                interaction_id=row.id, status="OPEN").all():
            if open_ticket.reason_code == body.reason_code:
                ticket = open_ticket
                ticket.machine_id = body.machine_id
                ticket.part_id = body.part_id
            else:
                open_ticket.status = "RESOLVED"
                open_ticket.resolved_by = user.id
        if ticket is None:
            ticket = AiFeedbackTicket(
                interaction_id=row.id, reason_code=body.reason_code,
                role=primary_role(user), machine_id=body.machine_id,
                part_id=body.part_id, status="OPEN")
            db.add(ticket)
            db.flush()
        ticket_id = str(ticket.id)
    db.commit()
    return {"interaction_id": str(row.id), "feedback": row.feedback,
            "feedback_ticket_id": ticket_id}


def _worker_health():
    try:
        from .worker_loop import worker_health
        health = worker_health()
        return health if isinstance(health, dict) else {
            "status": str(health)}
    except Exception:
        return None


def _in_process_worker_state():
    try:
        from .outbox_worker import background_worker_running
        return "running" if background_worker_running() else "stopped"
    except Exception:
        return "stopped"


_stale_count_cache = {"at": 0.0, "fingerprint": None, "value": 0}
_stale_count_lock = threading.Lock()


def _stale_current_count_cached(db):
    """stale_current_count re-extracts every current doc; cache it
    60s keyed by the corpus fingerprint so admin-status polling
    cannot turn into a full re-extraction loop."""
    fingerprint = _corpus_fingerprint(db)
    now = time.monotonic()
    with _stale_count_lock:
        if (_stale_count_cache["fingerprint"] == fingerprint
                and now - _stale_count_cache["at"] < 60):
            return _stale_count_cache["value"]
    value = stale_current_count(db)
    with _stale_count_lock:
        _stale_count_cache.update(
            at=now, fingerprint=fingerprint, value=value)
    return value


@router.get("/admin/status", response_model=dict)
def ai_admin_status(user: models.User = Depends(
        require_permission("ai:admin")), db: Session = Depends(get_db)):
    settings = _require_enabled()
    _rate_limit(user)
    client = get_client(settings)
    total = db.query(func.count(AiInteraction.id)).scalar() or 0
    refused = (db.query(func.count(AiInteraction.id))
               .filter(AiInteraction.refused.is_(True)).scalar() or 0)
    recent = (db.query(AiInteraction.latency_ms,
                       AiInteraction.ttft_ms,
                       AiInteraction.retrieval_ms,
                       AiInteraction.cache_hit,
                       AiInteraction.feedback)
              .order_by(AiInteraction.created_at.desc())
              .limit(1000).all())
    lat = [r[0] for r in recent if r[0]]
    ttfts = [r[1] for r in recent if r[1]]
    rets = [r[2] for r in recent if r[2]]
    cache_hits = sum(1 for r in recent if r[3])
    fb_up = sum(1 for r in recent if r[4] == "UP")
    fb_down = sum(1 for r in recent if r[4] == "DOWN")
    return {
        "enabled": True,
        "ollama": "healthy" if client.health() else "unavailable",
        "mock": bool(settings.ai_mock),
        "chat_model": settings.ai_chat_model,
        "embed_model": settings.ai_embed_model,
        "indexed_documents_current": db.query(
            func.count(AiDocument.id)).filter(
                AiDocument.is_current.is_(True)).scalar() or 0,
        "indexed_documents_total": db.query(
            func.count(AiDocument.id)).scalar() or 0,
        # Current docs whose source changed under them (sha/scope/
        # owner mismatch or no longer indexable): >0 means run
        # reindex; the sweep archives/re-scopes them immediately.
        "indexed_documents_stale": _stale_current_count_cached(db),
        "chunks": db.query(func.count(AiChunk.id)).scalar() or 0,
        "outbox_pending": db.query(func.count(AiIndexOutbox.id)).filter(
            AiIndexOutbox.status == "PENDING").scalar() or 0,
        "outbox_failed": db.query(func.count(AiIndexOutbox.id)).filter(
            AiIndexOutbox.status == "FAILED").scalar() or 0,
        "interactions": total,
        # Honest No Data, matching the scorecard convention.
        "refusal_rate": (round(refused / total, 4) if total else None),
        # LLMOps SLO view (last 1000 interactions, honest None
        # when no data): latency decomposition + cache + feedback.
        "latency_p50_ms": _percentile(lat, 50),
        "latency_p95_ms": _percentile(lat, 95),
        "ttft_p50_ms": _percentile(ttfts, 50),
        "ttft_p95_ms": _percentile(ttfts, 95),
        "retrieval_p95_ms": _percentile(rets, 95),
        "cache_hit_rate": (round(cache_hits / len(recent), 4)
                           if recent else None),
        "feedback_up": fb_up, "feedback_down": fb_down,
        "cache": ai_cache.cache_stats(),
        "prompt_version": prompts.PROMPT_VERSION,
        "serving": {
            "num_ctx": int(getattr(settings, "ai_num_ctx", 4096)),
            "max_output_tokens": int(getattr(
                settings, "ai_max_output_tokens", 384)),
            "context_max_chars": int(getattr(
                settings, "ai_context_max_chars", 9000)),
            "keep_alive": str(getattr(settings, "ai_keep_alive",
                                      "30m")),
            "max_concurrent": int(getattr(
                settings, "ai_max_concurrent", 1))},
        "feedback_open": db.query(func.count(AiFeedbackTicket.id))
        .filter(AiFeedbackTicket.status == "OPEN").scalar() or 0,
        "sop_documents": db.query(func.count(SopDocument.id))
        .scalar() or 0,
        "sop_versions_approved": db.query(func.count(SopVersion.id))
        .filter(SopVersion.status == "APPROVED").scalar() or 0,
        # _worker_health() is the STANDALONE worker_loop heartbeat;
        # the in-process outbox thread is separate. Label both so
        # "worker: stopped" never misleads when indexing is running.
        "worker": _worker_health(),
        "standalone_worker": _worker_health(),
        "in_process_worker": _in_process_worker_state(),
        "draft_only": True,
    }


@router.post("/admin/warmup", response_model=dict)
def ai_admin_warmup(user: models.User = Depends(
        require_permission("ai:admin"))):
    """Preload chat+embed models (first-question cold start)."""
    settings = _require_enabled()
    _rate_limit(user)
    client = get_client(settings)
    warm = getattr(client, "warmup", None)
    return {"warmed": bool(warm()) if warm else False,
            "chat_model": settings.ai_chat_model,
            "embed_model": settings.ai_embed_model,
            "draft_only": True}


@router.post("/admin/reindex", response_model=dict)
def ai_admin_reindex(process_now: bool = False,
                     user: models.User = Depends(
                         require_permission("ai:admin")),
                     db: Session = Depends(get_db)):
    _require_enabled()
    # Reindex+process_now is the most expensive AI operation; it
    # shares the per-user AI bucket so it cannot be spammed.
    _rate_limit(user)
    queued = reindex_all(db)
    db.commit()
    result = {"queued": queued, "draft_only": True}
    if process_now:
        result["worker"] = process_outbox(db, limit=200)
    return result


# ---- AI V2: SOP Vault / Radar / Dossier / feedback queue / DLQ ----

def _sop_http(exc: sop_vault.SopError):
    return ApiError(exc.status_code, exc.code, exc.message)


@router.post("/sop-vault/upload", response_model=dict)
async def sop_vault_upload(
        file: UploadFile = File(...),
        doc_code: str = Form(...), title: str = Form(...),
        rev_code: str = Form(...),
        category: str | None = Form(default=None, max_length=128),
        machine_id: uuid.UUID | None = Form(default=None),
        part_id: uuid.UUID | None = Form(default=None),
        role_scope: str | None = Form(default=None),
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    _require_enabled()
    _require_roles(user, ("QUALITY_ENGINEER", "QUALITY_MANAGER"),
                   "SOP Vault upload")
    _rate_limit(user)
    data = await file.read(sop_vault.MAX_PDF_BYTES + 1)
    try:
        doc, version = sop_vault.upload_sop(
            db, user, data, doc_code=doc_code, title=title,
            rev_code=rev_code, category=category,
            machine_id=machine_id, part_id=part_id,
            role_scope=role_scope)
    except sop_vault.SopError as exc:
        db.rollback()
        raise _sop_http(exc) from exc
    try:
        db.commit()
    except Exception:
        # Concurrent duplicate rev/doc_code race: 409, and the
        # already-written PDF must not orphan on disk.
        db.rollback()
        sop_vault.unlink_version_file(version)
        raise ApiError(409, "CONFLICT",
                       "SOP revision already exists (concurrent "
                       "upload); retry with a new rev_code")
    return {"document_id": str(doc.id), "doc_code": doc.doc_code,
            "version_id": str(version.id),
            "rev_code": version.rev_code, "status": version.status,
            "sha256": version.sha256,
            "page_count": version.page_count,
            "parser": version.parser, "draft_only": True}


@router.post("/sop-vault/{version_id}/approve", response_model=dict)
def sop_vault_approve(
        version_id: uuid.UUID,
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    _require_enabled()
    _require_roles(user, ("QUALITY_MANAGER",), "SOP Vault approve")
    _rate_limit(user)
    try:
        doc, version = sop_vault.approve_sop(db, user, version_id)
    except sop_vault.SopError as exc:
        db.rollback()
        raise _sop_http(exc) from exc
    db.commit()  # approval + archive + outbox: one transaction
    return {"document_id": str(doc.id), "doc_code": doc.doc_code,
            "version_id": str(version.id),
            "rev_code": version.rev_code, "status": version.status,
            "approved_by": str(version.approved_by),
            "indexing": "QUEUED", "draft_only": True}


@router.post("/sop-vault/{version_id}/retire", response_model=dict)
def sop_vault_retire(version_id: uuid.UUID,
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    """QM withdraws an approved/pending SOP version (four-eyes:
    approver/uploader cannot retire own approved rev alone is
    not required for safety withdrawal; QM role is the gate)."""
    _require_enabled()
    _require_roles(user, ("QUALITY_MANAGER",), "SOP Vault retire")
    _rate_limit(user)
    try:
        doc, version = sop_vault.retire_sop(db, user, version_id)
    except sop_vault.SopError as exc:
        db.rollback(); raise _sop_http(exc) from exc
    db.commit()
    return {"document_id": str(doc.id), "version_id": str(version.id),
            "status": version.status, "draft_only": True}



class SopOcrResolveIn(BaseModel):
    # QM override: manually verified text (optional) and/or an
    # explicit accept-low-density override. Four-eyes approve
    # still applies afterwards; resolve only moves OCR_CHECK ->
    # PENDING.
    extracted_text: str | None = Field(default=None,
                                       max_length=2_000_000)
    override: bool = False


@router.post("/sop-vault/{version_id}/resolve-ocr",
             response_model=dict)
def sop_vault_resolve_ocr(
        version_id: uuid.UUID, body: SopOcrResolveIn,
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    """QM resolves an OCR_CHECK version (scanned SOP): supply the
    verified text, or explicitly override low density. Without
    either, the version stays OCR_CHECK (never auto-indexed)."""
    _require_enabled()
    _require_roles(user, ("QUALITY_MANAGER",),
                   "SOP Vault OCR resolve")
    _rate_limit(user)
    try:
        doc, version = sop_vault.resolve_ocr_sop(
            db, user, version_id,
            extracted_text=body.extracted_text,
            override=body.override)
    except sop_vault.SopError as exc:
        db.rollback()
        raise _sop_http(exc) from exc
    db.commit()
    return {"document_id": str(doc.id), "doc_code": doc.doc_code,
            "version_id": str(version.id),
            "rev_code": version.rev_code, "status": version.status,
            "parser": version.parser, "draft_only": True}


@router.get("/sop-vault", response_model=dict)
def sop_vault_list(
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    _require_enabled()
    return {"documents": sop_vault.list_sop_vault(db, user),
            "draft_only": True}


@router.get("/sop-vault/{version_id}/download",
            responses={200: {"description": "SOP PDF file",
                             "content": {"application/pdf": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def sop_vault_download(
        version_id: uuid.UUID,
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    _require_enabled()
    try:
        data, filename = sop_vault.download_sop(db, user, version_id)
    except sop_vault.SopError as exc:
        raise _sop_http(exc) from exc
    return Response(
        content=data, media_type="application/pdf",
        headers={"Content-Disposition":
                 'attachment; filename="'
                 + re.sub(r"[^A-Za-z0-9._-]", "_", filename) + '"',
                 "X-Content-Type-Options": "nosniff"})


@router.post("/similar-defects", response_model=dict)
def similar_defects(
        body: SimilarDefectsIn,
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    settings = _require_enabled()
    _require_roles(user, ("QUALITY_ENGINEER", "QUALITY_MANAGER"),
                   "Similar-defect radar")
    _rate_limit(user)
    client = get_client(settings)
    try:
        hints = radar_mod.similar_defects(
            db, user, body.query, client, machine_id=body.machine_id,
            part_id=body.part_id, window_days=body.window_days,
            limit=body.limit, min_score=settings.ai_min_score)
    except ValueError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from exc
    except AiUnavailable as exc:
        raise ApiError(503, "AI_UNAVAILABLE",
                       "Local AI service is unreachable") from exc
    _log_interaction(db, user, "RADAR", body.query, [],
                     client.chat_model, not hints, 0, None)
    return {"hints": hints, "hint_only": True, "draft_only": True}


@router.post("/dossier",
             responses={200: {
                 "description": "Machine dossier (JSON by default; "
                                "CSV/PDF when format asks for it)",
                 "content": {
                     "application/json": {
                         "schema": {"type": "object"}},
                     "text/csv": {
                         "schema": {"type": "string",
                                    "format": "binary"}},
                     "application/pdf": {
                         "schema": {"type": "string",
                                    "format": "binary"}}}}})
def machine_dossier(
        body: DossierIn,
        user: models.User = Depends(require_permission("ai:use")),
        db: Session = Depends(get_db)):
    settings = _require_enabled()
    _require_roles(user, ("QUALITY_ENGINEER", "QUALITY_MANAGER"),
                   "Machine dossier")
    _rate_limit(user)
    machine = (db.query(models.Machine).filter_by(id=body.machine_id)
               .filter(models.Machine.deleted_at.is_(None),
                       models.Machine.is_active.is_(True)).first())
    if machine is None:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    stats = dossier_mod.dossier_stats(db, machine.id,
                                      body.window_days)
    has_data = any(v for k, v in stats.items()
                   if k != "window_days")
    # Exactly one audit row per dossier request, every format:
    # the JSON path previously logged a second time below.
    row = _log_interaction(db, user, "DOSSIER",
                           f"dossier:{machine.id}",
                           [], get_client(settings).chat_model,
                           not has_data, 0, None)
    if body.format == "csv":
        # CSV is pure SQL stats: never burn an LLM call on it.
        return Response(
            content=dossier_mod.dossier_csv(machine.code, stats),
            media_type="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="dossier-'
                     f'{machine.code}.csv"'})
    summary, source = dossier_mod.executive_summary(
        machine.code, stats, client=get_client(settings))
    if body.format == "pdf":
        pdf = dossier_mod.dossier_pdf(machine.code, stats, summary)
        if pdf is None:
            raise ApiError(503, "PDF_UNAVAILABLE",
                           "ReportLab is not installed; use "
                           "format=csv or format=json")
        return Response(
            content=pdf, media_type="application/pdf",
            headers={"Content-Disposition":
                     f'attachment; filename="dossier-'
                     f'{machine.code}.pdf"'})
    return {"machine_id": str(machine.id),
            "machine_code": machine.code, "stats": stats,
            "summary": summary, "summary_source": source,
            "data_status": "OK" if has_data else "NO_DATA",
            "source_links": dossier_mod.source_links(machine.id),
            "interaction_id": str(row.id), "draft_only": True}


@router.get("/admin/feedback-queue", response_model=dict)
def admin_feedback_queue(
        status: str = "OPEN", limit: int = 50, offset: int = 0,
        user: models.User = Depends(
            require_permission("ai:admin")),
        db: Session = Depends(get_db)):
    _require_enabled()
    _require_roles(user, ("QUALITY_MANAGER", "ADMINISTRATOR"),
                   "Feedback queue")
    if status not in ("OPEN", "RESOLVED", "ALL"):
        raise ApiError(422, "VALIDATION_ERROR",
                       "status must be OPEN, RESOLVED or ALL")
    if not 1 <= limit <= 200 or offset < 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       "limit must be 1-200 and offset >= 0")
    query = db.query(AiFeedbackTicket)
    if status != "ALL":
        query = query.filter_by(status=status)
    total = query.count()
    rows = (query.order_by(AiFeedbackTicket.created_at.desc(),
                           AiFeedbackTicket.id.desc())
            .offset(offset).limit(limit).all())
    return {"tickets": [{
        "id": str(t.id), "interaction_id": str(t.interaction_id),
        "reason_code": t.reason_code, "role": t.role,
        "machine_id": str(t.machine_id) if t.machine_id else None,
        "part_id": str(t.part_id) if t.part_id else None,
        "status": t.status,
        "resolved_by": str(t.resolved_by) if t.resolved_by
        else None,
        "created_at": t.created_at.isoformat()
        if t.created_at else None} for t in rows],
        "total": total, "limit": limit, "offset": offset,
        "has_more": offset + len(rows) < total,
        "draft_only": True}


@router.post("/admin/feedback/{ticket_id}/resolve",
             response_model=dict)
def admin_feedback_resolve(
        ticket_id: uuid.UUID,
        user: models.User = Depends(
            require_permission("ai:admin")),
        db: Session = Depends(get_db)):
    _require_enabled()
    _require_roles(user, ("QUALITY_MANAGER",),
                   "Feedback resolve")
    ticket = db.query(AiFeedbackTicket).filter_by(
        id=ticket_id).first()
    if ticket is None:
        raise ApiError(404, "NOT_FOUND", "Feedback ticket not found")
    if ticket.status == "RESOLVED":
        raise ApiError(409, "CONFLICT", "Ticket already resolved")
    ticket.status = "RESOLVED"
    ticket.resolved_by = user.id
    db.commit()
    return {"id": str(ticket.id), "status": ticket.status,
            "resolved_by": str(user.id), "draft_only": True}


@router.post("/admin/dlq/retry", response_model=dict)
def admin_dlq_retry(
        body: DlqRetryIn | None = None,
        user: models.User = Depends(
            require_permission("ai:admin")),
        db: Session = Depends(get_db)):
    _require_enabled()
    _rate_limit(user)
    limit = body.limit if body else 100
    rows = (db.query(AiIndexOutbox).filter_by(status="FAILED")
            .order_by(AiIndexOutbox.created_at).limit(limit).all())
    for row in rows:
        row.status = "PENDING"
        row.attempts = 0
        row.locked_until = None
    db.commit()
    return {"requeued": len(rows), "draft_only": True}
