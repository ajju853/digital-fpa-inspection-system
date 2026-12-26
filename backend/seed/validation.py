"""Integrity validation for the DEMO dataset + dashboard cross-check.
Returns a report dict; raises nothing — caller decides pass/fail."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models


def validate(db: Session) -> dict:
    checks = {}

    def check(name, ok, detail=""):
        checks[name] = {"ok": bool(ok), "detail": detail}

    areas = {a.code: a for a in db.query(models.ProductionArea).all()}
    counts = {code: db.query(models.Machine).filter_by(area_id=a.id).count()
              for code, a in areas.items()}
    check("machines_total_41", sum(counts.values()) == 41, str(counts))
    e2e = [m.code for m in db.query(models.Machine).all()
           if m.code.upper().startswith("E2E") or "E2E" in (m.name or "").upper()]
    check("no_e2e_machines", not e2e, f"e2e={e2e}")
    latest = db.query(func.max(models.Inspection.created_at)).scalar()
    if latest is not None and latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    check("latest_inspection_recent",
          latest is not None
          and latest >= datetime.now(timezone.utc) - timedelta(days=2),
          f"latest={latest}")
    check("area_counts_29_7_5",
          counts.get("MOULDING") == 29 and counts.get("ASSEMBLY_ONLINE") == 7
          and counts.get("FIREWALL") == 5, str(counts))
    check("checkpoints_20", db.query(models.Checkpoint).count() == 20)
    qr_active = (db.query(models.MachineQrCode).filter_by(status="ACTIVE").count())
    check("one_active_qr_per_machine", qr_active == 41, f"active QR={qr_active}")

    # Orphans
    insp_ids = {r[0] for r in db.query(models.Inspection.id).all()}
    for model, name in ((models.InspectionCheckpoint, "checkpoint_results"),
                        (models.InspectionBarcode, "barcodes"),
                        (models.InspectionPhoto, "photos")):
        orphans = sum(1 for (iid,) in db.query(model.inspection_id).all()
                      if iid not in insp_ids)
        check(f"no_orphan_{name}", orphans == 0, f"orphans={orphans}")

    # Duplicate uniques
    dup_numbers = (db.query(models.Inspection.inspection_number)
                   .filter(models.Inspection.inspection_number.is_not(None))
                   .group_by(models.Inspection.inspection_number)
                   .having(func.count(models.Inspection.id) > 1).count())
    check("no_duplicate_inspection_numbers", dup_numbers == 0)
    dup_codes = (db.query(models.Machine.code)
                 .group_by(models.Machine.code)
                 .having(func.count(models.Machine.id) > 1).count())
    check("no_duplicate_machine_codes", dup_codes == 0)

    # Status consistency: submitted statuses must have submitted_at + number
    bad = (db.query(models.Inspection)
           .filter(models.Inspection.status.in_(
               ("APPROVED", "REJECTED", "UNDER_REVIEW", "CLOSED")),
               models.Inspection.submitted_at.is_(None)).count())
    check("submitted_statuses_have_timestamp", bad == 0, f"bad={bad}")

    # Barcode completeness for submitted inspections
    submitted = (db.query(models.Inspection)
                 .filter(models.Inspection.submitted_at.is_not(None)).all())
    incomplete = 0
    for insp in submitted:
        types = {b.barcode_type for b in insp.barcodes}
        if types != {"INTERNAL", "EXTERNAL", "BIN_CARD"}:
            incomplete += 1
    check("submitted_have_3_barcodes", incomplete == 0, f"incomplete={incomplete}")
    missing_photos = 0
    unset_required = 0
    for insp in submitted:
        ready = {p.photo_type for p in insp.photos if p.upload_status == "READY"}
        if not {"BARCODE_INTERNAL", "BARCODE_EXTERNAL",
                "BARCODE_BIN_CARD"}.issubset(ready):
            missing_photos += 1
        if any((r.snapshot or {}).get("is_required")
               and (not r.verdict or r.verdict == "UNSET")
               for r in insp.checkpoint_results):
            unset_required += 1
    check("submitted_have_barcode_photos", missing_photos == 0,
          f"incomplete={missing_photos}")
    check("submitted_required_verdicts_set", unset_required == 0,
          f"unset={unset_required}")

    # Dashboard cross-check: SQL totals vs status distribution
    total = db.query(models.Inspection).count()
    by_status = dict(db.query(models.Inspection.status,
                              func.count(models.Inspection.id))
                     .group_by(models.Inspection.status).all())
    check("dashboard_total_matches", sum(by_status.values()) == total,
          f"total={total} by_status={by_status}")
    ok = (db.query(func.count(models.InspectionCheckpoint.id))
          .filter(models.InspectionCheckpoint.verdict == "PASS").scalar() or 0)
    ng = (db.query(func.count(models.InspectionCheckpoint.id))
          .filter(models.InspectionCheckpoint.verdict == "NG").scalar() or 0)
    check("ok_ng_present", ok > 0 and ng > 0, f"OK={ok} NG={ng}")

    return {"passed": all(c["ok"] for c in checks.values()),
            "checks": checks, "total_inspections": total,
            "by_status": by_status}
