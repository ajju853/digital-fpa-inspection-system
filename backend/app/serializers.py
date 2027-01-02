from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from . import models
from .config import Settings
from .deps import user_permissions
from .schemas import utc_iso
from .security import qr_payload


def user_out(u: models.User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name,
            "email": u.email, "employee_id": u.employee_id, "is_active": u.is_active,
            "must_change_password": u.must_change_password,
            "roles": [r.code for r in u.roles],
            "permissions": sorted(user_permissions(u))}


def area_out(a: models.ProductionArea, machine_count: int = 0) -> dict:
    return {"id": a.id, "code": a.code, "name": a.name, "is_active": a.is_active,
            "sort_order": a.sort_order, "machine_count": machine_count}


def _area_machine_count(db: Session, area_id) -> int:
    """Active-machine count for the nested area projection, cached per
    session so list endpoints don't N+1 (review finding: nested
    area.machine_count was always 0, contradicting /production-areas)."""
    cache = db.info.setdefault("_area_machine_counts", {})
    if area_id not in cache:
        cache[area_id] = (db.query(func.count(models.Machine.id))
                          .filter(models.Machine.area_id == area_id,
                                  models.Machine.deleted_at.is_(None),
                                  models.Machine.is_active.is_(True))
                          .scalar() or 0)
    return cache[area_id]


def prefetch_area_machine_counts(db: Session, area_ids) -> None:
    """Batch-fill the _area_machine_count cache for a page of machines:
    one grouped query instead of one count query per distinct area.
    Areas with no active machines cache as 0 (grouped query omits them)."""
    cache = db.info.setdefault("_area_machine_counts", {})
    missing = [a for a in dict.fromkeys(area_ids)
               if a is not None and a not in cache]
    if not missing:
        return
    for area_id in missing:
        cache[area_id] = 0
    rows = (db.query(models.Machine.area_id, func.count(models.Machine.id))
            .filter(models.Machine.area_id.in_(missing),
                    models.Machine.deleted_at.is_(None),
                    models.Machine.is_active.is_(True))
            .group_by(models.Machine.area_id).all())
    for area_id, n in rows:
        cache[area_id] = int(n)


def prime_area_machine_counts(db: Session, counts: dict) -> None:
    """Seed the area-count cache from counts the caller already queried
    (e.g. /sync/reference-data's grouped count) so machine_out does not
    re-query per area. Caller must pass the same active-only counts."""
    db.info.setdefault("_area_machine_counts", {}).update(counts)


def prefetch_machine_qr_codes(db: Session, machine_ids) -> None:
    """Batch-load the current ACTIVE QR row per machine into the session
    cache machine_out(include_qr=True) reads: one query for the page
    instead of one per machine (41 on /machines + /sync/reference-data).
    Newest ACTIVE row wins, same ordering as machine_out's fallback."""
    cache = db.info.setdefault("_machine_qr_codes", {})
    missing = [m for m in dict.fromkeys(machine_ids)
               if m is not None and m not in cache]
    if not missing:
        return
    for machine_id in missing:
        cache[machine_id] = None
    rows = (db.query(models.MachineQrCode)
            .filter(models.MachineQrCode.machine_id.in_(missing),
                    models.MachineQrCode.status == "ACTIVE")
            .order_by(models.MachineQrCode.issued_at.desc(),
                      models.MachineQrCode.created_at.desc(),
                      models.MachineQrCode.id.desc()).all())
    for qr in rows:  # newest first: first row per machine is current
        if cache[qr.machine_id] is None:
            cache[qr.machine_id] = qr


