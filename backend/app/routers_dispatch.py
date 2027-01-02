"""Dispatch & Label Verification Gate API (Module 1).

RBAC: dispatch:read Inspector own/view + Store/QE/QM + Admin view;
dispatch:verify (create session / scan / close) Store/QE/QM only —
Inspector and Administrator never verify; dispatch:waive QM only
with four-eyes approver != scanner. Mutating routes check permission
manually so a denied attempt is audit-logged (DISPATCH_DENIED)
before the 403. Scan returns 200 with verdict OK or BLOCK +
structured reasons (a BLOCK is a successful gate evaluation, not an
HTTP error); replays return the prior verdict with duplicate=true.
"""
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from pydantic import Field
from sqlalchemy.orm import Session

from . import dispatch_service as svc
from . import models
from .database import get_db
from .deps import get_current_user, require_permission, \
    user_permissions
from .schemas import RequestModel
from .services import audit

router = APIRouter(prefix="/dispatch", tags=["dispatch"])


class SessionCreate(RequestModel):
    customer_name: str = Field(min_length=1, max_length=255)
    dock_code: str = Field(min_length=1, max_length=64)
    expected_part_id: uuid.UUID
    expected_revision_id: uuid.UUID
    expected_qty: int = Field(gt=0)
    is_demo: bool = False


class ScanCreate(RequestModel):
    client_event_id: str = Field(min_length=1, max_length=128)
    internal_lot_code: str = Field(default="", max_length=128)
    customer_label_raw: str = Field(default="", max_length=2000)


class WaiveCreate(RequestModel):
    reason: str = Field(min_length=1, max_length=2000)
    expires_at: datetime


def _require(db, user, permission, action, entity_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, entity_id,
                 f"missing_permission:{permission}", 403, "FORBIDDEN",
                 f"Missing permission: {permission}")


def _own_only(user) -> bool:
    roles = {r.code for r in user.roles}
    return roles == {"INSPECTOR"}


@router.post("/sessions", response_model=dict, status_code=201)
def create_session(body: SessionCreate, response: Response,
                   user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _require(db, user, "dispatch:verify", "CREATE_SESSION")
    session = svc.create_session(db, user, body.model_dump())
    db.commit()
    response.headers["Location"] = \
        f"/api/v1/dispatch/sessions/{session.id}"
    return svc.session_out(svc._load_session(db, session.id))


@router.get("/sessions", response_model=dict)
def list_sessions(status: str | None = None,
                  dock_code: str | None = None,
                  q: str | None = None,
                  date_from: datetime | None = None,
                  date_to: datetime | None = None,
                  cursor: str | None = None,
                  limit: int = Query(50, ge=1, le=200),
                  user: models.User = Depends(
                      require_permission("dispatch:read")),
                  db: Session = Depends(get_db)):
    return svc.list_sessions(
        db, user, status=status, dock_code=dock_code, q=q,
        date_from=date_from, date_to=date_to, cursor=cursor,
        limit=limit, own_only=_own_only(user))


@router.get("/sessions/{session_id}", response_model=dict)
def get_session(session_id: uuid.UUID,
                user: models.User = Depends(
                    require_permission("dispatch:read")),
                db: Session = Depends(get_db)):
    session = svc._load_session(db, session_id)
    if _own_only(user) and session.created_by != user.id:
        # Inspector own/view: another creator's session is not
        # visible (404, no existence leak).
        from .deps import ApiError
        raise ApiError(404, "NOT_FOUND", "Dispatch session not found")
    return svc.session_out(session)


@router.post("/sessions/{session_id}/scan", response_model=dict)
def scan_box(session_id: uuid.UUID, body: ScanCreate,
             user: models.User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    _require(db, user, "dispatch:verify", "SCAN", session_id)
    scan, session, replayed = svc.scan_box(
        db, user, session_id, body.model_dump())
    db.commit()
    # Re-read the scan with waiver/user joins for a stable shape.
    out = svc.scan_out(scan)
    fresh = svc._load_session(db, session.id)
    match = [s for s in fresh.scans if s.id == scan.id]
    out = svc.scan_out(match[0]) if match else out
    out["duplicate"] = replayed
    out["session"] = svc.session_out(fresh)
    return out


@router.post("/scans/{scan_id}/waive", response_model=dict)
def waive_scan(scan_id: uuid.UUID, body: WaiveCreate,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _require(db, user, "dispatch:waive", "WAIVE")
    scan, session = svc.waive_scan(db, user, scan_id,
                                   body.model_dump())
    db.commit()
    fresh = svc._load_session(db, session.id)
    match = [s for s in fresh.scans if s.id == scan.id]
    out = svc.scan_out(match[0]) if match else svc.scan_out(scan)
    out["session"] = svc.session_out(fresh)
    return out


@router.post("/sessions/{session_id}/close", response_model=dict)
def close_session(session_id: uuid.UUID,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require(db, user, "dispatch:verify", "CLOSE", session_id)
    session, replayed = svc.close_session(db, user, session_id)
    db.commit()
    out = svc.session_out(svc._load_session(db, session.id))
    out["duplicate"] = replayed
    return out


@router.get("/sessions/{session_id}/pdf", responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}})
def session_pdf(session_id: uuid.UUID,
                user: models.User = Depends(
                    require_permission("dispatch:read")),
                db: Session = Depends(get_db)):
    session = svc._load_session(db, session_id)
    if _own_only(user) and session.created_by != user.id:
        from .deps import ApiError
        raise ApiError(404, "NOT_FOUND", "Dispatch session not found")
    pdf = svc.render_certificate_pdf(session)
    audit(db, user, "DISPATCH_CERT_DOWNLOADED", "dispatch_session",
          session.id, after={"dispatch_no": session.dispatch_no})
    db.commit()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", session.dispatch_no) \
        or str(session.id)
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="dispatch-{safe}.pdf"'})
