"""COPQ Cockpit service (Module 3).

Honest-money rules enforced here, not in the clients:
- No configured cost -> UNPRICED entry, total NULL. Summaries return
  total_inr NULL (rendered "No Data (N events)") when nothing in the
  period is priced — never a fake Rs.0.
- Priced history is immutable: entries snapshot unit cost at event
  time; a later Cost Master / rate row only prices new events, plus
  (optionally, audited) entries still UNPRICED.
- Demo costs propagate is_demo onto the entries they price so every
  surface can badge DEMO COSTS.
- Periods are IST calendar periods; quarter/FY follow the Indian
  financial year (April-March).
"""
import io
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import copq_models as cm
from . import models
from .deps import ApiError, decode_cursor, encode_cursor
from .services import audit

IST = ZoneInfo("Asia/Kolkata")
PERIODS = ("7d", "30d", "quarter", "fy")
_CENT = Decimal("0.01")


def today_ist() -> date:
    return datetime.now(IST).date()


def _money(value) -> str | None:
    if value is None:
        return None
    return str(Decimal(str(value)).quantize(_CENT,
                                             rounding=ROUND_HALF_UP))


def _dec(value, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ApiError(422, "VALIDATION_ERROR", f"{field} is required",
                       {"fields": {field: ["required"]}})
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a number",
                       {"fields": {field: ["must be a number"]}})
    if not out.is_finite():
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be a finite number",
                       {"fields": {field: ["must be finite"]}})
    return out


def fy_label(day: date) -> str:
    start_year = day.year if day.month >= 4 else day.year - 1
    return f"FY {start_year}-{str(start_year + 1)[-2:]}"


def period_bounds(period: str, today: date | None = None):
    """(date_from, date_to) inclusive, IST. Quarter/FY are Indian
    financial (Apr-Mar): Q1 Apr-Jun, Q2 Jul-Sep, Q3 Oct-Dec,
    Q4 Jan-Mar."""
    today = today or today_ist()
    period = str(period or "30d").strip().lower()
    if period == "7d":
        return period, today - timedelta(days=6), today
    if period == "30d":
        return period, today - timedelta(days=29), today
    if period == "fy":
        start = date(today.year if today.month >= 4 else today.year - 1,
                     4, 1)
        return period, start, today
    if period == "quarter":
        # Months since April, in quarters of three.
        offset = (today.month - 4) % 12
        q_start_month = ((today.month - 1 - (offset % 3)) % 12) + 1
        q_start_year = today.year if q_start_month <= today.month \
            else today.year - 1
        return period, date(q_start_year, q_start_month, 1), today
    raise ApiError(422, "VALIDATION_ERROR", "Unknown period",
                   {"fields": {"period": ["7d, 30d, quarter or fy"]}})


# ---------------- cost lookup (effective-dated) ----------------

def cost_master_for(db: Session, part_id, on: date):
    if not part_id:
        return None
    return (db.query(cm.PartCostMaster)
            .filter(cm.PartCostMaster.part_id == part_id,
                    cm.PartCostMaster.effective_from <= on)
            .order_by(cm.PartCostMaster.effective_from.desc(),
                      cm.PartCostMaster.created_at.desc(),
                      cm.PartCostMaster.id.desc())
            .first())


def rate_for(db: Session, rate_type: str, area_id, on: date):
    """Area-specific rate wins over the plant-wide (area NULL) rate;
    within each tier the latest effective row wins."""
    rows = (db.query(cm.CopqCostRate)
            .filter(cm.CopqCostRate.rate_type == rate_type,
                    cm.CopqCostRate.effective_from <= on,
                    or_(cm.CopqCostRate.area_id == area_id,
                        cm.CopqCostRate.area_id.is_(None)))
            .order_by(cm.CopqCostRate.effective_from.desc(),
                      cm.CopqCostRate.created_at.desc(),
                      cm.CopqCostRate.id.desc())
            .all())
    for row in rows:
        if area_id is not None and row.area_id == area_id:
            return row
    return rows[0] if rows else None


# ---------------- ledger writes (source hooks) ----------------

def _existing(db: Session, source_type, source_id, category):
    return (db.query(cm.CopqLedgerEntry)
            .filter_by(source_type=source_type, source_id=str(source_id),
                       cost_category=category)
            .first())


