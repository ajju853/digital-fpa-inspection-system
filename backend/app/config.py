"""Application settings, read from the environment at construction time.

Production safety (Ajju hardening item 3): constructing ``Settings`` never
raises by itself (importing this module must stay side-effect free), but
app startup calls :func:`validate_production_settings`, which refuses to
boot in production (``APP_ENV``/``ENVIRONMENT`` = ``production``/``prod``)
when ``JWT_SECRET`` is missing, a known dev default/placeholder, or shorter
than 32 characters. Outside production a weak/default secret only logs a
warning so local dev and tests keep working.
"""
import logging
import os
from functools import lru_cache
from typing import Mapping, Optional

logger = logging.getLogger(__name__)

# The historical local-dev fallback. It is public knowledge (it shipped in
# source), so it must never sign production tokens.
DEV_JWT_SECRET = "dev-only-change-me-in-production-please-32ch"

KNOWN_INSECURE_JWT_SECRETS = frozenset({
    DEV_JWT_SECRET,
    "change-me",
    "changeme",
    "secret",
    "jwt-secret",
    "your-secret-key",
    "perf-benchmark-only-not-a-real-secret",
})

# Substrings that mark a value as a placeholder rather than a real secret
# (covers e.g. the .env.example placeholder whatever its exact text is).
_PLACEHOLDER_MARKERS = (
    "change-me", "change_me", "changeme", "dev-only", "replace-me",
    "replace_me", "placeholder", "your-secret", "your_secret",
    "example-secret", "not-a-real-secret", "todo",
)

MIN_JWT_SECRET_LENGTH = 32

# DEF-007: local-dev CORS origins (Vite web :5173, Expo web :8081/:8082).
# Both host spellings are listed because CORS origins match exactly:
# http://localhost:8082 and http://127.0.0.1:8082 are different origins.
# These defaults apply ONLY outside production (see Settings); production
# must set CORS_ORIGINS explicitly or startup refuses to boot.
DEV_CORS_ORIGINS = (
    "http://localhost:5173", "http://127.0.0.1:5173",
    "http://localhost:8081", "http://127.0.0.1:8081",
    "http://localhost:8082", "http://127.0.0.1:8082",
)
PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _is_truthy(value: Optional[str]) -> bool:
    return str(value or "").strip().lower() in _TRUTHY


def _ai_float(env, name, default, low, high, fallback_name=None):
    """Parse an AI numeric setting fail-safe.

    A malformed AI_* value must never crash core FPA at import/startup
    (AI is isolated and off by default), and NaN/inf/out-of-range
    values must never reach the refusal gate (best < NaN is False, so
    AI_MIN_SCORE=nan silently disabled the gate), the rate limiter
    (<=0 disables a bucket) or socket timeouts. Unparseable or
    non-finite -> documented default; finite -> clamped to [low, high].
    """
    import math
    raw = env.get(name)
    if raw is None and fallback_name:
        raw = env.get(fallback_name)
    if raw is None:
        return float(default)
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning("Ignoring malformed %s; using default %s",
                       name, default)
        return float(default)
    if not math.isfinite(value):
        logger.warning("Ignoring non-finite %s; using default %s",
                       name, default)
        return float(default)
    return min(high, max(low, value))


def _ai_int(env, name, default, low, high):
    return int(_ai_float(env, name, default, low, high))


def _int_setting(env, name, default, malformed: list) -> int:
    """Parse an int setting without crashing import on garbage;
    the name is recorded so the production validator can refuse
    to boot instead of silently running on a fallback."""
    raw = env.get(name)
    if raw is None:
        return int(default)
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        malformed.append(name)
        logger.warning("Ignoring malformed %s; using default %s",
                       name, default)
        return int(default)


def _bounded_float(env, name, default, low, high):
    """Fail-safe numeric setting: malformed/non-finite -> default,
    finite -> clamped to [low, high] (same contract as _ai_float,
    for non-AI load/pool knobs that must never crash startup)."""
    return _ai_float(env, name, default, low, high)


