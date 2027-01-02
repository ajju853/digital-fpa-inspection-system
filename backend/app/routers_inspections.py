import hashlib
import json
import os
import shutil
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Header, Query, Request, Response, UploadFile
from sqlalchemy import func, or_, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from . import models, schemas
from .config import get_settings
from .database import get_db
from .deps import (ApiError, created_id_cursor, cursor_datetime, cursor_page,
                   decode_cursor,
                   decode_created_id_cursor, encode_cursor, get_current_user,
                   get_current_user_optional, require_permission,
                   user_permissions)
from .security import (DOWNLOAD_URL_TTL_SECONDS, sign_download_url,
                       verify_download_signature)
from .routers_master import storage_path
from .upload_validation import InvalidImageError, sanitize_image_bytes
from .schemas import as_utc, utc_iso
from .serializers import (get_setting, inspection_out,
                          prefetch_inspection_counts,
                          prefetch_inspection_details,
                          resolve_template_version)
from .gauge_models import Gauge, GaugeUsage
from .gauge_service import (gauge_required, record_usage,
                            validate_gauge_for_checkpoint)
from .services import (audit, calculate_status, checkpoint_is_configured,
                       evaluate_checkpoint, inputs_hash, is_placeholder_label,
                       is_production_env, normalize_barcode, notify,
                       notify_role, utcnow, validate_barcode_format)

router = APIRouter(tags=["inspections"])
settings = get_settings()
BARCODE_TYPES = ("INTERNAL", "EXTERNAL", "BIN_CARD")
# Barcode evidence photos: one READY photo per barcode type at submit.
BARCODE_PHOTO_TYPES = {t: f"BARCODE_{t}" for t in BARCODE_TYPES}
PHOTO_TYPES = ("CHECKPOINT", "SURFACE", "GENERAL", *BARCODE_PHOTO_TYPES.values())


def _revalidation_missing(db: Session, insp: models.Inspection) -> list[str]:
    """Submit/approval revalidation (master data may have changed
    since the draft was created): active machine/part, current part
    revision, active surface grade, batch/lot present (FPA), and the
    material-lot IQC gate for the linked/resolved lot."""
    missing: list[str] = []
    machine = insp.machine or db.get(models.Machine, insp.machine_id)
    if machine is None or machine.deleted_at is not None \
            or not machine.is_active:
        missing.append("machine_inactive")
    revision = insp.part_revision or db.get(
        models.PartRevision, insp.part_revision_id)
    part = revision.part if revision else None
    if revision is None or part is None or part.deleted_at is not None \
            or not part.is_active:
        missing.append("part_inactive")
    elif not revision.is_current:
        missing.append("part_revision_not_current")
    if insp.surface_grade_id:
        grade = insp.surface_grade or db.get(
            models.SurfaceGrade, insp.surface_grade_id)
        if grade is None or not grade.is_active:
            missing.append("surface_grade_inactive")
    if (getattr(insp, "inspection_kind", "FPA") or "FPA") == "FPA" \
            and not (insp.batch_lot or "").strip() \
            and not insp.material_batch_id:
        missing.append("batch_lot")
    # Material lot: linked id, or free-text batch resolving to a lot.
    try:
        from .release_gate import resolve_material_batch
        from .sqm_service import raw_material_reasons
        material_id = insp.material_batch_id
        if not material_id and (insp.batch_lot or "").strip():
            resolved, candidates = resolve_material_batch(
                db, insp.batch_lot,
                part_id=part.id if part else None)
            if resolved is not None:
                material_id = resolved.id
            elif candidates:
                missing.append("RAW_MATERIAL_NOT_APPROVED")
        if material_id:
            _batch, reasons = raw_material_reasons(
                db, material_id, part_id=part.id if part else None)
            for r in reasons:
                if r["code"] not in missing:
                    missing.append(r["code"])
    except Exception:
        missing.append("RAW_MATERIAL_NOT_APPROVED")
    return missing


def _is_superseded(db: Session, insp: models.Inspection) -> bool:
    """True once a correction revision of this record COMPLETED:
    the original is superseded and only COMMENT/CLOSE remain."""
    return db.query(models.InspectionRevision.id).filter_by(
        inspection_id=insp.id, status="COMPLETED").filter(
        models.InspectionRevision.superseding_inspection_id
        .isnot(None)).first() is not None


def _approval_missing(db: Session, insp: models.Inspection) -> list[str]:
    """Completeness gate for APPROVE (defense in depth behind submit):
    mirrors the submit completeness gate — every required checkpoint of
    the template version must have a result row with a verdict (not
    UNSET/missing, and the stored result itself must still evaluate to
    a verdict, never a stale PASS over a cleared/garbage result), NG
    checkpoints need remarks, all 3 barcodes must exist (manual entry
    with its reason), a surface grade must be set, READY INTERNAL /
    EXTERNAL / BIN_CARD barcode photos must exist, every NG checkpoint
    must carry a READY CHECKPOINT photo regardless of its
    photo_required flag (DEF-002: NG remark + photo are mandatory),
    every photo_required checkpoint must carry one too (when the
    template's required-photo policy blocks, mirroring submit), and every
    gauge-required checkpoint with a result must carry a gauge usage
    snapshot that was VALID when accepted. Legacy/seeded/
    imported records that reached UNDER_REVIEW/REJECTED without passing
    the submit gate must not be approvable. Policy outcomes (duplicate
    warning, invalid format routed to review) stay QE-dispositionable
    and are deliberately not blocked here."""
    missing: list[str] = []
    rows = {r.checkpoint_id: r for r in insp.checkpoint_results}
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(id=insp.template_version_id).first())
    required: dict = {}
    if tv:
        for cv in tv.checkpoint_versions:
            if cv.is_required:
                code = cv.checkpoint.code if cv.checkpoint else str(cv.checkpoint_id)
                required[cv.checkpoint_id] = code
    for r in insp.checkpoint_results:
        if (r.snapshot or {}).get("is_required"):
            required.setdefault(r.checkpoint_id, r.checkpoint.code)
    for checkpoint_id, code in required.items():
        row = rows.get(checkpoint_id)
        if row is None or not row.verdict or row.verdict == "UNSET" \
                or evaluate_checkpoint(
                    row.snapshot or {}, row.result_value,
                    float(row.numeric_value)
                    if row.numeric_value is not None else None) == "UNSET":
            missing.append(f"checkpoint:{code}")
    for r in insp.checkpoint_results:
        snapshot = r.snapshot or {}
        if not (snapshot.get("is_enabled") or snapshot.get("is_required")):
            continue
        verdict = evaluate_checkpoint(
            snapshot, r.result_value,
            float(r.numeric_value) if r.numeric_value is not None else None)
        if (verdict == "NG" or r.verdict == "NG") \
                and not (r.remark or "").strip():
            missing.append(f"remark:{r.checkpoint.code}")
    present_barcodes = {b.barcode_type for b in insp.barcodes}
    for btype in BARCODE_TYPES:
        if btype not in present_barcodes:
            missing.append(f"barcode:{btype}")
    for b in insp.barcodes:
        if b.scan_source == "MANUAL" and not (b.manual_reason or "").strip():
            missing.append(f"manual_reason:{b.barcode_type}")
    if not insp.surface_grade_id:
        missing.append("surface_grade")
    ready_photo_types = {p.photo_type for p in insp.photos
                         if p.upload_status == "READY"}
    for btype, ptype in BARCODE_PHOTO_TYPES.items():
        if ptype not in ready_photo_types:
            missing.append(f"barcode_photo:{btype}")
    # Checkpoint evidence mirror of the submit gate: a photo_required
    # checkpoint (enabled, or required even if a legacy snapshot has it
    # disabled) needs its own READY CHECKPOINT photo — a BARCODE_* /
    # SURFACE / GENERAL photo merely linked to the checkpoint is not
    # checkpoint evidence and must not double-count. The same policy
    # switches as submit apply (required_photo_policy + the
    # allow-submit-with-pending setting), so a record that legitimately
    # submitted under a non-blocking policy stays approvable.
    # DEF-002: an NG checkpoint needs that photo regardless of its
    # photo_required flag and regardless of those policy switches —
    # NG remark + photo are mandatory, like the remark gate above.
    rule_set = tv.rule_set if tv else dict(models.DEFAULT_RULE_SET)
    # Required-photo evidence is mandatory for APPROVAL under every
    # policy: REVIEW / allow-submit-with-pending only let the record
    # reach UNDER_REVIEW, they never make it approvable photo-less.
    photo_policy_blocks = True
    ready_checkpoint_photos = {
        p.checkpoint_id for p in insp.photos
        if p.upload_status == "READY" and p.photo_type == "CHECKPOINT"}
    for r in insp.checkpoint_results:
        snapshot = r.snapshot or {}
        if not (snapshot.get("is_enabled") or snapshot.get("is_required")):
            continue
        verdict = evaluate_checkpoint(
            snapshot, r.result_value,
            float(r.numeric_value) if r.numeric_value is not None else None)
        is_ng = verdict == "NG" or r.verdict == "NG"
        if (is_ng or (photo_policy_blocks
                      and snapshot.get("photo_required"))) \
                and r.checkpoint_id not in ready_checkpoint_photos:
            missing.append(f"checkpoint_photo:{r.checkpoint.code}")
    # Gauge mirror of the submit gate: validity is judged from the
    # frozen usage snapshot, never from the gauge's current state.
    usage_by_cp = {u.inspection_checkpoint_id: u for u in
                   db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
    for r in insp.checkpoint_results:
        if not gauge_required(r.snapshot):
            continue
        if r.result_value is None and r.numeric_value is None:
            continue  # UNSET handling above already blocks if required
        usage = usage_by_cp.get(r.id)
        if usage is None or (usage.snapshot or {}).get(
                "calibration_status_at_use") != "VALID":
            missing.append(f"gauge:{r.checkpoint.code}")
    missing.extend(_revalidation_missing(db, insp))
    # barcode.duplicate_policy=BLOCK: a duplicate label can never be
    # approved while the block policy is in force (fresh check, not
    # the stale validation_status frozen at PUT/submit time).
    if str(get_setting(db, "barcode.duplicate_policy", "REVIEW")
           or "REVIEW").strip().upper() == "BLOCK":
        chain_ids = _revision_chain_ids(db, insp.id)
        for b in insp.barcodes:
            if db.query(models.InspectionBarcode).filter(
                    models.InspectionBarcode.normalized_value
                    == b.normalized_value,
                    models.InspectionBarcode.inspection_id.notin_(
                        chain_ids)).first():
                missing.append(f"barcode_duplicate:{b.barcode_type}")
    return list(dict.fromkeys(missing))


def _production_placeholder_block(db: Session, insp: models.Inspection) -> list[str]:
    """Codes that make this inspection unapprovable in production: enabled
    or required placeholder (unapproved) checkpoints, from the pinned
    template version and/or the frozen result snapshots. Also blocks when
    there is no enabled QE-configured checkpoint at all (e.g. production
    placeholders still disabled) — approval on no criteria is not approval
    on approved criteria. Empty list = no placeholder block."""
    placeholder_codes: set[str] = set()
    configured_enabled = 0
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(id=insp.template_version_id).first())
    if tv:
        for cv in tv.checkpoint_versions:
            code = cv.checkpoint.code if cv.checkpoint else str(cv.checkpoint_id)
            if (cv.is_enabled or cv.is_required) \
                    and is_placeholder_label(cv.label):
                placeholder_codes.add(code)
            elif cv.is_enabled and checkpoint_is_configured(
                    {"label": cv.label, "config": cv.config or {}}):
                configured_enabled += 1
    for r in insp.checkpoint_results:
        snap = r.snapshot or {}
        if (snap.get("is_enabled") or snap.get("is_required")) \
                and is_placeholder_label(snap.get("label")):
            placeholder_codes.add(r.checkpoint.code)
        elif snap.get("is_enabled") and checkpoint_is_configured(snap):
            configured_enabled += 1
    if placeholder_codes:
        return sorted(placeholder_codes)
    if configured_enabled == 0:
        return ["NO_CONFIGURED_CHECKPOINTS"]
    return []



