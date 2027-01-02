"""Business logic: status engine (pure, LLD §7.3), barcode validation (§8),
audit + notification helpers. No route handlers here."""
import hashlib
import math
import json
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import event, text
from sqlalchemy.orm import Session

from . import models
from .config import Settings

SEVERITY = {"PASS": 0, "APPROVE": 0, "WARN": 0, "REVIEW": 1, "REJECT": 2}

# Labels that mark a checkpoint as unapproved placeholder content, never
# approved quality criteria. ``DEMO`` is matched as a whole word so a real
# checkpoint such as "Demoulding check" is not misclassified.
_QE_PLACEHOLDER_RE = re.compile(r"QE TO CONFIGURE", re.IGNORECASE)
_UNAPPROVED_RE = re.compile(r"\bUNAPPROVED\b|\bDEMO\b", re.IGNORECASE)
_SEEDED_PLACEHOLDER_RE = re.compile(r"^Checkpoint CP-\d+", re.IGNORECASE)


def is_production_env() -> bool:
    """True when APP_ENV/ENVIRONMENT says production. Read fresh from the
    environment (not the cached startup settings) so the placeholder
    safety gates fail closed if the process environment says production."""
    return Settings().is_production


def is_placeholder_label(label) -> bool:
    """True for seeded/unapproved placeholder checkpoint labels:
    ``[QE TO CONFIGURE]``, ``DEMO``/``UNAPPROVED`` synthetic labels, or the
    bare seeded ``Checkpoint CP-NN`` form."""
    text = str(label or "").strip()
    if not text:
        return True
    return bool(_QE_PLACEHOLDER_RE.search(text)
                or _UNAPPROVED_RE.search(text)
                or _SEEDED_PLACEHOLDER_RE.match(text))


def _max_severity(a: str, b: str) -> str:
    return a if SEVERITY.get(a, 1) >= SEVERITY.get(b, 1) else b


def evaluate_checkpoint(snapshot: dict, result_value, numeric_value) -> str:
    """Return PASS / NG / NA / UNSET for one checkpoint per its snapshot."""
    if result_value is None and numeric_value is None:
        return "UNSET"
    value = str(result_value).strip().upper() if result_value is not None else None
    if value == "" and numeric_value is None:
        # An empty/whitespace answer is no answer: TEXT/GRADE used to
        # fall through to PASS, so a required checkpoint could
        # auto-approve on a blank result.
        return "UNSET"
    if value in ("NG", "FAIL"):
        # Explicit NG/FAIL is NG for every result type (a NUMERIC
        # checkpoint with an in-range number but an NG verdict, or a
        # TEXT "NG" with no configured ng_values, must never PASS).
        return "NG"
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
    # SELECT: value must be a configured option (garbage != PASS).
    # A SELECT snapshot with no options (legacy/imported row; publish
    # now blocks it) has no valid answer at all — UNSET, never PASS.
    if result_type == "SELECT":
        options = snapshot.get("select_options") or []
        allowed = [str(o).strip().upper() for o in options]
        if value not in allowed:
            return "UNSET"
    # TEXT / GRADE: NG only if configured in ng_values (checked above)
    return "PASS"


def checkpoint_is_configured(snapshot: dict,
                             allow_unapproved_demo: bool = False) -> bool:
    """A checkpoint counts as configured only when Quality has given it real
    content. A placeholder label (``[QE TO CONFIGURE]`` / seeded
    ``Checkpoint CP-NN``) is NEVER configured — a seeded ``ng_values=["NG"]``
    default does not turn placeholder content into approved criteria.
    ``DEMO``/``UNAPPROVED`` synthetic checkpoints count only when the caller
    explicitly allows unapproved demo content (demo dataset generation /
    non-production submit); they are never configured in production."""
    label = str(snapshot.get("label") or "").strip()
    if not label or _QE_PLACEHOLDER_RE.search(label) \
            or _SEEDED_PLACEHOLDER_RE.match(label):
        return False
    if _UNAPPROVED_RE.search(label) and not allow_unapproved_demo:
        return False
    # A real QE-supplied label is authoritative even if seed metadata in
    # config still says placeholder (cloned draft versions carry it until
    # QE saves; the label is the configured content).
    return True