def _bounded_int(env, name, default, low, high):
    return int(_bounded_float(env, name, default, low, high))
def jwt_secret_problems(secret: Optional[str], *, explicitly_set: bool) -> list:
    """Human-readable reasons ``secret`` is unsafe (never echoes the value)."""
    problems = []
    if not explicitly_set or secret is None or not str(secret).strip():
        problems.append("JWT_SECRET is not set")
        return problems
    value = str(secret)
    lowered = value.lower()
    if value in KNOWN_INSECURE_JWT_SECRETS or any(
            marker in lowered for marker in _PLACEHOLDER_MARKERS):
        problems.append(
            "JWT_SECRET is a known development default/placeholder value")
    if len(value) < MIN_JWT_SECRET_LENGTH:
        problems.append(
            f"JWT_SECRET is shorter than {MIN_JWT_SECRET_LENGTH} characters")
    return problems


class Settings:
    """Environment-backed settings. ``environ`` is injectable for tests."""

    def __init__(self, environ: Optional[Mapping] = None):
        env = os.environ if environ is None else environ
        self.app_name = "Digital FPA Inspection Management System"
        self.api_prefix = "/api/v1"
        # APP_ENV wins over the ENVIRONMENT alias when both are set.
        raw_env = env.get("APP_ENV") or env.get("ENVIRONMENT") or "development"
        self.app_env = str(raw_env).strip().lower()
        self._malformed_numerics: list = []
        self.database_url = env.get("DATABASE_URL", "sqlite:///./fpa.db")
        # DB connection pool (load-test fix): SQLAlchemy's default
        # QueuePool (5 + 10 overflow, 30s checkout timeout) is far
        # below the anyio threadpool (40) serving sync routes, so a
        # burst of concurrent requests exhausted the pool and queued
        # 30s into QueuePool TimeoutError 500s. Size the pool to the
        # threadpool and fail checkout fast (5s) so overload sheds
        # instead of stacking. Applies to PostgreSQL and SQLite file
        # DBs; in-memory SQLite keeps its singleton pool (see
        # app.database). Raise DB_POOL_SIZE/DB_MAX_OVERFLOW together
        # with the server threadpool / Postgres max_connections.
        self.db_pool_size = _bounded_int(env, "DB_POOL_SIZE", 20, 1, 200)
        self.db_max_overflow = _bounded_int(
            env, "DB_MAX_OVERFLOW", 20, 0, 200)
        self.db_pool_timeout_seconds = _bounded_float(
            env, "DB_POOL_TIMEOUT_SECONDS", 5, 0.1, 60.0)
        self.jwt_secret_explicitly_set = "JWT_SECRET" in env
        self.jwt_secret = env.get("JWT_SECRET", DEV_JWT_SECRET)
        self.jwt_algorithm = "HS256"
        self.access_token_minutes = _int_setting(env, "ACCESS_TOKEN_MINUTES", "15", self._malformed_numerics)
        self.refresh_token_days = _int_setting(env, "REFRESH_TOKEN_DAYS", "7", self._malformed_numerics)
        self.storage_dir = env.get("STORAGE_DIR", "./storage")
        if "CORS_ORIGINS" in env:
            self.cors_origins = [origin.strip() for origin in
                                 env["CORS_ORIGINS"].split(",")
                                 if origin.strip()]
        elif self.is_production:
            # Fail closed: dev localhost defaults must never silently
            # become the production allow-list. Empty -> the production
            # validator refuses to boot until CORS_ORIGINS is set.
            self.cors_origins = []
        else:
            self.cors_origins = list(DEV_CORS_ORIGINS)
        # Reverse proxies whose X-Forwarded-For / X-Real-IP headers may
        # be trusted for rate-limit client-IP keying (FPA-QA-009).
        # Comma-separated IPs/CIDRs, e.g. TRUSTED_PROXIES=172.18.0.0/16
        # for the Docker nginx hop. Empty (default) = trust nobody:
        # forwarded headers are ignored and the TCP peer is the key,
        # so a direct client cannot spoof its rate-limit bucket.
        self.trusted_proxies = [proxy.strip() for proxy in env.get(
            "TRUSTED_PROXIES", "").split(",") if proxy.strip()]
        self.max_photo_bytes = _int_setting(env, "MAX_PHOTO_BYTES", str(10 * 1024 * 1024), self._malformed_numerics)
        # SEC-FPA-025: hard request-body cap enforced by middleware in
        # app.main (413 before routing/parsing). Default leaves room
        # for a max-size photo upload plus multipart overhead.
        self.max_request_body_bytes = _int_setting(
            env, "MAX_REQUEST_BODY_BYTES", 12 * 1024 * 1024,
            self._malformed_numerics)
        # SOP Vault PDFs are capped at 15MB in app.ai.sop_vault, so
        # the global 12MB body cap would 413 a legal SOP upload.
        # The upload route alone gets 15MB + multipart overhead;
        # every other route keeps the tighter global cap (M7).
        self.max_sop_upload_body_bytes = _int_setting(
            env, "MAX_SOP_UPLOAD_BODY_BYTES", 16 * 1024 * 1024,
            self._malformed_numerics)
        # per minute per IP+username
        self.login_rate_limit = _int_setting(env, "LOGIN_RATE_LIMIT", "20", self._malformed_numerics)
        # Independent per-IP failure bucket (credential stuffing with
        # rotating usernames never trips a per-username bucket).
        # Generous vs the per-user bucket: plant NAT/tablets share IPs.
        self.login_ip_rate_limit = _int_setting(env, "LOGIN_IP_RATE_LIMIT", "100", self._malformed_numerics)
        # Per-IP login attempt bucket (load-test fix): the
        # IP+username bucket alone never trips under credential
        # stuffing with rotating usernames. This second bucket caps
        # total login attempts from one IP per minute. Default 100
        # is NAT-aware (a whole plant behind one egress IP at shift
        # start) while still bounding stuffing; <= 0 disables it
        # for trusted-NAT sites. Kept alongside login_ip_rate_limit
        # above: that one bounds per-IP *failures* (branch fix,
        # LOGIN_IP_RATE_LIMIT, production-validated 1..10000), this
        # one bounds per-IP *attempts* (load fix,
        # LOGIN_RATE_LIMIT_PER_IP, clamped 0..100000).
        self.login_rate_limit_per_ip = _bounded_int(
            env, "LOGIN_RATE_LIMIT_PER_IP", 100, 0, 100_000)
        # Argon2 concurrency bound (load-test fix): each verify/hash
        # allocates ~64MiB with parallelism 4, and unauthenticated
        # unknown-user logins pay a full dummy verify, so unbounded
        # concurrency is an OOM lever (25 concurrent killed the
        # server in load testing). At most this many password
        # verify/hash operations run at once; excess requests wait
        # up to the wait budget, then shed with 429. Hashing
        # parameters and timing equalization are unchanged.
        self.password_verify_max_concurrent = _bounded_int(
            env, "PASSWORD_VERIFY_MAX_CONCURRENT", 4, 1, 64)
        self.password_verify_wait_seconds = _bounded_float(
            env, "PASSWORD_VERIFY_WAIT_SECONDS", 2, 0.0, 30.0)
        # API rate limiting (audit finding 4): in-memory sliding window,
        # per process (see app/rate_limit.py — multi-instance deploys
        # need a shared limiter such as Redis). Defaults are demo/UAT
        # safe: generous global buckets so plant NAT / shared tablets
        # and the test suite never trip them, stricter buckets on the
        # expensive report-export and bulk-import endpoints. A limit
        # <= 0 disables that bucket.
        self.rate_limit_window_seconds = _int_setting(env, "RATE_LIMIT_WINDOW_SECONDS", "60", self._malformed_numerics)
        self.rate_limit_global_per_user = _int_setting(env, "RATE_LIMIT_GLOBAL_PER_USER", "2400", self._malformed_numerics)
        self.rate_limit_global_per_ip = _int_setting(env, "RATE_LIMIT_GLOBAL_PER_IP", "6000", self._malformed_numerics)
        self.rate_limit_report_exports_per_user = _int_setting(env, "RATE_LIMIT_REPORT_EXPORTS_PER_USER", "60", self._malformed_numerics)
        self.rate_limit_report_exports_per_ip = _int_setting(env, "RATE_LIMIT_REPORT_EXPORTS_PER_IP", "120", self._malformed_numerics)
        self.rate_limit_bulk_import_per_user = _int_setting(env, "RATE_LIMIT_BULK_IMPORT_PER_USER", "60", self._malformed_numerics)
        self.rate_limit_bulk_import_per_ip = _int_setting(env, "RATE_LIMIT_BULK_IMPORT_PER_IP", "120", self._malformed_numerics)
        # Report generation caps (audit finding 4): exceeding any cap is
        # a clear 422, never silent truncation. <= 0 disables a cap.
        self.report_max_rows = _int_setting(env, "REPORT_MAX_ROWS", "5000", self._malformed_numerics)
        self.report_max_date_range_days = _int_setting(env, "REPORT_MAX_DATE_RANGE_DAYS", "366", self._malformed_numerics)
        self.report_max_size_bytes = _int_setting(env, "REPORT_MAX_SIZE_BYTES", str(25 * 1024 * 1024), self._malformed_numerics)
        # Dev/test-only escape hatch: create tables via SQLAlchemy metadata
        # instead of Alembic. Forbidden in production (see validator and
        # app.schema_guard.ensure_schema).
        self.auto_create_schema = _is_truthy(env.get("AUTO_CREATE_SCHEMA"))
        # Demo accounts (incl. known-password Administrator) are dev/test
        # only. Forbidden in production (FPA-QA-002, see validator + seed).
        self.seed_demo_users = _is_truthy(env.get("SEED_DEMO_USERS"))
        # AI RAG Gemma3 Copilot (blueprint v1.0): isolated, off by
        # default. AI_ENABLED=0 => every /api/v1/ai/* generation route
        # answers 503 AI_DISABLED and outbox hooks are no-ops; core FPA
        # never depends on Ollama. Ollama must stay loopback-only.
        self.ai_enabled = _is_truthy(env.get("AI_ENABLED", "0"))
        self.ollama_base_url = str(env.get(
            "OLLAMA_BASE_URL", "http://127.0.0.1:11434")).strip().rstrip("/")
        self.ai_chat_model = str(
            env.get("AI_CHAT_MODEL", "gemma3:4b")).strip()[:128] \
            or "gemma3:4b"
        self.ai_embed_model = str(
            env.get("AI_EMBED_MODEL", "bge-m3")).strip()[:128] or "bge-m3"
        # Floor > 0: AI_MIN_SCORE=0 silently disabled the refusal
        # gate (every best_score >= 0 passes, weak/no evidence gets
        # answered). Clamp to 0.05 so the gate can be loosened but
        # never switched off by configuration.
        self.ai_min_score = _ai_float(
            env, "AI_MIN_SCORE", 0.35, 0.05, 1.0)
        self.ai_timeout_seconds = _ai_float(
            env, "AI_TIMEOUT_SECONDS", 30, 1.0, 300.0,
            fallback_name="OLLAMA_TIMEOUT_SECONDS")
        self.ai_index_dir = env.get("AI_INDEX_DIR", "./ai_index")
        # >=1 always: 0/negative would disable the limiter bucket and
        # remove the only per-user brake on LLM generation.
        self.ai_rate_limit_per_minute = _ai_int(
            env, "AI_RATE_LIMIT_PER_MINUTE", 20, 1, 10000)
        # Deterministic in-process mock (CI/tests/demo without Ollama).
        # Never enable in production: validator refuses it there.
        self.ai_mock = _is_truthy(env.get("AI_MOCK", "0"))
        # Background outbox worker cadence. Publishing a template must
        # index itself (no admin reindex, no separate cron) when AI is
        # enabled, so the API process runs a daemon worker thread.
        # Grace = worker ignores rows younger than this, so an explicit
        # admin reindex?process_now=true / manual drain is never raced.
        self.ai_outbox_poll_seconds = _ai_float(
            env, "AI_OUTBOX_POLL_SECONDS", 5, 0.2, 3600.0)
        self.ai_outbox_grace_seconds = _ai_float(
            env, "AI_OUTBOX_GRACE_SECONDS", 3, 0.0, 3600.0)
        # Advanced AI V2 infra (all off/default-safe; core FPA never
        # depends on any of these):
        # - standalone worker daemon (`python -m app.ai.worker_loop`)
        #   poll cadence; same fail-safe parsing as the outbox vars.
        # - OCR ingestion and the cross-encoder reranker are opt-in.
        # - vector backend allowlist: unknown values fall back to the
        #   default sqlite_numpy store instead of crashing startup.
        self.ai_worker_poll_seconds = _ai_float(
            env, "AI_WORKER_POLL_SECONDS", 5, 0.2, 3600.0)
        self.ai_ocr_enabled = _is_truthy(env.get("AI_OCR_ENABLED", "0"))
        self.ai_reranker_enabled = _is_truthy(
            env.get("AI_RERANKER_ENABLED", "0"))
        # Optional loopback reranker / Qdrant endpoints (empty = unset;
        # consumers fall back to identity order / sqlite_numpy).
        self.ai_reranker_url = str(
            env.get("AI_RERANKER_URL", "")).strip().rstrip("/")[:512]
        self.ai_reranker_model = str(
            env.get("AI_RERANKER_MODEL", "")).strip()[:128]
        self.ai_qdrant_url = str(
            env.get("AI_QDRANT_URL", "")).strip().rstrip("/")[:512]
        _vector_backend = str(env.get(
            "AI_VECTOR_BACKEND", "sqlite_numpy")).strip().lower()
        _vector_backend = {
            "sqlite": "sqlite_numpy", "numpy": "sqlite_numpy",
            "postgres": "pgvector", "postgresql": "pgvector",
            "pg": "pgvector",
        }.get(_vector_backend, _vector_backend)
        if _vector_backend not in ("sqlite_numpy", "pgvector", "qdrant"):
            logger.warning(
                "Ignoring unknown AI_VECTOR_BACKEND; using sqlite_numpy")
            _vector_backend = "sqlite_numpy"
        self.ai_vector_backend = _vector_backend
        # Serving profile (industry local-LLM tuning): pin one
        # context size (changing num_ctx reloads the Ollama runner),
        # keep models resident across a shift, cap output/context
        # for CPU latency, and bound concurrent generations so
        # parallel users queue briefly instead of thrashing CPU/RAM.
        # GPU plant servers can raise these via env.
        self.ai_num_ctx = _ai_int(env, "AI_NUM_CTX", 4096, 2048, 32768)
        # Perceived-instant profile: decode tokens are the latency
        # bill on CPU, so chat answers are short by default (draft
        # modes keep their larger explicit caps in the router) and
        # context is 3 tight chunks, not 5 wide ones. Exact-answer
        # cache lives 30 min (corpus fingerprint invalidates on any
        # index change, so a stale SOP can never be served).
        self.ai_max_output_tokens = _ai_int(
            env, "AI_MAX_OUTPUT_TOKENS", 256, 64, 2048)
        self.ai_context_max_chars = _ai_int(
            env, "AI_CONTEXT_MAX_CHARS", 6000, 2000, 60000)
        self.ai_keep_alive = str(env.get(
            "AI_KEEP_ALIVE", "30m")).strip()[:16] or "30m"
        self.ai_cache_ttl_seconds = _ai_int(
            env, "AI_CACHE_TTL_SECONDS", 1800, 0, 86400)
        # Deterministic instant path (greeting / inspection list /
        # record lookup) bypasses LLM generation entirely.
        self.ai_fast_path = _is_truthy(env.get("AI_FAST_PATH", "1"))
        self.ai_max_concurrent = _ai_int(
            env, "AI_MAX_CONCURRENT", 1, 1, 16)
        self.ai_queue_timeout_seconds = _ai_float(
            env, "AI_QUEUE_TIMEOUT_SECONDS", 5, 0.0, 120.0)

    @property
    def environment(self) -> str:
        """Alias for ``app_env`` (ENVIRONMENT is the alias env var)."""
        return self.app_env

    @property
    def is_production(self) -> bool:
        return self.app_env in PRODUCTION_ENVIRONMENTS


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def ollama_url_is_loopback(url: str) -> bool:
    """True only for http(s) URLs whose host is loopback (blueprint:
    Ollama on 127.0.0.1:11434, never exposed on LAN/Internet)."""
    from urllib.parse import urlparse
    raw = str(url or "")
    if raw != raw.strip() or any(ord(c) < 32 for c in raw):
        return False
    try:
        parsed = urlparse(raw)
        port = parsed.port  # raises on :abc / out-of-range ports
    except Exception:
        return False
    # No userinfo (credentials must never ride to Ollama), no query or
    # fragment (the client appends /api/... paths verbatim).
    if parsed.username or parsed.password or parsed.query \
            or parsed.fragment:
        return False
    if port is not None and not (1 <= port <= 65535):
        return False
    return (parsed.scheme in ("http", "https")
            and (parsed.hostname or "").lower() in LOOPBACK_HOSTS)


