"""FPA validity policy + unified machine release gate (Phase 1).

One server-side answer to "may production be released on this machine
for this part + batch/lot + revision?": VALID | EXPIRING_SOON |
EXPIRED | FPA_REQUIRED | QUARANTINED | CHANGEOVER_OPEN | BLOCKED,
with blocking_reasons[]. The release-gate key is
machine + part + batch/lot + revision (Ajju correction): an approved
FPA for a different batch/lot or revision never releases this one.
Validity is stamped on the approved inspection itself, which already
carries machine/part-revision/batch-lot, so validity is scoped to
that exact key. Machine-only evaluation (release-status table,
machine badge) is a summary scope and is labelled as such; the
release-check endpoint requires the full key.

Invariants:
- Validity values are configuration, never invented factory standards:
  shipped defaults are DEMO/proposed (is_demo=True + disclaimer) until
  Quality confirms official values. Shift-change expiry defaults OFF.
- valid_until is stamped only on the transition INTO APPROVED; an
  already-APPROVED inspection is never modified or auto-approved here.
  A CLOSED inspection that was approved before closing (stamped
  valid_until, or a CLOSE-from-APPROVED / APPROVE review) still counts
  until its validity expires; CLOSED from REJECTED/UNDER_REVIEW never
  counts. Legacy approvals without a stamp get a read-only computed
  expiry capped at submitted_at + min(current policy, policy in force
  at submission / DEMO default), so raising the policy later never
  resurrects an already-expired legacy approval.
- A blank batch/lot never matches any approval (not even a blank-batch
  approval). A deleted/inactive part or a non-current revision blocks
  outright, as does a part/revision mismatch.
- Free-text batch_lot that resolves to a known MaterialBatch (internal
  lot code or supplier batch no) is treated as that material lot: the
  IQC raw-material gate and material-scoped quarantine holds apply
  even when material_batch_id was not supplied, so typing a rejected
  lot code as free text cannot bypass IQC.
- QUARANTINED covers open quarantine_records scoped to the gate key,
  including pre-production IQC holds with machine_id NULL when they
  match by part/batch/material. CHANGEOVER_OPEN covers open
  changeover_clearances for the machine (+ to-part when named).
  Quarantine/changeover lookup failures fail CLOSED (blocking), never
  silently open. Clearing a changeover raises an FpaRequirement, so
  the gate then stays FPA_REQUIRED until an approved FPA fulfils it —
  clearance alone never releases production.
- Among matching approvals the gate picks a still-valid one when any
  exists (a newer approval with a shorter validity does not shadow an
  older still-valid approval).
- Only inspection_kind == 'FPA' approvals count; PATROL/CHANGEOVER
  records never satisfy (or pollute) the FPA release gate.
- Notifications/scheduling touched by this phase use the existing
  DB-backed Notification table with dedupe keys (durable,
  restart-safe) — never in-memory-only queues. Any later-phase
  scheduler/outbox must likewise be DB-backed with dedupe.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import Session, joinedload

from . import fpa_trigger_models as tm
from . import models
from .deps import ApiError
from .intelligence.common import aware
from .schemas import utc_iso
from .services import audit

RELEASE_GATE_STATES = ("VALID", "EXPIRING_SOON", "EXPIRED", "FPA_REQUIRED",
                       "QUARANTINED", "CHANGEOVER_OPEN", "BLOCKED")

DEMO_VALIDITY_POLICY = {
    "validity_hours": 24,
    "expiring_soon_minutes": 60,
    "expire_on_shift_change": False,
    "block_on_expired": True,
    "block_on_missing_fpa": True,
    "block_on_open_requirement": True,
    "block_on_quarantine": True,
    "block_on_changeover": True,
    "note": ("DEMO proposed FPA validity policy — Quality must confirm "
             "official validity hours and blocking rules. Expiry on "
             "shift change defaults OFF (not assumed)."),
}
_POLICY_FIELDS = tuple(k for k in DEMO_VALIDITY_POLICY if k != "note")
_POLICY_BOOL_FIELDS = tuple(
    f for f in _POLICY_FIELDS if isinstance(DEMO_VALIDITY_POLICY[f], bool))
_POLICY_INT_FIELDS = tuple(
    f for f in _POLICY_FIELDS if f not in _POLICY_BOOL_FIELDS)

DISCLAIMER = ("FPA validity / release-gate policy — the 24h validity is a "
              "DEMO SOP default only, not an official plant standard, "
              "until Quality confirms it. Shift-change expiry is "
              "configurable and defaults OFF.")


def ensure_validity_policy(db: Session) -> tm.FpaValidityPolicy:
    policy = (db.query(tm.FpaValidityPolicy).filter_by(is_active=True)
              .order_by(tm.FpaValidityPolicy.version.desc()).first())
    if policy:
        return policy
    policy = tm.FpaValidityPolicy(
        version=1, is_active=True, is_demo=True, **DEMO_VALIDITY_POLICY)
    db.add(policy)
    db.flush()
    return policy


def _policy_is_demo(values: dict, current: tm.FpaValidityPolicy) -> bool:
    """Saving unchanged DEMO values keeps is_demo=True."""
    def core(source):
        return tuple(source[f] for f in _POLICY_FIELDS)
    current_values = {f: getattr(current, f) for f in _POLICY_FIELDS}
    if core(values) == core(current_values):
        return bool(current.is_demo)
    return core(values) == core(DEMO_VALIDITY_POLICY)


def update_validity_policy(db: Session, user, values: dict) -> tm.FpaValidityPolicy:
    """Create a new policy version. Partial updates preserve every
    omitted field (flags included); explicit values are strictly typed
    (bool is not an int, "12"/1 are not accepted for bool/int fields)
    and expiring_soon_minutes must not exceed the validity window."""
    current = ensure_validity_policy(db)
    merged = {f: getattr(current, f) for f in _POLICY_FIELDS}
    fields: dict[str, list[str]] = {}
    for field in _POLICY_FIELDS:
        if field not in values:
            continue
        value = values[field]
        if field in _POLICY_BOOL_FIELDS:
            if type(value) is not bool:
                fields[field] = ["must be a boolean"]
                continue
        else:
            if type(value) is not int:
                fields[field] = ["must be an integer"]
                continue
        merged[field] = value
    if not fields:
        if not 1 <= merged["validity_hours"] <= 24 * 30:
            fields["validity_hours"] = ["must be between 1 and 720"]
        if not 0 <= merged["expiring_soon_minutes"] <= 24 * 60:
            fields["expiring_soon_minutes"] = ["must be between 0 and 1440"]
        elif merged["expiring_soon_minutes"] > merged["validity_hours"] * 60:
            fields["expiring_soon_minutes"] = [
                "must not exceed validity_hours (expiring-soon window "
                "cannot be longer than the validity itself)"]
    if fields:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Invalid FPA validity policy", {"fields": fields})
    note = values["note"] if "note" in values else current.note
    current.is_active = False
    policy = tm.FpaValidityPolicy(
        version=current.version + 1, is_active=True,
        is_demo=_policy_is_demo(merged, current),
        note=note, created_by=user.id, **merged)
    db.add(policy)
    db.flush()
    audit(db, user, "FPA_VALIDITY_POLICY_UPDATED", "fpa_validity_policy",
          policy.id, after={"version": policy.version, "is_demo": policy.is_demo,
                            **{f: getattr(policy, f) for f in _POLICY_FIELDS}})
    return policy


def policy_out(policy: tm.FpaValidityPolicy) -> dict:
    return {
        "version": policy.version, "is_demo": bool(policy.is_demo),
        **{f: getattr(policy, f) for f in _POLICY_FIELDS},
        "note": policy.note, "disclaimer": DISCLAIMER,
    }


def stamp_valid_until(db: Session, inspection: models.Inspection,
                      approved_at: datetime | None = None) -> datetime | None:
    """Stamp valid_until on the transition INTO APPROVED (FPA kind only).

    Callers invoke this exactly when status becomes APPROVED (submit
    auto-approve or QE review APPROVE). It never touches an inspection
    that is not FPA kind, and re-stamping an already-stamped record is
    a no-op so an approved record's validity is never rewritten.
    """
    if (getattr(inspection, "inspection_kind", "FPA") or "FPA") != "FPA":
        return None
    if inspection.valid_until is not None:
        return aware(inspection.valid_until)
    policy = ensure_validity_policy(db)
    start = aware(approved_at) or datetime.now(timezone.utc)
    inspection.valid_until = start + timedelta(hours=policy.validity_hours)
    return inspection.valid_until


def _norm_lot(value):
    return (value or "").strip().casefold()


def resolve_material_batch(db: Session, batch_lot, part_id=None):
    """Resolve free-text batch_lot to a known MaterialBatch.

    Matches internal_lot_code or supplier_batch_no (trimmed,
    case-insensitive), scoped to the part when one is named. Returns
    (batch_or_None, candidates): batch is set only on an unambiguous
    match (a unique internal-code match wins over supplier-code
    matches); candidates lists every match so callers can fail closed
    on ambiguity. Unknown free text (a production batch lot that is
    not a material lot) resolves to (None, [])."""
    wanted = _norm_lot(batch_lot)
    if not wanted:
        return None, []
    from . import sqm_models as sm
    q = db.query(sm.MaterialBatch).filter(or_(
        func.lower(func.trim(sm.MaterialBatch.internal_lot_code)) == wanted,
        func.lower(func.trim(sm.MaterialBatch.supplier_batch_no)) == wanted))
    if part_id:
        q = q.filter(sm.MaterialBatch.part_id == part_id)
    candidates = q.order_by(sm.MaterialBatch.created_at).all()
    if not candidates:
        return None, []
    internal = [c for c in candidates
                if _norm_lot(c.internal_lot_code) == wanted]
    if len(internal) == 1:
        return internal[0], candidates
    if len(candidates) == 1:
        return candidates[0], candidates
    return None, candidates


def _was_approved_condition():
    """APPROVED, or CLOSED that was approved before closing: a stamped
    valid_until (only ever stamped on transition INTO APPROVED), a
    CLOSE review from APPROVED, or an APPROVE review. CLOSED from
    REJECTED/UNDER_REVIEW without any of those never counts."""
    close_from_approved = exists().where(
        models.QualityReview.inspection_id == models.Inspection.id,
        models.QualityReview.action == "CLOSE",
        models.QualityReview.from_status == "APPROVED")
    approve_review = exists().where(
        models.QualityReview.inspection_id == models.Inspection.id,
        models.QualityReview.action == "APPROVE")
    return or_(
        models.Inspection.status == "APPROVED",
        and_(models.Inspection.status == "CLOSED",
             or_(models.Inspection.valid_until.isnot(None),
                 close_from_approved, approve_review)))


def _approved_candidates(db: Session, machine_id, part_id,
                         batch_lot=None, part_revision_id=None,
                         material_batch=None, blank_batch=False):
    """Approved (or closed-was-approved) FPA candidates for the gate
    key. A blank batch never matches; a named batch matches the same
    batch/lot text, the same linked material lot, or the resolved
    material lot's internal/supplier code."""
    if blank_batch:
        return []
    q = (db.query(models.Inspection)
         .options(joinedload(models.Inspection.part_revision)
                  .joinedload(models.PartRevision.part))
         .filter(_was_approved_condition(),
                 models.Inspection.inspection_kind == "FPA"))
    if machine_id is not None:
        # machine_id=None is the dispatch-gate scope: a finished lot
        # may leave the dock on any machine's still-valid FPA for the
        # exact part + revision + batch/lot key.
        q = q.filter(models.Inspection.machine_id == machine_id)
    if part_revision_id:
        q = q.filter(
            models.Inspection.part_revision_id == part_revision_id)
    elif part_id:
        q = q.join(models.PartRevision,
                   models.PartRevision.id == models.Inspection.part_revision_id) \
             .filter(models.PartRevision.part_id == part_id)
    # Superseded originals (correction revision COMPLETED) are never
    # release candidates; the corrected record is.
    superseded = exists().where(
        models.InspectionRevision.inspection_id == models.Inspection.id,
        models.InspectionRevision.status == "COMPLETED",
        models.InspectionRevision.superseding_inspection_id.isnot(None))
    q = q.filter(~superseded)
    rows = q.order_by(models.Inspection.submitted_at.desc(),
                      models.Inspection.created_at.desc()).all()
    if batch_lot or material_batch is not None:
        # material_batch_id alone (no batch_lot text) still scopes
        # candidates to that lot (id or its internal/supplier codes).
        wanted = _norm_lot(batch_lot)
        codes = {wanted} if wanted else set()
        if material_batch is not None:
            codes.add(_norm_lot(material_batch.internal_lot_code))
            codes.add(_norm_lot(material_batch.supplier_batch_no))

        def matches(row):
            if _norm_lot(row.batch_lot) and _norm_lot(row.batch_lot) in codes:
                return True
            return (material_batch is not None
                    and row.material_batch_id == material_batch.id)
        rows = [r for r in rows if matches(r)]
    return rows


