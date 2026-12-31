"""Transactional outbox: enqueue (guarded hook) + index worker.

enqueue_ai_event() is called from a handful of core routes in the
SAME transaction as the source change. It is a no-op when
AI_ENABLED=0 and swallows every error: AI indexing must never break
template publish, NCR close, gauge/golden/SCAR flows.

process_outbox() claims PENDING rows, extracts (allowlist), chunks,
embeds via loopback Ollama, and atomically swaps is_current so a
superseded revision can never be cited again. Run it from cron /
a worker loop:  python -m app.ai.outbox_worker
"""
import logging
from datetime import datetime, timedelta, timezone

from ..config import get_settings
from .chunker import chunk_text, sha256_text
from .extractors import ENTITY_SOURCE_TYPE, EXTRACTORS
from .models import AiChunk, AiDocument, AiIndexOutbox
from .ollama_client import AiUnavailable, get_client

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


def enqueue_ai_event(db, event_type, entity_type, entity_id,
                     payload=None) -> bool:
    """Guarded hook. Returns True if queued. Never raises, never
    commits (the caller's transaction owns durability)."""
    try:
        if not get_settings().ai_enabled:
            return False
        if entity_type not in EXTRACTORS:
            return False
        # SAVEPOINT: a failure here rolls back only the outbox row,
        # never the caller's core transaction.
        with db.begin_nested():
            db.add(AiIndexOutbox(
                event_type=event_type, entity_type=entity_type,
                entity_id=str(entity_id), status="PENDING",
                payload=payload or {}))
            db.flush()
        return True
    except Exception:  # AI must never break core FPA
        logger.exception("AI outbox enqueue failed (ignored)")
        return False


def _archive(db, source_type, source_id):
    db.query(AiDocument).filter_by(
        source_type=source_type, source_id=str(source_id),
        is_current=True).update({"is_current": False})


def _index_extracted(db, extracted, client):
    digest = sha256_text(extracted.text)
    doc = (db.query(AiDocument)
           .filter_by(source_type=extracted.source_type,
                      source_id=extracted.source_id, sha256=digest)
           .first())
    if doc is None:
        doc = AiDocument(
            source_type=extracted.source_type,
            source_id=extracted.source_id, title=extracted.title,
            rev_code=extracted.rev_code, sha256=digest,
            role_scope=extracted.role_scope,
            owner_id=extracted.owner_id,
            machine_id=extracted.machine_id, part_id=extracted.part_id,
            internal_route=extracted.internal_route, is_current=False)
        db.add(doc)
        db.flush()
    else:
        doc.title = extracted.title
        doc.rev_code = extracted.rev_code
        doc.role_scope = extracted.role_scope
        doc.owner_id = extracted.owner_id
        doc.machine_id = extracted.machine_id
        doc.part_id = extracted.part_id
        doc.internal_route = extracted.internal_route
    pieces = chunk_text(extracted.text)
    vectors = client.embed([p["text"] for p in pieces]) if pieces else []
    db.query(AiChunk).filter_by(document_id=doc.id).delete()
    for idx, (piece, vector) in enumerate(zip(pieces, vectors)):
        db.add(AiChunk(
            document_id=doc.id, chunk_idx=idx, text=piece["text"],
            section_ref=piece["section_ref"],
            token_count=piece["token_count"],
            embed_model=client.embed_model, embedding=vector))
    # Atomic revision swap: old rev off, this rev on, same TX.
    db.query(AiDocument).filter(
        AiDocument.source_type == extracted.source_type,
        AiDocument.source_id == extracted.source_id,
        AiDocument.id != doc.id).update({"is_current": False})
    doc.is_current = True
    db.flush()
    return doc


