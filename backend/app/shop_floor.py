"""Live shop-floor TV display feed (read-only).

GET /dashboard/shop-floor — one payload for the full-screen TV view:
every machine grouped by production area with its current (latest
inspection) status, machine/inspection counts that reconcile with the
DB, machines under inspection, recent NG checkpoints, repeat-defect
machines (from the existing Quality Intelligence repeat-defect alerts),
and expired-gauge / pending change-triggered FPA sections.

Gauge-calibration (app/gauge_models.py) and change-trigger
(app/fpa_trigger_models.py) sources are integrated when present and
computed defensively: if the module/table is absent the section returns
``available: false`` with no items instead of failing the feed.
No figures are invented.

Privacy: the payload contains machine/area/checkpoint codes, statuses,
counts and timestamps only — no user names, employee ids, emails,
remarks, barcodes or inspection photos. The rich authenticated
payload requires dashboard:read (Store Receiver, who holds neither
dashboard nor inspections read, gets 403); unauthenticated 401.

Factory TV (Ajju, explicit): the wallboard runs WITHOUT login via
GET /dashboard/shop-floor/public. That variant is rebuilt field-by-field
from an allowlist (public_shop_floor_payload) — inspection numbers,
gauge names and internal source-table names are stripped on top of the
already PII-free authenticated payload, so nothing personal, no
inspection/batch/part identifier and no secret can reach an
unauthenticated client even if the authenticated payload grows fields.
The global per-IP rate-limit middleware covers it like every /api/v1
route; a short public Cache-Control lets a plant proxy absorb extra
TVs without making the 15s poll stale.

Live updates: the client polls this endpoint (see
docs/SHOP-FLOOR-TV.md for why polling, not WebSocket/SSE).
"""
import copy
import re
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session, load_only

from . import models
from .database import Base, get_db
from .deps import require_permission
from .gauge_service import today_ist
from .schemas import utc_iso

router = APIRouter(tags=["shop-floor"])

# Display buckets for a machine's current status. Raw inspection status
# is also returned per machine so nothing is hidden by the bucketing.
DISPLAY_STATUSES = ("APPROVED", "REJECTED", "PENDING", "UNDER_REVIEW",
                    "UNDER_INSPECTION", "CLOSED", "NONE", "INACTIVE")
_RAW_TO_DISPLAY = {
    "APPROVED": "APPROVED",
    "REJECTED": "REJECTED",
    "PENDING": "PENDING",
    "SUBMITTED": "PENDING",       # submitted, awaiting quality decision
    "UNDER_REVIEW": "UNDER_REVIEW",
    "DRAFT": "UNDER_INSPECTION",  # inspection in progress on the floor
    "CLOSED": "CLOSED",
}
_OPEN_ALERT_STATUSES = ("OPEN", "ACKNOWLEDGED", "ESCALATED")


def _display_status(machine: models.Machine, latest_status: str | None) -> str:
    if not machine.is_active or machine.deleted_at is not None:
        return "INACTIVE"
    if latest_status is None:
        return "NONE"
    return _RAW_TO_DISPLAY.get(latest_status, "NONE")


def _latest_inspection_per_machine(db: Session) -> dict:
    """machine_id -> latest Inspection row (created_at, then id)."""
    rn = func.row_number().over(
        partition_by=models.Inspection.machine_id,
        order_by=(models.Inspection.created_at.desc(),
                  models.Inspection.id.desc())).label("rn")
    sub = (db.query(models.Inspection.id.label("iid"), rn)
           .filter(models.Inspection.inspection_kind == "FPA").subquery())
    # load_only the columns the payload reads; full ORM rows drag
    # every JSON/text column of the latest inspection per machine
    # into each 15s TV poll.
    rows = (db.query(models.Inspection)
            .options(load_only(models.Inspection.id,
                               models.Inspection.machine_id,
                               models.Inspection.inspection_number,
                               models.Inspection.status,
                               models.Inspection.submitted_at,
                               models.Inspection.created_at,
                               models.Inspection.updated_at))
            .join(sub, sub.c.iid == models.Inspection.id)
            .filter(sub.c.rn == 1).all())
    return {r.machine_id: r for r in rows}


