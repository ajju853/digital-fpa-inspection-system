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
machine badge) is a summary scope and is labelled as such.

Invariants:
- Validity values are configuration, never invented factory standards:
  shipped defaults are DEMO/proposed (is_demo=True + disclaimer) until
  Quality confirms official values. Shift-change expiry defaults OFF.
- valid_until is stamped only on the transition INTO APPROVED; an
  already-APPROVED inspection is never modified or auto-approved here.
  Legacy approvals without a stamp get a read-only computed expiry.
- QUARANTINED is wired (Phase 2) to open quarantine_records scoped
  machine + part + batch/lot + revision; CHANGEOVER_OPEN is wired
  (Phase 4) to open changeover_clearances (DRAFT/LINE_CLEARED/
  SETUP_VERIFIED/BLOCKED) for the machine (+ to-part when named).
  Clearing a changeover raises an FpaRequirement, so the gate then
  stays FPA_REQUIRED until an approved FPA fulfils it — clearance
  alone never releases production.
- Only inspection_kind == 'FPA' approvals count; PATROL/CHANGEOVER
  records never satisfy (or pollute) the FPA release gate.
- Notifications/scheduling touched by this phase use the existing
  DB-backed Notification table with dedupe keys (durable,
  restart-safe) — never in-memory-only queues. Any later-phase
  scheduler/outbox must likewise be DB-backed with dedupe.
- Later-phase design notes (Ajju corrections, not Phase 1 scope):
  patrol only on running machines / active shift (Phase 4);
  quarantine must carry lot/batch traceability (Phase 2); NCR is
  severity-based — minor = simple correction, major/critical = full
  8D/CAPA + mandatory effectiveness verification before closure
  (Phase 3); barcode guard must reject duplicate/unregistered and
  revision-mismatch barcodes, not only from-part mixing.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.orm import Session, joinedload

from . import fpa_trigger_models as tm
from . import models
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
    current = ensure_validity_policy(db)
    current.is_active = False
    policy = tm.FpaValidityPolicy(
        version=current.version + 1, is_active=True,
        is_demo=_policy_is_demo(values, current),
        note=values.get("note"), created_by=user.id,
        **{f: values[f] for f in _POLICY_FIELDS})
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


def _latest_approved_fpa(db: Session, machine_id, part_id,
                         batch_lot=None, part_revision_id=None):
    """Latest APPROVED FPA for the exact gate key. When batch/lot or
    revision is given, only an approval for that same batch/lot /
    revision matches — a different batch or revision never releases."""
    q = (db.query(models.Inspection)
         .options(joinedload(models.Inspection.part_revision)
                  .joinedload(models.PartRevision.part))
         .filter(models.Inspection.machine_id == machine_id,
                 models.Inspection.status == "APPROVED",
                 models.Inspection.inspection_kind == "FPA"))
    if part_revision_id:
        q = q.filter(
            models.Inspection.part_revision_id == part_revision_id)
    elif part_id:
        q = q.join(models.PartRevision,
                   models.PartRevision.id == models.Inspection.part_revision_id) \
             .filter(models.PartRevision.part_id == part_id)
    rows = q.order_by(models.Inspection.submitted_at.desc(),
                      models.Inspection.created_at.desc()).all()
    if batch_lot:
        wanted = _norm_lot(batch_lot)
        rows = [r for r in rows if _norm_lot(r.batch_lot) == wanted]
    return rows[0] if rows else None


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


def _later_phase_block(db: Session, table_names, machine_id, part_id):
    """Defensive probe for later-phase tables (quarantine / changeover).

    Returns True only when such a table exists AND holds an open row
    for this machine (and part, when the table is part-scoped). Absent
    tables / unknown shapes never crash the gate.
    """
    try:
        inspector = sa_inspect(db.bind)
        existing = set(inspector.get_table_names())
    except Exception:
        return False
    for table in table_names:
        if table not in existing:
            continue
        try:
            columns = {c["name"] for c in inspector.get_columns(table)}
            if "machine_id" not in columns:
                continue
            clauses = ["machine_id = :machine_id"]
            params = {"machine_id": str(machine_id)}
            if "status" in columns:
                clauses.append(
                    "upper(status) IN ('OPEN','ACTIVE','PENDING','QUARANTINED',"
                    "'IN_PROGRESS','ON_HOLD','HELD')")
            if part_id and "part_id" in columns:
                clauses.append("(part_id = :part_id OR part_id IS NULL)")
                params["part_id"] = str(part_id)
            row = db.execute(
                text(f"SELECT 1 FROM {table} WHERE " + " AND ".join(clauses)
                     + " LIMIT 1"), params).first()
            if row:
                return True
        except Exception:
            db.rollback()
            continue
    return False


