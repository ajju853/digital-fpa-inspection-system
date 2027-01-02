"""Slice 8: Web all-routes + Factory TV E2E.

- Every route declared in web/src/App.tsx (>=24) is mapped to the API
  surface its page reads, and that surface is exercised as each role
  (Admin / Inspector / QE / QM / Store Receiver) plus unauthenticated.
  Expected statuses mirror web/src/permissions.ts guards + the backend
  role matrix (app/permissions.py). Where the API intentionally allows
  a read the web nav hides for Inspector-only accounts (machines /
  parts / grades / gauges / golden = operational mobile reads), the
  API expectation is 200 and the divergence is documented inline.
- Factory TV: /dashboard/shop-floor/public is the ONLY unauthenticated
  data route; its payload is scanned recursively for PII / identifiers
  against distinctive seeded values.
- Dashboard + reports numbers are reconciled against independent raw
  SQL over a mixed dataset (all statuses, PATROL/CHANGEOVER pollution,
  review-approved vs first-pass, closed-from-approved/rejected).

Never touches backend/fpa.db: conftest points DATABASE_URL at a
throwaway SQLite file.
"""
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from app import models
from app.database import SessionLocal
from tests.conftest import auth, login

ROLES = ("admin", "inspector01", "qe01", "qm01", "store01")
OK = {r: 200 for r in ROLES}
NO_STORE = {**OK, "store01": 403}
QE_QM_ADMIN = {"admin": 200, "inspector01": 403, "qe01": 200,
               "qm01": 200, "store01": 403}
QM_ADMIN = {"admin": 200, "inspector01": 403, "qe01": 403,
            "qm01": 200, "store01": 403}

# web route -> [(api path, expected status per role)]
# {part_id} / {insp_id} are substituted from seeded rows at runtime.
ROUTE_APIS = {
    "/login": [("/auth/me", OK)],
    "/tv": [("/dashboard/shop-floor/public", OK),
            # Authenticated feed needs dashboard:read (Store has none);
            # the no-login public wallboard above stays PII-free.
            ("/dashboard/shop-floor", NO_STORE)],
    # SOP Vault list: ai:use for every role (AI enabled in the
    # route-matrix test below; defaults OFF in production).
    "/sop-vault": [("/ai/sop-vault", OK)],
    "/dashboard": [("/dashboard/summary", NO_STORE),
                   ("/dashboard/ng-pareto", NO_STORE),
                   ("/dashboard/aging", NO_STORE)],
    "/reviews": [("/reviews/queue?limit=5", QE_QM_ADMIN),
                 ("/production-areas", OK)],
    "/inspections": [("/inspections?page_size=5", NO_STORE)],
    "/inspections/:id": [("/inspections/{insp_id}", NO_STORE)],
    "/containment": [("/containment", NO_STORE)],
    "/ncr": [("/ncr", NO_STORE),
             # assignees picker is only fetched when canManageNcr (QE/QM)
             ("/ncr/assignees", {"admin": 403, "inspector01": 403,
                                 "qe01": 200, "qm01": 200, "store01": 403})],
    "/patrol": [("/patrol/board", NO_STORE), ("/patrol/config", NO_STORE)],
    "/changeover": [("/changeovers", NO_STORE)],
    "/suppliers": [("/sqm/suppliers", OK), ("/sqm/grn", OK),
                   ("/sqm/dashboard-summary", OK)],
    "/iqc": [("/sqm/iqc", OK), ("/sqm/grn", OK)],
    "/suppliers/reports": [("/sqm/suppliers/reports", QE_QM_ADMIN),
                           ("/sqm/scars", QE_QM_ADMIN),
                           ("/sqm/scorecard-config", QE_QM_ADMIN)],
    # Inspector API reads below are operational (mobile) reads; the web
    # nav/guard hides these master pages from Inspector-only accounts.
    "/machines": [("/machines?page_size=5", NO_STORE),
                  ("/production-areas", OK)],
    "/parts": [("/parts?page_size=5", OK)],  # store: GRN part select
    "/golden-samples": [("/parts/{part_id}/golden-samples", NO_STORE)],
    "/templates": [("/inspection-templates",
                    {"admin": 200, "inspector01": 403, "qe01": 200,
                     "qm01": 200, "store01": 403})],
    "/grades": [("/surface-grades", NO_STORE)],
    "/reports": [("/reports/catalog", QE_QM_ADMIN),
                 ("/reports/exports", QE_QM_ADMIN),
                 ("/reports/inspector-options", QE_QM_ADMIN)],
    "/intelligence": [("/intelligence/alerts", QE_QM_ADMIN),
                      ("/intelligence/machine-health", QE_QM_ADMIN),
                      ("/intelligence/handovers", QE_QM_ADMIN),
                      ("/intelligence/shifts", QE_QM_ADMIN)],
    "/users": [("/users", QM_ADMIN), ("/roles", QM_ADMIN)],
    "/audit": [("/audit-logs", QE_QM_ADMIN),
               ("/audit-logs/verify-chain", QE_QM_ADMIN)],
    "/settings": [("/settings", QM_ADMIN)],
    "/bulk-import": [("/imports/history", QM_ADMIN)],
    "/qr-labels": [("/qr-labels/machines", QM_ADMIN),
                   ("/qr-labels/history", QM_ADMIN)],
    "/gauges": [("/gauges", NO_STORE)],
    "/notifications": [("/notifications", OK),
                       ("/notifications/unread-count", OK)],
    # 5-module expansion (feat/five-modules-expansion)
    "/dispatch-gate": [("/dispatch/sessions", OK)],
    "/skill-matrix": [("/skills/matrix",
                       {"admin": 200, "inspector01": 200, "qe01": 200,
                        "qm01": 200, "store01": 403})],
    "/copq": [("/copq/summary", QE_QM_ADMIN)],
    "/complaints": [("/complaints",
                     {"admin": 200, "inspector01": 200, "qe01": 200,
                      "qm01": 200, "store01": 403})],
    "/molds": [("/molds",
                {"admin": 200, "inspector01": 200, "qe01": 200,
                 "qm01": 200, "store01": 403})],
}