def record_entry(db: Session, *, failure_bucket, cost_category,
                 source_type, source_id, part_id=None, machine_id=None,
                 area_id=None, defect_label=None, qty=Decimal("0"),
                 hours=None, unit_cost_snapshot=None, total_inr=None,
                 is_demo=False, event_date=None, created_by=None):
    """Idempotent ledger insert keyed by the UNIQUE source triple.
    Returns (entry, created). A replay returns the original entry
    untouched — priced history is never rewritten by a retry."""
    existing = _existing(db, source_type, source_id, cost_category)
    if existing is not None:
        return existing, False
    priced = total_inr is not None
    entry = cm.CopqLedgerEntry(
        failure_bucket=failure_bucket, cost_category=cost_category,
        source_type=source_type, source_id=str(source_id),
        part_id=part_id, machine_id=machine_id, area_id=area_id,
        defect_label=(str(defect_label).strip()[:255]
                      if defect_label else None),
        qty=Decimal(str(qty)), hours=hours,
        unit_cost_snapshot=unit_cost_snapshot,
        total_inr=(Decimal(str(total_inr)).quantize(
            _CENT, rounding=ROUND_HALF_UP) if priced else None),
        cost_status="PRICED" if priced else "UNPRICED",
        is_demo=bool(is_demo), event_date=event_date or today_ist(),
        created_by=created_by)
    try:
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        # Concurrent identical source event won the unique constraint.
        existing = _existing(db, source_type, source_id, cost_category)
        if existing is None:
            raise
        return existing, False
    return entry, True


def record_containment_disposal(db: Session, user, record, disposition,
                                qty, client_event_id, rework_hours=None):
    """Hook from containment_service.dispose_hold (same transaction).

    SCRAP  -> qty x (standard cost - salvage) from the Cost Master
              effective on the event date; no master -> UNPRICED.
    REWORK -> rework_hours x REWORK_HR rate (area rate wins); hours
              not recorded or no rate -> UNPRICED (hours kept when
              known so a later rate can re-price it).
    IQC-sourced holds are supplier-caused: EXTERNAL bucket; manual
    containment is INTERNAL. Other dispositions cost nothing here.
    """
    if disposition not in ("SCRAP", "REWORK"):
        return None
    event_date = today_ist()
    bucket = "EXTERNAL" if str(getattr(record, "source_type", "")
                               ).startswith("IQC") else "INTERNAL"
    common = dict(
        failure_bucket=bucket, source_type="QUARANTINE_DISPOSITION",
        source_id=str(client_event_id), part_id=record.part_id,
        machine_id=record.machine_id, area_id=record.area_id,
        defect_label=record.reason, qty=Decimal(str(qty)),
        event_date=event_date,
        created_by=user.id if user is not None else None)
    if disposition == "SCRAP":
        master = cost_master_for(db, record.part_id, event_date)
        if master is None:
            entry, _ = record_entry(db, cost_category="SCRAP", **common)
            return entry
        net_unit = (Decimal(str(master.standard_cost_inr))
                    - Decimal(str(master.salvage_value_inr)))
        entry, _ = record_entry(
            db, cost_category="SCRAP", unit_cost_snapshot=net_unit,
            total_inr=Decimal(str(qty)) * net_unit,
            is_demo=master.is_demo, **common)
        return entry
    hours = None
    if rework_hours is not None:
        hours = Decimal(str(rework_hours))
    rate = rate_for(db, "REWORK_HR", record.area_id, event_date)
    if hours is None or rate is None:
        entry, _ = record_entry(db, cost_category="REWORK", hours=hours,
                                **common)
        return entry
    entry, _ = record_entry(
        db, cost_category="REWORK", hours=hours,
        unit_cost_snapshot=Decimal(str(rate.rate_inr_per_hr)),
        total_inr=hours * Decimal(str(rate.rate_inr_per_hr)),
        is_demo=rate.is_demo, **common)
    return entry


# ---------------- configure (QM only, audited) ----------------

def _parse_date(value, field="effective_from") -> date:
    if value is None or value == "":
        return today_ist()
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"{field} must be YYYY-MM-DD",
                       {"fields": {field: ["must be YYYY-MM-DD"]}})