def _first_pass_by_area(db: Session) -> dict:
    """True first-pass rate per area, same formula as the dashboard
    (routers_platform.dashboard_summary): APPROVED without an APPROVE
    review (plus CLOSED-from-APPROVED without one) / submitted.
    The TV previously derived "first-pass" from latest-machine
    APPROVED/(APPROVED+REJECTED), which is a decided-machine approval
    share — on the seeded DB it showed 50% while the dashboard
    first-pass rate was 0/6 = 0%."""
    approve_review = exists().where(
        models.QualityReview.inspection_id == models.Inspection.id,
        models.QualityReview.action == "APPROVE")
    closed_from_approved = exists().where(
        models.QualityReview.inspection_id == models.Inspection.id,
        models.QualityReview.action == "CLOSE",
        models.QualityReview.from_status == "APPROVED")
    first_pass = and_(
        models.Inspection.inspection_kind == "FPA",
        models.Inspection.submitted_at.isnot(None),
        or_(models.Inspection.status == "APPROVED",
            and_(models.Inspection.status == "CLOSED",
                 closed_from_approved)),
        ~approve_review)
    rows = (db.query(
        models.Inspection.area_id,
        func.sum(case((models.Inspection.submitted_at.isnot(None), 1),
                      else_=0)),
        func.sum(case((first_pass, 1), else_=0)))
        .filter(models.Inspection.inspection_kind == "FPA")
        .group_by(models.Inspection.area_id).all())
    out = {}
    for area_id, submitted, approved in rows:
        submitted, approved = int(submitted or 0), int(approved or 0)
        out[area_id] = {
            "first_pass_approved": approved,
            "submitted_count": submitted,
            "first_pass_rate": (round(approved / submitted, 4)
                                if submitted else None),
        }
    return out


def _repeat_defect_machines(db: Session) -> tuple[list[dict], dict]:
    """Open repeat-defect alerts grouped by machine (existing QI table).

    Defensive: if the table is absent from the metadata (feature not
    present in a deployment), return empty instead of failing the feed.
    """
    if "repeat_defect_alerts" not in Base.metadata.tables:
        return [], {}
    from .intelligence import models as im

    rows = (db.query(models.Machine.code, models.ProductionArea.code,
                     func.count(im.RepeatDefectAlert.id),
                     func.coalesce(func.sum(im.RepeatDefectAlert.repeat_count), 0),
                     func.max(im.RepeatDefectAlert.created_at))
            .join(im.RepeatDefectAlert,
                  im.RepeatDefectAlert.machine_id == models.Machine.id)
            .join(models.ProductionArea,
                  models.ProductionArea.id == models.Machine.area_id)
            .filter(im.RepeatDefectAlert.status.in_(_OPEN_ALERT_STATUSES))
            .group_by(models.Machine.code, models.ProductionArea.code)
            .order_by(func.count(im.RepeatDefectAlert.id).desc(),
                      models.Machine.code).all())
    out, by_code = [], {}
    for code, area_code, alerts, repeat_ng, last_at in rows:
        entry = {"machine_code": code, "area_code": area_code,
                 "open_alerts": int(alerts), "repeat_ng_count": int(repeat_ng),
                 "last_alert_at": utc_iso(last_at)}
        out.append(entry)
        by_code[code] = int(alerts)
    return out, by_code


def _unavailable_section() -> dict:
    return {"available": False, "count": 0, "items": [], "source_tables": []}


