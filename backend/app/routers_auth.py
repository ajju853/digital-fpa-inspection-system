import hashlib
import logging
import os
import secrets
import threading
import uuid
from contextlib import contextmanager
from datetime import timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import (ApiError, get_current_user, get_current_user_optional,
                   require_permission)
from .security import (create_access_token, escape_like, hash_password,
                       hash_token, new_refresh_token, password_policy_error,
                       verify_password)
from .email_delivery import send_password_reset_email
from .rate_limit import client_ip, register_rate_limit_reset
from .serializers import user_out
from .services import audit, notify_role, utcnow

router = APIRouter(tags=["auth"])
settings = get_settings()
_DUMMY_HASH = hash_password("timing-equalization-dummy")

# Argon2 concurrency bound (load-test fix): every verify/hash runs
# Argon2id at ~64MiB with parallelism 4, and unauthenticated
# unknown-user / locked-account logins deliberately pay a full dummy
# verify for timing equalization — so unbounded verify concurrency
# is an unauthenticated OOM lever (25 concurrent logins killed the
# server in load testing). A bounded semaphore caps simultaneous
# password work (default 4 ≈ 256MiB worst case); excess requests
# wait briefly (default 2s) and then shed with the standard 429
# envelope instead of piling into memory. Hashing parameters and
# the dummy-verify timing equalization are unchanged. Hashing goes
# through the same gate: it allocates the same memory, and a
# verify-then-hash flow (change/reset password) must not re-open
# the bound in its second half.
_password_work_gate = threading.BoundedSemaphore(
    max(1, int(getattr(settings, "password_verify_max_concurrent", 4))))


@contextmanager
def _password_work_slot():
    wait = float(getattr(settings, "password_verify_wait_seconds", 2))
    if not _password_work_gate.acquire(timeout=max(0.0, wait)):
        raise ApiError(
            429, "RATE_LIMITED",
            "Server busy verifying credentials; retry later",
            {"reason": "password_verify_capacity",
             "retry_after_seconds": 1})
    try:
        yield
    finally:
        _password_work_gate.release()


def _bounded_verify_password(password: str, password_hash: str) -> bool:
    with _password_work_slot():
        return verify_password(password, password_hash)


def _bounded_hash_password(password: str) -> str:
    with _password_work_slot():
        return hash_password(password)


_login_attempts: dict[str, list] = {}
# Per-IP login bucket: keyed "ip-only:<ip>" in the SAME dict, in
# addition to the IP+username bucket — rotating usernames
# (credential stuffing) never tripped the per-username key. One
# store for both buckets: the check-only gate, the failure
# recorder and the record-one-attempt wrappers below all read /
# write these keys, so no path can double-count an attempt.
_login_attempts_lock = threading.Lock()
_LOGIN_WINDOW_SECONDS = 60
# Bound login-limiter memory (FPA-QA-009): keys are ip:username, so
# credential stuffing with rotating usernames/IPs grew this dict
# forever. Expired keys are swept once it passes this size, and the
# stalest keys are evicted if a flood still exceeds it.
_MAX_LOGIN_ATTEMPT_KEYS = 10_000


def _clear_login_attempts() -> None:
    with _login_attempts_lock:
        _login_attempts.clear()


# DEF-009: reset_rate_limits() must clear these buckets too, not only
# the middleware limiter in app.rate_limit.
register_rate_limit_reset(_clear_login_attempts)

# Change-password guessing: a stolen access token must not become an
# unthrottled current-password oracle (the global bucket allows
# 2400/min/user). Same bounded in-memory sliding window as login,
# keyed per user+IP; env-tunable like the reset limiter.
_change_password_attempts: dict[str, list] = {}
_change_password_attempts_lock = threading.Lock()


def _clear_change_password_attempts() -> None:
    with _change_password_attempts_lock:
        _change_password_attempts.clear()


register_rate_limit_reset(_clear_change_password_attempts)


def _change_password_rate_limited(key: str, now) -> bool:
    limit = int(os.environ.get("CHANGE_PASSWORD_RATE_LIMIT", "10"))
    if limit <= 0:
        return False
    with _change_password_attempts_lock:
        attempts = [t for t in _change_password_attempts.get(key, [])
                    if (now - t).total_seconds() < _LOGIN_WINDOW_SECONDS]
        if len(attempts) >= limit:
            _change_password_attempts[key] = attempts
            return True
        attempts.append(now)
        _change_password_attempts[key] = attempts
        if len(_change_password_attempts) > _MAX_LOGIN_ATTEMPT_KEYS:
            for k in [k for k, ts in _change_password_attempts.items()
                      if not ts or (now - ts[-1]).total_seconds()
                      >= _LOGIN_WINDOW_SECONDS]:
                del _change_password_attempts[k]
        return False


def _login_bucket_prune(now, store=None) -> None:
    """Bounded-memory sweep (FPA-QA-009): expired keys first, then
    stalest, once ``store`` passes _MAX_LOGIN_ATTEMPT_KEYS."""
    if store is None:
        store = _login_attempts
    if len(store) > _MAX_LOGIN_ATTEMPT_KEYS:
        expired = [k for k, ts in store.items()
                   if not ts or (now - ts[-1]).total_seconds()
                   >= _LOGIN_WINDOW_SECONDS]
        for k in expired:
            del store[k]
        if len(store) > _MAX_LOGIN_ATTEMPT_KEYS:
            stalest = sorted(store, key=lambda k: store[k][-1])
            for k in stalest[:len(store) - _MAX_LOGIN_ATTEMPT_KEYS]:
                del store[k]


