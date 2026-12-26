"""E2E agent 9/10 — reports & data accuracy reconciliation.

The module seeds the synthetic DEMO dataset (seed.demo.generate, 420
inspections) into the isolated conftest test DB, then reconciles every
figure the API/exports show against RAW SQL executed directly on the
same database (no ORM aggregates shared with the code under test):

- Excel/PDF export rows vs SQL (status/area/machine counts, rejection %,
  date-range + date-only IST-day filters, R2/R3/R4/R6/R8/R9/R10)
- dashboard summary vs SQL (total/approved/rejected/pending, approval
  rate, OK/NG, by_area/by_machine/by_inspector, IST trend buckets,
  area machine counts 29/7/5, recent list)
- register filters (status/area/machine/search/date) vs SQL, cursor
  pagination collecting every page
- report/dashboard/audit permissions (wrong role -> 403) and the QE
  inspector-name derivation path (QE has reports:generate, no users:read)
- audit-log completeness (create/submit/review/import/QR/settings/
  export/handover logged with actor name+role; filters vs SQL)
- IST dates: backend timestamps are UTC ``Z``; IST calendar-day bounds
  (+05:30) must select exactly the IST day; trend buckets are IST dates
- recent-exports list accuracy vs SQL (own exports only, newest first)
- shift-handover summary + PDF figures vs SQL for the shift period

Calendar-day semantics asserted here are the product's own: web register
and audit pages send IST full-day bounds, the dashboard window is IST
calendar days (web/src/dates.ts), and report date inputs are IST
calendar dates — so a date-only report bound must cover the whole IST
day, and a monthly report must cover the IST month.
"""
import base64
import io
import re
import tempfile
import uuid
import zlib
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from tests.conftest import attach_barcode_photos, auth, fill_unset_checkpoints

IST = ZoneInfo("Asia/Kolkata")
STATUSES = ("DRAFT", "PENDING", "SUBMITTED", "APPROVED", "REJECTED",
            "UNDER_REVIEW", "CLOSED")
DEMO_INSPECTIONS = 420


# ------------------------------------------------------------------ setup
@pytest.fixture(scope="module")
def demo(client, tokens):
    """Seed DEMO inspections into the isolated test DB (module reset in
    conftest already created roles/areas/41 machines/demo users)."""
    from app.database import SessionLocal
    from seed.demo import generate

    db = SessionLocal()
    try:
        summary = generate(db, target_inspections=DEMO_INSPECTIONS,
                           storage_dir=tempfile.mkdtemp(prefix="fpa-demo-"))
    finally:
        db.close()
    assert summary["created"] == DEMO_INSPECTIONS, summary
    assert summary["machines"] == 41
    return summary


# -------------------------------------------------------------- raw SQL
def sql(query, **params):
    from app.database import engine
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text(query), params).mappings()]


def sql_one(query, **params):
    rows = sql(query, **params)
    assert len(rows) == 1, (query, rows)
    return rows[0]


def sql_count(query, **params):
    return sql_one(query, **params)["n"]


def norm_id(value):
    return str(value).replace("-", "").lower()


