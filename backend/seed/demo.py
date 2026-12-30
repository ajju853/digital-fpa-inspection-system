"""Realistic synthetic DEMO dataset generator (Ajju master prompt).

Safety: synthetic data only, clearly labelled DEMO/UNAPPROVED where it
touches quality content; refuses production/unidentified databases;
idempotent (re-running tops up to target, never deletes; a stale demo DB
whose latest inspection is >2 days old gets a recent-dates top-up so the
30-day trend never goes stale); deterministic fixed random seed with
dates relative to the seed moment (~70% stratified over the last 35 days
ending today, ~30% over the previous ~11 months); only the 41 seeded
machines (29/7/5) are used — E2E/test machines in a reused DB are never
seeded onto; statuses computed by the real backend status engine —
never hand-assigned to make numbers look nice.

Usage:
  DATABASE_URL=sqlite:///./demo.db python -m seed.demo --inspections 5000 --confirm-demo

Schema: the demo database is brought to the Alembic head programmatically
(real migrations, no metadata.create_all drift). --allow-create-all is an
explicit escape hatch for a throwaway demo DB only, still behind
--confirm-demo + assert_safe_database, and refused when APP_ENV is
production.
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
from app.services import calculate_status, evaluate_checkpoint, inputs_hash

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
    if lowered.startswith("sqlite"):
        # A local sqlite URL is not automatically safe: the real
        # backend/fpa.db is one. Refuse any spelling that resolves
        # to it (relative to CWD or to backend/), symlink included.
        from pathlib import Path
        backend_dir = Path(__file__).resolve().parent.parent
        real_db = (backend_dir / "fpa.db").resolve()
        rest = url[len("sqlite:"):].split("?", 1)[0]
        if rest.startswith("///"):
            rest = rest[3:]
        elif rest.startswith("//"):
            rest = rest[2:]
        if rest and rest != ":memory:":
            path = Path(rest)
            candidates = [path.resolve()] if path.is_absolute() else [
                (Path.cwd() / path).resolve(),
                (backend_dir / path).resolve()]
            if real_db in candidates:
                raise SystemExit(
                    "ABORT: DATABASE_URL points at the real backend/fpa.db. "
                    "Demo seed refused; use an isolated demo database.")
        return
    # Hostname must actually be local; a substring check would accept
    # e.g. postgres://localhost.attacker.example/fpa.
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    if not (host in ("localhost", "127.0.0.1", "::1")
            or os.getenv("ALLOW_DEMO_SEED") == "1"):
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
        # Repair pre-fix DBs where the base seed added a second current
        # revision ("Rev A") next to this generator's "A": exactly one
        # current revision per DEMO part, earliest wins.
        currents = (db.query(models.PartRevision)
                    .filter_by(part_id=part.id, is_current=True)
                    .order_by(models.PartRevision.created_at).all())
        for extra in currents[1:]:
            extra.is_current = False
        if not currents:
            rev = models.PartRevision(part_id=part.id, revision_code="A",
                                      is_current=True)
            db.add(rev)
            currents = [rev]
        db.flush()
        revisions.append(currents[0])
    return revisions


def ensure_demo_template(db):
    """Separate DEMO template with 20 synthetic checkpoints, clearly
    labelled DEMO/UNAPPROVED — never the official standard, never replaces
    the global QE-configurable template."""
    template = db.query(models.InspectionTemplate).filter_by(code="DEMO-FPA").first()
    if template:
        tv = (db.query(models.InspectionTemplateVersion)
              .filter_by(template_id=template.id, status="PUBLISHED").first())
        # Re-seed repair: all 20 demo checkpoints required+enabled, same
        # mandatory gate as production templates.
        if tv:
            for cv in tv.checkpoint_versions:
                cv.is_required = True
                cv.is_enabled = True
            db.flush()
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
            result_type="PASS_FAIL", is_required=True, is_enabled=True,
            sort_order=i, ng_values=["NG"], photo_required=False, config={}))
    db.flush()
    return tv


def snapshot_of(cv):
    return {"label": cv.label, "result_type": cv.result_type,
            "is_required": cv.is_required, "is_enabled": cv.is_enabled,
            "sort_order": cv.sort_order, "ng_values": cv.ng_values,
            "numeric_min": None, "numeric_max": None,
            "photo_required": cv.photo_required, "config": {}}


SEEDED_MACHINE_CODES = (
    [f"MLD-{i:02d}" for i in range(1, 30)]
    + [f"ASM-{i:02d}" for i in range(1, 8)]
    + [f"FWL-{i:02d}" for i in range(1, 6)])
RECENT_DAYS = 35


def generate(db, target_inspections=5000, storage_dir="./storage-demo", now=None):
    rng = random.Random(RNG_SEED)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    base_seed(db, demo_users=False)
    users = ensure_users(db, rng)
    revisions = ensure_parts(db, rng)
    tv = ensure_demo_template(db)
    # Only the 41 seeded machines (29/7/5): never seed onto E2E/test
    # machines left in a reused demo DB by e2e journeys.
    machines = (db.query(models.Machine)
                .filter(models.Machine.code.in_(SEEDED_MACHINE_CODES))
                .order_by(models.Machine.code).all())
    grades = {g.code: g for g in db.query(models.SurfaceGrade).all()}
    cp_versions = sorted(tv.checkpoint_versions, key=lambda c: c.sort_order)
    inspectors = users["INSPECTOR"]
    qes = users["QUALITY_ENGINEER"]

    # Repair pass: generate() called through the app SessionLocal
    # (autoflush=False) used to leave submitted demo checkpoints at
    # verdict=UNSET (relationship lazy-load saw no unflushed rows), so
    # dashboard OK/NG + NG pareto undercounted the demo dataset.
    # Recompute verdicts for already-seeded submitted demo rows only.
    verdicts_repaired = 0
    stale = (db.query(models.InspectionCheckpoint)
             .join(models.Inspection,
                   models.Inspection.id
                   == models.InspectionCheckpoint.inspection_id)
             .filter(models.Inspection.template_version_id == tv.id,
                     models.Inspection.submitted_at.isnot(None),
                     models.InspectionCheckpoint.verdict == "UNSET",
                     models.InspectionCheckpoint.result_value.isnot(None))
             .all())
    for row in stale:
        verdict = evaluate_checkpoint(row.snapshot or {}, row.result_value,
                                      row.numeric_value)
        if verdict != "UNSET":
            row.verdict = verdict
            verdicts_repaired += 1
    if verdicts_repaired:
        db.commit()
    existing = (db.query(models.Inspection)
                .filter(models.Inspection.template_version_id == tv.id).count())
    to_create = max(0, target_inspections - existing)
    freshness_topup = False
    if to_create == 0 and existing:
        # A reused demo DB must not go stale: if the latest demo
        # inspection is older than 2 days, add a recent-dates batch
        # (never deletes/rewrites history) so the 30-day trend is current.
        from sqlalchemy import func as _func
        latest = (db.query(_func.max(models.Inspection.created_at))
                  .filter(models.Inspection.template_version_id == tv.id)
                  .scalar())
        if latest is not None:
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=timezone.utc)
            if latest < now - timedelta(days=2):
                to_create = RECENT_DAYS * 10
                freshness_topup = True
    # Non-uniform machine weights + per-machine NG propensity (realistic skew)
    weights = [rng.uniform(0.4, 2.4) for _ in machines]
    ng_propensity = {m.id: rng.uniform(0.02, 0.30) for m in machines}
    created = 0
    recent_counter = 0
    status_counts: dict[str, int] = {}

    for n in range(existing, existing + to_create):
        machine = rng.choices(machines, weights=weights)[0]
        inspector = rng.choice(inspectors)
        revision = rng.choice(revisions)
        # Dates relative to seed moment: ~70% stratified day-by-day over
        # the last RECENT_DAYS days (every recent day covered, newest
        # today), ~30% spread over the previous ~11 months for history.
        if freshness_topup or n % 10 < 7:
            day_offset = recent_counter % RECENT_DAYS
            recent_counter += 1
            created_at = now - timedelta(days=day_offset,
                                         hours=rng.uniform(0, 12))
            if created == 0:
                created_at = now - timedelta(hours=1)
        else:
            created_at = now - timedelta(days=rng.uniform(RECENT_DAYS, 365),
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
            ng_codes = set(rng.sample([c.checkpoint.code for c in cp_versions], k))
        cp_inputs = []
        cp_rows = []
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
            cp_row = models.InspectionCheckpoint(
                inspection_id=insp.id, checkpoint_id=cv.checkpoint_id,
                checkpoint_version_id=cv.id, snapshot=snap,
                result_value=result, verdict="UNSET",
                remark="DEMO NG remark" if result == "NG" else None,
                created_at=created_at, updated_at=created_at)
            db.add(cp_row)
            cp_rows.append((code, cp_row))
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

        # Mandatory barcode evidence: submitted scenarios carry READY
        # INTERNAL/EXTERNAL/BIN_CARD barcode photos (same gate as the
        # real submit/approve paths), sharing one synthetic demo file.
        if scenario in ("OK", "NG", "REVIEW"):
            shared = os.path.join(storage_dir, "demo/barcode-evidence.png")
            if not os.path.exists(shared):
                os.makedirs(os.path.dirname(shared), exist_ok=True)
                with open(shared, "wb") as fh:
                    fh.write(PNG_1PX)
            for btype in ("INTERNAL", "EXTERNAL", "BIN_CARD"):
                # object_key is unique per photo row; hardlink the shared
                # synthetic file instead of writing thousands of copies.
                object_key = (f"demo/inspections/{insp.id}/"
                              f"barcode-{btype.lower()}.png")
                path = os.path.join(storage_dir, object_key)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if not os.path.exists(path):
                    try:
                        os.link(shared, path)
                    except OSError:
                        with open(path, "wb") as fh:
                            fh.write(PNG_1PX)
                db.add(models.InspectionPhoto(
                    inspection_id=insp.id, photo_type=f"BARCODE_{btype}",
                    object_key=object_key, content_type="image/png",
                    size_bytes=len(PNG_1PX),
                    sha256=hashlib.sha256(PNG_1PX).hexdigest(),
                    upload_status="READY",
                    caption=f"DEMO synthetic {btype} barcode photo",
                    captured_at=created_at, finalized_at=created_at,
                    uploaded_by=inspector.id,
                    created_at=created_at, updated_at=created_at))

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
            result = calculate_status(
                cp_inputs, barcode_inputs, grade_code, DEMO_RULE_SET,
                required_photos_ready=True,
                # Synthetic DEMO/UNAPPROVED dataset only (this generator
                # refuses production databases): demo checkpoints may
                # drive demo statuses, never production approvals.
                allow_unapproved_demo=True)
            assert result["status"], f"engine incomplete for {scenario}: {result['missing']}"
            insp.status = result["status"]
            insp.status_reasons = result["reasons"]
            insp.rule_set_version = 1
            insp.status_inputs_hash = inputs_hash(cp_inputs, barcode_inputs,
                                                  grade_code, 1)
            insp.submitted_at = created_at + timedelta(minutes=rng.randint(5, 90))
            insp.inspection_number = f"FPA-DEMO-{n + 1:06d}"
            # Set verdicts on the row objects directly: insp.checkpoint_results
            # lazy-loads from the DB and misses unflushed rows when the
            # caller's session has autoflush=False (app SessionLocal).
            for code, row in cp_rows:
                row.verdict = result["verdicts"].get(code, "UNSET")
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
    from sqlalchemy import func as _func
    latest = (db.query(_func.max(models.Inspection.created_at))
              .filter(models.Inspection.template_version_id == tv.id).scalar())
    return {"created": created, "existing_before": existing,
            "freshness_topup": freshness_topup,
            "latest_inspection_at": latest.isoformat() if latest else None,
            "status_counts_created": status_counts,
            "verdicts_repaired": verdicts_repaired,
            "users": {k: len(v) for k, v in users.items()},
            "parts": len(revisions), "machines": len(machines)}


def main():
    parser = argparse.ArgumentParser(description="Seed DEMO synthetic dataset")
    parser.add_argument("--inspections", type=int, default=5000)
    parser.add_argument("--confirm-demo", action="store_true",
                        help="required: confirms this is a demo/test database")
    parser.add_argument("--allow-create-all", action="store_true",
                        help="throwaway demo DB only: create tables from "
                             "SQLAlchemy metadata instead of running "
                             "Alembic migrations (still requires "
                             "--confirm-demo and a safe demo DATABASE_URL)")
    args = parser.parse_args()
    if not args.confirm_demo:
        raise SystemExit("Refusing: pass --confirm-demo for an isolated demo/test DB.")
    from app.config import Settings
    if Settings().is_production:
        raise SystemExit(
            "ABORT: APP_ENV is production. Demo seed refused regardless "
            "of DATABASE_URL.")
    url = os.getenv("DATABASE_URL", "sqlite:///./demo.db")
    assert_safe_database(url)
    print(f"Seeding DEMO dataset into {url.split('@')[-1]} ...")
    if args.allow_create_all:
        print("WARNING: --allow-create-all: creating schema from metadata, "
              "bypassing Alembic (demo DB only).")
        # Register every model module so create_all covers all tables,
        # not just the core ones generate() touches.
        from app import bulk_import_models, fpa_trigger_models  # noqa: F401
        from app import gauge_models, golden_sample_models  # noqa: F401
        from app import i18n_models  # noqa: F401
        from app.intelligence import models as _intelligence_models  # noqa: F401
        engine = create_engine(url)
        Base.metadata.create_all(bind=engine)
    else:
        from app.schema_guard import run_alembic_upgrade
        run_alembic_upgrade(url)
        engine = create_engine(url)
    db = sessionmaker(bind=engine)()
    summary = generate(db, target_inspections=args.inspections,
                       storage_dir=os.getenv("STORAGE_DIR", "./storage-demo"))
    print("DEMO seed summary:", summary)


if __name__ == "__main__":
    main()
