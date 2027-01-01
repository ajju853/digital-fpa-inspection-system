import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .config import get_settings

_ph = PasswordHasher()  # Argon2id defaults
settings = get_settings()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def create_access_token(user_id: uuid.UUID, roles: list[str],
                        token_version: int = 0,
                        jti: uuid.UUID | str | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "roles": roles,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        # Caller may supply the jti so it can be registered in the
        # issued-token denylist table before the token is returned
        # (FPA-QA-005); deps rejects revoked jtis.
        "jti": str(jti or uuid.uuid4()),
        "type": "access",
        # Revocation counter (FPA-QA-016): deps rejects tokens whose
        # tv != user.token_version (bumped on password reset/change).
        "tv": int(token_version or 0),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    # Require the full claim set create_access_token mints: a signed
    # token without exp would otherwise never expire, and one without
    # jti could never be denylisted on logout. verify_iat rejects a
    # token "issued" in the future.
    return jwt.decode(
        token, settings.jwt_secret, algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "iat", "exp", "jti", "type"],
                 "verify_iat": True})


def new_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    return raw, hashlib.sha256(raw.encode()).hexdigest()


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def qr_payload(payload_token: uuid.UUID) -> str:
    """Opaque machine QR payload: FPA1:<uuid>:<checksum> — no sensitive data."""
    token = str(payload_token)
    checksum = hashlib.sha256(f"FPA1:{token}".encode()).hexdigest()[:4]
    return f"FPA1:{token}:{checksum}"


def parse_qr_payload(payload: str) -> uuid.UUID | None:
    parts = (payload or "").strip().split(":")
    if len(parts) != 3 or parts[0] != "FPA1":
        return None
    try:
        token = uuid.UUID(parts[1])
    except ValueError:
        return None
    expected = hashlib.sha256(f"FPA1:{token}".encode()).hexdigest()[:4]
    if not secrets.compare_digest(expected, parts[2]):
        return None
    return token


# ---- Password policy (SEC-FPA-005) ----
# Minimum 12 for every newly set password; user-chosen passwords
# (change/reset) additionally reject a denylist of common/plant/demo
# passwords. Admin-set temporary passwords are exempt from the denylist
# only because must_change_password=True forces a change at first login
# (demo seed ChangeMe@123 keeps working, then must be replaced by a
# policy-compliant password). Existing hashes are never invalidated at
# login outside production; in production a successful login with a
# short/denylisted password flags must_change_password (routers_auth).
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128
_DENYLIST_BASES = frozenset({
    "password", "password123", "passw0rd", "changeme", "changeme123",
    "letmein", "welcome", "welcome123", "admin", "admin123",
    "administrator", "inspector", "quality", "fpa12345", "demo1234",
    "qwerty", "qwerty123", "12345678", "123456789", "1234567890",
    "iloveyou", "monkey", "dragon", "football", "sunshine", "princess",
    "company", "factory", "plant123", "nexvitech",
})


def _normalized_password(password: str) -> str:
    return "".join(ch for ch in password.lower() if ch.isalnum())


# Leet spellings of a denylisted base are the same guessable password
# (P@ssw0rd1234, L3tmein@12345). "1" stays a digit so the numeric
# suffix check below still sees it.
_LEET = str.maketrans({"@": "a", "$": "s", "0": "o", "3": "e",
                       "4": "a", "5": "s", "7": "t", "8": "b"})


def _is_denylisted(password: str) -> bool:
    # Every base, with or without a numeric suffix: Company@12345 and
    # Inspector@123 are as guessable as Password1234 (previously only
    # six bases got the suffix check, so the rest slipped through).
    # Leet is decoded only inside the base-length prefix, so the
    # numeric suffix (1234) is not itself leet-mapped into letters.
    cleaned = "".join(ch for ch in password.lower()
                      if ch.isalnum() or ch in "@$")
    # Also the separator-stripped form: Fpa@123456789 puts the @
    # between base and suffix, shifting the base-length prefix.
    for candidate in {cleaned, _normalized_password(password)}:
        for base in _DENYLIST_BASES:
            prefix = candidate[:len(base)]
            if prefix != base and prefix.translate(_LEET) != base:
                continue
            suffix = candidate[len(base):].strip("@$")
            if not suffix or suffix.isdigit():
                return True
    return False


def password_policy_error(password: str, *, username: str | None = None,
                          denylist: bool = True) -> str | None:
    """Human-readable policy violation, or None when compliant."""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"must be at least {PASSWORD_MIN_LENGTH} characters"
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"must be at most {PASSWORD_MAX_LENGTH} characters"
    if denylist:
        if _is_denylisted(password):
            return "is too common; choose a less predictable password"
        if username and _normalized_password(password) == \
                _normalized_password(username):
            return "must not equal the username"
    return None


# ---- Signed download URLs (SEC-FPA-026) ----
# download-url endpoints previously claimed a 900s expiry while handing
# out the plain authenticated content URL (no expiry at all). They now
# return an HMAC-signed, expiring URL; the content endpoints accept
# either a normal authenticated+authorized request OR a valid unexpired
# signature for exactly that resource. Signature = HMAC-SHA256 over
# "download:<resource>:<exp>" keyed with the JWT secret (domain
# separated by the prefix; never a bare JWT).
DOWNLOAD_URL_TTL_SECONDS = 900


def sign_download_url(path: str, resource: str,
                      ttl_seconds: int = DOWNLOAD_URL_TTL_SECONDS) -> str:
    exp = int(datetime.now(timezone.utc).timestamp()) + ttl_seconds
    sig = _download_signature(resource, exp)
    return f"{path}?exp={exp}&sig={sig}"


def _download_signature(resource: str, exp: int) -> str:
    import hmac as _hmac
    msg = f"download:{resource}:{exp}".encode()
    return _hmac.new(settings.jwt_secret.encode(), msg,
                     hashlib.sha256).hexdigest()


def verify_download_signature(resource: str, exp, sig) -> bool:
    try:
        exp_int = int(exp)
    except (TypeError, ValueError):
        return False
    if not sig or exp_int < int(datetime.now(timezone.utc).timestamp()):
        return False
    return secrets.compare_digest(_download_signature(resource, exp_int),
                                  str(sig))


def safe_download_filename(name, fallback: str = "download") -> str:
    """Filename safe to interpolate into Content-Disposition.

    Upload paths already sanitize stored file names, but a legacy /
    tampered DB row carrying a quote, semicolon or CRLF would break
    (or split) the header at download time. Anything outside
    [A-Za-z0-9._-] becomes '_', matching the upload-side rule."""
    import re as _re
    cleaned = _re.sub(r"[^A-Za-z0-9._-]", "_",
                      str(name or "")).strip("._")
    return cleaned[:255] or fallback


def escape_like(term: str) -> str:
    """Escape LIKE/ILIKE wildcards (SEC-FPA-033): user search text must
    match literally, never as a %/_ pattern. Use with escape='\\\\'."""
    return (term.replace("\\", "\\\\").replace("%", "\\%")
            .replace("_", "\\_"))