def db_ts(dt):
    """Naive-UTC string as stored in SQLite, for raw-SQL bounds."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")


def ist_day_bounds_utc(day):
    start = datetime.combine(day, time.min, tzinfo=IST)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def clone_inspection(created_at, status="APPROVED", number=None,
                     inspector_id=None, submitted_at=None):
    """Insert a copy of an existing inspection row at an exact instant
    (boundary probes). Returns the new id (hex)."""
    cols = [r["name"] for r in sql("PRAGMA table_info(inspections)")]
    src = sql_one("SELECT * FROM inspections WHERE inspection_number IS NOT NULL "
                  "ORDER BY created_at DESC LIMIT 1")
    row = dict(src)
    new_id = uuid.uuid4().hex
    row.update(id=new_id, status=status,
               inspection_number=number or f"FPA-E2E-{new_id[:8].upper()}",
               created_at=db_ts(created_at), updated_at=db_ts(created_at),
               submitted_at=db_ts(submitted_at or created_at),
               closed_at=None, client_created_at=db_ts(created_at))
    if inspector_id:
        row["inspector_id"] = norm_id(inspector_id)
    from app.database import engine
    with engine.begin() as conn:
        conn.execute(
            text(f"INSERT INTO inspections ({','.join(cols)}) "
                 f"VALUES ({','.join(':' + c for c in cols)})"),
            {c: row[c] for c in cols})
    return new_id


# ------------------------------------------------------------- API helpers
def export(client, tokens, code, fmt="EXCEL", parameters=None, who="qm01"):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, who),
                    json={"report_code": code, "format": fmt,
                          "parameters": parameters or {}})
    assert r.status_code == 201, r.text
    meta = r.json()
    assert meta["status"] == "COMPLETED", meta
    dl = client.get(f"/api/v1/reports/exports/{meta['id']}/download",
                    headers=auth(tokens, who))
    assert dl.status_code == 200, dl.text
    return meta, dl.content


def excel_rows(content):
    wb = load_workbook(io.BytesIO(content))
    ws = wb["Inspections"]
    headers = [c.value for c in ws[4]]
    rows = []
    for r in ws.iter_rows(min_row=5, values_only=True):
        if all(v is None for v in r):
            continue
        rows.append({h: ("" if v is None else v) for h, v in zip(headers, r)})
    return wb, headers, rows


def pdf_text(content):
    out = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", content, re.S):
        try:
            out.append(zlib.decompress(
                base64.a85decode(stream.strip(), adobe=True)).decode("latin-1"))
        except Exception:
            out.append(stream.decode("latin-1", "ignore"))
    # ReportLab escapes parentheses in literal strings: \(DEMO\)
    return "\n".join(out).replace("\\(", "(").replace("\\)", ")")


def collect_pages(client, tokens, path, who="qm01", **params):
    rows, cursor = [], None
    for _ in range(200):
        q = dict(params, limit=100)
        if cursor:
            q["cursor"] = cursor
        r = client.get(path, headers=auth(tokens, who), params=q)
        assert r.status_code == 200, r.text
        body = r.json()
        rows.extend(body["data"])
        if not body["has_more"]:
            return rows
        cursor = body["next_cursor"]
        assert cursor
    raise AssertionError("pagination did not terminate")


def sql_inspection_refs(where="1=1", **params):
    rows = sql(f"SELECT i.id, i.inspection_number FROM inspections i WHERE {where}",
               **params)
    return {r["inspection_number"] or str(uuid.UUID(r["id"])) for r in rows}


def assert_excel_matches_sql(content, meta, where="1=1", **params):
    _, _, rows = excel_rows(content)
    expected_refs = sql_inspection_refs(where, **params)
    assert meta["row_count"] == len(expected_refs), (
        f"row_count {meta['row_count']} != SQL {len(expected_refs)}")
    assert len(rows) == len(expected_refs)
    assert {str(r["Inspection No"]) for r in rows} == expected_refs
    # counts by status / area / machine derived from the sheet == SQL
    for column, sql_col, join in (
            ("Status", "i.status", ""),
            ("Area", "a.name", "JOIN production_areas a ON a.id=i.area_id"),
            ("Machine", "m.code", "JOIN machines m ON m.id=i.machine_id")):
        sheet = Counter(r[column] for r in rows)
        truth = {r["k"]: r["n"] for r in sql(
            f"SELECT {sql_col} AS k, COUNT(*) AS n FROM inspections i {join} "
            f"WHERE {where} GROUP BY {sql_col}", **params)}
        assert dict(sheet) == truth, (column, dict(sheet), truth)
    # rejection % (of total and of decided) from the sheet == SQL
    total = len(rows)
    rejected = sum(1 for r in rows if r["Status"] == "REJECTED")
    approved = sum(1 for r in rows if r["Status"] == "APPROVED")
    sql_rej = sql_count(f"SELECT COUNT(*) n FROM inspections i WHERE {where} "
                        "AND i.status='REJECTED'", **params)
    sql_app = sql_count(f"SELECT COUNT(*) n FROM inspections i WHERE {where} "
                        "AND i.status='APPROVED'", **params)
    assert (rejected, approved) == (sql_rej, sql_app)
    if total:
        assert rejected / total == pytest.approx(sql_rej / total)
    if approved + rejected:
        assert rejected / (approved + rejected) == pytest.approx(
            sql_rej / (sql_app + sql_rej))
    return rows


# ============================================================ seed / areas
def test_demo_seed_and_area_machine_counts_29_7_5(client, tokens, demo):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "qm01")).json()
    api_counts = {a["code"]: a["machine_count"] for a in areas}
    truth = {r["code"]: r["n"] for r in sql(
        "SELECT a.code, COUNT(m.id) n FROM production_areas a "
        "LEFT JOIN machines m ON m.area_id=a.id AND m.deleted_at IS NULL "
        "AND m.is_active=1 GROUP BY a.code")}
    assert api_counts == truth == {"MOULDING": 29, "ASSEMBLY_ONLINE": 7,
                                   "FIREWALL": 5}
    assert sql_count("SELECT COUNT(*) n FROM inspections") >= DEMO_INSPECTIONS
    statuses = {r["status"] for r in sql(
        "SELECT DISTINCT status FROM inspections")}
    assert {"APPROVED", "REJECTED", "PENDING", "DRAFT", "UNDER_REVIEW"} <= statuses
    # reference-data (mobile sync) carries the same 41 machines / counts
    ref = client.get("/api/v1/sync/reference-data",
                     headers=auth(tokens, "inspector01")).json()
    assert len(ref["machines"]) == 41
    assert {a["code"]: a["machine_count"] for a in ref["areas"]} == truth


# ================================================================ dashboard
def _dashboard(client, tokens, who="qm01", **params):
    r = client.get("/api/v1/dashboard/summary", headers=auth(tokens, who),
                   params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _assert_dashboard_vs_sql(d, where="1=1", **params):
    total = sql_count(f"SELECT COUNT(*) n FROM inspections i WHERE {where}",
                      **params)
    by_status = {s: 0 for s in STATUSES}
    by_status.update({r["status"]: r["n"] for r in sql(
        f"SELECT i.status, COUNT(*) n FROM inspections i WHERE {where} "
        "GROUP BY i.status", **params)})
    assert d["total"] == total
    assert d["by_status"] == by_status
    approved, rejected = by_status["APPROVED"], by_status["REJECTED"]
    pending = (by_status["UNDER_REVIEW"] + by_status["PENDING"]
               + by_status["SUBMITTED"])
    assert approved + rejected + pending + by_status["DRAFT"] \
        + by_status["CLOSED"] == total
    decided = approved + rejected
    assert d["approval_rate"] == (round(approved / decided, 4) if decided else None)
    # by_area: every area present, totals + status split == SQL
    assert len(d["by_area"]) == 3
    for area in d["by_area"]:
        truth = {r["status"]: r["n"] for r in sql(
            "SELECT i.status, COUNT(*) n FROM inspections i "
            "JOIN production_areas a ON a.id=i.area_id "
            f"WHERE a.code=:code AND {where} GROUP BY i.status",
            code=area["code"], **params)}
        assert area["by_status"] == truth, area["code"]
        assert area["total"] == sum(truth.values())
    assert sum(a["total"] for a in d["by_area"]) == total
    # by_machine (cap 41 == all seeded machines, so exact) and inspector
    machine_truth = {r["code"]: r["n"] for r in sql(
        "SELECT m.code, COUNT(*) n FROM inspections i "
        f"JOIN machines m ON m.id=i.machine_id WHERE {where} GROUP BY m.code",
        **params)}
    assert {m["machine_code"]: m["total"] for m in d["by_machine"]} == machine_truth
    assert sum(m["total"] for m in d["by_machine"]) == total
    inspector_truth = {r["full_name"]: r["n"] for r in sql(
        "SELECT u.full_name, COUNT(*) n FROM inspections i "
        f"JOIN users u ON u.id=i.inspector_id WHERE {where} "
        "GROUP BY u.full_name", **params)}
    assert {i["inspector"]: i["total"] for i in d["by_inspector"]} == inspector_truth
    # OK/NG verdicts (join only needed for a date range; same truth either way)
    verdicts = {r["verdict"]: r["n"] for r in sql(
        "SELECT c.verdict, COUNT(*) n FROM inspection_checkpoints c "
        "JOIN inspections i ON i.id=c.inspection_id "
        f"WHERE c.verdict IN ('PASS','NG') AND {where} GROUP BY c.verdict",
        **params)}
    assert d["ok_vs_ng"] == {"OK": verdicts.get("PASS", 0),
                             "NG": verdicts.get("NG", 0)}
    # recent: newest 10 by created_at in range
    recent_truth = [norm_id(r["id"]) for r in sql(
        f"SELECT i.id FROM inspections i WHERE {where} "
        "ORDER BY i.created_at DESC, i.id DESC LIMIT 10", **params)]
    assert [norm_id(r["id"]) for r in d["recent"]] == recent_truth
    return total, by_status


def test_dashboard_summary_reconciles_with_sql(client, tokens, demo):
    _assert_dashboard_vs_sql(_dashboard(client, tokens))


def test_dashboard_ist_window_and_trend_reconcile_with_sql(client, tokens, demo):
    # Exactly what the web dashboard sends for "Last 7 days": IST-midnight
    # window start as a UTC instant (web/src/dates.ts istWindowStartISO).
    today_ist = datetime.now(IST).date()
    start_day = today_ist - timedelta(days=6)
    start_utc, _ = ist_day_bounds_utc(start_day)
    d = _dashboard(client, tokens, date_from=start_utc.strftime(
        "%Y-%m-%dT%H:%M:%SZ"))
    total, _ = _assert_dashboard_vs_sql(
        d, "i.created_at >= :start", start=db_ts(start_utc))
    # Trend buckets are IST calendar dates and sum to the window total.
    trend_truth = {}
    for r in sql("SELECT date(created_at, '+5 hours', '+30 minutes') d, "
                 "status, COUNT(*) n FROM inspections "
                 "WHERE created_at >= :start GROUP BY d, status",
                 start=db_ts(start_utc)):
        trend_truth.setdefault(r["d"], {})[r["status"]] = r["n"]
    trend_api = {t["date"]: t for t in d["trend"] if t["total"]}
    assert {k: v["by_status"] for k, v in trend_api.items()} == trend_truth
    assert sum(t["total"] for t in d["trend"]) == total
    # zero-filled axis spans the IST window start..today, no UTC spill day
    assert d["trend"][0]["date"] == start_day.isoformat()
    assert d["trend"][-1]["date"] == today_ist.isoformat()


def test_dashboard_single_ist_day_trend_bucket(client, tokens, demo):
    # An inspection at 20:00 UTC is 01:30 IST the NEXT day; its trend
    # bucket must be the IST date the UI displays (DD/MM/YYYY of bucket).
    day = date(2026, 12, 20)
    probe = clone_inspection(datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc),
                             number="FPA-E2E-TREND1")
    start_utc, end_utc = ist_day_bounds_utc(day)
    d = _dashboard(client, tokens,
                   date_from=start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   date_to=(end_utc - timedelta(seconds=1)).strftime(
                       "%Y-%m-%dT%H:%M:%SZ"))
    total, _ = _assert_dashboard_vs_sql(
        d, "i.created_at >= :s AND i.created_at < :e",
        s=db_ts(start_utc), e=db_ts(end_utc))
    assert total >= 1
    nonzero = [t for t in d["trend"] if t["total"]]
    assert [t["date"] for t in nonzero] == [day.isoformat()], d["trend"]
    assert nonzero[0]["total"] == total
    assert sql_count("SELECT COUNT(*) n FROM inspections WHERE id=:id",
                     id=probe) == 1


def test_dashboard_ng_pareto_reconciles_with_sql(client, tokens, demo):
    rows = client.get("/api/v1/dashboard/ng-pareto",
                      headers=auth(tokens, "qm01")).json()
    truth = {r["code"]: r["n"] for r in sql(
        "SELECT cp.code, COUNT(*) n FROM inspection_checkpoints c "
        "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
        "WHERE c.verdict='NG' GROUP BY cp.code")}
    assert {r["checkpoint_code"]: r["ng_count"] for r in rows} == truth
    assert sum(r["ng_count"] for r in rows) == sum(truth.values())
    if rows:
        assert rows[-1]["cumulative_share"] == 1.0
        assert [r["ng_count"] for r in rows] == sorted(
            (r["ng_count"] for r in rows), reverse=True)


def test_dashboard_permissions(client, tokens, demo):
    assert client.get("/api/v1/dashboard/summary",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/dashboard/ng-pareto",
                      headers=auth(tokens, "inspector01")).status_code == 403
    for who in ("qe01", "qm01", "admin"):
        assert client.get("/api/v1/dashboard/summary",
                          headers=auth(tokens, who)).status_code == 200
    assert client.get("/api/v1/dashboard/summary").status_code == 401


# ================================================================== exports
def test_excel_r7_all_rows_counts_rejection_pct_vs_sql(client, tokens, demo):
    meta, content = export(client, tokens, "R7")
    rows = assert_excel_matches_sql(content, meta)
    # spot-check row-level fields against SQL for a submitted row
    sample = next(r for r in rows if r["Status"] == "REJECTED")
    truth = sql_one(
        "SELECT i.status, a.name area, m.code machine, p.part_number, "
        "u.full_name inspector, g.code grade FROM inspections i "
        "JOIN production_areas a ON a.id=i.area_id "
        "JOIN machines m ON m.id=i.machine_id "
        "JOIN part_revisions pr ON pr.id=i.part_revision_id "
        "JOIN parts p ON p.id=pr.part_id "
        "JOIN users u ON u.id=i.inspector_id "
        "LEFT JOIN surface_grades g ON g.id=i.surface_grade_id "
        "WHERE i.inspection_number=:num", num=sample["Inspection No"])
    assert sample["Area"] == truth["area"]
    assert sample["Machine"] == truth["machine"]
    assert sample["Part Number"] == truth["part_number"]
    assert sample["Inspector"] == truth["inspector"]
    assert sample["Grade"] == (truth["grade"] or "")
    barcodes = {r["barcode_type"]: r["value"] for r in sql(
        "SELECT b.barcode_type, b.value FROM inspection_barcodes b "
        "JOIN inspections i ON i.id=b.inspection_id "
        "WHERE i.inspection_number=:num", num=sample["Inspection No"])}
    assert sample["Internal Barcode"] == barcodes.get("INTERNAL", "")
    assert sample["External Barcode"] == barcodes.get("EXTERNAL", "")
    assert sample["Bin Card Barcode"] == barcodes.get("BIN_CARD", "")
    ng = sorted(r["code"] for r in sql(
        "SELECT cp.code FROM inspection_checkpoints c "
        "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
        "JOIN inspections i ON i.id=c.inspection_id "
        "WHERE i.inspection_number=:num AND c.verdict='NG'",
        num=sample["Inspection No"]))
    assert sample["NG Checkpoints"] == ", ".join(ng)
    assert sample["Submitted"].endswith("Z")  # backend UTC Z


def test_excel_filtered_reports_vs_sql(client, tokens, demo):
    area = sql_one("SELECT id, code FROM production_areas WHERE code='MOULDING'")
    machine = sql_one(
        "SELECT m.id, m.code, COUNT(*) n FROM inspections i "
        "JOIN machines m ON m.id=i.machine_id GROUP BY m.id "
        "ORDER BY n DESC LIMIT 1")
    inspector = sql_one(
        "SELECT u.id, u.full_name, COUNT(*) n FROM inspections i "
        "JOIN users u ON u.id=i.inspector_id GROUP BY u.id "
        "ORDER BY n DESC LIMIT 1")
    part = sql_one(
        "SELECT p.part_number, COUNT(*) n FROM inspections i "
        "JOIN part_revisions pr ON pr.id=i.part_revision_id "
        "JOIN parts p ON p.id=pr.part_id GROUP BY p.part_number "
        "ORDER BY n DESC LIMIT 1")
    cases = [
        ("R8", {}, "i.status='REJECTED'", {}),
        ("R3", {"area_id": str(uuid.UUID(area["id"]))},
         "i.area_id=:v", {"v": area["id"]}),
        ("R2", {"machine_id": str(uuid.UUID(machine["id"]))},
         "i.machine_id=:v", {"v": machine["id"]}),
        ("R6", {"inspector_id": str(uuid.UUID(inspector["id"]))},
         "i.inspector_id=:v", {"v": inspector["id"]}),
        ("R4", {"part_number": part["part_number"]},
         "i.part_revision_id IN (SELECT pr.id FROM part_revisions pr "
         "JOIN parts p ON p.id=pr.part_id WHERE p.part_number=:v)",
         {"v": part["part_number"]}),
    ]
    for code, params, where, sql_params in cases:
        meta, content = export(client, tokens, code, parameters=params)
        assert_excel_matches_sql(content, meta, where, **sql_params)
    # R5 barcode traceability: exactly the inspections carrying it
    bc = sql_one("SELECT value, normalized_value FROM inspection_barcodes "
                 "WHERE barcode_type='INTERNAL' LIMIT 1")
    meta, content = export(client, tokens, "R5",
                           parameters={"barcode": bc["value"].lower()})
    assert_excel_matches_sql(
        content, meta,
        "i.id IN (SELECT inspection_id FROM inspection_barcodes "
        "WHERE normalized_value=:v)", v=bc["normalized_value"])


def test_excel_report_timestamp_range_vs_sql(client, tokens, demo):
    start = datetime.now(timezone.utc) - timedelta(days=7)
    end = datetime.now(timezone.utc) + timedelta(days=1)
    meta, content = export(client, tokens, "R7", parameters={
        "date_from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date_to": end.strftime("%Y-%m-%dT%H:%M:%SZ")})
    assert_excel_matches_sql(
        content, meta, "i.created_at >= :s AND i.created_at <= :e",
        s=db_ts(start.replace(microsecond=0)), e=db_ts(end.replace(microsecond=0)))


def test_report_date_only_bounds_cover_whole_ist_day(client, tokens, demo):
    """Web report inputs are <input type=date>: date_from=date_to=<IST day>
    must return that whole IST day, not the single midnight instant."""
    day = datetime.now(IST).date() - timedelta(days=1)
    # boundary probe: 00:30 IST on `day` == 19:00 UTC the day before
    start_utc, end_utc = ist_day_bounds_utc(day)
    probe_number = "FPA-E2E-DATEONLY"
    if not sql("SELECT id FROM inspections WHERE inspection_number=:n",
               n=probe_number):
        clone_inspection(start_utc + timedelta(minutes=30), number=probe_number)
    meta, content = export(client, tokens, "R7", parameters={
        "date_from": day.isoformat(), "date_to": day.isoformat()})
    rows = assert_excel_matches_sql(
        content, meta, "i.created_at >= :s AND i.created_at < :e",
        s=db_ts(start_utc), e=db_ts(end_utc))
    assert probe_number in {r["Inspection No"] for r in rows}
    # same semantics for the R8/R9 date filters
    meta8, content8 = export(client, tokens, "R8", parameters={
        "date_from": day.isoformat(), "date_to": day.isoformat()})
    assert_excel_matches_sql(
        content8, meta8,
        "i.status='REJECTED' AND i.created_at >= :s AND i.created_at < :e",
        s=db_ts(start_utc), e=db_ts(end_utc))


def test_report_r10_month_is_ist_month(client, tokens, demo):
    today_ist = datetime.now(IST).date()
    month_start = today_ist.replace(day=1)
    start_utc, _ = ist_day_bounds_utc(month_start)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    end_utc, _ = ist_day_bounds_utc(next_month)
    probe_number = "FPA-E2E-MONTH1"
    if not sql("SELECT id FROM inspections WHERE inspection_number=:n",
               n=probe_number):
        # 01:00 IST on the 1st == previous UTC month 19:30
        clone_inspection(start_utc + timedelta(hours=1), number=probe_number)
    meta, content = export(client, tokens, "R10", parameters={
        "month": month_start.strftime("%Y-%m")})
    rows = assert_excel_matches_sql(
        content, meta, "i.created_at >= :s AND i.created_at < :e",
        s=db_ts(start_utc), e=db_ts(end_utc))
    assert probe_number in {r["Inspection No"] for r in rows}


def test_excel_r9_ng_sheet_vs_sql(client, tokens, demo):
    meta, content = export(client, tokens, "R9")
    wb, _, _ = excel_rows(content)
    assert "NG by checkpoint" in wb.sheetnames
    sheet = {r[0]: r[1] for r in wb["NG by checkpoint"].iter_rows(
        min_row=2, values_only=True) if r[0]}
    truth = {r["code"]: r["n"] for r in sql(
        "SELECT cp.code, COUNT(*) n FROM inspection_checkpoints c "
        "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
        "WHERE c.verdict='NG' GROUP BY cp.code")}
    assert sheet == truth
    # date-only filtered R9: NG sheet restricted to the IST day
    day = datetime.now(IST).date() - timedelta(days=1)
    start_utc, end_utc = ist_day_bounds_utc(day)
    _, content2 = export(client, tokens, "R9", parameters={
        "date_from": day.isoformat(), "date_to": day.isoformat()})
    wb2, _, _ = excel_rows(content2)
    sheet2 = {r[0]: r[1] for r in wb2["NG by checkpoint"].iter_rows(
        min_row=2, values_only=True) if r[0]}
    truth2 = {r["code"]: r["n"] for r in sql(
        "SELECT cp.code, COUNT(*) n FROM inspection_checkpoints c "
        "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
        "JOIN inspections i ON i.id=c.inspection_id "
        "WHERE c.verdict='NG' AND i.created_at >= :s AND i.created_at < :e "
        "GROUP BY cp.code", s=db_ts(start_utc), e=db_ts(end_utc))}
    assert sheet2 == truth2


def test_pdf_r8_total_and_rows_vs_sql(client, tokens, demo):
    meta, content = export(client, tokens, "R8", fmt="PDF")
    assert content.startswith(b"%PDF")
    rejected = sql("SELECT inspection_number FROM inspections "
                   "WHERE status='REJECTED'")
    assert meta["row_count"] == len(rejected)
    text = pdf_text(content)
    assert f"Total inspections: {len(rejected)}" in text
    missing = [r["inspection_number"] for r in rejected
               if r["inspection_number"] not in text]
    assert missing == []
    # no approved inspection leaks into the rejection PDF
    approved = sql_one("SELECT inspection_number FROM inspections "
                       "WHERE status='APPROVED' LIMIT 1")
    assert approved["inspection_number"] not in text


def test_pdf_r1_detail_vs_sql(client, tokens, demo):
    truth = sql_one(
        "SELECT i.id, i.inspection_number, i.status, m.code machine, "
        "p.part_number, u.full_name inspector FROM inspections i "
        "JOIN machines m ON m.id=i.machine_id "
        "JOIN part_revisions pr ON pr.id=i.part_revision_id "
        "JOIN parts p ON p.id=pr.part_id "
        "JOIN users u ON u.id=i.inspector_id "
        "WHERE i.status='REJECTED' LIMIT 1")
    meta, content = export(client, tokens, "R1", fmt="PDF", parameters={
        "inspection_id": str(uuid.UUID(truth["id"]))})
    assert meta["row_count"] == 1
    text = pdf_text(content)
    for expected in (truth["inspection_number"], truth["status"],
                     truth["machine"], truth["part_number"],
                     truth["inspector"]):
        assert expected in text, expected
    photos = sql_count("SELECT COUNT(*) n FROM inspection_photos "
                       "WHERE inspection_id=:id", id=truth["id"])
    assert f"Photographs attached: {photos}" in text


def test_recent_exports_list_accuracy(client, tokens, demo):
    mine_before = client.get("/api/v1/reports/exports",
                             headers=auth(tokens, "qm01")).json()
    meta, _ = export(client, tokens, "R7")
    listed = client.get("/api/v1/reports/exports",
                        headers=auth(tokens, "qm01")).json()
    assert listed[0]["id"] == meta["id"]  # newest first
    assert len(listed) == min(50, len(mine_before) + 1)
    qm_id = sql_one("SELECT id FROM users WHERE username='qm01'")["id"]
    truth = sql("SELECT id, report_code, format, status, row_count, "
                "size_bytes FROM report_exports WHERE requested_by=:u "
                "ORDER BY created_at DESC LIMIT 50", u=qm_id)
    assert [norm_id(e["id"]) for e in listed] == [norm_id(t["id"]) for t in truth]
    for entry, row in zip(listed, truth):
        assert entry["report_code"] == row["report_code"]
        assert entry["format"] == row["format"]
        assert entry["status"] == row["status"]
        assert entry["row_count"] == row["row_count"]
        assert entry["size_bytes"] == row["size_bytes"]
        assert entry["created_at"].endswith("Z")
    # another user's list never contains qm01's export; direct fetch 404
    qe_list = client.get("/api/v1/reports/exports",
                         headers=auth(tokens, "qe01")).json()
    assert meta["id"] not in {e["id"] for e in qe_list}
    assert client.get(f"/api/v1/reports/exports/{meta['id']}",
                      headers=auth(tokens, "qe01")).status_code == 404
    assert client.get(f"/api/v1/reports/exports/{meta['id']}/download",
                      headers=auth(tokens, "qe01")).status_code == 404


# ============================================================ permissions
def test_reports_permissions_wrong_role_403(client, tokens, demo):
    # catalog: every seeded role has reports:read
    for who in ("inspector01", "qe01", "qm01", "admin"):
        r = client.get("/api/v1/reports/catalog", headers=auth(tokens, who))
        assert r.status_code == 200 and len(r.json()) == 10
    assert client.get("/api/v1/reports/catalog").status_code == 401
    # inspector: only own R6; every other report 403
    for code in ("R1", "R2", "R3", "R4", "R5", "R7", "R8", "R9", "R10"):
        r = client.post("/api/v1/reports/exports",
                        headers=auth(tokens, "inspector01"),
                        json={"report_code": code, "format": "EXCEL",
                              "parameters": {}})
        assert r.status_code == 403, (code, r.text)
    own = client.post("/api/v1/reports/exports",
                      headers=auth(tokens, "inspector01"),
                      json={"report_code": "R6", "format": "EXCEL",
                            "parameters": {}})
    assert own.status_code == 201, own.text
    inspector_id = sql_one(
        "SELECT id FROM users WHERE username='inspector01'")["id"]
    assert own.json()["row_count"] == sql_count(
        "SELECT COUNT(*) n FROM inspections WHERE inspector_id=:u",
        u=inspector_id)
    # inspector asking for someone else's R6 -> 403
    other = sql_one("SELECT inspector_id FROM inspections LIMIT 1")
    r = client.post("/api/v1/reports/exports",
                    headers=auth(tokens, "inspector01"),
                    json={"report_code": "R6", "format": "EXCEL",
                          "parameters": {"inspector_id":
                                         str(uuid.UUID(other["inspector_id"]))}})
    assert r.status_code == 403, r.text
    # QE/QM/Admin generate everything (spot-check R7 + R6 for another)
    for who in ("qe01", "qm01", "admin"):
        meta, _ = export(client, tokens, "R7", who=who)
        assert meta["row_count"] == sql_count(
            "SELECT COUNT(*) n FROM inspections")
    # unknown report code / format are 422, not silent exports
    for payload in ({"report_code": "R99", "format": "EXCEL", "parameters": {}},
                    {"report_code": "R7", "format": "CSV", "parameters": {}}):
        r = client.post("/api/v1/reports/exports",
                        headers=auth(tokens, "qm01"), json=payload)
        assert r.status_code == 422, r.text


def test_qe_inspector_name_derivation_covers_all_inspectors(client, tokens, demo):
    """QE can generate R6 but has no users:read, so the web UI derives
    inspector names from inspections. Every inspector who has inspections
    (incl. one whose only inspection is old, outside the newest 100) must
    be derivable with the correct name, or QE cannot report on them."""
    assert client.get("/api/v1/users",
                      headers=auth(tokens, "qe01")).status_code == 403
    # an inspector with only an old inspection (not in newest 100 rows)
    created = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": "e2e.oldinspector", "full_name": "Old Inspector E2E",
        "password": "ChangeMe@123", "roles": ["INSPECTOR"]})
    assert created.status_code in (201, 422), created.text
    old_user = sql_one("SELECT id, full_name FROM users "
                      "WHERE username='e2e.oldinspector'")
    if not sql("SELECT id FROM inspections WHERE inspector_id=:u",
               u=old_user["id"]):
        clone_inspection(datetime.now(timezone.utc) - timedelta(days=200),
                         number="FPA-E2E-OLDINSP",
                         inspector_id=old_user["id"])
    truth = {norm_id(r["inspector_id"]): r["full_name"] for r in sql(
        "SELECT DISTINCT i.inspector_id, u.full_name FROM inspections i "
        "JOIN users u ON u.id=i.inspector_id")}
    assert norm_id(old_user["id"]) in truth
    # the derivation source the UI uses for QE
    r = client.get("/api/v1/reports/inspector-options",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    derived = {norm_id(o["id"]): o["full_name"] for o in r.json()}
    assert derived == truth
    # counts in the options reconcile with SQL too
    for option in r.json():
        assert option["inspection_count"] == sql_count(
            "SELECT COUNT(*) n FROM inspections WHERE inspector_id=:u",
            u=norm_id(option["id"]))
    # inspector role (no reports:generate) cannot use it; QE R6 for the
    # old inspector then returns exactly their rows
    assert client.get("/api/v1/reports/inspector-options",
                      headers=auth(tokens, "inspector01")).status_code == 403
    meta, content = export(client, tokens, "R6", who="qe01", parameters={
        "inspector_id": str(uuid.UUID(old_user["id"]))})
    assert_excel_matches_sql(content, meta, "i.inspector_id=:u",
                             u=norm_id(old_user["id"]))


# ================================================================= register
def _register_ids(client, tokens, who="qm01", **params):
    rows = collect_pages(client, tokens, "/api/v1/inspections", who=who, **params)
    ids = [norm_id(r["id"]) for r in rows]
    assert len(ids) == len(set(ids)), "duplicate rows across pages"
    return rows, set(ids)


def _sql_ids(where="1=1", **params):
    return {norm_id(r["id"]) for r in sql(
        f"SELECT id FROM inspections WHERE {where}", **params)}


def test_register_status_area_machine_filters_vs_sql(client, tokens, demo):
    _, ids = _register_ids(client, tokens, status="REJECTED")
    assert ids == _sql_ids("status='REJECTED'")
    _, ids = _register_ids(client, tokens, status="APPROVED,REJECTED")
    assert ids == _sql_ids("status IN ('APPROVED','REJECTED')")
    area = sql_one("SELECT id FROM production_areas WHERE code='FIREWALL'")
    _, ids = _register_ids(client, tokens,
                           area_id=str(uuid.UUID(area["id"])))
    assert ids == _sql_ids("area_id=:v", v=area["id"])
    machine = sql_one("SELECT m.id FROM inspections i JOIN machines m "
                      "ON m.id=i.machine_id GROUP BY m.id "
                      "ORDER BY COUNT(*) DESC LIMIT 1")
    _, ids = _register_ids(client, tokens,
                           machine_id=str(uuid.UUID(machine["id"])))
    assert ids == _sql_ids("machine_id=:v", v=machine["id"])
    # combined status + area
    _, ids = _register_ids(client, tokens, status="APPROVED",
                           area_id=str(uuid.UUID(area["id"])))
    assert ids == _sql_ids("status='APPROVED' AND area_id=:v", v=area["id"])
    # unknown status is a loud 422
    r = client.get("/api/v1/inspections", headers=auth(tokens, "qm01"),
                   params={"status": "NOPE"})
    assert r.status_code == 422


def test_register_search_vs_sql(client, tokens, demo):
    def search_truth(needle):
        like = "%" + needle.lower().replace("\\", "\\\\") \
            .replace("%", r"\%").replace("_", r"\_") + "%"
        return {norm_id(r["id"]) for r in sql(
            "SELECT i.id FROM inspections i "
            "JOIN machines m ON m.id=i.machine_id "
            "JOIN production_areas a ON a.id=i.area_id "
            "JOIN part_revisions pr ON pr.id=i.part_revision_id "
            "JOIN parts p ON p.id=pr.part_id "
            "JOIN users u ON u.id=i.inspector_id WHERE "
            "LOWER(i.inspection_number) LIKE :q ESCAPE '\\' OR "
            "LOWER(i.batch_lot) LIKE :q ESCAPE '\\' OR "
            "LOWER(m.code) LIKE :q ESCAPE '\\' OR "
            "LOWER(m.name) LIKE :q ESCAPE '\\' OR "
            "LOWER(a.name) LIKE :q ESCAPE '\\' OR "
            "LOWER(p.part_number) LIKE :q ESCAPE '\\' OR "
            "LOWER(p.name) LIKE :q ESCAPE '\\' OR "
            "LOWER(u.full_name) LIKE :q ESCAPE '\\' OR "
            "LOWER(u.username) LIKE :q ESCAPE '\\'", q=like)}

    sample = sql_one(
        "SELECT i.inspection_number, i.batch_lot, m.code machine, "
        "p.part_number, u.full_name inspector FROM inspections i "
        "JOIN machines m ON m.id=i.machine_id "
        "JOIN part_revisions pr ON pr.id=i.part_revision_id "
        "JOIN parts p ON p.id=pr.part_id "
        "JOIN users u ON u.id=i.inspector_id "
        "WHERE i.inspection_number IS NOT NULL LIMIT 1")
    for needle in (sample["machine"], sample["part_number"],
                   sample["inspector"], sample["inspection_number"],
                   sample["batch_lot"], "%", "_", "zzz-no-match-zzz"):
        _, ids = _register_ids(client, tokens, search=needle)
        assert ids == search_truth(needle), needle


def test_register_submitted_ist_day_filter_vs_sql(client, tokens, demo):
    """Web register sends IST full-day bounds with +05:30 offset; the API
    must select exactly that IST calendar day of submitted_at."""
    day = datetime.now(IST).date() - timedelta(days=1)
    start_utc, end_utc = ist_day_bounds_utc(day)
    probe_number = "FPA-E2E-REGDAY"
    if not sql("SELECT id FROM inspections WHERE inspection_number=:n",
               n=probe_number):
        # submitted 00:30 IST on `day`, created the day before
        clone_inspection(start_utc - timedelta(hours=2), number=probe_number,
                         submitted_at=start_utc + timedelta(minutes=30))
    rows, ids = _register_ids(
        client, tokens,
        date_from=f"{day.isoformat()}T00:00:00+05:30",
        date_to=f"{day.isoformat()}T23:59:59+05:30")
    assert ids == _sql_ids(
        "submitted_at >= :s AND submitted_at < :e",
        s=db_ts(start_utc), e=db_ts(end_utc))
    assert probe_number in {r["inspection_number"] for r in rows}
    # drafts (submitted_at NULL) never match a submitted range
    assert all(r["submitted_at"] for r in rows)


def test_register_inspector_scope_vs_sql(client, tokens, demo):
    # inspector01 sees only own rows (demo rows belong to demo inspectors)
    rows, ids = _register_ids(client, tokens, who="inspector01")
    own = sql_one("SELECT id FROM users WHERE username='inspector01'")["id"]
    assert ids == _sql_ids("inspector_id=:u", u=own)
    assert all(norm_id(r["inspector_id"]) == norm_id(own) for r in rows)


# ==================================================================== audit
def _audit_rows(client, tokens, who="qm01", **params):
    return collect_pages(client, tokens, "/api/v1/audit-logs", who=who, **params)


def _assert_audit_entry(client, tokens, action, actor_username, actor_role,
                        entity_id=None):
    rows = _audit_rows(client, tokens, action=action)
    truth = sql("SELECT a.id, a.actor_role, u.full_name, u.username "
                "FROM audit_logs a LEFT JOIN users u ON u.id=a.actor_id "
                "WHERE a.action=:action", action=action)
    assert {norm_id(r["id"]) for r in rows} == {norm_id(t["id"]) for t in truth}
    mine = [r for r in rows if r["actor_username"] == actor_username
            and (entity_id is None
                 or norm_id(r["entity_id"] or "") == norm_id(entity_id))]
    assert mine, (action, actor_username, entity_id)
    entry = mine[0]
    user = sql_one("SELECT full_name FROM users WHERE username=:u",
                   u=actor_username)
    assert entry["actor_name"] == user["full_name"]
    assert entry["actor_role"] == actor_role
    assert entry["created_at"].endswith("Z")
    return entry


def test_audit_completeness_create_submit_review_import_qr_settings(
        client, tokens, demo):
    # --- create + submit (inspector01) -> review approve (qe01)
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-01")
    parts = client.get("/api/v1/parts?page_size=5",
                       headers=auth(tokens, "inspector01")).json()["data"]
    part_revision_id = parts[0]["revisions"][0]["id"]
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part_revision_id,
                          "batch_lot": "E2E-AUDIT-LOT"})
    assert r.status_code == 201, r.text
    insp = r.json()
    _assert_audit_entry(client, tokens, "INSPECTION_CREATED", "inspector01",
                        "INSPECTOR", insp["id"])
    version = insp["version"]
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "inspector01")).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    suffix = uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": f"E2E-INT-{suffix}"},
                       {"barcode_type": "EXTERNAL", "value": f"E2E-EXT-{suffix}"},
                       {"barcode_type": "BIN_CARD", "value": f"E2E-BIN-{suffix}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = fill_unset_checkpoints(client, auth(tokens, "inspector01"),
                                     insp["id"], r.json()["version"])
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers=auth(tokens, "inspector01"),
                    json={"expected_version": version})
    assert r.status_code == 200, r.text
    _assert_audit_entry(client, tokens, "INSPECTION_SUBMITTED", "inspector01",
                        "INSPECTOR", insp["id"])
    if r.json()["status"] in ("UNDER_REVIEW", "REJECTED"):
        review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                             headers=auth(tokens, "qe01"),
                             json={"action": "APPROVE",
                                   "comment": "E2E audit review"})
        assert review.status_code == 200, review.text
        _assert_audit_entry(client, tokens, "REVIEW_APPROVE", "qe01",
                            "QUALITY_ENGINEER", insp["id"])

    # --- bulk import preview + commit (admin, parts entity)
    wb = Workbook()
    ws = wb.active
    ws.append(["part_number", "part_description", "revision",
               "product_category", "customer_reference", "active_status"])
    part_number = f"E2E-PN-{uuid.uuid4().hex[:8].upper()}"
    ws.append([part_number, "E2E audit import part", "A", "", "", "ACTIVE"])
    buf = io.BytesIO()
    wb.save(buf)
    preview = client.post(
        "/api/v1/imports/parts/preview", headers=auth(tokens, "admin"),
        files={"file": ("parts.xlsx", io.BytesIO(buf.getvalue()),
                        "application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet")},
        data={"mode": "create_only"})
    assert preview.status_code == 200, preview.text
    job_id = preview.json()["job_id"]
    _assert_audit_entry(client, tokens, "IMPORT_PREVIEWED", "admin",
                        "ADMINISTRATOR", job_id)
    commit = client.post("/api/v1/imports/parts/commit",
                         headers=auth(tokens, "admin"),
                         json={"job_id": job_id})
    assert commit.status_code == 200, commit.text
    _assert_audit_entry(client, tokens, "IMPORT_COMMITTED", "admin",
                        "ADMINISTRATOR", job_id)
    assert sql_count("SELECT COUNT(*) n FROM parts WHERE part_number=:p",
                     p=part_number) == 1

    # --- QR labels (admin)
    qr = client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, "admin"),
                     json={"machine_ids": [machine["id"]]})
    assert qr.status_code == 200, qr.text
    _assert_audit_entry(client, tokens, "QR_LABELS_GENERATED", "admin",
                        "ADMINISTRATOR")

    # --- settings change (admin only) + restore
    before = sql_one("SELECT value FROM application_settings "
                     "WHERE key='company.name'")["value"]
    r = client.patch("/api/v1/settings/company.name",
                     headers=auth(tokens, "admin"),
                     json={"value": "E2E Audit Co"})
    assert r.status_code == 200, r.text
    entry = _assert_audit_entry(client, tokens, "SETTING_UPDATED", "admin",
                                "ADMINISTRATOR")
    assert entry["after"] == {"company.name": "E2E Audit Co"}
    r = client.patch("/api/v1/settings/company.name",
                     headers=auth(tokens, "admin"),
                     json={"value": before.strip('"') if isinstance(before, str)
                           else before})
    assert r.status_code == 200, r.text
    # QM can read settings/audit but cannot change settings; QE neither
    assert client.patch("/api/v1/settings/company.name",
                        headers=auth(tokens, "qm01"),
                        json={"value": "Nope"}).status_code == 403
    assert client.get("/api/v1/audit-logs",
                      headers=auth(tokens, "qe01")).status_code == 403
    assert client.get("/api/v1/audit-logs",
                      headers=auth(tokens, "inspector01")).status_code == 403
    assert client.get("/api/v1/audit-logs").status_code == 401


def test_audit_filters_vs_sql(client, tokens, demo):
    # entity_type filter + cursor collection == SQL set
    rows = _audit_rows(client, tokens, entity_type="inspection")
    assert {norm_id(r["id"]) for r in rows} == {
        norm_id(r["id"]) for r in sql(
            "SELECT id FROM audit_logs WHERE entity_type='inspection'")}
    assert all(r["entity_type"] == "inspection" for r in rows)
    # actor filter
    admin = sql_one("SELECT id FROM users WHERE username='admin'")
    rows = _audit_rows(client, tokens, actor_id=str(uuid.UUID(admin["id"])))
    assert {norm_id(r["id"]) for r in rows} == {
        norm_id(r["id"]) for r in sql(
            "SELECT id FROM audit_logs WHERE actor_id=:u", u=admin["id"])}
    assert rows and all(r["actor_username"] == "admin" for r in rows)
    # search by actor name
    name = sql_one("SELECT full_name FROM users WHERE username='admin'")
    rows = _audit_rows(client, tokens, search=name["full_name"])
    assert rows and all(
        name["full_name"].lower() in (r["actor_name"] or "").lower()
        or name["full_name"].lower() in r["action"].lower()
        for r in rows)
    # IST-day date filter (web audit page sends +05:30 full-day bounds)
    today_ist = datetime.now(IST).date()
    start_utc, end_utc = ist_day_bounds_utc(today_ist)
    rows = _audit_rows(
        client, tokens,
        date_from=f"{today_ist.isoformat()}T00:00:00+05:30",
        date_to=f"{today_ist.isoformat()}T23:59:59+05:30")
    assert {norm_id(r["id"]) for r in rows} == {
        norm_id(r["id"]) for r in sql(
            "SELECT id FROM audit_logs WHERE created_at >= :s "
            "AND created_at < :e", s=db_ts(start_utc), e=db_ts(end_utc))}
    # every named actor carries name+role matching SQL
    for r in _audit_rows(client, tokens, limit=100)[:100]:
        if r["actor_id"]:
            assert r["actor_name"] and r["actor_username"] and r["actor_role"]


# ============================================================ shift handover
def test_shift_handover_figures_and_pdf_vs_sql(client, tokens, demo):
    shifts = client.get("/api/v1/intelligence/shifts",
                        headers=auth(tokens, "qe01")).json()
    shift = next(s for s in shifts if s["area_code"] == "MOULDING"
                 and "Shift A" in s["name"])
    # a recent completed Shift A (06:00-14:00 IST) with demo submissions
    shift_date = datetime.now(IST).date() - timedelta(days=1)
    r = client.post("/api/v1/intelligence/handovers/generate",
                    headers=auth(tokens, "qe01"),
                    json={"shift_id": shift["id"],
                          "shift_date": shift_date.isoformat()})
    assert r.status_code == 200, r.text
    handover = r.json()
    summary = handover["summary"]
    start = datetime.fromisoformat(
        handover["period_start"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(handover["period_end"].replace("Z", "+00:00"))
    # period is the IST shift instance in UTC
    assert start == datetime.combine(shift_date, time(6, 0),
                                     tzinfo=IST).astimezone(timezone.utc)
    assert end == datetime.combine(shift_date, time(14, 0),
                                   tzinfo=IST).astimezone(timezone.utc)
    where = ("area_id=:area AND submitted_at IS NOT NULL "
             "AND submitted_at >= :s AND submitted_at < :e "
             "AND status != 'DRAFT' AND id NOT IN ("
             "SELECT inspection_id FROM inspection_revisions "
             "WHERE superseding_inspection_id IS NOT NULL "
             "AND status='COMPLETED')")
    params = {"area": norm_id(handover["area_id"]), "s": db_ts(start),
              "e": db_ts(end)}
    by_status = {r["status"]: r["n"] for r in sql(
        f"SELECT i.status, COUNT(*) n FROM inspections i WHERE {where} "
        "GROUP BY status", **params)}
    assert summary["by_status"] == by_status
    assert summary["total_inspections"] == sum(by_status.values())
    assert summary["approved"] == by_status.get("APPROVED", 0) \
        + by_status.get("CLOSED", 0)
    assert summary["rejected"] == by_status.get("REJECTED", 0)
    assert summary["pending"] == by_status.get("PENDING", 0) \
        + by_status.get("SUBMITTED", 0)
    assert summary["under_review"] == by_status.get("UNDER_REVIEW", 0)
    # NG checkpoint summary: distinct inspections per checkpoint, NG
    # verdict or legacy UNSET+NG result (handover NG_CONDITION)
    ng_truth = {r["code"]: r["n"] for r in sql(
        "SELECT cp.code, COUNT(DISTINCT i.id) n FROM inspections i "
        "JOIN inspection_checkpoints c ON c.inspection_id=i.id "
        "JOIN checkpoints cp ON cp.id=c.checkpoint_id WHERE "
        + where.replace("area_id", "i.area_id")
               .replace("submitted_at", "i.submitted_at")
               .replace("status", "i.status")
               .replace("id NOT IN", "i.id NOT IN")
        + " AND (c.verdict='NG' OR (c.verdict='UNSET' "
          "AND UPPER(c.result_value)='NG')) GROUP BY cp.code", **params)}
    assert {r["checkpoint_code"]: r["ng_count"]
            for r in summary["ng_checkpoint_summary"]} == ng_truth
    # pending reviews = current open queue for the area (not period-bound)
    assert summary["pending_quality_reviews"] == sql_count(
        "SELECT COUNT(*) n FROM inspections WHERE area_id=:area "
        "AND status IN ('SUBMITTED','UNDER_REVIEW','REJECTED')",
        area=params["area"])
    # PDF carries the same figures
    pdf = client.get(f"/api/v1/intelligence/handovers/{handover['id']}/pdf",
                     headers=auth(tokens, "qe01"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    text = pdf_text(pdf.content)
    for label, key in (("Total Inspections", "total_inspections"),
                       ("Approved", "approved"), ("Rejected", "rejected"),
                       ("Pending", "pending"),
                       ("Under Review", "under_review"),
                       ("Pending Quality Reviews", "pending_quality_reviews")):
        assert f"{label}: {summary[key]}" in text, (label, summary[key])
    for row in summary["ng_checkpoint_summary"]:
        assert f"{row['checkpoint_code']}: NG x{row['ng_count']}" in text
    # generation + PDF export are audit-logged with actor name/role
    _assert_audit_entry(client, tokens, "SHIFT_HANDOVER_GENERATED", "qe01",
                        "QUALITY_ENGINEER", handover["id"])
    _assert_audit_entry(client, tokens, "SHIFT_HANDOVER_PDF_EXPORTED", "qe01",
                        "QUALITY_ENGINEER", handover["id"])
    # inspector may read handovers but not generate them
    assert client.post("/api/v1/intelligence/handovers/generate",
                       headers=auth(tokens, "inspector01"),
                       json={"shift_id": shift["id"]}).status_code == 403


# ====================================================================== IST
def test_backend_timestamps_utc_z_and_ist_conversion(client, tokens, demo):
    rows, _ = _register_ids(client, tokens, status="APPROVED")
    sample = next(r for r in rows if r["submitted_at"])
    for field in ("created_at", "submitted_at"):
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
                            r"(\.\d+)?Z", sample[field]), sample[field]
    # API instant == SQL stored UTC instant; IST display = +05:30,
    # DD/MM/YYYY (the conversion web/src/dates.ts performs)
    truth = sql_one("SELECT submitted_at FROM inspections WHERE id=:id",
                    id=norm_id(sample["id"]))
    stored = datetime.fromisoformat(str(truth["submitted_at"])) \
        .replace(tzinfo=timezone.utc)
    api = datetime.fromisoformat(sample["submitted_at"].replace("Z", "+00:00"))
    assert api == stored
    ist_display = api.astimezone(IST).strftime("%d/%m/%Y, %H:%M")
    assert ist_display == (stored + timedelta(hours=5, minutes=30)) \
        .strftime("%d/%m/%Y, %H:%M")
    # date-only values (trend buckets) are calendar dates: formatting
    # them must never shift the day (asserted in web dates.test.ts; here
    # the bucket for the IST-day probe stays on its IST date)
    d = _dashboard(client, tokens)
    for t in d["trend"]:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", t["date"])