@pytest.fixture(scope="module")
def all_tokens(client, tokens):
    return {**tokens, "store01": login(client, "store01")}


def _seed_mixed_dataset():
    """Distinctive, mixed data. Returns dict of ids/values for scans.

    FPA rows: APPROVED first-pass, APPROVED via review, REJECTED,
    UNDER_REVIEW, PENDING(submitted), DRAFT, CLOSED-from-APPROVED,
    CLOSED-from-REJECTED. Pollution: PATROL APPROVED + CHANGEOVER
    REJECTED with NG checkpoints (must never enter FPA KPIs/reports
    except R1/R5/R6 by design).
    """
    db = SessionLocal()
    try:
        inspector = db.query(models.User).filter_by(
            username="inspector01").one()
        inspector.full_name = "ZzPii InspectorName"
        inspector.email = "zzpii-inspector@example.invalid"
        inspector.employee_id = "ZZPII-EMP-001"
        qe = db.query(models.User).filter_by(username="qe01").one()
        part_rev = db.query(models.PartRevision).first()
        tmpl = db.query(models.InspectionTemplateVersion).first()
        machines = (db.query(models.Machine)
                    .filter(models.Machine.deleted_at.is_(None))
                    .order_by(models.Machine.code).limit(4).all())
        checkpoints = (db.query(models.Checkpoint)
                       .order_by(models.Checkpoint.code).limit(3).all())
        now = datetime.now(timezone.utc).replace(microsecond=0)
        specs = [
            # number, status, kind, submitted?, machine idx, verdicts
            ("ZZS8-001", "APPROVED", "FPA", True, 0, ["PASS", "PASS"]),
            ("ZZS8-002", "APPROVED", "FPA", True, 0, ["PASS", "NG"]),
            ("ZZS8-003", "REJECTED", "FPA", True, 1, ["NG", "NG", "PASS"]),
            ("ZZS8-004", "UNDER_REVIEW", "FPA", True, 1, ["NG", "NA"]),
            ("ZZS8-005", "PENDING", "FPA", True, 2, ["PASS"]),
            ("ZZS8-006", "DRAFT", "FPA", False, 2, ["UNSET"]),
            ("ZZS8-007", "CLOSED", "FPA", True, 3, ["PASS"]),
            ("ZZS8-008", "CLOSED", "FPA", True, 3, ["NG"]),
            ("ZZS8-009", "APPROVED", "PATROL", True, 0, ["NG", "NG"]),
            ("ZZS8-010", "REJECTED", "CHANGEOVER", True, 1, ["NG"]),
        ]
        ids = {}
        for i, (number, status, kind, submitted, mi, verdicts) in \
                enumerate(specs):
            insp = models.Inspection(
                inspection_number=number, machine_id=machines[mi].id,
                area_id=machines[mi].area_id,
                part_revision_id=part_rev.id,
                template_version_id=tmpl.id, inspector_id=inspector.id,
                status=status, inspection_kind=kind,
                batch_lot="ZZPII-BATCH-LOT-9",
                submitted_at=(now - timedelta(days=i, hours=2))
                if submitted else None)
            insp.created_at = now - timedelta(days=i, hours=3)
            insp.updated_at = now - timedelta(days=i, hours=1)
            db.add(insp)
            db.flush()
            ids[number] = insp.id
            for cp, verdict in zip(checkpoints, verdicts):
                db.add(models.InspectionCheckpoint(
                    inspection_id=insp.id, checkpoint_id=cp.id,
                    verdict=verdict,
                    result_value={"PASS": "OK", "NG": "NG"}.get(verdict),
                    remark="ZZPII remark text" if verdict == "NG" else None,
                    snapshot={}))
            db.add(models.InspectionBarcode(
                inspection_id=insp.id, barcode_type="INTERNAL",
                value=f"ZZPII-BARCODE-{i}",
                normalized_value=f"ZZPIIBARCODE{i}"))
        # 002 approved via review (not first-pass); 007 closed from
        # APPROVED with no APPROVE review (first-pass); 008 closed
        # from REJECTED (not first-pass).
        db.add(models.QualityReview(
            inspection_id=ids["ZZS8-002"], reviewer_id=qe.id,
            action="APPROVE", from_status="UNDER_REVIEW",
            to_status="APPROVED", comment="ZZPII review comment"))
        db.add(models.QualityReview(
            inspection_id=ids["ZZS8-007"], reviewer_id=qe.id,
            action="CLOSE", from_status="APPROVED", to_status="CLOSED"))
        db.add(models.QualityReview(
            inspection_id=ids["ZZS8-008"], reviewer_id=qe.id,
            action="CLOSE", from_status="REJECTED", to_status="CLOSED"))
        db.commit()
        return {"insp_id": str(ids["ZZS8-001"]),
                "part_id": str(part_rev.part_id),
                "machine_ids": [str(m.id) for m in machines],
                "area_ids": [str(m.area_id) for m in machines],
                "inspector_id": str(inspector.id)}
    finally:
        db.close()


