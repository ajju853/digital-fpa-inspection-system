"""2-hourly Patrol Inspection API (Phase 4).

RBAC: patrol:read every role (Administrator view-only);
patrol:run Inspector/QE/QM (mark machine running, start a due slot);
patrol:skip QE/QM only (Inspector can never skip);
patrol:config QM only. Mutating routes check permission manually so
a denied attempt is audit-logged as PATROL_DENIED before the 403.
"""
import uuid

from fastapi import APIRouter, Depends, Response
from pydantic import Field
from sqlalchemy.orm import Session

from . import models
from . import patrol_service as svc
from .database import get_db
from .deps import get_current_user, require_permission, user_permissions
from .schemas import RequestModel

router = APIRouter(tags=["patrol"])


class PatrolStart(RequestModel):
    part_revision_id: uuid.UUID | None = None
    batch_lot: str | None = Field(default=None, max_length=128)


class PatrolSkip(RequestModel):
    reason: str = Field(default="", max_length=2000)


class RunningStatus(RequestModel):
    status: str = Field(min_length=1, max_length=16)
    note: str | None = Field(default=None, max_length=2000)


class ShiftIn(RequestModel):
    name: str = Field(min_length=1, max_length=64)
    start: str = Field(min_length=4, max_length=5)
    end: str = Field(min_length=4, max_length=5)


class PatrolConfigIn(RequestModel):
    interval_minutes: int | None = Field(default=None, ge=15, le=720)
    grace_minutes: int | None = Field(default=None, ge=0, le=240)
    reminder_before_minutes: int | None = Field(default=None, ge=0,
                                                le=719)
    shifts: list[ShiftIn] | None = None
    enabled_area_ids: list[uuid.UUID] | None = None
    excluded_machine_ids: list[uuid.UUID] | None = None
    note: str | None = Field(default=None, max_length=2000)


def _require(db, user, permission, action, slot_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, slot_id,
                 f"missing_permission:{permission}", 403, "FORBIDDEN",
                 f"Missing permission: {permission}")


@router.get("/patrol/board", response_model=dict)
def patrol_board(user: models.User = Depends(
                     require_permission("patrol:read")),
                 db: Session = Depends(get_db)):
    return svc.board(db)


@router.get("/patrol/my-due", response_model=dict)
def patrol_my_due(user: models.User = Depends(
                      require_permission("patrol:read")),
                  db: Session = Depends(get_db)):
    return svc.my_due(db, user)


@router.get("/patrol/config", response_model=dict)
def get_patrol_config(user: models.User = Depends(
                          require_permission("patrol:read")),
                      db: Session = Depends(get_db)):
    config = svc.ensure_config(db)
    db.commit()
    return svc.config_out(config)


@router.put("/patrol/config", response_model=dict)
def put_patrol_config(body: PatrolConfigIn,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _require(db, user, "patrol:config", "CONFIG")
    payload = {k: v for k, v in body.model_dump().items()
               if v is not None}
    if payload.get("shifts") is not None:
        payload["shifts"] = [dict(s) for s in payload["shifts"]]
    for key in ("enabled_area_ids", "excluded_machine_ids"):
        if payload.get(key) is not None:
            payload[key] = [str(x) for x in payload[key]]
    config = svc.update_config(db, user, payload)
    # New policy applies to the active shift immediately.
    svc.sync_patrol_slots(db, force=True, source="config")
    db.commit()
    return svc.config_out(config)


@router.put("/patrol/machines/{machine_id}/running-status",
            response_model=dict)
def put_running_status(machine_id: uuid.UUID, body: RunningStatus,
                       user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _require(db, user, "patrol:run", "RUNNING_STATUS")
    out = svc.set_running_status(db, user, machine_id,
                                 body.status.upper(), body.note)
    db.commit()
    return out


@router.post("/patrol/{slot_id}/start", response_model=dict,
             status_code=201)
def start_patrol(slot_id: uuid.UUID, body: PatrolStart,
                 response: Response,
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _require(db, user, "patrol:run", "START", slot_id)
    slot, replayed = svc.start_slot(db, user, slot_id,
                                    body.model_dump())
    db.commit()
    if replayed:
        response.status_code = 200
    out = svc.slot_out(slot)
    out["duplicate"] = replayed
    response.headers["Location"] = (
        f"/api/v1/inspections/{slot.inspection_id}")
    return out


@router.post("/patrol/{slot_id}/skip", response_model=dict)
def skip_patrol(slot_id: uuid.UUID, body: PatrolSkip,
                user: models.User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _require(db, user, "patrol:skip", "SKIP", slot_id)
    slot = svc.skip_slot(db, user, slot_id, body.reason)
    db.commit()
    return svc.slot_out(slot)
