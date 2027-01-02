"""COPQ Cockpit API (Module 3).

RBAC: copq:read QE/QM/Administrator (Admin view-only financial;
Inspector + Store Receiver 403 — denied attempts are audit-logged by
require_permission). copq:configure QM only: cost master / rates are
quality-owned financial configuration, never Admin/QE edits.
No AI extractor is registered for COPQ data (see copq_models).
"""
import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BeforeValidator, Field
from sqlalchemy.orm import Session

from . import copq_service as svc
from . import models
from .database import get_db
from .deps import ApiError, require_permission
from .schemas import RequestModel
from .services import audit

router = APIRouter(prefix="/copq", tags=["copq"])


def _reject_non_number(value):
    # Strict Decimal money: JSON numbers only, never coerced strings.
    if isinstance(value, (bool, str)):
        raise ValueError("amount must be a number")
    return value


Money = Annotated[Decimal, BeforeValidator(_reject_non_number)]


class CostMasterCreate(RequestModel):
    part_id: uuid.UUID
    standard_cost_inr: Money
    salvage_value_inr: Money = Decimal("0")
    effective_from: str | None = Field(default=None, max_length=10)
    is_demo: bool = False
    reprice_unpriced: bool = False


class RateCreate(RequestModel):
    rate_type: str = Field(min_length=1, max_length=32)
    area_id: uuid.UUID | None = None
    rate_inr_per_hr: Money
    effective_from: str | None = Field(default=None, max_length=10)
    is_demo: bool = False
    reprice_unpriced: bool = False


@router.get("/summary", response_model=dict)
def copq_summary(period: str = Query("30d", max_length=16),
                 user: models.User = Depends(
                     require_permission("copq:read")),
                 db: Session = Depends(get_db)):
    return svc.summary(db, period)


@router.get("/pareto", response_model=dict)
def copq_pareto(period: str = Query("30d", max_length=16),
                group_by: str = Query("defect", max_length=16),
                limit: int = Query(5, ge=1, le=50),
                user: models.User = Depends(
                    require_permission("copq:read")),
                db: Session = Depends(get_db)):
    return svc.pareto(db, period=period, group_by=group_by, limit=limit)


@router.get("/ledger", response_model=dict)
def copq_ledger(status: str = Query("ALL", max_length=16),
                cursor: str | None = Query(None, max_length=512),
                limit: int = Query(50, ge=1, le=200),
                user: models.User = Depends(
                    require_permission("copq:read")),
                db: Session = Depends(get_db)):
    return svc.ledger_page(db, status=status, cursor=cursor,
                           limit=limit)


@router.get("/cost-master", response_model=dict)
def list_cost_master(user: models.User = Depends(
        require_permission("copq:read")),
        db: Session = Depends(get_db)):
    return {"data": svc.list_cost_masters(db),
            "rates": svc.list_rates(db)}


@router.post("/cost-master", response_model=dict, status_code=201)
def create_cost_master(body: CostMasterCreate, response: Response,
                       user: models.User = Depends(
                           require_permission("copq:configure")),
                       db: Session = Depends(get_db)):
    out = svc.create_cost_master(db, user, body.model_dump())
    db.commit()
    response.headers["Location"] = f"/api/v1/copq/cost-master/{out['id']}"
    return out


@router.post("/rates", response_model=dict, status_code=201)
def create_rate(body: RateCreate, response: Response,
                user: models.User = Depends(
                    require_permission("copq:configure")),
                db: Session = Depends(get_db)):
    out = svc.create_rate(db, user, body.model_dump())
    db.commit()
    response.headers["Location"] = f"/api/v1/copq/rates/{out['id']}"
    return out


@router.get("/export", responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {"schema": {"type": "string", "format": "binary"}}}}})
def copq_export(format: str = Query("xlsx", max_length=8),
                period: str = Query("30d", max_length=16),
                user: models.User = Depends(
                    require_permission("copq:read")),
                db: Session = Depends(get_db)):
    fmt = format.strip().lower()
    if fmt not in ("pdf", "xlsx"):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown format",
                       {"fields": {"format": ["pdf or xlsx"]}})
    # Validate period before building/auditing anything.
    svc.period_bounds(period)
    if fmt == "pdf":
        content = svc.build_export_pdf(db, period)
        media = "application/pdf"
    else:
        content = svc.build_export_xlsx(db, period)
        media = ("application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.sheet")
    audit(db, user, "COPQ_EXPORT_DOWNLOADED", "copq_ledger", None,
          after={"format": fmt, "period": period})
    db.commit()
    return Response(
        content=content, media_type=media,
        headers={"Content-Disposition":
                 f'attachment; filename="copq-{period}.{fmt}"'})
