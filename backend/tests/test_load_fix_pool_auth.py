"""Load-test fixes (agent B): DB pool sizing, SQLite WAL, bounded
Argon2 verify concurrency, per-IP login bucket, GZip (SSE-safe),
and unhandled-exception logging.

All DBs here are temp files; no real credentials are used (unknown
usernames only, dummy-verify path)."""
import asyncio
import gzip
import json
import logging
import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from app import main as main_module
from app import routers_auth
from app.config import Settings
from app.database import create_db_engine
from app.deps import ApiError
from app.services import utcnow


# ---------------- 1. Pool sizing ----------------

def test_pool_settings_defaults_and_env():
    s = Settings({})
    assert (s.db_pool_size, s.db_max_overflow,
            s.db_pool_timeout_seconds) == (20, 20, 5)
    s = Settings({"DB_POOL_SIZE": "7", "DB_MAX_OVERFLOW": "3",
                  "DB_POOL_TIMEOUT_SECONDS": "2.5"})
    assert (s.db_pool_size, s.db_max_overflow,
            s.db_pool_timeout_seconds) == (7, 3, 2.5)
    # Malformed values fail safe to defaults, never crash startup.
    s = Settings({"DB_POOL_SIZE": "banana", "DB_POOL_TIMEOUT_SECONDS": "nan"})
    assert s.db_pool_size == 20
    assert s.db_pool_timeout_seconds == 5


def test_pool_applied_to_postgres_engine():
    # Engine creation is lazy (no connection), so pool attributes can
    # be asserted without a live Postgres.
    engine = create_db_engine(
        "postgresql://user:pass@localhost:5432/fpa", Settings({}))
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 20
        assert engine.pool._max_overflow == 20
        assert engine.pool._timeout == 5
    finally:
        engine.dispose()


def test_pool_applied_to_sqlite_file_engine(tmp_path):
    engine = create_db_engine(
        f"sqlite:///{tmp_path}/pool.db",
        Settings({"DB_POOL_SIZE": "9", "DB_MAX_OVERFLOW": "4",
                  "DB_POOL_TIMEOUT_SECONDS": "3"}))
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 9
        assert engine.pool._max_overflow == 4
        assert engine.pool._timeout == 3
    finally:
        engine.dispose()


def test_sqlite_memory_engine_keeps_singleton_pool():
    # QueuePool kwargs are invalid for in-memory SQLite; creation
    # must not raise and the DB must work.
    engine = create_db_engine("sqlite:///:memory:", Settings({}))
    try:
        assert not isinstance(engine.pool, QueuePool)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar() == 1
            # WAL is file-only: memory DB reports "memory".
            mode = conn.execute(text("PRAGMA journal_mode")).scalar()
            assert str(mode).lower() == "memory"
    finally:
        engine.dispose()


# ---------------- 2. SQLite WAL ----------------

def test_sqlite_file_db_uses_wal_and_normal_sync(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path}/wal.db", Settings({}))
    try:
        with engine.connect() as conn:
            assert str(conn.execute(
                text("PRAGMA journal_mode")).scalar()).lower() == "wal"
            # synchronous: 0=OFF, 1=NORMAL, 2=FULL
            assert conn.execute(text("PRAGMA synchronous")).scalar() == 1
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 30000
    finally:
        engine.dispose()


# ---------------- 3. Bounded Argon2 verify ----------------

def test_verify_semaphore_caps_concurrency_and_sheds(monkeypatch):
    cap = 2
    monkeypatch.setattr(routers_auth, "_password_work_gate",
                        threading.BoundedSemaphore(cap))
    monkeypatch.setattr(routers_auth.settings,
                        "password_verify_wait_seconds", 0.3)
    state = {"active": 0, "peak": 0}
    lock = threading.Lock()
    release = threading.Event()

    def fake_verify(password, password_hash):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        release.wait(timeout=5)
        with lock:
            state["active"] -= 1
        return True

    monkeypatch.setattr(routers_auth, "verify_password", fake_verify)
    results, errors = [], []

    def worker():
        try:
            results.append(
                routers_auth._bounded_verify_password("pw", "hash"))
        except ApiError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    # Excess waiters shed after the short wait budget while the two
    # admitted verifies are still blocked.
    deadline = time.time() + 5
    while len(errors) < 3 and time.time() < deadline:
        time.sleep(0.02)
    assert len(errors) == 3
    assert state["peak"] == cap  # never more than cap concurrent
    for exc in errors:
        assert exc.status_code == 429
        assert exc.code == "RATE_LIMITED"
        assert exc.details["retry_after_seconds"] == 1
    release.set()
    for t in threads:
        t.join(timeout=5)
    assert results == [True, True]


def test_verify_gate_config_defaults():
    s = Settings({})
    assert s.password_verify_max_concurrent == 4
    assert s.password_verify_wait_seconds == 2
    s = Settings({"PASSWORD_VERIFY_MAX_CONCURRENT": "0",
                  "PASSWORD_VERIFY_WAIT_SECONDS": "999"})
    assert s.password_verify_max_concurrent == 1  # clamped, never off
    assert s.password_verify_wait_seconds == 30


# ---------------- 4. Per-IP login bucket ----------------

def test_per_ip_bucket_trips_on_rotating_usernames_unit(monkeypatch):
    monkeypatch.setattr(routers_auth.settings,
                        "login_rate_limit_per_ip", 3)
    routers_auth._clear_login_attempts()
    now = utcnow()
    # Rotating usernames: IP+username bucket never trips...
    for i in range(3):
        assert routers_auth._login_rate_limited(f"1.2.3.4:user{i}", now) \
            is False
        assert routers_auth._login_ip_rate_limited("1.2.3.4", now) is False
    # ...but the per-IP bucket does, on the next attempt from that IP.
    assert routers_auth._login_ip_rate_limited("1.2.3.4", now) is True
    # A different IP is unaffected.
    assert routers_auth._login_ip_rate_limited("5.6.7.8", now) is False
    routers_auth._clear_login_attempts()


