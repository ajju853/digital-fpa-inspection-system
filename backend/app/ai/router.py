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
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..config import get_settings, ollama_url_is_loopback
from ..database import get_db
from ..deps import ApiError, get_current_user, require_permission
from ..rate_limit import limiter
from . import prompts, safety
from .models import (AiChunk, AiDocument, AiIndexOutbox, AiInteraction)
from .ollama_client import AiUnavailable, get_client
from .outbox_worker import process_outbox, reindex_all
from .retriever import primary_role, retrieve, user_role_codes

router = APIRouter(prefix="/ai", tags=["ai-copilot"])


_CODE = r"^[A-Za-z0-9][A-Za-z0-9._\-/ ]{0,63}$"


class ChatIn(BaseModel):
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
                     refused, latency_ms, score=None):
    if score is not None and not math.isfinite(score):
        score = None  # NaN/inf must never reach the audit row/JSON
    row = AiInteraction(
        user_id=user.id, role=primary_role(user), mode=mode,
        query_hash=hashlib.sha256((query or "").encode()).hexdigest(),
        query_len=len(query or ""),
        cited_doc_ids=[str(d) for d in cited_doc_ids],
        model=model, refused=refused, latency_ms=int(latency_ms),
        score=score)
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


def _generate(db, user, mode, question, retrieved, best_score,
              settings, stats=None, language=None):
    """Score gate -> LLM -> citation verification. Returns dict."""
    # Draft source text (NCR problem statement, SCAR reply) is not
    # length-capped by a request schema like chat is; bound what
    # enters the prompt so one huge record cannot blow the context.
    question = (question or "")[:4000]
    started = time.perf_counter()
    client = get_client(settings)
    if mode != "DRAFT_SHIFT_BRIEF" and (
            not retrieved or best_score < settings.ai_min_score):
        latency = (time.perf_counter() - started) * 1000
        row = _log_interaction(db, user, mode, question, [],
                               client.chat_model, True, latency,
                               best_score)
        return {"answer": safety.REFUSAL_TEXT, "citations": [],
                "refused": True, "interaction_id": str(row.id),
                "model": client.chat_model, "draft_only": True}
    try:
        raw = client.chat(prompts.build_messages(
            mode, question, retrieved, stats=stats, language=language))
    except AiUnavailable as exc:
        raise ApiError(503, "AI_UNAVAILABLE",
                       "Local AI service is unreachable; core FPA "
                       "screens stay fully operational") from exc
    if mode == "DRAFT_SHIFT_BRIEF":
        # Same output safety as every other mode: fake citations,
        # external URLs, raw HTML and PII are stripped from the text
        # actually returned (previously only the citation list was
        # filtered and the raw prose went out untouched). Then
        # numbers: SQL only, invented counts become [verify].
        text, cited = safety.strip_invalid_citations(
            raw, len(retrieved))
        text = safety.replace_numbers_outside_stats(text, stats or {})
        refused = False
    else:
        text, cited, refused = safety.verify_answer(raw, len(retrieved))
    latency = (time.perf_counter() - started) * 1000
    cited_docs = [retrieved[n - 1].document.id for n in cited]
    row = _log_interaction(db, user, mode, question, cited_docs,
                           client.chat_model, refused, latency,
                           best_score)
    return {"answer": text, "citations": _citations(retrieved, cited),
            "refused": refused, "interaction_id": str(row.id),
            "model": client.chat_model, "draft_only": True}


def _retrieve_or_503(db, user, query, settings, **kw):
    client = get_client(settings)
    try:
        return retrieve(db, user, (query or "")[:4000], client, **kw)
    except AiUnavailable as exc:
        raise ApiError(503, "AI_UNAVAILABLE",
                       "Local AI service is unreachable; core FPA "
                       "screens stay fully operational") from exc


@router.get("/health", response_model=dict)
def ai_health(user: models.User = Depends(get_current_user)):
    settings = get_settings()
    if not settings.ai_enabled:
        return {"enabled": False, "ollama": "disabled",
                "chat_model": settings.ai_chat_model,
                "embed_model": settings.ai_embed_model,
                "draft_only": True}
    client = get_client(settings)
    return {"enabled": True,
            "ollama": "healthy" if client.health() else "unavailable",
            "mock": bool(settings.ai_mock),
            "chat_model": settings.ai_chat_model,
            "embed_model": settings.ai_embed_model,
            "min_score": settings.ai_min_score,
            "draft_only": True}


@router.post("/chat", response_model=dict)
def ai_chat(body: ChatIn, request: Request,
            user: models.User = Depends(require_permission("ai:use")),
            db: Session = Depends(get_db)):
    settings = _require_enabled()
    _rate_limit(user)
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
    query = body.message
    hints = [c for c in (body.machine_code, body.part_number,
                         body.revision_code, body.checkpoint_code) if c]
    if hints:
        query = f"{query} {' '.join(hints)}"
    retrieved, best = _retrieve_or_503(
        db, user, query, settings,
        machine_id=machine_id, part_id=part_id)
    result = _generate(db, user, "CHAT", body.message, retrieved,
                       best, settings, language=body.language)

    def _sse():
        yield ("event: meta\ndata: " + json.dumps({
            "refused": result["refused"], "model": result["model"],
            "draft_only": True}) + "\n\n")
        for token in result["answer"].split(" "):
            yield ("event: token\ndata: "
                   + json.dumps({"token": token + " "}) + "\n\n")
        yield ("event: done\ndata: " + json.dumps({
            "answer": result["answer"],
            "citations": result["citations"],
            "refused": result["refused"],
            "interaction_id": result["interaction_id"],
            "model": result["model"], "draft_only": True}) + "\n\n")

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
    return {
        "window_hours": hours,
        "inspections_submitted": base.scalar() or 0,
        "ok_approved": _count("APPROVED", "CLOSED"),
        "ng_rejected": _count("REJECTED"),
        "pending_review": _count("SUBMITTED", "UNDER_REVIEW"),
        "open_holds": holds,
        "patrol_due": patrol_due,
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
    row.feedback = body.feedback
    db.commit()
    return {"interaction_id": str(row.id), "feedback": row.feedback}


@router.get("/admin/status", response_model=dict)
def ai_admin_status(user: models.User = Depends(
        require_permission("ai:admin")), db: Session = Depends(get_db)):
    settings = _require_enabled()
    client = get_client(settings)
    total = db.query(func.count(AiInteraction.id)).scalar() or 0
    refused = (db.query(func.count(AiInteraction.id))
               .filter(AiInteraction.refused.is_(True)).scalar() or 0)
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
        "chunks": db.query(func.count(AiChunk.id)).scalar() or 0,
        "outbox_pending": db.query(func.count(AiIndexOutbox.id)).filter(
            AiIndexOutbox.status == "PENDING").scalar() or 0,
        "outbox_failed": db.query(func.count(AiIndexOutbox.id)).filter(
            AiIndexOutbox.status == "FAILED").scalar() or 0,
        "interactions": total,
        # Honest No Data, matching the scorecard convention.
        "refusal_rate": (round(refused / total, 4) if total else None),
        "draft_only": True,
    }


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
