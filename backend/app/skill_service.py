"""Operator Skill Matrix / ILUO service (Module 2).

Enforcement contract (evaluate_operator_skill):
- Missing certification row = level 0 / Unassigned (honest No Data,
  never an invented level). REVOKED or EXPIRED rows also count as
  level 0 for enforcement, while the matrix still shows the stored
  level plus its EXPIRED / EXPIRING_SOON / REVOKED flags.
- WARN (shipped DEMO default): an under-level operator may proceed;
  the caller stamps skill_warning on the inspection / change event
  and QE gets one deduped notification. Existing flows never break.
- BLOCK: under-level is refused (409 SKILL_CERT_REQUIRED at the
  route) unless a QE/QM temporary override (max 12h, approver !=
  operator) covers this operator + machine (+ inspection when the
  override is inspection-scoped).
- Four-eyes everywhere: assessor != operator, override approver
  != operator, evidence uploader != operator. Administrator is
  view-only (no skills:manage grant; routes also role-check).

Expiry alerts: run_skill_expiry_alerts() is the daily-IST job body.
There is no generic cron in this codebase (gauges use the same
endpoint-trigger pattern: POST /gauges/reminders/run), so operations
schedules POST /api/v1/skills/expiry-alerts/run once a day IST;
dedupe keys (cert + bucket 30d/7d/EXPIRED + expiry date + recipient)
make re-runs and double-scheduling harmless.
"""
import calendar
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, joinedload

from . import models
from .deps import ApiError
from .schemas import as_utc, utc_iso
from .services import audit, notify_role
from .skill_models import (SkillCertification, SkillOverride,
                           SkillPolicy)