def cors_origin_problems(origins) -> list:
    """Reasons ``origins`` is unsafe with credentialed CORS (FPA-QA-013).

    The API mounts CORSMiddleware with ``allow_credentials=True``; a
    ``*`` origin there reflects/allows any site to make credentialed
    cross-origin calls (and browsers reject the combination anyway,
    so it only ever signals a misconfiguration). Explicit origins
    are required in production.
    """
    problems = []
    if any(str(origin).strip() == "*" for origin in (origins or [])):
        problems.append(
            "CORS_ORIGINS must not contain '*' in production: the API "
            "allows credentialed CORS, so list the explicit web-portal "
            "origin(s) instead")
    for origin in origins or []:
        value = str(origin).strip()
        if value and value != "*" and not value.startswith(
                ("http://", "https://")):
            problems.append(
                "CORS_ORIGINS entries must be explicit http(s) origins")
            break
    if not origins:
        problems.append(
            "CORS_ORIGINS must list at least one explicit origin in "
            "production")
    return problems


def validate_production_settings(settings: Optional[Settings] = None) -> Settings:
    """Enforce production configuration safety; called from app startup.

    In production: raise ``RuntimeError`` (refusing to boot) if JWT_SECRET
    is missing/default/placeholder/<32 chars, if AUTO_CREATE_SCHEMA is
    enabled, or if SEED_DEMO_USERS is enabled (known-password demo
    accounts incl. Administrator must never exist in production,
    FPA-QA-002). Outside production: log a warning for a weak/default
    secret and return normally.
    """
    settings = settings if settings is not None else get_settings()
    if any(str(o).strip() == "*" for o in settings.cors_origins):
        # SEC-FPA-032: credentialed CORS + wildcard is never safe,
        # including a staging box someone copied a dev .env onto.
        raise RuntimeError(
            "Refusing to start: CORS_ORIGINS must not contain '*' "
            "(credentialed CORS); list explicit origin(s) instead.")
    problems = jwt_secret_problems(
        settings.jwt_secret,
        explicitly_set=settings.jwt_secret_explicitly_set)
    if settings.is_production:
        problems.extend(cors_origin_problems(settings.cors_origins))
        if settings.auto_create_schema:
            problems.append(
                "AUTO_CREATE_SCHEMA must not be enabled in production; "
                "schema is managed by Alembic only")
        if settings.seed_demo_users:
            problems.append(
                "SEED_DEMO_USERS must not be enabled in production; "
                "demo accounts have a known default password")
        # Bound token/body/login/report numerics: ACCESS_TOKEN_
        # MINUTES=999999, LOGIN_RATE_LIMIT=0 or a huge body cap
        # must refuse boot, not silently weaken the plant.
        for name in getattr(settings, "_malformed_numerics", []):
            problems.append(f"{name} is not a valid integer")
        _bounds = (
            ("ACCESS_TOKEN_MINUTES", settings.access_token_minutes, 1, 120),
            ("REFRESH_TOKEN_DAYS", settings.refresh_token_days, 1, 30),
            ("MAX_PHOTO_BYTES", settings.max_photo_bytes,
             1024, 50 * 1024 * 1024),
            ("MAX_REQUEST_BODY_BYTES", settings.max_request_body_bytes,
             64 * 1024, 64 * 1024 * 1024),
            ("MAX_SOP_UPLOAD_BODY_BYTES",
             settings.max_sop_upload_body_bytes,
             64 * 1024, 64 * 1024 * 1024),
            ("LOGIN_RATE_LIMIT", settings.login_rate_limit, 1, 1000),
            ("LOGIN_IP_RATE_LIMIT",
             getattr(settings, "login_ip_rate_limit", 100), 1, 10000),
            ("RATE_LIMIT_WINDOW_SECONDS",
             settings.rate_limit_window_seconds, 1, 3600),
            ("RATE_LIMIT_GLOBAL_PER_USER",
             settings.rate_limit_global_per_user, 1, 1_000_000),
            ("RATE_LIMIT_GLOBAL_PER_IP",
             settings.rate_limit_global_per_ip, 1, 1_000_000),
            ("REPORT_MAX_ROWS", settings.report_max_rows, 1, 100_000),
            ("REPORT_MAX_DATE_RANGE_DAYS",
             settings.report_max_date_range_days, 1, 3660),
            ("REPORT_MAX_SIZE_BYTES", settings.report_max_size_bytes,
             1024, 200 * 1024 * 1024),
        )
        for name, value, low, high in _bounds:
            if not isinstance(value, int) or isinstance(value, bool) \
                    or not low <= value <= high:
                problems.append(
                    f"{name} must be between {low} and {high} "
                    "in production")
        if settings.max_request_body_bytes < settings.max_photo_bytes:
            problems.append(
                "MAX_REQUEST_BODY_BYTES must be at least "
                "MAX_PHOTO_BYTES (photo uploads would always 413)")
        if getattr(settings, "ai_enabled", False):
            if not ollama_url_is_loopback(settings.ollama_base_url):
                problems.append(
                    "OLLAMA_BASE_URL must be loopback-only "
                    "(http://127.0.0.1:11434) when AI_ENABLED=1; "
                    "plant data must never leave the factory network")
            if getattr(settings, "ai_mock", False):
                problems.append(
                    "AI_MOCK must not be enabled in production; "
                    "mock answers are test fixtures, not plant evidence")
        if problems:
            raise RuntimeError(
                "Refusing to start in production (APP_ENV="
                f"{settings.app_env}): " + "; ".join(problems) + ". "
                "Set JWT_SECRET to a strong random value of at least "
                f"{MIN_JWT_SECRET_LENGTH} characters (e.g. "
                "`python -c \"import secrets; print(secrets.token_urlsafe(48))\"`) "
                "in the deployment environment/secret store, and unset "
                "AUTO_CREATE_SCHEMA and SEED_DEMO_USERS.")
    elif problems:
        logger.warning(
            "Insecure JWT configuration for APP_ENV=%s: %s. This is only "
            "acceptable for local development/tests; production startup "
            "will refuse to boot.", settings.app_env, "; ".join(problems))
    return settings


@lru_cache
def get_settings() -> Settings:
    return Settings()
