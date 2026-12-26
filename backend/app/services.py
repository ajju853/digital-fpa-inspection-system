"""Business logic: status engine (pure, LLD §7.3), barcode validation (§8),
audit + notification helpers. No route handlers here."""
import hashlib
import math
import json
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from . import models

SEVERITY = {"PASS": 0, "APPROVE": 0, "WARN": 0, "REVIEW": 1, "REJECT": 2}


def _max_severity(a: str, b: str) -> str:
    return a if SEVERITY.get(a, 1) >= SEVERITY.get(b, 1) else b


def evaluate_checkpoint(snapshot: dict, result_value, numeric_value) -> str:
    """Return PASS / NG / NA / UNSET for one checkpoint per its snapshot."""
    if result_value is None and numeric_value is None:
        return "UNSET"
    value = str(result_value).strip().upper() if result_value is not None else None
    if value == "NA":
        return "NA" if snapshot.get("config", {}).get("allows_na") else "NG"
    ng_values = [str(v).strip().upper() for v in (snapshot.get("ng_values") or [])]
    result_type = snapshot.get("result_type", "PASS_FAIL")
    if result_type == "NUMERIC":
        if numeric_value is None:
            return "UNSET"
        if not math.isfinite(float(numeric_value)):
            return "NG"  # BH-12: NaN/Inf must never PASS numeric limits
        lo, hi = snapshot.get("numeric_min"), snapshot.get("numeric_max")
        if lo is not None and float(numeric_value) < float(lo):
            return "NG"
        if hi is not None and float(numeric_value) > float(hi):
            return "NG"
        return "PASS"
    if value in ng_values:
        return "NG"
    if result_type == "PASS_FAIL":
        if value in ("OK", "PASS"):
            return "PASS"
        if value in ("NG", "FAIL"):
            return "NG"
        return "UNSET"
    # SELECT: value must be a configured option (garbage != PASS)
    options = snapshot.get("select_options") or []
    if result_type == "SELECT" and options:
        allowed = [str(o).strip().upper() for o in options]
        if value not in allowed:
            return "UNSET"
    # TEXT / GRADE: NG only if configured in ng_values (checked above)
    return "PASS"


def checkpoint_is_configured(snapshot: dict) -> bool:
    """A checkpoint counts as configured only when Quality has given it real
    content: a non-placeholder label or explicit limits/ng_values."""
    label = snapshot.get("label", "")
    if label and "QE TO CONFIGURE" not in label and not label.startswith("Checkpoint CP-"):
        return True
    return bool(snapshot.get("ng_values") or snapshot.get("numeric_min") is not None
                or snapshot.get("numeric_max") is not None)


