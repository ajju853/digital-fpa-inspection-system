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
from pydantic import Field, StrictBool, StrictInt, field_validator
from sqlalchemy.orm import Session, joinedload

from . import change_trigger as ct
from . import fpa_trigger_models as tm
from . import models
from . import release_gate as rg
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
    change_types: list[str] = Field(min_length=1, max_length=6)
    previous_mould: str | None = Field(default=None, max_length=128)
    new_mould: str | None = Field(default=None, max_length=128)
    previous_material: str | None = Field(default=None, max_length=128)
    new_material: str | None = Field(default=None, max_length=128)
    previous_operator: str | None = Field(default=None, max_length=128)
    new_operator: str | None = Field(default=None, max_length=128)
    previous_shift: str | None = Field(default=None, max_length=64)
    new_shift: str | None = Field(default=None, max_length=64)
    previous_process: str | None = Field(default=None, max_length=128)
    new_process: str | None = Field(default=None, max_length=128)
    operator_name: str | None = Field(default=None, max_length=128)
    shift_name: str | None = Field(default=None, max_length=64)
    # Batch/lot scope of the change: an approved FPA for a different
    # batch never suppresses this change's requirement.
    batch_lot: str | None = Field(default=None, max_length=128)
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
    """Partial update: omitted rules/conditions/exclusions preserve
    their current values (omitting PROCESS never disables it).
    Provided flags are strictly boolean — "false"/0/1 are rejected,
    never coerced. Merging happens in ct.update_trigger_config."""
    rules: dict[str, dict] | None = None
    exclusions: dict[str, list[str]] | None = None
    minimum_conditions: dict[str, StrictBool] | None = None
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("rules")
    @classmethod
    def _check_rules(cls, v):
        if v is None:
            raise ValueError("rules cannot be null; omit it to preserve")
        unknown = set(v) - set(tm.CHANGE_TYPES)
        if unknown:
            raise ValueError(f"unknown trigger types: {sorted(unknown)}")
        normalized = {}
        for change_type, rule in v.items():
            if not isinstance(rule, dict) or set(rule) - {"enabled"} \
                    or type(rule.get("enabled")) is not bool:
                raise ValueError(
                    f"rule {change_type} must be "
                    "{'enabled': true|false}")
            normalized[change_type] = {"enabled": rule["enabled"]}
        return normalized

    @field_validator("exclusions")
    @classmethod
    def _check_exclusions(cls, v):
        if v is None:
            raise ValueError("exclusions cannot be null; omit to preserve")
        unknown = set(v) - {"machine_ids", "part_ids", "area_ids"}
        if unknown:
            raise ValueError(f"unknown exclusion keys: {sorted(unknown)}")
        normalized = {}
        for key, items in v.items():
            values = []
            for item in items:
                values.append(str(uuid.UUID(str(item))))
            normalized[key] = values
        return normalized

    @field_validator("minimum_conditions")
    @classmethod
    def _check_minimum(cls, v):
        if v is None:
            raise ValueError(
                "minimum_conditions cannot be null; omit to preserve")
        allowed = {"require_reason", "suppress_duplicate_pending",
                   "suppress_if_approved_fpa_after_change"}
        unknown = set(v) - allowed
        if unknown:
            raise ValueError(f"unknown minimum conditions: {sorted(unknown)}")
        return dict(v)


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
    cfg = ct.update_trigger_config(
        db, user, body.model_dump(exclude_unset=True))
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


# ---------------- Phase 1: FPA validity policy + release gate ----------------
class ValidityPolicyUpdate(RequestModel):
    """Partial update: omitted fields (flags included) preserve the
    current policy. Strict types only — "12", 12.0, 1-for-true and
    "false" are rejected, never coerced. The merged policy is
    validated in rg.update_validity_policy (incl.
    expiring_soon_minutes <= validity_hours * 60)."""
    validity_hours: StrictInt | None = Field(default=None, ge=1, le=24 * 30)
    expiring_soon_minutes: StrictInt | None = Field(
        default=None, ge=0, le=24 * 60)
    expire_on_shift_change: StrictBool | None = None
    block_on_expired: StrictBool | None = None
    block_on_missing_fpa: StrictBool | None = None
    block_on_open_requirement: StrictBool | None = None
    block_on_quarantine: StrictBool | None = None
    block_on_changeover: StrictBool | None = None
    note: str | None = Field(default=None, max_length=1000)


class ReleaseCheckRequest(RequestModel):
    # Release-gate key: machine (path) + part + batch/lot + revision.
    part_id: uuid.UUID | None = None
    part_revision_id: uuid.UUID | None = None
    batch_lot: str | None = Field(default=None, max_length=128)
    # SQM-2: linked material lot; unapproved/expired lot blocks
    # with RAW_MATERIAL_NOT_APPROVED / RAW_MATERIAL_EXPIRED.
    material_batch_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


@router.get("/fpa-triggers/validity-policy", response_model=dict)
def get_validity_policy(user: models.User = Depends(
        require_permission("quality_alerts:read")),
        db: Session = Depends(get_db)):
    """QE/QM/Admin view (Admin view-only)."""
    policy = rg.ensure_validity_policy(db)
    db.commit()
    return rg.policy_out(policy)


