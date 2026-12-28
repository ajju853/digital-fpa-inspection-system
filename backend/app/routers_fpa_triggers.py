"""API routes for (1) repeat-defect warning at inspection start and
(2) change-trigger FPA (production changes + FPA requirements).

RBAC (matrix QI No/Yes/Yes/View):
- operational repeat-defect warning read: repeat_defect_warning:read
  (every role; Inspector keeps the inspection-start warning without
  QI hub/alert access)
- warning/trigger config read: quality_alerts:read (QE/QM/Admin);
  config update: quality_alerts:manage (QE/QM only, Admin view-only)
- record production change / link inspection: inspections:create
  (Inspector/QE/QM; Admin view-only)
- read changes/requirements: inspections:read (+ object-level rules below)
- QE review of a requirement: inspections:review (QE/QM only; Admin is
  excluded by separation of duties)

Object-level rules: a non-reviewer sees only production changes they
recorded (detail of another user's change is 404, like inspections);
pending FPA requirements are an operational work queue visible to anyone
who can read inspections, but the embedded full change event follows the
same owner/reviewer rule (redacted otherwise). Linking requires owning
the inspection unless the user is a reviewer/review-queue reader.
"""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from pydantic import Field, field_validator
from sqlalchemy.orm import Session, joinedload

from . import change_trigger as ct
from . import fpa_trigger_models as tm
from . import models
from .database import get_db
from .deps import ApiError, require_permission, user_permissions
from .repeat_defect_warning import (repeat_defect_warning, save_warning_config,
                                    warning_config)
from .schemas import RequestModel
from .services import audit

router = APIRouter(tags=["fpa-triggers"])


# ---------------- schemas ----------------
class WarningConfigUpdate(RequestModel):
    window_hours: int = Field(ge=1, le=24 * 90)
    min_repeat_count: int = Field(ge=1, le=100)
    lookback_inspections: int = Field(ge=1, le=50)
    note: str | None = Field(default=None, max_length=1000)


class ProductionChangeCreate(RequestModel):
    client_event_id: str = Field(min_length=1, max_length=128)
    machine_id: uuid.UUID
    part_id: uuid.UUID | None = None
    part_revision_id: uuid.UUID | None = None
    change_types: list[str] = Field(min_length=1, max_length=5)
    previous_mould: str | None = Field(default=None, max_length=128)
    new_mould: str | None = Field(default=None, max_length=128)
    previous_material: str | None = Field(default=None, max_length=128)
    new_material: str | None = Field(default=None, max_length=128)
    previous_operator: str | None = Field(default=None, max_length=128)
    new_operator: str | None = Field(default=None, max_length=128)
    previous_shift: str | None = Field(default=None, max_length=64)
    new_shift: str | None = Field(default=None, max_length=64)
    operator_name: str | None = Field(default=None, max_length=128)
    shift_name: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=2000)
    occurred_at: datetime | None = None

    @field_validator("change_types")
    @classmethod
    def _check_types(cls, v):
        cleaned = []
        for item in v:
            code = str(item).strip().upper()
            if code not in tm.CHANGE_TYPES:
                raise ValueError(f"unknown change type: {item}")
            if code not in cleaned:
                cleaned.append(code)
        return cleaned


class RequirementReview(RequestModel):
    action: str = Field(pattern="^(CONFIRM|WAIVE)$")
    remarks: str | None = Field(default=None, max_length=2000)


class RequirementLink(RequestModel):
    inspection_id: uuid.UUID


class TriggerConfigUpdate(RequestModel):
    rules: dict[str, dict]
    exclusions: dict[str, list[str]] = Field(default_factory=dict)
    minimum_conditions: dict[str, bool] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("rules")
    @classmethod
    def _check_rules(cls, v):
        unknown = set(v) - set(tm.CHANGE_TYPES)
        if unknown:
            raise ValueError(f"unknown trigger types: {sorted(unknown)}")
        normalized = {}
        for change_type in tm.CHANGE_TYPES:
            rule = v.get(change_type) or {}
            if not isinstance(rule, dict) or set(rule) - {"enabled"}:
                raise ValueError(f"rule {change_type} may only contain 'enabled'")
            normalized[change_type] = {"enabled": bool(rule.get("enabled", False))}
        return normalized

    @field_validator("exclusions")
    @classmethod
    def _check_exclusions(cls, v):
        unknown = set(v) - {"machine_ids", "part_ids", "area_ids"}
        if unknown:
            raise ValueError(f"unknown exclusion keys: {sorted(unknown)}")
        normalized = {}
        for key in ("machine_ids", "part_ids", "area_ids"):
            values = []
            for item in v.get(key, []):
                values.append(str(uuid.UUID(str(item))))  # validates UUID shape
            normalized[key] = values
        return normalized

    @field_validator("minimum_conditions")
    @classmethod
    def _check_minimum(cls, v):
        allowed = {"require_reason", "suppress_duplicate_pending",
                   "suppress_if_approved_fpa_after_change"}
        unknown = set(v) - allowed
        if unknown:
            raise ValueError(f"unknown minimum conditions: {sorted(unknown)}")
        return {key: bool(v.get(key, True)) for key in allowed}


