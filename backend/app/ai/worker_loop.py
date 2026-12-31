"""Standalone AI index worker daemon (Advanced AI V2).

    python -m app.ai.worker_loop          # daemon (compose profile ai)
    python -m app.ai.worker_loop --once   # single drain, then exit

Polls ai_index_outbox every AI_WORKER_POLL_SECONDS (default 5) and
drains it through the existing outbox_worker.process_outbox — the
claim/lease/backoff/dead-letter semantics live there and are reused,
not duplicated:

  * claim = one conditional UPDATE, so this daemon, the in-process
    background thread and a manual drain can race safely; each row
    is claimed exactly once.
  * lease: locked_until = now + 5 minutes; a crashed worker's
    PROCESSING rows become claimable again when the lease expires.
  * retry: exponential backoff on locked_until (Ollama down:
    60s * 2**attempts capped at 30m; transient DB contention: 10s).
  * dead-letter: attempts >= MAX_ATTEMPTS (5), or a non-retryable
    error, parks the row FAILED with last_error for admin review.

All ORM models are pre-registered before the first tick (standalone
process starts with almost nothing imported; a lazy mapper import
mid-drain is what _register_source_models exists to prevent).

AI_ENABLED=0: logs and exits 0 immediately without touching the DB
or core FPA. Flipping the kill-switch off mid-run also exits
cleanly at the next tick. SIGTERM/SIGINT finish the current tick
(process_outbox commits per row) and then stop.

Heartbeat: every tick atomically writes worker_heartbeat.json into
AI_INDEX_DIR; worker_health() reports healthy/stale/stopped from
its age so the API/admin UI can show worker liveness without the
worker ever blocking core routes.
"""
import argparse
import json
import logging
import os
import signal
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import get_settings
from .outbox_worker import MAX_ATTEMPTS, _register_source_models, \
    process_outbox
from .safety import redact

logger = logging.getLogger(__name__)

__all__ = [
    "main", "run_forever", "run_once", "worker_health",
    "write_heartbeat", "heartbeat_path", "register_all_models",
    "backoff_seconds", "lease_until", "should_dead_letter",
    "safe_error_summary", "LEASE_MINUTES", "MAX_ATTEMPTS",
]

LEASE_MINUTES = 5
HEARTBEAT_FILENAME = "worker_heartbeat.json"
_last_heartbeat_ts = None


# -- pure lease/backoff/DLQ helpers (mirror process_outbox) ---------
def lease_until(now=None):
    """Claim lease expiry: now + 5m (crash reclaim after that)."""
    return (now or datetime.now(timezone.utc)) + timedelta(
        minutes=LEASE_MINUTES)


def backoff_seconds(attempts, ollama_unavailable=True) -> float:
    """Retry delay process_outbox applies via locked_until."""
    if not ollama_unavailable:
        return 10.0
    return float(60 * min(30, 2 ** max(0, int(attempts))))


def should_dead_letter(attempts, retryable=True) -> bool:
    return (not retryable) or int(attempts) >= MAX_ATTEMPTS


def safe_error_summary(exc, limit=500) -> str:
    """One-line, PII-redacted error summary for logs/dead-letter UI.
    Never echoes credentials, emails or phone-like strings."""
    text = " ".join(str(exc or "").split())
    return redact(text)[:limit]


def register_all_models() -> None:
    """Pre-register every ORM model the extractors can touch."""
    _register_source_models()
    # Remaining model modules (bulk import, changeover, patrol, ...)
    # so SQLAlchemy mapper configuration is complete up front even
    # if an extractor grows to touch them later.
    from .. import (bulk_import_models, changeover_models,  # noqa: F401
                    fpa_trigger_models, i18n_models, models,
                    patrol_models)


# -- heartbeat --------------------------------------------------------
def heartbeat_path(settings=None) -> Path:
    settings = settings or get_settings()
    index_dir = getattr(settings, "ai_index_dir", "./ai_index") \
        or "./ai_index"
    return Path(index_dir) / HEARTBEAT_FILENAME


def write_heartbeat(status="running", result=None, settings=None,
                    path=None) -> bool:
    """Atomically write the heartbeat file. Never raises: a
    read-only AI_INDEX_DIR must not kill the worker or core."""
    global _last_heartbeat_ts
    now = time.time()
    _last_heartbeat_ts = now
    payload = {
        "ts": now,
        "iso": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "pid": os.getpid(),
        "status": status,
        "last_result": result or {},
    }
    try:
        target = Path(path) if path else heartbeat_path(settings)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(target)          # atomic on POSIX + Windows
        return True
    except Exception:
        logger.warning("AI worker heartbeat write failed",
                       exc_info=True)
        return False