def _expired_gauge_section(db: Session) -> dict:
    """Active gauges past calibration due date (expired from day after
    due date, matching app/gauge_service.py). The date is plant-local
    Asia/Kolkata (DEF-001): during Shift C 00:00-05:30 IST the UTC
    date still lags a day and would hide newly-expired gauges.
    Defensive if absent."""
    try:
        from .gauge_models import Gauge
    except Exception:
        return _unavailable_section()
    if "gauges" not in Base.metadata.tables:
        return _unavailable_section()
    today = today_ist()
    query = (db.query(Gauge)
             .filter(Gauge.is_active.is_(True),
                     Gauge.calibration_due_date.isnot(None),
                     Gauge.calibration_due_date < today))
    # count is the true total; items are capped for the TV board, so
    # count must never silently under-report expired gauges.
    total = query.count()
    rows = (query.order_by(Gauge.calibration_due_date, Gauge.code)
            .limit(50).all())
    items = [{"gauge_code": g.code, "gauge_name": g.name,
              "gauge_type": g.gauge_type,
              "calibration_due_date": g.calibration_due_date.isoformat(),
              "days_overdue": (today - g.calibration_due_date).days}
             for g in rows]
    return {"available": True, "count": total, "items": items,
            "source_tables": ["gauges"]}


def _pending_change_trigger_section(db: Session) -> dict:
    """Open (PENDING/CONFIRMED) change-triggered FPA requirements.
    Machine/area codes + status only — no operator names or remarks."""
    try:
        from .fpa_trigger_models import (OPEN_REQUIREMENT_STATUSES,
                                         FpaRequirement)
    except Exception:
        return _unavailable_section()
    if "fpa_requirements" not in Base.metadata.tables:
        return _unavailable_section()
    query = (db.query(FpaRequirement, models.Machine, models.ProductionArea)
             .join(models.Machine,
                   models.Machine.id == FpaRequirement.machine_id)
             .join(models.ProductionArea,
                   models.ProductionArea.id == FpaRequirement.area_id)
             .filter(FpaRequirement.status.in_(OPEN_REQUIREMENT_STATUSES)))
    total = query.count()  # true total; items capped for the TV board
    rows = (query.order_by(FpaRequirement.created_at, FpaRequirement.id)
            .limit(50).all())
    items = [{"machine_code": m.code, "area_code": a.code,
              "status": r.status,
              "reasons": [x for x in (r.reasons or [])
                          if isinstance(x, str)],
              "created_at": utc_iso(r.created_at)}
             for r, m, a in rows]
    return {"available": True, "count": total, "items": items,
            "source_tables": ["fpa_requirements"]}


def _iqc_counts(db: Session) -> dict:
    try:
        from .sqm_service import iqc_tv_counts
        return iqc_tv_counts(db)
    except Exception:
        return {"iqc_pending_count": 0, "iqc_rejected_today": 0}


