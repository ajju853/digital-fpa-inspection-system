"""Containment / Quarantine API (Phase 2).

RBAC: containment:read every role (Administrator view-only);
containment:create + containment:move Inspector/QE/QM (never Admin);
containment:release QE/QM only (Inspector cannot release/scrap,
Administrator view-only) + four-eyes holder != releaser.
Mutating routes check permission manually so a denied attempt is
audit-logged as CONTAINMENT_RELEASE_DENIED before the 403.
"""
import re
import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BeforeValidator, Field
from sqlalchemy.orm import Session

from . import containment_service as svc
from . import models
from .database import get_db
from .deps import ApiError, get_current_user, require_permission, \
    user_permissions
from .qr_labels import render_hold_tag_pdf
from .schemas import RequestModel
from .services import audit

router = APIRouter(tags=["containment"])


def _reject_non_number_qty(value):
    # Strict Decimal quantities: JSON numbers only. Booleans and
    # numeric strings are 422, never coerced; the service then
    # enforces Numeric(14,3) bounds, <=3dp and PCS/BIN integers.
    if isinstance(value, (bool, str)):
        raise ValueError("quantity must be a number")
    return value


Qty = Annotated[Decimal, BeforeValidator(_reject_non_number_qty)]
StrictVersion = Annotated[int, Field(strict=True, ge=1)]


class ContainmentCreate(RequestModel):
    client_event_id: str = Field(min_length=1, max_length=128)
    inspection_id: uuid.UUID | None = None
    ncr_id: uuid.UUID | None = None
    machine_id: uuid.UUID | None = None
    area_id: uuid.UUID | None = None
    part_id: uuid.UUID | None = None
    part_revision_id: uuid.UUID | None = None
    batch_lot: str | None = Field(default=None, max_length=128)
    material_lot: str | None = Field(default=None, max_length=128)
    supplier_lot: str | None = Field(default=None, max_length=128)
    internal_barcode: str | None = Field(default=None, max_length=128)
    external_barcode: str | None = Field(default=None, max_length=128)
    bin_card_barcode: str | None = Field(default=None, max_length=128)
    qty_initial: Qty | None = None
    qty: Qty | None = None
    qty_unit: str = Field(default="PCS", max_length=8)
    current_location: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=255)
    reason: str = Field(min_length=1, max_length=2000)


class ContainmentMove(RequestModel):
    to_location: str | None = Field(default=None, max_length=255)
    current_location: str | None = Field(default=None, max_length=255)
    remarks: str | None = Field(default=None, max_length=2000)
    photo_key: str | None = Field(default=None, max_length=512)
    # Mandatory: idempotency identity + optimistic-lock token.
    client_event_id: str = Field(min_length=1, max_length=128)
    expected_version: StrictVersion


class ContainmentDispose(RequestModel):
    disposition: str = Field(min_length=1, max_length=32)
    qty: Qty | None = None
    qty_released: Qty | None = None
    remarks: str | None = Field(default=None, max_length=2000)
    to_location: str | None = Field(default=None, max_length=255)
    photo_key: str | None = Field(default=None, max_length=512)
    # COPQ: labour hours behind a REWORK disposition (hours x rate).
    # Absent hours -> the COPQ entry stays honestly UNPRICED.
    rework_hours: Qty | None = None
    # Mandatory: idempotency identity + optimistic-lock token.
    client_event_id: str = Field(min_length=1, max_length=128)
    expected_version: StrictVersion


def _require(db, user, permission, action, record_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, record_id,
                 f"missing_permission:{permission}", 403, "FORBIDDEN",
                 f"Missing permission: {permission}")


@router.post("/containment", response_model=dict, status_code=201)
def create_containment(body: ContainmentCreate, response: Response,
                       user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    _require(db, user, "containment:create", "CREATE")
    record, replayed = svc.create_hold(db, user, body.model_dump())
    db.commit()
    response.headers["Location"] = f"/api/v1/containment/{record.id}"
    if replayed:
        response.status_code = 200
    out = svc.record_out(svc.get_record(db, record.id))
    out["duplicate"] = replayed
    return out


@router.get("/containment", response_model=dict)
def list_containment(status: str | None = None,
                     area_id: uuid.UUID | None = None,
                     machine_id: uuid.UUID | None = None,
                     part_id: uuid.UUID | None = None,
                     batch_lot: str | None = None,
                     aging_over_24h: bool = False,
                     q: str | None = None,
                     page: int = Query(1, ge=1, le=100000),
                     page_size: int = Query(50, ge=1, le=200),
                     user: models.User = Depends(
                         require_permission("containment:read")),
                     db: Session = Depends(get_db)):
    return svc.list_records(
        db, status=status, area_id=area_id, machine_id=machine_id,
        part_id=part_id, batch_lot=batch_lot,
        aging_over_24h=aging_over_24h, q=q, page=page,
        page_size=page_size)


@router.get("/containment/{record_id}", response_model=dict)
def get_containment(record_id: uuid.UUID,
                    user: models.User = Depends(
                        require_permission("containment:read")),
                    db: Session = Depends(get_db)):
    record = svc.get_record(db, record_id)
    movements = (db.query(svc.cm.QuarantineMovement)
                 .filter_by(quarantine_id=record.id)
                 .order_by(svc.cm.QuarantineMovement.created_at,
                           svc.cm.QuarantineMovement.id).all())
    return svc.record_out(record, movements=movements)


@router.post("/containment/{record_id}/move", response_model=dict)
def move_containment(record_id: uuid.UUID, body: ContainmentMove,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _require(db, user, "containment:move", "MOVE", record_id)
    record, replayed = svc.move_hold(db, user, record_id,
                                     body.model_dump())
    db.commit()
    out = svc.record_out(svc.get_record(db, record.id))
    out["duplicate"] = replayed
    return out


@router.post("/containment/{record_id}/dispose", response_model=dict)
def dispose_containment(record_id: uuid.UUID, body: ContainmentDispose,
                        user: models.User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    # Inspector/Admin denial is audited (CONTAINMENT_RELEASE_DENIED)
    # before 403; four-eyes/closed/NCR denials likewise in service.
    _require(db, user, "containment:release",
             (body.disposition or "DISPOSE").upper(), record_id)
    record, replayed = svc.dispose_hold(db, user, record_id,
                                        body.model_dump())
    db.commit()
    out = svc.record_out(svc.get_record(db, record.id))
    out["duplicate"] = replayed
    return out


@router.get("/containment/{record_id}/tag-pdf")
def containment_tag_pdf(record_id: uuid.UUID,
                        user: models.User = Depends(
                            require_permission("containment:read")),
                        db: Session = Depends(get_db)):
    record = svc.get_record(db, record_id)
    pdf = render_hold_tag_pdf(svc.record_out(record))
    audit(db, user, "QUARANTINE_TAG_DOWNLOADED", "quarantine_record",
          record.id, after={"hold_tag_no": record.hold_tag_no})
    db.commit()
    # Hold tags are server-generated, but never interpolate raw text
    # into a header (quote/CRLF would break Content-Disposition).
    safe_tag = re.sub(r"[^A-Za-z0-9._-]", "_", record.hold_tag_no) \
        or str(record.id)
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="hold-tag-{safe_tag}.pdf"'})
