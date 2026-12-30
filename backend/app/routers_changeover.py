"""Changeover Clearance API (Phase 4).

RBAC: changeover:read every role (Administrator view-only);
changeover:create Inspector/QE/QM (start / scan / checks / photos);
changeover:clear QE/QM only (clear + block, four-eyes requester !=
clearer). Inspector can never clear; Admin can never create/clear.
Mutating routes check permission manually so a denied attempt is
audit-logged as CHANGEOVER_DENIED before the 403.
"""
import uuid

from fastapi import (APIRouter, Depends, File, Form, Query, Response,
                     UploadFile)
from pydantic import Field
from sqlalchemy.orm import Session

from . import changeover_service as svc
from . import models
from .database import get_db
from .deps import get_current_user, require_permission, user_permissions
from .schemas import RequestModel

router = APIRouter(tags=["changeover"])


class ChangeoverCreate(RequestModel):
    client_event_id: str = Field(min_length=1, max_length=128)
    machine_id: uuid.UUID
    from_part_id: uuid.UUID | None = None
    from_part_rev_id: uuid.UUID | None = None
    to_part_id: uuid.UUID
    to_part_rev_id: uuid.UUID
    change_event_id: uuid.UUID | None = None


class VerifyBarcode(RequestModel):
    barcode: str = Field(min_length=1, max_length=128)
    expected_version: int | None = Field(default=None, ge=1)


class ChecksPatch(RequestModel):
    old_stock_removed: bool | None = None
    bins_labels_purged: bool | None = None
    mould_tool_verified: bool | None = None
    material_verified: bool | None = None
    poka_yoke_checked: bool | None = None
    checks_remarks: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=1)


class ClearIn(RequestModel):
    remarks: str | None = Field(default=None, max_length=4000)
    expected_version: int | None = Field(default=None, ge=1)


class BlockIn(RequestModel):
    reason: str = Field(default="", max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)


class CancelIn(RequestModel):
    reason: str | None = Field(default=None, max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)


def _require(db, user, permission, action, record_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, record_id,
                 f"missing_permission:{permission}", 403, "FORBIDDEN",
                 f"Missing permission: {permission}")


@router.post("/changeovers", response_model=dict, status_code=201)
def create_changeover(body: ChangeoverCreate, response: Response,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _require(db, user, "changeover:create", "CREATE")
    record, replayed = svc.create_changeover(db, user,
                                            body.model_dump())
    db.commit()
    response.headers["Location"] = f"/api/v1/changeovers/{record.id}"
    if replayed:
        response.status_code = 200
    out = svc.record_out(svc.get_record(db, record.id), detail=True)
    out["duplicate"] = replayed
    return out


@router.get("/changeovers", response_model=dict)
def list_changeovers(status: str | None = None,
                     machine_id: uuid.UUID | None = None,
                     page: int = Query(1, ge=1, le=100000),
                     page_size: int = Query(50, ge=1, le=200),
                     user: models.User = Depends(
                         require_permission("changeover:read")),
                     db: Session = Depends(get_db)):
    return svc.list_records(db, status=status, machine_id=machine_id,
                            page=page, page_size=page_size)


@router.get("/changeovers/{record_id}", response_model=dict)
def get_changeover(record_id: uuid.UUID,
                   user: models.User = Depends(
                       require_permission("changeover:read")),
                   db: Session = Depends(get_db)):
    return svc.record_out(svc.get_record(db, record_id), detail=True)


@router.post("/changeovers/{record_id}/verify-barcode",
             response_model=dict)
def verify_barcode(record_id: uuid.UUID, body: VerifyBarcode,
                   user: models.User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _require(db, user, "changeover:create", "VERIFY_BARCODE",
             record_id)
    record = svc.verify_barcode(db, user, record_id, body.barcode,
                                body.expected_version)
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)


@router.patch("/changeovers/{record_id}/checks", response_model=dict)
def patch_checks(record_id: uuid.UUID, body: ChecksPatch,
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _require(db, user, "changeover:create", "CHECKS", record_id)
    record = svc.update_checks(db, user, record_id, body.model_dump())
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)


@router.post("/changeovers/{record_id}/photos", response_model=dict,
             status_code=201)
async def add_photo(record_id: uuid.UUID,
                    photo_kind: str = Form(...),
                    expected_version: int | None = Form(default=None),
                    file: UploadFile = File(...),
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "changeover:create", "PHOTO", record_id)
    # Cap the read itself (max+1), like every other upload route:
    # an unbounded read() loads an arbitrarily large body into RAM
    # before the service size check ever runs.
    content = await file.read(svc.settings.max_photo_bytes + 1)
    record = svc.add_photo(db, user, record_id,
                           photo_kind.strip().upper(),
                           (content, file.content_type or ""),
                           expected_version)
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)


@router.post("/changeovers/{record_id}/clear", response_model=dict)
def clear_changeover(record_id: uuid.UUID, body: ClearIn,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _require(db, user, "changeover:clear", "CLEAR", record_id)
    record = svc.clear_changeover(db, user, record_id, body.remarks,
                                  body.expected_version)
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)


@router.post("/changeovers/{record_id}/block", response_model=dict)
def block_changeover(record_id: uuid.UUID, body: BlockIn,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _require(db, user, "changeover:clear", "BLOCK", record_id)
    record = svc.block_changeover(db, user, record_id, body.reason,
                                  body.expected_version)
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)


@router.post("/changeovers/{record_id}/unblock", response_model=dict)
def unblock_changeover(record_id: uuid.UUID, body: ClearIn,
                       user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _require(db, user, "changeover:clear", "UNBLOCK", record_id)
    record = svc.unblock_changeover(db, user, record_id, body.remarks,
                                    body.expected_version)
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)


@router.post("/changeovers/{record_id}/cancel", response_model=dict)
def cancel_changeover(record_id: uuid.UUID, body: CancelIn,
                      user: models.User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _require(db, user, "changeover:create", "CANCEL", record_id)
    record = svc.cancel_changeover(
        db, user, record_id, body.reason,
        can_manage="changeover:clear" in user_permissions(user),
        expected_version=body.expected_version)
    db.commit()
    return svc.record_out(svc.get_record(db, record.id), detail=True)