def _login_failures_in_window(key: str, now) -> list:
    return [t for t in _login_attempts.get(key, [])
            if (now - t).total_seconds() < _LOGIN_WINDOW_SECONDS]


def _effective_login_ip_limit() -> int:
    """Per-IP failure limit honouring BOTH setting names.

    407 added settings.login_ip_rate_limit (LOGIN_IP_RATE_LIMIT);
    the load-test fix added settings.login_rate_limit_per_ip
    (LOGIN_RATE_LIMIT_PER_IP), both default 100. Whichever config
    resolution keeps, the stricter positive value wins, so neither
    side's cap is silently weakened; the bucket is disabled only
    when every present setting is <= 0. No setting present at all
    falls back to the shared default of 100."""
    values = [int(getattr(settings, name))
              for name in ("login_ip_rate_limit",
                           "login_rate_limit_per_ip")
              if hasattr(settings, name)]
    positives = [v for v in values if v > 0]
    if positives:
        return min(positives)
    return 0 if values else 100


def _login_limited(user_key: str, ip_key: str, now) -> bool:
    """Check-only: True when the per-user OR the independent
    per-IP failure bucket is full. Successful logins are never
    counted (previously every attempt counted, so a busy shared
    tablet locked out legitimate users). Failures are recorded
    once, by _record_login_failure, after the credential check —
    so this gate must not also record (no double-count)."""
    with _login_attempts_lock:
        user_hits = _login_failures_in_window(user_key, now)
        ip_hits = _login_failures_in_window(ip_key, now)
        _login_attempts[user_key] = user_hits
        _login_attempts[ip_key] = ip_hits
        ip_limit = _effective_login_ip_limit()
        return (len(user_hits) >= settings.login_rate_limit
                or (ip_limit > 0 and len(ip_hits) >= ip_limit))


def _record_login_failure(user_key: str, ip_key: str, now) -> None:
    """Record ONE failed login in both buckets (per IP+username
    and per IP alone, the latter catching rotating-username
    credential stuffing). Called exactly once per failed login."""
    with _login_attempts_lock:
        for key in (user_key, ip_key):
            hits = _login_failures_in_window(key, now)
            hits.append(now)
            _login_attempts[key] = hits
        _login_bucket_prune(now)


def _clear_login_bucket(user_key: str) -> None:
    """Success clears the per-user bucket (not the per-IP one: an
    attacker with one valid account must not reset the stuffing
    bucket for the whole IP)."""
    with _login_attempts_lock:
        _login_attempts.pop(user_key, None)


def _login_bucket_limited(store: dict, key: str, now, limit: int) -> bool:
    """Record one attempt in ``store``; True when ``limit`` is hit.

    Caller holds _login_attempts_lock. Bounded-memory sweep as
    before (FPA-QA-009): expired keys first, then stalest. Used by
    the record-one-attempt wrappers below; login() itself uses the
    check-only _login_limited + _record_login_failure pair so
    successes are not counted and failures count exactly once."""
    attempts = [t for t in store.get(key, [])
                if (now - t).total_seconds() < _LOGIN_WINDOW_SECONDS]
    if len(attempts) >= limit:
        store[key] = attempts
        return True
    attempts.append(now)
    store[key] = attempts
    _login_bucket_prune(now, store)
    return False


def _login_rate_limited(key: str, now) -> bool:
    """Record one login failure; True when the IP+username limit
    (settings.login_rate_limit per minute) is hit."""
    with _login_attempts_lock:
        return _login_bucket_limited(
            _login_attempts, key, now, settings.login_rate_limit)


def _login_ip_rate_limited(ip: str, now) -> bool:
    """Record one login failure against the per-IP bucket
    (effective limit from _effective_login_ip_limit, default
    100/min — NAT-aware). Catches rotating-username credential
    stuffing that the IP+username bucket cannot see. Limit <= 0
    disables. Records into the same "ip-only:<ip>" bucket the
    login gate checks; login() does not call this (it records via
    _record_login_failure), so an attempt is never counted twice.
    """
    limit = _effective_login_ip_limit()
    if limit <= 0:
        return False
    with _login_attempts_lock:
        return _login_bucket_limited(
            _login_attempts, f"ip-only:{ip}", now, limit)


def _revoke_access_tokens(db: Session, *, family_id=None, user_id=None,
                          jti=None) -> None:
    """Denylist live access-token jtis (FPA-QA-005).

    Exactly one selector: a refresh-token family (logout / reuse),
    a whole user (password change/reset), or a single jti.
    """
    now = utcnow()
    query = db.query(models.IssuedAccessToken).filter(
        models.IssuedAccessToken.revoked_at.is_(None))
    if family_id is not None:
        query = query.filter_by(family_id=family_id)
    elif user_id is not None:
        query = query.filter_by(user_id=user_id)
    elif jti is not None:
        query = query.filter_by(jti=str(jti))
    else:  # pragma: no cover - programming error guard
        raise ValueError("one selector is required")
    query.update({"revoked_at": now}, synchronize_session=False)
    # Expiry cleanup: expired rows can never authenticate again, so
    # the registry only holds live/recently-revoked jtis.
    db.query(models.IssuedAccessToken).filter(
        models.IssuedAccessToken.expires_at < now).delete(
        synchronize_session=False)


