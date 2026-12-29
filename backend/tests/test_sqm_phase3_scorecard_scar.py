"""SQM Phase 3: scorecard + SCAR + reports + genealogy.

Covers zero/below-min-lots null No Data (never fake), SQL-vs-API
scorecard reconciliation, tier bands + CRITICAL on 3 rejects,
versioned QM-only config with is_demo disclaimer, QUICK_CAPA vs
FULL_8D repeat discipline, effectiveness over 3 clean lots,
repeat-defect re-open + ASL TIGHTENED, overdue outbox dedupe,
formula-safe CSV, S1-S4 + PDF, genealogy/recall tree, RBAC with
denied audit. Synthetic data only.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from tests.conftest import auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier,
                                   make_part, make_supplier)
from tests.test_sqm_phase2_iqc import audit_rows


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def setup_supplier(client, tokens, suffix, name=None):
    part = make_part(client, tokens, suffix)
    supplier = approve_supplier(
        client, tokens,
        make_supplier(client, tokens, name or f"Vendor {suffix}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode="NORMAL")
    assert r.status_code == 201, r.text
    return supplier, part


def decide_lot(client, tokens, store, supplier, part, batch_no,
               ok=True, label="Width", inspected=10, rejected=None):
    if rejected is None:
        rejected = 0 if ok else 2
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json={
        "client_event_id": f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"],
        "lines": [{"part_id": part["id"],
                   "material_category": "RAW_MATERIAL",
                   "supplier_batch_no": batch_no,
                   "qty_received": 100, "unit": "NOS"}]})
    assert r.status_code == 201, r.text
    batch = r.json()["batches"][0]
    r = client.post("/api/v1/sqm/iqc",
                    headers=auth(tokens, "inspector01"),
                    json={"batch_id": batch["id"], "sample_qty": 10})
    assert r.status_code == 201, r.text
    iqc = r.json()
    r = client.put(f"/api/v1/sqm/iqc/{iqc['id']}/results",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{
                           "check_label": label,
                           "is_mandatory": True,
                           "verdict": "OK" if ok else "NG"}],
                       "sample_qty": 10,
                       "inspected_qty": inspected,
                       "rejected_qty": rejected})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200, r.text
    return batch, r.json()


def scorecard(client, tokens, supplier, who="qe01"):
    r = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}/scorecard",
                   headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()


def issue_scar(client, tokens, iqc, who="qe01", **extra):
    body = {"iqc_id": iqc["id"],
            "client_event_id": f"scar-{uuid.uuid4()}"}
    body.update(extra)
    return client.post("/api/v1/sqm/scars", headers=auth(tokens, who),
                       json=body)


def verified_action(client, tokens, scar, action_type="CORRECTION"):
    r = client.post(f"/api/v1/ncr/{scar['id']}/actions",
                    headers=auth(tokens, "qe01"),
                    json={"action_type": action_type,
                          "description": "Fix the die"})
    assert r.status_code == 201, r.text
    action = r.json()
    r = client.post(f"/api/v1/ncr/actions/{action['id']}/complete",
                    headers=auth(tokens, "qe01"),
                    json={"completion_note": "done"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/ncr/actions/{action['id']}/verify",
                    headers=auth(tokens, "qm01"),
                    json={"outcome": "VERIFIED"})
    assert r.status_code == 200, r.text
    return action


def close_ready_scar(client, tokens, store, supplier, part, scar,
                     prefix):
    """Response + verified correction + 3 clean lots -> QM close."""
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"supplier_response_summary":
              "Root cause die wear; die replaced, SPC added."})
    assert r.status_code == 200, r.text
    verified_action(client, tokens, scar)
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/effectiveness/monitoring",
        headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["effectiveness_status"] == "MONITORING"
    for i in range(3):
        decide_lot(client, tokens, store, supplier, part,
                   f"{prefix}-CLEAN-{i}", ok=True)
    r = client.get(f"/api/v1/sqm/scars/{scar['id']}",
                   headers=auth(tokens, "qm01"))
    assert r.json()["effectiveness_clean_lots_count"] == 3
    assert r.json()["effectiveness_status"] == "PASS"
    r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                    headers=auth(tokens, "qm01"),
                    json={"closure_note": "effective"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED"
    return r.json()


# ---------------- scorecard math ----------------

def test_zero_and_below_min_lots_null_no_data(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "SC0")
    card = scorecard(client, tokens, supplier)
    assert card["decided_lots"] == 0
    assert card["acceptance_rate"] is None
    assert card["rejection_rate"] is None
    assert card["defect_ppm"] is None
    assert card["on_time_scar_pct"] is None
    assert card["composite_score"] is None
    assert card["tier"] == "UNRATED"
    assert card["score_label"] == "No Data"
    assert card["config_is_demo"] in (True, False)
    assert "DEMO" in card["disclaimer"] or card["sop_ref"] \
        if "sop_ref" in card else True
    # 2 decided lots: still below min 5 -> null, counts honest.
    decide_lot(client, tokens, store, supplier, part, "SC0-A")
    decide_lot(client, tokens, store, supplier, part, "SC0-B")
    card = scorecard(client, tokens, supplier)
    assert card["decided_lots"] == 2
    assert card["accepted_lots"] == 2
    assert card["composite_score"] is None
    assert card["acceptance_rate"] is None
    assert card["tier"] == "UNRATED"


def test_scorecard_sql_reconcile_and_tiers(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "SC1")
    # 9 accepted + 1 rejected (inspected 10 each, rejected_qty 2)
    # + 1 pending lot that must be excluded.
    for i in range(9):
        decide_lot(client, tokens, store, supplier, part,
                   f"SC1-OK-{i}")
    decide_lot(client, tokens, store, supplier, part, "SC1-NG",
               ok=False)
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json={
        "client_event_id": f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"],
        "lines": [{"part_id": part["id"],
                   "material_category": "RAW_MATERIAL",
                   "supplier_batch_no": "SC1-PENDING",
                   "qty_received": 10, "unit": "NOS"}]})
    assert r.status_code == 201, r.text
    card = scorecard(client, tokens, supplier)
    # Raw SQL reconciliation (independent of the service query).
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = db.execute(text(
            "SELECT "
            "SUM(CASE WHEN iqc_status IN "
            "('ACCEPTED','RELEASED','CONSUMED') THEN 1 ELSE 0 END),"
            "SUM(CASE WHEN iqc_status IN "
            "('REJECTED','RETURNED') THEN 1 ELSE 0 END),"
            "SUM(CASE WHEN iqc_status='PENDING_IQC' THEN 1 ELSE 0 "
            "END) FROM material_batches WHERE supplier_id=:sid"),
            {"sid": uuid.UUID(supplier["id"]).hex}).one()
        qty = db.execute(text(
            "SELECT SUM(inspected_qty), SUM(rejected_qty) "
            "FROM iqc_inspections WHERE supplier_id=:sid "
            "AND verdict IN ('ACCEPTED','REJECTED')"),
            {"sid": uuid.UUID(supplier["id"]).hex}).one()
    finally:
        db.close()
    assert (card["accepted_lots"], card["rejected_lots"],
            card["pending_lots"]) == tuple(int(v) for v in row)
    assert card["decided_lots"] == 10
    assert card["acceptance_rate"] == 90.0
    assert card["rejection_rate"] == 10.0
    assert float(qty[0]) == card["inspected_qty"] == 100
    assert float(qty[1]) == card["rejected_qty"] == 2
    assert card["defect_ppm"] == 20000.0
    # composite: acceptance 90 (60w) + repeat 100 (15w), no due
    # SCARs -> renormalized (90*60+100*15)/75 = 92 -> Tier B.
    assert card["on_time_scar_pct"] is None
    assert card["composite_score"] == 92.0
    assert card["tier"] == "B"
    # Recompute persists cache; supplier detail shows real tier.
    r = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}"
        "/scorecard/recompute", headers=auth(tokens, "qe01"),
        json={})
    assert r.status_code == 200, r.text
    detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["quality_tier"] == "B"
    assert detail["cached_score"] == 92.0
    assert detail["scorecard"]["tier"] == "B"


def test_critical_tier_on_three_rejects(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "SC2")
    for i in range(3):
        decide_lot(client, tokens, store, supplier, part,
                   f"SC2-NG-{i}", ok=False)
    card = scorecard(client, tokens, supplier)
    assert card["rejected_lots"] == 3
    assert card["tier"] == "CRITICAL"  # never hidden as UNRATED
    assert card["composite_score"] is None  # below min lots


def test_config_versioned_qm_only(client, tokens):
    r = client.get("/api/v1/sqm/scorecard-config",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    active = r.json()["active"]
    assert active["disclaimer"]
    # QE + Admin cannot configure (denied + audited).
    for who in ("qe01", "admin", "inspector01"):
        r = client.post("/api/v1/sqm/scorecard-config",
                        headers=auth(tokens, who),
                        json={"min_lots": 3})
        assert r.status_code == 403, (who, r.text)
    assert audit_rows("SQM_DENIED")
    # Weights must sum to 100.
    r = client.post("/api/v1/sqm/scorecard-config",
                    headers=auth(tokens, "qm01"),
                    json={"acceptance_weight": 50,
                          "scar_timeliness_weight": 25,
                          "repeat_penalty_weight": 15})
    assert r.status_code == 422, r.text
    # Non-demo without SOP ref refused.
    r = client.post("/api/v1/sqm/scorecard-config",
                    headers=auth(tokens, "qm01"),
                    json={"is_demo": False})
    assert r.status_code == 422, r.text
    # QM creates a new version; history kept, old deactivated.
    r = client.post("/api/v1/sqm/scorecard-config",
                    headers=auth(tokens, "qm01"),
                    json={"min_lots": active["min_lots"]})
    assert r.status_code == 201, r.text
    assert r.json()["version_no"] == active["version_no"] + 1
    assert r.json()["is_active"] is True
    history = client.get("/api/v1/sqm/scorecard-config",
                         headers=auth(tokens, "admin")).json()
    assert history["total"] >= 2
    assert sum(1 for c in history["data"] if c["is_active"]) == 1
    assert audit_rows("SCORECARD_CONFIG_UPDATED")


# ---------------- SCAR discipline + effectiveness ----------------

def test_scar_quick_then_repeat_full_and_reopen_tightened(
        client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "SCAR1")
    _b, bad = decide_lot(client, tokens, store, supplier, part,
                         "SCAR1-BAD", ok=False)
    assert bad["draft_scar_prompt"] is True
    # Inspector/Admin cannot issue.
    for who in ("inspector01", "admin"):
        assert issue_scar(client, tokens, bad,
                          who=who).status_code == 403
    r = issue_scar(client, tokens, bad)
    assert r.status_code == 201, r.text
    scar = r.json()
    assert scar["scar_discipline"] == "QUICK_CAPA"  # minor isolated
    assert scar["severity"] == "MINOR"
    assert scar["machine_id"] is None
    assert scar["supplier_response_due_at"]
    # Re-issue from same IQC replays, never duplicates.
    r = issue_scar(client, tokens, bad)
    assert r.status_code == 200 and r.json()["id"] == scar["id"]
    # Close blocked before response/clean lots (409 + blockers).
    r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 409, r.text
    # Inspector/QE/Admin cannot close (QM only).
    for who in ("inspector01", "qe01", "admin"):
        r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                        headers=auth(tokens, who), json={})
        assert r.status_code == 403, (who, r.text)
    closed = close_ready_scar(client, tokens, store, supplier,
                              part, scar, "SCAR1")
    assert audit_rows("SCAR_ISSUED")
    assert audit_rows("SCAR_CLOSED")
    assert audit_rows("SCAR_EFFECTIVENESS_VERIFIED")
    # Repeat defect after closure: SCAR re-opens + ASL TIGHTENED.
    decide_lot(client, tokens, store, supplier, part,
               "SCAR1-REPEAT", ok=False)
    r = client.get(f"/api/v1/sqm/scars/{scar['id']}",
                   headers=auth(tokens, "qe01"))
    reopened = r.json()
    assert reopened["status"] == "OPEN"
    assert reopened["reopened_count"] == 1
    assert reopened["effectiveness_clean_lots_count"] == 0
    assert reopened["supplier_response_summary"] is None
    assert audit_rows("SCAR_REOPENED")
    materials = client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qe01")).json()["data"]
    assert materials[0]["inspection_mode"] == "TIGHTENED"
    assert closed["id"] == scar["id"]


def test_scar_repeat_requires_full_8d(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "SCAR2")
    _b, bad1 = decide_lot(client, tokens, store, supplier, part,
                          "SCAR2-BAD-1", ok=False)
    _b, bad2 = decide_lot(client, tokens, store, supplier, part,
                          "SCAR2-BAD-2", ok=False)
    # Second reject in window = repeat: QUICK_CAPA denied.
    r = issue_scar(client, tokens, bad2, discipline="QUICK_CAPA")
    assert r.status_code == 409, r.text
    r = issue_scar(client, tokens, bad2)
    assert r.status_code == 201, r.text
    scar = r.json()
    assert scar["scar_discipline"] == "FULL_8D"
    assert scar["severity"] == "MAJOR"
    assert scar["requires_full_8d"] is True
    # Manual effectiveness PASS cannot bypass clean lots.
    r = client.post(f"/api/v1/ncr/{scar['id']}/effectiveness",
                    headers=auth(tokens, "qm01"),
                    json={"result": "PASS", "note": "trust me"})
    assert r.status_code == 409, r.text
    assert bad1["verdict"] == "REJECTED"


def test_scar_overdue_outbox_dedupe(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "SCAR3")
    _b, bad = decide_lot(client, tokens, store, supplier, part,
                         "SCAR3-BAD", ok=False)
    scar = issue_scar(client, tokens, bad).json()
    # Force overdue in DB, then sweep twice: one outbox row per
    # role, second sweep enqueues nothing new.
    from app import models, sqm_models as sm
    from app.database import SessionLocal
    from app import ncr_models as nm
    db = SessionLocal()
    try:
        record = db.get(nm.NcrRecord, uuid.UUID(scar["id"]))
        record.supplier_response_due_at = (
            datetime.now(timezone.utc) - timedelta(days=2))
        db.commit()
    finally:
        db.close()
    r = client.post("/api/v1/sqm/scars/overdue-sweep",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["overdue_scars"] >= 1
    r = client.post("/api/v1/sqm/scars/overdue-sweep",
                    headers=auth(tokens, "qe01"), json={})
    assert r.json()["enqueued"] == 0
    db = SessionLocal()
    try:
        rows = (db.query(sm.SqmNotificationOutbox)
                .filter_by(ncr_id=uuid.UUID(scar["id"])).all())
        assert len(rows) == 2  # QE + QM
        assert all(row.status == "SENT" for row in rows)
        notes = (db.query(models.Notification)
                 .filter(models.Notification.dedupe_key.like(
                     f"scar-overdue:{scar['id']}:%")).all())
        assert notes
        keys = [n.dedupe_key for n in notes]
        assert len(keys) == len(set(keys))
    finally:
        db.close()
    listed = client.get("/api/v1/sqm/scars?overdue=true",
                        headers=auth(tokens, "qe01")).json()
    assert any(r["id"] == scar["id"] for r in listed["data"])


# ---------------- reports / CSV / genealogy / RBAC ----------------

def test_reports_csv_formula_safe_and_pdf(client, tokens, store):
    # Formula-injection supplier name must be neutralized in CSV.
    supplier, part = setup_supplier(
        client, tokens, "RPT1", name="=2+5+cmd|' /C calc'!A0")
    for i in range(5):
        decide_lot(client, tokens, store, supplier, part,
                   f"RPT1-OK-{i}")
    decide_lot(client, tokens, store, supplier, part, "RPT1-NG",
               ok=False, label="@SUM(1+1)")
    for code in ("S1", "S2", "S3", "S4"):
        r = client.get(f"/api/v1/sqm/reports/{code}",
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, (code, r.text)
        assert r.json()["code"] == code
        r = client.get(f"/api/v1/sqm/reports/{code}/export"
                       "?format=csv", headers=auth(tokens, "admin"))
        assert r.status_code == 200, (code, r.text)
        assert "text/csv" in r.headers["content-type"]
        r = client.get(f"/api/v1/sqm/reports/{code}/export"
                       "?format=pdf", headers=auth(tokens, "admin"))
        assert r.content.startswith(b"%PDF")
    csv_text = client.get(
        "/api/v1/sqm/reports/S1/export?format=csv",
        headers=auth(tokens, "admin")).text
    assert "'=2+5" in csv_text
    assert "\n=2+5" not in csv_text
    pareto = client.get(
        f"/api/v1/sqm/reports/S3?supplier_id={supplier['id']}",
        headers=auth(tokens, "qe01")).json()
    assert pareto["rows"]
    assert pareto["rows"][0]["cumulative_pct"] == 100.0
    # Inspector/Store: no vendor reports.
    for who in ("inspector01",):
        r = client.get("/api/v1/sqm/reports/S1",
                       headers=auth(tokens, who))
        assert r.status_code == 403
    r = client.get("/api/v1/sqm/reports/S1", headers=sh(store))
    assert r.status_code == 403
    assert audit_rows("SQM_REPORT_EXPORTED")


def test_genealogy_recall_tree(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GEN1")
    batch, bad = decide_lot(client, tokens, store, supplier, part,
                            "GEN1-SUP-BATCH-9", ok=False)
    scar = issue_scar(client, tokens, bad).json()
    r = client.get("/api/v1/sqm/traceability"
                   "?batch_no=GEN1-SUP-BATCH-9",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    tree = r.json()["trees"][0]
    assert tree["supplier"]["id"] == supplier["id"]
    assert tree["grn"]["grn_number"]
    assert tree["batch"]["internal_lot_code"] == \
        batch["internal_lot_code"]
    assert tree["iqc"][0]["verdict"] == "REJECTED"
    assert tree["quarantine"]
    assert tree["scars"][0]["id"] == scar["id"]
    assert tree["impact"]["open_scars"] == 1
    assert tree["impact"]["open_holds"] == 1
    # Internal lot code + GRN number resolve too; unknown 404.
    for needle in (batch["internal_lot_code"],
                   tree["grn"]["grn_number"]):
        r = client.get(f"/api/v1/sqm/traceability?batch_no={needle}",
                       headers=auth(tokens, "inspector01"))
        assert r.status_code == 200, (needle, r.text)
    r = client.get("/api/v1/sqm/traceability?batch_no=NOPE-404",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 404


def test_dashboard_summary_and_scar_pdf(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "DASH1")
    _b, bad = decide_lot(client, tokens, store, supplier, part,
                         "DASH1-BAD", ok=False)
    scar = issue_scar(client, tokens, bad).json()
    r = client.get("/api/v1/sqm/dashboard-summary",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["open_scars"] >= 1
    assert "iqc_pending_count" in body
    assert supplier["legal_name"] not in r.text  # counts only
    pdf = client.get(f"/api/v1/sqm/scars/{scar['id']}/pdf",
                     headers=auth(tokens, "qe01"))
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")
    supplier_pdf = client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/report-pdf",
        headers=auth(tokens, "admin"))
    assert supplier_pdf.content.startswith(b"%PDF")
    # Admin reports view but never quality-approve/close/config.
    r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                    headers=auth(tokens, "admin"), json={})
    assert r.status_code == 403