def _shop_floor_payload_uncached(db: Session,
                                 recent_ng_limit: int = 10) -> dict:
    now = datetime.now(timezone.utc)
    areas = (db.query(models.ProductionArea)
             .options(load_only(models.ProductionArea.id,
                                models.ProductionArea.code,
                                models.ProductionArea.name,
                                models.ProductionArea.sort_order))
             .order_by(models.ProductionArea.sort_order,
                       models.ProductionArea.code).all())
    # Soft-deleted machines are gone from every other surface; the TV
    # must not count/show them either (41-machine board integrity).
    # Inactive-but-not-deleted machines still show as INACTIVE.
    machines = (db.query(models.Machine)
                .options(load_only(models.Machine.id,
                                   models.Machine.area_id,
                                   models.Machine.code,
                                   models.Machine.name,
                                   models.Machine.is_active,
                                   models.Machine.deleted_at))
                .filter(models.Machine.deleted_at.is_(None))
                .order_by(models.Machine.code).all())
    latest = _latest_inspection_per_machine(db)
    # Phase 2: PII-free open quarantine hold count per machine tile
    # (count only — never remarks, users, batch/lot or hold reasons).
    try:
        from .containment_service import holds_count_by_machine
        quarantine_by_machine = holds_count_by_machine(db)
    except Exception:
        quarantine_by_machine = {}
    # Phase 4: PII-free patrol missed count (count only — never slot
    # assignees, skip reasons or inspection ids on the TV feed).
    try:
        # Pure read: patrol_missed_snapshot() lazily syncs (writes +
        # commits) patrol slots, so the public TV GET mutated state
        # on every poll. The grouped missed query is read-only; slot
        # materialisation belongs to patrol routes/background sweep.
        from .patrol_service import patrol_missed_by_machine
        patrol_missed_by = patrol_missed_by_machine(db)
        patrol_missed_total = sum(patrol_missed_by.values())
    except Exception:
        patrol_missed_total = 0
        patrol_missed_by = {}
    repeat_machines, repeat_by_code = _repeat_defect_machines(db)
    first_pass_by_area = _first_pass_by_area(db)
    _fp_approved = sum(v["first_pass_approved"]
                       for v in first_pass_by_area.values())
    _fp_submitted = sum(v["submitted_count"]
                        for v in first_pass_by_area.values())
    plant_first_pass = {
        "first_pass_approved": _fp_approved,
        "submitted_count": _fp_submitted,
        "first_pass_rate": (round(_fp_approved / _fp_submitted, 4)
                            if _fp_submitted else None),
    }
    _empty_first_pass = {"first_pass_approved": 0, "submitted_count": 0,
                         "first_pass_rate": None}

    inspection_counts = {s: 0 for s in models.INSPECTION_STATUSES}
    for status, count in (db.query(models.Inspection.status, func.count())
                          .filter(models.Inspection.inspection_kind == "FPA")
                          .group_by(models.Inspection.status).all()):
        inspection_counts[status] = int(count)

    machine_counts = {s: 0 for s in DISPLAY_STATUSES}
    area_payloads = []
    under_inspection = []
    for area in areas:
        area_machines = [m for m in machines if m.area_id == area.id]
        area_counts = {s: 0 for s in DISPLAY_STATUSES}
        machine_rows = []
        for m in area_machines:
            insp = latest.get(m.id)
            display = _display_status(m, insp.status if insp else None)
            area_counts[display] += 1
            machine_counts[display] += 1
            row = {
                "machine_code": m.code,
                "machine_name": m.name,
                "area_code": area.code,
                "is_active": bool(m.is_active and m.deleted_at is None),
                "display_status": display,
                "latest_inspection": None if insp is None else {
                    "inspection_number": insp.inspection_number,
                    "status": insp.status,
                    "submitted_at": utc_iso(insp.submitted_at),
                    "created_at": utc_iso(insp.created_at),
                    "updated_at": utc_iso(insp.updated_at),
                },
                "open_repeat_defect_alerts": repeat_by_code.get(m.code, 0),
                "quarantine_holds_count": quarantine_by_machine.get(m.id, 0),
                "patrol_missed_count": patrol_missed_by.get(m.id, 0),
            }
            machine_rows.append(row)
            if display == "UNDER_INSPECTION":
                under_inspection.append({
                    "machine_code": m.code, "area_code": area.code,
                    "inspection_number": insp.inspection_number if insp else None,
                    "started_at": utc_iso(insp.created_at) if insp else None,
                })
        area_payloads.append({
            "area_code": area.code, "area_name": area.name,
            "machine_total": len(area_machines),
            "machine_status_counts": area_counts,
            "first_pass": first_pass_by_area.get(area.id,
                                                 dict(_empty_first_pass)),
            "machines": machine_rows,
        })

    # Recent NG checkpoints from submitted (non-draft) inspections only:
    # a draft verdict is not yet a floor-visible result.
    ng_rows = (db.query(models.InspectionCheckpoint, models.Inspection,
                        models.Machine, models.ProductionArea,
                        models.Checkpoint)
               .options(load_only(models.InspectionCheckpoint.id,
                                  models.InspectionCheckpoint.updated_at),
                        load_only(models.Inspection.id,
                                  models.Inspection.inspection_number,
                                  models.Inspection.status,
                                  models.Inspection.submitted_at),
                        load_only(models.Machine.id, models.Machine.code),
                        load_only(models.ProductionArea.id,
                                  models.ProductionArea.code),
                        load_only(models.Checkpoint.id,
                                  models.Checkpoint.code))
               .join(models.Inspection,
                     models.Inspection.id ==
                     models.InspectionCheckpoint.inspection_id)
               .join(models.Machine,
                     models.Machine.id == models.Inspection.machine_id)
               .join(models.ProductionArea,
                     models.ProductionArea.id == models.Inspection.area_id)
               .join(models.Checkpoint,
                     models.Checkpoint.id ==
                     models.InspectionCheckpoint.checkpoint_id)
               .filter(models.InspectionCheckpoint.verdict == "NG",
                       models.Inspection.status != "DRAFT",
                       models.Inspection.inspection_kind == "FPA")
               .order_by(models.Inspection.created_at.desc(),
                         models.InspectionCheckpoint.id.desc())
               .limit(recent_ng_limit).all())
    recent_ng = [{
        "checkpoint_code": cp.code,
        "machine_code": machine.code,
        "area_code": area.code,
        "inspection_number": insp.inspection_number,
        "inspection_status": insp.status,
        "submitted_at": utc_iso(insp.submitted_at),
        "recorded_at": utc_iso(result.updated_at),
    } for result, insp, machine, area, cp in ng_rows]

    return {
        "server_timestamp": utc_iso(now),
        "machine_total": len(machines),
        # Machine counts: sum == machine_total (reconciles with DB).
        "machine_status_counts": machine_counts,
        # Inspection-record counts by raw status (all records).
        "inspection_status_counts": inspection_counts,
        "inspection_total": sum(inspection_counts.values()),
        # Inspection-level first-pass (dashboard formula), plant-wide;
        # per-area figures ride on each area entry.
        "first_pass": plant_first_pass,
        "areas": area_payloads,
        "machines_under_inspection": under_inspection,
        "recent_ng_checkpoints": recent_ng,
        "repeat_defect_machines": repeat_machines,
        "expired_gauge_alerts": _expired_gauge_section(db),
        "pending_change_triggered_fpa": _pending_change_trigger_section(db),
        "quarantine_holds_count": sum(quarantine_by_machine.values()),
        "patrol_missed_count": patrol_missed_total,
        # SQM-2: counts only — never vendor/lot/PO/person data.
        **_iqc_counts(db),
    }


