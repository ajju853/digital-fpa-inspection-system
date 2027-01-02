"""Phase 2 — machine quality-health score (0-100).

Proposed model (configurable + versioned, NOT official standards):
  rejection rate 40% · repeat-defect frequency 30% ·
  NG checkpoint severity 20% · unresolved alerts 10%.
Each component is scored 0-100 (100 = no quality concern observed), then
weighted. A machine with insufficient inspection data is reported as
INSUFFICIENT_DATA with score=None — never classified healthy.
This is a quality-health indicator from inspection records, never a
certified predictive-maintenance result.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, or_
from sqlalchemy.orm import joinedload
from sqlalchemy.orm import Session

from .. import models
from ..services import audit
from . import models as im
from .common import active_health_config, aware
from .defect_detection import NG_CONDITION, _superseded_inspection_ids

PERIOD_DAYS = {"DAILY": 1, "WEEKLY": 7, "MONTHLY": 30}
SEVERITY_PENALTY = {"LOW": 5, "MEDIUM": 10, "HIGH": 20, "CRITICAL": 35}


def period_bounds(period_type: str, now: datetime) -> tuple[datetime, datetime]:
    """Rolling period ending now; start aligned to UTC midnight so repeat
    computations on the same day update one score row (history still
    appends every computation)."""
    end = aware(now)
    start = (end - timedelta(days=PERIOD_DAYS[period_type])).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return start, end


def category_for_score(cfg: im.HealthScoreConfig, score: float) -> str:
    for band in sorted(cfg.bands or [], key=lambda b: -b["min"]):
        if score >= float(band["min"]):
            return band["category"]
    return "CRITICAL"


def _empty_stats(checkpoint_codes: dict) -> dict:
    return {"total": 0, "rejected": 0, "with_checkpoint_data": 0,
            "ng_by_checkpoint": {},
            "checkpoint_codes": checkpoint_codes, "open_alerts": []}


def _batch_machine_stats(db: Session, machine_ids: list, start, end) -> dict:
    """Stats for many machines in 5 grouped queries total (was ~6 queries
    per machine: 41 machines -> ~250 queries, incl. a full Checkpoint
    scan and a superseded-ids subquery rebuilt every time)."""
    checkpoint_codes = {str(c.id): c.code for c in db.query(models.Checkpoint).all()}
    stats = {mid: _empty_stats(checkpoint_codes) for mid in machine_ids}
    if not machine_ids:
        return stats
    superseded = _superseded_inspection_ids(db)
    totals = (db.query(models.Inspection.machine_id,
                       func.count(models.Inspection.id).label("total"),
                       func.sum(case(
                           (models.Inspection.status == "REJECTED", 1),
                           else_=0)).label("rejected"))
              .filter(models.Inspection.machine_id.in_(machine_ids),
                      models.Inspection.submitted_at.isnot(None),
                      models.Inspection.submitted_at >= start,
                      models.Inspection.submitted_at < end,
                      models.Inspection.status != "DRAFT",
                      models.Inspection.inspection_kind == "FPA",
                      ~models.Inspection.id.in_(superseded))
              .group_by(models.Inspection.machine_id).all())
    for row in totals:
        stats[row.machine_id]["total"] = int(row.total or 0)
        stats[row.machine_id]["rejected"] = int(row.rejected or 0)
    ng_rows = (db.query(models.Inspection.machine_id,
                        models.InspectionCheckpoint.checkpoint_id,
                        func.count(func.distinct(models.Inspection.id)).label("ng_count"))
               .join(models.Inspection,
                     models.InspectionCheckpoint.inspection_id == models.Inspection.id)
               .filter(models.Inspection.machine_id.in_(machine_ids),
                       # Same NG predicate as defect detection: legacy rows
                       # with result_value='NG' but verdict never persisted
                       # (UNSET) must not be invisible to health either.
                       NG_CONDITION,
                       models.Inspection.submitted_at.isnot(None),
                       models.Inspection.submitted_at >= start,
                       models.Inspection.submitted_at < end,
                       models.Inspection.status != "DRAFT",
                       models.Inspection.inspection_kind == "FPA",
                       ~models.Inspection.id.in_(superseded))
               .group_by(models.Inspection.machine_id,
                         models.InspectionCheckpoint.checkpoint_id).all())
    for row in ng_rows:
        stats[row.machine_id]["ng_by_checkpoint"][str(row.checkpoint_id)] = int(row.ng_count)
    # Inspections carrying at least one answered checkpoint. A submitted
    # inspection with no checkpoint evidence (missing/corrupt data) must
    # not count toward data sufficiency — absence of evidence is not
    # evidence of health.
    answered = (db.query(models.Inspection.machine_id,
                         func.count(func.distinct(models.Inspection.id)).label("n"))
                .join(models.InspectionCheckpoint,
                      models.InspectionCheckpoint.inspection_id == models.Inspection.id)
                .filter(models.Inspection.machine_id.in_(machine_ids),
                        or_(models.InspectionCheckpoint.verdict != "UNSET",
                            models.InspectionCheckpoint.result_value.isnot(None)),
                        models.Inspection.submitted_at.isnot(None),
                        models.Inspection.submitted_at >= start,
                        models.Inspection.submitted_at < end,
                        models.Inspection.status != "DRAFT",
                        models.Inspection.inspection_kind == "FPA",
                        ~models.Inspection.id.in_(superseded))
                .group_by(models.Inspection.machine_id).all())
    for row in answered:
        stats[row.machine_id]["with_checkpoint_data"] = int(row.n or 0)
    alerts = (db.query(im.RepeatDefectAlert)
              .filter(im.RepeatDefectAlert.machine_id.in_(machine_ids),
                      im.RepeatDefectAlert.status.in_(im.OPEN_ALERT_STATUSES)).all())
    for alert in alerts:
        stats[alert.machine_id]["open_alerts"].append(alert)
    return stats


def _machine_stats(db: Session, machine_id, start, end) -> dict:
    return _batch_machine_stats(db, [machine_id], start, end)[machine_id]


def compute_components(stats: dict, cfg: im.HealthScoreConfig) -> tuple[dict, list]:
    """Pure scoring from gathered stats. Returns (components, explanation)."""
    total = stats["total"]
    rejection_rate = (stats["rejected"] / total) if total else 0.0
    # Component scores: 100 = no concern. Rejection: 0% -> 100, >=50% -> 0.
    rejection_score = max(0.0, 100.0 - rejection_rate * 200.0)
    ng_total = sum(stats["ng_by_checkpoint"].values())
    repeat_checkpoints = {cid: n for cid, n in stats["ng_by_checkpoint"].items() if n >= 2}
    repeat_events = sum(n - 1 for n in repeat_checkpoints.values())
    # Repeat frequency relative to inspection volume.
    repeat_score = max(0.0, 100.0 - (repeat_events / total * 200.0)) if total else 100.0
    distinct_ng = len(stats["ng_by_checkpoint"])
    # NG severity: spread across checkpoints + worst single checkpoint.
    worst = max(stats["ng_by_checkpoint"].values(), default=0)
    ng_severity_score = max(0.0, 100.0 - distinct_ng * 8.0 - worst * 4.0)
    alert_penalty = sum(SEVERITY_PENALTY.get(a.severity, 10) for a in stats["open_alerts"])
    alert_score = max(0.0, 100.0 - alert_penalty)

    components = {
        "rejection_rate": {"weight": cfg.weights.get("rejection_rate", 0.4),
                           "score": round(rejection_score, 2),
                           "rejected": stats["rejected"], "total": total,
                           "rate": round(rejection_rate, 4)},
        "repeat_defect_frequency": {"weight": cfg.weights.get("repeat_defect_frequency", 0.3),
                                    "score": round(repeat_score, 2),
                                    "repeat_events": repeat_events,
                                    "ng_total": ng_total},
        "ng_checkpoint_severity": {"weight": cfg.weights.get("ng_checkpoint_severity", 0.2),
                                   "score": round(ng_severity_score, 2),
                                   "distinct_ng_checkpoints": distinct_ng,
                                   "worst_checkpoint_ng_count": worst},
        "unresolved_alerts": {"weight": cfg.weights.get("unresolved_alerts", 0.1),
                              "score": round(alert_score, 2),
                              "open_alerts": len(stats["open_alerts"])},
    }
    explanation = []
    codes = stats["checkpoint_codes"]
    for cid, n in sorted(repeat_checkpoints.items(), key=lambda kv: -kv[1])[:3]:
        explanation.append(f"Repeated NG at Checkpoint {codes.get(cid, cid)} ({n} times in period)")
    if rejection_rate > 0:
        explanation.append(f"Rejection rate {rejection_rate:.1%} "
                           f"({stats['rejected']}/{total} inspections rejected)")
    if stats["open_alerts"]:
        explanation.append(f"{len(stats['open_alerts'])} unresolved quality alert(s)")
    if not explanation:
        explanation.append("No NG repeats, rejections or open alerts in period")
    return components, explanation


def compute_machine_health(db: Session, machine: models.Machine, period_type: str,
                           now: datetime | None = None, actor=None,
                           cfg: im.HealthScoreConfig | None = None,
                           stats: dict | None = None,
                           existing: im.MachineHealthScore | None = None,
                           _existing_checked: bool = False,
                           _audit_prev_hash: str | None = None,
                           _batch: bool = False) -> im.MachineHealthScore:
    now = aware(now) or datetime.now(timezone.utc)
    cfg = cfg or active_health_config(db)
    start, end = period_bounds(period_type, now)
    if stats is None:
        stats = _machine_stats(db, machine.id, start, end)
    if (stats["total"] < cfg.min_inspections
            or stats.get("with_checkpoint_data", 0) < cfg.min_inspections):
        score, category, sufficiency = None, "INSUFFICIENT_DATA", "INSUFFICIENT"
        components, explanation = {}, [
            f"Only {stats['total']} submitted inspection(s) in period "
            f"({stats.get('with_checkpoint_data', 0)} with checkpoint "
            f"evidence); minimum {cfg.min_inspections} required — machine "
            f"is NOT classified healthy on insufficient/missing data."]
    else:
        components, explanation = compute_components(stats, cfg)
        weight_sum = sum(c["weight"] for c in components.values()) or 1.0
        score = round(sum(c["score"] * c["weight"] for c in components.values())
                      / weight_sum, 2)
        category = category_for_score(cfg, score)
        sufficiency = "SUFFICIENT"

    if not _existing_checked:
        existing = (db.query(im.MachineHealthScore)
                    .filter_by(machine_id=machine.id, period_type=period_type,
                               period_start=start, config_version=cfg.version).first())
    changed = True
    if existing:
        row = existing
        # Perf (review finding): GET ranking/comparison recomputes all
        # 41 machines; appending history + audit rows when nothing
        # changed made every read a 82-row write. Only record
        # history/audit on an actual change.
        changed = (row.score != score or row.category != category
                   or row.inspection_count != stats["total"]
                   or row.data_sufficiency != sufficiency
                   or (row.components or {}) != components)
        row.period_end, row.score, row.category = end, score, category
        row.data_sufficiency = sufficiency
        row.inspection_count = stats["total"]
        row.components, row.explanation = components, explanation
        row.computed_at = now
    else:
        row = im.MachineHealthScore(
            id=uuid.uuid4(),
            machine_id=machine.id, area_id=machine.area_id, period_type=period_type,
            period_start=start, period_end=end, score=score, category=category,
            data_sufficiency=sufficiency, inspection_count=stats["total"],
            components=components, explanation=explanation,
            config_version=cfg.version, computed_at=now)
        db.add(row)
    if not _batch:
        db.flush()
    if not changed:
        row._audit_entry_hash = _audit_prev_hash
        return row
    db.add(im.MachineHealthScoreHistory(
        score_id=row.id, machine_id=machine.id, period_type=period_type,
        period_start=start, score=score, category=category,
        components=components, config_version=cfg.version, recorded_at=now))
    row._audit_entry_hash = audit(
        db, actor, "MACHINE_HEALTH_COMPUTED", "machine_health_score", row.id,
        after={"machine": machine.code, "period_type": period_type,
               "score": score, "category": category,
               "config_version": cfg.version},
        prev_hash=_audit_prev_hash)
    if not _batch:
        db.flush()
    return row


def compute_all_health(db: Session, period_type: str = "WEEKLY",
                       now: datetime | None = None, actor=None,
                       area_id: uuid.UUID | None = None) -> list:
    cfg = active_health_config(db)
    q = db.query(models.Machine).filter(models.Machine.is_active.is_(True),
                                        models.Machine.deleted_at.is_(None))
    if area_id:
        q = q.filter(models.Machine.area_id == area_id)
    machines = (q.options(joinedload(models.Machine.area))
                .order_by(models.Machine.code).all())
    now = aware(now) or datetime.now(timezone.utc)
    start, end = period_bounds(period_type, now)
    stats_by_machine = _batch_machine_stats(db, [m.id for m in machines], start, end)
    existing_by_machine = {
        row.machine_id: row for row in db.query(im.MachineHealthScore)
        .options(joinedload(im.MachineHealthScore.machine),
                 joinedload(im.MachineHealthScore.area)).filter(
            im.MachineHealthScore.machine_id.in_([m.id for m in machines]),
            im.MachineHealthScore.period_type == period_type,
            im.MachineHealthScore.period_start == start,
            im.MachineHealthScore.config_version == cfg.version).all()}
    rows = []
    row_machines = []
    audit_prev_hash = None
    for m in machines:
        row = compute_machine_health(
            db, m, period_type, now=now, actor=actor, cfg=cfg,
            stats=stats_by_machine[m.id],
            existing=existing_by_machine.get(m.id),
            _existing_checked=True, _audit_prev_hash=audit_prev_hash,
            _batch=True)
        audit_prev_hash = row._audit_entry_hash
        rows.append(row)
        row_machines.append(m)
    # Flush score rows before history/audit rows: history.score_id
    # FKs to the score, and unit-of-work ordering alone inserted
    # history first when existing (joinedloaded) and new score rows
    # were mixed in one batch -> FK failure.
    db.flush(rows)
    db.flush()
    # Populate relationships from the already-loaded machines AFTER
    # the flush so health_out ranking serialization is O(1) queries,
    # not one lazy load per machine (was q=226 @200 machines).
    # Assigning before the flush breaks unit-of-work insert ordering
    # (history rows then insert before their score rows -> FK
    # failure). Area only when it still matches the row's area_id:
    # assigning a moved machine's new area would rewrite the FK.
    for row, m in zip(rows, row_machines):
        row.machine = m
        if m.area_id == row.area_id:
            row.area = m.area
    return rows