def _revoke_all_sessions(db: Session, user: models.User) -> None:
    """Kill every session of ``user`` permanently.

    Revokes all refresh-token families, denylists live access-token
    jtis, and bumps token_version so even an access token whose jti
    row was already cleaned up stays rejected. Used on password
    change/reset and on deactivation — without the token_version bump
    a deactivated-then-reactivated account's old access token (and,
    via PATCH deactivation, its refresh token) came back to life.
    Caller commits."""
    db.query(models.RefreshToken).filter_by(user_id=user.id).update(
        {"revoked_at": utcnow()})
    # Outstanding reset links must not survive a password change,
    # deactivation, or email change (old mailbox possession is not
    # proof of identity after the credential/contact changes).
    db.query(models.PasswordResetToken).filter_by(
        user_id=user.id, used_at=None).update({"used_at": utcnow()})
    _revoke_access_tokens(db, user_id=user.id)
    user.token_version = int(user.token_version or 0) + 1


def _issue_tokens(db: Session, user: models.User, family_id=None, device_info=None, ip=None):
    raw, token_hash = new_refresh_token()
    rt = models.RefreshToken(
        user_id=user.id, family_id=family_id or uuid.uuid4(), token_hash=token_hash,
        expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        device_info=device_info, ip_address=ip)
    db.add(rt)
    db.flush()
    # Register the access jti (FPA-QA-005) so logout/password change
    # can denylist it; deps.get_current_user checks revoked_at.
    jti = uuid.uuid4()
    db.add(models.IssuedAccessToken(
        jti=str(jti), user_id=user.id, family_id=rt.family_id,
        expires_at=utcnow() + timedelta(
            minutes=settings.access_token_minutes)))
    db.query(models.IssuedAccessToken).filter(
        models.IssuedAccessToken.expires_at < utcnow()).delete(
        synchronize_session=False)
    access = create_access_token(user.id, [r.code for r in user.roles],
                                 token_version=user.token_version, jti=jti)
    return {"access_token": access, "token_type": "bearer",
            "expires_in": settings.access_token_minutes * 60,
            "refresh_token": raw, "user": user_out(user)}, rt