def create_cost_master(db: Session, user, payload: dict) -> dict:
    part_id = payload.get("part_id")
    part = db.get(models.Part, part_id) if part_id else None
    if part is None:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown part",
                       {"fields": {"part_id": ["unknown part"]}})
    standard = _dec(payload.get("standard_cost_inr"),
                    "standard_cost_inr")
    salvage = _dec(payload.get("salvage_value_inr", 0),
                   "salvage_value_inr")
    if standard <= 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       "standard_cost_inr must be greater than zero",
                       {"fields": {"standard_cost_inr": ["> 0"]}})
    if salvage < 0 or salvage > standard:
        raise ApiError(422, "VALIDATION_ERROR",
                       "salvage_value_inr must be between 0 and the "
                       "standard cost",
                       {"fields": {"salvage_value_inr":
                                   ["0 <= salvage <= standard"]}})
    effective = _parse_date(payload.get("effective_from"))
    row = cm.PartCostMaster(
        part_id=part.id, standard_cost_inr=standard,
        salvage_value_inr=salvage, effective_from=effective,
        is_demo=bool(payload.get("is_demo")), updated_by=user.id)
    db.add(row)
    db.flush()
    repriced = 0
    if payload.get("reprice_unpriced"):
        repriced = _reprice_unpriced_scrap(db, row)
    audit(db, user, "COPQ_COST_MASTER_CREATED", "part_cost_master",
          row.id,
          after={"part_id": str(part.id),
                 "part_number": part.part_number,
                 "standard_cost_inr": _money(standard),
                 "salvage_value_inr": _money(salvage),
                 "effective_from": effective.isoformat(),
                 "is_demo": row.is_demo,
                 "repriced_unpriced": repriced})
    return {**cost_master_out(row, part), "repriced_unpriced": repriced}


def _reprice_unpriced_scrap(db: Session, master) -> int:
    """Price still-UNPRICED scrap for this part on/after the new
    master's effective date. Priced history is never touched."""
    net_unit = (Decimal(str(master.standard_cost_inr))
                - Decimal(str(master.salvage_value_inr)))
    rows = (db.query(cm.CopqLedgerEntry)
            .filter(cm.CopqLedgerEntry.part_id == master.part_id,
                    cm.CopqLedgerEntry.cost_category == "SCRAP",
                    cm.CopqLedgerEntry.cost_status == "UNPRICED",
                    cm.CopqLedgerEntry.event_date
                    >= master.effective_from)
            .all())
    for entry in rows:
        entry.unit_cost_snapshot = net_unit
        entry.total_inr = (Decimal(str(entry.qty)) * net_unit).quantize(
            _CENT, rounding=ROUND_HALF_UP)
        entry.cost_status = "PRICED"
        entry.is_demo = master.is_demo
    db.flush()
    return len(rows)


def create_rate(db: Session, user, payload: dict) -> dict:
    rate_type = str(payload.get("rate_type") or "").strip().upper()
    if rate_type not in cm.RATE_TYPES:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown rate_type",
                       {"fields": {"rate_type":
                                   ["REWORK_HR, SORT_HR or MACHINE_HR"]}})
    area = None
    if payload.get("area_id"):
        area = db.get(models.ProductionArea, payload["area_id"])
        if area is None:
            raise ApiError(422, "VALIDATION_ERROR", "Unknown area",
                           {"fields": {"area_id": ["unknown area"]}})
    rate = _dec(payload.get("rate_inr_per_hr"), "rate_inr_per_hr")
    if rate <= 0:
        raise ApiError(422, "VALIDATION_ERROR",
                       "rate_inr_per_hr must be greater than zero",
                       {"fields": {"rate_inr_per_hr": ["> 0"]}})
    effective = _parse_date(payload.get("effective_from"))
    row = cm.CopqCostRate(
        rate_type=rate_type, area_id=area.id if area else None,
        rate_inr_per_hr=rate, effective_from=effective,
        is_demo=bool(payload.get("is_demo")), updated_by=user.id)
    db.add(row)
    db.flush()
    repriced = 0
    if payload.get("reprice_unpriced"):
        repriced = _reprice_unpriced_rate(db, row)
    audit(db, user, "COPQ_RATE_CREATED", "copq_cost_rate", row.id,
          after={"rate_type": rate_type,
                 "area_id": str(area.id) if area else None,
                 "rate_inr_per_hr": _money(rate),
                 "effective_from": effective.isoformat(),
                 "is_demo": row.is_demo,
                 "repriced_unpriced": repriced})
    return {**rate_out(row, area), "repriced_unpriced": repriced}


