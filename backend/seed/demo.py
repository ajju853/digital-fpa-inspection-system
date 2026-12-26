"""Realistic synthetic DEMO dataset generator (Ajju master prompt).

Safety: synthetic data only, clearly labelled DEMO/UNAPPROVED where it
touches quality content; refuses production/unidentified databases;
idempotent (re-running tops up to target, never deletes); deterministic
fixed random seed; statuses computed by the real backend status engine —
never hand-assigned to make numbers look nice.

Usage:
  DATABASE_URL=sqlite:///./demo.db python -m seed.demo --inspections 5000 --confirm-demo
"""
import argparse
import hashlib
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models
from app.database import Base
from app.security import hash_password
from app.seed import seed as base_seed
from app.services import calculate_status, inputs_hash

RNG_SEED = 20261226
DEMO_PASSWORD = "Demo@12345"  # synthetic test credential, demo DB only
PART_DESCRIPTIONS = [
    "Injection Moulded Housing", "Plastic Cover Assembly", "Mounting Bracket",
    "Cable Protection Sleeve", "Firewall Panel", "Interior Trim Panel",
    "Connector Housing", "Sensor Mount", "Air Duct Cover", "Bracket Assembly",
]
FIRST = ["Aarav", "Vihaan", "Ananya", "Diya", "Kabir", "Meera", "Rohan", "Sneha",
         "Arjun", "Priya", "Kiran", "Neha", "Rahul", "Pooja", "Vikram", "Kavita",
         "Sanjay", "Divya", "Manoj", "Rekha", "Nikhil", "Shreya", "Amit", "Ritu",
         "Kunal", "Anjali", "Deepak", "Mansi", "Varun", "Isha", "Harsh"]
LAST = ["Patil", "Sharma", "Deshmukh", "Joshi", "Kulkarni", "Nair", "Iyer",
        "Gupta", "Rao", "Menon", "Chavan", "Pawar", "Kadam", "More", "Shinde"]

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")

DEMO_RULE_SET = {
    "ng_policy": "REJECT",
    "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
    "barcode_policy": {"invalid_format": "BLOCK", "duplicate": "WARN"},
    "required_photo_policy": "BLOCK",
    "auto_close_approved": False,
    "rules_configured": True,
    "_demo": "DEMO/UNAPPROVED synthetic rules for data testing only",
}


def assert_safe_database(url: str):
    lowered = url.lower()
    if "prod" in lowered or "production" in lowered:
        raise SystemExit("ABORT: DATABASE_URL looks like production. Demo seed refused.")
    if not (lowered.startswith("sqlite") or "localhost" in lowered
            or "127.0.0.1" in lowered or os.getenv("ALLOW_DEMO_SEED") == "1"):
        raise SystemExit(
            "ABORT: unidentified/non-local database. Set ALLOW_DEMO_SEED=1 only "
            "for a confirmed demo/staging database.")


def ensure_users(db, rng):
    roles = {r.code: r for r in db.query(models.Role).all()}
    plan = [("INSPECTOR", 20, "insp"), ("QUALITY_ENGINEER", 6, "qe"),
            ("QUALITY_MANAGER", 3, "qm"), ("ADMINISTRATOR", 2, "admin")]
    users = {}
    idx = 0
    for role_code, count, prefix in plan:
        users[role_code] = []
        for i in range(1, count + 1):
            username = f"demo.{prefix}{i:02d}"
            user = db.query(models.User).filter_by(username=username).first()
            if not user:
                name = f"{FIRST[idx % len(FIRST)]} {LAST[(idx * 7) % len(LAST)]}"
                user = models.User(
                    username=username, full_name=f"{name} (DEMO)",
                    email=f"{username}@example.com",
                    employee_id=f"DEMO-{prefix.upper()}-{i:03d}",
                    password_hash=hash_password(DEMO_PASSWORD),
                    must_change_password=False,
                    last_login_at=datetime.now(timezone.utc) - timedelta(
                        hours=rng.randint(1, 240)))
                user.roles = [roles[role_code]]
                db.add(user)
                db.flush()
            users[role_code].append(user)
            idx += 1
    return users


def ensure_parts(db, rng, count=100):
    revisions = []
    for i in range(1, count + 1):
        part_number = f"DEMO-PN-{i:04d}"
        part = db.query(models.Part).filter_by(part_number=part_number).first()
        if not part:
            part = models.Part(
                part_number=part_number,
                name=f"{PART_DESCRIPTIONS[i % len(PART_DESCRIPTIONS)]} (DEMO)",
                description="Synthetic demo part — not a real specification")
            db.add(part)
            db.flush()
            db.add(models.PartRevision(part_id=part.id, revision_code="A",
                                       is_current=True))
            db.flush()
        rev = (db.query(models.PartRevision)
               .filter_by(part_id=part.id, is_current=True).first())
        revisions.append(rev)
    return revisions