def machine_out(db: Session, m: models.Machine, include_qr: bool = False,
                viewer: models.User | None = None) -> dict:
    # SEC-FPA-021: the QR payload is a scan credential (anyone holding
    # it can validate/start against that machine). Only qr_labels:read
    # holders (QM view / Admin label printing) receive it; others get
    # qr_payload/qr_id = None. Mobile offline does not need it: scans
    # send the scanned payload to /machines/qr/validate, and cached
    # reference data is used by machine id/code, never by payload.
    if include_qr and viewer is not None and \
            not ({"qr_labels:read", "qr_labels:manage"}
                 & user_permissions(viewer)):
        include_qr = False
    out = {"id": m.id, "code": m.code, "name": m.name, "description": m.description,
           "is_active": m.is_active, "version": m.version,
           "area": (area_out(m.area, _area_machine_count(db, m.area_id))
                    if m.area else None),
           "area_name": m.area.name if m.area else None, "message": None,
           "qr_payload": None,
           "qr_id": None}
    if include_qr:
        # Duplicate ACTIVE rows (concurrent regeneration): pick the
        # newest, same ordering as qr_labels/master label PDF, so every
        # surface agrees on which payload is current. List callers
        # prefetch the page (prefetch_machine_qr_codes); a cache miss
        # falls back to the same single-machine query.
        qr_cache = db.info.get("_machine_qr_codes", {})
        if m.id in qr_cache:
            qr = qr_cache[m.id]
        else:
            qr = (db.query(models.MachineQrCode)
                  .filter_by(machine_id=m.id, status="ACTIVE")
                  .order_by(models.MachineQrCode.issued_at.desc(),
                            models.MachineQrCode.created_at.desc(),
                            models.MachineQrCode.id.desc()).first())
        if qr:
            out["qr_payload"] = qr_payload(qr.payload_token)
            # GAP-C2: expose the QR row id so admins can actually call
            # POST /machines/{id}/qr-codes/{qr_id}/revoke.
            out["qr_id"] = qr.id
    return out


def part_out(p: models.Part) -> dict:
    # Deterministic revision order (relationship order is unspecified):
    # effective_from, then created_at, then id as tiebreak.
    revisions = sorted(
        p.revisions,
        key=lambda r: (r.effective_from is not None,
                       r.effective_from.isoformat() if r.effective_from else "",
                       r.created_at.isoformat() if r.created_at else "",
                       str(r.id)))
    return {"id": p.id, "part_number": p.part_number, "name": p.name,
            "description": p.description, "is_active": p.is_active, "version": p.version,
            "revisions": [{"id": str(r.id), "revision_code": r.revision_code,
                           "is_current": r.is_current, "notes": r.notes,
                           "effective_from": (r.effective_from.isoformat()
                                              if r.effective_from else None)}
                          for r in revisions]}


def checkpoint_version_out(cv: models.CheckpointVersion) -> dict:
    return {"id": cv.id, "checkpoint_id": cv.checkpoint_id,
            "code": cv.checkpoint.code if cv.checkpoint else "",
            "label": cv.label, "instruction": cv.instruction,
            "acceptance_criteria": cv.acceptance_criteria,
            "result_type": cv.result_type, "is_required": cv.is_required,
            "is_enabled": cv.is_enabled, "sort_order": cv.sort_order,
            "numeric_min": float(cv.numeric_min) if cv.numeric_min is not None else None,
            "numeric_max": float(cv.numeric_max) if cv.numeric_max is not None else None,
            "unit": cv.unit, "select_options": cv.select_options,
            "ng_values": cv.ng_values, "photo_required": cv.photo_required,
            "config": cv.config or {}}


def template_version_load_options():
    """Eager loads template_version_out needs: checkpoint_versions
    (selectin, no row multiplication) + each version's checkpoint.
    Without these, serializing one version lazy-loads 1 + N_checkpoint
    queries (21 for the seeded 20-checkpoint template)."""
    return (selectinload(models.InspectionTemplateVersion.checkpoint_versions)
            .joinedload(models.CheckpointVersion.checkpoint),)


def published_template_versions(db: Session, template_ids) -> dict:
    """Current PUBLISHED version per template in one query (+ selectin
    checkpoint loads), keyed by template_id; templates with no
    published version are absent. Highest version_number wins, matching
    resolve_template_version (the old per-template .first() had no
    ORDER BY, so duplicate PUBLISHED rows resolved by DB row order)."""
    ids = [t for t in dict.fromkeys(template_ids) if t is not None]
    if not ids:
        return {}
    rows = (db.query(models.InspectionTemplateVersion)
            .options(*template_version_load_options())
            .filter(models.InspectionTemplateVersion.template_id.in_(ids),
                    models.InspectionTemplateVersion.status == "PUBLISHED")
            .order_by(models.InspectionTemplateVersion.version_number.desc())
            .all())
    out: dict = {}
    for tv in rows:  # highest version first per template
        out.setdefault(tv.template_id, tv)
    return out


def template_version_out(tv: models.InspectionTemplateVersion) -> dict:
    return {"id": tv.id, "template_id": tv.template_id,
            "version_number": tv.version_number, "status": tv.status,
            "rule_set": tv.rule_set, "rule_set_version": tv.rule_set_version,
            "change_note": tv.change_note,
            "published_by": tv.published_by,
            "published_at": utc_iso(tv.published_at),
            "checkpoints": [checkpoint_version_out(cv) for cv in tv.checkpoint_versions]}