@router.post("/auth/login", response_model=schemas.TokenResponse)
def login(body: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    # Real client IP behind a configured trusted proxy (FPA-QA-009);
    # forwarded headers from untrusted peers are ignored.
    ip = client_ip(request, settings)
    key = f"{ip}:{body.username.lower()}"
    ip_key = f"ip-only:{ip}"
    now = utcnow()
    # Check-only failure buckets (per IP+username and per IP):
    # successes never count, each failure is recorded exactly
    # once below via _record_login_failure.
    if _login_limited(key, ip_key, now):
        raise ApiError(429, "RATE_LIMITED", "Too many login attempts; retry later")

    # Case-insensitive like username uniqueness (create) and the
    # forgot-password lookup: "Admin" must log in as "admin".
    user = (db.query(models.User)
            .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
            .filter(func.lower(models.User.username)
                    == body.username.lower()).first())
    if not user or not user.is_active:
        _bounded_verify_password(body.password, _DUMMY_HASH)  # timing equalization
        # SEC-FPA-018: failed attempts against unknown/inactive
        # accounts are audited too (actor unknown; attempted username
        # recorded for credential-stuffing visibility).
        audit(db, None, "AUTH_LOGIN_FAILED", "user",
              user.id if user else None, ip=ip,
              after={"username": body.username[:64],
                     "reason": "unknown_or_inactive"})
        db.commit()
        _record_login_failure(key, ip_key, now)
        raise ApiError(401, "UNAUTHENTICATED", "Invalid username or password")
    locked_until = user.locked_until.replace(tzinfo=timezone.utc) if user.locked_until and user.locked_until.tzinfo is None else user.locked_until
    if locked_until and locked_until > now:
        # SEC-FPA-023: identical generic message as bad credentials —
        # "Account locked" confirmed the username exists and was
        # lockable (enumeration oracle). Verify against the dummy hash
        # so timing does not leak it either; audit the attempt.
        _bounded_verify_password(body.password, _DUMMY_HASH)
        audit(db, user, "AUTH_LOGIN_LOCKED", "user", user.id, ip=ip)
        db.commit()
        _record_login_failure(key, ip_key, now)
        raise ApiError(401, "UNAUTHENTICATED", "Invalid username or password")
    if not _bounded_verify_password(body.password, user.password_hash):
        # Atomic increment: concurrent failures each read the same
        # ORM value and overwrote each other (+= 1 lost updates), so
        # parallel guessing never reached the lockout threshold.
        # The verify itself runs under the Argon2 concurrency gate
        # (429 shed when saturated) like every other password op.
        db.query(models.User).filter_by(id=user.id).update(
            {"failed_login_count":
             models.User.failed_login_count + 1},
            synchronize_session=False)
        db.expire(user, ["failed_login_count"])
        fresh_count = int(user.failed_login_count or 0)
        threshold_row = db.query(models.ApplicationSetting).filter_by(key="auth.lockout_threshold").first()
        raw_threshold = threshold_row.value if threshold_row else 5
        threshold = (raw_threshold if isinstance(raw_threshold, int)
                     and not isinstance(raw_threshold, bool)
                     and 3 <= raw_threshold <= 10 else 5)
        if fresh_count >= threshold:
            minutes_row = db.query(models.ApplicationSetting).filter_by(key="auth.lockout_minutes").first()
            raw_minutes = minutes_row.value if minutes_row else 15
            minutes = (raw_minutes if isinstance(raw_minutes, int)
                       and not isinstance(raw_minutes, bool)
                       and 5 <= raw_minutes <= 1440 else 15)
            # Conditional claim: only the failure that still sees
            # count >= threshold locks + resets; a concurrent
            # success resetting the count is not clobbered.
            db.query(models.User).filter(
                models.User.id == user.id,
                models.User.failed_login_count >= threshold).update(
                {"locked_until": now + timedelta(minutes=minutes),
                 "failed_login_count": 0},
                synchronize_session=False)
            db.expire(user, ["locked_until", "failed_login_count"])
        audit(db, user, "AUTH_LOGIN_FAILED", "user", user.id, ip=ip)
        db.commit()
        _record_login_failure(key, ip_key, now)
        raise ApiError(401, "UNAUTHENTICATED", "Invalid username or password")
    _clear_login_bucket(key)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if settings.is_production and password_policy_error(
            body.password, username=user.username):
        # SEC-FPA-005 migration: a pre-policy password still logs in
        # once in production, but must be replaced before any data
        # route opens (deps PASSWORD_CHANGE_REQUIRED gate).
        user.must_change_password = True
    tokens, _ = _issue_tokens(db, user, device_info=body.device_id, ip=ip)
    audit(db, user, "AUTH_LOGIN", "user", user.id, ip=ip)
    db.commit()
    return tokens


@router.post("/auth/refresh", response_model=schemas.TokenResponse)
def refresh(body: schemas.RefreshRequest, request: Request, db: Session = Depends(get_db)):
    rt = db.query(models.RefreshToken).filter_by(token_hash=hash_token(body.refresh_token)).first()
    if not rt:
        raise ApiError(401, "UNAUTHENTICATED", "Invalid refresh token")
    if rt.rotated_at or rt.revoked_at:
        _reject_refresh_reuse(db, rt)
    expires_at = rt.expires_at.replace(tzinfo=timezone.utc) if rt.expires_at.tzinfo is None else rt.expires_at
    if expires_at < utcnow():
        raise ApiError(401, "TOKEN_EXPIRED", "Refresh token expired")
    user = (db.query(models.User)
            .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
            .filter(models.User.id == rt.user_id).first())
    if not user or not user.is_active:
        raise ApiError(401, "UNAUTHENTICATED", "User inactive")
    # Claim the rotation atomically: two concurrent refreshes with the
    # same token both passed the read check above, and without this
    # conditional update both would mint fresh families, defeating
    # reuse detection. The loser matches zero rows and is treated as
    # token reuse (whole family revoked), same as a sequential replay.
    rotated_at = utcnow()
    claimed = (db.query(models.RefreshToken)
               .filter(models.RefreshToken.id == rt.id,
                       models.RefreshToken.rotated_at.is_(None),
                       models.RefreshToken.revoked_at.is_(None))
               .update({"rotated_at": rotated_at},
                       synchronize_session=False))
    if claimed != 1:
        db.rollback()
        rt = db.query(models.RefreshToken).filter_by(id=rt.id).first()
        _reject_refresh_reuse(db, rt)
    tokens, new_rt = _issue_tokens(db, user, family_id=rt.family_id)
    rt.rotated_at = rotated_at
    rt.replaced_by_id = new_rt.id
    db.commit()
    return tokens


def _reject_refresh_reuse(db: Session, rt: models.RefreshToken):
    """Reuse of a rotated/revoked token: revoke whole family (LLD §4.1)."""
    db.query(models.RefreshToken).filter_by(family_id=rt.family_id).update(
        {"revoked_at": utcnow()})
    _revoke_access_tokens(db, family_id=rt.family_id)
    audit(db, None, "AUTH_TOKEN_REUSE", "user", rt.user_id)
    db.commit()
    raise ApiError(401, "TOKEN_REUSE_DETECTED",
                   "Refresh token reuse detected; session revoked")


@router.post("/auth/logout", response_model=schemas.MessageOut)
def logout(body: schemas.RefreshRequest, request: Request,
           user: models.User | None = Depends(get_current_user_optional),
           db: Session = Depends(get_db)):
    """Revoke the refresh-token family (FPA-QA-004).

    A valid access token scopes revocation to that user's own family
    (presenting another user's refresh token revokes nobody). With no
    valid access token — e.g. it expired while the web tab sat open —
    possession of the refresh token itself authorizes revoking its
    family, exactly as it would authorize /auth/refresh; revocation is
    the safe direction. Previously the expired-access 401 was swallowed
    by clients and the family stayed alive after apparent logout."""
    rt = db.query(models.RefreshToken).filter_by(token_hash=hash_token(body.refresh_token)).first()
    actor = user
    if rt and (user is None or rt.user_id == user.id):
        db.query(models.RefreshToken).filter_by(family_id=rt.family_id).update(
            {"revoked_at": utcnow()})
        # The family's live access tokens die now too (FPA-QA-005),
        # not at their 15-minute expiry; other sessions unaffected.
        _revoke_access_tokens(db, family_id=rt.family_id)
        if actor is None:
            actor = db.query(models.User).filter_by(id=rt.user_id).first()
    # The presented access token itself dies too, even when the
    # refresh token matched no family (garbage/rotated value from a
    # stale client): "Logged out" must not leave a live bearer token
    # behind on a shared tablet. access_jti is only set after the
    # signature/claims verified in deps, so this can only ever revoke
    # the caller's own token — another user's family stays untouched.
    presented_jti = getattr(request.state, "access_jti", None)
    if presented_jti:
        _revoke_access_tokens(db, jti=presented_jti)
    if actor is not None:
        audit(db, actor, "AUTH_LOGOUT", "user", actor.id)
    db.commit()
    return {"message": "Logged out"}


@router.get("/auth/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(get_current_user)):
    return user_out(user)


@router.post("/auth/change-password", response_model=schemas.MessageOut)
def change_password(body: schemas.ChangePasswordRequest, request: Request,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if _change_password_rate_limited(
            f"{client_ip(request, settings)}:{user.id}", utcnow()):
        raise ApiError(429, "RATE_LIMITED",
                       "Too many password change attempts; retry later")
    if not _bounded_verify_password(body.current_password, user.password_hash):
        audit(db, user, "AUTH_PASSWORD_CHANGE_FAILED", "user", user.id)
        db.commit()
        raise ApiError(422, "VALIDATION_ERROR", "Current password incorrect",
                       {"fields": {"current_password": ["incorrect"]}})
    if body.new_password == body.current_password:
        # Otherwise must_change_password could be cleared by "changing"
        # to the same admin-known temporary password, leaving it valid.
        raise ApiError(422, "VALIDATION_ERROR",
                       "New password must differ from the current password",
                       {"fields": {"new_password": ["must differ from current password"]}})
    policy_error = password_policy_error(body.new_password,
                                         username=user.username)
    if policy_error:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"New password {policy_error}",
                       {"fields": {"new_password": [policy_error]}})
    user.password_hash = _bounded_hash_password(body.new_password)
    user.must_change_password = False
    _revoke_all_sessions(db, user)
    audit(db, user, "AUTH_PASSWORD_CHANGED", "user", user.id)
    db.commit()
    return {"message": "Password changed; please log in again"}


# ---------------- Password reset (FPA-QA-016) ----------------
# No user enumeration: /auth/forgot-password returns the identical
# generic response whether or not the email belongs to an active
# account, whether mail delivery is configured, and whether sending
# fails. Tokens are single-use, expiring, stored only as SHA-256
# hashes. Rate limited per IP + per email-hash (env-tunable, in-memory
# per process like the login limiter; global middleware also applies).
logger = logging.getLogger("fpa.auth")
_reset_attempts: dict[str, list] = {}
_reset_attempts_lock = threading.Lock()
_GENERIC_RESET_RESPONSE = {
    "message": "If an account exists for that email, a password reset "
               "token has been sent."}


def _reset_rate_limited(key: str, limit: int) -> bool:
    now = utcnow()
    with _reset_attempts_lock:
        attempts = [t for t in _reset_attempts.get(key, [])
                    if (now - t).total_seconds() < 3600]
        if len(attempts) >= limit:
            _reset_attempts[key] = attempts
            return True
        attempts.append(now)
        _reset_attempts[key] = attempts
        if len(_reset_attempts) > _MAX_LOGIN_ATTEMPT_KEYS:
            # Same bounded-memory sweep as the login limiter
            # (FPA-QA-009), incl. evicting the stalest keys when a
            # flood of distinct IPs/emails is still inside the window.
            for k in [k for k, ts in _reset_attempts.items()
                      if not ts or (now - ts[-1]).total_seconds() >= 3600]:
                del _reset_attempts[k]
            if len(_reset_attempts) > _MAX_LOGIN_ATTEMPT_KEYS:
                stalest = sorted(_reset_attempts,
                                 key=lambda k: _reset_attempts[k][-1])
                for k in stalest[:len(_reset_attempts)
                                 - _MAX_LOGIN_ATTEMPT_KEYS]:
                    del _reset_attempts[k]
        return False


@router.post("/auth/forgot-password", response_model=schemas.MessageOut)
def forgot_password(body: schemas.ForgotPasswordRequest, request: Request,
                    db: Session = Depends(get_db)):
    ip = client_ip(request, settings)
    email = body.email.strip().lower()
    email_key = hashlib.sha256(email.encode()).hexdigest()[:16]
    per_ip = int(os.environ.get("PASSWORD_RESET_RATE_LIMIT_PER_IP", "10"))
    per_email = int(os.environ.get("PASSWORD_RESET_RATE_LIMIT_PER_EMAIL", "5"))
    if (_reset_rate_limited(f"ip:{ip}", per_ip)
            or _reset_rate_limited(f"email:{email_key}", per_email)):
        raise ApiError(429, "RATE_LIMITED",
                       "Too many password reset requests; retry later")
    # Exact case-insensitive match (ilike would treat %/_ in the
    # supplied address as wildcards and could match another account).
    from sqlalchemy import func as _func
    user = (db.query(models.User)
            .filter(_func.lower(models.User.email) == email,
                    models.User.is_active.is_(True)).first())
    if user:
        # A fresh request invalidates every earlier unused token.
        db.query(models.PasswordResetToken).filter_by(
            user_id=user.id, used_at=None).update({"used_at": utcnow()})
        raw = secrets.token_urlsafe(32)
        ttl = int(os.environ.get("PASSWORD_RESET_TOKEN_TTL_MINUTES", "30"))
        db.add(models.PasswordResetToken(
            user_id=user.id, token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=ttl), requested_ip=ip))
        audit(db, user, "AUTH_PASSWORD_RESET_REQUESTED", "user", user.id, ip=ip)
        db.commit()
        try:
            mode = send_password_reset_email(user.email, raw)
            if mode == "not_configured":
                logger.error("Password reset email not sent for user %s: "
                             "SMTP not configured in production", user.id)
        except Exception:
            # Delivery failure must not change the response (enumeration
            # / oracle); token stays valid if the user retries.
            logger.exception("Password reset email delivery failed")
    return dict(_GENERIC_RESET_RESPONSE)


@router.post("/auth/reset-password", response_model=schemas.MessageOut)
def reset_password(body: schemas.ResetPasswordRequest, request: Request,
                   db: Session = Depends(get_db)):
    ip = client_ip(request, settings)
    per_ip = int(os.environ.get("PASSWORD_RESET_RATE_LIMIT_PER_IP", "10"))
    if _reset_rate_limited(f"reset-ip:{ip}", per_ip * 3):
        raise ApiError(429, "RATE_LIMITED",
                       "Too many password reset attempts; retry later")
    row = (db.query(models.PasswordResetToken)
           .filter_by(token_hash=hash_token(body.token.strip())).first())
    expires_at = None
    if row:
        expires_at = (row.expires_at.replace(tzinfo=timezone.utc)
                      if row.expires_at.tzinfo is None else row.expires_at)
    if not row or row.used_at is not None or expires_at < utcnow():
        # One generic error for unknown / used / expired: no oracle.
        raise ApiError(422, "VALIDATION_ERROR",
                       "Reset token is invalid or has expired; "
                       "request a new one",
                       {"fields": {"token": ["invalid or expired"]}})
    user = db.query(models.User).filter(models.User.id == row.user_id).first()
    if not user or not user.is_active:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Reset token is invalid or has expired; "
                       "request a new one",
                       {"fields": {"token": ["invalid or expired"]}})
    policy_error = password_policy_error(body.new_password,
                                         username=user.username)
    if policy_error:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"New password {policy_error}",
                       {"fields": {"new_password": [policy_error]}})
    if _bounded_verify_password(body.new_password, user.password_hash):
        # Same rule as change-password: resetting to the current
        # password must not clear must_change_password while leaving
        # the admin-known temporary password valid. The token is NOT
        # consumed, so the user can retry with a different password.
        raise ApiError(422, "VALIDATION_ERROR",
                       "New password must differ from the current password",
                       {"fields": {"new_password": ["must differ from current password"]}})
    now = utcnow()
    # Claim the token atomically (same pattern as refresh rotation):
    # two concurrent resets presenting the same token both passed the
    # used_at read check above, and without this conditional update
    # both would set a password (last writer wins, both report
    # success) — a single-use token must be single-use under races.
    claimed = (db.query(models.PasswordResetToken)
               .filter(models.PasswordResetToken.id == row.id,
                       models.PasswordResetToken.used_at.is_(None))
               .update({"used_at": now}, synchronize_session=False))
    if claimed != 1:
        db.rollback()
        raise ApiError(422, "VALIDATION_ERROR",
                       "Reset token is invalid or has expired; "
                       "request a new one",
                       {"fields": {"token": ["invalid or expired"]}})
    row.used_at = now
    # Any other outstanding tokens for this user die with this reset.
    db.query(models.PasswordResetToken).filter_by(
        user_id=user.id, used_at=None).update({"used_at": now})
    user.password_hash = _bounded_hash_password(body.new_password)
    user.must_change_password = False
    user.failed_login_count = 0
    user.locked_until = None
    # Revoke every session: all refresh-token families + all access
    # tokens (token_version bump, checked in deps.get_current_user).
    _revoke_all_sessions(db, user)
    audit(db, user, "AUTH_PASSWORD_RESET_COMPLETED", "user", user.id, ip=ip)
    db.commit()
    return {"message": "Password reset complete; please log in again"}