def calculate_status(checkpoints: list[dict], barcodes: list[dict],
                     grade_code: str | None, rule_set: dict,
                     required_photos_ready: bool = True) -> dict:
    """Pure status engine. checkpoints: [{code, snapshot, result_value,
    numeric_value}]; barcodes: [{barcode_type, validation_status}].
    Returns {status, reasons[], verdicts{code: verdict}, missing[]}.
    Safety property: unconfigured rules NEVER auto-approve/auto-reject."""
    reasons: list[dict] = []
    missing: list[str] = []
    verdicts: dict[str, str] = {}

    enabled = [c for c in checkpoints if c["snapshot"].get("is_enabled")]
    for c in checkpoints:
        # A required checkpoint is mandatory even if a legacy snapshot has
        # it disabled: missing/UNSET must block submit, never be skipped.
        if not (c["snapshot"].get("is_enabled") or c["snapshot"].get("is_required")):
            continue
        verdict = evaluate_checkpoint(c["snapshot"], c.get("result_value"), c.get("numeric_value"))
        verdicts[c["code"]] = verdict
        if c["snapshot"].get("is_required") and verdict == "UNSET":
            missing.append(f"checkpoint:{c['code']}")

    present_types = {b["barcode_type"] for b in barcodes}
    for btype in ("INTERNAL", "EXTERNAL", "BIN_CARD"):
        if btype not in present_types:
            missing.append(f"barcode:{btype}")

    if grade_code is None:
        missing.append("surface_grade")

    barcode_policy = rule_set.get("barcode_policy", {})
    invalid = [b for b in barcodes if b.get("validation_status") == "INVALID_FORMAT"]
    duplicates = [b for b in barcodes if b.get("validation_status") == "DUPLICATE_WARNING"]
    if invalid and barcode_policy.get("invalid_format", "BLOCK") == "BLOCK":
        missing += [f"barcode_invalid:{b['barcode_type']}" for b in invalid]

    if not required_photos_ready and rule_set.get("required_photo_policy", "BLOCK") == "BLOCK":
        missing.append("photo:required")

    if missing:
        return {"status": None, "reasons": reasons, "verdicts": verdicts, "missing": missing}

    decision = "APPROVE"
    # BH-11: sanitize policies — a bogus/APPROVE policy must never
    # approve an NG/grade/duplicate trigger; fall back to REVIEW.
    def _policy(value, allowed=("REVIEW", "REJECT")):
        return value if value in allowed else "REVIEW"
    ng_codes = [code for code, v in verdicts.items() if v == "NG"]
    if ng_codes:
        required_codes = {c["code"] for c in checkpoints
                          if c["snapshot"].get("is_required")}
        mandatory_ng = [c for c in ng_codes if c in required_codes]
        optional_ng = [c for c in ng_codes if c not in required_codes]
        if mandatory_ng:
            # Mandatory NG always rejects (backend rule, not configurable
            # away): remark is enforced at submit, QE is notified and the
            # record enters the review queue as REJECTED.
            decision = _max_severity(decision, "REJECT")
        if optional_ng:
            decision = _max_severity(decision, _policy(rule_set.get("ng_policy", "REVIEW")))
        reasons += [{"code": "NG_CHECKPOINT", "checkpoint": c,
                     "mandatory": c in required_codes,
                     "message": f"Checkpoint {c} result is NG"} for c in ng_codes]

    grade_outcome = _policy((rule_set.get("grade_policy") or {}).get(grade_code, "REVIEW"),
                            ("PASS", "REVIEW", "REJECT"))
    if grade_outcome != "PASS":
        decision = _max_severity(decision, grade_outcome)
        reasons.append({"code": "GRADE_OUTCOME", "grade": grade_code,
                        "message": f"Surface grade {grade_code} policy outcome: {grade_outcome}"})

    if duplicates:
        dup_policy = barcode_policy.get("duplicate", "WARN")
        if dup_policy not in ("WARN", "REVIEW", "REJECT"):
            dup_policy = "REVIEW"
        if dup_policy != "WARN":
            decision = _max_severity(decision, dup_policy)
        reasons.append({"code": "BARCODE_DUPLICATE_WARNING",
                        "message": "A barcode value already exists on another inspection"})

    if invalid and barcode_policy.get("invalid_format") == "REVIEW":
        decision = _max_severity(decision, "REVIEW")
        reasons.append({"code": "BARCODE_INVALID_FORMAT",
                        "message": "Barcode format invalid; routed to Quality Engineer"})

    unconfigured = [c["code"] for c in enabled if not checkpoint_is_configured(c["snapshot"])]
    if unconfigured or not rule_set.get("rules_configured", False):
        # Cannot auto-approve what Quality has not defined (LLD §7.3).
        decision = _max_severity(decision, "REVIEW")
        reasons.append({"code": "RULES_NOT_CONFIGURED",
                        "message": "Quality rules not fully configured; routed to Quality Engineer"})

    status = {"APPROVE": "APPROVED", "REJECT": "REJECTED", "REVIEW": "UNDER_REVIEW"}[decision]
    if status == "APPROVED" and not reasons:
        reasons.append({"code": "ALL_RULES_PASSED", "message": "All configured rules passed"})
    return {"status": status, "reasons": reasons, "verdicts": verdicts, "missing": []}


