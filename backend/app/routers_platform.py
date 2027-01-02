import copy
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import and_, case, exists, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, joinedload, load_only, selectinload

from . import models, reports, schemas
from .config import get_settings
from .database import get_db
from .deps import (ApiError, created_id_cursor, cursor_page,
                   decode_created_id_cursor, get_current_user,
                   get_current_user_optional, require_permission,
                   user_permissions)
from .security import (DOWNLOAD_URL_TTL_SECONDS, sign_download_url,
                       verify_download_signature)
from .routers_master import storage_path
from .schemas import as_utc, utc_iso
from .serializers import (area_out, get_setting, grade_out, machine_out,
                          part_out, prefetch_grade_photos,
                          prefetch_machine_qr_codes,
                          prime_area_machine_counts,
                          published_template_versions, template_version_out)
from .services import audit, normalize_barcode, notify, utcnow

router = APIRouter(tags=["platform"])
settings = get_settings()
logger = logging.getLogger(__name__)

# Plant calendar timezone: dashboard trend buckets, report date-only
# bounds and the monthly report are IST calendar days/months (the web
# UI displays DD/MM/YYYY in Asia/Kolkata); instants stay UTC.
IST = ZoneInfo("Asia/Kolkata")


# ---------------- Notifications ----------------
# Own rows by default for EVERY role, Administrator included: the
# admin's bell/badge must reflect their own notifications, not the
# whole plant's. Global visibility (notifications:read_all) is opt-in
# via explicit ?scope=all on the list/count reads only; marking read
# (single or all) is always own-only, so an admin can never silently
# clear another user's notifications.
def _notifications_global(user, scope: str | None) -> bool:
    if scope is None or scope == "own":
        return False
    if scope != "all":
        raise ApiError(422, "VALIDATION_ERROR",
                       "scope must be 'own' or 'all'",
                       {"fields": {"scope": ["must be own or all"]}})
    if "notifications:read_all" not in user_permissions(user):
        raise ApiError(403, "FORBIDDEN",
                       "Missing permission: notifications:read_all")
    return True


