"""NCR + 8D / CAPA API (Phase 3).

RBAC: ncr:read every role (Administrator view-only);
ncr:manage QE/QM (create/stage/severity/5-why/actions);
ncr:update_own Inspector/QE/QM (complete own assigned action);
ncr:verify QE/QM (verify actions + effectiveness, four-eyes);
ncr:close QM only. Administrator never verifies or closes;
Inspector cannot close, and can never verify their own action.
Mutating routes check permission manually so a denied attempt is
audit-logged as NCR_DENIED before the 403.
"""
import uuid

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field
from sqlalchemy.orm import Session

from . import models
from . import ncr_service as svc
from .database import get_db
from .deps import ApiError, get_current_user, require_permission, \
    user_permissions
from .schemas import RequestModel

router = APIRouter(tags=["ncr"])


class NcrCreate(RequestModel):
    client_event_id: str = Field(min_length=1, max_length=128)
    source_type: str | None = Field(default=None, max_length=32)
    inspection_id: uuid.UUID | None = None
    quarantine_id: uuid.UUID | None = None
    alert_id: uuid.UUID | None = None
    machine_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None
    part_revision_id: uuid.UUID | None = None
    severity: str = Field(default="MAJOR", max_length=16)
    problem_statement: str = Field(min_length=1, max_length=4000)
    containment_summary: str | None = Field(default=None,
                                            max_length=4000)
    preventive_summary: str | None = Field(default=None,
                                           max_length=4000)
    team_user_ids: list[uuid.UUID] = Field(default_factory=list)
    owner_id: uuid.UUID | None = None
    due_date: str | None = Field(default=None, max_length=10)


class NcrStage(RequestModel):
    stage: str = Field(min_length=2, max_length=8)
    problem_statement: str | None = Field(default=None,
                                          max_length=4000)
    containment_summary: str | None = Field(default=None,
                                            max_length=4000)
    preventive_summary: str | None = Field(default=None,
                                           max_length=4000)
    team_user_ids: list[uuid.UUID] | None = None
    due_date: str | None = Field(default=None, max_length=10)
    expected_version: int | None = None


class NcrSeverity(RequestModel):
    severity: str = Field(min_length=1, max_length=16)
    reason: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = None


class FiveWhyRow(RequestModel):
    level: int = Field(ge=1, le=5)
    question: str | None = Field(default=None, max_length=2000)
    answer: str = Field(min_length=1, max_length=4000)
    evidence_note: str | None = Field(default=None, max_length=2000)
    is_root_cause: bool = False


class FiveWhysPut(RequestModel):
    five_whys: list[FiveWhyRow] = Field(min_length=1, max_length=5)


class CapaActionCreate(RequestModel):
    action_type: str = Field(min_length=1, max_length=32)
    description: str = Field(min_length=1, max_length=4000)
    owner_id: uuid.UUID | None = None
    due_date: str | None = Field(default=None, max_length=10)


class CapaVerify(RequestModel):
    outcome: str = Field(default="VERIFIED", max_length=16)
    verification_note: str | None = Field(default=None,
                                          max_length=2000)
    note: str | None = Field(default=None, max_length=2000)


class EffectivenessCreate(RequestModel):
    result: str = Field(min_length=1, max_length=8)
    note: str = Field(min_length=1, max_length=4000)
    effectiveness_due_date: str | None = Field(default=None,
                                               max_length=10)


class NcrClose(RequestModel):
    closure_note: str | None = Field(default=None, max_length=2000)
    note: str | None = Field(default=None, max_length=2000)
    preventive_summary: str | None = Field(default=None,
                                           max_length=4000)
    expected_version: int | None = None


def _require(db, user, permission, action, record_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, record_id,
                 f"missing_permission:{permission}", 403, "FORBIDDEN",
                 f"Missing permission: {permission}")


def _can_read_scar(user):
    """SCAR read scope mirrors /sqm/scars (sqm:reports /
    sqm:scar_manage): ncr:read alone (Inspector) must not read
    supplier defect/response records through the shared NCR
    routes. Own assigned CAPA work stays visible via
    /ncr/my-actions + complete."""
    return bool({"sqm:reports", "sqm:scar_manage"}
                & user_permissions(user))


