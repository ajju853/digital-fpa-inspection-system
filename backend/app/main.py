import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

from . import schemas
from .config import get_settings, validate_production_settings
from .database import Base, SessionLocal, engine
from .deps import ApiError, error_response
from .routers_auth import router as auth_router
from .routers_inspections import router as inspections_router
from .routers_master import router as master_router
from .routers_platform import router as platform_router
from .intelligence import models as _intelligence_models  # noqa: F401 (register tables)
from .intelligence.router import router as intelligence_router
from . import bulk_import_models as _bulk_import_models  # noqa: F401 (register tables)
from .routers_bulk import router as bulk_router
from . import fpa_trigger_models as _fpa_trigger_models  # noqa: F401 (register tables)
from .routers_fpa_triggers import router as fpa_triggers_router
from . import gauge_models as _gauge_models  # noqa: F401 (register tables)
from .routers_gauges import router as gauges_router
from . import i18n_models as _i18n_models  # noqa: F401 (register tables)
from .routers_i18n_voice import router as i18n_voice_router
from . import golden_sample_models as _golden_sample_models  # noqa: F401 (register tables)
from .routers_golden import router as golden_router
from . import containment_models as _containment_models  # noqa: F401 (register tables)
from .routers_containment import router as containment_router
from . import ncr_models as _ncr_models  # noqa: F401 (register tables)
from .routers_ncr import router as ncr_router
from . import patrol_models as _patrol_models  # noqa: F401 (register tables)
from .routers_patrol import router as patrol_router
from . import changeover_models as _changeover_models  # noqa: F401
from .routers_changeover import router as changeover_router
from . import sqm_models as _sqm_models  # noqa: F401 (register tables)
from .routers_sqm import router as sqm_router
from . import dispatch_models as _dispatch_models  # noqa: F401 (register tables)
from .routers_dispatch import router as dispatch_router
from . import skill_models as _skill_models  # noqa: F401 (register tables)
from .routers_skills import router as skills_router
from . import copq_models as _copq_models  # noqa: F401 (register tables)
from .routers_copq import router as copq_router
from . import complaint_models as _complaint_models  # noqa: F401 (register tables)
from .routers_complaints import router as complaints_router
from . import mold_models as _mold_models  # noqa: F401 (register tables)
from .routers_molds import router as molds_router
# AI RAG Copilot: isolated package, AI_ENABLED=0 default (503 when off).
from .ai import models as _ai_models  # noqa: F401 (register tables)
from .ai.router import router as ai_router

settings = get_settings()


def _startup():
    # Fail fast in production on a missing/default/short JWT_SECRET
    # (and on AUTO_CREATE_SCHEMA); warn-only outside production.
    validate_production_settings(settings)
    # Alembic-only schema: verify the DB is at the migration head and
    # create nothing implicitly. AUTO_CREATE_SCHEMA=1 (dev/test only,
    # refused in production) is the explicit escape hatch.
    from .schema_guard import ensure_schema
    ensure_schema(engine, settings, Base.metadata)
    from .seed import seed
    db = SessionLocal()
    try:
        seed(db)
        from .intelligence.common import ensure_defaults
        ensure_defaults(db)
        db.commit()
        # Phase 4: optional DB-backed patrol sweep (default OFF;
        # lazy-on-read sync covers board/my-due/TV without it).
        from .patrol_service import start_background_sweep
        start_background_sweep()
        # Module 4: complaint SLA reminders, same sweep gate.
        from .complaint_service import start_background_sweep as _complaint_sweep
        _complaint_sweep()
        # AI Copilot outbox worker: when AI_ENABLED=1, publish/retire
        # events index themselves — no admin reindex, no cron.
        # No-op while AI_ENABLED=0 (default).
        from .ai.outbox_worker import start_background_worker
        start_background_worker()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield
# SEC-FPA-024: interactive docs / OpenAPI schema are public by default
# in FastAPI and enumerate the whole API surface; disable in production
# (UAT/demo keep them). The schema remains available to tests via
# app.openapi() — only the public routes are removed.
_docs_enabled = not settings.is_production
app = FastAPI(title="Digital FPA Inspection Management System API",
              version="1.0.0", lifespan=lifespan,
              docs_url="/docs" if _docs_enabled else None,
              redoc_url="/redoc" if _docs_enabled else None,
              openapi_url="/openapi.json" if _docs_enabled else None,
              description="First Piece Approval inspections: machines/QR, 20 checkpoints, "
                          "3-barcode traceability, photo evidence, quality review, reports.")