def ensure_demo_template(db):
    """Separate DEMO template with 20 synthetic checkpoints, clearly
    labelled DEMO/UNAPPROVED — never the official standard, never replaces
    the global QE-configurable template."""
    template = db.query(models.InspectionTemplate).filter_by(code="DEMO-FPA").first()
    if template:
        tv = (db.query(models.InspectionTemplateVersion)
              .filter_by(template_id=template.id, status="PUBLISHED").first())
        return tv
    template = models.InspectionTemplate(
        code="DEMO-FPA", name="DEMO Template (UNAPPROVED synthetic)",
        description="Synthetic checkpoints for data testing only")
    db.add(template)
    db.flush()
    tv = models.InspectionTemplateVersion(
        template_id=template.id, version_number=1, status="PUBLISHED",
        rule_set=dict(DEMO_RULE_SET), rule_set_version=1,
        change_note="DEMO/UNAPPROVED")
    db.add(tv)
    db.flush()
    checkpoints = db.query(models.Checkpoint).order_by(models.Checkpoint.code).all()
    for i, cp in enumerate(checkpoints, start=1):
        db.add(models.CheckpointVersion(
            checkpoint_id=cp.id, template_version_id=tv.id,
            label=f"DEMO Checkpoint {cp.code} [UNAPPROVED]",
            instruction="Synthetic demo instruction",
            acceptance_criteria="Synthetic demo criteria — not an official standard",
            result_type="PASS_FAIL", is_required=(i <= 18), is_enabled=True,
            sort_order=i, ng_values=["NG"], photo_required=False, config={}))
    db.flush()
    return tv


def snapshot_of(cv):
    return {"label": cv.label, "result_type": cv.result_type,
            "is_required": cv.is_required, "is_enabled": cv.is_enabled,
            "sort_order": cv.sort_order, "ng_values": cv.ng_values,
            "numeric_min": None, "numeric_max": None,
            "photo_required": cv.photo_required, "config": {}}