@pytest.fixture(scope="module")
def seeded(all_tokens):
    return _seed_mixed_dataset()


def _sql_one(query, **params):
    db = SessionLocal()
    try:
        return db.execute(text(query), params).fetchall()
    finally:
        db.close()


# ---------------- route inventory x roles ----------------

def test_every_web_route_is_mapped_and_at_least_24():
    app_tsx = (Path(__file__).resolve().parents[2]
               / "web" / "src" / "App.tsx").read_text()
    declared = set(re.findall(r'<Route path="([^"]+)"', app_tsx))
    declared.discard("*")
    declared.discard("/")
    assert len(declared) >= 24, declared
    assert declared == set(ROUTE_APIS), (
        f"unmapped routes: {declared - set(ROUTE_APIS)}; "
        f"stale mapping: {set(ROUTE_APIS) - declared}")


def test_web_route_apis_per_role_and_unauth(client, all_tokens, seeded):
    # /sop-vault reads /ai/sop-vault, which 503s while AI defaults
    # OFF; enable mock AI for this matrix so role access is measured.
    from app.config import get_settings
    settings = get_settings()
    saved = (settings.ai_enabled, settings.ai_mock)
    settings.ai_enabled = True
    settings.ai_mock = True
    try:
        _web_route_apis_per_role_and_unauth(client, all_tokens, seeded)
    finally:
        settings.ai_enabled, settings.ai_mock = saved


