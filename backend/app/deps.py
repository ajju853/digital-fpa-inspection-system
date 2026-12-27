"""Auth dependencies, permission enforcement, standard error envelope."""
import base64
import uuid
from datetime import datetime, timezone

import jwt as pyjwt
from fastapi import Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, joinedload

from . import models
from .database import get_db
from .security import decode_access_token

bearer = HTTPBearer(auto_error=False)


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def error_response(request: Request, status_code: int, code: str, message: str,
                   details: dict | None = None) -> JSONResponse:
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    # jsonable_encoder: error details may carry UUID/datetime (e.g. the
    # current-state snapshot on a 409 CONFLICT, QA-09) — stringify them
    # instead of crashing the error handler into a 500.
    return JSONResponse(status_code=status_code, content={
        "error": {"code": code, "message": message,
                  "details": jsonable_encoder(details or {}),
                  "request_id": request_id}})


def user_permissions(user: models.User) -> set[str]:
    perms: set[str] = set()
    for role in user.roles:
        for p in role.permissions:
            perms.add(p.code)
    return perms


def get_current_user(request: Request,
                     credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                     db: Session = Depends(get_db)) -> models.User:
    if credentials is None:
        raise ApiError(401, "UNAUTHENTICATED", "Authentication required")
    try:
        payload = decode_access_token(credentials.credentials)
    except pyjwt.ExpiredSignatureError:
        raise ApiError(401, "TOKEN_EXPIRED", "Access token expired")
    except pyjwt.PyJWTError:
        raise ApiError(401, "UNAUTHENTICATED", "Invalid access token")
    # Token-type confusion / malformed claims: only a JWT minted as an
    # access token with a UUID subject authenticates. Anything else is a
    # clean 401, never a 500 (KeyError/ValueError on payload["sub"]).
    if payload.get("type") != "access":
        raise ApiError(401, "UNAUTHENTICATED", "Invalid access token")
    try:
        user_id = uuid.UUID(str(payload.get("sub")))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(401, "UNAUTHENTICATED", "Invalid access token")
    user = (db.query(models.User)
            .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
            .filter(models.User.id == user_id).first())
    if not user or not user.is_active:
        raise ApiError(401, "UNAUTHENTICATED", "User not found or inactive")
    # Access-token denylist equivalent (FPA-QA-016): password reset /
    # change bumps user.token_version; any access token minted before
    # that carries a stale `tv` and is rejected immediately instead of
    # living out its expiry. Tokens minted before this claim existed
    # have no `tv` (= 0) and die on the first bump like the rest.
    try:
        token_tv = int(payload.get("tv") or 0)
    except (TypeError, ValueError):
        raise ApiError(401, "UNAUTHENTICATED", "Invalid access token")
    if token_tv != int(user.token_version or 0):
        raise ApiError(401, "UNAUTHENTICATED",
                       "Session revoked; please log in again")
    # jti denylist (FPA-QA-005): logout revokes the session family's
    # access-token jtis (password change/reset revokes all of the
    # user's), so a live access token dies immediately instead of
    # surviving to expiry. A jti absent from the registry (minted
    # before it existed) is not denylisted; it expires in <=15 min.
    jti = payload.get("jti")
    if jti:
        issued = (db.query(models.IssuedAccessToken)
                  .filter_by(jti=str(jti)).first())
        if issued is not None and issued.user_id != user.id:
            # A jti registered to another user never authenticates as
            # this subject, revoked or not.
            raise ApiError(401, "UNAUTHENTICATED", "Invalid access token")
        if issued is not None and issued.revoked_at is not None:
            raise ApiError(401, "UNAUTHENTICATED",
                           "Session revoked; please log in again")
        request.state.access_jti = str(jti)
    if user.must_change_password and not _password_change_allowlisted(request):
        raise ApiError(403, "PASSWORD_CHANGE_REQUIRED",
                       "Password change required before using the system; "
                       "call POST /api/v1/auth/change-password")
    request.state.current_user = user
    request.state.db = db
    return user