# ---------------- Users / roles ----------------
@router.get("/users", response_model=schemas.PageOut)
def list_users(page: int = Query(1, ge=1, le=100000), page_size: int = Query(25, ge=1, le=200),
               q: str | None = None,
               user: models.User = Depends(require_permission("users:read")),
               db: Session = Depends(get_db)):
    query = db.query(models.User).options(
        joinedload(models.User.roles).joinedload(models.Role.permissions))
    if q:
        like = f"%{escape_like(q)}%"
        query = query.filter((models.User.username.ilike(like, escape="\\")) |
                             (models.User.full_name.ilike(like, escape="\\")))
    total = query.count()
    rows = query.order_by(models.User.username).offset((page - 1) * page_size).limit(page_size).all()
    return {"data": [user_out(u) for u in rows], "total": total,
            "page": page, "page_size": page_size}


# SEC-FPA-006: roles that can approve quality records or administer
# the system. An Administrator creating/granting these is the classic
# SoD bypass (mint a QM with a known temporary password, log in as
# them, approve). Full dual-control (second approver workflow) is a
# company decision — see docs/SECURITY-DECISIONS.md. Until then every
# such grant is audit-logged as PRIVILEGED_ROLE_GRANTED and alerted to
# all Quality Managers and other Administrators, and the account still
# starts must_change_password=True.
_PRIVILEGED_ROLES = frozenset({"ADMINISTRATOR", "QUALITY_MANAGER",
                               "QUALITY_ENGINEER"})