# SEC-FPA-032: pinned origins (config, wildcard refused at startup),
# pinned methods/headers — no "*" anywhere with credentials enabled.
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE",
                                  "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type",
                                  "X-Request-Id", "Idempotency-Key", "X-Mold-Plc-Signature"],
                   expose_headers=["X-Request-Id", "Location",
                                   "Retry-After", "Content-Disposition"])
# Rate limiting (audit finding 4). Registered before request_context
# below so request_context stays outermost: 429s get X-Request-Id and
# the security headers. In-memory per-process — see app/rate_limit.py.
from .rate_limit import RateLimitMiddleware  # noqa: E402
app.add_middleware(RateLimitMiddleware)


class BodySizeLimitMiddleware:
    """SEC-FPA-025: reject oversized request bodies with 413 before
    routing/body parsing. Counts streamed bytes too (chunked bodies
    carry no Content-Length to trust)."""

    def __init__(self, app, max_bytes: int,
                 sop_upload_max_bytes: int = 0):
        self.app = app
        self.max_bytes = max_bytes
        # SOP Vault upload only: 15MB PDF cap + multipart overhead
        # (config.max_sop_upload_body_bytes); never below global.
        self.sop_upload_max_bytes = max(
            max_bytes, sop_upload_max_bytes or 0)

    def _limit_for(self, scope) -> int:
        path = scope.get("path") or ""
        if path.endswith("/ai/sop-vault/upload"):
            return self.sop_upload_max_bytes
        return self.max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self.max_bytes <= 0:
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    await self._reject(scope, send, limit)
                    return
            except ValueError:
                pass
        # Buffer the body BEFORE dispatch, bounded by the limit.
        # The previous count-while-passing-through design only
        # swapped the response for a 413 after the handler ran, so a
        # chunked (no Content-Length) oversized request still
        # executed its side effects (creates/uploads/audit rows)
        # while telling the client it was rejected. Buffering is
        # bounded by limit + one chunk, which the parser would have
        # materialised anyway.
        chunks = []
        received = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return  # client gone; never dispatch a partial body
            if message["type"] != "http.request":
                continue
            chunk = message.get("body") or b""
            received += len(chunk)
            if received > limit:
                await self._reject(scope, send, limit)
                return
            chunks.append(chunk)
            if not message.get("more_body"):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body,
                        "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(self, scope, send, limit=None):
        import json as _json
        body = _json.dumps({"error": {
            "code": "PAYLOAD_TOO_LARGE",
            "message": "Request body too large",
            "details": {"max_bytes": limit or self.max_bytes},
            "request_id": str(uuid.uuid4())}}).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length",
                                 str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class _BodyTooLarge(Exception):
    pass


app.add_middleware(
    BodySizeLimitMiddleware,
    max_bytes=settings.max_request_body_bytes,
    sop_upload_max_bytes=settings.max_sop_upload_body_bytes)

# GZip (load-test fix): reference-data responses are 365KB-5.2MB of
# JSON and were served uncompressed. Registered here so it sits
# inside request_context (registered last, outermost: security
# headers / X-Request-Id / response-time still wrap the compressed
# response) and outside body-size/rate-limit/CORS (their small error
# bodies pass through below minimum_size anyway). compresslevel 6
# instead of Starlette's 9: near-identical ratio on JSON at a
# fraction of the CPU on multi-MB payloads.
# SSE safety: text/event-stream is explicitly excluded — Starlette's
# GZipResponder sends excluded content types through immediately
# (no buffering, no Content-Encoding), so AI chat streaming is
# untouched. The rest of the tuple mirrors Starlette's defaults
# (already-compressed media/archives must not be re-gzipped); it is
# spelled out so an upstream default change cannot silently start
# compressing/buffering the event stream.
_GZIP_EXCLUDED_CONTENT_TYPES = (
    "text/event-stream",
    "application/grpc", "application/gzip", "application/x-gzip",
    "application/zip", "audio/*", "font/woff", "font/woff2",
    "image/avif", "image/gif", "image/jpeg", "image/png",
    "image/webp", "video/*",
)
app.add_middleware(
    GZipMiddleware, minimum_size=1024, compresslevel=6,
    exclude_content_types=_GZIP_EXCLUDED_CONTENT_TYPES)