def get_current_user_optional(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
        db: Session = Depends(get_db)) -> models.User | None:
    """Current user if a valid access token is present, else None.

    For POST /auth/logout (FPA-QA-004): an expired access token must not
    prevent revoking the refresh-token family — possession of the refresh
    token itself is the credential there (same as /auth/refresh)."""
    if credentials is None:
        return None
    try:
        return get_current_user(request, credentials, db)
    except ApiError:
        return None


# Only the routes needed to change the password or end the session are
# reachable while must_change_password is set. POST /auth/refresh does not
# use this dependency (refresh-token body auth) and stays available so an
# expired access token can be renewed in order to change the password;
# every data route remains blocked until the password is changed.
_PASSWORD_CHANGE_ALLOWLIST = ("/auth/change-password", "/auth/logout")


def _password_change_allowlisted(request: Request) -> bool:
    return request.url.path.endswith(_PASSWORD_CHANGE_ALLOWLIST)


def require_permission(permission: str):
    def _check(request: Request,
               user: models.User = Depends(get_current_user)) -> models.User:
        if permission not in user_permissions(user):
            # SEC-FPA-018: prohibited attempts are audit-logged, not
            # just rejected — a probing/insider pattern must be visible
            # in the hash-chained audit trail. Best-effort: an audit
            # failure must never turn a 403 into a 500 or a pass.
            db = getattr(request.state, "db", None)
            if db is not None:
                try:
                    from .services import audit
                    audit(db, user, "PERMISSION_DENIED", "permission",
                          None, after={"permission": permission,
                                       "method": request.method,
                                       "path": request.url.path})
                    db.commit()
                except Exception:
                    db.rollback()
            raise ApiError(403, "FORBIDDEN", f"Missing permission: {permission}")
        return user
    return _check


# ---- Cursor pagination helpers (GAP-C6) ----
# One opaque cursor scheme for every cursor list (inspections,
# audit-logs, notifications, review queue, barcode-lookup):
# base64url("<sort-key iso>|...|<id>"), keyset-filtered so pages are
# stable under concurrent inserts. Clients must treat it as opaque.
def encode_cursor(*parts: str) -> str:
    return base64.urlsafe_b64encode("|".join(parts).encode()).decode()


def decode_cursor(cursor: str) -> list[str]:
    try:
        return base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
    except Exception:
        raise ApiError(422, "VALIDATION_ERROR", "Invalid cursor",
                       {"fields": {"cursor": ["invalid"]}})


def cursor_datetime(raw: str) -> datetime:
    """Parse a cursor timestamp as an aware UTC instant.

    Cursors are minted from DB values: naive on SQLite (stored UTC),
    aware on Postgres. A naive value must be read as UTC, never as
    server/session local time — on Postgres a naive comparison
    against timestamptz silently uses the session timezone and
    shifts the page boundary (skipped/duplicated rows)."""
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def decode_created_id_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    """Decode the common newest-first cursor: (created_at, id)."""
    parts = decode_cursor(cursor)
    try:
        created_raw, id_raw = parts[-2], parts[-1]
        return cursor_datetime(created_raw), uuid.UUID(id_raw)
    except Exception:
        raise ApiError(422, "VALIDATION_ERROR", "Invalid cursor",
                       {"fields": {"cursor": ["invalid"]}})


def created_id_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    return encode_cursor(created_at.isoformat(), str(row_id))


def cursor_page(rows: list, limit: int, cursor_of) -> dict:
    """Build a truthful {data, next_cursor, has_more} envelope.

    ``rows`` must be fetched with ``limit + 1``; the extra row proves
    has_more without a COUNT query.
    """
    has_more = len(rows) > limit
    page = rows[:limit]
    return {"data": page,
            "next_cursor": cursor_of(page[-1]) if has_more and page else None,
            "has_more": has_more}