def prefetch_grade_photos(db: Session, grade_ids) -> None:
    """Batch-load active reference photos per grade into the session
    cache grade_out reads: one query instead of one per grade
    (/surface-grades, /sync/reference-data)."""
    cache = db.info.setdefault("_grade_photos", {})
    missing = [g for g in dict.fromkeys(grade_ids)
               if g is not None and g not in cache]
    if not missing:
        return
    for grade_id in missing:
        cache[grade_id] = []
    rows = (db.query(models.ReferencePhoto)
            .filter(models.ReferencePhoto.surface_grade_id.in_(missing),
                    models.ReferencePhoto.is_active.is_(True))
            .order_by(models.ReferencePhoto.created_at,
                      models.ReferencePhoto.id).all())
    for photo in rows:
        cache[photo.surface_grade_id].append(photo)


def grade_out(db: Session, g: models.SurfaceGrade) -> dict:
    photo_cache = db.info.get("_grade_photos", {})
    if g.id in photo_cache:
        photos = photo_cache[g.id]
    else:
        photos = (db.query(models.ReferencePhoto)
                  .filter_by(surface_grade_id=g.id, is_active=True)
                  .order_by(models.ReferencePhoto.created_at,
                            models.ReferencePhoto.id).all())
    return {"id": g.id, "code": g.code, "label": g.label, "description": g.description,
            "sort_order": g.sort_order, "is_active": g.is_active,
            # SEC-FPA-028: never expose the storage object_key; clients
            # fetch bytes via the authenticated download path instead.
            "reference_photos": [{"id": str(p.id),
                                  "download_url": (
                                      f"/api/v1/surface-grades/{g.id}"
                                      f"/reference-photos/{p.id}"),
                                  "caption": p.caption, "content_type": p.content_type,
                                  "part_id": str(p.part_id) if p.part_id else None,
                                  "area_id": str(p.area_id) if p.area_id else None}
                                 for p in photos]}


_COUNT_MODELS = (("checkpoint_count", models.InspectionCheckpoint),
                 ("barcode_count", models.InspectionBarcode),
                 ("photo_count", models.InspectionPhoto),
                 ("review_count", models.QualityReview))


def prefetch_inspection_counts(db: Session, inspection_ids) -> None:
    """Batch-load nested-array counts for a page of inspections into the
    session cache inspection_out(detail=False) reads: 4 grouped queries
    for the whole page instead of joinedloading the collections (which
    multiplies rows) or 4 count queries per row (N+1). List/queue
    callers prefetch their page; a cache miss falls back to the same
    grouped queries for that single inspection."""
    ids = [i for i in dict.fromkeys(inspection_ids) if i is not None]
    if not ids:
        return
    cache = db.info.setdefault("_inspection_counts", {})
    missing = [i for i in ids if i not in cache]
    if not missing:
        return
    for i in missing:
        cache[i] = {key: 0 for key, _ in _COUNT_MODELS}
    for key, model in _COUNT_MODELS:
        rows = (db.query(model.inspection_id, func.count(model.id))
                .filter(model.inspection_id.in_(missing))
                .group_by(model.inspection_id).all())
        for inspection_id, n in rows:
            cache[inspection_id][key] = int(n)


def prefetch_inspection_details(db: Session, inspection_ids) -> None:
    """Batch-load the two per-inspection queries inspection_out
    (detail=True) runs — quality reviews + gauge usages — for a page
    of inspections (barcode-lookup returns detail for up to 100 rows:
    was 200 queries). Cached in db.info like the counts prefetch;
    a cache miss in inspection_out falls back to the single queries."""
    from .gauge_models import GaugeUsage
    ids = [i for i in dict.fromkeys(inspection_ids) if i is not None]
    if not ids:
        return
    reviews_cache = db.info.setdefault("_inspection_reviews", {})
    gauge_cache = db.info.setdefault("_inspection_gauge_usages", {})
    missing = [i for i in ids if i not in reviews_cache]
    if not missing:
        return
    for i in missing:
        reviews_cache[i] = []
        gauge_cache[i] = []
    for review in (db.query(models.QualityReview)
                   .filter(models.QualityReview.inspection_id.in_(missing))
                   .order_by(models.QualityReview.created_at).all()):
        reviews_cache[review.inspection_id].append(review)
    for usage in (db.query(GaugeUsage)
                  .filter(GaugeUsage.inspection_id.in_(missing)).all()):
        gauge_cache[usage.inspection_id].append(usage)