PLANT_TZ = ZoneInfo("Asia/Kolkata")
LEVEL_RANK = {"0": 0, "I": 1, "L": 2, "U": 3, "O": 4}
LEVEL_LABEL = {
    "0": "Unassigned", "I": "I — trainee (supervised)",
    "L": "L — independent", "U": "U — can train others",
    "O": "O — expert / assessor",
}
MAX_OVERRIDE_HOURS = 12
OPERATOR_ROLES = ("INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value):
    return as_utc(value) if value is not None else None


def add_months(value: datetime, months: int) -> datetime:
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


# ---------------- policy ----------------
def ensure_policy(db: Session) -> SkillPolicy:
    """Current policy; creates the DEMO WARN default on first use."""
    policy = (db.query(SkillPolicy)
              .order_by(SkillPolicy.version_no.desc()).first())
    if policy is not None:
        return policy
    policy = SkillPolicy(
        enforcement_mode="WARN", min_independent_level="L",
        expiry_warn_days=30, default_validity_months=12,
        is_demo=True, version_no=1)
    db.add(policy)
    db.flush()
    return policy


def policy_out(policy: SkillPolicy) -> dict:
    return {
        "id": str(policy.id),
        "enforcement_mode": policy.enforcement_mode,
        "min_independent_level": policy.min_independent_level,
        "expiry_warn_days": policy.expiry_warn_days,
        "default_validity_months": policy.default_validity_months,
        "is_demo": bool(policy.is_demo),
        "version_no": policy.version_no,
        "updated_at": utc_iso(policy.updated_at),
    }


def update_policy(db: Session, actor, values: dict) -> SkillPolicy:
    """QM-confirmed policy: a new version row, is_demo cleared.

    Saving values identical to the current DEMO policy still clears
    is_demo: the QM pressing save on the policy screen IS the
    confirmation (unlike trigger rules, there is no other confirm
    step in the blueprint), and the audit row records who did it.
    """
    current = ensure_policy(db)
    before = policy_out(current)
    policy = SkillPolicy(
        enforcement_mode=values.get("enforcement_mode",
                                    current.enforcement_mode),
        min_independent_level=values.get(
            "min_independent_level", current.min_independent_level),
        expiry_warn_days=values.get("expiry_warn_days",
                                    current.expiry_warn_days),
        default_validity_months=values.get(
            "default_validity_months", current.default_validity_months),
        is_demo=False, version_no=current.version_no + 1,
        updated_by=actor.id)
    db.add(policy)
    db.flush()
    audit(db, actor, "SKILL_POLICY_UPDATED", "skill_policy", policy.id,
          before=before, after=policy_out(policy))
    return policy


# ---------------- certification state ----------------
def cert_flags(cert: SkillCertification | None, policy: SkillPolicy,
               now: datetime | None = None) -> list[str]:
    if cert is None:
        return ["NO_DATA"]
    flags = []
    if cert.status == "REVOKED":
        flags.append("REVOKED")
    expires = _aware(cert.expires_at)
    if expires is not None and cert.status == "ACTIVE":
        now = now or utcnow()
        if expires <= now:
            flags.append("EXPIRED")
        elif expires <= now + timedelta(days=policy.expiry_warn_days):
            flags.append("EXPIRING_SOON")
    return flags


def effective_level(cert: SkillCertification | None,
                    now: datetime | None = None) -> str:
    """Level that counts for enforcement (expired/revoked = 0)."""
    if cert is None or cert.status != "ACTIVE":
        return "0"
    expires = _aware(cert.expires_at)
    if expires is not None and expires <= (now or utcnow()):
        return "0"
    return cert.level


def cert_out(cert: SkillCertification | None, policy: SkillPolicy,
             now: datetime | None = None) -> dict | None:
    if cert is None:
        return None
    return {
        "id": str(cert.id), "user_id": str(cert.user_id),
        "machine_id": str(cert.machine_id), "level": cert.level,
        "level_label": LEVEL_LABEL.get(cert.level, cert.level),
        "effective_level": effective_level(cert, now),
        "status": cert.status, "flags": cert_flags(cert, policy, now),
        "certified_at": utc_iso(cert.certified_at),
        "expires_at": utc_iso(cert.expires_at),
        "assessed_by": str(cert.assessed_by) if cert.assessed_by else None,
        "has_evidence": bool(cert.evidence_storage_key),
        "updated_at": utc_iso(cert.updated_at),
    }


def get_cert(db: Session, user_id, machine_id):
    return (db.query(SkillCertification)
            .filter_by(user_id=user_id, machine_id=machine_id).first())


def valid_override(db: Session, user_id, machine_id,
                   inspection_id=None, now: datetime | None = None):
    now = now or utcnow()
    rows = (db.query(SkillOverride)
            .filter(SkillOverride.user_id == user_id,
                    SkillOverride.machine_id == machine_id,
                    SkillOverride.valid_until > now)
            .order_by(SkillOverride.valid_until.desc()).all())
    for row in rows:
        if row.inspection_id is None:
            return row
        if inspection_id is not None \
                and str(row.inspection_id) == str(inspection_id):
            return row
    return None


def ranked_backups(db: Session, machine_id, exclude_user_id,
                   policy: SkillPolicy, now: datetime | None = None,
                   limit: int = 10) -> list[dict]:
    """Active, unexpired operators at/above the independent floor,
    ranked O > U > L (then latest expiry, then name)."""
    now = now or utcnow()
    floor = max(LEVEL_RANK[policy.min_independent_level],
                LEVEL_RANK["L"])
    rows = (db.query(SkillCertification)
            .options(joinedload(SkillCertification.user))
            .filter(SkillCertification.machine_id == machine_id,
                    SkillCertification.status == "ACTIVE",
                    SkillCertification.user_id != exclude_user_id)
            .all())
    backups = []
    for cert in rows:
        if effective_level(cert, now) == "0" \
                or LEVEL_RANK[cert.level] < floor:
            continue
        if cert.user is None or not cert.user.is_active:
            continue
        backups.append({
            "user_id": str(cert.user_id),
            "full_name": cert.user.full_name,
            "username": cert.user.username,
            "level": cert.level,
            "level_label": LEVEL_LABEL.get(cert.level, cert.level),
            "expires_at": utc_iso(cert.expires_at),
            "flags": cert_flags(cert, policy, now),
            "_rank": LEVEL_RANK[cert.level],
            "_expires": _aware(cert.expires_at)
            or datetime.max.replace(tzinfo=timezone.utc),
        })
    backups.sort(key=lambda b: (-b["_rank"], -b["_expires"].timestamp(),
                                b["full_name"].casefold()))
    for b in backups:
        b.pop("_rank"); b.pop("_expires")
    return backups[:limit]


# ---------------- evaluation (the gate) ----------------
def evaluate_operator_skill(db: Session, user_id, machine_id,
                            inspection_id=None,
                            now: datetime | None = None) -> dict:
    """Verdict for one operator on one machine. Read-only: callers
    stamp/notify/block. `allowed` False only in BLOCK mode with no
    valid override."""
    now = now or utcnow()
    policy = ensure_policy(db)
    cert = get_cert(db, user_id, machine_id)
    level = effective_level(cert, now)
    required = policy.min_independent_level
    flags = cert_flags(cert, policy, now)
    override = None
    meets = LEVEL_RANK[level] >= LEVEL_RANK[required]
    if meets:
        verdict = "OK"
        allowed = True
    else:
        override = valid_override(db, user_id, machine_id,
                                  inspection_id, now)
        if override is not None:
            verdict = "OK_WITH_OVERRIDE"
            allowed = True
        elif policy.enforcement_mode == "BLOCK":
            verdict = "BLOCKED"
            allowed = False
        else:
            verdict = "WARN"
            allowed = True
    warning = None
    if verdict in ("WARN", "OK_WITH_OVERRIDE"):
        warning = {
            "code": ("SKILL_OVERRIDE_APPLIED"
                     if verdict == "OK_WITH_OVERRIDE"
                     else "SKILL_CERT_WARNING"),
            "level": level,
            "stored_level": cert.level if cert else "0",
            "required_level": required,
            "flags": flags,
            "enforcement_mode": policy.enforcement_mode,
            "policy_is_demo": bool(policy.is_demo),
            "policy_version": policy.version_no,
            "override_id": str(override.id) if override else None,
            "override_valid_until": (utc_iso(override.valid_until)
                                     if override else None),
            "checked_at": utc_iso(now),
            "message": (
                "Operator skill level "
                f"{level} ({LEVEL_LABEL.get(level, level)}) is below "
                f"the required {required} for this machine"
                + ("; QE/QM temporary override applied."
                   if override else
                   "; allowed under WARN policy, QE notified.")),
        }
    return {
        "allowed": allowed, "verdict": verdict,
        "enforcement_mode": policy.enforcement_mode,
        "policy_is_demo": bool(policy.is_demo),
        "policy_version": policy.version_no,
        "level": level, "stored_level": cert.level if cert else "0",
        "level_label": LEVEL_LABEL.get(level, level),
        "required_level": required, "flags": flags,
        "certification": cert_out(cert, policy, now),
        "override_id": str(override.id) if override else None,
        "skill_warning": warning,
        "backups": ranked_backups(db, machine_id, user_id, policy, now),
        "checked_at": utc_iso(now),
        "timezone": "Asia/Kolkata",
    }


def notify_skill_warning(db: Session, user, machine, evaluation: dict,
                         dedupe_prefix: str, entity_type: str,
                         entity_id) -> None:
    """One deduped QE notification per warning event."""
    if not evaluation.get("skill_warning"):
        return
    warn = evaluation["skill_warning"]
    title = (f"Skill warning: {user.full_name} on {machine.code} "
             f"(level {warn['level']}, required "
             f"{warn['required_level']})")
    body = (warn["message"]
            + f" Machine {machine.code} ({machine.name})."
            + (" Policy is DEMO (unconfirmed)." if warn["policy_is_demo"]
               else ""))
    notify_role(db, "QUALITY_ENGINEER", "SKILL_CERT_WARNING", title,
                body, entity_type=entity_type, entity_id=entity_id,
                dedupe_prefix=dedupe_prefix,
                exclude_user_id=user.id)


def enforce_operator_skill(db: Session, user, machine,
                           inspection_id=None) -> dict:
    """Gate used by inspection create: BLOCK raises 409
    SKILL_CERT_REQUIRED (with ranked backups in details); WARN
    returns the evaluation for stamping + notification."""
    evaluation = evaluate_operator_skill(
        db, user.id, machine.id, inspection_id=inspection_id)
    if not evaluation["allowed"]:
        raise ApiError(
            409, "SKILL_CERT_REQUIRED",
            f"Operator skill certification required: level "
            f"{evaluation['level']} is below required "
            f"{evaluation['required_level']} for machine "
            f"{machine.code}. A QE/QM temporary override (max "
            f"{MAX_OVERRIDE_HOURS}h) or a certified backup operator "
            "is required.",
            {"skill": {k: evaluation[k] for k in (
                "verdict", "level", "stored_level", "required_level",
                "flags", "enforcement_mode", "backups")}})
    return evaluation


# ---------------- matrix ----------------
def _operators(db: Session) -> list[models.User]:
    users = (db.query(models.User)
             .options(joinedload(models.User.roles))
             .join(models.UserRole,
                   models.UserRole.user_id == models.User.id)
             .join(models.Role, models.Role.id == models.UserRole.role_id)
             .filter(models.User.is_active.is_(True),
                     models.Role.code.in_(OPERATOR_ROLES))
             .distinct().all())
    # Anyone holding a certification stays visible even if their
    # role later changed (honest matrix, no silent disappearance).
    known = {u.id for u in users}
    extra_ids = [r[0] for r in db.query(SkillCertification.user_id)
                 .distinct().all() if r[0] not in known]
    if extra_ids:
        users += (db.query(models.User)
                  .options(joinedload(models.User.roles))
                  .filter(models.User.id.in_(extra_ids),
                          models.User.is_active.is_(True)).all())
    users.sort(key=lambda u: u.full_name.casefold())
    return users


def matrix_out(db: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    policy = ensure_policy(db)
    operators = _operators(db)
    machines = (db.query(models.Machine)
                .filter(models.Machine.is_active.is_(True),
                        models.Machine.deleted_at.is_(None))
                .order_by(models.Machine.code).all())
    certs = {(c.user_id, c.machine_id): c
             for c in db.query(SkillCertification).all()}
    cells = []
    for op in operators:
        for machine in machines:
            cert = certs.get((op.id, machine.id))
            cells.append({
                "user_id": str(op.id), "machine_id": str(machine.id),
                "level": cert.level if cert else "0",
                "level_label": LEVEL_LABEL[
                    cert.level if cert else "0"],
                "effective_level": effective_level(cert, now),
                "has_record": cert is not None,
                "status": cert.status if cert else None,
                "flags": cert_flags(cert, policy, now),
                "certification_id": str(cert.id) if cert else None,
                "certified_at": utc_iso(cert.certified_at)
                if cert else None,
                "expires_at": utc_iso(cert.expires_at) if cert else None,
                "has_evidence": bool(cert and cert.evidence_storage_key),
            })
    # Single-point risk: fewer than 2 active, unexpired U/O operators.
    risk = []
    for machine in machines:
        qualified = sum(
            1 for (uid, mid), cert in certs.items()
            if mid == machine.id
            and effective_level(cert, now) in ("U", "O"))
        if qualified < 2:
            risk.append({"machine_id": str(machine.id),
                         "code": machine.code, "name": machine.name,
                         "qualified_uo_count": qualified})
    return {
        "policy": policy_out(policy),
        "operators": [{
            "user_id": str(u.id), "full_name": u.full_name,
            "username": u.username,
            "roles": sorted(r.code for r in u.roles),
        } for u in operators],
        "machines": [{"machine_id": str(m.id), "code": m.code,
                      "name": m.name} for m in machines],
        "cells": cells,
        "single_point_risk": {"count": len(risk), "machines": risk},
        "generated_at": utc_iso(now),
        "generated_at_ist": now.astimezone(PLANT_TZ).isoformat(),
        "timezone": "Asia/Kolkata",
    }


# ---------------- mutations ----------------
def certify(db: Session, actor, user_id, machine_id, level: str,
            certified_at=None, expires_at=None,
            status: str = "ACTIVE") -> SkillCertification:
    if actor.id == user_id:
        raise ApiError(
            403, "FOUR_EYES_VIOLATION",
            "Four-eyes: an operator cannot certify their own skill "
            "level; a QE/QM assessor is required.")
    policy = ensure_policy(db)
    now = utcnow()
    certified_at = _aware(certified_at) or now
    if expires_at is not None:
        expires_at = _aware(expires_at)
    elif level != "0" and status == "ACTIVE":
        expires_at = add_months(certified_at,
                                policy.default_validity_months)
    if expires_at is not None and expires_at <= certified_at:
        raise ApiError(422, "VALIDATION_ERROR",
                       "expires_at must be after certified_at",
                       {"fields": {"expires_at": ["must be after "
                                                  "certified_at"]}})
    cert = get_cert(db, user_id, machine_id)
    before = cert_out(cert, policy, now)
    if cert is None:
        cert = SkillCertification(user_id=user_id, machine_id=machine_id)
        db.add(cert)
    cert.level = level
    cert.status = status
    cert.certified_at = certified_at if level != "0" else None
    cert.expires_at = expires_at if level != "0" else None
    cert.assessed_by = actor.id
    db.flush()
    audit(db, actor,
          "SKILL_CERT_REVOKED" if status == "REVOKED"
          else "SKILL_CERTIFIED",
          "skill_certification", cert.id, before=before,
          after=cert_out(cert, policy, now))
    _enqueue_ai(db, cert.id)
    return cert


def create_override(db: Session, actor, user_id, machine_id, reason: str,
                    valid_until=None, hours: float | None = None,
                    inspection_id=None) -> SkillOverride:
    if actor.id == user_id:
        raise ApiError(
            403, "FOUR_EYES_VIOLATION",
            "Four-eyes: a QE/QM cannot approve their own temporary "
            "skill override.")
    now = utcnow()
    if valid_until is not None:
        valid_until = _aware(valid_until)
    else:
        valid_until = now + timedelta(
            hours=hours if hours is not None else MAX_OVERRIDE_HOURS)
    if valid_until <= now:
        raise ApiError(422, "VALIDATION_ERROR",
                       "valid_until must be in the future",
                       {"fields": {"valid_until": ["in the past"]}})
    if valid_until > now + timedelta(hours=MAX_OVERRIDE_HOURS):
        raise ApiError(
            422, "VALIDATION_ERROR",
            f"Temporary skill override cannot exceed "
            f"{MAX_OVERRIDE_HOURS} hours",
            {"fields": {"valid_until": [
                f"max {MAX_OVERRIDE_HOURS}h from now"]}})
    override = SkillOverride(
        user_id=user_id, machine_id=machine_id,
        inspection_id=inspection_id, reason=reason.strip(),
        approved_by=actor.id, valid_until=valid_until, created_at=now)
    db.add(override)
    db.flush()
    audit(db, actor, "SKILL_OVERRIDE_CREATED", "skill_override",
          override.id,
          after={"user_id": str(user_id),
                 "machine_id": str(machine_id),
                 "inspection_id": str(inspection_id)
                 if inspection_id else None,
                 "reason": override.reason,
                 "valid_until": utc_iso(valid_until)})
    return override


def override_out(override: SkillOverride) -> dict:
    return {
        "id": str(override.id), "user_id": str(override.user_id),
        "machine_id": str(override.machine_id),
        "inspection_id": str(override.inspection_id)
        if override.inspection_id else None,
        "reason": override.reason,
        "approved_by": str(override.approved_by),
        "valid_until": utc_iso(override.valid_until),
        "created_at": utc_iso(override.created_at),
    }


def request_override(db: Session, requester, machine, reason: str,
                     inspection_id=None) -> dict:
    """Inspector asks QE for a temp sign-off (mobile button). This
    creates NO override — approval stays a QE/QM decision — it only
    notifies QE (deduped per requester+machine+IST day)."""
    day_ist = utcnow().astimezone(PLANT_TZ).date().isoformat()
    title = (f"Temp skill sign-off requested: {requester.full_name} "
             f"on {machine.code}")
    body = (f"{requester.full_name} requests a QE/QM temporary "
            f"skill override for machine {machine.code} "
            f"({machine.name}). Reason: {reason.strip()}")
    notify_role(db, "QUALITY_ENGINEER", "SKILL_OVERRIDE_REQUESTED",
                title, body, entity_type="machine",
                entity_id=machine.id,
                dedupe_prefix=(f"skill-override-request:"
                               f"{requester.id}:{machine.id}:{day_ist}"),
                exclude_user_id=requester.id)
    audit(db, requester, "SKILL_OVERRIDE_REQUESTED", "machine",
          machine.id, after={"reason": reason.strip(),
                             "inspection_id": str(inspection_id)
                             if inspection_id else None})
    return {"requested": True, "machine_id": str(machine.id),
            "message": "Request sent to Quality Engineer for "
                       "temporary sign-off."}


# ---------------- expiry alerts (daily IST job body) ----------------
def run_skill_expiry_alerts(db: Session, actor=None,
                            now: datetime | None = None) -> dict:
    now = now or utcnow()
    policy = ensure_policy(db)
    certs = (db.query(SkillCertification)
             .options(joinedload(SkillCertification.user),
                      joinedload(SkillCertification.machine))
             .filter(SkillCertification.status == "ACTIVE",
                     SkillCertification.expires_at.isnot(None),
                     SkillCertification.expires_at
                     <= now + timedelta(days=30)).all())
    created = 0
    flagged = []
    for cert in certs:
        expires = _aware(cert.expires_at)
        if expires <= now:
            bucket = "EXPIRED"
        elif expires <= now + timedelta(days=7):
            bucket = "7D"
        else:
            bucket = "30D"
        operator = cert.user.full_name if cert.user else "Operator"
        machine_code = cert.machine.code if cert.machine else "machine"
        flagged.append({
            "certification_id": str(cert.id),
            "user_id": str(cert.user_id), "operator": operator,
            "machine_id": str(cert.machine_id),
            "machine_code": machine_code, "level": cert.level,
            "bucket": bucket, "expires_at": utc_iso(expires)})
        title = (f"Skill certification {bucket.lower()}: {operator} "
                 f"on {machine_code} (level {cert.level})")
        body = (f"{operator}'s level {cert.level} certification for "
                f"machine {machine_code} "
                + ("has expired" if bucket == "EXPIRED"
                   else "expires soon")
                + f" ({expires.astimezone(PLANT_TZ).strftime('%d %b %Y')} IST). "
                "Re-assessment by QE/QM is required; expired "
                "certifications count as level 0.")
        for role in ("QUALITY_ENGINEER", "QUALITY_MANAGER"):
            before_count = _notification_count(db, cert.id)
            notify_role(
                db, role, "SKILL_CERT_EXPIRY", title, body,
                entity_type="skill_certification", entity_id=cert.id,
                dedupe_prefix=(f"skill-expiry:{cert.id}:{bucket}:"
                               f"{expires.date().isoformat()}"))
            created += _notification_count(db, cert.id) - before_count
    audit(db, actor, "SKILL_EXPIRY_ALERTS_RUN", "skill_certification",
          None, after={"certifications_flagged": len(flagged),
                       "notifications_created": created,
                       "policy_version": policy.version_no})
    return {"certifications_flagged": flagged,
            "flagged_count": len(flagged),
            "notifications_created": created,
            "run_at_ist": now.astimezone(PLANT_TZ).isoformat(),
            "timezone": "Asia/Kolkata"}


def _notification_count(db: Session, entity_id) -> int:
    return (db.query(models.Notification)
            .filter_by(entity_type="skill_certification",
                       entity_id=entity_id).count())


def _enqueue_ai(db: Session, cert_id) -> None:
    """Allowlisted skill_cert extractor; no-op while AI_ENABLED=0."""
    try:
        from .ai.outbox_worker import enqueue_ai_event
        enqueue_ai_event(db, "skill_cert_updated", "skill_cert",
                         cert_id)
    except Exception:
        pass  # AI must never break core FPA