def worker_health(settings=None, now=None, path=None) -> dict:
    """{status: healthy|stale|stopped, age_seconds, heartbeat_at,
    pid, last_result} from the heartbeat file age.

    healthy: heartbeat younger than max(3*poll, 30)s.
    stale:   file exists, worker claimed running, heartbeat older.
    stopped: no heartbeat file, unreadable, or clean-stop marker.
    """
    settings = settings or get_settings()
    poll = float(getattr(settings, "ai_worker_poll_seconds", 5) or 5)
    stale_after = max(3.0 * poll, 30.0)
    target = Path(path) if path else heartbeat_path(settings)
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        ts = float(payload["ts"])
    except Exception:
        return {"status": "stopped", "age_seconds": None,
                "heartbeat_at": None, "pid": None, "last_result": {}}
    age = max(0.0, (now if now is not None else time.time()) - ts)
    if payload.get("status") == "stopped":
        status = "stopped"
    elif age <= stale_after:
        status = "healthy"
    else:
        status = "stale"
    return {"status": status, "age_seconds": age,
            "heartbeat_at": payload.get("iso"),
            "pid": payload.get("pid"),
            "last_result": payload.get("last_result") or {}}


# -- drain loop -------------------------------------------------------
def _default_session_factory():
    from ..database import SessionLocal
    return SessionLocal


def run_once(session_factory=None, client=None, limit=50,
             settings=None) -> dict:
    """One drain tick. AI disabled -> no DB session is even opened."""
    settings = settings or get_settings()
    if not settings.ai_enabled:
        return {"processed": 0, "done": 0, "failed": 0,
                "skipped_disabled": True}
    register_all_models()
    factory = session_factory or _default_session_factory()
    session = factory()
    try:
        result = process_outbox(session, client=client, limit=limit)
    finally:
        session.close()
    write_heartbeat("running", result, settings=settings)
    return result


def run_forever(poll_seconds=None, stop_event=None,
                session_factory=None, client=None, settings=None,
                max_ticks=None) -> int:
    """Daemon loop. Returns 0 on clean stop / AI disabled."""
    stop_event = stop_event or threading.Event()
    failures = 0
    ticks = 0
    while not stop_event.is_set():
        settings = settings or get_settings()
        if not settings.ai_enabled:
            logger.info(
                "AI_ENABLED=0; AI worker exiting without touching "
                "core FPA")
            write_heartbeat("stopped", {"skipped_disabled": True},
                            settings=settings)
            return 0
        poll = float(poll_seconds) if poll_seconds is not None else \
            float(getattr(settings, "ai_worker_poll_seconds", 5) or 5)
        poll = min(3600.0, max(0.2, poll))
        try:
            result = run_once(session_factory=session_factory,
                              client=client, settings=settings)
            if result.get("processed"):
                logger.info("AI outbox drain: %s", result)
            failures = 0
        except Exception as exc:
            failures += 1
            logger.exception(
                "AI worker tick failed (consecutive=%d): %s",
                failures, safe_error_summary(exc))
            write_heartbeat(
                "running", {"tick_error": safe_error_summary(exc)},
                settings=settings)
            # Exponential backoff between failed ticks, interruptible.
            if stop_event.wait(min(60.0, poll * (2 ** min(failures, 4)))):
                break
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                break
            continue
        ticks += 1
        if max_ticks is not None and ticks >= max_ticks:
            break
        if stop_event.wait(poll):
            break
    write_heartbeat("stopped", {}, settings=settings or get_settings())
    logger.info("AI worker stopped cleanly")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Digital FPA AI index worker daemon")
    parser.add_argument("--once", action="store_true",
                        help="drain the outbox once and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    if not settings.ai_enabled:
        logger.info(
            "AI_ENABLED=0; AI worker exiting without touching core FPA")
        return 0
    register_all_models()
    if args.once:
        result = run_once(settings=settings)
        print(result)
        return 0
    stop_event = threading.Event()

    def _handle_signal(signum, _frame):
        logger.info("AI worker received signal %s; finishing current "
                    "tick then stopping", signum)
        stop_event.set()

    # Signal handlers only install on the main thread; the loop
    # itself is stop_event-driven so tests/embedders can drive it.
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, _handle_signal)
        signal.signal(signal.SIGINT, _handle_signal)
    return run_forever(stop_event=stop_event, settings=settings)


if __name__ == "__main__":  # pragma: no cover - operator entrypoint
    raise SystemExit(main())