def test_per_ip_bucket_trips_on_rotating_usernames_http(client, monkeypatch):
    monkeypatch.setattr(routers_auth.settings,
                        "login_rate_limit_per_ip", 3)
    statuses = []
    for i in range(4):
        r = client.post("/api/v1/auth/login", json={
            "username": f"no-such-user-{i}", "password": "WrongPass@12345"})
        statuses.append(r.status_code)
    # Unknown users pay the dummy verify -> generic 401, until the
    # per-IP bucket trips -> 429 with the standard envelope.
    assert statuses == [401, 401, 401, 429], statuses
    assert r.json()["error"]["code"] == "RATE_LIMITED"


def test_login_rate_limit_per_ip_config():
    assert Settings({}).login_rate_limit_per_ip == 100
    assert Settings({"LOGIN_RATE_LIMIT_PER_IP": "250"}).login_rate_limit_per_ip == 250
    assert Settings({"LOGIN_RATE_LIMIT_PER_IP": "-5"}).login_rate_limit_per_ip == 0


# ---------------- 5. GZip ----------------

def test_gzip_middleware_registered_with_sse_exclusion():
    from fastapi.middleware.gzip import GZipMiddleware
    entries = [m for m in main_module.app.user_middleware
               if m.cls is GZipMiddleware]
    assert len(entries) == 1
    kwargs = entries[0].kwargs
    assert kwargs["minimum_size"] == 1024
    assert "text/event-stream" in kwargs["exclude_content_types"]


def test_gzip_header_on_large_json_response(client):
    # /openapi.json is a large JSON body in dev/test (docs enabled).
    r = client.get("/openapi.json",
                   headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"
    # httpx transparently decodes; body must still be valid JSON.
    assert "paths" in r.json()


def test_sse_stream_not_gzipped_or_buffered():
    """Drive the same GZip config as main over a tiny ASGI app whose
    SSE generator blocks after the first chunk: the first chunk must
    reach the client before the second is produced (not buffered),
    with no Content-Encoding."""
    from fastapi.middleware.gzip import GZipMiddleware
    from starlette.applications import Starlette
    from starlette.responses import StreamingResponse
    from starlette.routing import Route

    release_second = asyncio.Event()
    sent = []

    async def sse(request):
        async def gen():
            yield "data: first\n\n"
            await release_second.wait()
            yield "data: second\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")

    async def big_json(request):
        from starlette.responses import JSONResponse
        return JSONResponse({"rows": [{"x": "y" * 50}] * 200})

    inner = Starlette(routes=[Route("/sse", sse),
                              Route("/big", big_json)])
    app = GZipMiddleware(
        inner, minimum_size=1024, compresslevel=6,
        exclude_content_types=main_module._GZIP_EXCLUDED_CONTENT_TYPES)

    async def call(path):
        scope = {"type": "http", "http_version": "1.1", "method": "GET",
                 "scheme": "http", "path": path, "raw_path": path.encode(),
                 "query_string": b"", "root_path": "",
                 "headers": [(b"accept-encoding", b"gzip"),
                             (b"host", b"test")],
                 "client": ("test", 1234), "server": ("test", 80)}

        async def receive():
            # Block like a real transport: returning instantly would
            # make StreamingResponse's disconnect listener busy-loop
            # and starve the event loop. Neither response reads a
            # request body; the listener is cancelled at stream end.
            await asyncio.Event().wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        await app(scope, receive, send)

    async def run_sse():
        task = asyncio.create_task(call("/sse"))
        # First chunk must arrive while the generator is still
        # blocked on release_second — i.e. not buffered by gzip.
        deadline = time.time() + 5
        while time.time() < deadline:
            bodies = [m.get("body", b"") for m in sent
                      if m["type"] == "http.response.body"]
            if any(b"first" in b for b in bodies):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError(f"first SSE chunk not streamed: {sent}")
        release_second.set()
        await asyncio.wait_for(task, timeout=5)

    asyncio.run(run_sse())
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode().lower(): v.decode()
               for k, v in start["headers"]}
    assert "content-encoding" not in headers
    body = b"".join(m.get("body", b"") for m in sent
                    if m["type"] == "http.response.body")
    assert body == b"data: first\n\ndata: second\n\n"

    # Same middleware gzips a large JSON response.
    sent.clear()
    asyncio.run(call("/big"))
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode().lower(): v.decode()
               for k, v in start["headers"]}
    assert headers.get("content-encoding") == "gzip"
    body = b"".join(m.get("body", b"") for m in sent
                    if m["type"] == "http.response.body")
    assert json.loads(gzip.decompress(body))["rows"]


# ---------------- 6. 500 handler logging ----------------

def test_unhandled_handler_logs_request_id(caplog):
    request = SimpleNamespace(
        state=SimpleNamespace(request_id="req-test-123"),
        method="GET",
        url=SimpleNamespace(path="/api/v1/boom"))
    with caplog.at_level(logging.ERROR, logger="app.main"):
        resp = asyncio.run(main_module.unhandled_handler(
            request, RuntimeError("kaboom")))
    assert resp.status_code == 500
    body = json.loads(resp.body)
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["request_id"] == "req-test-123"
    records = [r for r in caplog.records if r.name == "app.main"]
    assert len(records) == 1
    assert "req-test-123" in records[0].getMessage()
    assert "/api/v1/boom" in records[0].getMessage()
    assert records[0].exc_info is not None
    assert records[0].exc_info[0] is RuntimeError