# --- TV payload cache -------------------------------------------------
# The wallboard polls every 15s per TV and the payload is ~15 queries
# incl. a recent-NG scan. Single-flight TTL cache (5s, inside the
# public Cache-Control max-age) following the dashboard-cache pattern
# (routers_platform): a one-query fingerprint (count + max(updated_at)
# per source table, as scalar subqueries in a single SELECT) validates
# the cached payload, so a mutation is visible on the next poll
# instead of only after TTL expiry, while a hit costs 1 query instead
# of the full payload build. TTL still bounds staleness for changes
# the fingerprint cannot see (bulk Core updates that skip updated_at,
# date rollover for expired-gauge/IQC-today sections, patrol sync).
_SHOP_FLOOR_CACHE: dict = {}
_SHOP_FLOOR_CACHE_TTL = 5.0
_SHOP_FLOOR_CACHE_LOCK = threading.Lock()
_SHOP_FLOOR_FINGERPRINT_TABLES = (
    "production_areas", "machines", "inspections",
    "inspection_checkpoints", "checkpoints", "quality_reviews",
    "repeat_defect_alerts", "gauges", "fpa_requirements",
    "quarantine_records", "patrol_schedules", "material_batches",
    "iqc_inspections",
)


def _shop_floor_fingerprint(db: Session):
    cols = []
    for name in _SHOP_FLOOR_FINGERPRINT_TABLES:
        table = Base.metadata.tables.get(name)
        if table is None:
            continue
        cols.append(select(func.count()).select_from(table)
                    .scalar_subquery())
        if "updated_at" in table.c:
            cols.append(select(func.max(table.c.updated_at))
                        .select_from(table).scalar_subquery())
    if not cols:
        return ()
    return tuple(str(v) for v in db.execute(select(*cols)).one())


