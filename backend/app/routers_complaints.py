"""Module 4 API — Customer Complaints & Debit Notes.

RBAC: complaints:read Inspector(assigned)/QE/QM/Admin(view);
complaints:manage QE/QM (create/status/close/evidence/debit
draft+edit+submit/erp-ref); debit_note:approve QM only with
server-side four-eyes. Administrator never manages or approves
financial notes; Store Receiver has no complaint access.
Mutating routes check permission manually so denied attempts are
audit-logged before the 403 (mirrors routers_ncr).
"""
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, Query, Response, \
    UploadFile
from pydantic import Field
from sqlalchemy.orm import Session

from . import complaint_service as svc
from . import models
from .database import get_db
from .deps import ApiError, get_current_user, require_permission, \
    user_permissions
from .schemas import RequestModel

router = APIRouter(tags=["complaints"])


class ComplaintCreate(RequestModel):
    customer_name: str = Field(min_length=1, max_length=255)
    part_id: uuid.UUID
    machine_id: uuid.UUID | None = None
    affected_lot_code: str | None = Field(default=None,
                                          max_length=128)
    reported_qty: int = Field(default=0, ge=0, le=10_000_000)
    severity: str = Field(default="MED", max_length=16)
    description: str = Field(min_length=1, max_length=4000)
    assigned_to: uuid.UUID | None = None


class ComplaintStatus(RequestModel):
    status: str = Field(min_length=1, max_length=16)


class ComplaintClose(RequestModel):
    closure_note: str | None = Field(default=None, max_length=2000)
    note: str | None = Field(default=None, max_length=2000)


class DebitLineIn(RequestModel):
    charge_type: str = Field(min_length=1, max_length=32)
    description: str = Field(min_length=1, max_length=512)
    qty: Decimal = Field(gt=0)
    rate_inr: Decimal = Field(ge=0)
    # No amount_inr/total fields: extra=forbid rejects any
    # client-computed money — the server computes totals.


class DebitCreate(RequestModel):
    complaint_id: uuid.UUID
    tax_note: str | None = Field(default=None, max_length=512)
    lines: list[DebitLineIn] = Field(min_length=1, max_length=100)


class DebitLinesPut(RequestModel):
    tax_note: str | None = Field(default=None, max_length=512)
    lines: list[DebitLineIn] = Field(min_length=1, max_length=100)


class DebitReject(RequestModel):
    note: str | None = Field(default=None, max_length=2000)


class DebitErpRef(RequestModel):
    erp_ref_no: str = Field(min_length=1, max_length=128)


def _require(db, user, permission, action, entity_id=None):
    if permission not in user_permissions(user):
        svc.deny(db, user, action, entity_id,
                 f"missing_permission:{permission}", 403,
                 "FORBIDDEN", f"Missing permission: {permission}")


@router.post("/complaints", response_model=dict, status_code=201)
def create_complaint(body: ComplaintCreate, response: Response,
                     user: models.User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "CREATE")
    complaint = svc.create_complaint(db, user, body.model_dump())
    db.commit()
    response.headers["Location"] = \
        f"/api/v1/complaints/{complaint.id}"
    return svc.complaint_out(db, svc._load(db, complaint.id),
                             detail=True)


@router.get("/complaints", response_model=dict)
def list_complaints(status: str | None = None,
                    severity: str | None = None,
                    customer: str | None = None,
                    part_id: uuid.UUID | None = None,
                    overdue: bool = False,
                    q: str | None = None,
                    page: int = Query(1, ge=1, le=100000),
                    page_size: int = Query(50, ge=1, le=200),
                    user: models.User = Depends(
                        require_permission("complaints:read")),
                    db: Session = Depends(get_db)):
    return svc.list_complaints(
        db, user, status=status, severity=severity,
        customer=customer, part_id=part_id, overdue=overdue, q=q,
        page=page, page_size=page_size)


@router.get("/complaints/{complaint_id}", response_model=dict)
def get_complaint(complaint_id: uuid.UUID,
                  user: models.User = Depends(
                      require_permission("complaints:read")),
                  db: Session = Depends(get_db)):
    complaint = svc.get_complaint(db, user, complaint_id)
    return svc.complaint_out(db, complaint, detail=True)


@router.patch("/complaints/{complaint_id}/status",
              response_model=dict)
def update_status(complaint_id: uuid.UUID, body: ComplaintStatus,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "STATUS", complaint_id)
    complaint = svc.update_status(db, user, complaint_id,
                                  body.model_dump())
    db.commit()
    return svc.complaint_out(db, svc._load(db, complaint.id),
                             detail=True)


@router.post("/complaints/{complaint_id}/evidence",
             response_model=dict, status_code=201)