def inspection_out(db: Session, insp: models.Inspection, detail: bool = True) -> dict:
    out = {"id": insp.id, "inspection_number": insp.inspection_number,
           "status": insp.status, "version": insp.version,
           "revision_number": insp.revision_number, "machine_id": insp.machine_id,
           "area_id": insp.area_id, "part_revision_id": insp.part_revision_id,
           "template_version_id": insp.template_version_id,
           "inspector_id": insp.inspector_id, "surface_grade_id": insp.surface_grade_id,
           "grade_note": insp.grade_note, "batch_lot": insp.batch_lot,
           "material_batch_id": getattr(insp, "material_batch_id", None),
           "internal_lot_code": None,
           "status_reasons": insp.status_reasons or [],
           "skill_warning": getattr(insp, "skill_warning", None),
           "submitted_at": utc_iso(insp.submitted_at),
           "valid_until": utc_iso(getattr(insp, "valid_until", None)),
           "inspection_kind": getattr(insp, "inspection_kind", None) or "FPA",
           "closed_at": utc_iso(insp.closed_at),
           "created_at": utc_iso(insp.created_at),
           "updated_at": utc_iso(insp.updated_at),
           "machine": {"id": str(insp.machine.id), "code": insp.machine.code,
                       "name": insp.machine.name} if insp.machine else None,
           "part": None, "inspector": None,
           "machine_name": insp.machine.name if insp.machine else None,
           "inspector_name": insp.inspector.full_name if insp.inspector else None,
           "area_name": insp.area.name if insp.area else None,
           # Additive: grade code/label so list/queue clients need not
           # resolve surface_grade_id against the grade master, and real
           # nested counts (the arrays themselves stay [] in list mode).
           "surface_grade": None, "grade_code": None, "grade_label": None,
           "checkpoint_count": 0, "barcode_count": 0,
           "photo_count": 0, "review_count": 0,
           "checkpoints": [], "barcodes": [], "photos": [], "reviews": [],
           "gauge_usages": []}
    if insp.surface_grade_id and insp.surface_grade:
        out["surface_grade"] = {"id": str(insp.surface_grade.id),
                                "code": insp.surface_grade.code,
                                "label": insp.surface_grade.label}
        out["grade_code"] = insp.surface_grade.code
        out["grade_label"] = insp.surface_grade.label
    if insp.part_revision and insp.part_revision.part:
        out["part"] = {"id": str(insp.part_revision.part.id),
                       "part_number": insp.part_revision.part.part_number,
                       "name": insp.part_revision.part.name,
                       "revision_code": insp.part_revision.revision_code,
                       "part_revision_id": str(insp.part_revision.id)}
    if insp.inspector:
        out["inspector"] = {"id": str(insp.inspector.id),
                            "full_name": insp.inspector.full_name,
                            "username": insp.inspector.username}
    if detail:
        results = sorted(insp.checkpoint_results,
                         key=lambda r: (r.snapshot or {}).get("sort_order", 99))
        # Gauge Calibration Tracker: usage + frozen validity snapshot per
        # checkpoint (empty for checkpoints measured without a gauge).
        from .gauge_models import GaugeUsage
        from .gauge_service import usage_out as _gauge_usage_out
        _gauge_cache = db.info.get("_inspection_gauge_usages", {})
        _usages = (_gauge_cache[insp.id] if insp.id in _gauge_cache else
                   db.query(GaugeUsage)
                   .filter_by(inspection_id=insp.id).all())
        _usage_by_cp = {u.inspection_checkpoint_id: u for u in _usages}
        out["gauge_usages"] = [_gauge_usage_out(u) for u in
                               _usage_by_cp.values()]
        out["checkpoints"] = [{
            "id": str(r.id), "checkpoint_id": str(r.checkpoint_id),
            "code": r.checkpoint.code if r.checkpoint else "",
            "label": (r.snapshot or {}).get("label"),
            "result_type": (r.snapshot or {}).get("result_type"),
            "is_required": (r.snapshot or {}).get("is_required"),
            "is_enabled": (r.snapshot or {}).get("is_enabled"),
            "sort_order": (r.snapshot or {}).get("sort_order"),
            "photo_required": (r.snapshot or {}).get("photo_required"),
            "result_value": r.result_value,
            "numeric_value": float(r.numeric_value) if r.numeric_value is not None else None,
            "verdict": r.verdict, "remark": r.remark, "snapshot": r.snapshot or {},
            "gauge": (_gauge_usage_out(_usage_by_cp[r.id])
                      if r.id in _usage_by_cp else None),
        } for r in results]
        out["barcodes"] = [{
            "id": str(b.id), "barcode_type": b.barcode_type, "value": b.value,
            "normalized_value": b.normalized_value, "scan_source": b.scan_source,
            "manual_reason": b.manual_reason,
            "validation_status": b.validation_status,
            "scanned_at": utc_iso(b.scanned_at),
        } for b in insp.barcodes]
        out["photos"] = [{
            "id": str(p.id), "checkpoint_id": str(p.checkpoint_id) if p.checkpoint_id else None,
            "photo_type": p.photo_type, "content_type": p.content_type,
            "size_bytes": p.size_bytes, "sha256": p.sha256,
            "upload_status": p.upload_status, "caption": p.caption,
        } for p in insp.photos]
        _reviews_cache = db.info.get("_inspection_reviews", {})
        reviews = (_reviews_cache[insp.id]
                   if insp.id in _reviews_cache else
                   db.query(models.QualityReview)
                   .filter_by(inspection_id=insp.id)
                   .order_by(models.QualityReview.created_at).all())
        out["reviews"] = [{
            "id": str(r.id), "reviewer_id": str(r.reviewer_id), "action": r.action,
            "from_status": r.from_status, "to_status": r.to_status,
            "reason_code": r.reason_code, "comment": r.comment,
            "created_at": utc_iso(r.created_at),
        } for r in reviews]
        out["checkpoint_count"] = len(out["checkpoints"])
        out["barcode_count"] = len(out["barcodes"])
        out["photo_count"] = len(out["photos"])
        out["review_count"] = len(out["reviews"])
    else:
        # List/queue mode: arrays stay [] (payload size), counts are
        # real. Callers prefetch the page (4 grouped queries total);
        # this also covers a lone detail=False call.
        prefetch_inspection_counts(db, [insp.id])
        out.update(db.info["_inspection_counts"][insp.id])
    return out