def _clear_shop_floor_cache() -> None:
    """Test/reset hook (mirrors _DASHBOARD_CACHE.clear() in conftest)."""
    with _SHOP_FLOOR_CACHE_LOCK:
        _SHOP_FLOOR_CACHE.clear()


def shop_floor_payload(db: Session, recent_ng_limit: int = 10) -> dict:
    bind = db.bind
    key = (id(bind), str(bind.url) if bind is not None else None,
           recent_ng_limit)
    try:
        fingerprint = _shop_floor_fingerprint(db)
    except Exception:
        # A source table missing from this deployment must not break
        # the feed: the uncached build degrades those sections to
        # unavailable. Skip caching entirely in that case.
        db.rollback()
        return _shop_floor_payload_uncached(
            db, recent_ng_limit=recent_ng_limit)
    now = time.monotonic()
    with _SHOP_FLOOR_CACHE_LOCK:
        hit = _SHOP_FLOOR_CACHE.get(key)
        if hit is not None and hit[0] > now and hit[1] == fingerprint:
            return copy.deepcopy(hit[2])
    # Single-flight: one thread rebuilds while others wait, then
    # re-check (a waiter whose fingerprint matches the fresh entry
    # reuses it instead of rebuilding).
    with _SHOP_FLOOR_CACHE_LOCK:
        hit = _SHOP_FLOOR_CACHE.get(key)
        now = time.monotonic()
        if hit is not None and hit[0] > now and hit[1] == fingerprint:
            return copy.deepcopy(hit[2])
        payload = _shop_floor_payload_uncached(
            db, recent_ng_limit=recent_ng_limit)
        # Fingerprint AFTER the build too: patrol sync inside the
        # build may write rows, and storing the pre-build fingerprint
        # would make the next poll miss once for no data change.
        try:
            stored_fingerprint = _shop_floor_fingerprint(db)
        except Exception:
            stored_fingerprint = fingerprint
        _SHOP_FLOOR_CACHE[key] = (
            time.monotonic() + _SHOP_FLOOR_CACHE_TTL,
            stored_fingerprint, copy.deepcopy(payload))
        return payload


@router.get("/dashboard/shop-floor", response_model=dict)
def shop_floor(recent_ng_limit: int = Query(10, ge=1, le=50),
               user: models.User = Depends(
                   require_permission("dashboard:read")),
               db: Session = Depends(get_db)):
    """Read-only TV feed. dashboard:read only; no personal data.
    Unchanged for mobile/home; the no-login wallboard uses /public."""
    return shop_floor_payload(db, recent_ng_limit=recent_ng_limit)


# Change-trigger reasons are enum codes (MOULD_CHANGE, ...). Anything
# else in that JSON column is dropped from the public variant so free
# text can never leak to an unauthenticated client.
_PUBLIC_REASON = re.compile(r"^[A-Z][A-Z0-9_]*$")