@router.get("/notifications", response_model=schemas.CursorPageOut)
def list_notifications(limit: int = Query(25, ge=1, le=100), unread_only: bool = False,
                       cursor: str | None = None, scope: str | None = None,
                       user: models.User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    # Real keyset cursor (GAP-C6), newest first, id breaks ties.
    query = db.query(models.Notification)
    if not _notifications_global(user, scope):
        query = query.filter_by(user_id=user.id)
    if unread_only:
        query = query.filter(models.Notification.is_read.is_(False))
    if cursor:
        cursor_created, cursor_id = decode_created_id_cursor(cursor)
        query = query.filter(or_(models.Notification.created_at < cursor_created,
                                 (models.Notification.created_at == cursor_created) &
                                 (models.Notification.id < cursor_id)))
    rows = (query.order_by(models.Notification.created_at.desc(),
                           models.Notification.id.desc())
            .limit(limit + 1).all())
    page = cursor_page(rows, limit,
                       lambda n: created_id_cursor(n.created_at, n.id))
    page["data"] = [{"id": n.id, "user_id": n.user_id, "type": n.type,
                     "title": n.title, "body": n.body,
                     "entity_type": n.entity_type, "entity_id": n.entity_id,
                     "is_read": n.is_read, "created_at": utc_iso(n.created_at)}
                    for n in page["data"]]
    return page


@router.get("/notifications/unread-count", response_model=schemas.UnreadCountOut)
def unread_count(scope: str | None = None,
                 user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(func.count(models.Notification.id)).filter_by(is_read=False)
    if not _notifications_global(user, scope):
        q = q.filter_by(user_id=user.id)
    count = q.scalar() or 0
    return {"unread_count": count}


@router.post("/notifications/{notification_id}/read", response_model=schemas.MessageOut)
def mark_read(notification_id: uuid.UUID,
              user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Own-only even for administrators (see header comment): another
    # user's notification is indistinguishable from a missing one.
    n = (db.query(models.Notification)
         .filter_by(id=notification_id, user_id=user.id).first())
    if not n:
        raise ApiError(404, "NOT_FOUND", "Notification not found")
    n.is_read = True
    n.read_at = utcnow()
    db.commit()
    return {"message": "Marked read"}


@router.post("/notifications/read-all", response_model=schemas.MessageOut)
def mark_all_read(user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    (db.query(models.Notification)
     .filter_by(is_read=False, user_id=user.id)
     .update({"is_read": True, "read_at": utcnow()},
             synchronize_session=False))
    db.commit()
    return {"message": "All notifications marked read"}


@router.post("/devices/push-token", response_model=schemas.MessageOut)
def register_push_token(body: schemas.PushTokenRequest,
                        user: models.User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    row = db.query(models.PushDevice).filter_by(user_id=user.id, device_id=body.device_id).first()
    if row:
        row.push_token = body.push_token
        row.platform = body.platform
        row.is_active = True
    else:
        db.add(models.PushDevice(user_id=user.id, device_id=body.device_id,
                                 push_token=body.push_token, platform=body.platform))
    db.commit()
    return {"message": "Push token registered (sandbox dispatch; "
                       "no real FCM/APNs delivery yet)"}


@router.post("/devices/push-token/unregister", response_model=schemas.MessageOut)
def unregister_push_token(body: schemas.PushTokenUnregisterRequest,
                          user: models.User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Deactivate this device for push (logout / token rotation).
    Idempotent: unknown device is still a success, no oracle."""
    row = db.query(models.PushDevice).filter_by(
        user_id=user.id, device_id=body.device_id).first()
    if row:
        row.is_active = False
        db.commit()
    return {"message": "Push token unregistered"}


# ---------------- Dashboard ----------------

# Dashboard summary cache (docs/PERFORMANCE.md): aggregation over full
# history costs ~445ms p95 @50k on SQLite (budget 400ms). Short-TTL
# in-process cache keyed by date range; fingerprint (inspection count +
# max updated_at + checkpoint max updated_at + the small label tables
# embeds: area/machine codes+names, inspector names) invalidates on any
# write that changes figures OR labels, so responses never serve stale
# totals/names after a change. Bounded: date ranges are caller-chosen
# keys, so an unbounded dict is a memory-growth vector.
_DASHBOARD_CACHE: dict = {}
_DASHBOARD_CACHE_TTL = float(os.environ.get("DASHBOARD_CACHE_TTL_SECONDS", "15"))
_DASHBOARD_CACHE_MAX = 128
_DASHBOARD_COMPUTE_LOCK = threading.Lock()


def _count_max_updated(db: Session, model):
    # Two queries, not one: combined count+max made SQLite scan the
    # whole checkpoint table (measured 184ms @200k rows) even with an
    # updated_at index, because count() drove a full scan and max()
    # rode along. Split, count() is index-only and max() is an
    # index-end lookup.
    count = db.query(func.count(model.id)).scalar() or 0
    latest = db.query(func.max(model.updated_at)).scalar()
    return count, str(latest)


def _max_updated(db: Session, model):
    # Index-end lookup on ix_insp_cp_updated_at; no count() scan.
    return str(db.query(func.max(model.updated_at)).scalar())


def _dashboard_fingerprint(db: Session):
    # Slice F scale probe (200 machines/1000 parts/10k inspections,
    # 200k checkpoint rows): this runs on EVERY dashboard request,
    # cache hit included. It used to also fetch every area/machine/
    # user label row (200+ machines) just to hash them, and
    # max(updated_at) led no index, so a warm hit scanned the whole
    # checkpoint table. Now: count+max(updated_at) for the smaller
    # tables (the updated_at indexes in models/migration a9b8c7d6e5f4
    # make max() an index-end lookup) and labels are fetched only on
    # a cache miss. A label edit through the ORM bumps updated_at
    # (TimestampMixin onupdate), an insert/delete changes count, so
    # renames still invalidate exactly as the label hash did.
    # First-pass rate reads QualityReview (APPROVE/CLOSE rows), so a
    # review write must invalidate the cache even if it somehow lands
    # without bumping the inspection's updated_at.
    # InspectionCheckpoint (the 200k-row table) drops its count():
    # even index-only it walked 200k index entries per request.
    # max(updated_at) alone still invalidates on every in-app write
    # that can move dashboard figures — checkpoint rows are only
    # created/deleted together with their Inspection (whose count
    # is still probed: draft create/delete), and checkpoint edits
    # through the ORM bump updated_at. Trade-off: a checkpoint row
    # inserted/deleted directly in the DB with a backdated
    # updated_at (no app path does this) is not detected until the
    # cache TTL expires. max(id) is NOT a substitute: ids are random
    # UUIDs, so a new row almost never raises the max.
    return (
        _count_max_updated(db, models.Inspection),
        _max_updated(db, models.InspectionCheckpoint),
        _count_max_updated(db, models.QualityReview),
        _count_max_updated(db, models.ProductionArea),
        _count_max_updated(db, models.Machine),
        _count_max_updated(db, models.User),
    )


def _fpa_checkpoint_grouped(db: Session, group_column, verdicts):
    """{group_value: count} for checkpoint rows on submitted
    FPA-kind inspections, no date range. Total (index-only on the
    verdict indexes) minus PATROL/CHANGEOVER and DRAFT rows
    (ix_insp_kind_id drives that scan): joining every checkpoint
    row to inspections just to test kind/status was the
    dashboard/pareto hot spot at 200k checkpoint rows. A draft NG
    is not a floor result and must not pollute OK/NG/Pareto/R9.
    Exact same figures as the join."""
    total = dict(db.query(group_column, func.count())
                 .filter(models.InspectionCheckpoint.verdict.in_(verdicts))
                 .group_by(group_column).all())
    if not total:
        return {}
    # Fetch non-FPA ids first (ix_insp_kind_id scan): left to itself
    # the planner drives the subtraction join from the checkpoint
    # verdict index and probes inspections per NG row (~77ms @10k
    # inspections even with zero non-FPA rows). With the id list the
    # subtraction is skipped entirely when there are none, and
    # probes inspection_checkpoints by inspection_id otherwise.
    # A plant where non-FPA inspections are the majority falls back
    # to the join, where that plan is the right one.
    excluded_ids = [r[0] for r in db.query(models.Inspection.id)
                    .filter(or_(models.Inspection.inspection_kind
                                != "FPA",
                                models.Inspection.status == "DRAFT"))
                    .limit(5001).all()]
    if not excluded_ids:
        return {key: count for key, count in total.items() if count > 0}
    if len(excluded_ids) <= 5000:
        non_fpa = dict(db.query(group_column, func.count())
                       .filter(models.InspectionCheckpoint.verdict
                               .in_(verdicts),
                               models.InspectionCheckpoint.inspection_id
                               .in_(excluded_ids))
                       .group_by(group_column).all())
    else:
        non_fpa = dict(db.query(group_column, func.count())
                       .join(models.Inspection,
                             models.Inspection.id ==
                             models.InspectionCheckpoint.inspection_id)
                       .filter(models.InspectionCheckpoint.verdict
                               .in_(verdicts),
                               or_(models.Inspection.inspection_kind
                                   != "FPA",
                                   models.Inspection.status
                                   == "DRAFT"))
                       .group_by(group_column).all())
    return {key: count - non_fpa.get(key, 0)
            for key, count in total.items()
            if count - non_fpa.get(key, 0) > 0}


def _dashboard_cache_put(key, fingerprint, payload):
    now = time.monotonic()
    # Prune expired entries, then evict earliest-expiring until bounded.
    for stale in [k for k, v in _DASHBOARD_CACHE.items() if v[0] <= now]:
        del _DASHBOARD_CACHE[stale]
    _DASHBOARD_CACHE[key] = (now + _DASHBOARD_CACHE_TTL, fingerprint,
                             copy.deepcopy(payload))
    while len(_DASHBOARD_CACHE) > max(1, _DASHBOARD_CACHE_MAX):
        oldest = min(_DASHBOARD_CACHE, key=lambda k: _DASHBOARD_CACHE[k][0])
        del _DASHBOARD_CACHE[oldest]

def _dashboard_date_bound(value: str | None, *, end: bool, field: str):
    """(UTC bound, exclusive?) for a dashboard date param.

    Raw strings, not datetime: FastAPI would parse a date-only value
    to naive midnight, indistinguishable from an explicit midnight
    instant. Date-only means the IST calendar day (same rule as
    reports, _report_date_bound); datetimes with an offset keep
    instant semantics unchanged.
    """
    if value is None:
        return None, False
    try:
        return _report_date_bound(value, end=end)
    except (ValueError, OverflowError):
        raise ApiError(422, "VALIDATION_ERROR", "Invalid date value",
                       {"fields": {field: ["invalid date/datetime"]}})


def _validate_dashboard_range(date_from, date_to, date_to_exclusive):
    # Same rule as reports (_report_query): an inverted range is a
    # 422, never a silently all-zero dashboard that looks like a
    # real "no inspections" result. A date-only date_to bound is the
    # NEXT IST midnight exclusive, so from=21st/to=20th is inverted
    # even though the bounds compare equal-ish; an instant
    # from == to stays valid (inclusive).
    if date_from and date_to and (
            date_to < date_from
            or (date_to == date_from and date_to_exclusive)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "date_to must not be before date_from",
                       {"fields": {"query.date_to": ["before date_from"]}})


def _zero_by_status() -> dict:
    return {s: 0 for s in models.INSPECTION_STATUSES}


@router.get("/dashboard/summary", response_model=schemas.DashboardSummaryOut)
def dashboard_summary(date_from: str | None = None, date_to: str | None = None,
                      user: models.User = Depends(require_permission("dashboard:read")),
                      db: Session = Depends(get_db)):
    date_from, _ = _dashboard_date_bound(date_from, end=False,
                                         field="query.date_from")
    date_to, date_to_exclusive = _dashboard_date_bound(
        date_to, end=True, field="query.date_to")
    _validate_dashboard_range(date_from, date_to, date_to_exclusive)
    cache_key = (str(date_from), str(date_to), date_to_exclusive)
    fingerprint = _dashboard_fingerprint(db)
    cached = _DASHBOARD_CACHE.get(cache_key)
    if cached and cached[0] > time.monotonic() and cached[1] == fingerprint:
        return copy.deepcopy(cached[2])
    # Single-flight cold computation (slice F concurrency probe:
    # 20 parallel cold dashboard calls each ran the full
    # aggregation). One thread computes, the rest re-check the
    # cache under the lock and serve the stored payload. The
    # fingerprint was taken before the lock; a write landing
    # during computation changes the next request's fingerprint,
    # so no stale payload outlives that request.
    with _DASHBOARD_COMPUTE_LOCK:
        cached = _DASHBOARD_CACHE.get(cache_key)
        if (cached and cached[0] > time.monotonic()
                and cached[1] == fingerprint):
            return copy.deepcopy(cached[2])
        # Cache miss only: label rows the payload embeds.
        area_labels = db.query(models.ProductionArea.id,
                               models.ProductionArea.code,
                               models.ProductionArea.name,
                               models.ProductionArea.sort_order).all()
        machine_labels = db.query(models.Machine.id,
                                  models.Machine.code).all()
        user_labels = db.query(models.User.id,
                               models.User.full_name).all()
        # QA-03: the date range applies to EVERY figure below, not just
        # total/by_status, so filtered numbers reconcile with each other.
        def in_range(q):
            # Phase 1 KPI non-pollution: dashboard figures (incl. first-pass)
            # count FPA-kind inspections only; PATROL/CHANGEOVER never enter.
            q = q.filter(models.Inspection.inspection_kind == "FPA")
            if date_from:
                q = q.filter(models.Inspection.created_at >= date_from)
            if date_to:
                # Date-only date_to bound is next IST midnight, exclusive.
                q = q.filter(models.Inspection.created_at < date_to
                             if date_to_exclusive else
                             models.Inspection.created_at <= date_to)
            return q

        # Perf (docs/PERFORMANCE.md Finding 4): one grouped scan over
        # inspections rolled up in Python replaces the separate total /
        # by_status / by_area (1+N) / by_machine / by_inspector queries.
        # Figures are identical: by_machine still keyed by machine code,
        # by_inspector by full_name (same-name users merge, as the old
        # GROUP BY full_name did), zero-count areas/statuses preserved.
        grouped = (in_range(db.query(models.Inspection.area_id,
                                     models.Inspection.machine_id,
                                     models.Inspection.inspector_id,
                                     models.Inspection.status,
                                     func.count()))
                   .group_by(models.Inspection.area_id,
                             models.Inspection.machine_id,
                             models.Inspection.inspector_id,
                             models.Inspection.status).all())
        machine_codes = dict(machine_labels)
        inspector_names = dict(user_labels)
        # (id, code, name, sort_order) from the fingerprint; sort_order
        # ties keep id order (previously unspecified).
        areas = sorted(area_labels, key=lambda a: (a[3], str(a[0])))

        by_status = _zero_by_status()
        area_rows: dict = {a[0]: _zero_by_status() for a in areas}
        machine_map: dict[str, dict] = {}
        insp_map: dict[str, dict] = {}
        for area_id, machine_id, inspector_id, status, count in grouped:
            by_status[status] = by_status.get(status, 0) + count
            rows = area_rows.setdefault(area_id, _zero_by_status())
            rows[status] = rows.get(status, 0) + count
            code = machine_codes.get(machine_id)
            if code is not None:  # old inner JOIN dropped orphan FKs (none via FK)
                entry = machine_map.setdefault(
                    code, {"machine_code": code, "total": 0,
                           "by_status": _zero_by_status()})
                entry["total"] += count
                entry["by_status"][status] = entry["by_status"].get(status, 0) + count
            name = inspector_names.get(inspector_id)
            if name is not None:
                entry = insp_map.setdefault(
                    name, {"inspector": name, "total": 0,
                           "by_status": _zero_by_status()})
                entry["total"] += count
                entry["by_status"][status] = entry["by_status"].get(status, 0) + count
        total = sum(by_status.values())
        decided = by_status["APPROVED"] + by_status["REJECTED"]
        approval_rate = round(by_status["APPROVED"] / decided, 4) if decided else None

        # First-pass approval rate (PRD §12): APPROVED *without review* /
        # submitted — NOT approval_rate above (APPROVED / decided), which
        # credits review-approved records and drops UNDER_REVIEW/CLOSED
        # from the denominator. Numerator: currently APPROVED with no
        # APPROVE review, plus CLOSED-from-APPROVED with no APPROVE review
        # (auto-approved then closed is still a first pass; closed from
        # REJECTED/UNDER_REVIEW is not). COMMENT reviews do not
        # disqualify. Denominator: submitted_at set (drafts and
        # never-submitted PENDING rows are not submissions), same
        # created_at cohort as every other figure (QA-03).
        approve_review = exists().where(
            models.QualityReview.inspection_id == models.Inspection.id,
            models.QualityReview.action == "APPROVE")
        closed_from_approved = exists().where(
            models.QualityReview.inspection_id == models.Inspection.id,
            models.QualityReview.action == "CLOSE",
            models.QualityReview.from_status == "APPROVED")
        first_pass = and_(
            models.Inspection.submitted_at.isnot(None),
            or_(models.Inspection.status == "APPROVED",
                and_(models.Inspection.status == "CLOSED",
                     closed_from_approved)),
            ~approve_review)
        fp_row = in_range(db.query(
            func.sum(case((models.Inspection.submitted_at.isnot(None), 1),
                          else_=0)),
            func.sum(case((first_pass, 1), else_=0)))).one()
        submitted_count = int(fp_row[0] or 0)
        first_pass_approved = int(fp_row[1] or 0)
        first_pass_rate = (round(first_pass_approved / submitted_count, 4)
                           if submitted_count else None)

        # OK/NG: no date range -> index-only total minus non-FPA rows
        # (_fpa_checkpoint_grouped); an explicit date range still joins.
        if date_from or date_to:
            verdict_query = in_range(
                db.query(models.InspectionCheckpoint.verdict, func.count())
                .join(models.Inspection,
                      models.Inspection.id ==
                      models.InspectionCheckpoint.inspection_id)
                .filter(models.InspectionCheckpoint.verdict.in_(("PASS", "NG")),
                        models.Inspection.status != "DRAFT"))
            verdict_counts = dict(verdict_query
                                  .group_by(models.InspectionCheckpoint.verdict)
                                  .all())
        else:
            verdict_counts = _fpa_checkpoint_grouped(
                db, models.InspectionCheckpoint.verdict, ("PASS", "NG"))
        ok = verdict_counts.get("PASS", 0)
        ng = verdict_counts.get("NG", 0)

        by_area = [{"area_id": str(area_id), "code": code, "name": name,
                    "total": sum(area_rows.get(area_id, {}).values()),
                    "by_status": area_rows.get(area_id, _zero_by_status())}
                   for area_id, code, name, _sort_order in areas]
        # Tie-breaks added for determinism; totals/figures unchanged (tie
        # order was previously unspecified).
        # No cap: capping at the 41 seeded machines silently dropped every
        # inspection on machines added later, so by_machine stopped summing
        # to total (flow-3 reconciliation: 5 extra machines x 113 hidden).
        by_machine = sorted(machine_map.values(),
                            key=lambda x: (-x["total"], x["machine_code"]))
        by_inspector = sorted(insp_map.values(),
                              key=lambda x: (-x["total"], x["inspector"]))

        trend = []
        # Default window is the last 30 days; an explicit date range replaces
        # it (QA-03) so trend reconciles with the other filtered figures.
        # Exclusive date-only bound is next IST midnight; the trend window
        # ends on the selected day, not the following one.
        window_end = (date_to - timedelta(microseconds=1)
                      if date_to and date_to_exclusive else date_to) or utcnow()
        window_start = date_from or (window_end - timedelta(days=30))
        # Trend buckets are IST calendar dates: the UI renders the bucket
        # date as DD/MM/YYYY in Asia/Kolkata, so an inspection at 20:00 UTC
        # (01:30 IST next day) belongs to the next day's bucket. Grouping
        # by UTC date mislabelled every evening inspection and dropped the
        # first IST-window day's early hours from the chart.
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            ist_day = func.date(func.timezone("Asia/Kolkata",
                                              models.Inspection.created_at))
        else:  # SQLite stores naive UTC; IST is UTC+05:30 year-round
            ist_day = func.date(models.Inspection.created_at,
                                "+5 hours", "+30 minutes")
        # Clamp the trend window to the last 371 days of the
        # selected range: an explicit multi-year range otherwise
        # returned thousands of day buckets (unbounded payload).
        trend_floor = window_end - timedelta(days=371)
        trend_query = (db.query(ist_day, models.Inspection.status, func.count())
                       .filter(models.Inspection.inspection_kind == "FPA",
                               models.Inspection.created_at >= trend_floor))
        if date_from or date_to:
            trend_query = in_range(trend_query)
        else:
            trend_query = trend_query.filter(
                models.Inspection.created_at >= window_start)
        day_rows = trend_query.group_by(ist_day, models.Inspection.status).all()
        trend_map: dict[str, dict] = {}
        for day, status, count in day_rows:
            entry = trend_map.setdefault(
                str(day), {"date": str(day), "total": 0,
                           "by_status": _zero_by_status()})
            entry["total"] += count
            entry["by_status"][status] = count
        # Zero-fill every day in the window (bounded) so the chart axis always
        # runs to the window end (today by default) instead of stopping at
        # the last day that happened to have inspections.
        start_day = as_utc(window_start).astimezone(IST).date()
        end_day = as_utc(window_end).astimezone(IST).date()
        if (end_day - start_day).days > 370:
            start_day = end_day - timedelta(days=370)
            trend_map = {k: v for k, v in trend_map.items()
                         if k >= start_day.isoformat()}
        span_days = (end_day - start_day).days
        if 0 <= span_days <= 370:
            for offset in range(span_days + 1):
                day = (start_day + timedelta(days=offset)).isoformat()
                trend_map.setdefault(day, {"date": day, "total": 0,
                                           "by_status": _zero_by_status()})
        trend = [trend_map[k] for k in sorted(trend_map)]

        recent_rows = (in_range(db.query(models.Inspection))
                       .options(load_only(models.Inspection.id,
                                          models.Inspection.inspection_number,
                                          models.Inspection.status,
                                          models.Inspection.created_at),
                                joinedload(models.Inspection.machine)
                                .load_only(models.Machine.code),
                                joinedload(models.Inspection.inspector)
                                .load_only(models.User.full_name))
                       .order_by(models.Inspection.created_at.desc(),
                                 models.Inspection.id.desc()).limit(10).all())
        recent = [{"id": str(r.id), "inspection_number": r.inspection_number,
                   "status": r.status,
                   "machine_code": r.machine.code if r.machine else None,
                   "inspector": r.inspector.full_name if r.inspector else None,
                   "created_at": utc_iso(r.created_at)} for r in recent_rows]

        payload = {"total": total, "by_status": by_status, "approval_rate": approval_rate,
                   "first_pass_rate": first_pass_rate,
                   "first_pass_approved": first_pass_approved,
                   "submitted_count": submitted_count,
                   "ok_vs_ng": {"OK": ok, "NG": ng}, "by_area": by_area,
                   "by_machine": by_machine, "by_inspector": by_inspector,
                   "trend": trend, "recent": recent}
        if _DASHBOARD_CACHE_TTL > 0:
            _dashboard_cache_put(cache_key, fingerprint, payload)
        return payload


@router.get("/dashboard/ng-pareto", response_model=list[dict])
def ng_pareto(date_from: str | None = None, date_to: str | None = None,
              user: models.User = Depends(require_permission("dashboard:read")),
              db: Session = Depends(get_db)):
    # Group by checkpoint_id so (verdict, checkpoint_id) index covers the
    # count; codes mapped afterwards (20 checkpoints). The inspections
    # join is only needed for an explicit date range. Figures identical;
    # count ties now break by checkpoint_code (was unspecified).
    date_from, _ = _dashboard_date_bound(date_from, end=False,
                                         field="query.date_from")
    date_to, date_to_exclusive = _dashboard_date_bound(
        date_to, end=True, field="query.date_to")
    _validate_dashboard_range(date_from, date_to, date_to_exclusive)
    if date_from or date_to:
        query = (db.query(models.InspectionCheckpoint.checkpoint_id,
                          func.count())
                 .join(models.Inspection,
                       models.Inspection.id ==
                       models.InspectionCheckpoint.inspection_id)
                 .filter(models.InspectionCheckpoint.verdict == "NG",
                         models.Inspection.inspection_kind == "FPA",
                         models.Inspection.status != "DRAFT"))
        if date_from:
            query = query.filter(models.Inspection.created_at >= date_from)
        if date_to:
            query = query.filter(models.Inspection.created_at < date_to
                                 if date_to_exclusive else
                                 models.Inspection.created_at <= date_to)
        grouped = query.group_by(
            models.InspectionCheckpoint.checkpoint_id).all()
    else:
        grouped = _fpa_checkpoint_grouped(
            db, models.InspectionCheckpoint.checkpoint_id,
            ("NG",)).items()
    codes = dict(db.query(models.Checkpoint.id, models.Checkpoint.code).all())
    rows = sorted(((codes[cp_id], count) for cp_id, count in grouped
                   if cp_id in codes),
                  key=lambda r: (-r[1], r[0]))
    total_ng = sum(c for _, c in rows) or 1
    cumulative = 0
    out = []
    for code, count in rows:
        cumulative += count
        out.append({"checkpoint_code": code, "ng_count": count,
                    "share": round(count / total_ng, 4),
                    "cumulative_share": round(cumulative / total_ng, 4)})
    return out


@router.get("/dashboard/aging", response_model=list[dict])
def aging(user: models.User = Depends(require_permission("dashboard:read")),
          db: Session = Depends(get_db)):
    now = utcnow()
    rows = (db.query(models.Inspection)
            .options(load_only(models.Inspection.id,
                               models.Inspection.inspection_number,
                               models.Inspection.status,
                               models.Inspection.submitted_at),
                     joinedload(models.Inspection.machine)
                     .load_only(models.Machine.code))
            .filter(models.Inspection.status.in_(("REJECTED", "UNDER_REVIEW", "PENDING", "SUBMITTED")),
                    models.Inspection.inspection_kind == "FPA")
            # NULL submitted_at (legacy/anomaly rows) sorts LAST on both
            # SQLite (NULLs first by default) and Postgres, so unknown-age
            # rows never crowd genuinely old records out of the top 100;
            # id breaks submitted_at ties deterministically.
            .order_by(models.Inspection.submitted_at.asc().nulls_last(),
                      models.Inspection.id.asc()).limit(100).all())
    out = []
    for r in rows:
        submitted = r.submitted_at
        if submitted and submitted.tzinfo is None:
            submitted = submitted.replace(tzinfo=timezone.utc)
        age_hours = round((now - submitted).total_seconds() / 3600, 1) if submitted else None
        out.append({"id": str(r.id), "inspection_number": r.inspection_number,
                    "status": r.status,
                    "machine_code": r.machine.code if r.machine else None,
                    "submitted_at": utc_iso(r.submitted_at),
                    "age_hours": age_hours})
    return out


# ---------------- Reports ----------------
@router.get("/reports/catalog", response_model=list[dict])
def report_catalog(user: models.User = Depends(require_permission("reports:read"))):
    return reports.REPORT_CATALOG


@router.get("/reports/inspector-options", response_model=list[dict])
def report_inspector_options(
        user: models.User = Depends(require_permission("reports:generate")),
        db: Session = Depends(get_db)):
    """Inspectors who have inspections, for the R6 dropdown.

    Quality Engineers may generate reports but have no users:read, so
    the UI used to derive names from the newest 100 inspections — an
    inspector whose last inspection fell outside that page (leave,
    transferred, historical reporting) silently vanished from the
    dropdown. This returns every inspector with inspections, with the
    count the R6 report will contain.
    """
    rows = (db.query(models.User.id, models.User.full_name,
                     models.User.username,
                     func.count(models.Inspection.id))
            .join(models.Inspection,
                  models.Inspection.inspector_id == models.User.id)
            .group_by(models.User.id, models.User.full_name,
                      models.User.username)
            .order_by(models.User.full_name).all())
    return [{"id": str(uid), "full_name": full_name, "username": username,
             "inspection_count": count}
            for uid, full_name, username, count in rows]


def _ist_midnight_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day,
                    tzinfo=IST).astimezone(timezone.utc)


def _report_date_bound(value, *, end: bool) -> tuple[datetime, bool]:
    """(UTC bound, exclusive?) for a report date_from/date_to value.

    A date-only value (what the web <input type=date> sends) is an IST
    calendar day: date_from is IST midnight, date_to is the NEXT IST
    midnight exclusive — the whole selected day is included. Parsing
    it as a naive midnight instant made date_to exclude almost the
    entire end day. Full datetimes keep instant semantics (offset
    normalized to UTC; naive assumed UTC), date_to inclusive.
    """
    text = str(value).strip()
    try:
        day = date.fromisoformat(text)
    except ValueError:
        day = None
    if day is not None and len(text) == 10:
        start = _ist_midnight_utc(day)
        return (start + timedelta(days=1), True) if end else (start, False)
    return as_utc(datetime.fromisoformat(text.replace("Z", "+00:00"))), False


def _report_inspections(db: Session, code: str, params: dict, user: models.User):
    # Perf (docs/PERFORMANCE.md Finding 1): selectinload collections
    # (no joined-row multiplication: 3 collections joinedloaded turned
    # 1,000 inspections into ~59k rows) + load_only the columns the
    # report builders actually read. Only R1 (single inspection, PDF
    # detail page) needs checkpoint snapshot/result/remark and
    # batch_lot/status_reasons; multi-row reports read NG codes only.
    cp_columns = [models.InspectionCheckpoint.verdict]
    insp_columns = [models.Inspection.id,
                    models.Inspection.inspection_number,
                    models.Inspection.status,
                    models.Inspection.submitted_at,
                    models.Inspection.revision_number]
    if code == "R1":
        cp_columns += [models.InspectionCheckpoint.snapshot,
                       models.InspectionCheckpoint.result_value,
                       models.InspectionCheckpoint.remark]
        insp_columns += [models.Inspection.batch_lot,
                         models.Inspection.status_reasons]
    options = [load_only(*insp_columns),
               joinedload(models.Inspection.machine)
               .load_only(models.Machine.code, models.Machine.name),
               joinedload(models.Inspection.area)
               .load_only(models.ProductionArea.name),
               joinedload(models.Inspection.part_revision).options(
                   load_only(models.PartRevision.revision_code),
                   joinedload(models.PartRevision.part).load_only(
                       models.Part.part_number, models.Part.name)),
               joinedload(models.Inspection.inspector)
               .load_only(models.User.full_name),
               joinedload(models.Inspection.surface_grade)
               .load_only(models.SurfaceGrade.code)]
    if code == "R1":
        options += [
            selectinload(models.Inspection.barcodes).load_only(
                models.InspectionBarcode.barcode_type,
                models.InspectionBarcode.value),
            selectinload(models.Inspection.checkpoint_results).options(
                load_only(*cp_columns),
                joinedload(models.InspectionCheckpoint.checkpoint)
                .load_only(models.Checkpoint.code)),
            selectinload(models.Inspection.photos).load_only(
                models.InspectionPhoto.id)]
    query = db.query(models.Inspection).options(*options)
    if code not in ("R1", "R5", "R6"):
        # Phase 1 KPI non-pollution: quality summary reports count
        # FPA-kind only (R1 = explicit record, R5 = barcode traceability,
        # R6 = inspector activity keep every kind).
        query = query.filter(models.Inspection.inspection_kind == "FPA")
    try:
        return _report_query(db, code, params, user, query)
    except (ValueError, OverflowError):
        # OverflowError: extreme date-only bounds (0001-01-01 IST
        # midnight is year 0 in UTC) overflowed as a 500.
        raise ApiError(422, "VALIDATION_ERROR", "Invalid report parameter",
                       {"fields": {"parameters": ["invalid value"]}})


# Multi-row inspection reports that accept the optional status
# filter (mirrors REPORT_CATALOG params; R1/R5/R8 reject it as an
# unknown parameter at the export endpoint).
_REPORT_STATUS_CODES = ("R2", "R3", "R4", "R6", "R7", "R9", "R10")


def _report_status(params: dict) -> str | None:
    """Validated optional status filter, or None when absent/blank.

    Case-insensitive on input, exact INSPECTION_STATUSES enum after
    normalization; anything else (incl. non-strings from the
    free-form parameters dict) is a 422, never a silent no-match.
    """
    raw = params.get("status")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if not isinstance(raw, str) or \
            raw.strip().upper() not in models.INSPECTION_STATUSES:
        raise ApiError(
            422, "VALIDATION_ERROR", "Invalid status filter",
            {"fields": {"status": [
                f"must be one of {list(models.INSPECTION_STATUSES)}"]}})
    return raw.strip().upper()


def _report_query(db, code, params, user, query):
    month_window = None  # (start, end) for R10, range-cap checked below
    if code == "R1":
        insp_id = params.get("inspection_id")
        if not insp_id:
            raise ApiError(422, "VALIDATION_ERROR", "R1 requires inspection_id",
                           {"fields": {"inspection_id": ["required"]}})
        query = query.filter(models.Inspection.id == uuid.UUID(str(insp_id)))
    elif code == "R2":
        if not params.get("machine_id"):
            raise ApiError(422, "VALIDATION_ERROR",
                           "R2 requires machine_id",
                           {"fields": {"machine_id": ["required"]}})
        query = query.filter(models.Inspection.machine_id == uuid.UUID(str(params["machine_id"])))
    elif code == "R3":
        if not params.get("area_id"):
            raise ApiError(422, "VALIDATION_ERROR",
                           "R3 requires area_id",
                           {"fields": {"area_id": ["required"]}})
        query = query.filter(models.Inspection.area_id == uuid.UUID(str(params["area_id"])))
    elif code == "R4":
        if not params.get("part_number") or (
                isinstance(params.get("part_number"), str)
                and not params["part_number"].strip()):
            raise ApiError(422, "VALIDATION_ERROR",
                           "R4 requires part_number",
                           {"fields": {"part_number": ["required"]}})
        # parameters is a free-form dict: a non-string part_number
        # silently matched nothing on SQLite and would 500 on
        # Postgres (varchar = int/list). Reject as 422 instead.
        if not isinstance(params["part_number"], str):
            raise ApiError(422, "VALIDATION_ERROR",
                           "part_number must be a string",
                           {"fields": {"part_number": ["must be a string"]}})
        query = (query.join(models.PartRevision)
                 .join(models.Part)
                 .filter(func.upper(models.Part.part_number) ==
                         params["part_number"].upper()))
    elif code == "R5":
        if not params.get("barcode"):
            raise ApiError(422, "VALIDATION_ERROR", "R5 requires barcode",
                           {"fields": {"barcode": ["required"]}})
        if not isinstance(params["barcode"], str):
            raise ApiError(422, "VALIDATION_ERROR",
                           "barcode must be a string",
                           {"fields": {"barcode": ["must be a string"]}})
        # JOIN + DISTINCT (see barcode-lookup): barcode index drives,
        # DISTINCT collapses same-value-two-types duplicates.
        query = (query.join(models.InspectionBarcode)
                 .filter(models.InspectionBarcode.normalized_value ==
                         normalize_barcode(str(params["barcode"]))).distinct())
    elif code == "R6":
        inspector_id = params.get("inspector_id") or str(user.id)
        if "reports:generate" not in user_permissions(user) and str(inspector_id) != str(user.id):
            raise ApiError(403, "FORBIDDEN", "Inspectors can only export their own activity")
        query = query.filter(models.Inspection.inspector_id == uuid.UUID(str(inspector_id)))
    elif code == "R8":
        query = query.filter(models.Inspection.status == "REJECTED")
    elif code == "R10":
        if not params.get("month"):
            raise ApiError(422, "VALIDATION_ERROR",
                           "R10 requires month (YYYY-MM)",
                           {"fields": {"month": ["required"]}})
        # Monthly summary is the IST calendar month, not the UTC month.
        year, month = str(params["month"]).split("-")[:2]
        start = _ist_midnight_utc(date(int(year), int(month), 1))
        end = _ist_midnight_utc(date(int(year) + (int(month) == 12),
                                     int(month) % 12 + 1, 1))
        query = query.filter(models.Inspection.created_at >= start,
                             models.Inspection.created_at < end)
        month_window = (start, end)
    if code in _REPORT_STATUS_CODES:
        status = _report_status(params)
        if status:
            # Filtered in SQL, so rows, the row-cap COUNT pre-check
            # and export row_count all reflect the status filter.
            query = query.filter(models.Inspection.status == status)
    parsed_dates = {}
    parsed_exclusive = {}
    for key in ("date_from", "date_to"):
        if params.get(key):
            dt, exclusive = _report_date_bound(params[key],
                                               end=key == "date_to")
            parsed_dates[key] = dt
            parsed_exclusive[key] = exclusive
            if key == "date_from":
                query = query.filter(models.Inspection.created_at >= dt)
            elif exclusive:
                query = query.filter(models.Inspection.created_at < dt)
            else:
                query = query.filter(models.Inspection.created_at <= dt)
    # Report caps (audit finding 4 + FPA-QA-019): clear 422s, never
    # silent truncation, and every check runs BEFORE rows are loaded
    # or the file is generated. Previously a lone date_to, an R10
    # month, and no dates at all bypassed the range cap entirely, and
    # the row cap was only discovered by fetching cap+1 ORM rows.
    max_range_days = settings.report_max_date_range_days
    if max_range_days > 0 and code not in ("R1", "R5"):
        # (bound, exclusive?) pairs: a date-only date_to bound is the
        # NEXT IST midnight exclusive, so date_from=22nd/date_to=21st
        # gives range_end == range_start with an exclusive end — an
        # empty, inverted range the plain < comparison missed. A
        # same-day range (from == to) has end a full day later and
        # stays valid; an instant from == to stays valid (inclusive).
        starts = [(d, False) for d in
                  (month_window[0] if month_window else None,
                   parsed_dates.get("date_from")) if d]
        ends = [e for e in ((month_window[1], True) if month_window
                            else None,
                            (parsed_dates["date_to"],
                             parsed_exclusive["date_to"])
                            if parsed_dates.get("date_to") else None) if e]
        if parsed_dates.get("date_from") and not ends:
            ends = [(utcnow(), False)]  # open-ended date_from runs to now
        range_start = max((d for d, _ in starts), default=None)
        range_end, range_end_exclusive = (min(ends, key=lambda e: e[0])
                                          if ends else (None, False))
        if range_start and range_end and (
                range_end < range_start or
                (range_end == range_start and range_end_exclusive)):
            raise ApiError(422, "VALIDATION_ERROR",
                           "date_to must not be before date_from",
                           {"fields": {"date_to": ["before date_from"]}})
        if range_start and range_end:
            range_days = (range_end - range_start).total_seconds() / 86400
        else:
            # Lone date_to / no window at all: the effective range is
            # the span of matching data. Pre-check it with one
            # aggregate instead of letting it bypass the cap.
            lo, hi = (query.enable_eagerloads(False).with_entities(
                func.min(models.Inspection.created_at),
                func.max(models.Inspection.created_at)).one())
            if lo is None:
                range_days = 0
            else:
                lo = lo if lo.tzinfo else lo.replace(tzinfo=timezone.utc)
                hi = hi if hi.tzinfo else hi.replace(tzinfo=timezone.utc)
                range_days = (hi - lo).total_seconds() / 86400
        if range_days > max_range_days:
            raise ApiError(
                422, "REPORT_DATE_RANGE_EXCEEDED",
                f"Report date range of {range_days:.1f} days exceeds "
                f"the {max_range_days}-day limit; narrow date_from/"
                "date_to",
                {"limit_days": max_range_days,
                 "requested_days": round(range_days, 1),
                 "fields": {"date_from": ["range too large"],
                            "date_to": ["range too large"]}})
    max_rows = settings.report_max_rows
    if max_rows > 0:
        # COUNT pre-check: reject before loading any ORM rows.
        matching = query.enable_eagerloads(False).count()
        if matching > max_rows:
            raise ApiError(
                422, "REPORT_ROW_LIMIT_EXCEEDED",
                f"Report matches {matching} inspections, more than the "
                f"{max_rows} limit; narrow the filters/date range",
                {"limit_rows": max_rows, "matching_rows": matching,
                 "fields": {"parameters": ["too many matching rows"]}})
        # Fetch one past the cap as a race backstop so overflow is
        # still reported instead of silently truncating at the cap.
        rows = (query.order_by(models.Inspection.created_at.desc())
                .limit(max_rows + 1).all())
        if len(rows) > max_rows:
            raise ApiError(
                422, "REPORT_ROW_LIMIT_EXCEEDED",
                f"Report matches more than {max_rows} inspections; "
                "narrow the filters/date range",
                {"limit_rows": max_rows,
                 "fields": {"parameters": ["too many matching rows"]}})
    else:
        rows = query.order_by(models.Inspection.created_at.desc()).all()
    if code != "R1" and len(rows) == 1:
        # build_pdf renders a detail page for a single inspection even
        # for multi-row report codes: load the full collections (one
        # inspection, so this is trivial) to keep content identical.
        (db.query(models.Inspection)
         .options(selectinload(models.Inspection.barcodes).load_only(
                      models.InspectionBarcode.barcode_type,
                      models.InspectionBarcode.value),
                  selectinload(models.Inspection.checkpoint_results).options(
                      load_only(models.InspectionCheckpoint.verdict,
                                models.InspectionCheckpoint.snapshot,
                                models.InspectionCheckpoint.result_value,
                                models.InspectionCheckpoint.remark),
                      joinedload(models.InspectionCheckpoint.checkpoint)
                      .load_only(models.Checkpoint.code)),
                  selectinload(models.Inspection.photos).load_only(
                      models.InspectionPhoto.id))
         .filter(models.Inspection.id == rows[0].id)
         .populate_existing().all())
    elif code != "R1" and len(rows) > 1:
        # Column-only NG codes + barcodes. Loading all checkpoint rows
        # via selectinload cost ~5s at 5,000 inspections (100k ORM
        # objects, 1.1k of them NG); the verdict index serves the NG
        # query in ~60ms at 50k inspections. NG codes sorted for
        # determinism (collection order was unspecified before).
        # IN-list is bounded by the REPORT_MAX_ROWS cap (default 5,000).
        ids = [r.id for r in rows]
        ng_map: dict = {i: [] for i in ids}
        for insp_id, cp_code in (
                db.query(models.InspectionCheckpoint.inspection_id,
                         models.Checkpoint.code)
                .join(models.Checkpoint,
                      models.Checkpoint.id ==
                      models.InspectionCheckpoint.checkpoint_id)
                .filter(models.InspectionCheckpoint.verdict == "NG",
                        models.InspectionCheckpoint.inspection_id.in_(ids))
                .all()):
            ng_map[insp_id].append(cp_code)
        barcode_map: dict = {i: {} for i in ids}
        for insp_id, barcode_type, value in (
                db.query(models.InspectionBarcode.inspection_id,
                         models.InspectionBarcode.barcode_type,
                         models.InspectionBarcode.value)
                .filter(models.InspectionBarcode.inspection_id.in_(ids))
                .all()):
            barcode_map[insp_id][barcode_type] = value
        for r in rows:
            r._report_ng_codes = sorted(ng_map[r.id])
            r._report_barcodes = barcode_map[r.id]
    return rows


@router.post("/reports/exports", response_model=schemas.ReportExportOut, status_code=201)
def create_export(body: schemas.ReportExportRequest, response: Response,
                  user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    perms = user_permissions(user)
    if body.report_code not in {r["code"] for r in reports.REPORT_CATALOG}:
        raise ApiError(422, "VALIDATION_ERROR", "Unknown report code",
                       {"fields": {"report_code": ["must be R1..R10"]}})
    if body.format not in ("EXCEL", "PDF"):
        raise ApiError(422, "VALIDATION_ERROR", "Format must be EXCEL or PDF",
                       {"fields": {"format": ["EXCEL or PDF"]}})
    if "reports:generate" not in perms:
        # Matrix Reports No/Yes/Yes/Yes: no inspector self-report (R6)
        # exception — Inspector holds neither reports:read nor generate.
        raise ApiError(403, "FORBIDDEN", "Missing permission: reports:generate")
    # Unknown parameter keys (typos like "date_fromm") were stored and
    # silently ignored, so the QM believed a filter applied that never
    # did — same failure class as unknown rule_set keys. Reject them.
    allowed_params = next(r["params"] for r in reports.REPORT_CATALOG
                          if r["code"] == body.report_code)
    unknown_params = sorted(set(body.parameters or {}) - set(allowed_params))
    if unknown_params:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Unknown parameters for {body.report_code}: "
                       f"{', '.join(unknown_params)}",
                       {"fields": {"parameters": [
                           f"unknown keys: {', '.join(unknown_params)}"]}})
    title = next(r["name"] for r in reports.REPORT_CATALOG if r["code"] == body.report_code)
    export = models.ReportExport(report_code=body.report_code, format=body.format,
                                 parameters=body.parameters, status="RUNNING",
                                 requested_by=user.id)
    db.add(export)
    db.flush()
    try:
        inspections = _report_inspections(db, body.report_code, body.parameters, user)
        extra = None
        if body.report_code == "R9":
            # FPA-kind only, like the R9 main sheet (_report_inspections):
            # joining only for a date range let PATROL/CHANGEOVER NG
            # verdicts inflate this summary so it never reconciled with
            # the inspections listed in the same export.
            if (body.parameters.get("date_from")
                    or body.parameters.get("date_to")
                    or _report_status(body.parameters)):
                ng_query = (db.query(models.InspectionCheckpoint.checkpoint_id,
                                     func.count())
                            .join(models.Inspection,
                                  models.Inspection.id ==
                                  models.InspectionCheckpoint.inspection_id)
                            .filter(models.InspectionCheckpoint.verdict == "NG",
                                    models.Inspection.inspection_kind == "FPA",
                                    models.Inspection.status != "DRAFT"))
                _r9_status = _report_status(body.parameters)
                if _r9_status:
                    ng_query = ng_query.filter(
                        models.Inspection.status == _r9_status)
                for _k in ("date_from", "date_to"):
                    if body.parameters.get(_k):
                        _dt, _exclusive = _report_date_bound(
                            body.parameters[_k], end=_k == "date_to")
                        if _k == "date_from":
                            ng_query = ng_query.filter(
                                models.Inspection.created_at >= _dt)
                        elif _exclusive:
                            ng_query = ng_query.filter(
                                models.Inspection.created_at < _dt)
                        else:
                            ng_query = ng_query.filter(
                                models.Inspection.created_at <= _dt)
                grouped = ng_query.group_by(
                    models.InspectionCheckpoint.checkpoint_id).all()
            else:
                grouped = _fpa_checkpoint_grouped(
                    db, models.InspectionCheckpoint.checkpoint_id,
                    ("NG",)).items()
            codes = dict(db.query(models.Checkpoint.id,
                                  models.Checkpoint.code).all())
            rows = sorted((codes[cp_id], count) for cp_id, count in grouped
                          if cp_id in codes)
            extra = {"NG by checkpoint": (["Checkpoint", "NG count"], [list(r) for r in rows])}
        # FPA-QA-019 size pre-check: estimate from the (already
        # row-capped) row count and reject BEFORE generating, so an
        # oversized report never burns the build CPU/memory. The
        # exact post-generation check below stays as backstop.
        # Estimates are deliberately generous per row (Excel ~350 B,
        # PDF ~120 B compressed/rendered) plus fixed overhead.
        max_size = settings.report_max_size_bytes
        if max_size > 0:
            extra_rows = sum(len(rows_) for _h, rows_ in
                             (extra or {}).values())
            per_row = 350 if body.format == "EXCEL" else 120
            estimated = 8192 + per_row * (len(inspections) + extra_rows)
            if estimated > max_size:
                raise ApiError(
                    422, "REPORT_SIZE_LIMIT_EXCEEDED",
                    f"Report of {len(inspections)} rows would exceed "
                    f"the {max_size}-byte limit (estimated "
                    f"{estimated} bytes); narrow the filters/date range",
                    {"limit_bytes": max_size,
                     "estimated_bytes": estimated,
                     "fields": {"parameters": ["report too large"]}})
        if body.format == "EXCEL":
            content = reports.build_excel(title, inspections, extra_sheets=extra)
            ext = "xlsx"
        else:
            content = reports.build_pdf(
                title, inspections, extra_sheets=extra,
                company_name=get_setting(db, "company.name", "") or "")
            ext = "pdf"
        max_size = settings.report_max_size_bytes
        if max_size > 0 and len(content) > max_size:
            # Raised before anything is written; the ApiError handler
            # below rolls back the export row, so no partial export or
            # oversized file is left behind.
            raise ApiError(
                422, "REPORT_SIZE_LIMIT_EXCEEDED",
                f"Generated report is {len(content)} bytes, exceeding "
                f"the {max_size}-byte limit; narrow the filters/"
                "date range",
                {"limit_bytes": max_size, "generated_bytes": len(content),
                 "fields": {"parameters": ["report too large"]}})
        object_key = f"reports/{export.id}.{ext}"
        with open(storage_path(object_key), "wb") as fh:
            fh.write(content)
        export.object_key = object_key
        export.size_bytes = len(content)
        export.row_count = len(inspections)
        export.status = "COMPLETED"
        export.expires_at = utcnow() + timedelta(
            days=get_setting(db, "reports.retention_days", 90) or 90)
        if user.is_active:
            notify(db, user.id, "REPORT_READY",
                   f"Report {body.report_code} ready",
                   title, entity_type="report_export",
                   entity_id=export.id,
                   dedupe_key=f"report:{export.id}")
    except ApiError:
        db.rollback()
        raise
    except Exception:
        # Detail logged server-side only; never return raw exception
        # text (SQL/paths) to clients.
        logger.exception("Report export %s (%s/%s) failed",
                         export.id, body.report_code, body.format)
        export.status = "FAILED"
        export.error_message = _EXPORT_FAILED_MESSAGE
    audit(db, user, "REPORT_EXPORT_CREATED", "report_export", export.id,
          after={"report_code": body.report_code, "format": body.format,
                 "status": export.status})
    db.commit()
    db.refresh(export)
    response.headers["Location"] = f"/api/v1/reports/exports/{export.id}"
    return {"id": export.id, "report_code": export.report_code, "format": export.format,
            "parameters": export.parameters, "status": export.status,
            "size_bytes": export.size_bytes, "row_count": export.row_count,
            "error_message": _export_error_message(export), "created_at": export.created_at}


_EXPORT_FAILED_MESSAGE = "Report generation failed. Please retry."


def _export_error_message(e) -> str | None:
    # Legacy FAILED rows may still hold a raw internal exception
    # string; never return it to the client.
    if e.status == "FAILED":
        return _EXPORT_FAILED_MESSAGE
    return e.error_message


def _export_expired(e) -> bool:
    if not e.expires_at:
        return False
    exp = e.expires_at.replace(tzinfo=timezone.utc) if e.expires_at.tzinfo is None else e.expires_at
    return exp < utcnow()


@router.get("/reports/exports", response_model=list[schemas.ReportExportOut])
def list_exports(user: models.User = Depends(require_permission("reports:read")),
                 db: Session = Depends(get_db)):
    rows = (db.query(models.ReportExport).filter_by(requested_by=user.id)
            .order_by(models.ReportExport.created_at.desc()).limit(50).all())
    return [{"id": e.id, "report_code": e.report_code, "format": e.format,
             "parameters": e.parameters, "status": e.status,
             "size_bytes": e.size_bytes, "row_count": e.row_count,
             "error_message": _export_error_message(e), "created_at": e.created_at} for e in rows]


@router.get("/reports/exports/{export_id}", response_model=schemas.ReportExportOut)
def get_export(export_id: uuid.UUID,
               user: models.User = Depends(require_permission("reports:read")),
               db: Session = Depends(get_db)):
    e = db.query(models.ReportExport).filter_by(id=export_id, requested_by=user.id).first()
    if not e:
        raise ApiError(404, "NOT_FOUND", "Report export not found")
    return {"id": e.id, "report_code": e.report_code, "format": e.format,
            "parameters": e.parameters, "status": e.status,
            "size_bytes": e.size_bytes, "row_count": e.row_count,
            "error_message": _export_error_message(e), "created_at": e.created_at}


@router.get("/reports/exports/{export_id}/download-url", response_model=schemas.DownloadUrlOut)
def export_download_url(export_id: uuid.UUID,
                        user: models.User = Depends(require_permission("reports:read")),
                        db: Session = Depends(get_db)):
    e = db.query(models.ReportExport).filter_by(id=export_id, requested_by=user.id).first()
    if not e or e.status != "COMPLETED" or _export_expired(e):
        raise ApiError(404, "NOT_FOUND", "Report export not available")
    # SEC-FPA-026: genuinely signed + expiring (was a fictional claim).
    return {"url": sign_download_url(
                f"/api/v1/reports/exports/{e.id}/download",
                f"report-export:{e.id}"),
            "expires_in_seconds": DOWNLOAD_URL_TTL_SECONDS}


@router.get("/reports/exports/{export_id}/download")
def export_download(export_id: uuid.UUID,
                    exp: int | None = None, sig: str | None = None,
                    user: models.User | None = Depends(
                        get_current_user_optional),
                    db: Session = Depends(get_db)):
    # SEC-FPA-026: either an authenticated reports:read owner, or a
    # valid unexpired signed URL for exactly this export.
    signed = verify_download_signature(f"report-export:{export_id}",
                                       exp, sig)
    if not signed:
        if user is None:
            raise ApiError(401, "UNAUTHENTICATED",
                           "Authentication or a valid signed download "
                           "URL is required")
        if "reports:read" not in user_permissions(user):
            # Authenticated but unauthorized: 403, matching the
            # detail/download-url routes (401 is unauthenticated only).
            raise ApiError(403, "FORBIDDEN",
                           "Missing permission: reports:read")
    query = db.query(models.ReportExport).filter_by(id=export_id)
    if not signed:
        query = query.filter_by(requested_by=user.id)
    e = query.first()
    if not e or e.status != "COMPLETED" or not e.object_key or _export_expired(e):
        raise ApiError(404, "NOT_FOUND", "Report export not available")
    path = storage_path(e.object_key)
    if not os.path.exists(path):
        raise ApiError(404, "NOT_FOUND", "Report file missing")
    e.download_count += 1
    e.downloaded_at = utcnow()
    audit(db, user, "REPORT_DOWNLOADED", "report_export", e.id)
    db.commit()
    media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
             if e.format == "EXCEL" else "application/pdf")
    ext = "xlsx" if e.format == "EXCEL" else "pdf"
    # Stream from disk: reading the whole file (up to the 25MB report
    # cap, unbounded if the cap is disabled) into memory per download
    # multiplies RAM under concurrent downloads.
    return FileResponse(
        path, media_type=media,
        headers={"Content-Disposition":
                 f'attachment; filename="fpa-{e.report_code}-{e.id}.{ext}"'})


# ---------------- Audit / settings / sync / health ----------------
@router.get("/audit-logs", response_model=schemas.CursorPageOut)
def list_audit(limit: int = Query(50, ge=1, le=200), cursor: str | None = None,
               action: str | None = None,
               entity_type: str | None = None, entity_id: uuid.UUID | None = None,
               actor_id: uuid.UUID | None = None,
               search: str | None = Query(None, max_length=120),
               date_from: datetime | None = None,
               date_to: datetime | None = None,
               user: models.User = Depends(require_permission("audit:read")),
               db: Session = Depends(get_db)):
    date_from, date_to = as_utc(date_from), as_utc(date_to)
    if date_from and date_to and date_to < date_from:
        # Same rule as dashboard/reports: inverted range is a 422,
        # never a silently empty audit trail that looks like
        # "nothing happened".
        raise ApiError(422, "VALIDATION_ERROR",
                       "date_to must not be before date_from",
                       {"fields": {"query.date_to": ["before date_from"]}})
    # Outer-join the actor so responses carry the user name (audit UI must
    # not need a second users fetch) and search can match on it.
    query = (db.query(models.AuditLog, models.User.full_name, models.User.username)
             .outerjoin(models.User, models.AuditLog.actor_id == models.User.id))
    if action:
        query = query.filter(models.AuditLog.action == action)
    if entity_type:
        query = query.filter(models.AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.filter(models.AuditLog.entity_id == entity_id)
    if actor_id:
        query = query.filter(models.AuditLog.actor_id == actor_id)
    if date_from:
        query = query.filter(models.AuditLog.created_at >= date_from)
    if date_to:
        query = query.filter(models.AuditLog.created_at <= date_to)
    if search and search.strip():
        needle = "%" + search.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        query = query.filter(or_(
            models.AuditLog.action.ilike(needle, escape="\\"),
            models.AuditLog.entity_type.ilike(needle, escape="\\"),
            models.AuditLog.actor_role.ilike(needle, escape="\\"),
            models.User.full_name.ilike(needle, escape="\\"),
            models.User.username.ilike(needle, escape="\\"),
        ))
    # Cursor pagination (QA-08), same scheme as GET /inspections:
    # base64("<created_at iso>|<id>"), newest first, id breaks ties.
    if cursor:
        cursor_created, cursor_id = decode_created_id_cursor(cursor)
        query = query.filter(or_(models.AuditLog.created_at < cursor_created,
                                 (models.AuditLog.created_at == cursor_created) &
                                 (models.AuditLog.id < cursor_id)))
    rows = (query.order_by(models.AuditLog.created_at.desc(),
                           models.AuditLog.id.desc())
            .limit(limit + 1).all())
    page = cursor_page(rows, limit,
                       lambda row: created_id_cursor(row[0].created_at, row[0].id))
    page["data"] = [{"id": r.id, "actor_id": r.actor_id, "actor_role": r.actor_role,
                     "actor_name": actor_name, "actor_username": actor_username,
                     "action": r.action, "entity_type": r.entity_type,
                     "entity_id": r.entity_id, "before": r.before, "after": r.after,
                     "created_at": utc_iso(r.created_at)}
                    for r, actor_name, actor_username in page["data"]]
    return page


@router.get("/audit-logs/verify-chain",
            response_model=schemas.AuditChainVerifyOut)
def verify_audit_chain_endpoint(
        user: models.User = Depends(require_permission("audit:read")),
        db: Session = Depends(get_db)):
    """Recompute the audit hash chain (finding 5). Read-only: verifying
    does not itself append an audit row. Same check as the
    ``python -m app.audit_verify`` CLI (cron example in
    docs/SECURITY.md). A broken chain is a 200 with ``ok=false`` and
    ``first_broken`` identifying the row — it is a report, not a
    request error."""
    from .audit_verify import verify_audit_chain
    return verify_audit_chain(db)


@router.get("/settings", response_model=list[schemas.SettingOut])
def list_settings(user: models.User = Depends(require_permission("settings:read")),
                  db: Session = Depends(get_db)):
    return [{"key": s.key, "value": s.value, "value_type": s.value_type,
             "description": s.description}
            for s in db.query(models.ApplicationSetting)
            .order_by(models.ApplicationSetting.key).all()]


@router.patch("/settings/{key}", response_model=schemas.SettingOut)
def patch_setting(key: str, body: schemas.SettingPatch,
                  user: models.User = Depends(require_permission("settings:manage")),
                  db: Session = Depends(get_db)):
    row = db.query(models.ApplicationSetting).filter_by(key=key).first()
    if not row:
        raise ApiError(404, "NOT_FOUND", "Setting not found")
    v = body.value
    if key == "gauges.reminder_window_days":
        # Seeded as JSON null (unconfigured) but semantically an
        # optional day count; the JSON type check would reject every
        # value the consumer accepts, making it unconfigurable.
        # Special-cased regardless of the stored value_type so
        # existing DB rows (JSON type) work without a migration.
        if v is not None and (not isinstance(v, int)
                              or isinstance(v, bool) or v < 0):
            raise ApiError(422, "VALIDATION_ERROR",
                           "gauges.reminder_window_days must be an "
                           "integer >= 0 or null",
                           {"fields": {"value": ["integer >= 0 or null"]}})
        type_ok = True
    else:
        type_ok = {"INT": isinstance(v, int) and not isinstance(v, bool),
                   "BOOL": isinstance(v, bool),
                   "STRING": isinstance(v, str),
                   "JSON": isinstance(v, (dict, list))}.get(row.value_type, True)
    if not type_ok:
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Setting {key} expects {row.value_type}",
                       {"fields": {"value": [f"must be {row.value_type}"]}})
    if row.value_type == "INT" and isinstance(v, int) and v < 0:
        raise ApiError(422, "VALIDATION_ERROR", "Setting value cannot be negative",
                       {"fields": {"value": ["must be >= 0"]}})
    if key == "barcode.patterns":
        # Consumers call patterns.get(barcode_type): a JSON list passed
        # the generic JSON type check and then 500'd every barcode
        # PUT/submit. Unknown keys were silently stored (a typo'd type
        # name meant the intended format check never applied), and an
        # empty regex matches every value, silently disabling the
        # format check Quality thought they had configured.
        if not isinstance(v, dict) or not set(v) <= {
                "INTERNAL", "EXTERNAL", "BIN_CARD"}:
            raise ApiError(422, "VALIDATION_ERROR",
                           "barcode.patterns must be an object keyed by "
                           "INTERNAL / EXTERNAL / BIN_CARD",
                           {"fields": {"value": ["object with INTERNAL/"
                                                  "EXTERNAL/BIN_CARD keys"]}})
        import re as _re
        for pat in v.values():
            if pat is not None:
                if not isinstance(pat, str) or not pat.strip() \
                        or len(pat) > 256:
                    raise ApiError(422, "VALIDATION_ERROR",
                                   "Barcode pattern must be a non-empty "
                                   "regex or null",
                                   {"fields": {"value": ["non-empty regex or null"]}})
                try:
                    _re.compile(pat)
                except Exception:
                    raise ApiError(422, "VALIDATION_ERROR", "Invalid barcode regex",
                                   {"fields": {"value": ["invalid regex"]}})
    if key == "barcode.duplicate_policy" and v not in (
            "WARN", "REVIEW", "BLOCK"):
        raise ApiError(422, "VALIDATION_ERROR",
                       "barcode.duplicate_policy must be WARN, REVIEW or BLOCK",
                       {"fields": {"value": ["WARN | REVIEW | BLOCK"]}})
    if key in ("retention.years", "sync.reference_stale_hours",
               "photos.max_bytes", "reports.retention_days") \
            and isinstance(v, int) and v < 1:
        # 0 is never a meaningful value for these (retention 0 years,
        # max photo size 0 bytes blocking every upload, stale-after
        # 0 hours); the generic INT check only rejected negatives.
        raise ApiError(422, "VALIDATION_ERROR",
                       f"Setting {key} must be at least 1",
                       {"fields": {"value": ["must be >= 1"]}})
    # Sanity ceilings (not factory limits): unbounded values silently
    # break consumers — retention 999999 years, photos.max_bytes=1
    # (every upload rejected) or 10^15 (cap effectively off), a
    # 5000-char company name in every report header.
    _bounds = {"retention.years": (1, 100),
               "sync.reference_stale_hours": (1, 24 * 365),
               "photos.max_bytes": (1024, 100 * 1024 * 1024),
               "reports.retention_days": (1, 3650),
               "gauges.reminder_window_days": (0, 3650)}
    if key in _bounds and isinstance(v, int) and not isinstance(v, bool):
        lo, hi = _bounds[key]
        if not lo <= v <= hi:
            raise ApiError(422, "VALIDATION_ERROR",
                           f"Setting {key} must be between {lo} and {hi}",
                           {"fields": {"value": [f"out of range {lo}-{hi}"]}})
    if key == "company.name" and isinstance(v, str) and len(v) > 255:
        raise ApiError(422, "VALIDATION_ERROR",
                       "company.name must be at most 255 characters",
                       {"fields": {"value": ["max 255 characters"]}})
    # SEC-FPA-006: an Administrator alone must not disable the
    # four-eyes rule (that re-enables self-approval plant-wide) or
    # weaken lockout into uselessness. Re-enabling/tightening stays
    # allowed; disabling needs a company dual-control decision
    # (docs/SECURITY-DECISIONS.md). Attempts are audited.
    if key == "review.four_eyes" and body.value is False:
        audit(db, user, "SETTING_CHANGE_REJECTED", "application_setting",
              None, before={key: row.value}, after={key: False,
              "reason": "four_eyes_disable_requires_dual_control"})
        db.commit()
        raise ApiError(403, "FORBIDDEN",
                       "Disabling review.four_eyes requires dual control "
                       "(Administrator + Quality Manager); it cannot be "
                       "done by an Administrator alone")
    if key == "auth.lockout_threshold" and not (3 <= v <= 10):
        raise ApiError(422, "VALIDATION_ERROR",
                       "auth.lockout_threshold must be between 3 and 10",
                       {"fields": {"value": ["out of range 3-10"]}})
    if key == "auth.lockout_minutes" and not (5 <= v <= 1440):
        raise ApiError(422, "VALIDATION_ERROR",
                       "auth.lockout_minutes must be between 5 and 1440",
                       {"fields": {"value": ["out of range 5-1440"]}})
    before = row.value
    row.value = body.value
    row.updated_by = user.id
    audit(db, user, "SETTING_UPDATED", "application_setting", None,
          before={key: before}, after={key: body.value})
    db.commit()
    db.refresh(row)
    return {"key": row.key, "value": row.value, "value_type": row.value_type,
            "description": row.description}


# Every table whose rows reach the reference-data payload (directly
# or nested: QR payloads, grade reference photos, checkpoint codes).
_REFERENCE_DATA_MODELS = (
    models.ProductionArea, models.Machine, models.MachineQrCode,
    models.Part, models.PartRevision, models.SurfaceGrade,
    models.ReferencePhoto, models.InspectionTemplate,
    models.InspectionTemplateVersion, models.Checkpoint,
    models.CheckpointVersion,
)


def _reference_data_etag(db: Session, user: models.User) -> str:
    """Cheap validator for the reference-data bundle: one UNION ALL
    of count+max(updated_at) per master table (all small), hashed —
    no payload serialization on a 304. Any in-app master-data write
    moves it: insert/delete changes a count, an ORM edit/soft-delete
    bumps updated_at (TimestampMixin onupdate). Trade-off, same as
    the dashboard fingerprint: a direct-DB edit that leaves
    updated_at untouched is not detected. The QR-visibility bit is
    part of the validator because machine_out strips qr_payload for
    viewers without qr_labels:read/manage (SEC-FPA-021) — two
    viewers must never share an ETag across that boundary.
    synced_at is deliberately excluded: it changes every request
    and would make the ETag useless."""
    probe = union_all(*[
        select(literal(model.__tablename__).label("t"),
               func.count(model.id).label("n"),
               func.max(model.updated_at).label("u"))
        for model in _REFERENCE_DATA_MODELS])
    rows = db.execute(probe).all()
    qr_visible = bool({"qr_labels:read", "qr_labels:manage"}
                      & user_permissions(user))
    fingerprint = repr((qr_visible,
                        sorted((t, n, str(u)) for t, n, u in rows)))
    return '"' + hashlib.sha256(fingerprint.encode()).hexdigest() + '"'


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate == "*" or candidate.removeprefix("W/") == etag:
            return True
    return False


# FPA offline bundle (machines/parts/grades/templates): gated on
# inspections:read like the operational reads it mirrors — a Store
# Receiver (sqm:read/iqc:receive/parts:read only) must not receive
# the full FPA master/template bundle. Inspector/QE/QM/Admin all
# hold inspections:read, so mobile sync is unaffected.
@router.get("/sync/reference-data", response_model=dict)
def reference_data(response: Response,
                   if_none_match: str | None = Header(
                       default=None, alias="If-None-Match"),
                   user: models.User = Depends(
                       require_permission("inspections:read")),
                   db: Session = Depends(get_db)):
    # 365KB-5.2MB bundle, re-fetched on every mobile sync: ETag +
    # If-None-Match -> 304 skips both serialization and bandwidth
    # when master data is unchanged. private/no-cache: the payload
    # is authenticated (and may carry QR scan credentials), so it
    # must revalidate and never sit in a shared cache.
    etag = _reference_data_etag(db, user)
    cache_headers = {"ETag": etag,
                     "Cache-Control": "private, no-cache"}
    if _etag_matches(if_none_match, etag):
        return Response(status_code=304, headers=cache_headers)
    response.headers.update(cache_headers)
    areas = db.query(models.ProductionArea).order_by(models.ProductionArea.sort_order).all()
    counts = dict(db.query(models.Machine.area_id, func.count(models.Machine.id))
                  .filter(models.Machine.deleted_at.is_(None),
                          models.Machine.is_active.is_(True))
                  .group_by(models.Machine.area_id).all())
    machines = (db.query(models.Machine).options(joinedload(models.Machine.area))
                .filter(models.Machine.deleted_at.is_(None),
                        models.Machine.is_active.is_(True))
                .order_by(models.Machine.code).all())
    parts = (db.query(models.Part).options(joinedload(models.Part.revisions))
             .filter(models.Part.deleted_at.is_(None), models.Part.is_active.is_(True)).all())
    grades = db.query(models.SurfaceGrade).order_by(models.SurfaceGrade.sort_order).all()
    # Batched serializer inputs: this is the mobile offline-sync hot
    # path — was 1 QR query/machine (41) + 1 photo query/grade +
    # per-template version/checkpoint lazy loads (~21/template).
    prime_area_machine_counts(db, counts)
    prefetch_machine_qr_codes(db, [m.id for m in machines])
    prefetch_grade_photos(db, [g.id for g in grades])
    active_templates = (db.query(models.InspectionTemplate)
                        .filter_by(is_active=True).all())
    published = published_template_versions(
        db, [t.id for t in active_templates])
    templates = [{"id": str(t.id), "code": t.code, "name": t.name,
                  "area_id": str(t.area_id) if t.area_id else None,
                  "part_id": str(t.part_id) if t.part_id else None,
                  "published_version": template_version_out(published[t.id])}
                 for t in active_templates if t.id in published]
    return {"synced_at": utc_iso(utcnow()),
            "areas": [area_out(a, counts.get(a.id, 0)) for a in areas],
            "machines": [machine_out(db, m, include_qr=True, viewer=user) for m in machines],
            "parts": [part_out(p) for p in parts],
            "grades": [grade_out(db, g) for g in grades],
            "templates": templates}


@router.post("/sync/sessions", response_model=schemas.MessageOut)
def sync_session(body: schemas.SyncSessionRequest,
                 idempotency_key: str | None = Header(default=None),
                 user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    # Replay protection via the existing Idempotency-Key pattern
    # (routers_inspections): device_id identifies the device, not a
    # session, so it cannot dedupe — the same device legitimately
    # syncs many times. A client retrying with the same key+payload
    # gets the stored response and no second DeviceSyncRecord (which
    # would double-count operations). No key = recorded as before.
    key = idempotency_key.strip() if idempotency_key else None
    if key and (len(key) > 128 or any(ord(ch) < 32 or ord(ch) == 127
                                      for ch in key)):
        raise ApiError(422, "VALIDATION_ERROR",
                       "Idempotency-Key must be at most 128 characters",
                       {"fields": {"Idempotency-Key": ["max 128 characters"]}})
    request_hash = None
    if key:
        request_hash = hashlib.sha256(json.dumps(
            body.model_dump(mode="json"), sort_keys=True,
            default=str).encode()).hexdigest()
        row = (db.query(models.IdempotencyKey)
               .filter_by(user_id=user.id, key=key).first())
        if row is not None and as_utc(row.expires_at) <= utcnow():
            db.delete(row)  # expired key is free again (7-day expiry)
            db.commit()
            row = None
        if row is not None:
            if row.endpoint != "POST /sync/sessions":
                raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                               "Idempotency-Key already used for a "
                               "different operation")
            if row.request_hash != request_hash:
                raise ApiError(422, "IDEMPOTENCY_KEY_REUSE",
                               "Idempotency-Key already used with a "
                               "different payload")
            return row.response_body
    record = models.DeviceSyncRecord(
        user_id=user.id, device_id=body.device_id, app_version=body.app_version,
        platform=body.platform, finished_at=utcnow(),
        operations_applied=body.operations_applied,
        operations_failed=body.operations_failed, conflicts=body.conflicts)
    db.add(record)
    db.flush()
    response_body = {"message": "Sync session recorded"}
    if key:
        db.add(models.IdempotencyKey(
            key=key, user_id=user.id, endpoint="POST /sync/sessions",
            request_hash=request_hash, response_status=200,
            response_body=response_body, resource_id=record.id,
            expires_at=utcnow() + timedelta(days=7)))
    audit(db, user, "SYNC_SESSION", "device", None,
          after={"device_id": body.device_id, "applied": body.operations_applied,
                 "failed": body.operations_failed, "conflicts": body.conflicts})
    db.commit()
    return response_body


@router.get("/health", response_model=schemas.HealthOut)
def health():
    return {"status": "ok", "service": "digital-fpa-api", "version": "1.0.0"}


@router.get("/ready", response_model=schemas.HealthOut)
def ready(db: Session = Depends(get_db)):
    try:
        db.execute(func.now())
        db.query(models.ProductionArea).first()
    except Exception:
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Database unavailable")
    return {"status": "ready", "service": "digital-fpa-api", "version": "1.0.0"}


# ---------------- Shop-floor TV display (read-only live feed) ----------------
# Registered here so the platform router (already mounted in main.py)
# carries it; implementation in app/shop_floor.py.
from .shop_floor import router as _shop_floor_router  # noqa: E402

router.include_router(_shop_floor_router)