def _same_measurement(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return float(a) == float(b)

def _detail_collection_options():
    """Collections inspection_out(detail=True) reads, selectin-loaded:
    joinedloading 3 collections multiplies rows (checkpoints x
    barcodes x photos) for the ORM to de-duplicate."""
    return (selectinload(models.Inspection.checkpoint_results)
            .joinedload(models.InspectionCheckpoint.checkpoint),
            selectinload(models.Inspection.barcodes),
            selectinload(models.Inspection.photos))


def _load_inspection(db: Session, inspection_id: uuid.UUID) -> models.Inspection | None:
    return (db.query(models.Inspection)
            .options(joinedload(models.Inspection.machine),
                     joinedload(models.Inspection.area),
                     joinedload(models.Inspection.part_revision)
                     .joinedload(models.PartRevision.part),
                     joinedload(models.Inspection.inspector),
                     joinedload(models.Inspection.surface_grade),
                     *_detail_collection_options())
            .filter(models.Inspection.id == inspection_id).populate_existing().first())


def _list_load_options():
    """Eager loads for detail=False payloads (list / barcode-lookup /
    review queue). inspection_out(detail=False) only reads machine, area,
    part_revision.part, inspector and surface_grade (all many-to-one, so
    no row multiplication); the barcodes / checkpoint_results / photos
    collections were joinedloaded and discarded, multiplying rows
    (~60x per page — docs/PERFORMANCE.md Finding 2). Nested counts come
    from prefetch_inspection_counts (grouped queries), not collections."""
    return (joinedload(models.Inspection.machine),
            joinedload(models.Inspection.area),
            joinedload(models.Inspection.part_revision)
            .joinedload(models.PartRevision.part),
            joinedload(models.Inspection.inspector),
            joinedload(models.Inspection.surface_grade))


def _visible(user: models.User, insp: models.Inspection) -> bool:
    perms = user_permissions(user)
    if "inspections:review" in perms or "review_queue:read" in perms:
        return True
    return insp.inspector_id == user.id


def _get_visible(db, user, inspection_id) -> models.Inspection:
    insp = _load_inspection(db, inspection_id)
    if not insp or not _visible(user, insp):
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    return insp


def _get_editable_draft(db, user, inspection_id, expected_version=None) -> models.Inspection:
    insp = _get_visible(db, user, inspection_id)
    if insp.inspector_id != user.id:
        # BH-03: owner-only draft mutation; reviewers must not silently
        # edit another inspector's draft before submit.
        raise ApiError(403, "FORBIDDEN", "Only the owner can edit this inspection")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Inspection is {insp.status}; submitted records are immutable — use revision flow")
    if expected_version is not None and expected_version != insp.version:
        raise ApiError(409, "CONFLICT", "Version conflict; reload latest",
                       {"current": inspection_out(db, insp)})
    return insp


def _require_expected_version(expected_version) -> None:
    """SEC-FPA-003: expected_version is mandatory for a draft
    mutation/submit. It used to be optional, so a client that simply
    omitted it bypassed optimistic locking and could silently
    overwrite a newer draft. Mobile always sends the version it
    loaded (offlineSync/screens/store) and web never calls these
    routes, so requiring it breaks no current client. Called after
    state/ownership/field validation so those errors keep their
    precedence, but always before any mutation."""
    if expected_version is None:
        raise ApiError(
            422, "VALIDATION_ERROR",
            "expected_version is required; reload the inspection and "
            "send its current version",
            {"fields": {"expected_version": ["required"]}})


def _claim_draft_mutation(db, user, insp) -> None:
    """SEC-FPA-016: atomic optimistic-lock claim for a draft mutation.

    The expected_version comparison in _get_editable_draft is
    check-then-act: two concurrent writers both passed it and the
    later commit silently overwrote the earlier one. A conditional
    UPDATE on (status=DRAFT, version=loaded) makes exactly one writer
    win; the loser blocks on the row/SQLite writer lock until the
    winner commits, then matches 0 rows and gets a clean 409 with the
    current state. Call AFTER all validation that can 422, BEFORE
    mutating any row; the claim bumps the version (replacing the old
    ``insp.version += 1`` at the end of each handler)."""
    loaded_version = insp.version
    claimed = db.execute(
        update(models.Inspection)
        .where(models.Inspection.id == insp.id,
               models.Inspection.status == "DRAFT",
               models.Inspection.version == loaded_version)
        .values(version=loaded_version + 1, updated_at=utcnow()))
    if claimed.rowcount != 1:
        db.rollback()
        fresh = _load_inspection(db, insp.id)
        if not fresh or not _visible(user, fresh):
            raise ApiError(404, "NOT_FOUND", "Inspection not found")
        if fresh.status != "DRAFT":
            raise ApiError(
                409, "INVALID_STATE_TRANSITION",
                f"Inspection is {fresh.status}; submitted records are "
                "immutable — use revision flow")
        raise ApiError(409, "CONFLICT", "Version conflict; reload latest",
                       {"current": inspection_out(db, fresh)})
    insp.version = loaded_version + 1


def _claim_evidence_change(db, user, insp) -> None:
    """SEC-FPA-002: atomic claim for a photo create/upload/finalize/
    delete on a DRAFT.

    Photo mutations used to check ``status == DRAFT`` in Python and
    commit later, so a delete could land after submit had computed
    its completeness gate (READY photos present) but before/without
    invalidating that gate — submitting a record whose mandatory
    evidence was just deleted. This conditional UPDATE touches the
    inspection row only while it is still DRAFT and stamps a fresh
    updated_at: it serialises against the submit claim (which is
    conditional on version AND the updated_at submit loaded), so
    either the evidence change wins and submit's claim fails with a
    409 (gate re-evaluated on retry), or submit wins and this matches
    0 rows -> 409. Version is deliberately NOT bumped: photo ops are
    not draft-content edits and mobile submits with the version from
    its last content mutation (offlineSync photo step runs after the
    versioned steps). Call before mutating the photo row; the row/
    writer lock is then held until commit."""
    claimed = db.execute(
        update(models.Inspection)
        .where(models.Inspection.id == insp.id,
               models.Inspection.status == "DRAFT")
        .values(updated_at=utcnow()))
    if claimed.rowcount != 1:
        db.rollback()
        fresh = (db.query(models.Inspection)
                 .filter(models.Inspection.id == insp.id)
                 .populate_existing().first())
        if not fresh or not _visible(user, fresh):
            raise ApiError(404, "NOT_FOUND", "Inspection not found")
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Inspection is {fresh.status}; photos of "
                       "submitted inspections cannot be changed")


def _revision_chain_ids(db: Session, inspection_id) -> set:
    """All inspection ids in this record's correction chain (original
    + every superseding revision, transitively). A revision draft
    copies the original's barcodes verbatim, so duplicate detection
    must not flag the chain's own labels: with a REVIEW/REJECT
    duplicate policy every corrected record would be forced back to
    review/rejection by its own original. Labels on inspections
    outside the chain still warn as before."""
    chain = {inspection_id}
    frontier = {inspection_id}
    while frontier:
        rows = (db.query(models.InspectionRevision.inspection_id,
                         models.InspectionRevision.superseding_inspection_id)
                .filter(or_(
                    models.InspectionRevision.inspection_id.in_(frontier),
                    models.InspectionRevision.superseding_inspection_id
                    .in_(frontier))).all())
        frontier = {x for row in rows for x in row
                    if x is not None and x not in chain}
        chain |= frontier
    return chain


def _snapshot(cv: models.CheckpointVersion) -> dict:
    return {"label": cv.label, "instruction": cv.instruction,
            "acceptance_criteria": cv.acceptance_criteria,
            "result_type": cv.result_type, "is_required": cv.is_required,
            "is_enabled": cv.is_enabled, "sort_order": cv.sort_order,
            "numeric_min": float(cv.numeric_min) if cv.numeric_min is not None else None,
            "numeric_max": float(cv.numeric_max) if cv.numeric_max is not None else None,
            "unit": cv.unit, "select_options": cv.select_options,
            "ng_values": cv.ng_values, "photo_required": cv.photo_required,
            "config": cv.config or {}}


def _replay_response(row, headers=None):
    # Compact separators + ensure_ascii=False match the live FastAPI
    # JSON rendering, so a replay is byte-identical to the original
    # response (default separators made it differ in whitespace only).
    return Response(content=json.dumps(row.response_body, ensure_ascii=False,
                                       separators=(",", ":")),
                    status_code=row.response_status,
                    media_type="application/json", headers=headers)


# idempotency_keys.key is String(128): a longer key is a client 422,
# never a PostgreSQL truncation 500 at insert (SEC-FPA-019).
MAX_IDEMPOTENCY_KEY_LENGTH = 128


def _validated_idempotency_key(key):
    if key is None or not key.strip():
        return None
    if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH or any(
            ord(ch) < 32 or ord(ch) == 127 for ch in key):
        raise ApiError(
            422, "VALIDATION_ERROR",
            f"Idempotency-Key must be at most "
            f"{MAX_IDEMPOTENCY_KEY_LENGTH} characters",
            {"fields": {"Idempotency-Key": [
                f"max {MAX_IDEMPOTENCY_KEY_LENGTH} characters"]}})
    return key


def _idempotency_replay(db, user, key, endpoint, body_dict):
    key = _validated_idempotency_key(key)
    if not key:
        return None
    request_hash = hashlib.sha256(json.dumps(body_dict, sort_keys=True, default=str).encode()).hexdigest()
    row = db.query(models.IdempotencyKey).filter_by(user_id=user.id, key=key).first()
    if row is not None:
        expires_at = as_utc(row.expires_at)
        if expires_at is not None and expires_at <= utcnow():
            # Honour the 7-day expiry: an expired key is free again.
            # Without this, reuse after expiry 422s (or replays a stale
            # response) for the life of the database and the table
            # grows unbounded. Committed now — callers invoke this
            # before any other writes in the request.
            db.delete(row)
            db.commit()
            row = None
    if row and row.endpoint != endpoint:
        # BH-02: key reuse on a different endpoint/resource must never
        # replay another operation's response.
        raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                       "Idempotency-Key already used for a different operation")
    if row:
        if row.request_hash != request_hash:
            raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                           "Idempotency-Key already used with a different payload")
        if row.resource_id is not None and not db.query(
                models.Inspection.id).filter_by(id=row.resource_id).first():
            # SEC-FPA-035 ghost replay: the resource the stored
            # response points at is gone (draft deleted after create).
            # Replaying the stored 201 would tell the offline client a
            # record exists that does not; purge the key and let the
            # request execute fresh instead.
            db.delete(row)
            db.commit()
            return ("new", request_hash)
        return row
    return ("new", request_hash)


def _idempotency_store(db, user, key, endpoint, request_hash, status, body, resource_id=None):
    if not key:
        return
    from datetime import timedelta
    db.add(models.IdempotencyKey(
        key=key, user_id=user.id, endpoint=endpoint, request_hash=request_hash,
        response_status=status, response_body=body, resource_id=resource_id,
        expires_at=utcnow() + timedelta(days=7)))


def _resolve_batch_pair(db, user, *, part_id, batch_lot, material_batch_id,
                        attempted_action, machine_id=None,
                        inspection_id=None):
    """Batch/lot + material-lot pair guard for FPA create/PATCH.

    Free-text batch_lot that resolves to a known MaterialBatch (internal
    lot code or supplier batch no) links that lot and runs the IQC
    raw-material gate — typing a rejected lot code cannot bypass IQC,
    and null-clearing material_batch_id while keeping its lot code
    re-links (and re-validates) it instead of clearing the guard.
    Clearing batch_lot while a material lot stays linked restores the
    lot's internal code; clearing both together unlinks. A batch text
    resolving to a *different* lot than the linked one is a mismatch.
    Returns (batch_lot, material_batch_id) to store."""
    from .release_gate import resolve_material_batch
    from .sqm_service import raw_material_reasons
    batch_text = (batch_lot or "").strip() or None
    resolved = None
    candidates = []
    if batch_text:
        resolved, candidates = resolve_material_batch(
            db, batch_text, part_id=part_id)
    raw_reasons = []
    effective_material_id = material_batch_id
    if resolved is not None:
        if material_batch_id and resolved.id != material_batch_id:
            raw_reasons.append({
                "code": "MATERIAL_BATCH_MISMATCH",
                "message": f"Batch/lot {batch_text} is material lot "
                           f"{resolved.internal_lot_code}, not the "
                           "linked material lot",
                "material_batch_id": str(resolved.id),
                "internal_lot_code": resolved.internal_lot_code})
        else:
            effective_material_id = resolved.id
    elif candidates and not (
            material_batch_id
            and any(c.id == material_batch_id for c in candidates)):
        raw_reasons.append({
            "code": "RAW_MATERIAL_NOT_APPROVED",
            "message": f"Batch/lot {batch_text} matches multiple "
                       "material lots and cannot be verified",
            "batch_lot": batch_text})
    material_batch = None
    if effective_material_id and not raw_reasons:
        material_batch, found = raw_material_reasons(
            db, effective_material_id, part_id=part_id)
        raw_reasons.extend(found)
    if raw_reasons:
        audit(db, user, "RAW_MATERIAL_BLOCKED", "material_batch",
              effective_material_id,
              after={"attempted_action": attempted_action,
                     "machine_id": str(machine_id) if machine_id else None,
                     "inspection_id": (str(inspection_id)
                                       if inspection_id else None),
                     "part_id": str(part_id) if part_id else None,
                     "batch_lot": batch_text,
                     "blocking_reasons": raw_reasons})
        db.commit()
        raise ApiError(409, raw_reasons[0]["code"],
                       raw_reasons[0]["message"],
                       {"blocking_reasons": raw_reasons})
    if material_batch is not None and (
            resolved is not None or batch_text is None):
        # Canonical lot identity: supplier-code text and a cleared
        # batch both become the linked lot's internal code.
        batch_text = material_batch.internal_lot_code
    return batch_text, effective_material_id