def _require_scar_read(db, user, record, action):
    if record.is_scar and not _can_read_scar(user):
        svc.deny(db, user, action, record.id,
                 "scar_read_scope", 403, "FORBIDDEN",
                 "Supplier SCAR records require sqm:reports or "
                 "sqm:scar_manage")


@router.post("/ncr", response_model=dict, status_code=201)
def create_ncr(body: NcrCreate, response: Response,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _require(db, user, "ncr:manage", "CREATE")
    payload = body.model_dump()
    payload["team_user_ids"] = [str(t) for t in payload["team_user_ids"]]
    record, replayed = svc.create_ncr(db, user, payload)
    db.commit()
    response.headers["Location"] = f"/api/v1/ncr/{record.id}"
    if replayed:
        response.status_code = 200
    out = svc.record_out(db, svc.get_record(db, record.id), detail=True)
    out["duplicate"] = replayed
    return out


@router.get("/ncr", response_model=dict)
def list_ncr(status: str | None = None,
             severity: str | None = None,
             stage: str | None = None,
             owner_id: uuid.UUID | None = None,
             machine_id: uuid.UUID | None = None,
             part_id: uuid.UUID | None = None,
             overdue: bool = False,
             q: str | None = None,
             page: int = Query(1, ge=1, le=100000),
             page_size: int = Query(50, ge=1, le=200),
             user: models.User = Depends(
                 require_permission("ncr:read")),
             db: Session = Depends(get_db)):
    return svc.list_records(
        db, status=status, severity=severity, stage=stage,
        owner_id=owner_id, machine_id=machine_id, part_id=part_id,
        overdue=overdue, q=q, page=page, page_size=page_size,
        exclude_scar=not _can_read_scar(user))


@router.get("/ncr/my-actions", response_model=dict)
def my_actions(include_done: bool = False,
               user: models.User = Depends(
                   require_permission("ncr:read")),
               db: Session = Depends(get_db)):
    return svc.my_actions(db, user, include_done=include_done)


@router.get("/ncr/assignees", response_model=dict)
def list_assignees(user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _require(db, user, "ncr:manage", "ASSIGNEES")
    return svc.assignees(db)


@router.get("/ncr/{record_id}", response_model=dict)
def get_ncr(record_id: uuid.UUID,
            user: models.User = Depends(
                require_permission("ncr:read")),
            db: Session = Depends(get_db)):
    record = svc.get_record(db, record_id)
    _require_scar_read(db, user, record, "READ")
    return svc.record_out(db, record, detail=True)


@router.patch("/ncr/{record_id}/stage", response_model=dict)
def advance_stage(record_id: uuid.UUID, body: NcrStage,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require(db, user, "ncr:manage", "STAGE", record_id)
    payload = body.model_dump()
    if payload.get("team_user_ids") is not None:
        payload["team_user_ids"] = [str(t)
                                    for t in payload["team_user_ids"]]
    record = svc.advance_stage(db, user, record_id, payload)
    db.commit()
    return svc.record_out(db, svc.get_record(db, record.id),
                          detail=True)


@router.patch("/ncr/{record_id}/severity", response_model=dict)
def escalate_severity(record_id: uuid.UUID, body: NcrSeverity,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _require(db, user, "ncr:manage", "SEVERITY", record_id)
    record = svc.escalate_severity(db, user, record_id,
                                   body.model_dump())
    db.commit()
    return svc.record_out(db, svc.get_record(db, record.id),
                          detail=True)


@router.put("/ncr/{record_id}/five-whys", response_model=dict)
def put_five_whys(record_id: uuid.UUID, body: FiveWhysPut,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require(db, user, "ncr:manage", "FIVE_WHYS", record_id)
    record = svc.upsert_five_whys(
        db, user, record_id,
        {"five_whys": [row.model_dump() for row in body.five_whys]})
    db.commit()
    return svc.record_out(db, svc.get_record(db, record.id),
                          detail=True)


@router.post("/ncr/{record_id}/actions", response_model=dict,
             status_code=201)
def add_action(record_id: uuid.UUID, body: CapaActionCreate,
               response: Response,
               user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _require(db, user, "ncr:manage", "ACTION_CREATE", record_id)
    action = svc.add_action(db, user, record_id, body.model_dump())
    db.commit()
    response.headers["Location"] = (
        f"/api/v1/ncr/actions/{action.id}")
    return svc.action_out(svc.get_action(db, action.id))


@router.post("/ncr/actions/{action_id}/complete", response_model=dict)
async def complete_action(action_id: uuid.UUID, request: Request,
                          user: models.User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Mark own action DONE. Accepts JSON, or multipart with a
    `file` photo proof (validated via upload_validation) plus
    completion_note / client_event_id form fields — the offline
    mobile queue replays the same multipart request."""
    action = svc.get_action(db, action_id)
    _require(db, user, "ncr:update_own", "ACTION_COMPLETE",
             action.ncr_id)
    content_type = (request.headers.get("content-type") or "").lower()
    payload: dict = {}
    photo = None
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        payload = {
            "completion_note": form.get("completion_note"),
            "client_event_id": form.get("client_event_id"),
        }
        upload = form.get("file")
        if upload is not None and getattr(upload, "filename", None):
            content = await upload.read(
                svc.settings.max_photo_bytes + 1)
            photo = (content, upload.content_type)
    elif content_type.startswith("application/json"):
        try:
            payload = await request.json()
        except Exception:
            raise ApiError(422, "VALIDATION_ERROR", "Invalid JSON body",
                           {"fields": {"body": ["invalid json"]}})
        if not isinstance(payload, dict):
            raise ApiError(422, "VALIDATION_ERROR",
                           "Body must be an object",
                           {"fields": {"body": ["invalid"]}})
        unknown = set(payload) - {"completion_note", "client_event_id"}
        if unknown:
            raise ApiError(
                422, "VALIDATION_ERROR",
                f"Unknown field: {sorted(unknown)[0]} (photo proof "
                "must be uploaded as multipart file, never a "
                "client-supplied key)",
                {"fields": {sorted(unknown)[0]: ["unknown"]}})
    action, replayed = svc.complete_action(db, user, action_id,
                                           payload, photo=photo)
    db.commit()
    out = svc.action_out(svc.get_action(db, action.id))
    out["duplicate"] = replayed
    return out


@router.get("/ncr/actions/{action_id}/evidence",
            responses={200: {"description": "CAPA evidence photo",
                             "content": {"application/octet-stream": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def download_action_evidence(
        action_id: uuid.UUID,
        user: models.User = Depends(
            require_permission("ncr:read")),
        db: Session = Depends(get_db)):
    """Auth-gated (ncr:read) evidence download: the stored photo
    key is never a public URL, and bytes are sha256-verified."""
    _require_scar_read(db, user,
                       svc.get_record(db, svc.get_action(
                           db, action_id).ncr_id),
                       "EVIDENCE_READ")
    action, content = svc.get_action_evidence(db, action_id)
    ext = {"image/jpeg": "jpg", "image/png": "png",
           "image/webp": "webp"}.get(action.evidence_content_type,
                                     "bin")
    return Response(
        content=content,
        media_type=action.evidence_content_type
        or "application/octet-stream",
        headers={"Content-Disposition":
                 f'inline; filename="capa-evidence-{action.id}.{ext}"',
                 "X-Content-Type-Options": "nosniff",
                 "Cache-Control": "private, no-store"})


@router.post("/ncr/actions/{action_id}/verify", response_model=dict)
def verify_action(action_id: uuid.UUID, body: CapaVerify,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    action = svc.get_action(db, action_id)
    _require(db, user, "ncr:verify", "ACTION_VERIFY", action.ncr_id)
    action = svc.verify_action(db, user, action_id, body.model_dump())
    db.commit()
    return svc.action_out(svc.get_action(db, action.id))


@router.post("/ncr/{record_id}/effectiveness", response_model=dict)
def record_effectiveness(record_id: uuid.UUID,
                         body: EffectivenessCreate,
                         user: models.User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    _require(db, user, "ncr:verify", "EFFECTIVENESS", record_id)
    record = svc.record_effectiveness(db, user, record_id,
                                      body.model_dump())
    db.commit()
    return svc.record_out(db, svc.get_record(db, record.id),
                          detail=True)


@router.post("/ncr/{record_id}/close", response_model=dict)
def close_ncr(record_id: uuid.UUID, body: NcrClose,
              user: models.User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    _require(db, user, "ncr:close", "CLOSE", record_id)
    record = svc.close_ncr(db, user, record_id, body.model_dump())
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "NCR_CLOSED", "ncr", record.id)
    db.commit()
    return svc.record_out(db, svc.get_record(db, record.id),
                          detail=True)