@app.middleware("http")
async def request_context(request: Request, call_next):
    # Only echo a sane client request id; anything else gets a fresh UUID
    # (a 5 KB / control-char header must not be reflected verbatim).
    rid = request.headers.get("X-Request-Id", "")
    request.state.request_id = rid if (0 < len(rid) <= 128 and rid.isprintable()
                                       and " " not in rid) else str(uuid.uuid4())
    # Offset pagination params are unbounded ints; a huge page overflows
    # the DB offset (500). Reject out-of-range pages before routing.
    page = request.query_params.get("page")
    if page is not None:
        try:
            page_val = int(page)
        except ValueError:
            page_val = None  # route validation reports it as 422
        if page_val is not None and page_val > 100_000:
            resp = error_response(request, 422, "VALIDATION_ERROR",
                                  "Numeric value out of range",
                                  {"fields": {"query.page": ["out of range"]}})
            resp.headers["X-Request-Id"] = request.state.request_id
            return resp
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Response-Time-Ms"] = str(round((time.perf_counter() - start) * 1000, 1))
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    resp = error_response(request, exc.status_code, exc.code,
                          exc.message, exc.details)
    # 429s must carry Retry-After (clients already read it); the AI
    # limiter puts retry_after_seconds in details.
    if exc.status_code == 429:
        retry = (exc.details or {}).get("retry_after_seconds")
        if retry is not None:
            resp.headers["Retry-After"] = str(max(1, int(retry)))
    return resp


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    fields: dict[str, list[str]] = {}
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"] if p != "body")
        fields.setdefault(loc or "body", []).append(err["msg"])
    return error_response(request, 422, "VALIDATION_ERROR", "Validation failed",
                          {"fields": fields})


def _with_security_headers(request: Request, resp):
    """Security headers for exception-handler responses.

    Unhandled 500s render in ServerErrorMiddleware, OUTSIDE
    request_context, so they carried none of the security
    headers or X-Request-Id."""
    rid = getattr(request.state, "request_id", None) \
        or request.headers.get("X-Request-Id", "")
    if not (0 < len(rid) <= 128 and rid.isprintable()
            and " " not in rid):
        rid = str(uuid.uuid4())
    resp.headers.setdefault("X-Request-Id", rid)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'none'; frame-ancestors 'none'")
    resp.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault(
        "Strict-Transport-Security",
        "max-age=31536000; includeSubDomains")
    return resp


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    # Out-of-range integers (e.g. ?page=99999999999999999999 reaching the
    # DB offset) are a client error, never a 500.
    if isinstance(exc, OverflowError):
        return _with_security_headers(request, error_response(
            request, 422, "VALIDATION_ERROR",
            "Numeric value out of range",
            {"fields": {"query": ["out of range"]}}))
    # Concurrent duplicate writes (e.g. parallel idempotent creates racing
    # the unique key) conflict; the client retries and gets the replay.
    from sqlalchemy.exc import IntegrityError
    if isinstance(exc, IntegrityError):
        return _with_security_headers(request, error_response(
            request, 409, "CONFLICT",
            "Concurrent duplicate write; retry the request"))
    # Load-test fix: this handler used to return 500 and log nothing,
    # so the request_id quoted to support matched no server log line.
    # Pin the id on request.state first so the logged id is exactly
    # the one error_response puts in the body (and the one
    # _with_security_headers echoes in X-Request-Id), then log the
    # full traceback with method/path for triage.
    request_id = getattr(request.state, "request_id", None) \
        or str(uuid.uuid4())
    request.state.request_id = request_id
    # exc_info=exc explicitly: logger.exception relies on being
    # inside an except block, which the handler invocation is not
    # guaranteed to be.
    logger.error(
        "Unhandled exception request_id=%s method=%s path=%s",
        request_id, getattr(request, "method", "?"),
        getattr(getattr(request, "url", None), "path", "?"),
        exc_info=exc)
    return _with_security_headers(request, error_response(
        request, 500, "INTERNAL_ERROR",
        "Internal server error; quote request_id for support"))