@router.post("/inspections", response_model=schemas.InspectionOut, status_code=201)
def create_inspection(body: schemas.InspectionCreate, response: Response,
                      idempotency_key: str | None = Header(default=None),
                      user: models.User = Depends(require_permission("inspections:create")),
                      db: Session = Depends(get_db)):
    idempotency_key = _validated_idempotency_key(idempotency_key)
    replay = _idempotency_replay(db, user, idempotency_key, "POST /inspections",
                                 body.model_dump(mode="json"))
    if isinstance(replay, models.IdempotencyKey):
        # SEC-FPA-035 stale replay: return the record's CURRENT state,
        # not the stored create-time snapshot. A retry after the draft
        # was edited/submitted must not hand the offline client a stale
        # version/status to sync against. (Ghost resources are purged
        # in _idempotency_replay and never reach here.)
        current = _load_inspection(db, replay.resource_id) \
            if replay.resource_id else None
        if current is not None and current.inspector_id == user.id:
            response.headers["Location"] = \
                f"/api/v1/inspections/{current.id}"
            return inspection_out(db, current)
        return _replay_response(
            replay, headers={"Location": f"/api/v1/inspections/{replay.resource_id}"})
    machine = (db.query(models.Machine).options(joinedload(models.Machine.area))
               .filter(models.Machine.id == body.machine_id,
                       models.Machine.deleted_at.is_(None)).first())
    if not machine or not machine.is_active:
        raise ApiError(422, "VALIDATION_ERROR", "Machine not found or inactive",
                       {"fields": {"machine_id": ["not found or inactive"]}})
    part_rev = (db.query(models.PartRevision).options(joinedload(models.PartRevision.part))
                .filter(models.PartRevision.id == body.part_revision_id).first())
    if not part_rev or not part_rev.part.is_active or part_rev.part.deleted_at:
        raise ApiError(422, "VALIDATION_ERROR", "Part revision not found or inactive",
                       {"fields": {"part_revision_id": ["not found or inactive"]}})
    tv = resolve_template_version(db, machine, part_id=part_rev.part_id)
    if not tv:
        raise ApiError(422, "VALIDATION_ERROR", "No published inspection template applies",
                       {"fields": {"machine_id": ["no applicable template"]}})
    insp_id = body.id or uuid.uuid4()

    def _existing_or_none():
        existing = _load_inspection(db, insp_id)
        if not existing:
            return None
        if existing.inspector_id != user.id:
            raise ApiError(409, "CONFLICT", "Inspection id already exists")
        if (existing.machine_id != machine.id
                or existing.part_revision_id != part_rev.id):
            # BH-19: same client UUID, different payload != retry.
            raise ApiError(409, "CONFLICT",
                           "Inspection id already exists with different machine/part")
        # Same UUID with a different batch/lot, material lot, device
        # or client timestamp is likewise not a retry: silently
        # returning the first record dropped the changed batch/lot
        # traceability. Omitted (None) fields stay a plain retry.
        # (Batch compare skipped when a material lot is linked: the
        # stored batch is canonicalised to the lot's internal code,
        # so an exact retry naming the supplier code would differ.)
        if body.batch_lot is not None and not existing.material_batch_id \
                and not body.material_batch_id and \
                (existing.batch_lot or None) != (body.batch_lot.strip() or None):
            raise ApiError(409, "CONFLICT",
                           "Inspection id already exists with different batch_lot")
        if body.material_batch_id is not None and \
                existing.material_batch_id != body.material_batch_id:
            raise ApiError(409, "CONFLICT",
                           "Inspection id already exists with different material_batch_id")
        if body.device_id is not None and \
                existing.device_id != body.device_id:
            raise ApiError(409, "CONFLICT",
                           "Inspection id already exists with different device_id")
        if body.client_created_at is not None and \
                as_utc(existing.client_created_at) != as_utc(body.client_created_at):
            raise ApiError(409, "CONFLICT",
                           "Inspection id already exists with different client_created_at")
        return existing

    existing = _existing_or_none()
    if existing:  # offline retry with same client UUID
        out = inspection_out(db, existing)
        if isinstance(replay, tuple):
            # Bind the key to this record too, so a later reuse with a
            # different payload is refused instead of silently ignored.
            _idempotency_store(
                db, user, idempotency_key, "POST /inspections", replay[1],
                201, schemas.InspectionOut.model_validate(out)
                .model_dump(mode="json"), existing.id)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()  # a racing twin stored the key first
        response.headers["Location"] = f"/api/v1/inspections/{existing.id}"
        return out
    # Module 2 ILUO skill gate (operator = creator). BLOCK policy:
    # 409 SKILL_CERT_REQUIRED unless a QE/QM temp override covers
    # this operator+machine(+inspection). WARN (DEMO default):
    # allowed, skill_warning stamped below + deduped QE notice.
    # Idempotent replays returned above never re-gate a draft that
    # was already created.
    from .skill_service import (enforce_operator_skill,
                                notify_skill_warning)
    skill_evaluation = enforce_operator_skill(
        db, user, machine, inspection_id=insp_id)
    batch_lot, material_batch_id = _resolve_batch_pair(
        db, user, part_id=part_rev.part_id, batch_lot=body.batch_lot,
        material_batch_id=body.material_batch_id,
        attempted_action="CREATE_INSPECTION", machine_id=machine.id)
    insp = models.Inspection(
        id=insp_id, machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=part_rev.id, template_version_id=tv.id,
        inspector_id=user.id, status="DRAFT",
        batch_lot=batch_lot,
        material_batch_id=material_batch_id,
        skill_warning=skill_evaluation.get("skill_warning"),
        client_created_at=body.client_created_at, device_id=body.device_id)
    try:
        db.add(insp)
        db.flush()
        for cv in tv.checkpoint_versions:
            db.add(models.InspectionCheckpoint(
                inspection_id=insp.id, checkpoint_id=cv.checkpoint_id,
                checkpoint_version_id=cv.id, snapshot=_snapshot(cv),
                verdict="UNSET"))
        audit(db, user, "INSPECTION_CREATED", "inspection", insp.id,
              after={"machine": machine.code,
                     "part": part_rev.part.part_number,
                     "skill_verdict": skill_evaluation["verdict"],
                     "skill_level": skill_evaluation["level"]})
        notify_skill_warning(
            db, user, machine, skill_evaluation,
            dedupe_prefix=f"skill-warning:inspection:{insp.id}",
            entity_type="inspection", entity_id=insp.id)
        db.flush()
        out = inspection_out(db, _load_inspection(db, insp.id))
        if isinstance(replay, tuple):
            # Store the exact serialized wire body (Z timestamps,
            # GAP-C5) so an idempotency replay is byte-identical to
            # the live 201 when nothing has changed since.
            _idempotency_store(
                db, user, idempotency_key, "POST /inspections", replay[1],
                201, schemas.InspectionOut.model_validate(out)
                .model_dump(mode="json"), insp.id)
        db.commit()
    except IntegrityError:
        # SEC-FPA-019: concurrent identical creates raced past the
        # replay/existing checks. The loser used to surface a 409 (or
        # 500) even though it asked for exactly what the winner made;
        # roll back and answer as the idempotent retry it is.
        db.rollback()
        replay = _idempotency_replay(
            db, user, idempotency_key, "POST /inspections",
            body.model_dump(mode="json"))
        if isinstance(replay, models.IdempotencyKey):
            current = _load_inspection(db, replay.resource_id) \
                if replay.resource_id else None
            if current is not None and current.inspector_id == user.id:
                response.headers["Location"] = \
                    f"/api/v1/inspections/{current.id}"
                return inspection_out(db, current)
            return _replay_response(
                replay, headers={
                    "Location": f"/api/v1/inspections/{replay.resource_id}"})
        existing = _existing_or_none()
        if existing is not None:
            response.headers["Location"] = \
                f"/api/v1/inspections/{existing.id}"
            return inspection_out(db, existing)
        raise ApiError(409, "CONFLICT",
                       "Inspection creation conflicted; retry")
    response.headers["Location"] = f"/api/v1/inspections/{insp.id}"
    return out


@router.get("/inspections", response_model=schemas.CursorPageOut)
def list_inspections(cursor: str | None = None, limit: int = Query(25, ge=1, le=100),
                     page: int | None = Query(None, ge=1, le=100000),
                     page_size: int | None = Query(None, ge=1, le=100),
                     status: str | None = None, area_id: uuid.UUID | None = None,
                     machine_id: uuid.UUID | None = None,
                     part_revision_id: uuid.UUID | None = None,
                     inspector_id: uuid.UUID | None = None,
                     submitted_from: datetime | None = None,
                     submitted_to: datetime | None = None,
                     date_from: datetime | None = None,
                     date_to: datetime | None = None,
                     created_from: datetime | None = None,
                     created_to: datetime | None = None,
                     search: str | None = Query(None, max_length=120),
                     barcode: str | None = Query(None, max_length=128),
                     user: models.User = Depends(require_permission("inspections:read")),
                     db: Session = Depends(get_db)):
    query = db.query(models.Inspection).options(*_list_load_options())
    if not ({"inspections:review", "review_queue:read"} & user_permissions(user)):
        query = query.filter(models.Inspection.inspector_id == user.id)
    if status:
        # Case-insensitive like /reviews/queue: "under_review" from a
        # client is the same filter, not a 422. Empty segments
        # (trailing comma) are ignored; all-empty stays invalid.
        statuses = list(dict.fromkeys(
            s.strip().upper() for s in status.split(",") if s.strip()))
        invalid = [s for s in statuses if s not in models.INSPECTION_STATUSES] \
            or ([] if statuses else [status])
        if invalid:
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown status: {invalid}",
                           {"fields": {"status": ["unknown value"]}})
        query = query.filter(models.Inspection.status.in_(statuses))
    if area_id:
        query = query.filter(models.Inspection.area_id == area_id)
    if machine_id:
        query = query.filter(models.Inspection.machine_id == machine_id)
    if part_revision_id:
        query = query.filter(models.Inspection.part_revision_id == part_revision_id)
    if inspector_id:
        query = query.filter(models.Inspection.inspector_id == inspector_id)
    # date_from/date_to are the register UI's names for the submitted range.
    # Normalize offsets to UTC before comparing (web register sends IST
    # +05:30 day bounds; SQLite would strip the offset unconverted).
    effective_from = as_utc(submitted_from or date_from)
    effective_to = as_utc(submitted_to or date_to)
    if effective_from:
        query = query.filter(models.Inspection.submitted_at >= effective_from)
    if effective_to:
        query = query.filter(models.Inspection.submitted_at <= effective_to)
    # Created range: dashboard KPIs count by created_at in the selected
    # window, so their deep-link filters the register the same way and
    # the list reconciles with the KPI figure (drafts included).
    if created_from:
        query = query.filter(
            models.Inspection.created_at >= as_utc(created_from))
    if created_to:
        query = query.filter(
            models.Inspection.created_at <= as_utc(created_to))
    if search and search.strip():
        # Server-side register search across the human identifiers shown in
        # the table. Escaped so %/_ in user input match literally.
        # Slice F scale probe: resolve the small label tables (machines/
        # areas/parts/users) to id sets first, then filter inspections
        # by FK IN (...) OR number/batch. Equivalent to the previous
        # 5-table JOIN + OR ILIKE + DISTINCT (all FKs are non-null),
        # without joining every inspection row to five tables and
        # de-duplicating before the LIMIT can apply.
        needle = "%" + search.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        machine_ids = [r[0] for r in db.query(models.Machine.id).filter(or_(
            models.Machine.code.ilike(needle, escape="\\"),
            models.Machine.name.ilike(needle, escape="\\"))).all()]
        area_ids = [r[0] for r in db.query(models.ProductionArea.id).filter(
            models.ProductionArea.name.ilike(needle, escape="\\")).all()]
        revision_ids = [r[0] for r in db.query(models.PartRevision.id)
                        .join(models.Part,
                              models.PartRevision.part_id == models.Part.id)
                        .filter(or_(
                            models.Part.part_number.ilike(needle,
                                                          escape="\\"),
                            models.Part.name.ilike(needle,
                                                   escape="\\"))).all()]
        inspector_ids = [r[0] for r in db.query(models.User.id).filter(or_(
            models.User.full_name.ilike(needle, escape="\\"),
            models.User.username.ilike(needle, escape="\\"))).all()]
        conditions = [
            models.Inspection.inspection_number.ilike(needle, escape="\\"),
            models.Inspection.batch_lot.ilike(needle, escape="\\"),
        ]
        if machine_ids:
            conditions.append(
                models.Inspection.machine_id.in_(machine_ids))
        if area_ids:
            conditions.append(models.Inspection.area_id.in_(area_ids))
        if revision_ids:
            conditions.append(
                models.Inspection.part_revision_id.in_(revision_ids))
        if inspector_ids:
            conditions.append(
                models.Inspection.inspector_id.in_(inspector_ids))
        query = query.filter(or_(*conditions))
    if barcode:
        # JOIN + DISTINCT: the barcode index drives the lookup (an EXISTS
        # made SQLite scan inspections in created order probing per row),
        # and DISTINCT collapses the duplicate if the same value sits
        # under two barcode types on one inspection (the old collection
        # joinedloads silently de-duplicated join duplicates).
        query = (query.join(models.InspectionBarcode)
                 .filter(models.InspectionBarcode.normalized_value ==
                         normalize_barcode(barcode)).distinct())
    if page is not None:
        # page/page_size alias mode (docs/API-PAGINATION.md): offset
        # paging for register-style clients; cursor mode is unchanged
        # when page is omitted. page_size defaults to limit.
        size = page_size or limit
        # Ids-first offset paging (slice F scale probe): page 400 of
        # 10k inspections materialised the joinedload row shape for
        # every skipped row. Select only ids for the offset walk
        # (covering ix_insp_created_id for the unfiltered register),
        # count over the same id subquery (DISTINCT/barcode semantics
        # preserved), then load just this page's rows with eager
        # loads and restore the id order in Python.
        id_query = (query.enable_eagerloads(False)
                    .with_entities(models.Inspection.id)
                    .order_by(models.Inspection.created_at.desc(),
                              models.Inspection.id.desc()))
        total = (db.query(func.count())
                 .select_from(id_query.subquery()).scalar() or 0)
        page_ids = [r[0] for r in id_query
                    .offset((page - 1) * size).limit(size).all()]
        if page_ids:
            loaded = (db.query(models.Inspection)
                      .options(*_list_load_options())
                      .filter(models.Inspection.id.in_(page_ids)).all())
            by_id = {r.id: r for r in loaded}
            rows = [by_id[i] for i in page_ids if i in by_id]
        else:
            rows = []
        prefetch_inspection_counts(db, [r.id for r in rows])
        return {"data": [inspection_out(db, r, detail=False) for r in rows],
                "next_cursor": None, "has_more": page * size < total,
                "total": total, "page": page, "page_size": size}
    if page_size is not None:
        limit = page_size
    if cursor:
        cursor_created, cursor_id = decode_created_id_cursor(cursor)
        query = query.filter(or_(models.Inspection.created_at < cursor_created,
                                 (models.Inspection.created_at == cursor_created) &
                                 (models.Inspection.id < cursor_id)))
    rows = (query.order_by(models.Inspection.created_at.desc(), models.Inspection.id.desc())
            .limit(limit + 1).all())
    result = cursor_page(rows, limit,
                         lambda r: created_id_cursor(r.created_at, r.id))
    prefetch_inspection_counts(db, [r.id for r in result["data"]])
    result["data"] = [inspection_out(db, r, detail=False) for r in result["data"]]
    return result


@router.get("/inspections/{inspection_id}", response_model=schemas.InspectionOut)
def get_inspection(inspection_id: uuid.UUID,
                   user: models.User = Depends(require_permission("inspections:read")),
                   db: Session = Depends(get_db)):
    return inspection_out(db, _get_visible(db, user, inspection_id))