# ---------------- helpers ----------------
def _is_reviewer(user) -> bool:
    return bool({"inspections:review", "review_queue:read"} & user_permissions(user))


def _can_see_change_reason(user, requirement) -> bool:
    """Owner/reviewer rule for the change event's reason (see
    ct.requirement_out): the recorder or a reviewer/review-queue
    reader; other inspectors get change_reason=null in the queue."""
    event = requirement.change_event if requirement else None
    return bool(event and (_is_reviewer(user)
                           or event.changed_by == user.id))


def _get_machine_or_404(db: Session, machine_id: uuid.UUID) -> models.Machine:
    machine = (db.query(models.Machine).options(joinedload(models.Machine.area))
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if not machine:
        raise ApiError(404, "NOT_FOUND", "Machine not found")
    return machine


def _resolve_part(db: Session, part_id, part_revision_id):
    if part_revision_id:
        revision = (db.query(models.PartRevision)
                    .options(joinedload(models.PartRevision.part))
                    .filter(models.PartRevision.id == part_revision_id).first())
        if not revision:
            raise ApiError(422, "VALIDATION_ERROR", "Part revision not found",
                           {"fields": {"part_revision_id": ["not found"]}})
        if part_id and part_id != revision.part_id:
            raise ApiError(422, "VALIDATION_ERROR",
                           "part_id does not match part_revision_id",
                           {"fields": {"part_id": ["mismatch with revision"]}})
        return revision.part
    if part_id:
        part = db.query(models.Part).filter(
            models.Part.id == part_id, models.Part.deleted_at.is_(None)).first()
        if not part:
            raise ApiError(422, "VALIDATION_ERROR", "Part not found",
                           {"fields": {"part_id": ["not found"]}})
        return part
    return None


# ---------------- Feature 1: repeat-defect warning ----------------
@router.get("/repeat-defect-warning/config", response_model=dict)
def get_warning_config(user: models.User = Depends(
        require_permission("quality_alerts:read")),
        db: Session = Depends(get_db)):
    cfg = warning_config(db)
    return {**cfg, "disclaimer": "Configured warning window/threshold — "
            "proposed/DEMO defaults are not official factory limits. "
            "The warning never blocks an inspection and never pre-marks NG."}


@router.put("/repeat-defect-warning/config", response_model=dict)
def put_warning_config(body: WarningConfigUpdate,
                       user: models.User = Depends(
                           require_permission("quality_alerts:manage")),
                       db: Session = Depends(get_db)):
    cfg = save_warning_config(db, user, body.model_dump())
    audit(db, user, "REPEAT_DEFECT_WARNING_CONFIG_UPDATED",
          "repeat_defect_warning_config", None,
          after={"window_hours": cfg["window_hours"],
                 "min_repeat_count": cfg["min_repeat_count"],
                 "lookback_inspections": cfg["lookback_inspections"],
                 "is_demo": cfg["is_demo"]})
    db.commit()
    return get_warning_config(user=user, db=db)


@router.get("/machines/{machine_id}/repeat-defects", response_model=dict)
def machine_repeat_defects(machine_id: uuid.UUID,
                           part_id: uuid.UUID | None = None,
                           part_revision_id: uuid.UUID | None = None,
                           window_hours: int | None = Query(default=None, ge=1, le=24 * 90),
                           lookback: int | None = Query(default=None, ge=1, le=50),
                           user: models.User = Depends(
                               require_permission("repeat_defect_warning:read")),
                           db: Session = Depends(get_db)):
    """Previous-NG warning for starting an inspection on this machine.
    Read-only and non-blocking; empty history returns empty scopes."""
    machine = _get_machine_or_404(db, machine_id)
    part = _resolve_part(db, part_id, part_revision_id)
    return repeat_defect_warning(db, user, machine=machine, part=part,
                                 window_hours=window_hours, lookback=lookback)


@router.get("/inspections/{inspection_id}/previous-defects", response_model=dict)
def inspection_previous_defects(inspection_id: uuid.UUID,
                                window_hours: int | None = Query(default=None, ge=1, le=24 * 90),
                                lookback: int | None = Query(default=None, ge=1, le=50),
                                user: models.User = Depends(
                                    require_permission("repeat_defect_warning:read")),
                                db: Session = Depends(get_db)):
    """Previous-NG warning in the context of an existing (draft) inspection.
    Object-level: owner or reviewer/review-queue only, else 404. The
    inspection itself is excluded and is never modified by this call."""
    insp = (db.query(models.Inspection)
            .options(joinedload(models.Inspection.machine),
                     joinedload(models.Inspection.part_revision)
                     .joinedload(models.PartRevision.part))
            .filter(models.Inspection.id == inspection_id).first())
    if not insp or not (_is_reviewer(user) or insp.inspector_id == user.id):
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    part = insp.part_revision.part if insp.part_revision else None
    result = repeat_defect_warning(
        db, user, machine=insp.machine, part=part,
        exclude_inspection_id=insp.id,
        window_hours=window_hours, lookback=lookback)
    result["inspection_id"] = str(insp.id)
    result["inspection_status"] = insp.status
    return result


# ---------------- Feature 2: change-trigger FPA ----------------
@router.get("/change-trigger-config", response_model=dict)
def get_trigger_config(user: models.User = Depends(
        require_permission("quality_alerts:read")),
        db: Session = Depends(get_db)):
    cfg = ct.ensure_trigger_config(db)
    db.commit()
    return ct.config_out(cfg)


@router.put("/change-trigger-config", response_model=dict)
def put_trigger_config(body: TriggerConfigUpdate,
                       user: models.User = Depends(
                           require_permission("quality_alerts:manage")),
                       db: Session = Depends(get_db)):
    cfg = ct.update_trigger_config(db, user, body.model_dump())
    db.commit()
    return ct.config_out(cfg)


@router.post("/production-changes", response_model=dict, status_code=201)
def create_production_change(body: ProductionChangeCreate, response: Response,
                             user: models.User = Depends(
                                 require_permission("inspections:create")),
                             db: Session = Depends(get_db)):
    """Record a production change and evaluate trigger rules.

    Idempotent on client_event_id: a replay returns 200 with
    `duplicate: true` and the original event/requirement — never a second
    requirement or notification for the same event.
    """
    event, created = ct.record_change(db, user, body.model_dump())
    db.commit()
    out = ct.change_event_out(ct.get_event(db, event.id))
    out["duplicate"] = not created
    requirement = ct.get_requirement(db, event.requirement.id) \
        if event.requirement else None
    # The recorder (a replay by anyone else conflicts in record_change)
    # may see their own change_reason.
    out["requirement"] = (ct.requirement_out(
        requirement, can_see_change_reason=True) if requirement else None)
    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/production-changes/{event.id}"
    return out


@router.get("/production-changes", response_model=dict)
def list_production_changes(machine_id: uuid.UUID | None = None,
                            fpa_required: bool | None = None,
                            limit: int = Query(50, ge=1, le=200),
                            user: models.User = Depends(
                                require_permission("inspections:read")),
                            db: Session = Depends(get_db)):
    q = ct._event_query(db)
    if not _is_reviewer(user):
        q = q.filter(tm.ProductionChangeEvent.changed_by == user.id)
    if machine_id:
        q = q.filter(tm.ProductionChangeEvent.machine_id == machine_id)
    if fpa_required is not None:
        q = q.filter(tm.ProductionChangeEvent.fpa_required.is_(fpa_required))
    rows = q.order_by(tm.ProductionChangeEvent.occurred_at.desc(),
                      tm.ProductionChangeEvent.id.desc()).limit(limit).all()
    return {"data": [ct.change_event_out(r) for r in rows]}


@router.get("/production-changes/{event_id}", response_model=dict)
def get_production_change(event_id: uuid.UUID,
                          user: models.User = Depends(
                              require_permission("inspections:read")),
                          db: Session = Depends(get_db)):
    event = ct.get_event(db, event_id)
    if not event or not (_is_reviewer(user) or event.changed_by == user.id):
        raise ApiError(404, "NOT_FOUND", "Production change not found")
    out = ct.change_event_out(event)
    # Already gated to recorder/reviewer above.
    out["requirement"] = (ct.requirement_out(
        ct.get_requirement(db, event.requirement.id),
        can_see_change_reason=True) if event.requirement else None)
    return out


@router.get("/fpa-requirements", response_model=dict)
def list_fpa_requirements(status: str | None = None,
                          machine_id: uuid.UUID | None = None,
                          part_id: uuid.UUID | None = None,
                          limit: int = Query(100, ge=1, le=500),
                          user: models.User = Depends(
                              require_permission("inspections:read")),
                          db: Session = Depends(get_db)):
    """Pending-requirements work queue (default: open PENDING/CONFIRMED)."""
    q = ct._requirement_query(db)
    if status:
        statuses = [s.strip().upper() for s in status.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in tm.REQUIREMENT_STATUSES]
        if invalid:
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown status: {invalid}",
                           {"fields": {"status": ["unknown value"]}})
        q = q.filter(tm.FpaRequirement.status.in_(statuses))
    else:
        q = q.filter(tm.FpaRequirement.status.in_(tm.OPEN_REQUIREMENT_STATUSES))
    if machine_id:
        q = q.filter(tm.FpaRequirement.machine_id == machine_id)
    if part_id:
        q = q.filter(tm.FpaRequirement.part_id == part_id)
    rows = q.order_by(tm.FpaRequirement.created_at.desc()).limit(limit).all()
    return {"data": [ct.requirement_out(
        r, can_see_change_reason=_can_see_change_reason(user, r))
        for r in rows]}