_RATE_CATEGORY = {"REWORK_HR": "REWORK", "SORT_HR": "SORTING",
                  "MACHINE_HR": "DOWNTIME"}


def _reprice_unpriced_rate(db: Session, rate_row) -> int:
    category = _RATE_CATEGORY[rate_row.rate_type]
    query = (db.query(cm.CopqLedgerEntry)
             .filter(cm.CopqLedgerEntry.cost_category == category,
                     cm.CopqLedgerEntry.cost_status == "UNPRICED",
                     cm.CopqLedgerEntry.hours.isnot(None),
                     cm.CopqLedgerEntry.event_date
                     >= rate_row.effective_from))
    if rate_row.area_id is not None:
        query = query.filter(
            cm.CopqLedgerEntry.area_id == rate_row.area_id)
    rows = query.all()
    for entry in rows:
        entry.unit_cost_snapshot = Decimal(
            str(rate_row.rate_inr_per_hr))
        entry.total_inr = (
            Decimal(str(entry.hours))
            * Decimal(str(rate_row.rate_inr_per_hr))).quantize(
                _CENT, rounding=ROUND_HALF_UP)
        entry.cost_status = "PRICED"
        entry.is_demo = rate_row.is_demo
    db.flush()
    return len(rows)


# ---------------- read models ----------------

def cost_master_out(row, part=None) -> dict:
    return {
        "id": str(row.id), "part_id": str(row.part_id),
        "part_number": part.part_number if part else None,
        "part_name": part.name if part else None,
        "standard_cost_inr": _money(row.standard_cost_inr),
        "salvage_value_inr": _money(row.salvage_value_inr),
        "effective_from": row.effective_from.isoformat(),
        "is_demo": bool(row.is_demo),
        "updated_by": str(row.updated_by) if row.updated_by else None,
    }


def rate_out(row, area=None) -> dict:
    return {
        "id": str(row.id), "rate_type": row.rate_type,
        "area_id": str(row.area_id) if row.area_id else None,
        "area_name": area.name if area else None,
        "rate_inr_per_hr": _money(row.rate_inr_per_hr),
        "effective_from": row.effective_from.isoformat(),
        "is_demo": bool(row.is_demo),
        "updated_by": str(row.updated_by) if row.updated_by else None,
    }


def entry_out(entry, part=None, machine=None) -> dict:
    return {
        "id": str(entry.id),
        "failure_bucket": entry.failure_bucket,
        "cost_category": entry.cost_category,
        "source_type": entry.source_type,
        "source_id": entry.source_id,
        "part_id": str(entry.part_id) if entry.part_id else None,
        "part_number": part.part_number if part else None,
        "machine_id": (str(entry.machine_id)
                       if entry.machine_id else None),
        "machine_code": machine.code if machine else None,
        "defect_label": entry.defect_label,
        "qty": str(Decimal(str(entry.qty)).normalize()),
        "hours": (str(Decimal(str(entry.hours)).normalize())
                  if entry.hours is not None else None),
        "unit_cost_snapshot": _money(entry.unit_cost_snapshot),
        "total_inr": _money(entry.total_inr),
        "cost_status": entry.cost_status,
        "is_demo": bool(entry.is_demo),
        "event_date": entry.event_date.isoformat(),
    }


def list_cost_masters(db: Session) -> list[dict]:
    rows = (db.query(cm.PartCostMaster, models.Part)
            .join(models.Part,
                  models.Part.id == cm.PartCostMaster.part_id)
            .order_by(cm.PartCostMaster.effective_from.desc(),
                      cm.PartCostMaster.created_at.desc())
            .limit(500).all())
    return [cost_master_out(r, p) for r, p in rows]


def list_rates(db: Session) -> list[dict]:
    rows = (db.query(cm.CopqCostRate, models.ProductionArea)
            .outerjoin(models.ProductionArea,
                       models.ProductionArea.id
                       == cm.CopqCostRate.area_id)
            .order_by(cm.CopqCostRate.effective_from.desc(),
                      cm.CopqCostRate.created_at.desc())
            .limit(500).all())
    return [rate_out(r, a) for r, a in rows]