@router.patch("/inspections/{inspection_id}", response_model=schemas.InspectionOut)
def patch_inspection(inspection_id: uuid.UUID, body: schemas.InspectionPatch,
                     user: models.User = Depends(require_permission("inspections:update")),
                     db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    if body.surface_grade_id and not db.query(models.SurfaceGrade).filter_by(
            id=body.surface_grade_id, is_active=True).first():
        raise ApiError(422, "VALIDATION_ERROR", "Unknown surface grade",
                       {"fields": {"surface_grade_id": ["not found"]}})
    # Explicit null clears (FPA-QA-006); omitted fields are untouched.
    # _get_editable_draft above guarantees DRAFT-only mutation.
    _require_expected_version(body.expected_version)
    if not (body.model_fields_set - {"expected_version"}):
        # No-op PATCH: do not bump the version (offline clients sync
        # against it; a phantom bump 409s their next real mutation).
        return inspection_out(db, insp)
    # SQM-2 lot validation BEFORE the atomic claim (a blocked lot
    # must not bump the draft version). The batch/material pair is
    # resolved as a unit: null-clearing one side cannot bypass the
    # IQC gate while the other side still names the lot.
    batch_pair = None
    if {"batch_lot", "material_batch_id"} & body.model_fields_set:
        batch_pair = _resolve_batch_pair(
            db, user,
            part_id=insp.part_revision.part_id
            if insp.part_revision else None,
            batch_lot=(body.batch_lot
                       if "batch_lot" in body.model_fields_set
                       else insp.batch_lot),
            material_batch_id=(body.material_batch_id
                               if "material_batch_id"
                               in body.model_fields_set
                               else insp.material_batch_id),
            attempted_action="UPDATE_INSPECTION",
            inspection_id=insp.id)
    _claim_draft_mutation(db, user, insp)  # SEC-FPA-016 atomic claim
    if batch_pair is not None:
        insp.batch_lot, insp.material_batch_id = batch_pair
    for field in ("surface_grade_id", "grade_note"):
        if field in body.model_fields_set:
            setattr(insp, field, getattr(body, field))
    audit(db, user, "INSPECTION_UPDATED", "inspection", insp.id)
    db.commit()
    return inspection_out(db, _load_inspection(db, insp.id))


@router.put("/inspections/{inspection_id}/checkpoints", response_model=schemas.InspectionOut)
def put_checkpoints(inspection_id: uuid.UUID, body: schemas.CheckpointResultsRequest,
                    user: models.User = Depends(require_permission("inspections:update")),
                    db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    by_cp = {r.checkpoint_id: r for r in insp.checkpoint_results}
    if len({i.checkpoint_id for i in body.results}) != len(body.results):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate checkpoint in payload",
                       {"fields": {"results": ["duplicate checkpoint_id"]}})
    # --- Gauge Calibration Tracker gate (backend-enforced, no bypass) ---
    # Validate EVERY gauge/measurement before mutating any row, so a
    # blocked (expired/inactive/unapproved) gauge never leaves a
    # partially-accepted measurement behind.
    existing_usage = {u.inspection_checkpoint_id: u for u in
                      db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
    planned = []  # (item, row, gauge|None, clear_usage)
    for item in body.results:
        row = by_cp.get(item.checkpoint_id)
        if not row:
            raise ApiError(422, "VALIDATION_ERROR", "Checkpoint not part of this inspection",
                           {"fields": {"checkpoint_id": [str(item.checkpoint_id)]}})
        snapshot = row.snapshot or {}
        has_result = item.result_value is not None or item.numeric_value is not None
        gauge_fields_sent = bool({"gauge_id", "gauge_code"} & item.model_fields_set)
        gauge = None
        clear_usage = False
        if gauge_fields_sent and (item.gauge_id or (item.gauge_code or "").strip()):
            if item.gauge_id:
                gauge = db.query(Gauge).filter_by(id=item.gauge_id).first()
            else:
                code = item.gauge_code.strip()
                gauge = (db.query(Gauge)
                         .filter(func.lower(Gauge.code) == code.lower())
                         .first()
                         or db.query(Gauge)
                         .filter(func.lower(Gauge.serial_number) == code.lower())
                         .first())
            if not gauge:
                raise ApiError(422, "GAUGE_NOT_FOUND",
                               "Gauge not found; scan or select a registered gauge",
                               {"fields": {"gauge_id": ["not found"]}})
            unit = item.measurement_unit or snapshot.get("unit") or gauge.range_unit
            # Expired -> exact blocking message; inactive / unapproved
            # type / range / out-of-range measurement likewise blocked.
            # Sole exception: re-saving the SAME unchanged measurement
            # that was already accepted while this gauge was valid keeps
            # its frozen snapshot (clients re-send the whole checklist);
            # any changed value is a new measurement and re-validates.
            prev = existing_usage.get(row.id)
            unchanged = (
                prev is not None and prev.gauge_id == gauge.id
                and (prev.snapshot or {}).get("calibration_status_at_use") == "VALID"
                and _same_measurement(prev.measurement_value, item.numeric_value))
            if not unchanged:
                validate_gauge_for_checkpoint(
                    gauge, snapshot, measurement_value=item.numeric_value,
                    measurement_unit=unit)
        elif gauge_fields_sent:
            clear_usage = True  # explicit null gauge = clear selection
        if gauge_required(snapshot) and has_result and gauge is None:
            kept = existing_usage.get(row.id) if not clear_usage else None
            if kept is None:
                raise ApiError(
                    422, "GAUGE_REQUIRED",
                    "This checkpoint requires a calibrated gauge; select "
                    "or scan a gauge before entering the measurement.",
                    {"fields": {"gauge_id": ["required for this checkpoint"]},
                     "checkpoint_id": str(item.checkpoint_id)})
            # Kept gauge from an earlier validated save: re-validate it
            # against the (possibly changed) measurement value, so an
            # out-of-range edit or a gauge expired/deactivated since
            # selection cannot slip through by omitting the gauge field.
            kept_gauge = db.query(Gauge).filter_by(id=kept.gauge_id).first()
            if kept_gauge is None:
                raise ApiError(422, "GAUGE_REQUIRED",
                               "This checkpoint requires a calibrated gauge; "
                               "select or scan a gauge before entering the "
                               "measurement.",
                               {"fields": {"gauge_id": ["required"]}})
            unit = item.measurement_unit or kept.measurement_unit \
                or snapshot.get("unit") or kept_gauge.range_unit
            if not _same_measurement(kept.measurement_value,
                                     item.numeric_value):
                validate_gauge_for_checkpoint(
                    kept_gauge, snapshot,
                    measurement_value=item.numeric_value,
                    measurement_unit=unit)
            gauge = kept_gauge
        planned.append((item, row, gauge, clear_usage))
    _require_expected_version(body.expected_version)
    if not planned:
        return inspection_out(db, insp)  # no-op: no version bump
    _claim_draft_mutation(db, user, insp)  # SEC-FPA-016 atomic claim
    clear_usage_ids = []
    for item, row, gauge, clear_usage in planned:
        row.result_value = item.result_value
        row.numeric_value = item.numeric_value
        row.remark = item.remark
        if gauge is not None:
            unit = item.measurement_unit or (row.snapshot or {}).get("unit") \
                or gauge.range_unit
            prev = existing_usage.get(row.id)
            if prev is not None and prev.gauge_id == gauge.id and \
                    _same_measurement(prev.measurement_value,
                                      item.numeric_value) and \
                    (prev.snapshot or {}).get(
                        "calibration_status_at_use") == "VALID":
                pass  # unchanged accepted measurement: keep frozen snapshot
            else:
                record_usage(db, gauge=gauge, inspection_id=insp.id,
                             checkpoint_id=row.checkpoint_id,
                             inspection_checkpoint_id=row.id,
                             measurement_value=item.numeric_value,
                             measurement_unit=unit, used_by=user.id)
        elif clear_usage and row.id in existing_usage:
            clear_usage_ids.append(row.id)
    # One batched DELETE for every cleared gauge selection, not one
    # per checkpoint (mobile re-sends gauge_id:null for all 20 rows on
    # every save: 20 DELETEs, almost all matching nothing). Rows with
    # no existing usage need no DELETE at all; the claim above
    # serialises draft writers, so existing_usage cannot gain a row
    # for this draft between the load and here.
    if clear_usage_ids:
        db.query(GaugeUsage).filter(
            GaugeUsage.inspection_checkpoint_id.in_(clear_usage_ids)
        ).delete(synchronize_session=False)
    audit(db, user, "INSPECTION_CHECKPOINTS_UPDATED", "inspection", insp.id,
          after={"count": len(body.results)})
    db.commit()
    return inspection_out(db, _load_inspection(db, insp.id))


@router.put("/inspections/{inspection_id}/barcodes", response_model=schemas.InspectionOut)
def put_barcodes(inspection_id: uuid.UUID, body: schemas.BarcodesRequest,
                 user: models.User = Depends(require_permission("inspections:update")),
                 db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    patterns = get_setting(db, "barcode.patterns", {}) or {}
    existing = {b.barcode_type: b for b in insp.barcodes}
    # Validate EVERY item before mutating any row (QA-11): a rejected
    # payload must never leave a partially-committed barcode behind.
    # scan_source itself is normalized/validated in the schema
    # (CAMERA -> SCAN, anything else 422 before we get here).
    seen_values: dict[str, str] = {}
    if len({i.barcode_type for i in body.barcodes}) != len(body.barcodes):
        raise ApiError(422, "VALIDATION_ERROR", "Duplicate barcode type in payload",
                       {"fields": {"barcode_type": ["duplicate type"]}})
    for item in body.barcodes:
        if item.barcode_type not in BARCODE_TYPES:
            raise ApiError(422, "VALIDATION_ERROR", f"Unknown barcode type {item.barcode_type}",
                           {"fields": {"barcode_type": ["must be INTERNAL, EXTERNAL or BIN_CARD"]}})
        if item.value is None:
            continue  # explicit clear/delete of this type (FPA-QA-006)
        if item.scan_source == "MANUAL" and not (item.manual_reason or "").strip():
            raise ApiError(422, "VALIDATION_ERROR", "Manual barcode entry requires a reason",
                           {"fields": {"manual_reason": ["required for MANUAL entry"]}})
        normalized = normalize_barcode(item.value)
        if not normalized:
            raise ApiError(422, "VALIDATION_ERROR", "Barcode value is empty",
                           {"fields": {"value": ["empty"]}})
        # value/normalized_value are String(128) and PostgreSQL rejects
        # NUL/control chars: both are a client 422, never a stored row
        # (SQLite silently accepted them) or an insert 500.
        if len(item.value) > 128 or len(normalized) > 128:
            raise ApiError(422, "VALIDATION_ERROR", "Barcode value too long",
                           {"fields": {"value": ["max 128 characters"]}})
        if any(ord(ch) < 32 and not ch.isspace() or ord(ch) == 127
               for ch in item.value):
            raise ApiError(422, "VALIDATION_ERROR",
                           "Barcode value contains control characters",
                           {"fields": {"value": ["control characters"]}})
        if normalized in seen_values:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Same barcode value used for two barcode types",
                           {"fields": {"value": ["duplicate within inspection"]}})
        seen_values[normalized] = item.barcode_type
    # The same physical label must not sit on two types of THIS
    # inspection even when the types arrive in separate PUTs (the
    # payload-only check above missed INTERNAL=X, then EXTERNAL=X).
    # Types being cleared/replaced by this payload don't count.
    payload_types = {i.barcode_type for i in body.barcodes}
    for btype, row in existing.items():
        if btype not in payload_types and \
                row.normalized_value in seen_values:
            raise ApiError(422, "VALIDATION_ERROR",
                           "Same barcode value used for two barcode types",
                           {"fields": {"value": ["duplicate within inspection"]}})
    _require_expected_version(body.expected_version)
    if not body.barcodes:
        return inspection_out(db, insp)  # no-op: no version bump
    _claim_draft_mutation(db, user, insp)  # SEC-FPA-016 atomic claim
    # Duplicate detection for the whole payload in ONE query: the
    # revision-chain walk + one normalized_value probe per barcode
    # used to repeat inside the loop below. Same semantics: a value
    # is a duplicate iff some barcode row outside this record's
    # revision chain carries it (own-chain rows, including ones this
    # payload replaces/clears, never count; payload-internal repeats
    # were already rejected above).
    duplicate_values: set[str] = set()
    if seen_values:
        chain_ids = _revision_chain_ids(db, insp.id)
        duplicate_values = {
            value for (value,) in db.query(
                models.InspectionBarcode.normalized_value)
            .filter(models.InspectionBarcode.normalized_value.in_(
                        seen_values),
                    models.InspectionBarcode.inspection_id.notin_(
                        chain_ids)).distinct().all()}
    cleared_types = []
    for item in body.barcodes:
        if item.value is None:
            row = existing.get(item.barcode_type)
            if row is not None:
                db.delete(row)
                cleared_types.append(item.barcode_type)
            continue
        normalized = normalize_barcode(item.value)
        valid_format = validate_barcode_format(normalized, patterns.get(item.barcode_type))
        duplicate = normalized in duplicate_values
        validation = ("INVALID_FORMAT" if not valid_format
                      else "DUPLICATE_WARNING" if duplicate else "VALID")
        row = existing.get(item.barcode_type)
        if row is None:
            row = models.InspectionBarcode(inspection_id=insp.id,
                                           barcode_type=item.barcode_type,
                                           value=item.value, normalized_value=normalized)
            db.add(row)
        elif row.normalized_value != normalized:
            audit(db, user, "BARCODE_CORRECTED", "inspection", insp.id,
                  before={"type": item.barcode_type, "value": row.value},
                  after={"type": item.barcode_type, "value": item.value,
                         "reason": item.manual_reason})
            row.value = item.value
            row.normalized_value = normalized
        row.scan_source = item.scan_source
        row.manual_reason = item.manual_reason
        row.scanned_by = user.id
        row.scanned_at = item.scanned_at or utcnow()
        row.validation_status = validation
        row.validated_at = utcnow()
    audit(db, user, "INSPECTION_BARCODES_UPDATED", "inspection", insp.id,
          after={"types": [b.barcode_type for b in body.barcodes
                           if b.value is not None],
                 "cleared_types": cleared_types})
    db.commit()
    return inspection_out(db, _load_inspection(db, insp.id))


@router.post("/inspections/{inspection_id}/submit", response_model=schemas.SubmitResponse)
def submit_inspection(inspection_id: uuid.UUID, body: schemas.SubmitRequest,
                      idempotency_key: str | None = Header(default=None),
                      user: models.User = Depends(require_permission("inspections:submit")),
                      db: Session = Depends(get_db)):
    replay = _idempotency_replay(db, user, idempotency_key,
                                 f"POST /inspections/{inspection_id}/submit",
                                 body.model_dump(mode="json"))
    if isinstance(replay, models.IdempotencyKey):
        return _replay_response(replay)
    insp = _get_editable_draft(db, user, inspection_id, body.expected_version)
    tv = db.query(models.InspectionTemplateVersion).filter_by(id=insp.template_version_id).first()
    rule_set = tv.rule_set if tv else dict(models.DEFAULT_RULE_SET)

    cp_inputs = [{"code": r.checkpoint.code, "snapshot": r.snapshot or {},
                  "result_value": r.result_value,
                  "numeric_value": float(r.numeric_value) if r.numeric_value is not None else None}
                 for r in insp.checkpoint_results]
    # Revalidate barcodes at submit: validation_status frozen at PUT
    # time goes stale when a duplicate appears/disappears on another
    # inspection or Quality tightens barcode.patterns afterwards.
    # The submit decision must use today's format + duplicate state.
    patterns = get_setting(db, "barcode.patterns", {}) or {}
    chain_ids = _revision_chain_ids(db, insp.id)
    for b in insp.barcodes:
        if not validate_barcode_format(b.normalized_value,
                                       patterns.get(b.barcode_type)):
            b.validation_status = "INVALID_FORMAT"
        elif db.query(models.InspectionBarcode).filter(
                models.InspectionBarcode.normalized_value == b.normalized_value,
                models.InspectionBarcode.inspection_id.notin_(
                    chain_ids)).first():
            b.validation_status = "DUPLICATE_WARNING"
        else:
            b.validation_status = "VALID"
        b.validated_at = utcnow()
    barcode_inputs = [{"barcode_type": b.barcode_type, "normalized_value": b.normalized_value,
                       "validation_status": b.validation_status} for b in insp.barcodes]
    grade_code = insp.surface_grade.code if insp.surface_grade else None

    # A required checkpoint is mandatory even if a legacy snapshot has
    # it disabled (same rule as its verdict/remark gates), and only a
    # READY CHECKPOINT photo is checkpoint evidence: a BARCODE_* /
    # SURFACE / GENERAL photo linked to the checkpoint must not
    # double-count as both barcode and checkpoint evidence.
    required_photo_cp = {r.checkpoint_id for r in insp.checkpoint_results
                         if ((r.snapshot or {}).get("is_enabled")
                             or (r.snapshot or {}).get("is_required"))
                         and (r.snapshot or {}).get("photo_required")}
    ready_photo_cp = {p.checkpoint_id for p in insp.photos
                      if p.upload_status == "READY"
                      and p.photo_type == "CHECKPOINT"}
    photos_ready = required_photo_cp.issubset(ready_photo_cp)
    # allow-submit-with-pending converts a BLOCK into a REVIEW floor:
    # the record may submit, but never auto-approves photo-less.
    effective_rule_set = rule_set
    if not photos_ready and get_setting(
            db, "photos.allow_submit_with_pending", False) \
            and rule_set.get("required_photo_policy", "BLOCK") == "BLOCK":
        effective_rule_set = {**rule_set,
                              "required_photo_policy": "REVIEW"}

    result = calculate_status(
        cp_inputs, barcode_inputs, grade_code, effective_rule_set,
        required_photos_ready=photos_ready,
        # DEMO/UNAPPROVED synthetic checkpoints may drive the demo flow
        # outside production; [QE TO CONFIGURE] placeholders never
        # auto-approve anywhere, and nothing unapproved auto-approves
        # in production.
        allow_unapproved_demo=not is_production_env())
    # PRD FR-061 / AC-06 / BR-04 (QA-02): an NG checkpoint without remarks
    # blocks submit, and (DEF-002) without a READY CHECKPOINT photo too,
    # regardless of photo_required. Draft checkpoint saves stay
    # permissive (offline drafts may be half-filled); the submit gate
    # is where both are enforced.
    missing = list(result["missing"])
    missing.extend(_revalidation_missing(db, insp))
    # barcode.duplicate_policy setting (global): BLOCK blocks submit,
    # REVIEW floors the outcome at UNDER_REVIEW. The template
    # rule_set duplicate policy applies in calculate_status; the
    # stricter of the two wins.
    duplicate_types = [b.barcode_type for b in insp.barcodes
                       if b.validation_status == "DUPLICATE_WARNING"]
    dup_setting = str(get_setting(db, "barcode.duplicate_policy", "REVIEW")
                      or "REVIEW").strip().upper()
    if duplicate_types and dup_setting == "BLOCK":
        missing.extend(f"barcode_duplicate:{t}" for t in duplicate_types)
    elif duplicate_types and dup_setting == "REVIEW" \
            and result["status"] == "APPROVED":
        result = {**result, "status": "UNDER_REVIEW",
                  "reasons": [r for r in result["reasons"]
                              if r["code"] != "ALL_RULES_PASSED"] + [{
                      "code": "BARCODE_DUPLICATE_WARNING",
                      "message": "Duplicate barcode routed to Quality "
                                 "Engineer (barcode.duplicate_policy)"}]}
    # Every required checkpoint of the template version must have a result
    # row (a missing row is as blocking as an UNSET verdict).
    if tv:
        present_cp = {r.checkpoint_id for r in insp.checkpoint_results}
        for cv in tv.checkpoint_versions:
            if cv.is_required and cv.checkpoint_id not in present_cp:
                code = cv.checkpoint.code if cv.checkpoint else str(cv.checkpoint_id)
                if f"checkpoint:{code}" not in missing:
                    missing.append(f"checkpoint:{code}")
    # INTERNAL / EXTERNAL / BIN_CARD barcode photos are mandatory evidence.
    ready_photo_types = {p.photo_type for p in insp.photos
                         if p.upload_status == "READY"}
    for btype, ptype in BARCODE_PHOTO_TYPES.items():
        if ptype not in ready_photo_types:
            missing.append(f"barcode_photo:{btype}")
    for r in insp.checkpoint_results:
        snapshot = r.snapshot or {}
        if not (snapshot.get("is_enabled") or snapshot.get("is_required")):
            continue
        verdict = evaluate_checkpoint(
            snapshot, r.result_value,
            float(r.numeric_value) if r.numeric_value is not None else None)
        if verdict == "NG" and not (r.remark or "").strip():
            missing.append(f"remark:{r.checkpoint.code}")
        # DEF-002: NG remark + photo are both mandatory. An NG
        # checkpoint needs its own READY CHECKPOINT photo regardless
        # of the snapshot's photo_required flag — and regardless of
        # required_photo_policy / allow-submit-with-pending, which
        # only govern configured required photos (photos_ready above),
        # exactly as the NG remark gate has no policy bypass. A
        # BARCODE_* / SURFACE / GENERAL photo linked to the checkpoint
        # is not checkpoint evidence (ready_photo_cp is CHECKPOINT-only).
        if (verdict == "NG" or r.verdict == "NG") \
                and r.checkpoint_id not in ready_photo_cp:
            missing.append(f"checkpoint_photo:{r.checkpoint.code}")
    for b in insp.barcodes:
        if b.scan_source == "MANUAL" and not (b.manual_reason or "").strip():
            missing.append(f"manual_reason:{b.barcode_type}")
    # Gauge gate at submit (defense in depth behind the checkpoint-save
    # gate): a gauge-required checkpoint with a result must carry a
    # usage snapshot that was VALID when the measurement was accepted.
    # Validity is judged from the frozen snapshot, so a gauge expiring
    # after a valid measurement does not retroactively block submit,
    # and a renewal never rewrites the historical snapshot.
    usage_by_cp = {u.inspection_checkpoint_id: u for u in
                   db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
    for r in insp.checkpoint_results:
        if not gauge_required(r.snapshot):
            continue
        if r.result_value is None and r.numeric_value is None:
            continue  # UNSET handling above already blocks if required
        usage = usage_by_cp.get(r.id)
        if usage is None or (usage.snapshot or {}).get(
                "calibration_status_at_use") != "VALID":
            missing.append(f"gauge:{r.checkpoint.code}")
    if missing:
        raise ApiError(422, "INCOMPLETE_INSPECTION",
                       "Inspection is incomplete; complete missing items before submit",
                       {"missing": missing})
    _require_expected_version(body.expected_version)

    # Atomic DRAFT claim (area-2 lifecycle race): the editable-draft
    # check above is check-then-act, so parallel submits of the SAME
    # inspection all passed it, serialised on the writer lock, and each
    # committed its own submission (new inspection_number, duplicate
    # INSPECTION_SUBMITTED audit). A conditional UPDATE on
    # (status=DRAFT, version=loaded) makes exactly one submit win: the
    # loser blocks on the row/SQLite writer lock until the winner
    # commits, then matches 0 rows. Same-key losers replay the winner's
    # stored response; other losers get a clean 409 (404 if a racing
    # draft-delete won). The claim also bumps the version, replacing
    # the later ``insp.version += 1``.
    # SEC-FPA-002: the claim is ALSO conditional on the updated_at
    # loaded before the completeness gate ran. Photo create/upload/
    # finalize/delete stamp a fresh updated_at under their own atomic
    # DRAFT claim (without bumping version), so evidence changed
    # after the gate was computed invalidates this claim instead of
    # submitting against a stale gate.
    claim_version = insp.version
    claim_updated_at = insp.updated_at
    claimed = db.execute(
        update(models.Inspection)
        .where(models.Inspection.id == insp.id,
               models.Inspection.status == "DRAFT",
               models.Inspection.version == claim_version,
               models.Inspection.updated_at == claim_updated_at)
        .values(version=claim_version + 1, updated_at=utcnow()))
    if claimed.rowcount != 1:
        db.rollback()
        replay = _idempotency_replay(
            db, user, idempotency_key,
            f"POST /inspections/{inspection_id}/submit",
            body.model_dump(mode="json"))
        if isinstance(replay, models.IdempotencyKey):
            return _replay_response(replay)
        fresh = (db.query(models.Inspection)
                 .filter(models.Inspection.id == inspection_id)
                 .populate_existing().first())
        if not fresh or not _visible(user, fresh):
            raise ApiError(404, "NOT_FOUND", "Inspection not found")
        if fresh.status == "DRAFT":
            # Evidence/draft changed after the gate ran (SEC-FPA-002):
            # retry re-evaluates completeness against current state.
            raise ApiError(409, "CONFLICT",
                           "Inspection changed concurrently; reload "
                           "and retry submit",
                           {"current_version": fresh.version})
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Inspection is {fresh.status}; submitted records "
                       "are immutable — use revision flow")
    insp.version = claim_version + 1

    # Persist verdicts + snapshot already stored; assign number; advance state
    for r in insp.checkpoint_results:
        r.verdict = result["verdicts"].get(r.checkpoint.code, "UNSET")
    if not insp.inspection_number:
        # Number allocation must be serialised: count+1 read by two
        # concurrent submits yields the same number and the loser dies
        # on the unique constraint (measured: 9/10 parallel submits
        # 500). PostgreSQL: transaction-scoped advisory lock held until
        # commit. SQLite: flush first so this transaction holds the
        # single-writer lock before counting (queued writers wait via
        # PRAGMA busy_timeout in app/database.py). Derive from the max
        # existing suffix, not count, so gaps cannot re-issue a number.
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock("
                            "hashtext('fpa-inspection-number'))"))
        else:
            insp.updated_at = utcnow()  # ensure flush really writes/locks
            db.flush()
        year = utcnow().year
        latest = (db.query(models.Inspection.inspection_number)
                  .filter(models.Inspection.inspection_number
                          .like(f"FPA-{year}-%"))
                  .order_by(models.Inspection.inspection_number.desc())
                  .limit(1).scalar())
        seq = 0
        if latest:
            try:
                seq = int(str(latest).rsplit("-", 1)[-1])
            except ValueError:
                seq = 0
        insp.inspection_number = f"FPA-{year}-{seq + 1:06d}"
    insp.status = result["status"]  # backend-calculated; client status never trusted
    insp.status_reasons = result["reasons"]
    insp.rule_set_version = tv.rule_set_version if tv else None
    insp.status_inputs_hash = inputs_hash(cp_inputs, barcode_inputs, grade_code,
                                          insp.rule_set_version)
    insp.submitted_at = utcnow()
    if insp.status == "APPROVED":
        # Phase 1: transition INTO APPROVED stamps FPA validity.
        from .release_gate import stamp_valid_until
        stamp_valid_until(db, insp, approved_at=insp.submitted_at)
    # Version already bumped by the atomic DRAFT claim above.
    audit(db, user, "INSPECTION_SUBMITTED", "inspection", insp.id,
          after={"status": insp.status, "inspection_number": insp.inspection_number,
                 "reasons": [r["code"] for r in result["reasons"]]})
    if insp.status == "REJECTED":
        # PDF 11.1: NG/Reject -> batch auto-hold (idempotent; same
        # transaction, so a rejected submit never lands hold-less).
        # Patrol inspections submit through this same path.
        from .containment_service import (
            auto_hold_for_rejected_inspection)
        auto_hold_for_rejected_inspection(db, user, insp, "submit")
    # A submitted correction revision completes its InspectionRevision
    # row; otherwise it stays IN_PROGRESS forever and the original can
    # never receive another correction (409 for life).
    for rev in (db.query(models.InspectionRevision)
                .filter_by(superseding_inspection_id=insp.id,
                           status="IN_PROGRESS").all()):
        rev.status = "COMPLETED"
        rev.completed_at = insp.submitted_at

    if insp.status in ("REJECTED", "UNDER_REVIEW"):
        # PRD FR-120 / J-02: review-required/rejected notifies QE *and*
        # QM (QM owns final review/close, so QM must hear about the
        # rejection at submit, not only on a later escalation). The
        # per-user dedupe key means a user holding both roles still
        # gets exactly one notification; the submitter is excluded.
        for role_code in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
            notify_role(db, role_code,
                        "INSPECTION_REJECTED" if insp.status == "REJECTED" else "REVIEW_REQUESTED",
                        f"{insp.inspection_number} {insp.status.replace('_', ' ').lower()}",
                        f"Machine {insp.machine.code if insp.machine else ''} inspection "
                        f"{insp.inspection_number} needs Quality review.",
                        entity_type="inspection", entity_id=insp.id,
                        dedupe_prefix=f"submit:{insp.id}:{insp.version}",
                        exclude_user_id=user.id)
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "INSPECTION_SUBMITTED", "inspection", insp.id)
    notify(db, user.id, "INSPECTION_SUBMITTED", f"{insp.inspection_number} submitted",
           f"Status calculated by system: {insp.status}",
           entity_type="inspection", entity_id=insp.id,
           dedupe_key=f"submitted:{insp.id}:{insp.version}")

    out = {"id": str(insp.id), "inspection_number": insp.inspection_number,
           "status": insp.status, "status_reasons": insp.status_reasons,
           # Z-suffixed UTC so live and idempotency-replayed responses are
           # byte-identical (QA-12 observation, GAP-C5).
           "submitted_at": utc_iso(insp.submitted_at), "version": insp.version}
    if isinstance(replay, tuple):
        _idempotency_store(db, user, idempotency_key,
                           f"POST /inspections/{inspection_id}/submit",
                           replay[1], 200, out, insp.id)
    # Commit the submission BEFORE repeat-defect detection: detection
    # failure must never fail the submission, and running it inside the
    # submit transaction held the inspection-number allocation lock
    # (advisory/SQLite writer) for the whole detection scan, serialising
    # concurrent inspectors behind it (measured p50 5.3s for 10 parallel
    # submits). It also swallowed the submission flush's IntegrityError
    # in a bare except, leaving PendingRollbackError at commit -> 500
    # instead of a clean 409.
    try:
        db.commit()
    except IntegrityError:
        # SEC-FPA-019: the same Idempotency-Key raced on a DIFFERENT
        # inspection/operation and won the unique constraint. Roll
        # this submission back and surface the reuse/replay verdict
        # instead of a 500; the draft stays submittable under a
        # fresh key.
        db.rollback()
        replay = _idempotency_replay(
            db, user, idempotency_key,
            f"POST /inspections/{inspection_id}/submit",
            body.model_dump(mode="json"))
        if isinstance(replay, models.IdempotencyKey):
            return _replay_response(replay)
        raise ApiError(409, "CONFLICT",
                       "Submit conflicted concurrently; retry")
    try:
        from .intelligence.defect_detection import run_detection
        run_detection(db, machine_id=insp.machine_id, actor=user)
        db.commit()
    except Exception:
        db.rollback()  # detection retries later; submission already saved
    return out


