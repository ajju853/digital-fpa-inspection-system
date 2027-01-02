"""Change-Trigger FPA service: production change -> rule evaluation ->
PENDING FPA requirement -> in-app notification -> QE review / fulfilment.

Rules are configuration, never invented factory standards: shipped
defaults are proposed/DEMO and labelled as such. In particular a SHIFT
change does NOT raise an FPA requirement by default — Quality must
explicitly enable that rule. MOULD / MATERIAL / OPERATOR default enabled
as proposed starting points for Quality to confirm or disable.

Invariants:
- The same event (client_event_id) never creates a second event or a
  second requirement; replays return the original record.
- A requirement is linked 1:1 to its change event (unique FK).
- Nothing here approves, edits or deletes an inspection. An already
  APPROVED FPA after the change suppresses a new requirement (configurable)
  and is left byte-for-byte untouched.
- Notifications are in-app only (existing Notification table via
  notify_role); no external channel is contacted.
- Every state change is audited (existing hash-chained AuditLog).
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session, joinedload

from . import fpa_trigger_models as tm
from . import models
from .deps import ApiError
from .intelligence.common import aware
from .schemas import utc_iso
from .services import audit, notify_role

# Proposed defaults — Quality must confirm official trigger rules.
# SHIFT defaults OFF: a shift change alone is not assumed to need FPA.
DEMO_TRIGGER_CONFIG = {
    "rules": {
        "MOULD": {"enabled": True},
        "MATERIAL": {"enabled": True},
        "OPERATOR": {"enabled": True},
        "SHIFT": {"enabled": False},
        "PROCESS": {"enabled": True},
        "OTHER": {"enabled": False},
    },
    "exclusions": {"machine_ids": [], "part_ids": [], "area_ids": []},
    "minimum_conditions": {
        "require_reason": True,
        "suppress_duplicate_pending": True,
        "suppress_if_approved_fpa_after_change": True,
    },
    "note": ("DEMO proposed trigger rules — Quality must confirm official rules. "
             "Shift-change trigger defaults OFF (not assumed). Process-change trigger defaults ON as a proposed rule."),
}


def ensure_trigger_config(db: Session) -> tm.ChangeTriggerConfig:
    cfg = (db.query(tm.ChangeTriggerConfig).filter_by(is_active=True)
           .order_by(tm.ChangeTriggerConfig.version.desc()).first())
    if cfg:
        return cfg
    cfg = tm.ChangeTriggerConfig(
        version=1, is_active=True, is_demo=True,
        rules={k: dict(v) for k, v in DEMO_TRIGGER_CONFIG["rules"].items()},
        exclusions={k: list(v) for k, v in DEMO_TRIGGER_CONFIG["exclusions"].items()},
        minimum_conditions=dict(DEMO_TRIGGER_CONFIG["minimum_conditions"]),
        note=DEMO_TRIGGER_CONFIG["note"])
    db.add(cfg)
    db.flush()
    return cfg


def _config_is_demo(values: dict, current: tm.ChangeTriggerConfig) -> bool:
    """Saving unchanged DEMO values keeps is_demo=True (never relabel
    proposed rules as official because someone pressed save)."""
    def core(rules, exclusions, minimum):
        return (rules, exclusions, minimum)
    if core(values["rules"], values["exclusions"], values["minimum_conditions"]) == \
            core(current.rules, current.exclusions, current.minimum_conditions):
        return bool(current.is_demo)
    return core(values["rules"], values["exclusions"], values["minimum_conditions"]) == \
        core(DEMO_TRIGGER_CONFIG["rules"], DEMO_TRIGGER_CONFIG["exclusions"],
             DEMO_TRIGGER_CONFIG["minimum_conditions"])


_MINIMUM_CONDITION_KEYS = ("require_reason", "suppress_duplicate_pending",
                           "suppress_if_approved_fpa_after_change")
_EXCLUSION_KEYS = ("machine_ids", "part_ids", "area_ids")
# A production change may be recorded late (offline/shift reporting),
# but not backdated without bound: an arbitrarily old occurred_at
# would let any later approved FPA suppress the requirement for a
# change that is only being recorded now.
MAX_OCCURRED_BACKDATE = timedelta(days=7)


def update_trigger_config(db: Session, user, values: dict) -> tm.ChangeTriggerConfig:
    """Create a new config version. Partial updates preserve every
    omitted rule/condition/exclusion — omitting PROCESS (or any type)
    never silently disables it. Provided flags are strictly typed:
    only a real bool is accepted ("false"/0/1 are 422, never coerced).
    """
    current = ensure_trigger_config(db)
    fields: dict[str, list[str]] = {}
    rules = effective_rules(current)
    if values.get("rules") is not None:
        provided = values["rules"]
        if not isinstance(provided, dict):
            fields["rules"] = ["must be an object"]
        else:
            for change_type, rule in provided.items():
                if change_type not in tm.CHANGE_TYPES:
                    fields.setdefault("rules", []).append(
                        f"unknown trigger type: {change_type}")
                elif not isinstance(rule, dict) \
                        or set(rule) - {"enabled"} \
                        or type(rule.get("enabled")) is not bool:
                    fields.setdefault("rules", []).append(
                        f"rule {change_type} must be "
                        "{'enabled': true|false}")
                else:
                    rules[change_type] = {"enabled": rule["enabled"]}
    exclusions = {k: list((current.exclusions or {}).get(k, []))
                  for k in _EXCLUSION_KEYS}
    if values.get("exclusions") is not None:
        provided = values["exclusions"]
        if not isinstance(provided, dict) \
                or set(provided) - set(_EXCLUSION_KEYS):
            fields["exclusions"] = ["unknown exclusion keys"]
        else:
            for key, items in provided.items():
                try:
                    exclusions[key] = [str(uuid.UUID(str(i)))
                                       for i in items]
                except (ValueError, TypeError, AttributeError):
                    fields.setdefault("exclusions", []).append(
                        f"{key} must be a list of UUIDs")
    minimum = {k: bool((current.minimum_conditions or {}).get(k, True))
               for k in _MINIMUM_CONDITION_KEYS}
    if values.get("minimum_conditions") is not None:
        provided = values["minimum_conditions"]
        if not isinstance(provided, dict) \
                or set(provided) - set(_MINIMUM_CONDITION_KEYS):
            fields["minimum_conditions"] = ["unknown minimum conditions"]
        else:
            for key, value in provided.items():
                if type(value) is not bool:
                    fields.setdefault("minimum_conditions", []).append(
                        f"{key} must be a boolean")
                else:
                    minimum[key] = value
    if fields:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Invalid change-trigger configuration",
                       {"fields": fields})
    merged = {"rules": rules, "exclusions": exclusions,
              "minimum_conditions": minimum}
    note = values["note"] if "note" in values else current.note
    current.is_active = False
    cfg = tm.ChangeTriggerConfig(
        version=current.version + 1, is_active=True,
        is_demo=_config_is_demo(merged, current),
        rules=rules, exclusions=exclusions,
        minimum_conditions=minimum,
        note=note, created_by=user.id)
    db.add(cfg)
    db.flush()
    audit(db, user, "CHANGE_TRIGGER_CONFIG_UPDATED", "change_trigger_config",
          cfg.id, after={"version": cfg.version, "rules": cfg.rules,
                         "is_demo": cfg.is_demo})
    return cfg


def effective_rules(cfg: tm.ChangeTriggerConfig) -> dict:
    """Stored rules merged over DEMO defaults so a config version saved
    before a change type existed (e.g. PROCESS) still evaluates with the
    proposed default for that type instead of silently never firing."""
    merged = {k: dict(v) for k, v in DEMO_TRIGGER_CONFIG["rules"].items()}
    for key, value in (cfg.rules or {}).items():
        if isinstance(value, dict):
            merged[key] = {"enabled": bool(value.get("enabled", False))}
    return merged


def config_out(cfg: tm.ChangeTriggerConfig) -> dict:
    return {
        "version": cfg.version, "is_demo": cfg.is_demo,
        "rules": effective_rules(cfg), "exclusions": cfg.exclusions or {},
        "minimum_conditions": cfg.minimum_conditions or {},
        "note": cfg.note,
        "disclaimer": ("Configured trigger rules — proposed/DEMO defaults are not "
                       "official factory standards. Shift-change trigger is "
                       "configurable and defaults OFF."),
    }


# ---------------- serializers ----------------
def change_event_out(event: tm.ProductionChangeEvent) -> dict:
    req = event.requirement
    return {
        "id": str(event.id),
        "client_event_id": event.client_event_id,
        "machine_id": str(event.machine_id),
        "machine_code": event.machine.code if event.machine else None,
        "machine_name": event.machine.name if event.machine else None,
        "area_id": str(event.area_id),
        "area_code": event.area.code if event.area else None,
        "part_id": str(event.part_id) if event.part_id else None,
        "part_number": event.part.part_number if event.part else None,
        "part_revision_id": (str(event.part_revision_id)
                             if event.part_revision_id else None),
        "change_types": event.change_types or [],
        "previous_mould": event.previous_mould, "new_mould": event.new_mould,
        "previous_material": event.previous_material,
        "new_material": event.new_material,
        "previous_operator": event.previous_operator,
        "new_operator": event.new_operator,
        "previous_shift": event.previous_shift, "new_shift": event.new_shift,
        "previous_process": event.previous_process,
        "new_process": event.new_process,
        "operator_name": event.operator_name, "shift_name": event.shift_name,
        "reason": event.reason, "notes": event.notes,
        "changed_by": str(event.changed_by),
        "changed_by_name": (event.changed_by_user.full_name
                            if event.changed_by_user else None),
        "occurred_at": utc_iso(aware(event.occurred_at)),
        "fpa_required": bool(event.fpa_required),
        "evaluation": event.evaluation or {},
        "config_version": event.config_version,
        "requirement_id": str(req.id) if req else None,
        "requirement_status": req.status if req else None,
        "created_at": utc_iso(aware(event.created_at)),
        "updated_at": utc_iso(aware(event.updated_at)),
    }


def requirement_out(req: tm.FpaRequirement,
                    can_see_change_reason: bool = False) -> dict:
    """Serialize a requirement for the work queue.

    ``change_reason`` is part of the full production-change event, so it
    follows the same owner/reviewer rule as GET /production-changes/{id}
    (and the embedded ``change_event`` on the requirement detail): only
    the recorder or a reviewer/review-queue reader may see it. Callers
    must opt in explicitly; the default redacts (fail closed) so a new
    call site cannot leak the reason to other inspectors.
    """
    event = req.change_event
    return {
        "id": str(req.id),
        "change_event_id": str(req.change_event_id),
        "machine_id": str(req.machine_id),
        "machine_code": req.machine.code if req.machine else None,
        "machine_name": req.machine.name if req.machine else None,
        "area_id": str(req.area_id),
        "area_code": req.area.code if req.area else None,
        "part_id": str(req.part_id) if req.part_id else None,
        "part_number": req.part.part_number if req.part else None,
        "part_revision_id": (str(req.part_revision_id)
                             if req.part_revision_id else None),
        "status": req.status,
        "reasons": req.reasons or [],
        "change_types": (event.change_types or []) if event else [],
        "change_reason": (event.reason
                          if event and can_see_change_reason else None),
        "change_occurred_at": utc_iso(aware(event.occurred_at)) if event else None,
        "config_version": req.config_version,
        "linked_inspection_id": (str(req.linked_inspection_id)
                                 if req.linked_inspection_id else None),
        "linked_inspection_number": (req.linked_inspection.inspection_number
                                     if req.linked_inspection else None),
        "linked_inspection_status": (req.linked_inspection.status
                                     if req.linked_inspection else None),
        "fulfilled_at": utc_iso(aware(req.fulfilled_at)) if req.fulfilled_at else None,
        "reviewed_by": str(req.reviewed_by) if req.reviewed_by else None,
        "reviewed_at": utc_iso(aware(req.reviewed_at)) if req.reviewed_at else None,
        "review_action": req.review_action,
        "review_remarks": req.review_remarks,
        "version": req.version,
        "created_at": utc_iso(aware(req.created_at)),
        "updated_at": utc_iso(aware(req.updated_at)),
    }


def _event_query(db: Session):
    return (db.query(tm.ProductionChangeEvent)
            .options(joinedload(tm.ProductionChangeEvent.machine),
                     joinedload(tm.ProductionChangeEvent.area),
                     joinedload(tm.ProductionChangeEvent.part),
                     joinedload(tm.ProductionChangeEvent.changed_by_user),
                     joinedload(tm.ProductionChangeEvent.requirement)))


def _requirement_query(db: Session):
    return (db.query(tm.FpaRequirement)
            .options(joinedload(tm.FpaRequirement.machine),
                     joinedload(tm.FpaRequirement.area),
                     joinedload(tm.FpaRequirement.part),
                     joinedload(tm.FpaRequirement.change_event),
                     joinedload(tm.FpaRequirement.linked_inspection)))


def get_event(db: Session, event_id: uuid.UUID):
    return _event_query(db).filter(tm.ProductionChangeEvent.id == event_id).first()


def get_requirement(db: Session, requirement_id: uuid.UUID):
    return _requirement_query(db).filter(
        tm.FpaRequirement.id == requirement_id).first()


# ---------------- evaluation ----------------
_NEW_VALUE_FIELD = {
    "MOULD": "new_mould", "MATERIAL": "new_material",
    "OPERATOR": "new_operator", "SHIFT": "new_shift",
    "PROCESS": "new_process",
}
_PREV_VALUE_FIELD = {
    "MOULD": "previous_mould", "MATERIAL": "previous_material",
    "OPERATOR": "previous_operator", "SHIFT": "previous_shift",
    "PROCESS": "previous_process",
}


def validate_change_payload(cfg: tm.ChangeTriggerConfig, data: dict) -> None:
    """Minimum conditions + per-type value checks. Raises ApiError(422)."""
    fields: dict[str, list[str]] = {}
    change_types = data.get("change_types") or []
    if not change_types:
        fields["change_types"] = ["at least one change type is required"]
    for change_type in change_types:
        if change_type not in tm.CHANGE_TYPES:
            fields.setdefault("change_types", []).append(
                f"unknown change type: {change_type}")
            continue
        new_field = _NEW_VALUE_FIELD.get(change_type)
        if new_field:
            new_value = (data.get(new_field) or "").strip()
            prev_value = (data.get(_PREV_VALUE_FIELD[change_type]) or "").strip()
            if not new_value:
                fields.setdefault(new_field, []).append(
                    f"required for a {change_type} change")
            elif prev_value and prev_value.casefold() == new_value.casefold():
                fields.setdefault(new_field, []).append(
                    "new value is identical to previous value — not a change")
    minimum = cfg.minimum_conditions or {}
    if minimum.get("require_reason", True) and not (data.get("reason") or "").strip():
        fields["reason"] = ["required by trigger configuration"]
    if fields:
        raise ApiError(422, "VALIDATION_ERROR", "Production change is incomplete",
                       {"fields": fields})


def _approved_fpa_after(db: Session, event: tm.ProductionChangeEvent):
    """A still-valid approved FPA that genuinely covers this change.

    Scope is the full gate key, not just machine+part: the approval
    must be for the event's part revision (or a current revision of
    the event's part), must match the event's batch/lot when one was
    recorded, and — for a PROCESS change, which is batch-scoped
    production — must carry a non-blank batch/lot of its own. It must
    have been submitted at/after the change and still be within its
    validity now, so backdating occurred_at before an old/expired
    approval cannot suppress a fresh requirement. CLOSED-was-approved
    counts like APPROVED. Read-only: the record is never modified."""
    from .release_gate import (_candidate_valid_until,
                               _was_approved_condition,
                               ensure_validity_policy)
    q = (db.query(models.Inspection)
         .options(joinedload(models.Inspection.part_revision)
                  .joinedload(models.PartRevision.part))
         .join(models.PartRevision,
               models.PartRevision.id == models.Inspection.part_revision_id)
         .filter(models.Inspection.machine_id == event.machine_id,
                 _was_approved_condition(),
                 models.Inspection.inspection_kind == "FPA",
                 models.Inspection.submitted_at.isnot(None),
                 models.Inspection.submitted_at >= aware(event.occurred_at),
                 models.PartRevision.is_current.is_(True)))
    if event.part_revision_id:
        q = q.filter(
            models.Inspection.part_revision_id == event.part_revision_id)
    elif event.part_id:
        q = q.filter(models.PartRevision.part_id == event.part_id)
    rows = q.order_by(models.Inspection.submitted_at).all()
    batch = (getattr(event, "_batch_lot", None) or "").strip()
    is_process = "PROCESS" in (event.change_types or [])
    policy = ensure_validity_policy(db)
    now = datetime.now(timezone.utc)
    for row in rows:
        part = row.part_revision.part if row.part_revision else None
        if part is not None and (part.deleted_at is not None
                                 or not part.is_active):
            continue
        row_batch = (row.batch_lot or "").strip()
        if batch and row_batch.casefold() != batch.casefold():
            continue
        if is_process and not row_batch:
            continue
        valid_until, _source = _candidate_valid_until(db, row, policy)
        if valid_until is None or now >= valid_until:
            continue
        return row
    return None


def _open_requirement_for(db: Session, machine_id, part_id):
    q = (db.query(tm.FpaRequirement)
         .filter(tm.FpaRequirement.machine_id == machine_id,
                 tm.FpaRequirement.status.in_(tm.OPEN_REQUIREMENT_STATUSES)))
    if part_id:
        # A machine-wide open requirement (part_id NULL) already covers
        # this part; a part-specific one covers only itself. Either
        # suppresses a duplicate for this machine+part.
        q = q.filter((tm.FpaRequirement.part_id == part_id)
                     | tm.FpaRequirement.part_id.is_(None))
    else:
        q = q.filter(tm.FpaRequirement.part_id.is_(None))
    return q.order_by(tm.FpaRequirement.created_at).first()


def evaluate_and_raise(db: Session, user, event: tm.ProductionChangeEvent,
                       cfg: tm.ChangeTriggerConfig) -> tm.FpaRequirement | None:
    """Apply trigger rules to a freshly recorded event.

    Creates at most one PENDING requirement, notifies Inspector + QE roles
    in-app, and freezes the evaluation on the event. Returns the
    requirement or None (with the reason recorded in event.evaluation).
    """
    rules = effective_rules(cfg)
    exclusions = cfg.exclusions or {}
    minimum = cfg.minimum_conditions or {}
    matched = [t for t in (event.change_types or [])
               if (rules.get(t) or {}).get("enabled")]
    disabled = [t for t in (event.change_types or []) if t not in matched]
    evaluation = {
        # Module 2 ILUO: operator skill verdict frozen on the event
        # (resolved operator only; unresolved free-text names are
        # stamped NO_DATA, never guessed).
        "skill_check": getattr(event, "_skill_check", None),
        "matched_change_types": matched,
        "disabled_change_types": disabled,
        "config_version": cfg.version,
        "config_is_demo": bool(cfg.is_demo),
        # Batch/lot scope recorded with the change (no dedicated
        # column): suppression and requirement fulfilment are scoped
        # to it when present.
        "batch_lot": (getattr(event, "_batch_lot", None) or "").strip()
        or None,
    }

    def finish(required: bool, outcome: str, **extra):
        evaluation.update({"outcome": outcome, **extra})
        event.fpa_required = required
        event.evaluation = evaluation
        event.config_version = cfg.version
        return None

    if not matched:
        return finish(False, "NO_ENABLED_TRIGGER",
                      detail="No enabled trigger rule matches this change "
                             "(disabled triggers never raise FPA).")
    if str(event.machine_id) in [str(x) for x in exclusions.get("machine_ids", [])]:
        return finish(False, "EXCLUDED_MACHINE")
    if event.part_id and str(event.part_id) in [str(x) for x in exclusions.get("part_ids", [])]:
        return finish(False, "EXCLUDED_PART")
    if str(event.area_id) in [str(x) for x in exclusions.get("area_ids", [])]:
        return finish(False, "EXCLUDED_AREA")
    if minimum.get("suppress_if_approved_fpa_after_change", True):
        approved = _approved_fpa_after(db, event)
        if approved:
            return finish(False, "APPROVED_FPA_ALREADY_AFTER_CHANGE",
                          approved_inspection_id=str(approved.id),
                          detail="An approved FPA already exists after this "
                                 "change; it is left untouched.")
    if minimum.get("suppress_duplicate_pending", True):
        existing = _open_requirement_for(db, event.machine_id, event.part_id)
        if existing:
            return finish(True, "PENDING_REQUIREMENT_ALREADY_OPEN",
                          existing_requirement_id=str(existing.id),
                          detail="An open FPA requirement already covers this "
                                 "machine/part; no duplicate was created.")

    reasons = [f"{t} change on {event.machine.code if event.machine else 'machine'}"
               + (f" for part {event.part.part_number}" if event.part else "")
               + " requires First Piece Approval (configured trigger rule)"
               for t in matched]
    requirement = tm.FpaRequirement(
        change_event_id=event.id, machine_id=event.machine_id,
        area_id=event.area_id, part_id=event.part_id,
        part_revision_id=event.part_revision_id, status="PENDING",
        reasons=reasons, config_version=cfg.version)
    db.add(requirement)
    db.flush()
    evaluation.update({"outcome": "REQUIREMENT_CREATED",
                       "requirement_id": str(requirement.id)})
    event.fpa_required = True
    event.evaluation = evaluation
    event.config_version = cfg.version
    audit(db, user, "FPA_REQUIREMENT_CREATED", "fpa_requirement", requirement.id,
          after={"change_event_id": str(event.id),
                 "machine_id": str(event.machine_id),
                 "matched_change_types": matched,
                 "config_version": cfg.version})
    machine_code = event.machine.code if event.machine else "machine"
    title = f"FPA required: {machine_code} ({', '.join(matched)} change)"
    body = ("; ".join(reasons)
            + (f". Reason: {event.reason}" if event.reason else "")
            + ". A pending FPA requirement was created; it is not an approval.")
    for role in ("INSPECTOR", "QUALITY_ENGINEER"):
        notify_role(db, role, "FPA_REQUIREMENT_CREATED", title, body,
                    entity_type="fpa_requirement", entity_id=requirement.id,
                    dedupe_prefix=f"fpa-requirement:{requirement.id}")
    return requirement


def record_change(db: Session, user, data: dict) -> tuple[tm.ProductionChangeEvent, bool]:
    """Record a production change idempotently.

    Returns (event, created). A replay of the same client_event_id returns
    the original event with created=False and creates nothing new — in
    particular never a second requirement or second notification.
    """
    existing = (db.query(tm.ProductionChangeEvent)
                .filter_by(client_event_id=data["client_event_id"]).first())
    if existing:
        if existing.changed_by != user.id:
            raise ApiError(409, "CONFLICT",
                           "client_event_id already used by another user")
        # Same id, different change: never silently return the original
        # as if the new change was recorded (idempotency-key reuse).
        def _norm(v):
            return (v or "").strip().casefold() if isinstance(v, str) else v
        mismatched = (
            str(existing.machine_id) != str(data.get("machine_id"))
            or [str(t).upper() for t in (existing.change_types or [])]
            != [str(t).upper() for t in (data.get("change_types") or [])]
            or any(_norm(getattr(existing, f)) != _norm(data.get(f))
                   for f in ("new_mould", "new_material", "new_operator",
                             "new_shift", "new_process"))
            or (str(existing.part_id) if existing.part_id else None)
            != (str(data["part_id"]) if data.get("part_id") else None)
            or (str(existing.part_revision_id)
                if existing.part_revision_id else None)
            != (str(data["part_revision_id"])
                if data.get("part_revision_id") else None)
            or _norm((existing.evaluation or {}).get("batch_lot"))
            != _norm(data.get("batch_lot")))
        if mismatched:
            raise ApiError(409, "CONFLICT",
                           "client_event_id already used with a different "
                           "production change payload")
        return get_event(db, existing.id), False

    machine = (db.query(models.Machine).options(joinedload(models.Machine.area))
               .filter(models.Machine.id == data["machine_id"],
                       models.Machine.deleted_at.is_(None)).first())
    if not machine or not machine.is_active:
        raise ApiError(422, "VALIDATION_ERROR", "Machine not found or inactive",
                       {"fields": {"machine_id": ["not found or inactive"]}})
    part = None
    part_revision = None
    if data.get("part_revision_id"):
        part_revision = (db.query(models.PartRevision)
                         .options(joinedload(models.PartRevision.part))
                         .filter(models.PartRevision.id == data["part_revision_id"])
                         .first())
        if not part_revision:
            raise ApiError(422, "VALIDATION_ERROR", "Part revision not found",
                           {"fields": {"part_revision_id": ["not found"]}})
        part = part_revision.part
        if data.get("part_id") and data["part_id"] != part.id:
            raise ApiError(422, "VALIDATION_ERROR",
                           "part_id does not match part_revision_id",
                           {"fields": {"part_id": ["mismatch with revision"]}})
        if part is None or part.deleted_at is not None \
                or not part.is_active or not part_revision.is_current:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "Part is deleted/inactive or revision is not current",
                {"fields": {"part_revision_id": [
                    "deleted/inactive part or non-current revision"]}})
    elif data.get("part_id"):
        part = db.query(models.Part).filter(
            models.Part.id == data["part_id"],
            models.Part.deleted_at.is_(None)).first()
        if not part or not part.is_active:
            raise ApiError(422, "VALIDATION_ERROR", "Part not found or inactive",
                           {"fields": {"part_id": ["not found or inactive"]}})

    cfg = ensure_trigger_config(db)
    validate_change_payload(cfg, data)
    # Module 2 ILUO: an OPERATOR 4M change naming a resolvable
    # operator (exact username / employee_id / full name, unique)
    # runs the same skill gate as inspection create. WARN stamps +
    # notifies QE and the change is recorded; BLOCK refuses with
    # 409 SKILL_CERT_REQUIRED unless a QE/QM override covers the
    # new operator on this machine. An unresolvable free-text name
    # is stamped NO_DATA and never blocks recording the change.
    skill_operator = None
    skill_evaluation = None
    skill_check = None
    if "OPERATOR" in (data.get("change_types") or []):
        from .skill_service import enforce_operator_skill
        needle = (data.get("new_operator") or "").strip().casefold()
        matches = [u for u in db.query(models.User).filter(
            models.User.is_active.is_(True)).all()
            if needle and needle in {
                (u.username or "").casefold(),
                (u.employee_id or "").casefold(),
                (u.full_name or "").casefold()}]
        if len(matches) == 1:
            skill_operator = matches[0]
            skill_evaluation = enforce_operator_skill(
                db, skill_operator, machine)
            skill_check = {
                "resolved": True,
                "user_id": str(skill_operator.id),
                "operator_name": skill_operator.full_name,
                "verdict": skill_evaluation["verdict"],
                "level": skill_evaluation["level"],
                "required_level": skill_evaluation["required_level"],
                "flags": skill_evaluation["flags"],
                "skill_warning": skill_evaluation.get("skill_warning"),
            }
        else:
            skill_check = {
                "resolved": False, "verdict": "NO_DATA",
                "detail": "New operator name did not resolve to "
                          "exactly one active user; skill level "
                          "not evaluated."}
    occurred_at = aware(data.get("occurred_at")) or datetime.now(timezone.utc)
    now = datetime.now(timezone.utc)
    if occurred_at > now + timedelta(minutes=5):
        # A change cannot have occurred in the future (5 min clock-skew
        # allowance); a future timestamp would also defeat the
        # approved-FPA-after-change suppression check.
        raise ApiError(422, "VALIDATION_ERROR",
                       "occurred_at cannot be in the future",
                       {"fields": {"occurred_at": ["in the future"]}})
    if occurred_at < now - MAX_OCCURRED_BACKDATE:
        # Bounded backdating: late recording within the window is
        # fine, but an arbitrarily old occurred_at would let an
        # unrelated later approval suppress this change's FPA.
        raise ApiError(
            422, "VALIDATION_ERROR",
            "occurred_at is too far in the past; record the change "
            "with its actual recent occurrence time",
            {"fields": {"occurred_at": [
                f"more than {MAX_OCCURRED_BACKDATE.days} days ago"]}})
    event = tm.ProductionChangeEvent(
        client_event_id=data["client_event_id"],
        machine_id=machine.id, area_id=machine.area_id,
        part_id=part.id if part else None,
        part_revision_id=part_revision.id if part_revision else None,
        change_types=list(data.get("change_types") or []),
        previous_mould=data.get("previous_mould"), new_mould=data.get("new_mould"),
        previous_material=data.get("previous_material"),
        new_material=data.get("new_material"),
        previous_operator=data.get("previous_operator"),
        new_operator=data.get("new_operator"),
        previous_shift=data.get("previous_shift"), new_shift=data.get("new_shift"),
        previous_process=data.get("previous_process"),
        new_process=data.get("new_process"),
        operator_name=data.get("operator_name"), shift_name=data.get("shift_name"),
        reason=data.get("reason"), notes=data.get("notes"),
        changed_by=user.id, occurred_at=occurred_at)
    event.machine = machine
    event.area = machine.area
    event.part = part
    # Transient batch/lot scope for suppression; persisted into
    # event.evaluation by evaluate_and_raise.
    event._batch_lot = (data.get("batch_lot") or "").strip() or None
    event._skill_check = skill_check
    db.add(event)
    db.flush()
    if skill_operator is not None and skill_evaluation is not None:
        from .skill_service import notify_skill_warning
        notify_skill_warning(
            db, skill_operator, machine, skill_evaluation,
            dedupe_prefix=f"skill-warning:change:{event.id}",
            entity_type="production_change_event", entity_id=event.id)
    audit(db, user, "PRODUCTION_CHANGE_RECORDED", "production_change_event",
          event.id, after={"machine": machine.code,
                           "change_types": event.change_types,
                           "part": part.part_number if part else None})
    evaluate_and_raise(db, user, event, cfg)
    db.flush()
    return get_event(db, event.id), True


def review_requirement(db: Session, user, requirement: tm.FpaRequirement,
                       action: str, remarks: str | None) -> tm.FpaRequirement:
    """QE review: CONFIRM (requirement stands) or WAIVE (remarks required).

    Reviewing never approves an inspection and never deletes the
    requirement or its change event — the audit trail stays complete.
    """
    if action not in ("CONFIRM", "WAIVE"):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown review action",
                       {"fields": {"action": ["must be CONFIRM or WAIVE"]}})
    if requirement.status not in tm.OPEN_REQUIREMENT_STATUSES:
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Requirement is {requirement.status}; only an open "
                       "requirement can be reviewed",
                       {"current_status": requirement.status})
    if action == "WAIVE" and not (remarks or "").strip():
        raise ApiError(422, "VALIDATION_ERROR",
                       "Remarks are required to waive an FPA requirement",
                       {"fields": {"remarks": ["required"]}})
    before = requirement.status
    requirement.status = "CONFIRMED" if action == "CONFIRM" else "WAIVED"
    requirement.reviewed_by = user.id
    requirement.reviewed_at = datetime.now(timezone.utc)
    requirement.review_action = action
    requirement.review_remarks = remarks
    requirement.version += 1
    audit(db, user, f"FPA_REQUIREMENT_{action}", "fpa_requirement",
          requirement.id, before={"status": before},
          after={"status": requirement.status, "remarks": remarks})
    db.flush()
    return requirement


def link_inspection(db: Session, user, requirement: tm.FpaRequirement,
                    inspection: models.Inspection) -> tm.FpaRequirement:
    """Fulfil a requirement by linking a submitted FPA inspection.

    The inspection itself is not modified in any way (no auto-approve);
    a DRAFT cannot fulfil a requirement because it has not been submitted.
    """
    if requirement.status not in tm.OPEN_REQUIREMENT_STATUSES:
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Requirement is {requirement.status}; it cannot be "
                       "fulfilled again", {"current_status": requirement.status})
    if inspection.machine_id != requirement.machine_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Inspection machine does not match the requirement",
                       {"fields": {"inspection_id": ["machine mismatch"]}})
    if requirement.part_id:
        revision = db.get(models.PartRevision, inspection.part_revision_id)
        if not revision or revision.part_id != requirement.part_id:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Inspection part does not match the requirement",
                           {"fields": {"inspection_id": ["part mismatch"]}})
    if requirement.part_revision_id \
            and inspection.part_revision_id != requirement.part_revision_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Inspection revision does not match the "
                       "requirement revision",
                       {"fields": {"inspection_id": ["revision mismatch"]}})
    required_batch = ((requirement.change_event.evaluation or {})
                      .get("batch_lot")
                      if requirement.change_event else None)
    if required_batch and (inspection.batch_lot or "").strip().casefold() \
            != str(required_batch).strip().casefold():
        raise ApiError(422, "VALIDATION_ERROR",
                       "Inspection batch/lot does not match the "
                       "requirement batch/lot",
                       {"fields": {"inspection_id": ["batch/lot mismatch"]}})
    if (getattr(inspection, "inspection_kind", "FPA") or "FPA") != "FPA":
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only an FPA-kind inspection can fulfil an FPA "
                       "requirement (PATROL/CHANGEOVER never fulfil)",
                       {"fields": {"inspection_id": ["not FPA kind"]}})
    if inspection.status == "REJECTED":
        # A rejected first piece does not satisfy the requirement:
        # production is not approved, so the FPA queue item must stay
        # open until a non-rejected FPA is linked or QE waives it.
        raise ApiError(422, "VALIDATION_ERROR",
                       "A REJECTED inspection cannot fulfil an FPA "
                       "requirement; link a non-rejected submitted FPA "
                       "or have Quality waive the requirement",
                       {"fields": {"inspection_id": ["rejected"]}})
    if inspection.status == "DRAFT" or inspection.submitted_at is None:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Only a submitted FPA inspection can fulfil a "
                       "requirement (drafts never fulfil)",
                       {"fields": {"inspection_id": ["not submitted"]}})
    # Only APPROVED / UNDER_REVIEW / CLOSED-was-approved fulfil.
    # CLOSED-from-REJECTED (or from UNDER_REVIEW without approval)
    # is a closed non-approval and must not satisfy the requirement.
    if inspection.status == "CLOSED":
        was_approved = inspection.valid_until is not None or \
            db.query(models.QualityReview.id).filter(
                models.QualityReview.inspection_id == inspection.id,
                ((models.QualityReview.action == "CLOSE")
                 & (models.QualityReview.from_status == "APPROVED"))
                | (models.QualityReview.action == "APPROVE")).first()
        if not was_approved:
            raise ApiError(
                422, "VALIDATION_ERROR",
                "A CLOSED inspection that was never approved cannot "
                "fulfil an FPA requirement",
                {"fields": {"inspection_id": ["closed not approved"]}})
    elif inspection.status not in ("APPROVED", "UNDER_REVIEW"):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"An inspection in {inspection.status} state "
                       "cannot fulfil an FPA requirement",
                       {"fields": {"inspection_id": ["status"]}})
    requirement.linked_inspection_id = inspection.id
    requirement.linked_inspection = inspection
    requirement.status = "FULFILLED"
    requirement.fulfilled_at = datetime.now(timezone.utc)
    requirement.fulfilled_by = user.id
    requirement.version += 1
    audit(db, user, "FPA_REQUIREMENT_FULFILLED", "fpa_requirement",
          requirement.id, after={"inspection_id": str(inspection.id),
                                 "inspection_status": inspection.status})
    db.flush()
    return requirement