def _period_query(db: Session, date_from: date, date_to: date):
    return (db.query(cm.CopqLedgerEntry)
            .filter(cm.CopqLedgerEntry.event_date >= date_from,
                    cm.CopqLedgerEntry.event_date <= date_to))


def _aggregate(rows):
    """(total Decimal|None, priced, unpriced, demo) — total is None
    when nothing is priced, so clients render No Data, not Rs.0."""
    priced = [r for r in rows if r.cost_status == "PRICED"]
    total = (sum((Decimal(str(r.total_inr)) for r in priced),
                 Decimal("0")) if priced else None)
    return total, len(priced), len(rows) - len(priced), \
        any(r.is_demo for r in priced)


def summary(db: Session, period: str = "30d") -> dict:
    period, date_from, date_to = period_bounds(period)
    rows = _period_query(db, date_from, date_to).all()
    total, priced, unpriced, demo = _aggregate(rows)
    by_category = {}
    for category in cm.COST_CATEGORIES:
        cat_rows = [r for r in rows if r.cost_category == category]
        cat_total, cat_priced, cat_unpriced, _ = _aggregate(cat_rows)
        by_category[category] = {
            "total_inr": _money(cat_total),
            "event_count": len(cat_rows),
            "priced_count": cat_priced,
            "unpriced_count": cat_unpriced,
        }
    by_bucket = {}
    for bucket in cm.FAILURE_BUCKETS:
        bucket_rows = [r for r in rows if r.failure_bucket == bucket]
        bucket_total, _, bucket_unpriced, _ = _aggregate(bucket_rows)
        by_bucket[bucket] = {
            "total_inr": _money(bucket_total),
            "event_count": len(bucket_rows),
            "unpriced_count": bucket_unpriced,
        }
    top = pareto(db, period=period, group_by="defect", limit=1)["rows"]
    return {
        "period": period,
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "fy_label": fy_label(date_to),
        "timezone": "Asia/Kolkata",
        "total_inr": _money(total),
        "event_count": len(rows),
        "priced_count": priced,
        "unpriced_count": unpriced,
        "demo_costs": demo,
        "by_category": by_category,
        "by_bucket": by_bucket,
        "top_driver": top[0] if top else None,
    }


def pareto(db: Session, period: str = "30d", group_by: str = "defect",
           limit: int = 5) -> dict:
    period, date_from, date_to = period_bounds(period)
    group_by = str(group_by or "defect").strip().lower()
    if group_by not in ("defect", "machine", "part"):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown group_by",
                       {"fields": {"group_by":
                                   ["defect, machine or part"]}})
    limit = max(1, min(int(limit or 5), 50))
    rows = _period_query(db, date_from, date_to).all()
    total, priced, unpriced, demo = _aggregate(rows)
    parts = {p.id: p for p in db.query(models.Part).filter(
        models.Part.id.in_({r.part_id for r in rows if r.part_id})
    ).all()} if any(r.part_id for r in rows) else {}
    machines = {m.id: m for m in db.query(models.Machine).filter(
        models.Machine.id.in_(
            {r.machine_id for r in rows if r.machine_id})
    ).all()} if any(r.machine_id for r in rows) else {}

    def key_label(row):
        if group_by == "machine":
            machine = machines.get(row.machine_id)
            if machine is None:
                return "none", "No machine"
            return str(machine.id), f"{machine.code} · {machine.name}"
        if group_by == "part":
            part = parts.get(row.part_id)
            if part is None:
                return "none", "No part"
            return str(part.id), f"{part.part_number} · {part.name}"
        label = (row.defect_label or "").strip() or "Unspecified defect"
        return label, label

    groups: dict[str, dict] = {}
    for row in rows:
        key, label = key_label(row)
        group = groups.setdefault(key, {
            "key": key, "label": label, "_total": None,
            "event_count": 0, "priced_count": 0, "unpriced_count": 0})
        group["event_count"] += 1
        if row.cost_status == "PRICED":
            group["priced_count"] += 1
            group["_total"] = (group["_total"] or Decimal("0")) \
                + Decimal(str(row.total_inr))
        else:
            group["unpriced_count"] += 1
    ordered = sorted(
        groups.values(),
        key=lambda g: (g["_total"] is None,
                       -(g["_total"] or Decimal("0")), g["label"]))
    out_rows = []
    cumulative = Decimal("0")
    for group in ordered[:limit]:
        group_total = group.pop("_total")
        share = None
        cumulative_pct = None
        if group_total is not None and total:
            share = float((group_total / total * 100).quantize(
                _CENT, rounding=ROUND_HALF_UP))
            cumulative += group_total
            cumulative_pct = float((cumulative / total * 100).quantize(
                _CENT, rounding=ROUND_HALF_UP))
        out_rows.append({
            **group, "total_inr": _money(group_total),
            "share_pct": share, "cumulative_pct": cumulative_pct})
    return {
        "period": period, "group_by": group_by,
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_inr": _money(total), "priced_count": priced,
        "unpriced_count": unpriced, "demo_costs": demo,
        "rows": out_rows,
    }