def _web_route_apis_per_role_and_unauth(client, all_tokens, seeded):
    failures = []
    for route, apis in ROUTE_APIS.items():
        for api, expected in apis:
            path = "/api/v1" + api.format(**seeded)
            for role in ROLES:
                r = client.get(path, headers=auth(all_tokens, role))
                if r.status_code != expected[role]:
                    failures.append(
                        f"{route} {api} as {role}: {r.status_code} "
                        f"!= {expected[role]} ({r.text[:160]})")
            r = client.get(path)
            want_unauth = 200 if api == "/dashboard/shop-floor/public" \
                else 401
            if r.status_code != want_unauth:
                failures.append(
                    f"{route} {api} unauth: {r.status_code} != {want_unauth}")
            r = client.get(path, headers={
                "Authorization": "Bearer not-a-real-token"})
            if api != "/dashboard/shop-floor/public" \
                    and r.status_code != 401:
                failures.append(
                    f"{route} {api} garbage-token: {r.status_code} != 401")
    assert not failures, "\n".join(failures)


def test_inspector_cannot_read_other_inspectors_inspection(
        client, all_tokens, seeded):
    # Seeded inspections belong to inspector01; a QE-created record
    # must not be readable by inspector01 via the detail route API.
    db = SessionLocal()
    try:
        qe = db.query(models.User).filter_by(username="qe01").one()
        other = db.query(models.Inspection).filter_by(
            inspection_number="ZZS8-003").one()
        other.inspector_id = qe.id
        db.commit()
        other_id = str(other.id)
    finally:
        db.close()
    r = client.get(f"/api/v1/inspections/{other_id}",
                   headers=auth(all_tokens, "inspector01"))
    assert r.status_code in (403, 404), r.text
    # ...while QE/QM/Admin read it fine.
    for role in ("qe01", "qm01", "admin"):
        r = client.get(f"/api/v1/inspections/{other_id}",
                       headers=auth(all_tokens, role))
        assert r.status_code == 200, (role, r.text)


# ---------------- Factory TV ----------------

_FORBIDDEN_KEYS = {
    "username", "full_name", "email", "employee_id", "inspector",
    "inspector_id", "reviewer", "reviewer_id", "remark", "remarks",
    "comment", "barcode", "barcodes", "batch_lot", "part_number",
    "inspection_number", "gauge_name", "password", "token",
    "phone", "created_by", "assignee", "operator",
}
_FORBIDDEN_VALUES = [
    "ZzPii", "zzpii", "ZZPII", "inspector01", "qe01", "qm01",
    "store01", "ZZS8-", "example.invalid",
]


def _walk(obj, keys, values):
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(k)
            _walk(v, keys, values)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, keys, values)
    elif isinstance(obj, str):
        values.append(obj)


def test_factory_tv_public_unauth_pii_free_and_reconciles(
        client, seeded):
    r = client.get("/api/v1/dashboard/shop-floor/public")
    assert r.status_code == 200, r.text
    assert "public" in r.headers.get("cache-control", "")
    payload = r.json()
    keys, values = set(), []
    _walk(payload, keys, values)
    assert not (keys & _FORBIDDEN_KEYS), keys & _FORBIDDEN_KEYS
    blob = json.dumps(payload)
    for needle in _FORBIDDEN_VALUES:
        assert needle not in blob, f"TV payload leaks {needle!r}"
    assert payload["expired_gauge_alerts"]["source_tables"] == []
    assert payload["pending_change_triggered_fpa"]["source_tables"] == []

    # Numbers reconcile with SQL.
    [(machine_total,)] = _sql_one(
        "SELECT COUNT(*) FROM machines WHERE deleted_at IS NULL")
    assert payload["machine_total"] == machine_total == 41
    assert sum(payload["machine_status_counts"].values()) == 41
    assert sum(a["machine_total"] for a in payload["areas"]) == 41
    for area in payload["areas"]:
        assert sum(area["machine_status_counts"].values()) \
            == area["machine_total"]
        assert len(area["machines"]) == area["machine_total"]
    rows = _sql_one(
        "SELECT status, COUNT(*) FROM inspections "
        "WHERE inspection_kind='FPA' GROUP BY status")
    for status, count in rows:
        assert payload["inspection_status_counts"][status] == count
    assert payload["inspection_total"] == sum(c for _, c in rows) == 8
    # First-pass: 001 + 007 of 7 submitted FPA (002 review-approved,
    # 008 closed-from-rejected, draft unsubmitted, patrol excluded).
    assert payload["first_pass"] == {
        "first_pass_approved": 2, "submitted_count": 7,
        "first_pass_rate": round(2 / 7, 4)}
    # Recent NG: FPA non-draft NG checkpoints only (002,003x2,004,008).
    assert len(payload["recent_ng_checkpoints"]) == 5
    # Bad limit is a 422, not a 500 / silent clamp.
    assert client.get(
        "/api/v1/dashboard/shop-floor/public?recent_ng_limit=0"
    ).status_code == 422
    assert client.get(
        "/api/v1/dashboard/shop-floor/public?recent_ng_limit=999"
    ).status_code == 422