def calculate_status(checkpoints: list[dict], barcodes: list[dict],
                     grade_code: str | None, rule_set: dict,
                     required_photos_ready: bool = True,
                     allow_unapproved_demo: bool = False) -> dict:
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
    # REVIEW policy: submit is allowed but the record can never
    # auto-approve without its required photos (handled below).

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
        # PDF Ch5.4 safety floor: a duplicate barcode can NEVER
        # auto-approve. WARN (or any bogus policy) floors at REVIEW;
        # only a stricter REJECT policy goes further. This applies
        # regardless of QM-configured WARN — duplicate identity must
        # be dispositioned by Quality, not waved through.
        dup_policy = barcode_policy.get("duplicate", "REVIEW")
        if dup_policy not in ("REVIEW", "REJECT"):
            dup_policy = "REVIEW"
        decision = _max_severity(decision, dup_policy)
        reasons.append({"code": "BARCODE_DUPLICATE_WARNING",
                        "message": "A barcode value already exists on another inspection; "
                                   "routed to Quality Engineer (duplicate barcode "
                                   "never auto-approves)"})

    if not required_photos_ready and rule_set.get(
            "required_photo_policy", "BLOCK") == "REVIEW":
        decision = _max_severity(decision, "REVIEW")
        reasons.append({"code": "REQUIRED_PHOTO_PENDING",
                        "message": "Required photo evidence is not READY; routed to Quality Engineer"})

    if invalid:
        # Same floor for invalid format: BLOCK already returned as
        # missing above; REVIEW (or any non-BLOCK/bogus policy) must
        # still never auto-approve an invalid-format barcode.
        decision = _max_severity(decision, "REVIEW")
        reasons.append({"code": "BARCODE_INVALID_FORMAT",
                        "message": "Barcode format invalid; routed to Quality Engineer"})

    unconfigured = [c["code"] for c in enabled
                    if not checkpoint_is_configured(
                        c["snapshot"],
                        allow_unapproved_demo=allow_unapproved_demo)]
    configured_enabled = [c for c in enabled
                          if checkpoint_is_configured(
                              c["snapshot"],
                              allow_unapproved_demo=allow_unapproved_demo)]
    if unconfigured or not configured_enabled \
            or not rule_set.get("rules_configured", False):
        # No enabled configured checkpoint at all (e.g. production seed
        # placeholders still disabled) also routes to review: an inspection
        # must never auto-approve on placeholder/no criteria.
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
    # Zero-width / bidi format chars are invisible: without stripping
    # them "ABC\u200b123" and "ABC123" are look-alike *distinct*
    # barcodes, defeating duplicate + traceability checks.
    cleaned = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "",
                     value or "")
    return re.sub(r"\s+", "", cleaned.strip()).upper()


def validate_barcode_format(value: str, pattern: str | None) -> bool:
    if not value or len(value) > 128:
        return False
    if pattern:
        return re.fullmatch(pattern, value) is not None
    return True  # format check off until Quality configures patterns


# ---------------- Audit & notifications ----------------
# Serialized chain append (FPA-QA-008): two concurrent transactions
# used to read the same head and fork the chain (two children of one
# prev_hash). Appends now serialize on a transaction-scoped lock —
# PostgreSQL advisory xact lock (held to commit, same pattern as
# inspection-number allocation), SQLite single-writer lock via a
# no-op UPDATE (queued writers wait on PRAGMA busy_timeout) — and the
# uq_audit_prev_hash unique index makes a fork impossible even if a
# writer bypasses this helper. The head this transaction appended is
# remembered in db.info so repeat audit() calls in one transaction
# chain onto their own unflushed row (sessions run autoflush=False);
# it is forgotten on commit/rollback so a stale head is never reused.
_AUDIT_HEAD_KEY = "fpa_audit_head"
_AUDIT_EVENTS_KEY = "fpa_audit_events_registered"
_last_audit_ts: datetime | None = None
_audit_ts_lock = threading.Lock()


def _audit_timestamp() -> datetime:
    """Strictly increasing audit timestamps within this process.

    Chain order is (created_at, id); two rows stamped in the same
    microsecond would order by random UUID and break linkage, so
    never hand out a timestamp <= the previous one.
    """
    global _last_audit_ts
    with _audit_ts_lock:
        now = datetime.now(timezone.utc)
        if _last_audit_ts is not None and now <= _last_audit_ts:
            now = _last_audit_ts + timedelta(microseconds=1)
        _last_audit_ts = now
        return now