def ledger_page(db: Session, status: str = "ALL", cursor: str | None = None,
                limit: int = 50) -> dict:
    status = str(status or "ALL").strip().upper()
    if status not in ("ALL", "PRICED", "UNPRICED"):
        raise ApiError(422, "VALIDATION_ERROR", "Unknown status",
                       {"fields": {"status": ["ALL or UNPRICED"]}})
    limit = max(1, min(int(limit or 50), 200))
    query = db.query(cm.CopqLedgerEntry)
    if status != "ALL":
        query = query.filter(cm.CopqLedgerEntry.cost_status == status)
    if cursor:
        parts = decode_cursor(cursor)
        try:
            cursor_date = date.fromisoformat(parts[0])
            cursor_created = datetime.fromisoformat(parts[1])
            if cursor_created.tzinfo is None:
                cursor_created = cursor_created.replace(
                    tzinfo=timezone.utc)
            cursor_id = uuid.UUID(parts[2])
        except (IndexError, ValueError):
            raise ApiError(422, "VALIDATION_ERROR", "Invalid cursor",
                           {"fields": {"cursor": ["invalid"]}})
        entry = cm.CopqLedgerEntry
        query = query.filter(or_(
            entry.event_date < cursor_date,
            (entry.event_date == cursor_date)
            & (entry.created_at < cursor_created),
            (entry.event_date == cursor_date)
            & (entry.created_at == cursor_created)
            & (entry.id < cursor_id)))
    rows = (query.order_by(cm.CopqLedgerEntry.event_date.desc(),
                           cm.CopqLedgerEntry.created_at.desc(),
                           cm.CopqLedgerEntry.id.desc())
            .limit(limit + 1).all())
    has_more = len(rows) > limit
    page = rows[:limit]
    parts = {p.id: p for p in db.query(models.Part).filter(
        models.Part.id.in_({r.part_id for r in page if r.part_id})
    ).all()} if any(r.part_id for r in page) else {}
    machines = {m.id: m for m in db.query(models.Machine).filter(
        models.Machine.id.in_(
            {r.machine_id for r in page if r.machine_id})
    ).all()} if any(r.machine_id for r in page) else {}
    next_cursor = None
    if has_more and page:
        last = page[-1]
        created = last.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        next_cursor = encode_cursor(last.event_date.isoformat(),
                                    created.isoformat(), str(last.id))
    return {
        "data": [entry_out(r, parts.get(r.part_id),
                           machines.get(r.machine_id)) for r in page],
        "next_cursor": next_cursor, "has_more": has_more,
    }


# ---------------- export (reports patterns) ----------------

_EXPORT_HEADERS = ["Event date", "Bucket", "Category", "Defect",
                   "Part", "Machine", "Qty", "Hours",
                   "Unit cost (INR)", "Total (INR)", "Status", "Demo"]


