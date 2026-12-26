"""Idempotent seed: roles/permissions, 3 areas, 41 machines (29/7/5) with QR,
20 checkpoint placeholders (QE TO CONFIGURE labels, enabled+required), grades A/B/C,
global template v1 published with manual-review rule set, settings, and —
only when SEED_DEMO_USERS=1 or in tests — demo users per role."""
import os
import uuid

from sqlalchemy.orm import Session

from . import models
from .permissions import PERMISSIONS, ROLES
from .security import hash_password

AREAS = [("MOULDING", "Moulding", 29, "MLD"), ("ASSEMBLY_ONLINE", "Assembly – Online Inspection", 7, "ASM"),
         ("FIREWALL", "Firewall Inspection", 5, "FWL")]

SETTINGS = {
    "retention.years": (7, "INT", "Record retention target (years), legal confirmation pending"),
    "sync.reference_stale_hours": (24, "INT", "Reference data staleness warning threshold"),
    "photos.max_bytes": (10 * 1024 * 1024, "INT", "Max photo size bytes"),
    "photos.allow_submit_with_pending": (False, "BOOL", "Allow submit while required photos pending"),
    "review.four_eyes": (True, "BOOL", "Reviewer must differ from submitter"),
    "barcode.patterns": ({"INTERNAL": None, "EXTERNAL": None, "BIN_CARD": None}, "JSON",
                         "Per-type barcode regex; null = format check off (Quality configures)"),
    "barcode.duplicate_policy": ("WARN", "STRING", "WARN | REVIEW | BLOCK"),
    "auth.lockout_threshold": (5, "INT", "Failed logins before lockout"),
    "auth.lockout_minutes": (15, "INT", "Lockout duration minutes"),
    "reports.retention_days": (90, "INT", "Report export retention days"),
    "company.name": ("", "STRING", "Company name for reports (configure)"),
    "gauges.reminder_window_days": (None, "JSON",
        "Gauge calibration reminder window in days; null = not configured "
        "(company sets it; no calibration interval is assumed)"),
}

DEMO_USERS = [
    ("admin", "Administrator", "ADMINISTRATOR"),
    ("inspector01", "Demo Inspector", "INSPECTOR"),
    ("qe01", "Demo Quality Engineer", "QUALITY_ENGINEER"),
    ("qm01", "Demo Quality Manager", "QUALITY_MANAGER"),
]


def seed(db: Session, demo_users: bool | None = None) -> dict:
    created = {"machines": 0, "checkpoints": 0, "users": 0}
    perms = {}
    for code in PERMISSIONS:
        p = db.query(models.Permission).filter_by(code=code).first()
        if not p:
            p = models.Permission(code=code, description=code)
            db.add(p)
            db.flush()
        perms[code] = p
    roles = {}
    for code, (name, perm_codes) in ROLES.items():
        r = db.query(models.Role).filter_by(code=code).first()
        if not r:
            r = models.Role(code=code, name=name, is_system=True)
            db.add(r)
            db.flush()
        # Additive only: grant any seeded permission the role is missing
        # (e.g. gauges:* on an existing DB), never remove one here.
        have = {p.code for p in r.permissions}
        for c in perm_codes:
            if c not in have:
                r.permissions.append(perms[c])
        roles[code] = r

    areas = {}
    for idx, (code, name, _count, _prefix) in enumerate(AREAS):
        a = db.query(models.ProductionArea).filter_by(code=code).first()
        if not a:
            a = models.ProductionArea(code=code, name=name, sort_order=idx)
            db.add(a)
            db.flush()
        areas[code] = a

    for code, _name, count, prefix in AREAS:
        for i in range(1, count + 1):
            mcode = f"{prefix}-{i:02d}"
            if db.query(models.Machine).filter_by(code=mcode).first():
                continue
            m = models.Machine(area_id=areas[code].id, code=mcode,
                               name=f"{prefix} Machine {i:02d} [PLANT TO CONFIRM NAME]")
            db.add(m)
            db.flush()
            db.add(models.MachineQrCode(machine_id=m.id, payload_token=uuid.uuid4(), status="ACTIVE"))
            created["machines"] += 1

    checkpoints = []
    for i in range(1, 21):
        code = f"CP-{i:02d}"
        cp = db.query(models.Checkpoint).filter_by(code=code).first()
        if not cp:
            cp = models.Checkpoint(code=code)
            db.add(cp)
            db.flush()
            created["checkpoints"] += 1
        checkpoints.append(cp)

    for idx, gcode in enumerate(("A", "B", "C")):
        if not db.query(models.SurfaceGrade).filter_by(code=gcode).first():
            db.add(models.SurfaceGrade(code=gcode, label=f"Grade {gcode}",
                                       description=None, sort_order=idx))

    template = db.query(models.InspectionTemplate).filter_by(code="GLOBAL-FPA").first()
    if not template:
        template = models.InspectionTemplate(
            code="GLOBAL-FPA", name="Global FPA Template",
            description="Default template; Quality configures checkpoints and rules")
        db.add(template)
        db.flush()
        tv = models.InspectionTemplateVersion(
            template_id=template.id, version_number=1, status="PUBLISHED",
            rule_set=dict(models.DEFAULT_RULE_SET), rule_set_version=1,
            change_note="Seeded: manual-review rules until Quality configures")
        db.add(tv)
        db.flush()
        for i, cp in enumerate(checkpoints, start=1):
            db.add(models.CheckpointVersion(
                checkpoint_id=cp.id, template_version_id=tv.id,
                label=f"Checkpoint {cp.code} [QE TO CONFIGURE]",
                instruction=None, acceptance_criteria=None,
                result_type="PASS_FAIL", is_required=True, is_enabled=True,
                sort_order=i, ng_values=["NG"], config={}))

    else:
        # Re-seed repair: GLOBAL-FPA must carry all 20 required checkpoints
        # enabled (labels stay marked QE TO CONFIGURE). Only the seeded
        # global template is touched; Quality templates are never altered.
        published = (db.query(models.InspectionTemplateVersion)
                     .filter_by(template_id=template.id, status="PUBLISHED").first())
        if published:
            for cv in published.checkpoint_versions:
                if "QE TO CONFIGURE" in (cv.label or ""):
                    cv.is_required = True
                    cv.is_enabled = True

    for key, (value, vtype, desc) in SETTINGS.items():
        if not db.query(models.ApplicationSetting).filter_by(key=key).first():
            db.add(models.ApplicationSetting(key=key, value=value, value_type=vtype, description=desc))

    if demo_users is None:
        demo_users = os.getenv("SEED_DEMO_USERS") == "1"
    if demo_users:
        password = os.getenv("DEMO_USER_PASSWORD", "ChangeMe@123")
        for username, full_name, role_code in DEMO_USERS:
            u = db.query(models.User).filter_by(username=username).first()
            if not u:
                u = models.User(username=username, full_name=full_name,
                                password_hash=hash_password(password),
                                must_change_password=True)
                db.add(u)
                db.flush()
                created["users"] += 1
                u.roles.append(roles[role_code])
            # Existing user: never silently re-grant a seeded role.

    db.commit()
    return created