def _legacy_cap_hours(db: Session, submitted_at, policy) -> int:
    """Validity hours a legacy (unstamped) approval may claim: the
    policy in force at submission, or the DEMO default when it was
    submitted before any policy row existed. Combined with min()
    against the current policy by the caller, a later policy increase
    can never resurrect an expired legacy approval, while a decrease
    still shortens it (fail-safe direction)."""
    submitted = aware(submitted_at)
    rows = (db.query(tm.FpaValidityPolicy)
            .order_by(tm.FpaValidityPolicy.version).all())
    in_force = None
    for row in rows:
        created = aware(row.created_at)
        if created is not None and submitted is not None \
                and created <= submitted:
            in_force = row
    if in_force is not None:
        return in_force.validity_hours
    return DEMO_VALIDITY_POLICY["validity_hours"]


def _candidate_valid_until(db: Session, inspection, policy):
    """(valid_until, source) for one approved candidate."""
    if inspection.valid_until is not None:
        return aware(inspection.valid_until), "stamped_on_approval"
    if inspection.submitted_at is not None:
        hours = min(policy.validity_hours,
                    _legacy_cap_hours(db, inspection.submitted_at, policy))
        return (aware(inspection.submitted_at) + timedelta(hours=hours),
                "computed_legacy")
    return None, None