def _alert_privileged_grant(db, actor, target, role_codes, via):
    granted = sorted(_PRIVILEGED_ROLES & set(role_codes))
    if not granted:
        return
    audit(db, actor, "PRIVILEGED_ROLE_GRANTED", "user", target.id,
          after={"username": target.username, "roles": granted,
                 "via": via})
    for role_code in ("QUALITY_MANAGER", "ADMINISTRATOR"):
        notify_role(
            db, role_code, "PRIVILEGED_ROLE_GRANTED",
            "Privileged account granted",
            f"{actor.username} granted {', '.join(granted)} to "
            f"{target.username} via {via}. Verify this was authorized.",
            entity_type="user", entity_id=target.id,
            exclude_user_id=actor.id)


@router.post("/users", response_model=schemas.UserOut, status_code=201)
def create_user(body: schemas.UserCreate, response: Response,
                user: models.User = Depends(require_permission("users:manage")),
                db: Session = Depends(get_db)):
    # Username/email uniqueness is case-insensitive: a case-variant
    # duplicate is an impersonation look-alike ("Admin" vs "admin")
    # and makes the case-insensitive forgot-password lookup ambiguous.
    email = body.email.strip().lower() if body.email else None
    if email and db.query(models.User).filter(
            func.lower(models.User.email) == email).first():
        raise ApiError(422, "VALIDATION_ERROR", "Email already exists",
                       {"fields": {"email": ["already exists"]}})
    # Case-insensitive like username/email: "E-100" and "e-100" are the
    # same employee badge, not two accounts.
    if body.employee_id and db.query(models.User).filter(
            func.lower(models.User.employee_id)
            == body.employee_id.strip().lower()).first():
        raise ApiError(422, "VALIDATION_ERROR", "Employee ID already exists",
                       {"fields": {"employee_id": ["already exists"]}})
    if db.query(models.User).filter(
            func.lower(models.User.username)
            == body.username.strip().lower()).first():
        raise ApiError(422, "VALIDATION_ERROR", "Username already exists",
                       {"fields": {"username": ["already exists"]}})
    if not body.roles:
        raise ApiError(422, "VALIDATION_ERROR", "At least one role is required",
                       {"fields": {"roles": ["empty"]}})
    roles = db.query(models.Role).filter(models.Role.code.in_(body.roles)).all()
    if len(roles) != len(set(body.roles)):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown role",
                       {"fields": {"roles": ["unknown role code"]}})
    new_user = models.User(username=body.username.strip(),
                           full_name=body.full_name,
                           email=email, employee_id=body.employee_id,
                           password_hash=_bounded_hash_password(body.password),
                           must_change_password=True)
    new_user.roles = roles
    db.add(new_user)
    db.flush()
    audit(db, user, "USER_CREATED", "user", new_user.id,
          after={"username": new_user.username, "roles": body.roles})
    _alert_privileged_grant(db, user, new_user, body.roles, "user creation")
    db.commit()
    db.refresh(new_user)
    response.headers["Location"] = f"/api/v1/users/{new_user.id}"
    return user_out(new_user)