@router.put("/fpa-triggers/validity-policy", response_model=dict)
def put_validity_policy(body: ValidityPolicyUpdate,
                        user: models.User = Depends(
                            require_permission("fpa_validity:manage")),
                        db: Session = Depends(get_db)):
    """QE/QM only (fpa_validity:manage); Administrator view-only,
    Inspector cannot configure validity. Denied attempts are audited
    by require_permission before the 403."""
    values = body.model_dump(exclude_unset=True)
    null_fields = {k: ["cannot be null"] for k, v in values.items()
                   if v is None and k != "note"}
    if null_fields:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Invalid FPA validity policy",
                       {"fields": null_fields})
    policy = rg.update_validity_policy(db, user, values)
    db.commit()
    return rg.policy_out(policy)


@router.get("/machines/{machine_id}/release-gate", response_model=dict)
def machine_release_gate(machine_id: uuid.UUID,
                         part_id: uuid.UUID | None = None,
                         part_revision_id: uuid.UUID | None = None,
                         batch_lot: str | None = None,
                         material_batch_id: uuid.UUID | None = None,
                         user: models.User = Depends(
                             require_permission("release_gate:read")),
                         db: Session = Depends(get_db)):
    """Read-only gate state for every role (validity badge / status).
    Summary scope may omit part/batch/revision; a deleted/inactive
    part or non-current revision returns a BLOCKED gate (not a 422),
    and a blank batch_lot never matches an approval."""
    _get_machine_or_404(db, machine_id)
    result = rg.evaluate_machine_release(
        db, machine_id, part_id, batch_lot=batch_lot,
        part_revision_id=part_revision_id,
        material_batch_id=material_batch_id)
    db.commit()  # persist a first-run DEMO policy row, like config GET
    return result


@router.get("/fpa-triggers/release-status", response_model=dict)
def release_status(user: models.User = Depends(
        require_permission("release_gate:read")),
        db: Session = Depends(get_db)):
    """Release Status table: gate state for every active machine
    (machine scope, no part) in one call instead of N gate calls."""
    machines = (db.query(models.Machine)
                .filter(models.Machine.is_active.is_(True),
                        models.Machine.deleted_at.is_(None))
                .order_by(models.Machine.code).all())
    rows = [rg.evaluate_machine_release(db, m.id) for m in machines]
    policy = rg.ensure_validity_policy(db)
    db.commit()
    return {"data": rows, "policy": rg.policy_out(policy)}


@router.post("/machines/{machine_id}/release-check", response_model=dict)
def machine_release_check(machine_id: uuid.UUID,
                          body: ReleaseCheckRequest | None = None,
                          user: models.User = Depends(
                              require_permission("release_gate:release")),
                          db: Session = Depends(get_db)):
    """Production release check: QE/QM only (release_gate:release);
    Inspector cannot release and Administrator is view-only — denied
    attempts are audited by require_permission before the 403.
    The FULL gate key is required: part_id + part_revision_id +
    non-blank batch_lot. A machine/part-only check can never release
    production (409 PRODUCTION_RELEASE_BLOCKED with
    RELEASE_KEY_INCOMPLETE, audit-logged as blocked). A blocked gate is
    audit-logged, then 409 PRODUCTION_RELEASE_BLOCKED. This never
    approves an inspection."""
    machine = _get_machine_or_404(db, machine_id)
    part_id = body.part_id if body else None
    part_revision_id = body.part_revision_id if body else None
    batch_lot = body.batch_lot if body else None
    missing = {}
    if not part_id:
        missing["part_id"] = ["required for release check (full gate key)"]
    if not part_revision_id:
        missing["part_revision_id"] = [
            "required for release check (full gate key)"]
    if not (batch_lot or "").strip():
        missing["batch_lot"] = [
            "required non-blank for release check (full gate key)"]
    result = rg.evaluate_machine_release(
        db, machine_id, part_id, batch_lot=batch_lot,
        part_revision_id=part_revision_id,
        material_batch_id=body.material_batch_id if body else None)
    if missing:
        result = {**result, "state": "BLOCKED", "can_release": False,
                  "blocking_reasons": result["blocking_reasons"] + [{
                      "code": "RELEASE_KEY_INCOMPLETE",
                      "message": "Release check requires the full gate "
                                 "key: part + revision + non-blank "
                                 "batch/lot",
                      "missing_fields": sorted(missing)}]}
    audit(db, user,
          "PRODUCTION_RELEASE_CHECK_PASSED" if result["can_release"]
          else "PRODUCTION_RELEASE_BLOCKED",
          "machine", machine.id,
          after={"state": result["state"],
                 "can_release": result["can_release"],
                 "part_id": result["part_id"],
                 "batch_lot": result["batch_lot"],
                 "part_revision_id": result["part_revision_id"],
                 "material_batch_id": result.get("material_batch_id"),
                 "internal_lot_code": result.get("internal_lot_code"),
                 "blocking_reasons": result["blocking_reasons"],
                 "valid_until": result["valid_until"],
                 "note": body.note if body else None})
    db.commit()
    if missing:
        raise ApiError(409, "PRODUCTION_RELEASE_BLOCKED",
                       "Release check requires the full gate key: "
                       "part_id + part_revision_id + non-blank batch_lot",
                       {"fields": missing, "release_gate": result})
    if not result["can_release"]:
        raise ApiError(409, "PRODUCTION_RELEASE_BLOCKED",
                       "Production release is blocked by the FPA "
                       "release gate", {"release_gate": result})
    return result