def generate(db, target_inspections=5000, storage_dir="./storage-demo"):
    rng = random.Random(RNG_SEED)
    base_seed(db, demo_users=False)
    users = ensure_users(db, rng)
    revisions = ensure_parts(db, rng)
    tv = ensure_demo_template(db)
    machines = db.query(models.Machine).order_by(models.Machine.code).all()
    grades = {g.code: g for g in db.query(models.SurfaceGrade).all()}
    cp_versions = sorted(tv.checkpoint_versions, key=lambda c: c.sort_order)
    inspectors = users["INSPECTOR"]
    qes = users["QUALITY_ENGINEER"]

    existing = (db.query(models.Inspection)
                .filter(models.Inspection.template_version_id == tv.id).count())
    to_create = max(0, target_inspections - existing)
    # Non-uniform machine weights + per-machine NG propensity (realistic skew)
    weights = [rng.uniform(0.4, 2.4) for _ in machines]
    ng_propensity = {m.id: rng.uniform(0.02, 0.30) for m in machines}
    now = datetime.now(timezone.utc)
    created = 0
    status_counts: dict[str, int] = {}

    for n in range(existing, existing + to_create):
        machine = rng.choices(machines, weights=weights)[0]
        inspector = rng.choice(inspectors)
        revision = rng.choice(revisions)
        created_at = now - timedelta(days=rng.uniform(0, 365),
                                     hours=rng.uniform(0, 23))
        roll = rng.random()
        # Scenario selection drives INPUTS; status comes from the engine.
        if roll < 0.05:
            scenario = "DRAFT"
        elif roll < 0.13:
            scenario = "PENDING"
        elif roll < 0.20:
            scenario = "REVIEW"       # grade B -> UNDER_REVIEW
        elif roll < 0.35:
            scenario = "NG"           # -> REJECTED (machine propensity flavor)
        else:
            scenario = "OK"           # -> APPROVED

        grade_code = "B" if scenario == "REVIEW" else rng.choices(
            ["A", "B", "C"], weights=[0.85, 0.12, 0.03])[0] if scenario == "NG" else "A"
        insp = models.Inspection(
            machine_id=machine.id, area_id=machine.area_id,
            part_revision_id=revision.id, template_version_id=tv.id,
            inspector_id=inspector.id, status="DRAFT",
            surface_grade_id=grades[grade_code].id,
            batch_lot=f"DEMO-LOT-{rng.randint(1000, 9999)}",
            client_created_at=created_at, created_at=created_at,
            updated_at=created_at)
        db.add(insp)
        db.flush()

        ng_codes = set()
        if scenario == "NG":
            k = 1 if rng.random() < 0.7 else rng.randint(2, 4)
            ng_codes = set(rng.sample([c.checkpoint.code for c in cp_versions[:18]], k))
        cp_inputs = []
        for cv in cp_versions:
            code = cv.checkpoint.code
            if scenario in ("DRAFT", "PENDING") and rng.random() < 0.4:
                result = None
            elif code in ng_codes:
                result = "NG"
            elif not cv.is_required and rng.random() < 0.3:
                result = None  # optional skipped
            else:
                result = "OK"
            snap = snapshot_of(cv)
            db.add(models.InspectionCheckpoint(
                inspection_id=insp.id, checkpoint_id=cv.checkpoint_id,
                checkpoint_version_id=cv.id, snapshot=snap,
                result_value=result, verdict="UNSET",
                remark="DEMO NG remark" if result == "NG" else None,
                created_at=created_at, updated_at=created_at))
            cp_inputs.append({"code": code, "snapshot": snap,
                              "result_value": result, "numeric_value": None})

        barcode_inputs = []
        types = ["INTERNAL", "EXTERNAL", "BIN_CARD"]
        if scenario == "PENDING" and rng.random() < 0.5:
            types = types[:2]  # missing bin card -> incomplete
        for btype in types:
            value = f"DEMO-{btype[:3]}-{n:06d}"
            db.add(models.InspectionBarcode(
                inspection_id=insp.id, barcode_type=btype, value=value,
                normalized_value=value, scan_source="SCAN",
                scanned_by=inspector.id, scanned_at=created_at,
                validation_status="VALID", validated_at=created_at,
                created_at=created_at, updated_at=created_at))
            barcode_inputs.append({"barcode_type": btype,
                                   "normalized_value": value,
                                   "validation_status": "VALID"})

        # Photo evidence for a subset (real synthetic file in demo storage)
        if scenario in ("OK", "NG", "REVIEW") and rng.random() < 0.35:
            object_key = f"demo/inspections/{insp.id}/surface.png"
            path = os.path.join(storage_dir, object_key)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(PNG_1PX)
            db.add(models.InspectionPhoto(
                inspection_id=insp.id, photo_type="SURFACE",
                object_key=object_key, content_type="image/png",
                size_bytes=len(PNG_1PX),
                sha256=hashlib.sha256(PNG_1PX).hexdigest(),
                upload_status="READY", caption="DEMO synthetic photo",
                captured_at=created_at, finalized_at=created_at,
                uploaded_by=inspector.id,
                created_at=created_at, updated_at=created_at))

        if scenario == "DRAFT":
            insp.status = "DRAFT"
        elif scenario == "PENDING":
            insp.status = "PENDING"  # incomplete submission awaiting completion
        else:
            result = calculate_status(cp_inputs, barcode_inputs, grade_code,
                                      DEMO_RULE_SET, required_photos_ready=True)
            assert result["status"], f"engine incomplete for {scenario}: {result['missing']}"
            insp.status = result["status"]
            insp.status_reasons = result["reasons"]
            insp.rule_set_version = 1
            insp.status_inputs_hash = inputs_hash(cp_inputs, barcode_inputs,
                                                  grade_code, 1)
            insp.submitted_at = created_at + timedelta(minutes=rng.randint(5, 90))
            insp.inspection_number = f"FPA-DEMO-{n + 1:06d}"
            for row in insp.checkpoint_results:
                row.verdict = result["verdicts"].get(row.checkpoint.code, "UNSET")
            # Reviews + notifications for review/rejected subset
            if insp.status in ("UNDER_REVIEW", "REJECTED") and rng.random() < 0.6:
                reviewer = rng.choice(qes)
                action = rng.choice(["APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION"])
                to_status = {"APPROVE": "APPROVED", "REJECT_CONFIRM": "REJECTED",
                             "REQUEST_REVISION": insp.status}[action]
                db.add(models.QualityReview(
                    inspection_id=insp.id, reviewer_id=reviewer.id, action=action,
                    from_status=insp.status, to_status=to_status,
                    reason_code="DEMO", comment="DEMO synthetic review",
                    created_at=insp.submitted_at + timedelta(hours=rng.randint(1, 48))))
                if action != "REQUEST_REVISION":
                    insp.status = to_status
                db.add(models.Notification(
                    user_id=inspector.id, type="REVIEW_UPDATED",
                    title=f"DEMO FPA {insp.inspection_number} reviewed",
                    body="Synthetic demo notification",
                    entity_type="inspection", entity_id=insp.id,
                    dedupe_key=f"demo-review:{insp.id}", push_status="SENT_SANDBOX",
                    created_at=insp.submitted_at))
        status_counts[insp.status] = status_counts.get(insp.status, 0) + 1
        created += 1
        if created % 500 == 0:
            db.commit()
    db.commit()
    return {"created": created, "existing_before": existing,
            "status_counts_created": status_counts,
            "users": {k: len(v) for k, v in users.items()},
            "parts": len(revisions), "machines": len(machines)}


def main():
    parser = argparse.ArgumentParser(description="Seed DEMO synthetic dataset")
    parser.add_argument("--inspections", type=int, default=5000)
    parser.add_argument("--confirm-demo", action="store_true",
                        help="required: confirms this is a demo/test database")
    args = parser.parse_args()
    if not args.confirm_demo:
        raise SystemExit("Refusing: pass --confirm-demo for an isolated demo/test DB.")
    url = os.getenv("DATABASE_URL", "sqlite:///./demo.db")
    assert_safe_database(url)
    print(f"Seeding DEMO dataset into {url.split('@')[-1]} ...")
    engine = create_engine(url)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    summary = generate(db, target_inspections=args.inspections,
                       storage_dir=os.getenv("STORAGE_DIR", "./storage-demo"))
    print("DEMO seed summary:", summary)


if __name__ == "__main__":
    main()
