"""Transactional outbox: enqueue (guarded hook) + index worker.

enqueue_ai_event() is called from a handful of core routes in the
SAME transaction as the source change. It is a no-op when
AI_ENABLED=0 and swallows every error: AI indexing must never break
template publish, NCR close, gauge/golden/SCAR flows.

process_outbox() claims PENDING rows, extracts (allowlist), chunks,
embeds via loopback Ollama, and atomically swaps is_current so a
superseded revision can never be cited again.

A daemon worker thread (start_background_worker, started at API
startup and lazily on first enqueue) drains the outbox automatically
when AI_ENABLED=1: a normal template publish indexes Rev B by itself,
no admin reindex and no separate cron needed. The claim is a single
conditional UPDATE, so two workers (threads or uvicorn processes)
racing the same rows each claim a row exactly once — no duplicate
chunks, no duplicate embedding work. `python -m app.ai.outbox_worker`
still works as a manual one-shot drain.
"""
import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError

from ..config import get_settings
from .chunker import chunk_text, sha256_text
from .extractors import ENTITY_SOURCE_TYPE, EXTRACTORS
from .models import AiChunk, AiDocument, AiIndexOutbox
from .ollama_client import AiUnavailable, get_client

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


def _register_source_models():
    """Import every model module the extractors touch.

    In the API process app.main already registered them all, but the
    standalone worker (`python -m app.ai.outbox_worker`) starts with
    only core + AI models: the first NCR/SCAR row lazily imports
    ncr_models, whose QuarantineRecord relationship then fails
    mapper configuration (KeyError/InvalidRequestError) and kills
    the drain. Importing the set up front makes standalone and
    in-process behaviour identical."""
    from .. import (containment_models, gauge_models,  # noqa: F401
                    golden_sample_models, ncr_models, sqm_models)


def enqueue_ai_event(db, event_type, entity_type, entity_id,
                     payload=None) -> bool:
    """Guarded hook. Returns True if queued. Never raises, never
    commits (the caller's transaction owns durability)."""
    try:
        if not get_settings().ai_enabled:
            return False
        if entity_type not in EXTRACTORS:
            return False
        # Dedupe: a PENDING row for the same entity already covers
        # this event — the extractor reads the latest state when the
        # worker runs, so a second row would only double-index.
        # (PROCESSING is not deduped: that worker may already have
        # extracted the old state, so a fresh row must follow it.)
        pending = (db.query(AiIndexOutbox.id)
                   .filter_by(entity_type=entity_type,
                              entity_id=str(entity_id),
                              status="PENDING").first())
        if pending is not None:
            start_background_worker()
            return True
        # SAVEPOINT: a failure here rolls back only the outbox row,
        # never the caller's core transaction.
        with db.begin_nested():
            db.add(AiIndexOutbox(
                event_type=event_type, entity_type=entity_type,
                entity_id=str(entity_id), status="PENDING",
                payload=payload or {}))
            db.flush()
        start_background_worker()
        return True
    except Exception:  # AI must never break core FPA
        logger.exception("AI outbox enqueue failed (ignored)")
        return False


def _template_has_published(db, template_id) -> bool:
    from .. import models
    import uuid as _uuid
    try:
        tid = _uuid.UUID(str(template_id))
    except (ValueError, TypeError):
        return False
    return (db.query(models.InspectionTemplateVersion.id)
            .filter_by(template_id=tid, status="PUBLISHED")
            .first() is not None)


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
    # Embed in bounded batches: one giant document must not become
    # one giant Ollama payload (timeout/memory) that retries forever.
    vectors = []
    for start in range(0, len(pieces), 32):
        vectors.extend(client.embed(
            [p["text"] for p in pieces[start:start + 32]]))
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