from starlette.exceptions import HTTPException as StarletteHTTPException


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    # Unknown routes / wrong methods must use the same error envelope as
    # every other API error, not FastAPI's bare {"detail": ...} body.
    codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
    resp = error_response(request, exc.status_code,
                          codes.get(exc.status_code, "HTTP_ERROR"),
                          str(exc.detail))
    if exc.headers:
        for k, v in exc.headers.items():
            resp.headers[k] = v
    return resp


for r in (auth_router, master_router, inspections_router, platform_router,
          intelligence_router, bulk_router, golden_router,
          i18n_voice_router, gauges_router, fpa_triggers_router,
          containment_router, ncr_router, patrol_router,
          changeover_router, sqm_router, dispatch_router, skills_router,
          copq_router, complaints_router, molds_router, ai_router):
    app.include_router(r, prefix=settings.api_prefix)


# ---- OpenAPI error contract (GAP-C1) ----
# Every operation documents the error responses it can actually return,
# all in the standard envelope (schemas.ErrorResponse) that the
# exception handlers above emit — including 422, where FastAPI's
# default HTTPValidationError schema does NOT match the wire shape.
# Rules: protected routes 401+403; login/refresh 401 (bad credentials /
# token reuse); path-parameter routes 404; mutating routes 422, and
# protected mutating routes 409 (state/version conflicts); /ready 503.
# 201 responses document the Location header (GAP-C4, design §1.3).
_PUBLIC_OPERATIONS = {("GET", "/api/v1/health"), ("GET", "/api/v1/ready"),
                      ("POST", "/api/v1/auth/login"),
                      ("POST", "/api/v1/auth/refresh"),
                      # Password reset + logout authenticate by the
                      # token in the body, not a bearer header; they
                      # never return 401/403 (verified by unauth
                      # sweep), so documenting those was wrong.
                      ("POST", "/api/v1/auth/forgot-password"),
                      ("POST", "/api/v1/auth/reset-password"),
                      ("POST", "/api/v1/auth/logout"),
                      # Unauthenticated TV feed (sanitized payload);
                      # documenting 401/403 for it was wrong.
                      ("GET", "/api/v1/dashboard/shop-floor/public")}
_ERROR_DESCRIPTIONS = {
    "401": "Unauthenticated (missing/invalid/expired token, bad credentials)",
    "403": "Forbidden (authenticated but missing permission)",
    "404": "Not found",
    "409": "Conflict (invalid state transition or version conflict)",
    "422": "Validation error (details.fields maps field -> messages)",
    "429": "Rate limited (Retry-After header; details.bucket/limit)",
    "503": "Dependency unavailable",
}


def _error_response_doc(code: str) -> dict:
    return {"description": _ERROR_DESCRIPTIONS[code],
            "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/ErrorResponse"}}}}


def custom_openapi() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version,
                         description=app.description, routes=app.routes)
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    error_schema = schemas.ErrorResponse.model_json_schema(
        ref_template="#/components/schemas/{model}")
    for name, definition in error_schema.pop("$defs", {}).items():
        components.setdefault(name, definition)
    components.setdefault("ErrorResponse", error_schema)
    for path, item in schema.get("paths", {}).items():
        if not path.startswith(settings.api_prefix):
            continue
        for method, operation in item.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            responses = operation.setdefault("responses", {})
            public = (method.upper(), path) in _PUBLIC_OPERATIONS
            codes: set[str] = set()
            if not public:
                codes |= {"401", "403"}
            if path in ("/api/v1/auth/login", "/api/v1/auth/refresh"):
                codes.add("401")
            if path == "/api/v1/ready":
                codes.add("503")
            if path not in ("/api/v1/health", "/api/v1/ready"):
                codes.add("429")  # rate-limit middleware (finding 4)
            if "{" in path:
                codes.add("404")
            if method in ("post", "put", "patch"):
                codes.add("422")
            if not public and method in ("post", "put", "patch", "delete"):
                codes.add("409")
            for code in sorted(codes):
                if code not in responses:
                    responses[code] = _error_response_doc(code)
            # Replace any 422 FastAPI auto-generated (incl. GET path/query
            # validation): its HTTPValidationError schema does not match
            # the error envelope the validation handler actually returns.
            if "422" in responses:
                responses["422"] = _error_response_doc("422")
            if "201" in responses:
                responses["201"].setdefault("headers", {})["Location"] = {
                    "description": "Canonical URI of the created resource",
                    "schema": {"type": "string"}}
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi
