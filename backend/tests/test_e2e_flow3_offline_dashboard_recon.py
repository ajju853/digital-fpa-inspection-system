"""E2E flow 3 — offline sync + dashboard/reports reconciliation at scale.

Seeds 5,200 synthetic inspections (deterministic pattern, bulk insert,
46 machines = 41 seeded + 5 extra) plus checkpoint verdicts/barcodes,
then reconciles against RAW SQL (independent of the ORM aggregates
under test):

- offline draft create -> checkpoints/barcodes/PATCH -> submit, with
  identical replays (create + submit byte-identical, no duplicates),
  edited-machine conflict (409), stale-version conflict (409),
  incomplete submit (422, key not burned), expired Idempotency-Key
  reuse (expires_at is honoured, not replayed/422 forever);
- dashboard summary (total/by_status/approval/OK-NG/by_area/
  by_machine/by_inspector/trend/recent) + NG pareto + aging vs SQL,
  unfiltered and date-ranged — by_machine must cover ALL machines
  with inspections, not silently cap at the 41 seeded ones, and
  aging must be the oldest 100 by submitted_at with NULL submitted_at
  last (SQLite/Postgres disagree on default NULL ordering) and a
  deterministic id tiebreak;
- reports export at >5,000 rows: R7 over the cap is a 422 with the
  exact SQL matching count (never silent truncation), R7/R8/R9
  exports reconcile row-for-row / count-for-count with SQL.
"""
import io
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from tests.conftest import attach_barcode_photos, auth, fill_unset_checkpoints

IST = ZoneInfo("Asia/Kolkata")
STATUSES = ("DRAFT", "PENDING", "SUBMITTED", "APPROVED", "REJECTED",
            "UNDER_REVIEW", "CLOSED")
N_SYNTHETIC = 5200
# i % 20 -> status: 55% APPROVED, 15% REJECTED, 5% each UR/PENDING/
# SUBMITTED/CLOSED, 10% DRAFT. Aging-eligible = 30% (1,560 rows).
_STATUS_BY_MOD = (
    ["APPROVED"] * 10 + ["REJECTED"] * 3 +
    ["UNDER_REVIEW", "PENDING", "SUBMITTED"] +
    ["DRAFT"] * 2 + ["CLOSED", "APPROVED"])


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
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")


@pytest.fixture(scope="module")
def synthetic(client, tokens):
    """Bulk-seed N_SYNTHETIC inspections over 46 machines / 180 days."""
    from app import models
    from app.database import SessionLocal, engine

    db = SessionLocal()
    try:
        areas = db.query(models.ProductionArea).order_by(
            models.ProductionArea.sort_order).all()
        machines = db.query(models.Machine).order_by(models.Machine.code).all()
        assert len(machines) == 41, len(machines)
        # 5 machines beyond the seeded 41: by_machine must not cap at 41.
        for k in range(5):
            m = models.Machine(area_id=areas[k % len(areas)].id,
                               code=f"XTR-{k + 1:02d}",
                               name=f"Extra Machine {k + 1}",
                               is_active=True)
            db.add(m)
            machines.append(m)
        tv = db.query(models.InspectionTemplateVersion).first()
        revision = db.query(models.PartRevision).first()
        checkpoints = db.query(models.Checkpoint).order_by(
            models.Checkpoint.code).all()
        assert tv and checkpoints
        db.flush()
        machine_rows = [(m.id, m.area_id) for m in machines]
        checkpoint_ids = [c.id for c in checkpoints]
        tv_id = tv.id
        revision_id = revision.id if revision else None
        db.commit()
    finally:
        db.close()
    if revision_id is None:
        part = client.post(
            "/api/v1/parts", headers=auth(tokens, "admin"),
            json={"part_number": f"PN-FLOW3-{uuid.uuid4().hex[:6]}",
                  "name": "Flow3 Bracket", "revision_code": "A"})
        assert part.status_code == 201, part.text
        revision_id = uuid.UUID(part.json()["revisions"][0]["id"])

    inspector_ids = [uuid.UUID(tokens[n]["user"]["id"])
                     for n in ("inspector01", "qe01", "qm01", "admin")]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    base = now - timedelta(days=180)
    step_seconds = 180 * 86400 / N_SYNTHETIC
    inspections, cp_rows, barcode_rows = [], [], []
    null_submitted = 0
    for i in range(N_SYNTHETIC):
        status = _STATUS_BY_MOD[i % 20]
        created = base + timedelta(seconds=i * step_seconds)
        machine_id, area_id = machine_rows[i % len(machine_rows)]
        insp_id = uuid.uuid4()
        if status == "DRAFT":
            submitted = None
        elif status in ("REJECTED", "UNDER_REVIEW", "PENDING", "SUBMITTED") \
                and null_submitted < 25 and i % 61 == 10:
            # Aging-eligible anomaly: no submitted_at. Must sort LAST,
            # never crowd the oldest-100 out (SQLite puts NULLs first).
            submitted = None
            null_submitted += 1
        else:
            # Quantised to whole days -> many exact submitted_at ties,
            # so aging order needs a deterministic tiebreak.
            submitted = (base + timedelta(days=i % 170)).replace(
                hour=6, minute=0, second=0, microsecond=0)
        inspections.append({
            "id": insp_id, "inspection_number": f"SYN-{i:06d}",
            "machine_id": machine_id, "area_id": area_id,
            "part_revision_id": revision_id, "template_version_id": tv_id,
            "inspector_id": inspector_ids[i % len(inspector_ids)],
            "status": status, "surface_grade_id": None, "grade_note": None,
            "batch_lot": f"LOT-{i % 97}", "status_reasons": [],
            "status_inputs_hash": None, "rule_set_version": None,
            "submitted_at": submitted,
            "closed_at": submitted if status == "CLOSED" else None,
            "client_created_at": created, "device_id": "flow3-seed",
            "legal_hold": False, "version": 3, "revision_number": 1,
            "created_at": created, "updated_at": created,
        })
        for j in range(4):
            cp_id = checkpoint_ids[(i + j * 5) % len(checkpoint_ids)]
            verdict = ("NG" if (i * 7 + j) % 11 == 0 else
                       "NA" if (i + j) % 13 == 0 else
                       "UNSET" if status == "DRAFT" else "PASS")
            cp_rows.append({
                "id": uuid.uuid4(), "inspection_id": insp_id,
                "checkpoint_id": cp_id, "checkpoint_version_id": None,
                "snapshot": {}, "result_value": None, "numeric_value": None,
                "verdict": verdict, "remark": None,
                "created_at": created, "updated_at": created,
            })
        barcode_rows.append({
            "id": uuid.uuid4(), "inspection_id": insp_id,
            "barcode_type": "INTERNAL", "value": f"BC-{i:06d}",
            "normalized_value": f"BC-{i:06d}", "scan_source": "SCAN",
            "manual_reason": None, "scanned_by": None,
            "scanned_at": created, "validation_status": "VALID",
            "validated_at": created,
            "created_at": created, "updated_at": created,
        })
    with engine.begin() as conn:
        conn.execute(models.Inspection.__table__.insert(), inspections)
        conn.execute(models.InspectionCheckpoint.__table__.insert(), cp_rows)
        conn.execute(models.InspectionBarcode.__table__.insert(), barcode_rows)
    assert sql_count("SELECT COUNT(*) n FROM inspections "
                     "WHERE inspection_number LIKE 'SYN-%'") == N_SYNTHETIC
    return {"base": base, "now": now, "null_submitted": null_submitted}


# ============================================================ offline sync
def _part_and_machines(client, tokens):
    part = client.post(
        "/api/v1/parts", headers=auth(tokens, "admin"),
        json={"part_number": f"PN-{uuid.uuid4().hex[:8]}",
              "name": "Flow3 Offline Bracket", "revision_code": "A"})
    assert part.status_code == 201, part.text
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-01")
    other = next(m for m in machines if m["code"] == "MLD-02")
    return machine, other, part.json()["revisions"][0]["id"]


def test_offline_draft_create_sync_idempotent_and_conflicts(client, tokens,
                                                            synthetic):
    machine, other, revision_id = _part_and_machines(client, tokens)
    headers = auth(tokens, "inspector01")
    client_id = str(uuid.uuid4())
    body = {"id": client_id, "machine_id": machine["id"],
            "part_revision_id": revision_id, "batch_lot": "LOT-OFFLINE-1"}
    create_key = f"flow3-{uuid.uuid4().hex}:create"

    summary_before = client.get("/api/v1/dashboard/summary",
                                headers=auth(tokens, "qm01")).json()
    first = client.post("/api/v1/inspections",
                        headers={**headers, "Idempotency-Key": create_key},
                        json=body)
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "DRAFT"
    version = first.json()["version"]

    # Identical replay (response lost): byte-identical, no duplicate,
    # dashboard cache invalidates on the real create only.
    replay = client.post("/api/v1/inspections",
                         headers={**headers, "Idempotency-Key": create_key},
                         json=body)
    assert replay.status_code == 201 and replay.content == first.content
    assert sql_count("SELECT COUNT(*) n FROM inspections WHERE id=:id",
                     id=norm_id(client_id)) == 1
    summary_after = client.get("/api/v1/dashboard/summary",
                               headers=auth(tokens, "qm01")).json()
    assert summary_after["total"] == summary_before["total"] + 1
    assert summary_after["total"] == sql_count(
        "SELECT COUNT(*) n FROM inspections")

    # Same client UUID, edited machine, no key: hard conflict, original kept.
    conflict = client.post("/api/v1/inspections", headers=headers,
                           json={**body, "machine_id": other["id"]})
    assert conflict.status_code == 409, conflict.text
    # Same UUID + machine/part, edited batch, no key: hard conflict
    # (silently returning the original dropped batch traceability);
    # mobile's PATCH step below is how the batch edit is applied.
    again = client.post("/api/v1/inspections", headers=headers,
                        json={**body, "batch_lot": "LOT-OFFLINE-2"})
    assert again.status_code == 409, again.text
    assert "different batch_lot" in again.json()["error"]["message"]

    # Stale-version PATCH is a 409 carrying current state; fresh PATCH works.
    stale = client.patch(f"/api/v1/inspections/{client_id}", headers=headers,
                         json={"batch_lot": "LOT-OFFLINE-2",
                               "expected_version": version + 99})
    assert stale.status_code == 409, stale.text
    patched = client.patch(f"/api/v1/inspections/{client_id}", headers=headers,
                           json={"batch_lot": "LOT-OFFLINE-2",
                                 "expected_version": version})
    assert patched.status_code == 200, patched.text
    assert patched.json()["batch_lot"] == "LOT-OFFLINE-2"
    version = patched.json()["version"]

    # Incomplete submit: deterministic 422, still DRAFT, key not burned.
    submit_key = f"flow3-{uuid.uuid4().hex}:submit"
    incomplete = client.post(
        f"/api/v1/inspections/{client_id}/submit",
        headers={**headers, "Idempotency-Key": submit_key},
        json={"expected_version": version})
    assert incomplete.status_code == 422, incomplete.text

    # Complete the draft the way mobile sync does, then submit.
    version = fill_unset_checkpoints(client, headers, client_id, version)
    barcodes = client.put(
        f"/api/v1/inspections/{client_id}/barcodes", headers=headers,
        json={"barcodes": [
            {"barcode_type": t, "value": f"FLOW3-{t}-{client_id[:6]}",
             "scan_source": "SCAN"}
            for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
            "expected_version": version})
    assert barcodes.status_code == 200, barcodes.text
    version = barcodes.json()["version"]
    attach_barcode_photos(client, headers, client_id)
    grade = client.get("/api/v1/surface-grades", headers=headers).json()[0]
    graded = client.patch(f"/api/v1/inspections/{client_id}", headers=headers,
                          json={"surface_grade_id": grade["id"],
                                "expected_version": version})
    assert graded.status_code == 200, graded.text
    version = graded.json()["version"]

    submitted = client.post(
        f"/api/v1/inspections/{client_id}/submit",
        headers={**headers, "Idempotency-Key": submit_key},
        json={"expected_version": version})
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["inspection_number"]

    # Submit replay: byte-identical, one number, one audit row.
    submit_replay = client.post(
        f"/api/v1/inspections/{client_id}/submit",
        headers={**headers, "Idempotency-Key": submit_key},
        json={"expected_version": version})
    assert submit_replay.status_code == 200
    assert submit_replay.content == submitted.content
    assert sql_count(
        "SELECT COUNT(*) n FROM audit_logs WHERE action='INSPECTION_SUBMITTED' "
        "AND entity_id=:id", id=norm_id(client_id)) == 1
    # A fresh submit attempt (new key) on the submitted record conflicts.
    fresh = client.post(
        f"/api/v1/inspections/{client_id}/submit",
        headers={**headers, "Idempotency-Key": f"flow3-{uuid.uuid4().hex}:s2"},
        json={"expected_version": submitted.json()["version"]})
    assert fresh.status_code == 409, fresh.text
    # Create replay after submit still returns the one record, no duplicate.
    create_replay = client.post(
        "/api/v1/inspections",
        headers={**headers, "Idempotency-Key": create_key}, json=body)
    assert create_replay.status_code == 201
    assert create_replay.json()["id"] == client_id
    assert sql_count("SELECT COUNT(*) n FROM inspections WHERE id=:id",
                     id=norm_id(client_id)) == 1


def test_expired_idempotency_key_is_not_replayed_forever(client, tokens,
                                                         synthetic):
    """expires_at (7 days) must be honoured: after expiry the key is
    free again instead of 422 IDEMPOTENCY_KEY_REUSE / stale replay
    for the life of the database."""
    machine, _, revision_id = _part_and_machines(client, tokens)
    headers = auth(tokens, "inspector01")
    key = f"flow3-exp-{uuid.uuid4().hex}:create"
    first_id = str(uuid.uuid4())
    first = client.post(
        "/api/v1/inspections", headers={**headers, "Idempotency-Key": key},
        json={"id": first_id, "machine_id": machine["id"],
              "part_revision_id": revision_id, "batch_lot": "LOT-EXP-1"})
    assert first.status_code == 201, first.text
    # Backdate the stored key past its expiry.
    from app.database import engine
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE idempotency_keys SET expires_at=:past WHERE key=:key"),
            {"past": db_ts(datetime.now(timezone.utc) - timedelta(days=1)),
             "key": key})
    # Same key, different payload (new client UUID): must succeed now.
    second_id = str(uuid.uuid4())
    second = client.post(
        "/api/v1/inspections", headers={**headers, "Idempotency-Key": key},
        json={"id": second_id, "machine_id": machine["id"],
              "part_revision_id": revision_id, "batch_lot": "LOT-EXP-2"})
    assert second.status_code == 201, second.text
    assert second.json()["id"] == second_id
    # And the recycled key now replays the NEW operation.
    replay = client.post(
        "/api/v1/inspections", headers={**headers, "Idempotency-Key": key},
        json={"id": second_id, "machine_id": machine["id"],
              "part_revision_id": revision_id, "batch_lot": "LOT-EXP-2"})
    assert replay.status_code == 201 and replay.content == second.content


# ================================================================ dashboard
def _assert_summary_vs_sql(d, where="1=1", **params):
    total = sql_count(f"SELECT COUNT(*) n FROM inspections i WHERE {where}",
                      **params)
    by_status = {s: 0 for s in STATUSES}
    by_status.update({r["status"]: r["n"] for r in sql(
        f"SELECT i.status, COUNT(*) n FROM inspections i WHERE {where} "
        "GROUP BY i.status", **params)})
    assert d["total"] == total and d["by_status"] == by_status
    decided = by_status["APPROVED"] + by_status["REJECTED"]
    assert d["approval_rate"] == (
        round(by_status["APPROVED"] / decided, 4) if decided else None)
    verdicts = {r["verdict"]: r["n"] for r in sql(
        "SELECT c.verdict, COUNT(*) n FROM inspection_checkpoints c "
        "JOIN inspections i ON i.id=c.inspection_id "
        "WHERE c.verdict IN ('PASS','NG') AND i.inspection_kind='FPA' "
        f"AND i.status != 'DRAFT' AND {where} GROUP BY c.verdict",
        **params)}
    assert d["ok_vs_ng"] == {"OK": verdicts.get("PASS", 0),
                             "NG": verdicts.get("NG", 0)}
    # by_area reconciles and sums to total
    assert sum(a["total"] for a in d["by_area"]) == total
    for area in d["by_area"]:
        truth = {s: 0 for s in STATUSES}
        truth.update({r["status"]: r["n"] for r in sql(
            "SELECT i.status, COUNT(*) n FROM inspections i "
            "JOIN production_areas a ON a.id=i.area_id "
            f"WHERE a.code=:code AND {where} GROUP BY i.status",
            code=area["code"], **params)})
        assert area["by_status"] == truth and area["total"] == sum(truth.values())
    # by_machine: EVERY machine with inspections (46 > seeded 41)
    machine_truth = {r["code"]: r["n"] for r in sql(
        "SELECT m.code, COUNT(*) n FROM inspections i "
        f"JOIN machines m ON m.id=i.machine_id WHERE {where} GROUP BY m.code",
        **params)}
    assert {m["machine_code"]: m["total"] for m in d["by_machine"]} == \
        machine_truth
    assert sum(m["total"] for m in d["by_machine"]) == total
    for m in d["by_machine"]:
        truth = {s: 0 for s in STATUSES}
        truth.update({r["status"]: r["n"] for r in sql(
            "SELECT i.status, COUNT(*) n FROM inspections i "
            "JOIN machines mm ON mm.id=i.machine_id "
            f"WHERE mm.code=:code AND {where} GROUP BY i.status",
            code=m["machine_code"], **params)})
        assert m["by_status"] == truth
    inspector_truth = {r["full_name"]: r["n"] for r in sql(
        "SELECT u.full_name, COUNT(*) n FROM inspections i "
        f"JOIN users u ON u.id=i.inspector_id WHERE {where} "
        "GROUP BY u.full_name", **params)}
    assert {i["inspector"]: i["total"] for i in d["by_inspector"]} == \
        inspector_truth
    recent_truth = [norm_id(r["id"]) for r in sql(
        f"SELECT i.id FROM inspections i WHERE {where} "
        "ORDER BY i.created_at DESC, i.id DESC LIMIT 10", **params)]
    assert [norm_id(r["id"]) for r in d["recent"]] == recent_truth
    return total