def process_outbox(db, client=None, limit=20,
                   min_age_seconds=0) -> dict:
    """Process up to `limit` due outbox rows. Commits per row so one
    bad entity cannot roll back the batch. Returns counters.

    Claim is one conditional UPDATE (status/lock re-checked in the
    WHERE clause): when two workers race, exactly one wins each row
    and the loser skips it — never duplicate chunks or errors.
    min_age_seconds lets the background worker leave fresh rows to an
    explicit admin/manual drain instead of racing it."""
    settings = get_settings()
    if not settings.ai_enabled:
        return {"processed": 0, "done": 0, "failed": 0,
                "skipped_disabled": True}
    _register_source_models()
    client = client or get_client(settings)
    now = datetime.now(timezone.utc)
    query = (db.query(AiIndexOutbox.id)
             .filter(AiIndexOutbox.status.in_(("PENDING", "PROCESSING")))
             .filter((AiIndexOutbox.locked_until.is_(None))
                     | (AiIndexOutbox.locked_until <= now)))
    if min_age_seconds:
        query = query.filter(
            AiIndexOutbox.created_at
            <= now - timedelta(seconds=min_age_seconds))
    candidate_ids = [r[0] for r in query
                     .order_by(AiIndexOutbox.created_at)
                     .limit(limit).all()]
    done = failed = claimed = 0
    for row_id in candidate_ids:
        claim = db.execute(
            update(AiIndexOutbox)
            .where(AiIndexOutbox.id == row_id,
                   AiIndexOutbox.status.in_(("PENDING", "PROCESSING")),
                   (AiIndexOutbox.locked_until.is_(None))
                   | (AiIndexOutbox.locked_until <= now))
            .values(status="PROCESSING",
                    locked_until=now + timedelta(minutes=5),
                    attempts=AiIndexOutbox.attempts + 1))
        db.commit()
        if claim.rowcount != 1:
            continue  # another worker won this row
        claimed += 1
        row = (db.query(AiIndexOutbox).filter_by(id=row_id)
               .populate_existing().first())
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
                if row.entity_type == "template_version" and \
                        _template_has_published(db, source_id):
                    # Stale event for a superseded version (e.g. its
                    # publish event retried after Rev B indexed):
                    # archiving by template id would kill the CURRENT
                    # published revision. The newer version's own
                    # event owns is_current; this row is a no-op.
                    pass
                else:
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
            row = (db.query(AiIndexOutbox).filter_by(id=row_id)
                   .populate_existing().first())
            row.last_error = str(exc)[:1000]
            # Retryable: Ollama down, or a concurrent worker indexed
            # the same document first (unique chunk/doc constraint or
            # SQLite writer lock). Indexing is idempotent, so a later
            # retry lands cleanly instead of a spurious FAILED.
            retryable = isinstance(
                exc, (AiUnavailable, IntegrityError, OperationalError))
            if row.attempts >= MAX_ATTEMPTS or not retryable:
                row.status = "FAILED"
                row.locked_until = None
                failed += 1
            else:
                row.status = "PENDING"
                row.locked_until = now + timedelta(
                    seconds=10 if not isinstance(exc, AiUnavailable)
                    else 60 * min(30, 2 ** row.attempts))
            db.commit()
    return {"processed": claimed, "done": done, "failed": failed}


_SOURCE_ENTITY_TYPE = {v: k for k, v in ENTITY_SOURCE_TYPE.items()}


def _archive_stale_current(db) -> int:
    """Archive current docs whose source is no longer indexable.

    Reconciles changes made while AI_ENABLED=0 (hooks are no-ops
    then): e.g. a template retired while AI was off has no outbox
    event, and reindex only enqueues PUBLISHED versions — without
    this sweep its old revision would stay is_current and citable
    forever. Runs inside the caller's transaction."""
    archived = 0
    current_ids = [row[0] for row in db.query(AiDocument.id)
                   .filter_by(is_current=True).all()]
    for doc_id in current_ids:
        doc = db.query(AiDocument).filter_by(id=doc_id).first()
        if doc is None or not doc.is_current:
            continue
        if doc.source_type == "TEMPLATE":
            # source_id is the template id; indexable only while a
            # PUBLISHED version exists for it.
            indexable = _template_has_published(db, doc.source_id)
        else:
            extractor = EXTRACTORS.get(
                _SOURCE_ENTITY_TYPE.get(doc.source_type, ""))
            try:
                indexable = (extractor is not None
                             and extractor(db, doc.source_id)
                             is not None)
            except Exception:
                # One corrupt source row must not 500 the whole admin
                # reindex. Fail closed: archive the doc (a reindex
                # re-adds it once the source is readable again)
                # rather than leaving a possibly-stale doc citable.
                logger.exception(
                    "AI archive sweep extractor failed for %s %s; "
                    "archiving fail-closed",
                    doc.source_type, doc.source_id)
                db.rollback()
                doc = db.query(AiDocument).filter_by(id=doc_id).first()
                if doc is None or not doc.is_current:
                    continue
                indexable = False
        if not indexable:
            doc.is_current = False
            # Flush per doc so a later extractor rollback cannot
            # resurrect an already-archived stale document.
            db.flush()
            archived += 1
    return archived