@router.delete("/inspections/{inspection_id}", response_model=schemas.MessageOut)
def delete_inspection(inspection_id: uuid.UUID,
                      user: models.User = Depends(require_permission("inspections:delete")),
                      db: Session = Depends(get_db)):
    # Perf: light column load — _get_visible joinedloads checkpoints/
    # barcodes/photos that delete then bulk-deletes anyway.
    # Atomic DRAFT claim, mirroring submit: without it a racing submit
    # could commit while this delete (which had already read DRAFT)
    # went on to bulk-delete the submitted record — or vice versa.
    # The conditional UPDATE serialises on the row/SQLite writer lock;
    # a version-only mismatch (concurrent draft edit) re-reads and
    # retries, a status change surfaces as the 409 below, and a racing
    # delete surfaces as 404.
    insp = None
    for _attempt in range(5):
        insp = (db.query(models.Inspection)
                .filter(models.Inspection.id == inspection_id)
                .populate_existing().first())
        if not insp or not _visible(user, insp):
            raise ApiError(404, "NOT_FOUND", "Inspection not found")
        if insp.inspector_id != user.id:
            raise ApiError(403, "FORBIDDEN",
                           "Only the owner can delete a draft")
        if insp.status != "DRAFT":
            raise ApiError(409, "INVALID_STATE_TRANSITION",
                           "Only DRAFT inspections can be deleted; "
                           "history is preserved")
        claimed = db.execute(
            update(models.Inspection)
            .where(models.Inspection.id == insp.id,
                   models.Inspection.status == "DRAFT",
                   models.Inspection.version == insp.version)
            .values(version=insp.version + 1, updated_at=utcnow()))
        if claimed.rowcount == 1:
            break
        db.rollback()
    else:
        raise ApiError(409, "CONFLICT",
                       "Draft changed concurrently; reload and retry")
    audit(db, user, "INSPECTION_DRAFT_DELETED", "inspection", insp.id)
    # Deleting a correction-revision draft cancels its open revision row
    # (and unlinks it) instead of leaving a dangling IN_PROGRESS row
    # that blocks every future correction of the original / violates FK.
    for rev in (db.query(models.InspectionRevision)
                .filter_by(superseding_inspection_id=insp.id).all()):
        if rev.status == "IN_PROGRESS":
            rev.status = "CANCELLED"
        rev.superseding_inspection_id = None
    db.flush()
    # AI hook before hard delete: archives any stale current doc.
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "INSPECTION_DELETED", "inspection", insp.id)
    db.query(GaugeUsage).filter_by(inspection_id=insp.id).delete()
    db.query(models.InspectionCheckpoint).filter_by(inspection_id=insp.id).delete()
    db.query(models.InspectionBarcode).filter_by(inspection_id=insp.id).delete()
    db.query(models.InspectionPhoto).filter_by(inspection_id=insp.id).delete()
    db.delete(insp)
    db.commit()
    return {"message": "Draft deleted"}


