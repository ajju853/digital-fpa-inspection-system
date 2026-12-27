"""API rate limiting (audit finding 4).

In-memory sliding-window limiter enforced by ASGI middleware:

- Global buckets: per authenticated user (verified JWT ``sub``) and
  per client IP, applied to every ``/api/v1`` route except
  ``GET /health`` / ``GET /ready`` (and CORS preflight ``OPTIONS``).
- Stricter buckets for the expensive endpoints:
  ``POST /api/v1/reports/exports`` and bulk-import
  ``POST /api/v1/imports/{entity}/preview|commit`` (per user + per IP).
- Login keeps its own pre-existing per IP+username limiter
  (``LOGIN_RATE_LIMIT`` in routers_auth.py); it is unchanged and, being
  far stricter, still fires first for credential stuffing. The global
  per-IP bucket also covers login/refresh as defence in depth.
- Rejection is ``429`` in the standard error envelope with code
  ``RATE_LIMITED``, ``Retry-After`` header and
  ``details={bucket, limit, window_seconds, retry_after_seconds}``.
  Rejected requests are not recorded, so Retry-After stays accurate.
- Limits are env-configurable (see app/config.py); a limit <= 0
  disables that bucket.

LIMITATION (documented, deliberate): counters live in this process's
memory. They reset on restart and are NOT shared across uvicorn
workers / replicas, so the effective limit is per-process. A
multi-instance production deployment must move this to a shared
store (e.g. Redis) — no Redis is assumed or required for the
single-process demo/UAT deployment this targets.

Client IP (FPA-QA-009): the TCP peer (``request.client.host``) by
default. ``X-Forwarded-For`` / ``X-Real-IP`` are honoured ONLY when
the TCP peer is a configured trusted proxy (env ``TRUSTED_PROXIES``,
comma-separated IPs/CIDRs — e.g. the Docker nginx hop), because
otherwise any direct client could spoof its bucket key. Without
this, every user behind nginx collapsed into the proxy's single
per-IP bucket. With it, the client is the first untrusted address
walking the forwarded chain right-to-left. Do NOT also enable
uvicorn ``--proxy-headers`` with a wide ``--forwarded-allow-ips``:
that would rewrite ``request.client`` before this check and defeat
the trust boundary.
"""
import ipaddress
import math
import re
import threading
import time
from collections import deque

from starlette.requests import Request

from .config import get_settings
from .deps import error_response

_EXEMPT_PATHS = frozenset({"/api/v1/health", "/api/v1/ready"})
_BULK_IMPORT_RE = re.compile(r"^/api/v1/imports/[^/]+/(?:preview|commit)$")
_REPORT_EXPORTS_PATH = "/api/v1/reports/exports"
# Bound memory: sweep fully-expired keys once the table grows past this.
_MAX_TRACKED_KEYS = 10_000


class SlidingWindowLimiter:
    """Thread-safe sliding-window counter keyed by bucket name."""

    def __init__(self):
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def acquire(self, buckets, window_seconds, now=None):
        """Atomically check+record one hit against every bucket.

        ``buckets`` is a list of ``(name, key, limit)``; limits <= 0 are
        disabled and skipped. Returns ``(True, None)`` when recorded,
        or ``(False, {bucket, limit, retry_after_seconds})`` for the
        first exceeded bucket, recording nothing.
        """
        now = time.monotonic() if now is None else now
        window = max(1, int(window_seconds))
        active = [(name, key, int(limit)) for name, key, limit in buckets
                  if limit and int(limit) > 0]
        if not active:
            return True, None
        with self._lock:
            if len(self._hits) > _MAX_TRACKED_KEYS:
                self._sweep(now, window)
            for name, key, limit in active:
                hits = self._hits.get(key)
                if hits is None:
                    continue
                self._prune(hits, now, window)
                if len(hits) >= limit:
                    retry_after = max(1, math.ceil(hits[0] + window - now))
                    return False, {"bucket": name, "limit": limit,
                                   "retry_after_seconds": retry_after}
            for _name, key, _limit in active:
                self._hits.setdefault(key, deque()).append(now)
            return True, None

    @staticmethod
    def _prune(hits: deque, now: float, window: int) -> None:
        cutoff = now - window
        while hits and hits[0] <= cutoff:
            hits.popleft()

    def _sweep(self, now: float, window: int) -> None:
        expired = []
        for key, hits in self._hits.items():
            self._prune(hits, now, window)
            if not hits:
                expired.append(key)
        for key in expired:
            del self._hits[key]


# Process-wide instance used by the middleware (see module docstring).
limiter = SlidingWindowLimiter()