def reindex_all(db) -> int:
    """Enqueue a rebuild for every indexable entity (admin action),
    and archive current docs whose source stopped being indexable
    while AI was disabled (retired template, inactive gauge, ...)."""
    from .. import models
    from ..gauge_models import Gauge
    from ..golden_sample_models import GoldenSample
    from ..ncr_models import NcrRecord
    from ..sqm_models import GrnReceipt
    _register_source_models()
    _archive_stale_current(db)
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
    # SOP Vault (V2): only documents with an APPROVED version; the
    # extractor re-checks status/role_scope and archives the rest.
    from .models import SopDocument, SopVersion
    approved_doc_ids = {row[0] for row in db.query(
        SopVersion.sop_document_id).filter_by(
            status="APPROVED").all()}
    for doc in db.query(SopDocument).filter_by(is_active=True).all():
        if doc.id in approved_doc_ids:
            queued += enqueue_ai_event(
                db, "REINDEX", "sop_document", doc.id,
                {"source_id": str(doc.id)})
    return queued


# ---- background worker (auto-index on publish, no cron) -------------
_worker_lock = threading.Lock()
_worker_thread = None
_worker_stop = threading.Event()


def start_background_worker() -> bool:
    """Start the daemon outbox drain thread (once per process).

    Called at API startup and lazily on first enqueue, so enabling
    AI is enough: normal publish/retire/NCR-close events index
    themselves within ~poll+grace seconds. No-op while AI_ENABLED=0.
    Multiple uvicorn workers each run one thread; the atomic claim
    in process_outbox makes that safe. The loop re-checks ai_enabled
    every tick, so flipping the kill-switch stops indexing."""
    global _worker_thread
    if not get_settings().ai_enabled:
        return False
    with _worker_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return False
        _worker_stop.clear()

        def _loop():
            from ..database import SessionLocal
            failures = 0
            while not _worker_stop.is_set():
                settings = get_settings()
                poll = min(60.0, max(
                    0.2, float(getattr(
                        settings, "ai_outbox_poll_seconds", 5) or 5)))
                if _worker_stop.wait(poll):
                    break
                if not settings.ai_enabled:
                    continue
                try:
                    session = SessionLocal()
                    try:
                        process_outbox(
                            session, limit=50,
                            min_age_seconds=float(getattr(
                                settings, "ai_outbox_grace_seconds",
                                3) or 0))
                    finally:
                        session.close()
                    failures = 0
                except Exception:
                    failures += 1
                    logger.exception(
                        "AI outbox worker tick failed "
                        "(consecutive=%d)", failures)
                    _worker_stop.wait(min(60.0, poll * (2 ** min(
                        failures, 4))))

        _worker_thread = threading.Thread(
            target=_loop, daemon=True, name="ai-outbox-worker")
        _worker_thread.start()
    return True


def stop_background_worker() -> None:
    """Stop the daemon thread (tests / clean shutdown)."""
    _worker_stop.set()


if __name__ == "__main__":  # pragma: no cover - operator entrypoint
    from ..database import SessionLocal
    session = SessionLocal()
    try:
        print(process_outbox(session))
    finally:
        session.close()