def _open_requirement(db: Session, machine_id, part_id,
                      part_revision_id=None):
    q = (db.query(tm.FpaRequirement)
         .filter(tm.FpaRequirement.machine_id == machine_id,
                 tm.FpaRequirement.status.in_(tm.OPEN_REQUIREMENT_STATUSES)))
    if part_id:
        q = q.filter((tm.FpaRequirement.part_id == part_id)
                     | tm.FpaRequirement.part_id.is_(None))
    if part_revision_id:
        q = q.filter(
            (tm.FpaRequirement.part_revision_id == part_revision_id)
            | tm.FpaRequirement.part_revision_id.is_(None))
    return q.order_by(tm.FpaRequirement.created_at).first()


def _shift_change_after(db: Session, machine_id, part_id, since):
    q = (db.query(tm.ProductionChangeEvent)
         .filter(tm.ProductionChangeEvent.machine_id == machine_id,
                 tm.ProductionChangeEvent.occurred_at > since))
    if part_id:
        q = q.filter((tm.ProductionChangeEvent.part_id == part_id)
                     | tm.ProductionChangeEvent.part_id.is_(None))
    for event in q.order_by(tm.ProductionChangeEvent.occurred_at).all():
        if "SHIFT" in (event.change_types or []):
            return event
    return None