@router.get("/inspections/{inspection_id}/revisions", response_model=list[dict])
def list_revisions(inspection_id: uuid.UUID,
                   user: models.User = Depends(require_permission("inspections:read")),
                   db: Session = Depends(get_db)):
    insp = _get_visible(db, user, inspection_id)
    rows = (db.query(models.InspectionRevision)
            .filter(or_(models.InspectionRevision.inspection_id == insp.id,
                        models.InspectionRevision.superseding_inspection_id == insp.id))
            .order_by(models.InspectionRevision.created_at).all())
    return [{"id": str(r.id), "inspection_id": str(r.inspection_id),
             "superseding_inspection_id": str(r.superseding_inspection_id) if r.superseding_inspection_id else None,
             "revision_number": r.revision_number, "reason": r.reason,
             "status": r.status, "created_at": utc_iso(r.created_at)} for r in rows]


# Full-detail barcode-lookup pages are capped well below the summary
# cap: one detail row (20 checkpoints + barcodes + photos + reviews)
# is ~15KB, so limit=100 detail was a 1.55MB response.
_BARCODE_LOOKUP_DETAIL_MAX = 20


@router.post("/inspections/barcode-lookup", response_model=schemas.CursorPageOut)
def barcode_lookup(value: str = Query(..., max_length=128),
                   limit: int = Query(50, ge=1, le=100),
                   cursor: str | None = None,
                   detail: bool = True,
                   user: models.User = Depends(require_permission("review_queue:read")),
                   db: Session = Depends(get_db)):
    # Real keyset cursor (GAP-C6), newest first like GET /inspections.
    # Same barcode value on several inspections (DUPLICATE_WARNING
    # traceability) pages instead of silently truncating at 50.
    # Contract: detail defaults True (the established traceability
    # shape existing tests/callers assert: barcodes+checkpoints+
    # photos per row; no web/mobile caller uses this route), but a
    # detail page is capped at _BARCODE_LOOKUP_DETAIL_MAX rows —
    # asking limit=100&detail=true returns 20 rows + next_cursor to
    # page with, never 100 detail rows. ?detail=false returns the
    # list-summary shape (counts, empty nested arrays) for up to the
    # full limit=100 when only ids/status are needed.
    normalized = normalize_barcode(value)
    if not normalized:
        raise ApiError(422, "VALIDATION_ERROR", "Barcode value is empty",
                       {"fields": {"value": ["empty"]}})
    effective_limit = min(limit, _BARCODE_LOOKUP_DETAIL_MAX) if detail else limit
    query = (db.query(models.Inspection)
             .join(models.InspectionBarcode)
             .filter(models.InspectionBarcode.normalized_value == normalized)
             .distinct()
             .options(*_list_load_options(),
                      *(_detail_collection_options() if detail else ())))
    if cursor:
        cursor_created, cursor_id = decode_created_id_cursor(cursor)
        query = query.filter(or_(models.Inspection.created_at < cursor_created,
                                 (models.Inspection.created_at == cursor_created) &
                                 (models.Inspection.id < cursor_id)))
    rows = (query.order_by(models.Inspection.created_at.desc(),
                           models.Inspection.id.desc())
            .limit(effective_limit + 1).all())
    page = cursor_page(rows, effective_limit,
                       lambda r: created_id_cursor(r.created_at, r.id))
    if detail:
        # Batch reviews + gauge usages for the page (2 queries, not 2/row).
        prefetch_inspection_details(db, [r.id for r in page["data"]])
    else:
        prefetch_inspection_counts(db, [r.id for r in page["data"]])
    page["data"] = [inspection_out(db, r, detail=detail)
                    for r in page["data"]]
    return page


# ---------------- Photos ----------------
@router.post("/inspections/{inspection_id}/photos", response_model=schemas.PhotoOut,
             status_code=201)
def create_photo(inspection_id: uuid.UUID, body: schemas.PhotoCreateRequest,
                 response: Response,
                 user: models.User = Depends(require_permission("photos:upload")),
                 db: Session = Depends(get_db)):
    insp = _get_editable_draft(db, user, inspection_id)
    if body.photo_type not in PHOTO_TYPES:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Unknown photo_type {body.photo_type}",
                       {"fields": {"photo_type": [f"must be one of {list(PHOTO_TYPES)}"]}})
    if body.photo_type == "CHECKPOINT" and not body.checkpoint_id:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Checkpoint photos must be linked to a checkpoint_id",
                       {"fields": {"checkpoint_id": ["required for CHECKPOINT photos"]}})
    if body.checkpoint_id and body.checkpoint_id not in {
            r.checkpoint_id for r in insp.checkpoint_results}:
        raise ApiError(422, "VALIDATION_ERROR",
                       "Checkpoint is not part of this inspection",
                       {"fields": {"checkpoint_id": ["not part of inspection"]}})
    if body.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(422, "VALIDATION_ERROR", "Only JPEG/PNG/WebP images allowed",
                       {"fields": {"content_type": ["invalid"]}})
    photo_id = body.id or uuid.uuid4()
    existing = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if existing:
        if existing.inspection_id != insp.id:
            raise ApiError(409, "CONFLICT",
                           "Photo id already exists on another inspection")
        # Idempotent retry only when it means the same evidence: the
        # same client id reused for a different photo_type/content_type/
        # checkpoint must conflict, not silently return the first
        # record (the client would upload against the wrong slot).
        if (existing.photo_type != body.photo_type
                or existing.content_type != body.content_type
                or existing.checkpoint_id != body.checkpoint_id):
            raise ApiError(409, "CONFLICT",
                           "Photo id already exists with different "
                           "photo_type/content_type/checkpoint_id")
        response.headers["Location"] = f"/api/v1/photos/{existing.id}"
        out = _photo_out(existing)
        if existing.upload_status != "READY":
            # Idempotent replay of a not-yet-uploaded photo must hand
            # back the same upload_url the fresh create did, or a
            # retrying offline client has nowhere to upload the bytes.
            out["upload_url"] = f"/api/v1/photos/{existing.id}/upload"
        return out
    _claim_evidence_change(db, user, insp)  # SEC-FPA-002 atomic claim
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[body.content_type]
    photo = models.InspectionPhoto(
        id=photo_id, inspection_id=insp.id, checkpoint_id=body.checkpoint_id,
        photo_type=body.photo_type, object_key=f"inspections/{insp.id}/{photo_id}.{ext}",
        content_type=body.content_type, caption=body.caption,
        captured_at=body.captured_at, uploaded_by=user.id,
        upload_status="PENDING_UPLOAD")
    db.add(photo)
    audit(db, user, "PHOTO_UPLOAD_STARTED", "inspection", insp.id,
          after={"photo_id": str(photo_id), "photo_type": body.photo_type})
    try:
        db.commit()
    except IntegrityError:
        # Concurrent identical create won the PK: replay its row
        # (same evidence) instead of a 500; a different payload
        # under the same id still conflicts.
        db.rollback()
        existing = db.query(models.InspectionPhoto).filter_by(
            id=photo_id).first()
        if existing is None:
            raise ApiError(409, "CONFLICT",
                           "Photo creation conflicted; retry")
        if existing.inspection_id != insp.id or \
                existing.photo_type != body.photo_type or \
                existing.content_type != body.content_type or \
                existing.checkpoint_id != body.checkpoint_id:
            raise ApiError(409, "CONFLICT",
                           "Photo id already exists with different "
                           "photo_type/content_type/checkpoint_id")
        response.headers["Location"] = f"/api/v1/photos/{existing.id}"
        out = _photo_out(existing)
        if existing.upload_status != "READY":
            out["upload_url"] = f"/api/v1/photos/{existing.id}/upload"
        return out
    db.refresh(photo)
    out = _photo_out(photo)
    out["upload_url"] = f"/api/v1/photos/{photo.id}/upload"
    response.headers["Location"] = f"/api/v1/photos/{photo.id}"
    return out


def _photo_out(p: models.InspectionPhoto) -> dict:
    return {"id": p.id, "inspection_id": p.inspection_id,
            "checkpoint_id": p.checkpoint_id, "photo_type": p.photo_type,
            "content_type": p.content_type, "size_bytes": p.size_bytes,
            "sha256": p.sha256, "upload_status": p.upload_status,
            "caption": p.caption, "upload_url": None, "created_at": p.created_at}