def public_shop_floor_payload(db: Session,
                              recent_ng_limit: int = 10) -> dict:
    """No-login wallboard payload, rebuilt from an explicit allowlist.

    Only machine/area/checkpoint/gauge codes+names, statuses, aggregate
    counts/rates and timestamps survive. Stripped vs the authenticated
    payload: every inspection_number (latest/under-inspection/recent-NG),
    gauge_name, and source_tables (internal table names). No usernames,
    inspector/reviewer identity, remarks, barcodes, batch/lot, part
    numbers, photos or secrets exist in either payload; the allowlist
    keeps it that way if the authenticated payload grows."""
    full = shop_floor_payload(db, recent_ng_limit=recent_ng_limit)

    def first_pass(fp: dict) -> dict:
        return {"first_pass_approved": fp["first_pass_approved"],
                "submitted_count": fp["submitted_count"],
                "first_pass_rate": fp["first_pass_rate"]}

    areas = []
    for area in full["areas"]:
        machines = []
        for m in area["machines"]:
            latest = m["latest_inspection"]
            machines.append({
                "machine_code": m["machine_code"],
                "machine_name": m["machine_name"],
                "area_code": m["area_code"],
                "is_active": m["is_active"],
                "display_status": m["display_status"],
                "latest_inspection": None if latest is None else {
                    "status": latest["status"],
                    "submitted_at": latest["submitted_at"],
                    "created_at": latest["created_at"],
                    "updated_at": latest["updated_at"],
                },
                "open_repeat_defect_alerts":
                    m["open_repeat_defect_alerts"],
                "quarantine_holds_count": m.get(
                    "quarantine_holds_count", 0),
                "patrol_missed_count": m.get("patrol_missed_count", 0),
            })
        areas.append({
            "area_code": area["area_code"],
            "area_name": area["area_name"],
            "machine_total": area["machine_total"],
            "machine_status_counts": dict(area["machine_status_counts"]),
            "first_pass": first_pass(area["first_pass"]),
            "machines": machines,
        })

    gauges = full["expired_gauge_alerts"]
    pending = full["pending_change_triggered_fpa"]
    return {
        "server_timestamp": full["server_timestamp"],
        "machine_total": full["machine_total"],
        "machine_status_counts": dict(full["machine_status_counts"]),
        "inspection_status_counts": dict(full["inspection_status_counts"]),
        "inspection_total": full["inspection_total"],
        "first_pass": first_pass(full["first_pass"]),
        "areas": areas,
        "machines_under_inspection": [{
            "machine_code": r["machine_code"],
            "area_code": r["area_code"],
            "started_at": r["started_at"],
        } for r in full["machines_under_inspection"]],
        "recent_ng_checkpoints": [{
            "checkpoint_code": r["checkpoint_code"],
            "machine_code": r["machine_code"],
            "area_code": r["area_code"],
            "inspection_status": r["inspection_status"],
            "submitted_at": r["submitted_at"],
            "recorded_at": r["recorded_at"],
        } for r in full["recent_ng_checkpoints"]],
        "repeat_defect_machines": [{
            "machine_code": r["machine_code"],
            "area_code": r["area_code"],
            "open_alerts": r["open_alerts"],
            "repeat_ng_count": r["repeat_ng_count"],
            "last_alert_at": r["last_alert_at"],
        } for r in full["repeat_defect_machines"]],
        "expired_gauge_alerts": {
            "available": gauges["available"],
            "count": gauges["count"],
            "items": [{
                "gauge_code": g["gauge_code"],
                "gauge_type": g["gauge_type"],
                "calibration_due_date": g["calibration_due_date"],
                "days_overdue": g["days_overdue"],
            } for g in gauges["items"]],
            "source_tables": [],
        },
        "pending_change_triggered_fpa": {
            "available": pending["available"],
            "count": pending["count"],
            "items": [{
                "machine_code": r["machine_code"],
                "area_code": r["area_code"],
                "status": r["status"],
                "reasons": [x for x in r["reasons"]
                            if _PUBLIC_REASON.match(x)],
                "created_at": r["created_at"],
            } for r in pending["items"]],
            "source_tables": [],
        },
        "quarantine_holds_count": full.get("quarantine_holds_count", 0),
        "patrol_missed_count": full.get("patrol_missed_count", 0),
        "iqc_pending_count": full.get("iqc_pending_count", 0),
        "iqc_rejected_today": full.get("iqc_rejected_today", 0),
    }


@router.get("/dashboard/shop-floor/public", response_model=dict)
def shop_floor_public(response: Response,
                      recent_ng_limit: int = Query(10, ge=1, le=50),
                      db: Session = Depends(get_db)):
    """Factory TV wallboard feed — NO login (Ajju explicit).

    Read-only, allowlist-sanitized (see public_shop_floor_payload):
    machine/area/status/counts/rates/timestamps only, zero PII and no
    inspection numbers. Covered by the global per-IP rate limiter;
    short public cache so several TVs behind one proxy share a fetch
    while the 15s client poll still sees fresh data."""
    response.headers["Cache-Control"] = (
        "public, max-age=5, stale-while-revalidate=10")
    return public_shop_floor_payload(db, recent_ng_limit=recent_ng_limit)
