"""Audit-log hash-chain verification (audit finding 5, FPA-QA-008).

``app.services.audit()`` chains every audit row: ``entry_hash`` is the
SHA-256 of the canonical JSON of the row's content and ``prev_hash``
is the previous row's ``entry_hash`` (``"GENESIS"`` for the first
row). Two hash formats exist, selected per row by ``hash_version``:

- v1 (legacy rows): ``{prev, actor, action, entity_type, entity_id,
  before, after}`` — did not cover ``created_at``/``actor_role``/IP,
  so those fields could be edited undetectably on old rows.
- v2 (all new rows, FPA-QA-008): additionally covers ``created_at``,
  ``actor_role``, ``ip_address`` and ``correlation_id``.

Verification walks the chain in ``(created_at, id)`` order — the
same order ``audit()`` uses to find the previous row — in keyset
pages (never loading the whole table; the chain is retained for
years), checking:

1. genesis: the first row's ``prev_hash`` is ``"GENESIS"``;
2. linkage: every later row's ``prev_hash`` equals the previous
   row's ``entry_hash`` (a forked second child fails here, and the
   ``uq_audit_prev_hash`` unique index prevents forks at write time);
3. content: every row's ``entry_hash`` recomputes exactly from its
   stored fields under its ``hash_version``;
4. presence: ``prev_hash``/``entry_hash`` are non-null.

Verification stops at and reports the FIRST broken row.

Entry points:
- ``GET /api/v1/audit-logs/verify-chain`` (permission ``audit:read``,
  held by Quality Manager + Administrator only);
- CLI: ``python -m app.audit_verify [--json]`` — exit 0 when the
  chain is intact, exit 1 when it is broken (or cannot be checked).
  Cron example in docs/SECURITY.md.

Note: the chain proves rows were not altered/reordered/deleted
*after* being written, assuming the verifier reads the real table.
It does not stop an attacker with DB write access from recomputing
the whole chain; pair it with the INSERT/SELECT-only DB role and
off-host backups already required in docs/SECURITY.md.
"""
import hashlib
import json
import sys
from datetime import datetime, timezone

GENESIS = "GENESIS"
CURRENT_HASH_VERSION = 2
_PAGE_SIZE = 1000


def _canonical_created_at(value) -> str | None:
    """Stable UTC ISO string for the v2 hash, whatever the DB returns.

    PostgreSQL timestamptz may come back in the session timezone and
    SQLite drops the offset entirely; normalising to UTC (naive =
    already UTC, which is how audit() writes it) makes the hash
    recompute identically on both.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def compute_entry_hash(prev_hash, actor_id, action, entity_type,
                       entity_id, before, after) -> str:
    """Legacy v1 hash, exactly as audit() computed it pre-FPA-QA-008."""
    canonical = json.dumps({
        "prev": prev_hash, "actor": str(actor_id) if actor_id else None,
        "action": action, "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id else None,
        "before": before, "after": after,
    }, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def compute_entry_hash_v2(prev_hash, actor_id, actor_role, action,
                          entity_type, entity_id, before, after,
                          ip_address, correlation_id, created_at) -> str:
    """v2 hash (FPA-QA-008): v1 content + timestamp/role/IP/correlation."""
    canonical = json.dumps({
        "v": 2, "prev": prev_hash,
        "actor": str(actor_id) if actor_id else None,
        "actor_role": actor_role, "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id else None,
        "before": before, "after": after,
        "ip": ip_address, "correlation_id": correlation_id,
        "created_at": _canonical_created_at(created_at),
    }, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _recompute(row) -> str:
    if int(getattr(row, "hash_version", 1) or 1) >= 2:
        return compute_entry_hash_v2(
            row.prev_hash, row.actor_id, row.actor_role, row.action,
            row.entity_type, row.entity_id, row.before, row.after,
            row.ip_address, row.correlation_id, row.created_at)
    return compute_entry_hash(
        row.prev_hash, row.actor_id, row.action, row.entity_type,
        row.entity_id, row.before, row.after)


def _broken(row, reason, expected_prev=None, expected_entry=None) -> dict:
    return {
        "id": str(row.id),
        "created_at": (row.created_at.isoformat()
                       if row.created_at else None),
        "action": row.action,
        "entity_type": row.entity_type,
        "reason": reason,
        "expected_prev_hash": expected_prev,
        "actual_prev_hash": row.prev_hash,
        "expected_entry_hash": expected_entry,
        "actual_entry_hash": row.entry_hash,
    }


def _iter_audit_rows(db, page_size=_PAGE_SIZE):
    """Yield audit rows in chain order, one keyset page at a time."""
    from sqlalchemy import and_, or_

    from . import models

    last_created = last_id = None
    while True:
        query = db.query(models.AuditLog)
        if last_created is not None:
            query = query.filter(or_(
                models.AuditLog.created_at > last_created,
                and_(models.AuditLog.created_at == last_created,
                     models.AuditLog.id > last_id)))
        rows = (query.order_by(models.AuditLog.created_at.asc(),
                               models.AuditLog.id.asc())
                .limit(page_size).all())
        if not rows:
            return
        yield from rows
        if len(rows) < page_size:
            return
        last_created, last_id = rows[-1].created_at, rows[-1].id
        # Detach the page so a years-long chain does not accumulate
        # in the session identity map.
        for row in rows:
            db.expunge(row)


def verify_audit_chain(db, page_size=_PAGE_SIZE) -> dict:
    """Verify the full audit chain; returns a JSON-ready report dict."""
    report = {
        "ok": True,
        "checked": 0,
        "head_hash": None,
        "first_broken": None,
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }
    expected_prev = GENESIS
    for row in _iter_audit_rows(db, page_size=page_size):
        if not row.prev_hash or not row.entry_hash:
            report.update(ok=False, first_broken=_broken(
                row, "MISSING_HASH", expected_prev=expected_prev))
            return report
        if row.prev_hash != expected_prev:
            # Covers forks too: a second child of an earlier parent
            # cannot match the running head. (Write-time prevention
            # is the uq_audit_prev_hash unique index + append lock.)
            reason = ("GENESIS_MISMATCH" if expected_prev == GENESIS
                      else "PREV_LINK_MISMATCH")
            report.update(ok=False, first_broken=_broken(
                row, reason, expected_prev=expected_prev))
            return report
        recomputed = _recompute(row)
        if recomputed != row.entry_hash:
            report.update(ok=False, first_broken=_broken(
                row, "ENTRY_HASH_MISMATCH", expected_prev=expected_prev,
                expected_entry=recomputed))
            return report
        expected_prev = row.entry_hash
        report["checked"] += 1
        report["head_hash"] = row.entry_hash
    return report


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    try:
        from .database import SessionLocal
        db = SessionLocal()
        try:
            report = verify_audit_chain(db)
        finally:
            db.close()
    except Exception as exc:  # cannot verify == not verified: fail closed
        if as_json:
            print(json.dumps({"ok": False, "checked": 0,
                              "head_hash": None, "first_broken": None,
                              "error": f"{type(exc).__name__}: {exc}"}))
        else:
            print(f"audit chain verification ERROR: "
                  f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(report, indent=2))
    elif report["ok"]:
        print(f"audit chain OK: {report['checked']} entries verified, "
              f"head={report['head_hash']}")
    else:
        broken = report["first_broken"]
        print(f"audit chain BROKEN after {report['checked']} entries: "
              f"first broken row id={broken['id']} "
              f"created_at={broken['created_at']} "
              f"action={broken['action']} reason={broken['reason']}",
              file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