@router.post("/photos/{photo_id}/upload", response_model=schemas.PhotoOut)
def upload_photo(photo_id: uuid.UUID, file: UploadFile = File(...),
                 user: models.User = Depends(require_permission("photos:upload")),
                 db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    insp = _get_visible(db, user, photo.inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can upload evidence")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Photos can only be added to DRAFT inspections")
    content = file.file.read(settings.max_photo_bytes + 1)
    if len(content) > settings.max_photo_bytes:
        raise ApiError(422, "VALIDATION_ERROR", "Photo too large (max 10 MB)",
                       {"fields": {"file": ["exceeds max size"]}})
    if photo.upload_status == "READY":
        # READY evidence is immutable in place (a bad re-upload cannot
        # quarantine good evidence): identical retry is idempotent,
        # different bytes must go through delete + create (audited),
        # never a silent byte/sha swap. Stored bytes are the
        # metadata-stripped ones (SEC-FPA-014), so compare against the
        # sanitized digest (raw digest kept for pre-strip evidence).
        try:
            retry_digest = hashlib.sha256(sanitize_image_bytes(
                content, photo.content_type)).hexdigest() \
                if file.content_type == photo.content_type else None
        except InvalidImageError:
            retry_digest = None
        if photo.sha256 in (retry_digest,
                            hashlib.sha256(content).hexdigest()):
            return _photo_out(photo)
        raise ApiError(409, "CONFLICT",
                       "Photo already uploaded; delete it before "
                       "replacing the evidence")
    _claim_evidence_change(db, user, insp)  # SEC-FPA-002 atomic claim
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(422, "VALIDATION_ERROR", "Only JPEG/PNG/WebP images allowed",
                       {"fields": {"file": ["invalid content type"]}})
    # FPA-QA-011: magic bytes must match the declared type (a PNG
    # declared JPEG was accepted), the upload must match the type the
    # photo record was created with (object key/extension + served
    # content type come from the record), and the bytes must fully
    # decode — a corrupt header-only file must never reach READY.
    # SEC-FPA-014: store the EXIF/GPS-stripped bytes; sha256/size
    # below describe exactly what is stored.
    try:
        if file.content_type != photo.content_type:
            raise InvalidImageError(
                "uploaded file type does not match the photo record's "
                f"declared type {photo.content_type}")
        content = sanitize_image_bytes(content, file.content_type)
    except InvalidImageError as exc:
        photo.upload_status = "QUARANTINED"
        audit(db, user, "PHOTO_QUARANTINED", "inspection", insp.id,
              after={"photo_id": str(photo_id), "reason": str(exc)})
        db.commit()
        raise ApiError(422, "VALIDATION_ERROR", "File content is not a valid image",
                       {"fields": {"file": ["invalid image content"]}})
    with open(storage_path(photo.object_key), "wb") as fh:
        fh.write(content)
    photo.size_bytes = len(content)
    photo.sha256 = hashlib.sha256(content).hexdigest()
    photo.upload_status = "READY"
    photo.finalized_at = utcnow()
    audit(db, user, "PHOTO_UPLOADED", "inspection", insp.id,
          after={"photo_id": str(photo_id), "size_bytes": len(content)})
    db.commit()
    db.refresh(photo)
    return _photo_out(photo)


@router.post("/photos/{photo_id}/finalize", response_model=schemas.PhotoOut)
def finalize_photo(photo_id: uuid.UUID,
                   user: models.User = Depends(require_permission("photos:upload")),
                   db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    insp = _get_visible(db, user, photo.inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can finalize evidence")
    if insp.status != "DRAFT":
        # BH-06: submitted evidence is immutable.
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Photos of submitted inspections cannot be finalized")
    try:
        path = storage_path(photo.object_key)
    except ValueError:
        path = None  # tampered key: never read outside storage root
    if path and photo.upload_status == "PENDING_UPLOAD" \
            and os.path.exists(path):
        _claim_evidence_change(db, user, insp)  # SEC-FPA-002 atomic claim
        # FPA-QA-011: finalize is not a validation bypass — bytes that
        # reached storage without the upload route (or were corrupted
        # there) must pass the same declared-type + decode check
        # before the photo may become READY evidence.
        with open(path, "rb") as fh:
            content = fh.read(settings.max_photo_bytes + 1)
        try:
            if len(content) > settings.max_photo_bytes:
                raise InvalidImageError("stored photo exceeds max size")
            # SEC-FPA-014: finalize must not promote unstripped
            # EXIF/GPS bytes to READY either; rewrite sanitized.
            content = sanitize_image_bytes(content, photo.content_type)
        except InvalidImageError as exc:
            photo.upload_status = "QUARANTINED"
            audit(db, user, "PHOTO_QUARANTINED", "inspection", insp.id,
                  after={"photo_id": str(photo_id),
                         "reason": f"finalize: {exc}"})
            db.commit()
            raise ApiError(422, "VALIDATION_ERROR",
                           "Stored file is not a valid image",
                           {"fields": {"file": ["invalid image content"]}})
        with open(storage_path(photo.object_key), "wb") as fh:
            fh.write(content)
        photo.size_bytes = len(content)
        photo.sha256 = hashlib.sha256(content).hexdigest()
        photo.upload_status = "READY"
        photo.finalized_at = utcnow()
        db.commit()
        db.refresh(photo)
    return _photo_out(photo)


@router.get("/photos/{photo_id}/download-url", response_model=schemas.DownloadUrlOut)
def photo_download_url(photo_id: uuid.UUID,
                       user: models.User = Depends(require_permission("inspections:read")),
                       db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo or photo.upload_status != "READY":
        # No download URL for PENDING/QUARANTINED evidence: the URL it
        # used to hand out only ever 404ed at /content.
        raise ApiError(404, "NOT_FOUND", "Photo not available")
    _get_visible(db, user, photo.inspection_id)
    # SEC-FPA-026: genuinely signed + expiring (was a fictional claim).
    return {"url": sign_download_url(f"/api/v1/photos/{photo.id}/content",
                                     f"photo:{photo.id}"),
            "expires_in_seconds": DOWNLOAD_URL_TTL_SECONDS}


@router.get("/photos/{photo_id}/content")
def photo_content(photo_id: uuid.UUID,
                  exp: int | None = None, sig: str | None = None,
                  user: models.User | None = Depends(
                      get_current_user_optional),
                  db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo or photo.upload_status != "READY":
        raise ApiError(404, "NOT_FOUND", "Photo not available")
    # SEC-FPA-026: authenticated+visible owner/reviewer, or a valid
    # unexpired signed URL for exactly this photo.
    if not verify_download_signature(f"photo:{photo.id}", exp, sig):
        if user is None or "inspections:read" not in user_permissions(user):
            raise ApiError(401, "UNAUTHENTICATED",
                           "Authentication or a valid signed download "
                           "URL is required")
        _get_visible(db, user, photo.inspection_id)
    path = storage_path(photo.object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Photo file missing")
    with open(path, "rb") as fh:
        content = fh.read()
    # Evidence integrity (twin of IQC/NCR/gauge downloads): bytes on
    # disk that no longer match the recorded sha256 are tampered or
    # corrupted evidence — never serve them as the original.
    if photo.sha256 and hashlib.sha256(content).hexdigest() != photo.sha256:
        raise ApiError(500, "PHOTO_INTEGRITY_ERROR",
                       "Photo does not match its recorded sha256; "
                       "contact Quality")
    return Response(content=content, media_type=photo.content_type,
                    headers={"Content-Disposition": f'inline; filename="{photo.id}"',
                             "X-Content-Type-Options": "nosniff"})


@router.delete("/photos/{photo_id}", response_model=schemas.MessageOut)
def delete_photo(photo_id: uuid.UUID,
                 user: models.User = Depends(require_permission("photos:upload")),
                 db: Session = Depends(get_db)):
    photo = db.query(models.InspectionPhoto).filter_by(id=photo_id).first()
    if not photo:
        raise ApiError(404, "NOT_FOUND", "Photo not found")
    insp = _get_visible(db, user, photo.inspection_id)
    if insp.inspector_id != user.id:
        raise ApiError(403, "FORBIDDEN", "Only the owner can delete evidence")
    if insp.status != "DRAFT":
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       "Photos of submitted inspections cannot be deleted")
    # SEC-FPA-002: claim before deleting so a racing submit either
    # loses its gate claim (evidence changed) or wins first and this
    # delete 409s — never a submitted record missing mandatory photos.
    _claim_evidence_change(db, user, insp)
    audit(db, user, "PHOTO_DELETED", "inspection", insp.id,
          after={"photo_id": str(photo_id)})
    object_key = photo.object_key
    db.delete(photo)
    db.commit()
    # Remove the bytes too: a deleted evidence photo must not linger
    # in storage (retention/privacy) after its record is gone.
    try:
        os.remove(storage_path(object_key))
    except FileNotFoundError:
        pass
    return {"message": "Photo deleted"}


# ---------------- Reviews ----------------
@router.get("/reviews/queue", response_model=schemas.CursorPageOut)
def review_queue(status: str = "REJECTED,UNDER_REVIEW",
                 limit: int = Query(25, ge=1, le=100),
                 cursor: str | None = None,
                 user: models.User = Depends(require_permission("review_queue:read")),
                 db: Session = Depends(get_db)):
    # Real keyset cursor (GAP-C6). FIFO order is preserved:
    # (submitted_at, created_at, id) ascending, NULL submitted_at
    # first — explicitly, because the defaults disagree: SQLite ASC
    # puts NULLs first, Postgres ASC puts them last, so on Postgres
    # the cursor filter below (which assumes NULLs page first) would
    # strand every NULL-submitted_at row past the last page.
    # Unknown statuses are a loud 422, never a silently empty queue
    # (a typo'd filter must not look like "nothing to review").
    statuses = list(dict.fromkeys(
        s.strip().upper() for s in status.split(",") if s.strip()))
    if not statuses or any(s not in models.INSPECTION_STATUSES
                            for s in statuses):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Unknown inspection status in {status!r}",
                       {"fields": {"status": [
                           f"must be comma-separated from "
                           f"{list(models.INSPECTION_STATUSES)}"]}})
    query = (db.query(models.Inspection)
             .options(*_list_load_options())
             .filter(models.Inspection.status.in_(statuses)))
    if cursor:
        parts = decode_cursor(cursor)
        try:
            submitted_raw, created_raw, id_raw = parts
            cursor_submitted = (cursor_datetime(submitted_raw)
                                if submitted_raw else None)
            cursor_created = cursor_datetime(created_raw)
            cursor_id = uuid.UUID(id_raw)
        except Exception:
            raise ApiError(422, "VALIDATION_ERROR", "Invalid cursor",
                           {"fields": {"cursor": ["invalid"]}})
        after_tiebreak = or_(
            models.Inspection.created_at > cursor_created,
            (models.Inspection.created_at == cursor_created) &
            (models.Inspection.id > cursor_id))
        if cursor_submitted is None:
            query = query.filter(or_(
                models.Inspection.submitted_at.is_not(None),
                models.Inspection.submitted_at.is_(None) & after_tiebreak))
        else:
            query = query.filter(or_(
                models.Inspection.submitted_at > cursor_submitted,
                (models.Inspection.submitted_at == cursor_submitted) &
                after_tiebreak))
    rows = (query.order_by(models.Inspection.submitted_at.asc().nulls_first(),
                           models.Inspection.created_at.asc(),
                           models.Inspection.id.asc())
            .limit(limit + 1).all())
    page = cursor_page(
        rows, limit,
        lambda r: encode_cursor(
            r.submitted_at.isoformat() if r.submitted_at else "",
            r.created_at.isoformat(), str(r.id)))
    prefetch_inspection_counts(db, [r.id for r in page["data"]])
    page["data"] = [inspection_out(db, r, detail=False) for r in page["data"]]
    return page


@router.post("/inspections/{inspection_id}/reviews", response_model=schemas.ReviewResponse)
def review_inspection(inspection_id: uuid.UUID, body: schemas.ReviewRequest,
                      idempotency_key: str | None = Header(default=None),
                      user: models.User = Depends(require_permission("inspections:review")),
                      db: Session = Depends(get_db)):
    # SEC-FPA-020: optional Idempotency-Key (current web/mobile review
    # clients don't send one; the atomic claim below still applies).
    # A same-key retry replays the original decision instead of
    # hitting the now-invalid transition or double-applying.
    idempotency_key = _validated_idempotency_key(idempotency_key)
    replay = _idempotency_replay(
        db, user, idempotency_key,
        f"POST /inspections/{inspection_id}/reviews",
        body.model_dump(mode="json"))
    if isinstance(replay, models.IdempotencyKey):
        return _replay_response(replay)
    insp = _load_inspection(db, inspection_id)
    if not insp:
        raise ApiError(404, "NOT_FOUND", "Inspection not found")
    action = (body.action or "").strip().upper()
    if action not in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION", "CLOSE",
                      "ESCALATE", "COMMENT"):
        raise ApiError(422, "VALIDATION_ERROR", f"Unknown review action {action}",
                       {"fields": {"action": ["unknown"]}})

    def _reject_attempt(reason: str):
        # PRD §10.2: prohibited review transitions are rejected AND
        # audit-logged (committed before the error is raised).
        audit(db, user, "REVIEW_ATTEMPT_REJECTED", "inspection", insp.id,
              before={"status": insp.status},
              after={"status": insp.status, "action": action,
                     "reason": reason})
        db.commit()

    if body.expected_version is not None \
            and body.expected_version != insp.version:
        _reject_attempt("version_conflict")
        raise ApiError(409, "CONFLICT", "Version conflict; reload latest",
                       {"current_version": insp.version})
    four_eyes = get_setting(db, "review.four_eyes", True)
    # No self-approve for any role, unconditionally: even if the
    # four_eyes setting were flipped in the DB, APPROVE by the
    # submitter is always blocked (and audit-logged).
    if insp.inspector_id == user.id and (
            action == "APPROVE" or (four_eyes and action != "COMMENT")):
        _reject_attempt("four_eyes")
        raise ApiError(403, "FORBIDDEN",
                       "Four-eyes rule: reviewer cannot be the inspector who submitted")
    from_status = insp.status
    if action not in ("COMMENT", "CLOSE") and _is_superseded(db, insp):
        _reject_attempt("superseded_by_completed_revision")
        raise ApiError(
            409, "INVALID_STATE_TRANSITION",
            "This inspection was superseded by a completed correction "
            "revision; only COMMENT or CLOSE remain on the original")
    revision_id = None
    transitions = {
        "APPROVE": ({"UNDER_REVIEW", "REJECTED"}, "APPROVED"),
        "REJECT_CONFIRM": ({"UNDER_REVIEW", "REJECTED"}, "REJECTED"),
        "ESCALATE": ({"REJECTED"}, "UNDER_REVIEW"),
        "CLOSE": ({"APPROVED", "REJECTED", "UNDER_REVIEW"}, "CLOSED"),
        "REQUEST_REVISION": ({"REJECTED", "UNDER_REVIEW"}, None),
        "COMMENT": (set(models.INSPECTION_STATUSES), None),
    }
    allowed_from, to_status = transitions[action]
    if action == "APPROVE" and from_status == "REJECTED":
        latest = (db.query(models.QualityReview)
                  .filter_by(inspection_id=insp.id)
                  .filter(models.QualityReview.action.notin_(
                      ("COMMENT", "REQUEST_REVISION")))
                  .order_by(models.QualityReview.created_at.desc())
                  .first())
        if latest is not None and latest.action == "REJECT_CONFIRM":
            _reject_attempt("rejected_approve_without_rereview")
            raise ApiError(
                409, "INVALID_STATE_TRANSITION",
                "A confirmed rejection cannot be approved directly; "
                "escalate it to UNDER_REVIEW for re-review first")
    if from_status not in allowed_from:
        _reject_attempt("invalid_state_transition")
        raise ApiError(409, "INVALID_STATE_TRANSITION",
                       f"Cannot {action} an inspection in {from_status} state")
    if action == "REJECT_CONFIRM" and from_status == "REJECTED":
        # Double-tap guard: REJECTED -> REJECTED is the legitimate first
        # confirmation of an auto-rejected (NG) record, but repeating it
        # when the latest disposition already is REJECT_CONFIRM only
        # duplicates the review/audit/notification. An intervening
        # ESCALATE (latest disposition) re-arms confirmation.
        latest = (db.query(models.QualityReview)
                  .filter_by(inspection_id=insp.id)
                  .filter(models.QualityReview.action.notin_(
                      ("COMMENT", "REQUEST_REVISION")))
                  .order_by(models.QualityReview.created_at.desc())
                  .first())
        if latest is not None and latest.action == "REJECT_CONFIRM":
            _reject_attempt("already_reject_confirmed")
            raise ApiError(409, "INVALID_STATE_TRANSITION",
                           "Rejection already confirmed; reload latest")
    # Every review action records remarks (PRD J-02 mandatory remarks;
    # ESCALATE/COMMENT included — an empty comment is not a comment).
    if not (body.comment or "").strip():
        raise ApiError(422, "VALIDATION_ERROR", "Review comment is required",
                       {"fields": {"comment": ["required"]}})
    if action == "APPROVE":
        if is_production_env():
            # Placeholders are never approved quality criteria: in
            # production an inspection on unapproved placeholder (or no
            # configured) checkpoints cannot be approved, even manually.
            # QE must configure real names/limits and QM must publish them.
            blocked = _production_placeholder_block(db, insp)
            if blocked:
                raise ApiError(
                    422, "UNAPPROVED_PLACEHOLDER_CHECKPOINTS",
                    "Inspection cannot be approved in production: its "
                    "checkpoints are unapproved placeholders (or none are "
                    "QE-configured). Quality Engineer must configure real "
                    "checkpoint names/limits and Quality Manager must "
                    "publish them first.",
                    {"placeholder_checkpoints": blocked})
        # Same completeness gate as submit: no approval with UNSET/missing
        # required verdicts or missing barcode evidence photos.
        missing = _approval_missing(db, insp)
        if missing:
            raise ApiError(422, "INCOMPLETE_INSPECTION",
                           "Inspection is incomplete; it cannot be approved "
                           "until missing items are completed",
                           {"missing": missing})

    if action in ("APPROVE", "REJECT_CONFIRM", "CLOSE", "ESCALATE"):
        # SEC-FPA-017: no disposition of the original while a
        # correction revision is open — the corrected record is the
        # one Quality must decide on; approving/closing the original
        # mid-correction forks the record's fate. COMMENT stays
        # allowed; REQUEST_REVISION has its own one-open check below.
        open_revision = (db.query(models.InspectionRevision)
                         .filter_by(inspection_id=insp.id,
                                    status="IN_PROGRESS").first())
        if open_revision:
            _reject_attempt("revision_in_progress")
            raise ApiError(
                409, "CONFLICT",
                "A correction revision is in progress; disposition of "
                "the original is blocked until it completes")

    # SEC-FPA-020 atomic claim: the transition/expected_version checks
    # above are check-then-act, so concurrent reviews (approve vs
    # close, duplicate revision requests) could both pass and both
    # apply. Conditional UPDATE on (status=from_status,
    # version=loaded) makes exactly one win; losers replay their
    # same-key winner or get a clean audited 409. The claim bumps the
    # version for every action (replacing the disposition branch's
    # ``insp.version += 1``).
    claim_version = insp.version
    # COMMENT and REQUEST_REVISION are not dispositions of the
    # original and must not bump its version (version means
    # disposition/draft content); their claim only stamps
    # updated_at. Every claim is conditional on (status, version,
    # updated_at) as loaded, so a revision-open stamp invalidates a
    # racing disposition claim and vice versa (SEC-FPA-017 race),
    # and duplicate revision requests cannot both claim.
    claim_values = ({"updated_at": utcnow()}
                    if action in ("COMMENT", "REQUEST_REVISION")
                    else {"version": claim_version + 1,
                          "updated_at": utcnow()})
    claimed = db.execute(
        update(models.Inspection)
        .where(models.Inspection.id == insp.id,
               models.Inspection.status == from_status,
               models.Inspection.version == claim_version,
               models.Inspection.updated_at == insp.updated_at)
        .values(**claim_values))
    if claimed.rowcount != 1:
        db.rollback()
        replay = _idempotency_replay(
            db, user, idempotency_key,
            f"POST /inspections/{inspection_id}/reviews",
            body.model_dump(mode="json"))
        if isinstance(replay, models.IdempotencyKey):
            return _replay_response(replay)
        fresh = (db.query(models.Inspection)
                 .filter(models.Inspection.id == inspection_id)
                 .populate_existing().first())
        if not fresh:
            raise ApiError(404, "NOT_FOUND", "Inspection not found")
        _reject_attempt("concurrent_review")
        raise ApiError(
            409, "CONFLICT",
            f"Inspection changed concurrently (now {fresh.status}); "
            "reload and retry the review")
    if action not in ("COMMENT", "REQUEST_REVISION"):
        insp.version = claim_version + 1

    if action == "REQUEST_REVISION":
        open_revision = (db.query(models.InspectionRevision)
                         .filter_by(inspection_id=insp.id, status="IN_PROGRESS")
                         .first())
        if open_revision:
            # BH-08: one open correction at a time; second request is a
            # clean 409, never a unique-constraint 500.
            raise ApiError(409, "CONFLICT",
                           "A correction revision is already in progress")
        # New draft record pre-filled from original; original immutable (LLD §6).
        # Next number derives from every prior revision of this record, so
        # a second correction cycle never reuses a number (unique
        # constraint on (inspection_id, revision_number) -> 500).
        prior_numbers = [r.revision_number for r in
                         db.query(models.InspectionRevision)
                         .filter_by(inspection_id=insp.id).all()]
        new_insp = models.Inspection(
            machine_id=insp.machine_id, area_id=insp.area_id,
            part_revision_id=insp.part_revision_id,
            template_version_id=insp.template_version_id,
            inspector_id=insp.inspector_id, status="DRAFT",
            inspection_kind=getattr(insp, "inspection_kind", None) or "FPA",
            surface_grade_id=insp.surface_grade_id, batch_lot=insp.batch_lot,
            # Genealogy + grade evidence carry into the correction:
            # dropping material_batch_id severed the Supplier->GRN->
            # Batch->IQC->FPA link (and its release-gate traceability)
            # on every revision, and grade_note was silently lost.
            material_batch_id=insp.material_batch_id,
            grade_note=insp.grade_note,
            revision_number=max([insp.revision_number, *prior_numbers]) + 1)
        db.add(new_insp)
        db.flush()
        old_usage = {u.inspection_checkpoint_id: u for u in
                     db.query(GaugeUsage).filter_by(inspection_id=insp.id).all()}
        for r in insp.checkpoint_results:
            new_row = models.InspectionCheckpoint(
                inspection_id=new_insp.id, checkpoint_id=r.checkpoint_id,
                checkpoint_version_id=r.checkpoint_version_id, snapshot=dict(r.snapshot or {}),
                result_value=r.result_value, numeric_value=r.numeric_value,
                remark=r.remark, verdict="UNSET")
            db.add(new_row)
            db.flush()
            prev_usage = old_usage.get(r.id)
            if prev_usage is not None:
                db.add(GaugeUsage(
                    gauge_id=prev_usage.gauge_id, inspection_id=new_insp.id,
                    checkpoint_id=r.checkpoint_id,
                    inspection_checkpoint_id=new_row.id,
                    calibration_record_id=prev_usage.calibration_record_id,
                    measurement_value=prev_usage.measurement_value,
                    measurement_unit=prev_usage.measurement_unit,
                    snapshot=dict(prev_usage.snapshot or {}),
                    used_by=prev_usage.used_by, used_at=prev_usage.used_at))
        for b in insp.barcodes:
            db.add(models.InspectionBarcode(
                inspection_id=new_insp.id, barcode_type=b.barcode_type, value=b.value,
                normalized_value=b.normalized_value, scan_source=b.scan_source,
                manual_reason=b.manual_reason, scanned_by=b.scanned_by,
                scanned_at=b.scanned_at,
                validation_status=b.validation_status))
        # LLD §7.6: photos are referenced into the revision draft; the
        # original photo set stays untouched. Each reference is its own
        # row + copied file (object_key is unique), so editing/deleting
        # evidence on the draft can never overwrite the original's file
        # and resubmission needs no re-upload of the same evidence.
        for p in insp.photos:
            new_photo_id = uuid.uuid4()
            ext = {"image/jpeg": "jpg", "image/png": "png",
                   "image/webp": "webp"}.get(p.content_type, "jpg")
            new_key = f"inspections/{new_insp.id}/{new_photo_id}.{ext}"
            try:
                source_path = storage_path(p.object_key)
            except ValueError:
                source_path = None
            # A READY photo is only carried over as READY when its
            # bytes exist and match the recorded sha256. Missing /
            # corrupt evidence becomes QUARANTINED on the revision
            # draft (submit gate then demands a re-upload) — never
            # READY evidence pointing at nothing.
            copy_status = p.upload_status
            copy_sha = p.sha256
            copy_size = p.size_bytes
            if source_path and os.path.exists(source_path):
                with open(source_path, "rb") as fh:
                    content = fh.read()
                digest = hashlib.sha256(content).hexdigest()
                if p.upload_status == "READY" and p.sha256 \
                        and digest != p.sha256:
                    copy_status = "QUARANTINED"
                else:
                    shutil.copyfile(source_path,
                                    storage_path(new_key))
                    if p.upload_status == "READY":
                        copy_sha = digest
                        copy_size = len(content)
            elif p.upload_status == "READY":
                copy_status = "QUARANTINED"
            db.add(models.InspectionPhoto(
                id=new_photo_id, inspection_id=new_insp.id,
                checkpoint_id=p.checkpoint_id, photo_type=p.photo_type,
                object_key=new_key, content_type=p.content_type,
                size_bytes=copy_size, width=p.width, height=p.height,
                sha256=copy_sha, upload_status=copy_status,
                caption=p.caption, captured_at=p.captured_at,
                finalized_at=p.finalized_at, uploaded_by=p.uploaded_by))
        db.add(models.InspectionRevision(
            inspection_id=insp.id, superseding_inspection_id=new_insp.id,
            revision_number=new_insp.revision_number, requested_by=user.id,
            reason=body.comment, status="IN_PROGRESS"))
        revision_id = new_insp.id
        to_status = from_status
        notify(db, insp.inspector_id, "CORRECTION_REQUESTED",
               f"Correction requested for {insp.inspection_number}",
               body.comment, entity_type="inspection", entity_id=new_insp.id,
               dedupe_key=f"revision:{new_insp.id}")
    elif action == "COMMENT":
        to_status = from_status
    else:
        insp.status = to_status
        if action == "APPROVE" and to_status == "APPROVED":
            # Phase 1: transition INTO APPROVED stamps FPA validity;
            # an already-APPROVED record is never re-stamped/modified.
            from .release_gate import stamp_valid_until
            stamp_valid_until(db, insp)
        if to_status == "CLOSED":
            insp.closed_at = utcnow()
        # Version already bumped by the atomic claim above.
        notify(db, insp.inspector_id,
               "INSPECTION_APPROVED" if to_status == "APPROVED"
               else "INSPECTION_REJECTED" if to_status == "REJECTED"
               else "INSPECTION_CLOSED" if to_status == "CLOSED"
               else "REVIEW_UPDATED",
               f"{insp.inspection_number}: {to_status.replace('_', ' ').lower()}",
               body.comment or f"Quality review action: {action}",
               entity_type="inspection", entity_id=insp.id,
               dedupe_key=f"review:{insp.id}:{insp.version}:{action}")
        if action == "ESCALATE":
            # Escalation is QE -> QM: the QM pool must hear about it,
            # not only the inspector (LLD §7.5). Exclude BOTH the actor
            # and the submitter: a submitter who also holds the QM role
            # must not be notified as their own reviewer (the submit
            # path excludes the submitter the same way). notify_role
            # takes a single exclude, so fan out here with the same
            # dedupe-key shape.
            excluded = {user.id, insp.inspector_id}
            qm_users = (db.query(models.User)
                        .join(models.UserRole,
                              models.UserRole.user_id == models.User.id)
                        .join(models.Role,
                              models.Role.id == models.UserRole.role_id)
                        .filter(models.Role.code == "QUALITY_MANAGER",
                                models.User.is_active.is_(True)).all())
            for qm in qm_users:
                if qm.id in excluded:
                    continue
                notify(db, qm.id, "ESCALATION",
                       f"{insp.inspection_number} escalated for QM review",
                       body.comment,
                       entity_type="inspection", entity_id=insp.id,
                       dedupe_key=f"escalate:{insp.id}:{insp.version}:{qm.id}")

    if action == "REJECT_CONFIRM" and to_status == "REJECTED":
        # PDF 11.1: QE/QM reject -> batch auto-hold. Idempotent:
        # an auto-rejected record already held at submit (or a
        # manual hold) is never double-held on confirm/re-reject.
        from .containment_service import (
            auto_hold_for_rejected_inspection)
        auto_hold_for_rejected_inspection(
            db, user, insp, "review_reject_confirm")
    review = models.QualityReview(
        inspection_id=insp.id, reviewer_id=user.id, action=action,
        from_status=from_status, to_status=to_status,
        reason_code=body.reason_code, comment=body.comment)
    db.add(review)
    db.flush()
    if action == "COMMENT" and insp.inspector_id != user.id:
        notify(db, insp.inspector_id, "REVIEW_COMMENT",
               f"Quality comment on {insp.inspection_number}",
               body.comment, entity_type="inspection", entity_id=insp.id,
               dedupe_key=f"review-comment:{review.id}")
    # Audit carries the decision evidence, not just the status pair:
    # comment/reason/review row and, for revisions, the new draft id.
    audit(db, user, f"REVIEW_{action}", "inspection", insp.id,
          before={"status": from_status},
          after={"status": to_status, "action": action,
                 "comment": body.comment, "reason_code": body.reason_code,
                 "review_id": str(review.id),
                 "revision_inspection_id": (str(revision_id)
                                            if revision_id else None)})
    # AI hook: review/close changes status (extracted rev_code +
    # text); without this the indexed inspection stayed at its
    # submit-time status until reindex. Close delegates here.
    from .ai.outbox_worker import enqueue_ai_event as _ai_enqueue
    _ai_enqueue(db, "INSPECTION_REVIEWED", "inspection", insp.id)
    out = {"inspection_id": insp.id, "from_status": from_status,
           "to_status": to_status, "review_id": review.id,
           "revision_inspection_id": revision_id}
    if isinstance(replay, tuple):
        _idempotency_store(
            db, user, idempotency_key,
            f"POST /inspections/{inspection_id}/reviews", replay[1], 200,
            schemas.ReviewResponse.model_validate(out)
            .model_dump(mode="json"), insp.id)
    try:
        db.commit()
    except IntegrityError:
        # Same key raced on another operation/inspection (SEC-FPA-019
        # pattern): roll back, surface replay/reuse, never a 500. A
        # REQUEST_REVISION loser's copied photo files may linger in
        # storage unreferenced; no DB row points at them.
        db.rollback()
        replay = _idempotency_replay(
            db, user, idempotency_key,
            f"POST /inspections/{inspection_id}/reviews",
            body.model_dump(mode="json"))
        if isinstance(replay, models.IdempotencyKey):
            return _replay_response(replay)
        raise ApiError(409, "CONFLICT",
                       "Review conflicted concurrently; retry")
    return out


@router.post("/inspections/{inspection_id}/close", response_model=schemas.ReviewResponse)
def close_inspection(inspection_id: uuid.UUID, body: schemas.ReviewRequest,
                     idempotency_key: str | None = Header(default=None),
                     user: models.User = Depends(require_permission("inspections:review")),
                     db: Session = Depends(get_db)):
    body.action = "CLOSE"
    return review_inspection(inspection_id, body, idempotency_key, user, db)