def inputs_hash(checkpoints, barcodes, grade_code, rule_set_version) -> str:
    canonical = json.dumps({
        "checkpoints": sorted(
            [{"code": c["code"], "result": c.get("result_value"),
              "numeric": str(c.get("numeric_value")) if c.get("numeric_value") is not None else None}
             for c in checkpoints], key=lambda x: x["code"]),
        "barcodes": sorted([{"type": b["barcode_type"], "value": b.get("normalized_value")}
                            for b in barcodes], key=lambda x: x["type"]),
        "grade": grade_code, "rule_set_version": rule_set_version,
    }, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


# ---------------- Barcode validation (LLD §8) ----------------
def normalize_barcode(value: str) -> str:
    return re.sub(r"\s+", "", (value or "").strip()).upper()


def validate_barcode_format(value: str, pattern: str | None) -> bool:
    if not value or len(value) > 128:
        return False
    if pattern:
        return re.fullmatch(pattern, value) is not None
    return True  # format check off until Quality configures patterns


# ---------------- Audit & notifications ----------------
def audit(db: Session, actor, action: str, entity_type: str, entity_id=None,
          before=None, after=None, correlation_id=None, ip=None,
          prev_hash: str | None = None) -> str:
    # Tamper-evident hash chain: each entry hashes the previous entry hash
    # plus its own canonical content; altering history breaks verification.
    # Batch callers may pass prev_hash (the entry_hash returned by the
    # previous audit() call) to chain in memory without a SELECT + flush
    # per entry; the chain content is identical either way.
    if prev_hash is None:
        last = (db.query(models.AuditLog)
                .order_by(models.AuditLog.created_at.desc(),
                          models.AuditLog.id.desc())
                .first())
        prev_hash = last.entry_hash if last and last.entry_hash else "GENESIS"
    canonical = json.dumps({
        "prev": prev_hash, "actor": str(actor.id) if actor else None,
        "action": action, "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id else None,
        "before": before, "after": after,
    }, sort_keys=True, default=str)
    entry_hash = hashlib.sha256(canonical.encode()).hexdigest()
    db.add(models.AuditLog(
        actor_id=actor.id if actor else None,
        actor_role=(actor.roles[0].code if actor and actor.roles else None),
        action=action, entity_type=entity_type, entity_id=entity_id,
        before=before, after=after, correlation_id=correlation_id, ip_address=ip,
        prev_hash=prev_hash, entry_hash=entry_hash))
    return entry_hash


def notify(db: Session, user_id: uuid.UUID, type_: str, title: str, body: str,
           entity_type=None, entity_id=None, dedupe_key=None):
    if dedupe_key and db.query(models.Notification).filter_by(dedupe_key=dedupe_key).first():
        return None  # retry-safe: no duplicate notifications
    n = models.Notification(user_id=user_id, type=type_, title=title, body=body,
                            entity_type=entity_type, entity_id=entity_id,
                            dedupe_key=dedupe_key, push_status="SENT_SANDBOX")
    db.add(n)
    return n


def notify_role(db: Session, role_code: str, type_: str, title: str, body: str,
                entity_type=None, entity_id=None, dedupe_prefix=None,
                exclude_user_id=None):
    users = (db.query(models.User)
             .join(models.UserRole, models.UserRole.user_id == models.User.id)
             .join(models.Role, models.Role.id == models.UserRole.role_id)
             .filter(models.Role.code == role_code,
                     models.User.is_active.is_(True)).all())
    for u in users:
        if exclude_user_id and u.id == exclude_user_id:
            continue
        notify(db, u.id, type_, title, body, entity_type, entity_id,
               dedupe_key=f"{dedupe_prefix}:{u.id}" if dedupe_prefix else None)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