def _export_rows(db: Session, period: str):
    period, date_from, date_to = period_bounds(period)
    rows = (_period_query(db, date_from, date_to)
            .order_by(cm.CopqLedgerEntry.event_date,
                      cm.CopqLedgerEntry.created_at)
            .limit(5000).all())
    parts = {p.id: p for p in db.query(models.Part).filter(
        models.Part.id.in_({r.part_id for r in rows if r.part_id})
    ).all()} if any(r.part_id for r in rows) else {}
    machines = {m.id: m for m in db.query(models.Machine).filter(
        models.Machine.id.in_(
            {r.machine_id for r in rows if r.machine_id})
    ).all()} if any(r.machine_id for r in rows) else {}
    total, priced, unpriced, demo = _aggregate(rows)
    lines = []
    for row in rows:
        part = parts.get(row.part_id)
        machine = machines.get(row.machine_id)
        lines.append([
            row.event_date.isoformat(), row.failure_bucket,
            row.cost_category, row.defect_label or "",
            part.part_number if part else "",
            machine.code if machine else "",
            str(Decimal(str(row.qty)).normalize()),
            (str(Decimal(str(row.hours)).normalize())
             if row.hours is not None else ""),
            _money(row.unit_cost_snapshot) or "",
            # UNPRICED stays blank + status, never 0.
            _money(row.total_inr) or "",
            row.cost_status, "DEMO" if row.is_demo else "",
        ])
    meta = {
        "period": period, "date_from": date_from, "date_to": date_to,
        "total_inr": total, "priced": priced, "unpriced": unpriced,
        "demo": demo, "event_count": len(rows),
    }
    return meta, lines


def _export_title(meta) -> str:
    total = (_money(meta["total_inr"]) if meta["total_inr"] is not None
             else f"No Data ({meta['event_count']} events)")
    title = (f"COPQ Cockpit {meta['date_from']} to {meta['date_to']} "
             f"({fy_label(meta['date_to'])}) - Total INR {total} - "
             f"{meta['priced']} priced, {meta['unpriced']} UNPRICED")
    if meta["demo"]:
        title += " - DEMO COSTS"
    return title


def build_export_xlsx(db: Session, period: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    from .reports import _safe
    meta, lines = _export_rows(db, period)
    wb = Workbook()
    ws = wb.active
    ws.title = "COPQ Ledger"
    ws.append([_safe(_export_title(meta))])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Generated {datetime.now(IST).strftime('%Y-%m-%d %H:%M IST')}"])
    ws.append([])
    ws.append(_EXPORT_HEADERS)
    fill = PatternFill("solid", fgColor="1F4E79")
    for cell in ws[4]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
    for line in lines:
        ws.append([_safe(v) for v in line])
    for idx in range(1, len(_EXPORT_HEADERS) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 16
    ws.freeze_panes = "A5"
    if lines:
        ws.auto_filter.ref = f"A4:L{4 + len(lines)}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_export_pdf(db: Session, period: str) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    from .reports import _pdf_text
    meta, lines = _export_rows(db, period)
    buf = io.BytesIO()
    page = landscape(A4)
    c = canvas.Canvas(buf, pagesize=page)
    width, height = page
    replaced = False

    def draw(x, y, text):
        nonlocal replaced
        safe, was = _pdf_text(text)
        replaced = replaced or was
        c.drawString(x, y, safe)

    def header():
        y = height - 16 * mm
        c.setFont("Helvetica-Bold", 14)
        draw(14 * mm, y, "Digital FPA Inspection System")
        y -= 7 * mm
        c.setFont("Helvetica-Bold", 11)
        draw(14 * mm, y, _export_title(meta)[:130])
        y -= 6 * mm
        c.setFont("Helvetica", 9)
        draw(14 * mm, y,
             f"Generated {datetime.now(IST).strftime('%Y-%m-%d %H:%M IST')}"
             " - UNPRICED events carry no total (never Rs.0)")
        return y - 8 * mm

    y = header()
    c.setFont("Helvetica-Bold", 8.5)
    draw(14 * mm, y, "  ".join(f"{h:<13}" for h in _EXPORT_HEADERS))
    y -= 5.5 * mm
    c.setFont("Helvetica", 8.5)
    if not lines:
        draw(14 * mm, y, "No Data (0 events) in this period.")
        y -= 5.5 * mm
    for line in lines:
        if y < 16 * mm:
            c.showPage()
            y = header()
            c.setFont("Helvetica", 8.5)
        draw(14 * mm, y,
             "  ".join(f"{str(v)[:13]:<13}" for v in line))
        y -= 5 * mm
    if replaced:
        c.setFont("Helvetica-Oblique", 8)
        draw(14 * mm, 10 * mm,
             "Note: '?' marks characters the PDF font cannot render; "
             "see the Excel export for exact text.")
    c.showPage()
    c.save()
    return buf.getvalue()