@router.get("/fpa-requirements/{requirement_id}", response_model=dict)
def get_fpa_requirement(requirement_id: uuid.UUID,
                        user: models.User = Depends(
                            require_permission("inspections:read")),
                        db: Session = Depends(get_db)):
    requirement = ct.get_requirement(db, requirement_id)
    if not requirement:
        raise ApiError(404, "NOT_FOUND", "FPA requirement not found")
    out = ct.requirement_out(
        requirement,
        can_see_change_reason=_can_see_change_reason(user, requirement))
    event = ct.get_event(db, requirement.change_event_id)
    # Object-level rule must match GET /production-changes/{id}: the full
    # change event (operator, mould/material, reason, notes) is visible
    # only to its recorder or a reviewer/review-queue reader. Other
    # inspectors see the work-queue requirement fields, not the event —
    # embedding it here was an IDOR bypass of that 404.
    if event and (_is_reviewer(user) or event.changed_by == user.id):
        out["change_event"] = ct.change_event_out(event)
    else:
        out["change_event"] = None
    return out


@router.post("/fpa-requirements/{requirement_id}/review", response_model=dict)
def review_fpa_requirement(requirement_id: uuid.UUID, body: RequirementReview,
                           user: models.User = Depends(
                               require_permission("inspections:review")),
                           db: Session = Depends(get_db)):
    """QE review: CONFIRM the requirement stands, or WAIVE with remarks.
    Never approves an inspection; never deletes the requirement/event."""
    requirement = ct.get_requirement(db, requirement_id)
    if not requirement:
        raise ApiError(404, "NOT_FOUND", "FPA requirement not found")
    ct.review_requirement(db, user, requirement, body.action, body.remarks)
    db.commit()
    # Reviewer (inspections:review) may see the change_reason.
    return ct.requirement_out(ct.get_requirement(db, requirement_id),
                              can_see_change_reason=True)


@router.post("/fpa-requirements/{requirement_id}/link-inspection",
             response_model=dict)
def link_fpa_requirement(requirement_id: uuid.UUID, body: RequirementLink,
                         user: models.User = Depends(
                             require_permission("inspections:create")),
                         db: Session = Depends(get_db)):
    """Fulfil a requirement with a submitted FPA inspection. The linked
    inspection is not modified (no auto-approve, approved FPA untouched)."""
    requirement = ct.get_requirement(db, requirement_id)
    if not requirement:
        raise ApiError(404, "NOT_FOUND", "FPA requirement not found")
    inspection = db.query(models.Inspection).filter(
        models.Inspection.id == body.inspection_id).first()
    if not inspection or not (_is_reviewer(user)
                              or inspection.inspector_id == user.id):
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    ct.link_inspection(db, user, requirement, inspection)
    db.commit()
    linked = ct.get_requirement(db, requirement_id)
    return ct.requirement_out(
        linked, can_see_change_reason=_can_see_change_reason(user, linked))