def process_outbox(db, client=None, limit=20) -> dict:
    """Process up to `limit` due outbox rows. Commits per row so one
    bad entity cannot roll back the batch. Returns counters."""
    settings = get_settings()
    if not settings.ai_enabled:
        return {"processed": 0, "done": 0, "failed": 0,
                "skipped_disabled": True}
    client = client or get_client(settings)
    now = datetime.now(timezone.utc)
    rows = (db.query(AiIndexOutbox)
            .filter(AiIndexOutbox.status.in_(("PENDING", "PROCESSING")))
            .filter((AiIndexOutbox.locked_until.is_(None))
                    | (AiIndexOutbox.locked_until <= now))
            .order_by(AiIndexOutbox.created_at)
            .limit(limit).all())
    done = failed = 0
    for row in rows:
        row.status = "PROCESSING"
        row.locked_until = now + timedelta(minutes=5)
        row.attempts += 1
        db.commit()
        try:
            extractor = EXTRACTORS.get(row.entity_type)
            if extractor is None:
                raise ValueError(
                    f"entity_type not allowlisted: {row.entity_type}")
            extracted = extractor(db, row.entity_id)
            if extracted is None:
                # Not indexable any more (retired/draft/superseded):
                # archive whatever revision was current. Template
                # events carry the version id; resolve its template.
                source_type = ENTITY_SOURCE_TYPE[row.entity_type]
                source_id = (row.payload or {}).get(
                    "source_id", row.entity_id)
                _archive(db, source_type, source_id)
            else:
                _index_extracted(db, extracted, client)
            row.status = "DONE"
            row.locked_until = None
            row.last_error = None
            db.commit()
            done += 1
        except Exception as exc:
            db.rollback()
            row = db.query(AiIndexOutbox).filter_by(id=row.id).first()
            row.last_error = str(exc)[:1000]
            if row.attempts >= MAX_ATTEMPTS or not isinstance(
                    exc, AiUnavailable):
                row.status = "FAILED"
                row.locked_until = None
                failed += 1
            else:  # Ollama down: retry with backoff, core unaffected
                row.status = "PENDING"
                row.locked_until = now + timedelta(
                    minutes=min(30, 2 ** row.attempts))
            db.commit()
    return {"processed": len(rows), "done": done, "failed": failed}


def reindex_all(db) -> int:
    """Enqueue a rebuild for every indexable entity (admin action)."""
    from .. import models
    from ..gauge_models import Gauge
    from ..golden_sample_models import GoldenSample
    from ..ncr_models import NcrRecord
    from ..sqm_models import GrnReceipt
    queued = 0
    for tv in db.query(models.InspectionTemplateVersion).filter_by(
            status="PUBLISHED").all():
        queued += enqueue_ai_event(
            db, "REINDEX", "template_version", tv.id,
            {"source_id": str(tv.template_id)})
    for rec in db.query(NcrRecord).filter_by(status="CLOSED").all():
        kind = "scar" if rec.ncr_kind == "SUPPLIER_SCAR" else "ncr"
        queued += enqueue_ai_event(db, "REINDEX", kind, rec.id)
    for rec in db.query(NcrRecord).filter(
            NcrRecord.ncr_kind == "SUPPLIER_SCAR",
            NcrRecord.supplier_response_summary.isnot(None)).all():
        if rec.status != "CLOSED":
            queued += enqueue_ai_event(db, "REINDEX", "scar", rec.id)
    for gauge in db.query(Gauge).filter_by(is_active=True).all():
        queued += enqueue_ai_event(db, "REINDEX", "gauge", gauge.id)
    for sample in db.query(GoldenSample).filter_by(
            status="APPROVED").all():
        queued += enqueue_ai_event(
            db, "REINDEX", "golden_sample", sample.id)
    # GRN is the store receiver's only corpus (role_scope on the
    # indexed document keeps it from quality-only leak paths and
    # vice versa); without this a rebuild silently drops it.
    for grn in db.query(GrnReceipt).all():
        queued += enqueue_ai_event(db, "REINDEX", "grn", grn.id)
    # Submitted inspections only, mirroring extract_inspection:
    # DRAFT/PENDING are never indexable. The extractor stamps
    # owner_id=inspector_id, so the SQL prefilter keeps inspectors
    # to their own rows and store receivers out entirely.
    for insp in db.query(models.Inspection).filter(
            models.Inspection.status.notin_(
                ("DRAFT", "PENDING"))).all():
        queued += enqueue_ai_event(
            db, "REINDEX", "inspection", insp.id)
    return queued


if __name__ == "__main__":  # pragma: no cover - operator entrypoint
    from ..database import SessionLocal
    session = SessionLocal()
    try:
        print(process_outbox(session))
    finally:
        session.close()