def _open_holds_for_gate(db: Session, machine_id, part_id=None,
                         batch_lot=None, part_revision_id=None,
                         material_batch_id=None, batch_codes=None):
    """Open quarantine holds blocking this gate key.

    A hold blocks when it matches by material lot, or when it is
    scoped to this machine — or is a pre-production IQC hold with
    machine_id NULL matching by part (+ batch/revision when named).
    A hold for a different batch/revision never blocks this key.
    batch_codes carries every alias of the resolved material lot
    (internal lot code + supplier batch no): a manual hold keyed by
    the supplier code (no material_batch_id link) still blocks a
    release-check naming the internal code, and vice versa — the
    same alias set _approved_candidates already matches on."""
    from . import containment_models as cm
    record = cm.QuarantineRecord
    scopes = []
    if material_batch_id:
        scopes.append(record.material_batch_id == material_batch_id)
    codes = {_norm_lot(c) for c in (batch_codes or ()) if _norm_lot(c)}
    if batch_lot:
        codes.add(_norm_lot(batch_lot))

    def scoped(machine_clause, require_part):
        clauses = [machine_clause]
        if part_id:
            clauses.append(record.part_id == part_id)
        elif require_part:
            return None
        if codes:
            clauses.append(or_(
                func.lower(func.trim(record.batch_lot)).in_(codes),
                func.lower(func.trim(record.material_lot)).in_(codes),
                func.lower(func.trim(record.supplier_lot)).in_(codes)))
        if part_revision_id:
            clauses.append(or_(
                record.part_revision_id == part_revision_id,
                record.part_revision_id.is_(None)))
        return and_(*clauses)

    machine_scope = scoped(record.machine_id == machine_id,
                           require_part=False)
    if machine_scope is not None:
        scopes.append(machine_scope)
    # IQC holds have no machine yet: they block via part/batch/material.
    null_scope = scoped(record.machine_id.is_(None), require_part=True)
    if null_scope is not None:
        scopes.append(null_scope)
    return (db.query(record)
            .filter(record.status.in_(cm.OPEN_QUARANTINE_STATUSES),
                    or_(*scopes))
            .order_by(record.created_at).all())


def _open_changeovers_for_gate(db: Session, machine_id, part_id=None):
    """Open clearances blocking the release gate: ANY open changeover
    on the machine blocks release, whatever part it is changing to
    (the machine is mid-clearance; releasing another part on it is
    exactly the mix-up changeover exists to prevent). part_id is
    accepted for call-site compatibility and deliberately unused."""
    from . import changeover_models as cm
    query = (db.query(cm.ChangeoverClearance)
             .filter(cm.ChangeoverClearance.machine_id == machine_id,
                     cm.ChangeoverClearance.status.in_(
                         cm.OPEN_CHANGEOVER_STATUSES)))
    return query.order_by(cm.ChangeoverClearance.created_at).all()


def _overdue_blocked_molds_for_gate(db: Session, machine_id):
    """Module 5: mounted mold with pm_lock_mode=BLOCK at/over its PM
    interval blocks release (MOLD_PM_OVERDUE). Guarded import + table
    check so the gate stays standalone when Module 5 tables are absent
    (partial/legacy schema); a present-but-unreadable mold table fails
    closed via _lookup_fail_closed at the call site."""
    try:
        from .mold_service import overdue_blocked_molds
    except Exception:
        return []
    from sqlalchemy import inspect as _inspect
    try:
        if not _inspect(db.bind).has_table("molds"):
            return []
    except Exception:
        return []
    return overdue_blocked_molds(db, machine_id)


def _lookup_fail_closed(db: Session, fn):
    """Run a gate lookup inside a savepoint. Returns (rows, failed):
    any failure rolls back to the savepoint (session stays usable)
    and reports failed=True so the caller blocks release instead of
    treating an unverifiable quarantine/changeover state as clear."""
    try:
        with db.begin_nested():
            return fn(), False
    except Exception:
        return [], True