def resolve_template_version(db: Session, machine: models.Machine,
                             part_id=None) -> models.InspectionTemplateVersion | None:
    """Precedence part+area > part > area > global (LLD §4.3).

    E2E flow 1 (inspector happy path on the seeded DEMO dataset): the
    demo seed leaves two global templates — GLOBAL-FPA (disabled
    [QE TO CONFIGURE] placeholders, rules unconfigured) and DEMO-FPA
    (20 enabled DEMO/UNAPPROVED checkpoints). The old tie-break was
    unspecified DB row order, so a live inspector inspection silently
    resolved to the disabled placeholders and could never reach
    APPROVED (always UNDER_REVIEW / RULES_NOT_CONFIGURED), unlike the
    seeded demo inspections. Outside production DEMO-FPA therefore
    wins its precedence tier; in production it is never eligible, so
    synthetic checkpoints can never drive a production inspection.
    Remaining ties break deterministically by template code."""
    production = Settings().is_production
    templates = (db.query(models.InspectionTemplate)
                 .filter(models.InspectionTemplate.is_active.is_(True)).all())
    if production:
        templates = [t for t in templates if t.code != "DEMO-FPA"]
    def score(t):
        if part_id and t.part_id == part_id and t.area_id == machine.area_id:
            return 4
        if part_id and t.part_id == part_id and t.area_id is None:
            return 3
        if t.part_id is None and t.area_id == machine.area_id:
            return 2
        if t.part_id is None and t.area_id is None:
            return 1
        return 0
    ranked = sorted(
        [t for t in templates if score(t) > 0],
        key=lambda t: (-score(t), 0 if t.code == "DEMO-FPA" else 1, t.code))
    for t in ranked:
        tv = (db.query(models.InspectionTemplateVersion)
              .filter_by(template_id=t.id, status="PUBLISHED")
              .order_by(models.InspectionTemplateVersion.version_number.desc())
              .first())
        if tv:
            return tv
    return None


def get_setting(db: Session, key: str, default=None):
    row = db.query(models.ApplicationSetting).filter_by(key=key).first()
    return row.value if row else default