# DEF-009: buckets that live outside this module (the login-attempt
# limiter in routers_auth, which imports client_ip from here — a
# direct import back would be circular) register a clear callback so
# reset_rate_limits() really clears *all* rate-limit state.
_reset_callbacks: list = []


def register_rate_limit_reset(callback) -> None:
    """Register an extra bucket-clearing callback for
    reset_rate_limits(). Idempotent per callback object."""
    if callback not in _reset_callbacks:
        _reset_callbacks.append(callback)


def reset_rate_limits() -> None:
    """Clear all buckets (tests / operator tooling), including the
    login-attempt buckets registered by routers_auth (DEF-009)."""
    limiter.reset()
    for callback in list(_reset_callbacks):
        callback()


def _jwt_subject(request: Request):
    """Verified access-token subject, or None.

    The signature is verified (not just decoded) so a forged ``sub``
    cannot evade its own bucket or poison another user's.
    """
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    try:
        from .security import decode_access_token
        payload = decode_access_token(token.strip())
    except Exception:
        return None
    if payload.get("type") != "access" or not payload.get("sub"):
        return None
    return str(payload["sub"])


def _trusted_networks(settings) -> list:
    networks = []
    for entry in getattr(settings, "trusted_proxies", None) or []:
        try:
            networks.append(ipaddress.ip_network(
                str(entry).strip(), strict=False))
        except ValueError:
            continue  # malformed config entry: trust nothing extra
    return networks


def _is_trusted(address: str, networks) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def client_ip(request: Request, settings=None) -> str:
    """Real client IP for rate-limit keying / audit (FPA-QA-009).

    Forwarded headers count only when the immediate TCP peer is a
    configured trusted proxy; the client is then the first untrusted
    hop walking ``X-Forwarded-For`` right-to-left (entries a client
    prepended itself sit left of the real client and are ignored).
    ``X-Real-IP`` is the fallback when no XFF is present. Anything
    malformed falls back to the TCP peer — never to a spoofed value.
    """
    peer = request.client.host if request.client else "unknown"
    if settings is None:
        settings = get_settings()
    networks = _trusted_networks(settings)
    if not networks or not _is_trusted(peer, networks):
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    chain = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    if chain:
        for hop in reversed(chain):
            try:
                ipaddress.ip_address(hop)
            except ValueError:
                return peer
            if not _is_trusted(hop, networks):
                return hop
        return chain[0]  # every hop trusted: leftmost is the client
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        try:
            ipaddress.ip_address(real_ip)
        except ValueError:
            return peer
        return real_ip
    return peer


def buckets_for(request: Request, settings) -> list:
    """(name, key, limit) buckets that apply to this request."""
    ip = client_ip(request, settings)
    subject = _jwt_subject(request)
    buckets = [("global_ip", f"global:ip:{ip}",
                settings.rate_limit_global_per_ip)]
    if subject:
        buckets.append(("global_user", f"global:user:{subject}",
                        settings.rate_limit_global_per_user))
    if request.method == "POST" and request.url.path == _REPORT_EXPORTS_PATH:
        buckets.append(("report_exports_ip", f"report:ip:{ip}",
                        settings.rate_limit_report_exports_per_ip))
        if subject:
            buckets.append(("report_exports_user",
                            f"report:user:{subject}",
                            settings.rate_limit_report_exports_per_user))
    elif request.method == "POST" and _BULK_IMPORT_RE.match(request.url.path):
        buckets.append(("bulk_import_ip", f"bulk:ip:{ip}",
                        settings.rate_limit_bulk_import_per_ip))
        if subject:
            buckets.append(("bulk_import_user", f"bulk:user:{subject}",
                            settings.rate_limit_bulk_import_per_user))
    return buckets


class RateLimitMiddleware:
    """Pure-ASGI middleware; registered inside the request-context
    middleware in main.py so 429s carry X-Request-Id + security headers
    and the standard error envelope."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        path = request.url.path
        if (request.method == "OPTIONS" or path in _EXEMPT_PATHS
                or not path.startswith("/api/v1/")):
            await self.app(scope, receive, send)
            return
        settings = get_settings()
        allowed, rejection = limiter.acquire(
            buckets_for(request, settings),
            settings.rate_limit_window_seconds)
        if allowed:
            await self.app(scope, receive, send)
            return
        details = {"bucket": rejection["bucket"],
                   "limit": rejection["limit"],
                   "window_seconds": max(
                       1, int(settings.rate_limit_window_seconds)),
                   "retry_after_seconds": rejection["retry_after_seconds"]}
        response = error_response(
            request, 429, "RATE_LIMITED",
            "Too many requests; retry after "
            f"{rejection['retry_after_seconds']} seconds", details)
        response.headers["Retry-After"] = str(
            rejection["retry_after_seconds"])
        await response(scope, receive, send)