def test_dashboard_summary_pareto_aging_vs_sql_at_scale(client, tokens,
                                                        synthetic):
    assert synthetic["null_submitted"] > 0
    qm = auth(tokens, "qm01")
    d = client.get("/api/v1/dashboard/summary", headers=qm).json()
    total = _assert_summary_vs_sql(d)
    assert total >= N_SYNTHETIC
    assert len(d["by_machine"]) == 46  # 41 seeded + 5 extra, no cap

    # Date-ranged summary + IST trend buckets reconcile exactly.
    start = synthetic["base"] - timedelta(days=1)
    end = datetime.now(timezone.utc) + timedelta(days=2)
    ranged = client.get(
        "/api/v1/dashboard/summary", headers=qm,
        params={"date_from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "date_to": end.strftime("%Y-%m-%dT%H:%M:%SZ")}).json()
    ranged_total = _assert_summary_vs_sql(
        ranged, "i.created_at >= :s AND i.created_at <= :e",
        s=db_ts(start), e=db_ts(end))
    trend_truth = {}
    for r in sql("SELECT date(created_at, '+5 hours', '+30 minutes') d, "
                 "status, COUNT(*) n FROM inspections "
                 "WHERE created_at >= :s AND created_at <= :e "
                 "GROUP BY d, status", s=db_ts(start), e=db_ts(end)):
        trend_truth.setdefault(
            r["d"], {s: 0 for s in STATUSES})[r["status"]] = r["n"]
    assert {t["date"]: t["by_status"] for t in ranged["trend"] if t["total"]} \
        == trend_truth
    assert sum(t["total"] for t in ranged["trend"]) == ranged_total

    # NG pareto: counts, order, share + cumulative share exact vs SQL.
    for params, where, kw in (
            ({}, "1=1", {}),
            ({"date_from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "date_to": end.strftime("%Y-%m-%dT%H:%M:%SZ")},
             "i.created_at >= :s AND i.created_at <= :e",
             {"s": db_ts(start), "e": db_ts(end)})):
        rows = client.get("/api/v1/dashboard/ng-pareto", headers=qm,
                          params=params).json()
        truth = sorted(
            ((r["code"], r["n"]) for r in sql(
                "SELECT cp.code, COUNT(*) n FROM inspection_checkpoints c "
                "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
                "JOIN inspections i ON i.id=c.inspection_id "
                "WHERE c.verdict='NG' AND i.inspection_kind='FPA' "
                f"AND i.status != 'DRAFT' AND {where} GROUP BY cp.code",
                **kw)),
            key=lambda r: (-r[1], r[0]))
        total_ng = sum(n for _, n in truth)
        assert total_ng > 0
        cumulative, expected = 0, []
        for code, n in truth:
            cumulative += n
            expected.append({"checkpoint_code": code, "ng_count": n,
                             "share": round(n / total_ng, 4),
                             "cumulative_share": round(cumulative / total_ng, 4)})
        assert rows == expected
        assert rows[-1]["cumulative_share"] == 1.0

    # Aging: oldest 100 eligible, NULL submitted_at last, id tiebreak.
    aging = client.get("/api/v1/dashboard/aging", headers=qm).json()
    truth = sql(
        "SELECT i.id, i.inspection_number, i.status, m.code machine_code, "
        "i.submitted_at FROM inspections i "
        "JOIN machines m ON m.id=i.machine_id "
        "WHERE i.status IN ('REJECTED','UNDER_REVIEW','PENDING','SUBMITTED') "
        "ORDER BY (i.submitted_at IS NULL), i.submitted_at ASC, i.id ASC "
        "LIMIT 100")
    eligible = sql_count(
        "SELECT COUNT(*) n FROM inspections WHERE status IN "
        "('REJECTED','UNDER_REVIEW','PENDING','SUBMITTED')")
    assert eligible > 100
    assert len(aging) == 100
    assert [norm_id(a["id"]) for a in aging] == \
        [norm_id(t["id"]) for t in truth]
    assert [a["status"] for a in aging] == [t["status"] for t in truth]
    assert [a["machine_code"] for a in aging] == \
        [t["machine_code"] for t in truth]
    # No NULL-submitted anomaly crowds out genuinely old records.
    assert all(a["submitted_at"] and a["age_hours"] is not None
               for a in aging)
    submitted = [a["submitted_at"] for a in aging]
    assert submitted == sorted(submitted)
    now = datetime.now(timezone.utc)
    for a, t in zip(aging, truth):
        expected_age = (now - datetime.fromisoformat(
            t["submitted_at"]).replace(tzinfo=timezone.utc)
        ).total_seconds() / 3600
        assert abs(a["age_hours"] - expected_age) < 0.2


# ================================================================== reports
def _export(client, tokens, code, fmt="EXCEL", parameters=None):
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": code, "format": fmt,
                          "parameters": parameters or {}})
    assert r.status_code == 201, r.text
    meta = r.json()
    assert meta["status"] == "COMPLETED", meta
    dl = client.get(f"/api/v1/reports/exports/{meta['id']}/download",
                    headers=auth(tokens, "qm01"))
    assert dl.status_code == 200, dl.text
    return meta, dl.content


def _excel_rows(content):
    wb = load_workbook(io.BytesIO(content))
    ws = wb["Inspections"]
    headers = [c.value for c in ws[4]]
    rows = [{h: ("" if v is None else v) for h, v in zip(headers, r)}
            for r in ws.iter_rows(min_row=5, values_only=True)
            if any(v is not None for v in r)]
    return wb, rows


def test_reports_export_reconciliation_at_scale(client, tokens, synthetic):
    # R7 over everything: >5,000 rows -> exact 422, no silent truncation.
    total = sql_count("SELECT COUNT(*) n FROM inspections")
    assert total > 5000
    over = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                       json={"report_code": "R7", "format": "EXCEL",
                             "parameters": {}})
    assert over.status_code == 422, over.text
    err = over.json()["error"]
    assert err["code"] == "REPORT_ROW_LIMIT_EXCEEDED"
    assert err["details"]["matching_rows"] == total
    assert err["details"]["limit_rows"] == 5000

    # R7 date-only IST range (last 20 IST days): rows == SQL exactly.
    today_ist = datetime.now(IST).date()
    day_from = today_ist - timedelta(days=19)
    start_utc = datetime(day_from.year, day_from.month, day_from.day,
                         tzinfo=IST).astimezone(timezone.utc)
    end_utc = datetime(today_ist.year, today_ist.month, today_ist.day,
                       tzinfo=IST).astimezone(timezone.utc) + timedelta(days=1)
    meta, content = _export(client, tokens, "R7", parameters={
        "date_from": day_from.isoformat(), "date_to": today_ist.isoformat()})
    _, rows = _excel_rows(content)
    truth = sql("SELECT id, inspection_number, status FROM inspections "
                "WHERE created_at >= :s AND created_at < :e",
                s=db_ts(start_utc), e=db_ts(end_utc))
    assert meta["row_count"] == len(rows) == len(truth) > 0
    # Unnumbered drafts export under their UUID (reports.inspection_row).
    assert Counter(r["Inspection No"] for r in rows) == Counter(
        t["inspection_number"] or str(uuid.UUID(t["id"])) for t in truth)
    assert Counter(r["Status"] for r in rows) == \
        Counter(t["status"] for t in truth)

    # R8 rejection report (all REJECTED, under cap): exact vs SQL.
    meta, content = _export(client, tokens, "R8")
    _, rows = _excel_rows(content)
    truth = sql("SELECT inspection_number FROM inspections "
                "WHERE status='REJECTED'")
    assert meta["row_count"] == len(rows) == len(truth) > 0
    assert {r["Inspection No"] for r in rows} == \
        {t["inspection_number"] for t in truth}
    assert {r["Status"] for r in rows} == {"REJECTED"}

    # R9 NG-by-checkpoint sheet over an IST range == SQL; main sheet
    # row_count is the inspections in that range.
    meta, content = _export(client, tokens, "R9", parameters={
        "date_from": day_from.isoformat(), "date_to": today_ist.isoformat()})
    wb, rows = _excel_rows(content)
    assert meta["row_count"] == len(rows) == sql_count(
        "SELECT COUNT(*) n FROM inspections "
        "WHERE created_at >= :s AND created_at < :e",
        s=db_ts(start_utc), e=db_ts(end_utc))
    sheet = {r[0]: r[1] for r in wb["NG by checkpoint"].iter_rows(
        min_row=2, values_only=True) if r[0]}
    ng_truth = {r["code"]: r["n"] for r in sql(
        "SELECT cp.code, COUNT(*) n FROM inspection_checkpoints c "
        "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
        "JOIN inspections i ON i.id=c.inspection_id "
        "WHERE c.verdict='NG' AND i.inspection_kind='FPA' "
        "AND i.status != 'DRAFT' "
        "AND i.created_at >= :s AND i.created_at < :e "
        "GROUP BY cp.code", s=db_ts(start_utc), e=db_ts(end_utc))}
    assert sheet == ng_truth
    # NG checkpoint codes on the sheet rows match SQL per inspection.
    ng_by_number = {}
    for r in sql("SELECT i.inspection_number num, cp.code FROM "
                 "inspection_checkpoints c "
                 "JOIN checkpoints cp ON cp.id=c.checkpoint_id "
                 "JOIN inspections i ON i.id=c.inspection_id "
                 "WHERE c.verdict='NG' AND i.created_at >= :s "
                 "AND i.created_at < :e",
                 s=db_ts(start_utc), e=db_ts(end_utc)):
        ng_by_number.setdefault(r["num"], set()).add(r["code"])
    for row in rows:
        sheet_codes = {c.strip() for c in
                       str(row["NG Checkpoints"]).split(",") if c.strip()}
        assert sheet_codes == ng_by_number.get(row["Inspection No"], set())