def evaluate_machine_release(db: Session, machine_id, part_id=None,
                             batch_lot=None, part_revision_id=None,
                             now_utc: datetime | None = None,
                             material_batch_id=None) -> dict:
    """Unified release gate keyed by machine + part + batch/lot +
    revision. Omitting part/batch/revision is the machine-summary
    scope (table/badge); release-check should pass the full key."""
    now = aware(now_utc) or datetime.now(timezone.utc)
    policy = ensure_validity_policy(db)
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
            part_id = part.id if part else part_id
    if part_id and part is None:
        part = db.query(models.Part).filter(
            models.Part.id == part_id,
            models.Part.deleted_at.is_(None)).first()

    blocking: list[dict] = []
    warnings: list[dict] = []
    material_batch = None
    raw_reasons: list[dict] = []
    if material_batch_id:
        # SQM-2 raw-material gate: a linked lot that is unknown,
        # not IQC ACCEPTED/RELEASED, expired or for another part
        # blocks release outright (not policy-configurable).
        try:
            from .sqm_service import raw_material_reasons
            material_batch, raw_reasons = raw_material_reasons(
                db, material_batch_id, part_id=part_id)
        except Exception:
            db.rollback()
            raw_reasons = [{
                "code": "RAW_MATERIAL_NOT_APPROVED",
                "message": "Material lot could not be verified; "
                           "production release blocked",
                "material_batch_id": str(material_batch_id)}]

    def reason(code, message, blocks, **extra):
        entry = {"code": code, "message": message, **extra}
        (blocking if blocks else warnings).append(entry)
        return entry

    approved = None
    open_quarantine = []
    open_changeovers = []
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
        # Phase 2: open HOLD/PARTIAL_RELEASE records scoped to the
        # exact gate key (machine+part+batch+revision). A hold on a
        # different batch/revision does not block this key; approving
        # a new FPA never auto-releases a quarantined lot.
        try:
            from .containment_service import open_holds_for_gate
            open_quarantine = open_holds_for_gate(
                db, machine_id, part_id=part_id, batch_lot=batch_lot,
                part_revision_id=part_revision_id)
        except Exception:
            db.rollback()
            open_quarantine = []
        quarantined = bool(open_quarantine)
        try:
            from .changeover_service import open_changeovers_for_gate
            open_changeovers = open_changeovers_for_gate(
                db, machine_id, part_id=part_id)
        except Exception:
            db.rollback()
            open_changeovers = []
        changeover_open = bool(open_changeovers)
        open_requirement = _open_requirement(
            db, machine_id, part_id, part_revision_id)
        approved = _latest_approved_fpa(
            db, machine_id, part_id, batch_lot=batch_lot,
            part_revision_id=part_revision_id)
        # Mismatch evidence: an approval exists for the machine/part
        # but not for this batch/lot or revision.
        mismatch = None
        if approved is None and (batch_lot or part_revision_id):
            other = _latest_approved_fpa(db, machine_id, part_id)
            if other is not None:
                if part_revision_id and other.part_revision_id != part_revision_id:
                    mismatch = ("REVISION_MISMATCH",
                                "Approved FPA is for a different part "
                                "revision; this revision needs its own FPA")
                elif batch_lot and _norm_lot(other.batch_lot) != _norm_lot(batch_lot):
                    mismatch = ("BATCH_LOT_MISMATCH",
                                "Approved FPA is for a different batch/lot; "
                                "this batch/lot needs its own FPA")

        for raw in raw_reasons:
            blocking.append(raw)
        if quarantined:
            reason("QUARANTINED",
                   "Open quarantine hold blocks production release "
                   f"({', '.join(r.hold_tag_no for r in open_quarantine)})",
                   policy.block_on_quarantine,
                   open_quarantine_count=len(open_quarantine),
                   hold_tag_nos=[r.hold_tag_no for r in open_quarantine])
        if changeover_open:
            reason("CHANGEOVER_OPEN",
                   "A changeover clearance is open on this machine "
                   f"({', '.join(r.clearance_number for r in open_changeovers)}); "
                   "clear the setup first",
                   policy.block_on_changeover,
                   active_changeover_id=str(open_changeovers[0].id),
                   clearance_numbers=[r.clearance_number
                                      for r in open_changeovers])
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
                       batch_lot=batch_lot,
                       part_revision_id=(str(part_revision_id)
                                         if part_revision_id else None))
            reason("NO_APPROVED_FPA",
                   "No approved FPA exists for this machine"
                   + (" and part" if part_id else "")
                   + (f" batch/lot {batch_lot}" if batch_lot else "")
                   + (" revision" if part_revision_id else ""),
                   policy.block_on_missing_fpa)
        else:
            if approved.valid_until is not None:
                valid_until = aware(approved.valid_until)
                valid_until_source = "stamped_on_approval"
            elif approved.submitted_at is not None:
                # Legacy approval (pre-Phase-1): read-only computed
                # expiry; the approved record itself is never modified.
                valid_until = aware(approved.submitted_at) + timedelta(
                    hours=policy.validity_hours)
                valid_until_source = "computed_legacy"
            if policy.expire_on_shift_change and approved.submitted_at:
                shift_event = _shift_change_after(
                    db, machine_id, part_id, aware(approved.submitted_at))
                if shift_event:
                    reason("EXPIRED_SHIFT_CHANGE",
                           "FPA validity expired on shift change "
                           "(configured policy)", policy.block_on_expired,
                           change_event_id=str(shift_event.id))
                    if valid_until is None or aware(shift_event.occurred_at) < valid_until:
                        valid_until = aware(shift_event.occurred_at)
                        valid_until_source = "shift_change"
            if valid_until is not None and now >= valid_until:
                if not any(r["code"] == "EXPIRED_SHIFT_CHANGE"
                           for r in blocking + warnings):
                    reason("FPA_EXPIRED",
                           "Approved FPA validity has expired; a new FPA "
                           "is required", policy.block_on_expired,
                           valid_until=utc_iso(valid_until))
            elif valid_until is not None and now >= valid_until - timedelta(
                    minutes=policy.expiring_soon_minutes):
                warnings.append({
                    "code": "FPA_EXPIRING_SOON",
                    "message": "Approved FPA validity expires soon",
                    "valid_until": utc_iso(valid_until)})

        codes = {r["code"] for r in blocking + warnings}
        if codes & {"RAW_MATERIAL_NOT_APPROVED",
                    "RAW_MATERIAL_EXPIRED"}:
            state = "BLOCKED"
        elif "QUARANTINED" in codes:
            state = "QUARANTINED"
        elif "CHANGEOVER_OPEN" in codes:
            state = "CHANGEOVER_OPEN"
        elif "FPA_REQUIREMENT_OPEN" in codes or "NO_APPROVED_FPA" in codes:
            state = "FPA_REQUIRED"
        elif codes & {"FPA_EXPIRED", "EXPIRED_SHIFT_CHANGE"}:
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
        "part_id": str(part_id) if part_id else None,
        "part_number": part.part_number if part else None,
        "batch_lot": batch_lot,
        "material_batch_id": (str(material_batch_id)
                              if material_batch_id else None),
        "internal_lot_code": (material_batch.internal_lot_code
                              if material_batch else None),
        "material_iqc_status": (material_batch.iqc_status
                                if material_batch else None),
        "part_revision_id": (str(part_revision_id)
                             if part_revision_id else None),
        "revision_code": revision.revision_code if revision else None,
        "scope": ("machine+part+batch+revision"
                  if part_id and batch_lot and part_revision_id
                  else "machine_summary" if not part_id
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
        "policy_version": policy.version,
        "policy_is_demo": bool(policy.is_demo),
        "disclaimer": DISCLAIMER if policy.is_demo else None,
        "evaluated_at": utc_iso(now),
    }