def test_factory_tv_authenticated_feed_also_pii_free(
        client, all_tokens, seeded):
    # dashboard:read gate: Store Receiver (no dashboard:read) is 403
    # on the authenticated feed; QM reads it and it stays PII-free.
    r = client.get("/api/v1/dashboard/shop-floor",
                   headers=auth(all_tokens, "store01"))
    assert r.status_code == 403, r.text
    r = client.get("/api/v1/dashboard/shop-floor",
                   headers=auth(all_tokens, "qm01"))
    assert r.status_code == 200, r.text
    blob = json.dumps(r.json())
    for needle in ("ZzPii", "zzpii", "ZZPII", "inspector01",
                   "example.invalid"):
        assert needle not in blob, f"auth TV feed leaks {needle!r}"


# ---------------- dashboard vs SQL ----------------

def test_dashboard_numbers_vs_sql(client, all_tokens, seeded):
    r = client.get("/api/v1/dashboard/summary",
                   headers=auth(all_tokens, "qm01"))
    assert r.status_code == 200, r.text
    d = r.json()
    rows = _sql_one(
        "SELECT status, COUNT(*) FROM inspections "
        "WHERE inspection_kind='FPA' GROUP BY status")
    expected_status = {s: 0 for s in models.INSPECTION_STATUSES}
    expected_status.update({s: c for s, c in rows})
    assert d["by_status"] == expected_status
    assert d["total"] == sum(expected_status.values()) == 8
    assert d["approval_rate"] == round(2 / 3, 4)  # 2 APP / (2+1 REJ)
    assert d["submitted_count"] == 7
    assert d["first_pass_approved"] == 2
    assert d["first_pass_rate"] == round(2 / 7, 4)
    [(ok, ng)] = _sql_one(
        "SELECT SUM(CASE WHEN ic.verdict='PASS' THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN ic.verdict='NG' THEN 1 ELSE 0 END)"
        " FROM inspection_checkpoints ic"
        " JOIN inspections i ON i.id = ic.inspection_id"
        " WHERE i.inspection_kind='FPA'")
    assert d["ok_vs_ng"] == {"OK": ok, "NG": ng} == {"OK": 6, "NG": 5}
    assert sum(a["total"] for a in d["by_area"]) == d["total"]
    assert sum(m["total"] for m in d["by_machine"]) == d["total"]
    assert sum(i["total"] for i in d["by_inspector"]) == d["total"]
    # Trend (default 30d window) covers every seeded FPA row.
    assert sum(t["total"] for t in d["trend"]) == d["total"]
    assert len(d["recent"]) == 8
    assert all(not n.startswith("ZZS8-00")
               or n <= "ZZS8-008" for n in
               [x["inspection_number"] for x in d["recent"]])

    # Pareto vs SQL (FPA NG only; patrol/changeover NG excluded).
    r = client.get("/api/v1/dashboard/ng-pareto",
                   headers=auth(all_tokens, "qe01"))
    assert r.status_code == 200, r.text
    pareto = {row["checkpoint_code"]: row["ng_count"] for row in r.json()}
    rows = _sql_one(
        "SELECT c.code, COUNT(*) FROM inspection_checkpoints ic"
        " JOIN inspections i ON i.id = ic.inspection_id"
        " JOIN checkpoints c ON c.id = ic.checkpoint_id"
        " WHERE ic.verdict='NG' AND i.inspection_kind='FPA'"
        " GROUP BY c.code")
    assert pareto == {code: c for code, c in rows}
    assert sum(pareto.values()) == 5
    if r.json():
        assert r.json()[-1]["cumulative_share"] == 1.0

    # Aging: REJECTED/UNDER_REVIEW/PENDING/SUBMITTED FPA only.
    r = client.get("/api/v1/dashboard/aging",
                   headers=auth(all_tokens, "admin"))
    assert r.status_code == 200, r.text
    aging_numbers = {row["inspection_number"] for row in r.json()}
    assert aging_numbers == {"ZZS8-003", "ZZS8-004", "ZZS8-005"}

    # Inverted / invalid ranges are 422, never silent zeros.
    for qs in ("date_from=2026-12-10&date_to=2026-12-01",
               "date_from=not-a-date"):
        r = client.get(f"/api/v1/dashboard/summary?{qs}",
                       headers=auth(all_tokens, "qm01"))
        assert r.status_code == 422, (qs, r.text)


