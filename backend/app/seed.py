"""Idempotent seed: roles/permissions, 3 areas, 41 machines (29/7/5) with QR,
20 checkpoint placeholders, grades A/B/C, global template v1 published with
manual-review rule set, settings, and — only when SEED_DEMO_USERS=1 or in
tests — demo users per role.

Placeholder rule (audit finding 3): the 20 seeded checkpoints are
unapproved placeholders, never approved quality criteria.

- Production (APP_ENV/ENVIRONMENT=production|prod): placeholders are seeded
  DISABLED and NOT required, labelled ``[QE TO CONFIGURE]``, and stay that
  way until the Quality Engineer configures real names/limits and the
  Quality Manager publishes them. ``SEED_DEMO_USERS``/explicit demo flags
  cannot enable them in production.
- Demo (non-production with demo users, or explicit
  ``demo_placeholders=True``): placeholders are enabled+required so the demo
  flow works, labelled ``DEMO … [UNAPPROVED] [QE TO CONFIGURE]``.
- Re-seed/startup NEVER re-enables or re-requires a checkpoint version that
  QE/admin disabled. The only mutation of an existing GLOBAL-FPA published
  version is the production safety ratchet: placeholder-labelled rows left
  enabled by a pre-fix seed are disabled+un-required in production.
  QE-configured (non-placeholder) rows are never touched.
"""
import logging
import os
import uuid

from sqlalchemy.orm import Session

from . import models
from .config import Settings
from .permissions import PERMISSIONS, ROLES
from .security import hash_password
from .services import audit, is_placeholder_label

logger = logging.getLogger(__name__)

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
    "barcode.duplicate_policy": ("REVIEW", "STRING", "WARN | REVIEW | BLOCK (WARN still floors at UNDER_REVIEW; duplicate never auto-approves)"),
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
    ("store01", "Demo Store Receiver", "STORE_RECEIVER"),
]