def evaluate_machine_release(db: Session, machine_id, part_id=None,
                             batch_lot=None, part_revision_id=None,
                             now_utc: datetime | None = None,
                             material_batch_id=None) -> dict:
    """Unified release gate keyed by machine + part + batch/lot +
    revision. Omitting part/batch/revision is the machine-summary
    scope (table/badge); release-check must pass the full key."""
    now = aware(now_utc) or datetime.now(timezone.utc)
    policy = ensure_validity_policy(db)
    batch_text = (batch_lot or "").strip() or None
    blank_batch = batch_lot is not None and batch_text is None
    machine = (db.query(models.Machine)
               .filter(models.Machine.id == machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    part = None
    revision = None
    if part_revision_id:
        revision = (db.query(models.PartRevision)
                    .options(joinedload(models.PartRevision.part))
                    .filter(models.PartRevision.id == part_revision_id)
                    .first())
        if revision:
            part = revision.part
    if part_id and (part is None or part.id != part_id):
        named_part = db.query(models.Part).filter(
            models.Part.id == part_id).first()
        if part is None:
            part = named_part
    effective_part_id = part.id if part else part_id
    if revision is not None and not part_id:
        effective_part_id = revision.part_id

    blocking: list[dict] = []
    warnings: list[dict] = []

    def reason(code, message, blocks, **extra):
        entry = {"code": code, "message": message, **extra}
        (blocking if blocks else warnings).append(entry)
        return entry

    # --- part / revision identity: deleted, inactive, non-current or
    # mismatched part keys block outright (not policy-configurable).
    part_blocked = False
    if part_revision_id and revision is None:
        part_blocked = True
        reason("PART_REVISION_NOT_FOUND",
               "Part revision not found; production release blocked", True)
    if part_id and part is None:
        part_blocked = True
        reason("PART_NOT_FOUND",
               "Part not found; production release blocked", True)
    if revision is not None and part_id and revision.part_id != part_id:
        part_blocked = True
        reason("PART_REVISION_MISMATCH",
               "part_id does not match part_revision_id; production "
               "release blocked", True)
    if part is not None and (part.deleted_at is not None
                             or not part.is_active):
        part_blocked = True
        reason("PART_INACTIVE",
               f"Part {part.part_number} is deleted or inactive; "
               "production release blocked", True)
    if revision is not None and not revision.is_current:
        part_blocked = True
        reason("PART_REVISION_NOT_CURRENT",
               f"Part revision {revision.revision_code} is not the "
               "current revision; production release blocked", True)

    # --- material lot: explicit id, or resolved from free-text
    # batch_lot so a rejected/expired lot code cannot bypass IQC.
    material_batch = None
    raw_reasons: list[dict] = []
    effective_material_id = material_batch_id
    if batch_text:
        resolved, candidates = resolve_material_batch(
            db, batch_text, part_id=effective_part_id)
        if resolved is not None:
            if material_batch_id and resolved.id != material_batch_id:
                raw_reasons.append({
                    "code": "MATERIAL_BATCH_MISMATCH",
                    "message": f"Batch/lot {batch_text} is material lot "
                               f"{resolved.internal_lot_code}, not the "
                               "linked material lot; production release "
                               "blocked",
                    "material_batch_id": str(resolved.id),
                    "internal_lot_code": resolved.internal_lot_code})
            elif not material_batch_id:
                effective_material_id = resolved.id
                material_batch = resolved
        elif candidates and not (
                material_batch_id
                and any(c.id == material_batch_id for c in candidates)):
            raw_reasons.append({
                "code": "RAW_MATERIAL_NOT_APPROVED",
                "message": f"Batch/lot {batch_text} matches multiple "
                           "material lots and cannot be verified; "
                           "production release blocked",
                "batch_lot": batch_text})
    if effective_material_id:
        try:
            from .sqm_service import raw_material_reasons
            material_batch, found_reasons = raw_material_reasons(
                db, effective_material_id, part_id=effective_part_id)
            raw_reasons.extend(found_reasons)
        except Exception:
            db.rollback()
            raw_reasons.append({
                "code": "RAW_MATERIAL_NOT_APPROVED",
                "message": "Material lot could not be verified; "
                           "production release blocked",
                "material_batch_id": str(effective_material_id)})

    approved = None
    open_quarantine = []
    open_changeovers = []
    overdue_molds = []
    mold_failed = False
    valid_until = None
    valid_until_source = None
    open_requirement = None
    state = None

    if machine is None:
        state = "BLOCKED"
        reason("MACHINE_NOT_FOUND", "Machine not found", True)
        blocking.extend(raw_reasons)
    elif not machine.is_active:
        state = "BLOCKED"
        reason("MACHINE_INACTIVE",
               f"Machine {machine.code} is inactive", True)
        blocking.extend(raw_reasons)
    else:
        open_quarantine, quarantine_failed = _lookup_fail_closed(
            db, lambda: _open_holds_for_gate(
                db, machine_id, part_id=effective_part_id,
                batch_lot=batch_text,
                part_revision_id=part_revision_id,
                material_batch_id=effective_material_id,
                batch_codes=(
                    (material_batch.internal_lot_code,
                     material_batch.supplier_batch_no)
                    if material_batch is not None else None)))
        open_changeovers, changeover_failed = _lookup_fail_closed(
            db, lambda: _open_changeovers_for_gate(
                db, machine_id, part_id=effective_part_id))
        overdue_molds, mold_failed = _lookup_fail_closed(
            db, lambda: _overdue_blocked_molds_for_gate(db, machine_id))
        open_requirement = _open_requirement(
            db, machine_id, effective_part_id, part_revision_id)
        candidates = _approved_candidates(
            db, machine_id, effective_part_id, batch_lot=batch_text,
            part_revision_id=part_revision_id,
            material_batch=material_batch, blank_batch=blank_batch)
        # Pick a still-valid approval when one exists; otherwise the
        # candidate with the latest validity (for EXPIRED reporting).
        scored = []
        for cand in candidates:
            cand_until, cand_source = _candidate_valid_until(
                db, cand, policy)
            shift_event = None
            if policy.expire_on_shift_change and cand.submitted_at:
                shift_event = _shift_change_after(
                    db, machine_id, effective_part_id,
                    aware(cand.submitted_at))
                if shift_event and (cand_until is None or
                                    aware(shift_event.occurred_at)
                                    < cand_until):
                    cand_until = aware(shift_event.occurred_at)
                    cand_source = "shift_change"
            scored.append((cand, cand_until, cand_source, shift_event))
        if scored:
            def releasable(entry):
                rev = entry[0].part_revision
                part_row = rev.part if rev else None
                return bool(rev and rev.is_current and part_row
                            and part_row.deleted_at is None
                            and part_row.is_active)
            usable = [s for s in scored if releasable(s)] or scored
            still_valid = [s for s in usable
                           if s[1] is not None and now < s[1]]
            pool = still_valid or usable
            approved, valid_until, valid_until_source, shift_event = max(
                pool, key=lambda s: (
                    s[1] or datetime.min.replace(tzinfo=timezone.utc),
                    aware(s[0].submitted_at)
                    or datetime.min.replace(tzinfo=timezone.utc)))
        else:
            shift_event = None
        # Mismatch evidence: an approval exists for the machine/part
        # but not for this batch/lot or revision.
        mismatch = None
        if approved is None and (batch_text or blank_batch
                                 or part_revision_id
                                 or material_batch is not None):
            others = _approved_candidates(
                db, machine_id, effective_part_id)
            if others:
                other = others[0]
                if part_revision_id and \
                        other.part_revision_id != part_revision_id:
                    mismatch = ("REVISION_MISMATCH",
                                "Approved FPA is for a different part "
                                "revision; this revision needs its own FPA")
                elif blank_batch or (
                        (batch_text or material_batch is not None)
                        and _norm_lot(other.batch_lot) != _norm_lot(batch_text)
                        and not (material_batch is not None
                                 and (other.material_batch_id
                                      == material_batch.id
                                      or _norm_lot(other.batch_lot) in {
                                          _norm_lot(material_batch.internal_lot_code),
                                          _norm_lot(material_batch.supplier_batch_no)}))):
                    mismatch = ("BATCH_LOT_MISMATCH",
                                "Approved FPA is for a different batch/lot; "
                                "this batch/lot needs its own FPA")

        for raw in raw_reasons:
            blocking.append(raw)
        if quarantine_failed:
            reason("QUARANTINE_LOOKUP_FAILED",
                   "Quarantine state could not be verified; production "
                   "release blocked (fail-closed)", True)
        elif open_quarantine:
            reason("QUARANTINED",
                   "Open quarantine hold blocks production release "
                   f"({', '.join(r.hold_tag_no for r in open_quarantine)})",
                   policy.block_on_quarantine,
                   open_quarantine_count=len(open_quarantine),
                   hold_tag_nos=[r.hold_tag_no for r in open_quarantine])
        if changeover_failed:
            reason("CHANGEOVER_LOOKUP_FAILED",
                   "Changeover state could not be verified; production "
                   "release blocked (fail-closed)", True)
        elif open_changeovers:
            reason("CHANGEOVER_OPEN",
                   "A changeover clearance is open on this machine "
                   f"({', '.join(r.clearance_number for r in open_changeovers)}); "
                   "clear the setup first",
                   policy.block_on_changeover,
                   active_changeover_id=str(open_changeovers[0].id),
                   clearance_numbers=[r.clearance_number
                                      for r in open_changeovers])
        if mold_failed:
            reason("MOLD_PM_LOOKUP_FAILED",
                   "Mold PM state could not be verified; production "
                   "release blocked (fail-closed)", True)
        elif overdue_molds:
            reason("MOLD_PM_OVERDUE",
                   "Mounted mold PM overdue with BLOCK lock mode "
                   f"({', '.join(m.mold_code for m in overdue_molds)}); "
                   "complete and verify mold PM before release", True,
                   mold_codes=[m.mold_code for m in overdue_molds],
                   mold_pm_overdue_count=len(overdue_molds))
        if open_requirement:
            reason("FPA_REQUIREMENT_OPEN",
                   "An open FPA requirement must be fulfilled or waived "
                   "by Quality before release",
                   policy.block_on_open_requirement,
                   requirement_id=str(open_requirement.id),
                   requirement_status=open_requirement.status)
        if approved is None:
            if mismatch:
                reason(mismatch[0], mismatch[1],
                       policy.block_on_missing_fpa,
                       batch_lot=batch_text,
                       part_revision_id=(str(part_revision_id)
                                         if part_revision_id else None))
            reason("NO_APPROVED_FPA",
                   "No approved FPA exists for this machine"
                   + (" and part" if effective_part_id else "")
                   + (f" batch/lot {batch_text}" if batch_text else "")
                   + (" revision" if part_revision_id else ""),
                   policy.block_on_missing_fpa)
        else:
            # The approved record's own part/revision must still be
            # releasable in summary scope too (part since deleted /
            # deactivated, revision since superseded).
            approved_rev = approved.part_revision
            approved_part = approved_rev.part if approved_rev else None
            if not part_blocked and approved_part is not None and (
                    approved_part.deleted_at is not None
                    or not approved_part.is_active):
                part_blocked = True
                reason("PART_INACTIVE",
                       f"Part {approved_part.part_number} is deleted or "
                       "inactive; production release blocked", True)
            elif not part_blocked and approved_rev is not None \
                    and not approved_rev.is_current \
                    and not part_revision_id:
                part_blocked = True
                reason("PART_REVISION_NOT_CURRENT",
                       f"Approved FPA is for revision "
                       f"{approved_rev.revision_code}, which is not the "
                       "current revision; production release blocked",
                       True)
            if valid_until is None:
                reason("FPA_VALIDITY_UNKNOWN",
                       "Approved FPA has no validity evidence "
                       "(no valid_until stamp or submission time); "
                       "a new FPA is required", policy.block_on_expired)
            elif now >= valid_until:
                if valid_until_source == "shift_change":
                    reason("EXPIRED_SHIFT_CHANGE",
                           "FPA validity expired on shift change "
                           "(configured policy)", policy.block_on_expired,
                           change_event_id=(str(shift_event.id)
                                            if shift_event else None),
                           valid_until=utc_iso(valid_until))
                else:
                    reason("FPA_EXPIRED",
                           "Approved FPA validity has expired; a new FPA "
                           "is required", policy.block_on_expired,
                           valid_until=utc_iso(valid_until))
            elif now >= valid_until - timedelta(
                    minutes=policy.expiring_soon_minutes):
                warnings.append({
                    "code": "FPA_EXPIRING_SOON",
                    "message": "Approved FPA validity expires soon",
                    "valid_until": utc_iso(valid_until)})

        codes = {r["code"] for r in blocking + warnings}
        if part_blocked or codes & {
                "RAW_MATERIAL_NOT_APPROVED", "RAW_MATERIAL_EXPIRED",
                "MATERIAL_BATCH_MISMATCH", "QUARANTINE_LOOKUP_FAILED",
                "CHANGEOVER_LOOKUP_FAILED", "MOLD_PM_OVERDUE",
                "MOLD_PM_LOOKUP_FAILED", "SUPPLIER_NOT_APPROVED",
                "ASL_NOT_APPROVED"}:
            state = "BLOCKED"
        elif codes & {"QUARANTINED", "QUARANTINE_HOLD_OPEN"}:
            state = "QUARANTINED"
        elif "CHANGEOVER_OPEN" in codes:
            state = "CHANGEOVER_OPEN"
        elif "FPA_REQUIREMENT_OPEN" in codes or "NO_APPROVED_FPA" in codes:
            state = "FPA_REQUIRED"
        elif codes & {"FPA_EXPIRED", "EXPIRED_SHIFT_CHANGE",
                      "FPA_VALIDITY_UNKNOWN"}:
            state = "EXPIRED"
        elif "FPA_EXPIRING_SOON" in codes:
            state = "EXPIRING_SOON"
        elif approved is not None:
            state = "VALID"
        else:
            state = "BLOCKED"

    minutes_remaining = None
    if valid_until is not None:
        minutes_remaining = int((valid_until - now).total_seconds() // 60)
    return {
        "machine_id": str(machine_id),
        "machine_code": machine.code if machine else None,
        "machine_name": machine.name if machine else None,
        "part_id": str(effective_part_id) if effective_part_id else None,
        "part_number": part.part_number if part else None,
        "batch_lot": batch_text,
        "material_batch_id": (str(effective_material_id)
                              if effective_material_id else None),
        "internal_lot_code": (material_batch.internal_lot_code
                              if material_batch else None),
        "material_iqc_status": (material_batch.iqc_status
                                if material_batch else None),
        "part_revision_id": (str(part_revision_id)
                             if part_revision_id else None),
        "revision_code": revision.revision_code if revision else None,
        "scope": ("machine+part+batch+revision"
                  if effective_part_id and batch_text and part_revision_id
                  else "machine_summary" if not effective_part_id
                  else "machine+part"),
        "state": state,
        "can_release": not blocking,
        "blocking_reasons": blocking,
        "warnings": warnings,
        "approved_inspection_id": str(approved.id) if approved else None,
        "approved_inspection_number": (
            approved.inspection_number if approved else None),
        "approved_at": (utc_iso(aware(approved.submitted_at))
                        if approved and approved.submitted_at else None),
        "valid_until": utc_iso(valid_until) if valid_until else None,
        "valid_until_source": valid_until_source,
        "minutes_remaining": minutes_remaining,
        "open_requirement_id": (str(open_requirement.id)
                                if open_requirement else None),
        "open_quarantine_count": len(open_quarantine),
        "active_changeover_id": (str(open_changeovers[0].id)
                                 if open_changeovers else None),
        "open_changeover_count": len(open_changeovers),
        "mold_pm_overdue_count": len(overdue_molds),
        "mold_pm_overdue_codes": [m.mold_code for m in overdue_molds],
        "policy_version": policy.version,
        "policy_is_demo": bool(policy.is_demo),
        "disclaimer": DISCLAIMER if policy.is_demo else None,
        "evaluated_at": utc_iso(now),
    }


def evaluate_release_gate(db: Session, batch_lot, part_id=None,
                          part_revision_id=None,
                          material_batch_id=None,
                          now_utc: datetime | None = None) -> dict:
    """Dispatch-gate release evaluation keyed by part + revision +
    batch/lot (no machine: the shipment is at the dock, not on a
    machine). Reuses the same validity policy, approved-FPA
    candidates, free-text MaterialBatch resolution and raw-material
    reasons as evaluate_machine_release. Fail-closed: a blank lot,
    unknown/inactive part, non-current revision, ambiguous material
    lot, unapproved/expired material, or a missing/expired FPA for
    the exact key all block. Quarantine holds are checked by the
    caller (dispatch_service) so hold tags surface verbatim.
    Returns {state, can_release, blocking_reasons, warnings, ...}.
    """
    now = aware(now_utc) or datetime.now(timezone.utc)
    policy = ensure_validity_policy(db)
    batch_text = (batch_lot or "").strip() or None
    blocking: list[dict] = []
    warnings: list[dict] = []

    def reason(code, message, blocks=True, **extra):
        (blocking if blocks else warnings).append(
            {"code": code, "message": message, **extra})

    part = (db.query(models.Part).filter(models.Part.id == part_id)
            .first() if part_id else None)
    revision = (db.query(models.PartRevision)
                .filter(models.PartRevision.id == part_revision_id)
                .first() if part_revision_id else None)
    if part_id and part is None:
        reason("PART_NOT_FOUND", "Expected part not found; dispatch "
               "blocked")
    if part is not None and (part.deleted_at is not None
                             or not part.is_active):
        reason("PART_INACTIVE",
               f"Part {part.part_number} is deleted or inactive; "
               "dispatch blocked")
    if part_revision_id and revision is None:
        reason("PART_REVISION_NOT_FOUND",
               "Expected part revision not found; dispatch blocked")
    if revision is not None and part_id and revision.part_id != part_id:
        reason("PART_REVISION_MISMATCH",
               "Expected revision does not belong to the expected "
               "part; dispatch blocked")
    if revision is not None and not revision.is_current:
        reason("PART_REVISION_NOT_CURRENT",
               f"Revision {revision.revision_code} is not the "
               "current revision; dispatch blocked")
    if batch_text is None:
        reason("LOT_CODE_MISSING",
               "Internal lot code is blank; dispatch blocked "
               "(fail-closed)")

    # Material lot: resolve free text so a held/rejected lot code
    # typed by hand cannot bypass IQC; ambiguity blocks.
    material_batch = None
    effective_material_id = material_batch_id
    if batch_text:
        resolved, candidates = resolve_material_batch(
            db, batch_text, part_id=part_id)
        if resolved is not None:
            if material_batch_id and resolved.id != material_batch_id:
                reason("MATERIAL_BATCH_MISMATCH",
                       f"Lot {batch_text} is material lot "
                       f"{resolved.internal_lot_code}, not the linked "
                       "material lot; dispatch blocked",
                       material_batch_id=str(resolved.id),
                       internal_lot_code=resolved.internal_lot_code)
            elif not material_batch_id:
                effective_material_id = resolved.id
                material_batch = resolved
        elif candidates and not (
                material_batch_id
                and any(c.id == material_batch_id for c in candidates)):
            reason("MATERIAL_LOT_AMBIGUOUS",
                   f"Lot {batch_text} matches multiple material lots "
                   "and cannot be verified; dispatch blocked",
                   batch_lot=batch_text)
    if effective_material_id:
        try:
            from .sqm_service import raw_material_reasons
            material_batch, found = raw_material_reasons(
                db, effective_material_id, part_id=part_id)
            blocking.extend(found)
        except Exception:
            db.rollback()
            reason("RAW_MATERIAL_NOT_APPROVED",
                   "Material lot could not be verified; dispatch "
                   "blocked (fail-closed)",
                   material_batch_id=str(effective_material_id))

    approved = None
    valid_until = None
    if batch_text and part is not None and revision is not None:
        candidates = _approved_candidates(
            db, None, part_id, batch_lot=batch_text,
            part_revision_id=part_revision_id,
            material_batch=material_batch)
        scored = []
        for cand in candidates:
            cand_until, _src = _candidate_valid_until(db, cand, policy)
            scored.append((cand, cand_until))
        still_valid = [x for x in scored
                       if x[1] is not None and now < x[1]]
        pool = still_valid or scored
        if pool:
            approved, valid_until = max(
                pool, key=lambda x: (
                    x[1] or datetime.min.replace(tzinfo=timezone.utc),
                    aware(x[0].submitted_at)
                    or datetime.min.replace(tzinfo=timezone.utc)))
        if approved is None:
            reason("NO_APPROVED_FPA",
                   "No approved FPA exists for this part, revision "
                   f"and batch/lot {batch_text}; dispatch blocked",
                   blocks=policy.block_on_missing_fpa,
                   batch_lot=batch_text)
        elif valid_until is None:
            reason("FPA_VALIDITY_UNKNOWN",
                   "Approved FPA has no validity evidence; a new "
                   "FPA is required before dispatch",
                   blocks=policy.block_on_expired)
        elif now >= valid_until:
            reason("FPA_EXPIRED",
                   "Approved FPA validity has expired; a new FPA is "
                   "required before dispatch",
                   blocks=policy.block_on_expired,
                   valid_until=utc_iso(valid_until))
        elif now >= valid_until - timedelta(
                minutes=policy.expiring_soon_minutes):
            warnings.append({
                "code": "FPA_EXPIRING_SOON",
                "message": "Approved FPA validity expires soon",
                "valid_until": utc_iso(valid_until)})

    codes = {r["code"] for r in blocking}
    if codes & {"FPA_EXPIRED", "FPA_VALIDITY_UNKNOWN"}:
        state = "EXPIRED"
    elif "NO_APPROVED_FPA" in codes:
        state = "FPA_REQUIRED"
    elif blocking:
        state = "BLOCKED"
    elif approved is not None:
        state = "EXPIRING_SOON" if warnings else "VALID"
    else:
        state = "BLOCKED"
        if not blocking:
            reason("GATE_UNVERIFIED",
                   "Release gate could not verify this lot; "
                   "dispatch blocked (fail-closed)")
    return {
        "state": state,
        "can_release": not blocking,
        "blocking_reasons": blocking,
        "warnings": warnings,
        "batch_lot": batch_text,
        "material_batch_id": (str(effective_material_id)
                              if effective_material_id else None),
        "internal_lot_code": (material_batch.internal_lot_code
                              if material_batch else None),
        "material_iqc_status": (material_batch.iqc_status
                                if material_batch else None),
        "approved_inspection_id": str(approved.id) if approved else None,
        "approved_inspection_number": (
            approved.inspection_number if approved else None),
        "valid_until": utc_iso(valid_until) if valid_until else None,
        "policy_version": policy.version,
        "policy_is_demo": bool(policy.is_demo),
        "evaluated_at": utc_iso(now),
    }