def _forget_audit_head(session, *_args):
    # Commit/rollback: the remembered head is now in the DB (or gone);
    # either way re-read it next time. After a savepoint rollback,
    # audit rows added before the savepoint may still be pending
    # unflushed — keep chaining onto the newest of those.
    pending = [obj for obj in session.new
               if isinstance(obj, models.AuditLog) and obj.entry_hash]
    if pending:
        newest = max(pending, key=lambda obj: obj.created_at)
        session.info[_AUDIT_HEAD_KEY] = newest.entry_hash
    else:
        session.info.pop(_AUDIT_HEAD_KEY, None)


def _lock_audit_chain(db: Session) -> None:
    if not db.info.get(_AUDIT_EVENTS_KEY):
        db.info[_AUDIT_EVENTS_KEY] = True
        event.listen(db, "after_commit", _forget_audit_head)
        event.listen(db, "after_rollback", _forget_audit_head)
        event.listen(db, "after_soft_rollback", _forget_audit_head)
    bind = db.bind
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock("
                        "hashtext('fpa-audit-chain'))"))
    elif bind is not None and bind.dialect.name == "sqlite":
        # Acquire SQLite's single-writer lock before reading the head
        # (zero rows match; the lock is what matters).
        db.execute(text("UPDATE audit_logs SET entry_hash = entry_hash "
                        "WHERE 1 = 0"))


def audit(db: Session, actor, action: str, entity_type: str, entity_id=None,
          before=None, after=None, correlation_id=None, ip=None,
          prev_hash: str | None = None) -> str:
    # Tamper-evident hash chain: each entry hashes the previous entry
    # hash plus its own canonical content (v2: incl. created_at,
    # actor_role, ip, correlation_id — FPA-QA-008); altering history
    # breaks verification (app/audit_verify.py). Batch callers may
    # pass prev_hash (the entry_hash returned by the previous audit()
    # call in this transaction) to chain in memory without a SELECT
    # per entry; the append lock is still taken so the batch cannot
    # interleave with another transaction's appends.
    _lock_audit_chain(db)
    if prev_hash is None:
        prev_hash = db.info.get(_AUDIT_HEAD_KEY)
    if prev_hash is None:
        last = (db.query(models.AuditLog)
                .order_by(models.AuditLog.created_at.desc(),
                          models.AuditLog.id.desc())
                .first())
        prev_hash = last.entry_hash if last and last.entry_hash else "GENESIS"
    from .audit_verify import compute_entry_hash_v2
    actor_role = actor.roles[0].code if actor and actor.roles else None
    created_at = _audit_timestamp()
    entry_hash = compute_entry_hash_v2(
        prev_hash, actor.id if actor else None, actor_role, action,
        entity_type, entity_id, before, after, ip, correlation_id,
        created_at)
    db.add(models.AuditLog(
        actor_id=actor.id if actor else None,
        actor_role=actor_role,
        action=action, entity_type=entity_type, entity_id=entity_id,
        before=before, after=after, correlation_id=correlation_id,
        ip_address=ip, prev_hash=prev_hash, entry_hash=entry_hash,
        hash_version=2, created_at=created_at))
    db.info[_AUDIT_HEAD_KEY] = entry_hash
    return entry_hash


def notify(db: Session, user_id: uuid.UUID, type_: str, title: str, body: str,
           entity_type=None, entity_id=None, dedupe_key=None):
    if dedupe_key and db.query(models.Notification).filter_by(dedupe_key=dedupe_key).first():
        return None  # retry-safe: no duplicate notifications
    n = models.Notification(user_id=user_id, type=type_, title=title, body=body,
                            entity_type=entity_type, entity_id=entity_id,
                            dedupe_key=dedupe_key, push_status="PENDING")
    db.add(n)
    db.flush()  # id needed for the dispatch log rows
    # Dispatch abstraction (FPA-QA-016): sandbox sender records the
    # attempt per active device (SENT_SANDBOX / NOT_REQUIRED /
    # FAILED); no real FCM/APNs delivery exists yet — see
    # app/push_dispatch.py and docs/PUSH-AND-PASSWORD-RESET.md.
    from .push_dispatch import dispatch_notification
    dispatch_notification(db, n)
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