def seed(db: Session, demo_users: bool | None = None,
         demo_placeholders: bool | None = None) -> dict:
    settings = Settings()
    production = settings.is_production
    if demo_users is None:
        demo_users = settings.seed_demo_users
    if production and demo_users:
        # FPA-QA-002: known-password demo accounts (incl. Administrator)
        # must never be created in production, however requested — env
        # flag or explicit argument. Startup validator refuses boot too;
        # this is defence in depth for direct seed() callers.
        raise RuntimeError(
            "Refusing to seed demo users in production "
            f"(APP_ENV={settings.app_env}): demo accounts have a known "
            "default password. Unset SEED_DEMO_USERS.")
    if demo_placeholders is None:
        # Demo placeholders follow the demo-user signal outside production.
        demo_placeholders = bool(demo_users) and not production
    if production and demo_placeholders:
        logger.warning(
            "Ignoring demo placeholder enablement in production: seeded "
            "placeholder checkpoints stay disabled until QE configures "
            "real names/limits.")
        demo_placeholders = False
    if production:
        # A promoted/restored demo DB must not carry known-password
        # demo accounts into production. Fail closed at startup;
        # operators deactivate/remove them before switching APP_ENV.
        demo_names = [name for name, _full, _role in DEMO_USERS]
        stale = (db.query(models.User.username)
                 .filter(models.User.username.in_(demo_names),
                         models.User.is_active.is_(True),
                         models.User.must_change_password.is_(True))
                 .all())
        if stale:
            raise RuntimeError(
                "Refusing production startup: active demo account(s) "
                f"{sorted(r[0] for r in stale)} still have the known "
                "demo password pending change. Deactivate/remove demo "
                "users before APP_ENV=production.")
    created = {"machines": 0, "checkpoints": 0, "users": 0, "parts": 0}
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
        created_role = r is None
        if created_role:
            r = models.Role(code=code, name=name, is_system=True)
            db.add(r)
            db.flush()
        # Exact reconciliation for system roles: the seeded matrix is
        # authoritative, so stale grants left by an older seed (e.g.
        # Administrator's former all-permissions, Inspector reports:read)
        # are revoked, not just missing grants added. Custom roles are
        # never touched. Changes to an existing role are audit-logged.
        r.is_system = True
        have = {p.code for p in r.permissions}
        want = set(perm_codes)
        if have != want:
            r.permissions = [perms[c] for c in perm_codes]
            if not created_role:
                logger.warning(
                    "Seed reconcile: role %s permissions %s -> %s",
                    code, sorted(have), sorted(want))
                audit(db, None, "ROLE_PERMISSIONS_RECONCILED", "role", r.id,
                      before={"role": code, "permissions": sorted(have)},
                      after={"role": code, "permissions": sorted(want),
                             "granted": sorted(want - have),
                             "revoked": sorted(have - want)})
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
            existing = db.query(models.Machine).filter_by(code=mcode).first()
            if existing:
                # Canonical seeded machines (MLD-01..29 / ASM-01..07 /
                # FWL-01..05) belong to their canonical area (29/7/5).
                # A stray area edit/import once left FWL-01 under
                # Moulding, breaking every area count and the TV grid
                # (30/7/4). Heal it on startup; non-canonical machines
                # are never touched.
                if existing.area_id != areas[code].id:
                    logger.warning(
                        "Seed heal: canonical machine %s was in wrong "
                        "area, moving back to %s", mcode, code)
                    existing.area_id = areas[code].id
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
            description=(
                "DEMO template: placeholder checkpoints are UNAPPROVED "
                "synthetic content [QE TO CONFIGURE], not quality criteria"
                if demo_placeholders else
                "Default template; placeholder checkpoints are disabled "
                "until Quality configures real names/limits and rules"))
        db.add(template)
        db.flush()
        tv = models.InspectionTemplateVersion(
            template_id=template.id, version_number=1, status="PUBLISHED",
            rule_set=dict(models.DEFAULT_RULE_SET), rule_set_version=1,
            change_note=(
                "Seeded DEMO/UNAPPROVED placeholders; manual-review rules "
                "until Quality configures"
                if demo_placeholders else
                "Seeded: placeholder checkpoints disabled; manual-review "
                "rules until Quality configures"))
        db.add(tv)
        db.flush()
        for i, cp in enumerate(checkpoints, start=1):
            if demo_placeholders:
                label = f"DEMO Checkpoint {cp.code} [UNAPPROVED] [QE TO CONFIGURE]"
            else:
                label = f"Checkpoint {cp.code} [QE TO CONFIGURE]"
            db.add(models.CheckpointVersion(
                checkpoint_id=cp.id, template_version_id=tv.id,
                label=label,
                instruction=None, acceptance_criteria=None,
                result_type="PASS_FAIL",
                is_required=bool(demo_placeholders),
                is_enabled=bool(demo_placeholders),
                sort_order=i, ng_values=["NG"],
                config={"placeholder": True, "approved": False,
                        "demo": bool(demo_placeholders)}))

    elif production:
        # Production safety ratchet ONLY: placeholder-labelled rows on the
        # published GLOBAL-FPA version that a pre-fix seed (or a demo DB
        # promoted to production) left enabled are disabled+un-required.
        # Startup never re-enables/re-requires anything, and
        # QE-configured (non-placeholder) rows are never touched.
        published = (db.query(models.InspectionTemplateVersion)
                     .filter_by(template_id=template.id, status="PUBLISHED").first())
        if published:
            for cv in published.checkpoint_versions:
                if is_placeholder_label(cv.label) and (cv.is_enabled or cv.is_required):
                    cv.is_enabled = False
                    cv.is_required = False
    # Non-production re-seed: existing GLOBAL-FPA checkpoint versions are
    # left exactly as QE/admin left them (disabled stays disabled).

    for key, (value, vtype, desc) in SETTINGS.items():
        if not db.query(models.ApplicationSetting).filter_by(key=key).first():
            db.add(models.ApplicationSetting(key=key, value=value, value_type=vtype, description=desc))

    if demo_users and settings.app_env not in (
            "development", "dev", "test", "testing", "local"):
        # Outside dev/test (staging/UAT), demo accounts require an
        # explicitly strong DEMO_USER_PASSWORD — the known default
        # must never seed a reachable environment.
        from .security import password_policy_error
        demo_password = os.getenv("DEMO_USER_PASSWORD", "")
        if not demo_password or demo_password == "ChangeMe@123" \
                or password_policy_error(demo_password):
            raise RuntimeError(
                "Refusing to seed demo users outside dev/test "
                f"(APP_ENV={settings.app_env}) without a strong "
                "DEMO_USER_PASSWORD (min 12 chars, not the known "
                "default, not denylisted).")
    if demo_users:
        # Review finding: basic seed had no parts, so a fresh demo DB
        # could not create an inspection (part_revision_id required).
        # DEMO-labelled parts+revisions, demo mode only — never in
        # production (demo_users is refused there above).
        for i in range(1, 6):
            pnum = f"DEMO-PN-{i:04d}"
            part = db.query(models.Part).filter_by(part_number=pnum).first()
            if not part:
                part = models.Part(
                    part_number=pnum,
                    name=f"DEMO Part {i} [UNAPPROVED - synthetic demo data]",
                    description="Synthetic demo part; not a real company part")
                db.add(part)
                db.flush()
                created["parts"] += 1
            # E2E flow 1: seed.demo already created DEMO-PN-0001..0005
            # with current revision "A"; unconditionally adding a second
            # current "Rev A" broke the one-current-revision invariant
            # (ambiguous part selection). Only add when the part has no
            # current revision, and repair duplicates a pre-fix DB
            # already carries (keep the earliest current revision).
            currents = (db.query(models.PartRevision)
                        .filter_by(part_id=part.id, is_current=True)
                        .order_by(models.PartRevision.created_at).all())
            if not currents:
                db.add(models.PartRevision(part_id=part.id,
                                           revision_code="Rev A",
                                           is_current=True))
            for extra in currents[1:]:
                extra.is_current = False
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

    # SQM-3: demo scorecard config v1 (is_demo, QM SOP disclaimer).
    # Idempotent: only when no config exists at all; QM versions
    # created later are never overwritten by re-seed.
    try:
        from . import sqm_models as _sm
        if not db.query(_sm.SupplierScorecardConfig).first():
            db.add(_sm.SupplierScorecardConfig(
                version_no=1, is_active=True, is_demo=True))
            db.flush()
    except Exception:
        db.rollback()
        raise

    # Module 2 ILUO: DEMO WARN skill policy v1 (is_demo until QM
    # confirms via PUT /skills/policy). Seeded here so the first
    # inspection create never races to create it; ensure_policy is
    # idempotent and never overwrites a QM-confirmed version.
    from .skill_service import ensure_policy
    ensure_policy(db)

    db.commit()
    return created
