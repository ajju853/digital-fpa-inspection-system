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


def create_access_token(user_id: uuid.UUID, roles: list[str]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "roles": roles,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "jti": str(uuid.uuid4()),
        "type": "access",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])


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
