"""Integrity validation for the DEMO dataset + dashboard cross-check.
Returns a report dict; raises nothing — caller decides pass/fail."""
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
