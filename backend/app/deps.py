"""Auth dependencies, permission enforcement, standard error envelope."""
import uuid

import jwt as pyjwt
from fastapi import Depends, Request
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
    return JSONResponse(status_code=status_code, content={
        "error": {"code": code, "message": message, "details": details or {},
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
    user = (db.query(models.User)
            .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
            .filter(models.User.id == uuid.UUID(payload["sub"])).first())
    if not user or not user.is_active:
        raise ApiError(401, "UNAUTHENTICATED", "User not found or inactive")
    request.state.current_user = user
    return user


def require_permission(permission: str):
    def _check(user: models.User = Depends(get_current_user)) -> models.User:
        if permission not in user_permissions(user):
            raise ApiError(403, "FORBIDDEN", f"Missing permission: {permission}")
        return user
    return _check
