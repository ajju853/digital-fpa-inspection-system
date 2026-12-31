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
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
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


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    machine_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None
    language: str | None = Field(default=None, max_length=8)


class NcrDraftIn(BaseModel):
    ncr_id: uuid.UUID


class ShiftBriefIn(BaseModel):
    hours: int = Field(default=12, ge=1, le=72)
    shift_label: str | None = Field(default=None, max_length=64)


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
              settings, stats=None):
    """Score gate -> LLM -> citation verification. Returns dict."""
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
            mode, question, retrieved, stats=stats))
    except AiUnavailable as exc:
        raise ApiError(503, "AI_UNAVAILABLE",
                       "Local AI service is unreachable; core FPA "
                       "screens stay fully operational") from exc
    if mode == "DRAFT_SHIFT_BRIEF":
        # Numbers come from SQL only: strip any prose integer SQL
        # did not supply rather than presenting invented counts.
        raw = safety.replace_numbers_outside_stats(raw, stats or {})
        text, cited, refused = raw, list(range(1, len(retrieved) + 1)), False
        # Shift brief cites stats, not documents; keep citations
        # only if the model actually emitted valid tags.
        _, tagged = safety.strip_invalid_citations(raw, len(retrieved))
        cited = tagged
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
        return retrieve(db, user, query, client, **kw)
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
    retrieved, best = _retrieve_or_503(
        db, user, body.message, settings,
        machine_id=body.machine_id, part_id=body.part_id)
    result = _generate(db, user, "CHAT", body.message, retrieved,
                       best, settings)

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
    whys = []
    if not result["refused"]:
        for line in result["answer"].splitlines():
            line = line.strip()
            if len(line) > 3 and line[0] == "W" and line[1].isdigit():
                whys.append({"level": int(line[1]),
                             "text": line[2:].strip()})
    if not whys:  # honest verify-prompts, never invented root cause
        whys = [{"level": i, "text": "[Verify — insufficient "
                 "evidence in approved records]"} for i in range(1, 6)]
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
                       [], 1.0, settings, stats=stats)
    return {"draft_only": True, "saved": False, "stats": stats,
            "brief": result["answer"],
            "interaction_id": result["interaction_id"],
            "model": result["model"]}


_SCAR_CHECKS = (
    ("containment", ("contain", "quarantine", "segregat", "hold")),
    ("root_cause", ("root cause", "why", "cause")),
    ("corrective_action", ("corrective", "action", "fix")),
    ("preventive_action", ("preventive", "prevent", "systemic")),
    ("evidence", ("evidence", "photo", "report", "attach", "data")),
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
    lowered = reply.lower()
    missing = [name for name, keywords in _SCAR_CHECKS
               if not any(k in lowered for k in keywords)]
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
    row = db.query(AiInteraction).filter_by(
        id=body.interaction_id).first()
    if row is None or (row.user_id != user.id and "ai:admin" not in
                       _perms(user)):
        raise ApiError(404, "NOT_FOUND", "Interaction not found")
    row.feedback = body.feedback
    db.commit()
    return {"interaction_id": str(row.id), "feedback": row.feedback}


def _perms(user):
    from ..deps import user_permissions
    return user_permissions(user)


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
    queued = reindex_all(db)
    db.commit()
    result = {"queued": queued, "draft_only": True}
    if process_now:
        result["worker"] = process_outbox(db, limit=200)
    return result