async def upload_evidence(
        complaint_id: uuid.UUID,
        file: UploadFile = File(...),
        client_event_id: str | None = Form(default=None,
                                           max_length=128),
        user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db)):
    """Evidence upload: QE/QM (complaints:manage) or the assigned
    Inspector uploading containment photos from mobile
    (complaints:read + object scope, checked in the service)."""
    perms = user_permissions(user)
    if "complaints:manage" not in perms \
            and "complaints:read" not in perms:
        svc.deny(db, user, "EVIDENCE", complaint_id,
                 "missing_permission:complaints:read", 403,
                 "FORBIDDEN", "Missing permission: complaints:read")
    if "complaints:manage" not in perms:
        # Inspector path: must be assigned/owner/team (403 + audit
        # inside get_complaint); Admin view-only never uploads.
        roles = {r.code for r in user.roles}
        if "ADMINISTRATOR" in roles and not roles & {
                "INSPECTOR", "QUALITY_ENGINEER",
                "QUALITY_MANAGER"}:
            svc.deny(db, user, "EVIDENCE", complaint_id,
                     "admin_view_only", 403, "FORBIDDEN",
                     "Administrator is view-only on complaints")
    content = await file.read(svc.settings.max_photo_bytes + 1)
    complaint, meta, replayed = svc.add_evidence(
        db, user, complaint_id, content, file.content_type,
        client_event_id=client_event_id,
        original_name=file.filename)
    db.commit()
    out = svc.complaint_out(db, svc._load(db, complaint.id),
                            detail=True)
    out["evidence"] = {k: v for k, v in meta.items() if k != "key"}
    out["duplicate"] = replayed
    return out


@router.post("/complaints/{complaint_id}/close",
             response_model=dict)
def close_complaint(complaint_id: uuid.UUID,
                    body: ComplaintClose,
                    user: models.User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "CLOSE", complaint_id)
    complaint = svc.close_complaint(db, user, complaint_id,
                                    body.model_dump())
    db.commit()
    return svc.complaint_out(db, svc._load(db, complaint.id),
                             detail=True)


@router.post("/debit-notes", response_model=dict, status_code=201)
def create_debit(body: DebitCreate, response: Response,
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "DEBIT_CREATE")
    payload = body.model_dump()
    payload["lines"] = [ln.model_dump() for ln in body.lines]
    note = svc.create_debit(db, user, payload)
    db.commit()
    response.headers["Location"] = f"/api/v1/debit-notes/{note.id}"
    return svc.debit_out(svc._load_debit(db, note.id), detail=True)


@router.get("/debit-notes", response_model=dict)
def list_debits(status: str | None = None,
                complaint_id: uuid.UUID | None = None,
                page: int = Query(1, ge=1, le=100000),
                page_size: int = Query(50, ge=1, le=200),
                user: models.User = Depends(
                    require_permission("complaints:read")),
                db: Session = Depends(get_db)):
    return svc.list_debits(db, user, status=status,
                           complaint_id=complaint_id, page=page,
                           page_size=page_size)


@router.get("/debit-notes/{debit_id}", response_model=dict)
def get_debit(debit_id: uuid.UUID,
              user: models.User = Depends(
                  require_permission("complaints:read")),
              db: Session = Depends(get_db)):
    return svc.debit_out(svc.get_debit(db, user, debit_id),
                         detail=True)


@router.put("/debit-notes/{debit_id}/lines", response_model=dict)
def replace_lines(debit_id: uuid.UUID, body: DebitLinesPut,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "DEBIT_EDIT")
    payload = {"tax_note": body.tax_note,
               "lines": [ln.model_dump() for ln in body.lines]}
    note = svc.replace_lines(db, user, debit_id, payload)
    db.commit()
    return svc.debit_out(svc._load_debit(db, note.id), detail=True)


@router.post("/debit-notes/{debit_id}/submit", response_model=dict)
def submit_debit(debit_id: uuid.UUID,
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "DEBIT_SUBMIT")
    note = svc.submit_debit(db, user, debit_id)
    db.commit()
    return svc.debit_out(svc._load_debit(db, note.id), detail=True)


@router.post("/debit-notes/{debit_id}/approve", response_model=dict)
def approve_debit(debit_id: uuid.UUID,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    _require(db, user, "debit_note:approve", "DEBIT_APPROVE")
    note, copq = svc.approve_debit(db, user, debit_id)
    db.commit()
    out = svc.debit_out(svc._load_debit(db, note.id), detail=True)
    out["copq_emitted"] = copq["emitted"]
    out["copq_reason"] = copq["reason"]
    return out


@router.post("/debit-notes/{debit_id}/reject", response_model=dict)
def reject_debit(debit_id: uuid.UUID, body: DebitReject,
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _require(db, user, "debit_note:approve", "DEBIT_REJECT")
    note = svc.reject_debit(db, user, debit_id, body.model_dump())
    db.commit()
    return svc.debit_out(svc._load_debit(db, note.id), detail=True)


@router.patch("/debit-notes/{debit_id}/erp-ref",
              response_model=dict)
def set_erp_ref(debit_id: uuid.UUID, body: DebitErpRef,
                user: models.User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _require(db, user, "complaints:manage", "DEBIT_ERP_REF")
    note = svc.set_erp_ref(db, user, debit_id, body.model_dump())
    db.commit()
    return svc.debit_out(svc._load_debit(db, note.id), detail=True)


@router.get("/debit-notes/{debit_id}/pdf",
            responses={200: {"description": "Signed debit-note PDF",
                             "content": {"application/pdf": {
                                 "schema": {"type": "string",
                                            "format": "binary"}}}}})
def debit_pdf(debit_id: uuid.UUID,
              user: models.User = Depends(
                  require_permission("complaints:read")),
              db: Session = Depends(get_db)):
    note, content = svc.debit_pdf(db, user, debit_id)
    db.commit()  # audit entry for the PDF generation
    return Response(
        content=content, media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{note.dn_number}.pdf"',
                 "X-Content-Type-Options": "nosniff",
                 "Cache-Control": "private, no-store"})
