import uuid
from datetime import timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session, joinedload

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import ApiError, get_current_user, require_permission
from .security import (create_access_token, hash_password, hash_token,
                       new_refresh_token, verify_password)
from .serializers import user_out
from .services import audit, utcnow

router = APIRouter(tags=["auth"])
settings = get_settings()
_DUMMY_HASH = hash_password("timing-equalization-dummy")
_login_attempts: dict[str, list] = {}


def _issue_tokens(db: Session, user: models.User, family_id=None, device_info=None, ip=None):
    raw, token_hash = new_refresh_token()
    rt = models.RefreshToken(
        user_id=user.id, family_id=family_id or uuid.uuid4(), token_hash=token_hash,
        expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        device_info=device_info, ip_address=ip)
    db.add(rt)
    db.flush()
    access = create_access_token(user.id, [r.code for r in user.roles])
    return {"access_token": access, "token_type": "bearer",
            "expires_in": settings.access_token_minutes * 60,
            "refresh_token": raw, "user": user_out(user)}, rt


@router.post("/auth/login", response_model=schemas.TokenResponse)
def login(body: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    key = f"{ip}:{body.username.lower()}"
    now = utcnow()
    attempts = [t for t in _login_attempts.get(key, []) if (now - t).total_seconds() < 60]
    if len(attempts) >= settings.login_rate_limit:
        raise ApiError(429, "RATE_LIMITED", "Too many login attempts; retry later")
    attempts.append(now)
    _login_attempts[key] = attempts

    user = (db.query(models.User)
            .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
            .filter(models.User.username == body.username).first())
    if not user or not user.is_active:
        verify_password(body.password, _DUMMY_HASH)  # timing equalization
        raise ApiError(401, "UNAUTHENTICATED", "Invalid username or password")
    locked_until = user.locked_until.replace(tzinfo=timezone.utc) if user.locked_until and user.locked_until.tzinfo is None else user.locked_until
    if locked_until and locked_until > now:
        raise ApiError(401, "UNAUTHENTICATED", "Account locked; try again later")
    if not verify_password(body.password, user.password_hash):
        user.failed_login_count += 1
        threshold_row = db.query(models.ApplicationSetting).filter_by(key="auth.lockout_threshold").first()
        threshold = threshold_row.value if threshold_row else 5
        if user.failed_login_count >= threshold:
            minutes_row = db.query(models.ApplicationSetting).filter_by(key="auth.lockout_minutes").first()
            user.locked_until = now + timedelta(minutes=minutes_row.value if minutes_row else 15)
            user.failed_login_count = 0
        audit(db, user, "AUTH_LOGIN_FAILED", "user", user.id, ip=ip)
        db.commit()
        raise ApiError(401, "UNAUTHENTICATED", "Invalid username or password")
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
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
        # Reuse of a rotated/revoked token: revoke whole family (LLD §4.1)
        db.query(models.RefreshToken).filter_by(family_id=rt.family_id).update(
            {"revoked_at": utcnow()})
        audit(db, None, "AUTH_TOKEN_REUSE", "user", rt.user_id)
        db.commit()
        raise ApiError(401, "TOKEN_REUSE_DETECTED", "Refresh token reuse detected; session revoked")
    expires_at = rt.expires_at.replace(tzinfo=timezone.utc) if rt.expires_at.tzinfo is None else rt.expires_at
    if expires_at < utcnow():
        raise ApiError(401, "TOKEN_EXPIRED", "Refresh token expired")
    user = (db.query(models.User)
            .options(joinedload(models.User.roles).joinedload(models.Role.permissions))
            .filter(models.User.id == rt.user_id).first())
    if not user or not user.is_active:
        raise ApiError(401, "UNAUTHENTICATED", "User inactive")
    tokens, new_rt = _issue_tokens(db, user, family_id=rt.family_id)
    rt.rotated_at = utcnow()
    rt.replaced_by_id = new_rt.id
    db.commit()
    return tokens


@router.post("/auth/logout", response_model=schemas.MessageOut)
def logout(body: schemas.RefreshRequest, user: models.User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    rt = db.query(models.RefreshToken).filter_by(token_hash=hash_token(body.refresh_token)).first()
    if rt and rt.user_id == user.id:
        db.query(models.RefreshToken).filter_by(family_id=rt.family_id).update(
            {"revoked_at": utcnow()})
    audit(db, user, "AUTH_LOGOUT", "user", user.id)
    db.commit()
    return {"message": "Logged out"}


@router.get("/auth/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(get_current_user)):
    return user_out(user)


@router.post("/auth/change-password", response_model=schemas.MessageOut)
def change_password(body: schemas.ChangePasswordRequest,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise ApiError(422, "VALIDATION_ERROR", "Current password incorrect",
                       {"fields": {"current_password": ["incorrect"]}})
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    db.query(models.RefreshToken).filter_by(user_id=user.id).update({"revoked_at": utcnow()})
    audit(db, user, "AUTH_PASSWORD_CHANGED", "user", user.id)
    db.commit()
    return {"message": "Password changed; please log in again"}


# ---------------- Users / roles ----------------
@router.get("/users", response_model=schemas.PageOut)
def list_users(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
               q: str | None = None,
               user: models.User = Depends(require_permission("users:read")),
               db: Session = Depends(get_db)):
    query = db.query(models.User).options(
        joinedload(models.User.roles).joinedload(models.Role.permissions))
    if q:
        like = f"%{q}%"
        query = query.filter((models.User.username.ilike(like)) |
                             (models.User.full_name.ilike(like)))
    total = query.count()
    rows = query.order_by(models.User.username).offset((page - 1) * page_size).limit(page_size).all()
    return {"data": [user_out(u) for u in rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/users", response_model=schemas.UserOut, status_code=201)
def create_user(body: schemas.UserCreate, response: Response,
                user: models.User = Depends(require_permission("users:manage")),
                db: Session = Depends(get_db)):
    if body.email and db.query(models.User).filter_by(email=body.email).first():
        raise ApiError(422, "VALIDATION_ERROR", "Email already exists",
                       {"fields": {"email": ["already exists"]}})
    if body.employee_id and db.query(models.User).filter_by(
            employee_id=body.employee_id).first():
        raise ApiError(422, "VALIDATION_ERROR", "Employee ID already exists",
                       {"fields": {"employee_id": ["already exists"]}})
    if db.query(models.User).filter_by(username=body.username).first():
        raise ApiError(422, "VALIDATION_ERROR", "Username already exists",
                       {"fields": {"username": ["already exists"]}})
    roles = db.query(models.Role).filter(models.Role.code.in_(body.roles)).all()
    if len(roles) != len(set(body.roles)):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown role",
                       {"fields": {"roles": ["unknown role code"]}})
    new_user = models.User(username=body.username, full_name=body.full_name,
                           email=body.email, employee_id=body.employee_id,
                           password_hash=hash_password(body.password),
                           must_change_password=True)
    new_user.roles = roles
    db.add(new_user)
    db.flush()
    audit(db, user, "USER_CREATED", "user", new_user.id,
          after={"username": new_user.username, "roles": body.roles})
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
    if updates.get("email") and db.query(models.User).filter(
            models.User.email == updates["email"],
            models.User.id != target.id).first():
        raise ApiError(422, "VALIDATION_ERROR", "Email already exists",
                       {"fields": {"email": ["already exists"]}})
    if updates.get("employee_id") and db.query(models.User).filter(
            models.User.employee_id == updates["employee_id"],
            models.User.id != target.id).first():
        raise ApiError(422, "VALIDATION_ERROR", "Employee ID already exists",
                       {"fields": {"employee_id": ["already exists"]}})
    if target.id == user.id and updates.get("is_active") is False:
        raise ApiError(409, "CONFLICT", "You cannot deactivate your own account")
    before = {"full_name": target.full_name, "is_active": target.is_active}
    for field, value in updates.items():
        setattr(target, field, value)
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
        raise ApiError(409, "CONFLICT", "You cannot deactivate your own account")
    target.is_active = False
    db.query(models.RefreshToken).filter_by(user_id=target.id).update({"revoked_at": utcnow()})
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