@router.get("/users/{user_id}", response_model=schemas.UserOut)
def get_user(user_id: uuid.UUID,
             user: models.User = Depends(require_permission("users:read")),
             db: Session = Depends(get_db)):
    target = (db.query(models.User)
              .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
              .filter(models.User.id == user_id).first())
    if not target:
        raise ApiError(404, "NOT_FOUND", "User not found")
    return user_out(target)


@router.patch("/users/{user_id}", response_model=schemas.UserOut)
def patch_user(user_id: uuid.UUID, body: schemas.UserPatch,
               user: models.User = Depends(require_permission("users:manage")),
               db: Session = Depends(get_db)):
    target = db.query(models.User).filter(models.User.id == user_id).first()
    if not target:
        raise ApiError(404, "NOT_FOUND", "User not found")
    updates = body.model_dump(exclude_unset=True)
    for field in ("full_name", "is_active"):
        if field in updates and updates[field] is None:
            raise ApiError(422, "VALIDATION_ERROR", f"{field} cannot be null",
                           {"fields": {field: ["cannot be null"]}})
    if updates.get("email"):
        updates["email"] = updates["email"].strip().lower()
        if db.query(models.User).filter(
                func.lower(models.User.email) == updates["email"],
                models.User.id != target.id).first():
            raise ApiError(422, "VALIDATION_ERROR", "Email already exists",
                           {"fields": {"email": ["already exists"]}})
    if updates.get("employee_id") and db.query(models.User).filter(
            func.lower(models.User.employee_id)
            == updates["employee_id"].strip().lower(),
            models.User.id != target.id).first():
        raise ApiError(422, "VALIDATION_ERROR", "Employee ID already exists",
                       {"fields": {"employee_id": ["already exists"]}})
    if target.id == user.id and updates.get("is_active") is False:
        audit(db, user, "USER_DEACTIVATE_REJECTED", "user", target.id,
              after={"reason": "self_deactivation"})
        db.commit()
        raise ApiError(409, "CONFLICT", "You cannot deactivate your own account")
    before = {"full_name": target.full_name, "is_active": target.is_active}
    email_changed = ("email" in updates
                     and updates["email"] != target.email)
    for field, value in updates.items():
        setattr(target, field, value)
    if email_changed:
        # Old-mailbox reset links and live sessions must not survive
        # an admin email change.
        _revoke_all_sessions(db, target)
    if before["is_active"] and updates.get("is_active") is False:
        # Deactivation via PATCH must kill sessions exactly like the
        # /deactivate endpoint; otherwise reactivating the account
        # resurrects its old access and refresh tokens.
        _revoke_all_sessions(db, target)
    target.version += 1
    audit(db, user, "USER_UPDATED", "user", target.id, before=before,
          after=body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(target)
    return user_out(target)


@router.post("/users/{user_id}/roles", response_model=schemas.UserOut)
def assign_roles(user_id: uuid.UUID, body: schemas.RolesAssign,
                 user: models.User = Depends(require_permission("users:manage")),
                 db: Session = Depends(get_db)):
    target = db.query(models.User).filter(models.User.id == user_id).first()
    if not target:
        raise ApiError(404, "NOT_FOUND", "User not found")
    if target.id == user.id:
        audit(db, user, "USER_ROLES_CHANGE_REJECTED", "user", target.id,
              after={"roles": body.roles, "reason": "self_role_change"})
        db.commit()
        raise ApiError(409, "CONFLICT",
                       "You cannot change your own roles (separation of duties)")
    if not body.roles:
        raise ApiError(422, "VALIDATION_ERROR", "At least one role is required",
                       {"fields": {"roles": ["empty"]}})
    roles = db.query(models.Role).filter(models.Role.code.in_(body.roles)).all()
    if len(roles) != len(set(body.roles)):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown role",
                       {"fields": {"roles": ["unknown role code"]}})
    before = [r.code for r in target.roles]
    target.roles = roles
    audit(db, user, "USER_ROLES_CHANGED", "user", target.id,
          before={"roles": before}, after={"roles": body.roles})
    _alert_privileged_grant(db, user, target,
                            [r for r in body.roles if r not in before],
                            "role assignment")
    db.commit()
    db.refresh(target)
    return user_out(target)