# ---------------- reports vs SQL ----------------

def _export_rows(client, tokens, code, parameters=None):
    r = client.post("/api/v1/reports/exports",
                    headers=auth(tokens, "qe01"),
                    json={"report_code": code, "format": "EXCEL",
                          "parameters": parameters or {}})
    assert r.status_code == 201, r.text
    export = r.json()
    dl = client.get(f"/api/v1/reports/exports/{export['id']}/download",
                    headers=auth(tokens, "qe01"))
    assert dl.status_code == 200, dl.text
    wb = load_workbook(io.BytesIO(dl.content))
    ws = wb["Inspections"]
    numbers = [row[0].value for row in ws.iter_rows(min_row=5)
               if row[0].value]
    return export, numbers, wb


def test_reports_numbers_vs_sql(client, all_tokens, seeded):
    r = client.get("/api/v1/reports/catalog",
                   headers=auth(all_tokens, "qm01"))
    assert [c["code"] for c in r.json()] == [f"R{i}" for i in range(1, 11)]

    # R7 date-wise: all FPA, no patrol/changeover pollution.
    export, numbers, _ = _export_rows(client, all_tokens, "R7")
    [(fpa_total,)] = _sql_one(
        "SELECT COUNT(*) FROM inspections WHERE inspection_kind='FPA'")
    assert export["row_count"] == len(numbers) == fpa_total == 8
    assert not {"ZZS8-009", "ZZS8-010"} & set(numbers)

    # R8 rejection: FPA REJECTED only (changeover REJECTED excluded).
    export, numbers, _ = _export_rows(client, all_tokens, "R8")
    assert numbers == ["ZZS8-003"] and export["row_count"] == 1

    # R9 checkpoint NG summary sheet vs SQL.
    export, numbers, wb = _export_rows(client, all_tokens, "R9")
    ws = wb["NG by checkpoint"]
    sheet = {row[0].value: row[1].value
             for row in ws.iter_rows(min_row=2) if row[0].value}
    rows = _sql_one(
        "SELECT c.code, COUNT(*) FROM inspection_checkpoints ic"
        " JOIN inspections i ON i.id = ic.inspection_id"
        " JOIN checkpoints c ON c.id = ic.checkpoint_id"
        " WHERE ic.verdict='NG' AND i.inspection_kind='FPA'"
        " GROUP BY c.code")
    assert sheet == {code: c for code, c in rows}

    # R6 inspector-wise keeps every kind for that inspector (by design):
    # inspector01 owns 9 of 10 rows (003 reassigned to qe01 above...
    # order-independent: count from SQL).
    [(own,)] = _sql_one(
        "SELECT COUNT(*) FROM inspections WHERE inspector_id = :iid",
        iid=seeded["inspector_id"].replace("-", ""))
    # SQLite stores UUIDs hyphenated or not depending on type; fall
    # back to ORM count if the raw bind matched nothing.
    if own == 0:
        db = SessionLocal()
        try:
            own = db.query(models.Inspection).filter_by(
                inspector_id=seeded["inspector_id"]).count()
        finally:
            db.close()
    export, numbers, _ = _export_rows(
        client, all_tokens, "R6",
        {"inspector_id": seeded["inspector_id"]})
    assert export["row_count"] == len(numbers) == own

    # Inspector-options counts reconcile with SQL per inspector.
    r = client.get("/api/v1/reports/inspector-options",
                   headers=auth(all_tokens, "qe01"))
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        from sqlalchemy import func
        expected = {str(uid): c for uid, c in db.query(
            models.Inspection.inspector_id, func.count())
            .group_by(models.Inspection.inspector_id).all()}
    finally:
        db.close()
    assert {o["id"]: o["inspection_count"] for o in r.json()} == expected

    # Inspector / Store can never generate or list exports.
    for role in ("inspector01", "store01"):
        r = client.post("/api/v1/reports/exports",
                        headers=auth(all_tokens, role),
                        json={"report_code": "R7", "format": "EXCEL",
                              "parameters": {}})
        assert r.status_code == 403, (role, r.text)