@router.post("/users/{user_id}/deactivate", response_model=schemas.UserOut)
def deactivate_user(user_id: uuid.UUID,
                    user: models.User = Depends(require_permission("users:manage")),
                    db: Session = Depends(get_db)):
    target = db.query(models.User).filter(models.User.id == user_id).first()
    if not target:
        raise ApiError(404, "NOT_FOUND", "User not found")
    if target.id == user.id:
        audit(db, user, "USER_DEACTIVATE_REJECTED", "user", target.id,
              after={"reason": "self_deactivation"})
        db.commit()
        raise ApiError(409, "CONFLICT", "You cannot deactivate your own account")
    target.is_active = False
    # Refresh families + access jtis + token_version: reactivation must
    # not resurrect any pre-deactivation session.
    _revoke_all_sessions(db, target)
    audit(db, user, "USER_DEACTIVATED", "user", target.id)
    db.commit()
    db.refresh(target)
    return user_out(target)


@router.get("/roles", response_model=list[schemas.RoleOut])
def list_roles(user: models.User = Depends(require_permission("users:read")),
               db: Session = Depends(get_db)):
    roles = db.query(models.Role).options(joinedload(models.Role.permissions)).all()
    return [{"id": r.id, "code": r.code, "name": r.name,
             "permissions": sorted(p.code for p in r.permissions)} for r in roles]


@router.get("/permissions", response_model=list[schemas.PermissionOut])
def list_permissions(user: models.User = Depends(require_permission("users:read")),
                     db: Session = Depends(get_db)):
    return [{"id": p.id, "code": p.code, "description": p.description}
            for p in db.query(models.Permission).order_by(models.Permission.code).all()]
