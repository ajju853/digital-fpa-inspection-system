"""SQM Phase 2: IQC + quarantine auto-link + material release gate.

Covers segregation (received_by != inspector, audited 403), Store/
Admin cannot IQC, Inspector cannot release, verdict computation
(mandatory NG / numeric out-of-spec / non-mandatory NG hold /
rejected qty), TIGHTENED COA+photo mandatory, SKIP_LOT doc-check
traceability, quarantine auto-link qty + source_type, draft-SCAR
prompt, batch release 409 unapproved/expired + partial release,
release-gate RAW_MATERIAL_* 409 audited, FPA material_batch link
block, TV counts PII/vendor-free, RBAC. Synthetic data only.
"""
import io
import uuid
from datetime import date, timedelta

import pytest

from tests.conftest import PNG_1PX, auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier, grn_body,
                                   make_part, make_supplier)


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def setup_lot(client, tokens, store, suffix, mode="NORMAL", qty=100,
              expiry=None, coa=False):
    part = make_part(client, tokens, suffix)
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens,
                                      f"IQC Vendor {suffix}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode=mode)
    assert r.status_code == 201, r.text
    body = grn_body(supplier, part, qty=qty)
    if expiry:
        body["lines"][0]["expiry_date"] = expiry.isoformat()
        body["lines"][0]["mfg_date"] = (
            expiry - timedelta(days=365)).isoformat()
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 201, r.text
    grn = r.json()
    if coa:
        r = client.post(
            f"/api/v1/sqm/grn/{grn['id']}/coa", headers=sh(store),
            files={"file": ("coa.png", io.BytesIO(PNG_1PX),
                            "image/png")})
        assert r.status_code == 200, r.text
    return supplier, part, grn, grn["batches"][0]


def start_iqc(client, tokens, batch, who="inspector01", **extra):
    body = {"batch_id": batch["id"], "sample_qty": 10}
    body.update(extra)
    return client.post("/api/v1/sqm/iqc", headers=auth(tokens, who),
                       json=body)


def put_results(client, tokens, iqc, results, who="inspector01",
                inspected=10, rejected=0):
    return client.put(
        f"/api/v1/sqm/iqc/{iqc['id']}/results",
        headers=auth(tokens, who),
        json={"results": results, "sample_qty": 10,
              "inspected_qty": inspected, "rejected_qty": rejected})


def submit(client, tokens, iqc, who="inspector01"):
    return client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                       headers=auth(tokens, who), json={})


OK_RESULTS = [
    {"check_label": "Packaging intact", "is_mandatory": True,
     "verdict": "OK"},
    {"check_label": "Width", "is_mandatory": True, "spec_min": 9.5,
     "spec_max": 10.5, "unit": "mm", "measured_value": 10.1,
     "verdict": "OK"},
]


def audit_rows(action=None):
    from app.database import SessionLocal
    from app import models
    db = SessionLocal()
    try:
        q = db.query(models.AuditLog)
        if action:
            q = q.filter(models.AuditLog.action == action)
        return [(a.action, a.after) for a in
                q.order_by(models.AuditLog.created_at).all()]
    finally:
        db.close()


# ---------------- segregation + RBAC ----------------

def test_segregation_receiver_cannot_inspect_audited(
        client, tokens, store):
    # QE receives the GRN, then QE cannot IQC it (same person);
    # a different inspector can.
    part = make_part(client, tokens, "SEG1")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "Seg Vendor"))
    assert add_asl(client, tokens, supplier, part,
                   approval_status="APPROVED",
                   inspection_mode="NORMAL").status_code == 201
    r = client.post("/api/v1/sqm/grn", headers=auth(tokens, "qe01"),
                    json=grn_body(supplier, part))
    assert r.status_code == 201, r.text
    batch = r.json()["batches"][0]
    r = start_iqc(client, tokens, batch, who="qe01")
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "SEGREGATION_OF_DUTIES"
    denied = [a for a in audit_rows("SQM_DENIED")
              if a[1] and a[1].get("reason")
              == "segregation_received_by"]
    assert denied, "segregation denial must be audited"
    r = start_iqc(client, tokens, batch, who="inspector01")
    assert r.status_code == 201, r.text
    assert r.json()["iqc_number"].startswith("IQC-")
    assert r.json()["verdict"] == "DRAFT"
    assert r.json()["inspection_mode"] == "NORMAL"


def test_store_and_admin_cannot_iqc_inspector_cannot_release(
        client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "RBAC2")
    r = client.post("/api/v1/sqm/iqc", headers=sh(store),
                    json={"batch_id": batch["id"]})
    assert r.status_code == 403, r.text  # Store cannot IQC
    r = start_iqc(client, tokens, batch, who="admin")
    assert r.status_code == 403, r.text  # Admin view-only
    # Inspector has no iqc:release; Admin neither.
    for who in ("inspector01", "admin"):
        r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                        headers=auth(tokens, who), json={})
        assert r.status_code == 403, (who, r.text)
    # Admin/Store can still view IQC + batches (sqm:read).
    assert client.get("/api/v1/sqm/iqc",
                      headers=auth(tokens, "admin")).status_code == 200
    assert client.get("/api/v1/sqm/iqc",
                      headers=sh(store)).status_code == 200


# ---------------- verdict computation ----------------

def test_accepted_then_release_partial_and_full(
        client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "ACC1")
    iqc = start_iqc(client, tokens, batch).json()
    assert put_results(client, tokens, iqc,
                       OK_RESULTS).status_code == 200
    r = submit(client, tokens, iqc)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "ACCEPTED"
    assert body["quarantine_id"] is None
    assert body["draft_scar_prompt"] is False
    assert body["batch_iqc_status"] == "ACCEPTED"
    # Re-submit replays, never re-decides.
    assert submit(client, tokens, iqc).json()["duplicate"] is True
    # Partial release by QE: 40 of 100 kg to floor.
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=auth(tokens, "qe01"), json={"qty": 40})
    assert r.status_code == 200, r.text
    assert r.json()["qty_available"] == 40
    assert r.json()["qty_quarantined"] == 60
    assert r.json()["iqc_status"] == "ACCEPTED"
    # Store may issue the accepted remainder (blueprint: ACCEPTED
    # ONLY); then lot is RELEASED.
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 200, r.text
    assert r.json()["qty_available"] == 100
    assert r.json()["qty_quarantined"] == 0
    assert r.json()["iqc_status"] == "RELEASED"
    assert audit_rows("BATCH_RELEASED")
    assert audit_rows("IQC_SUBMITTED")


def test_mandatory_ng_rejected_quarantine_scar_prompt(
        client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "REJ1",
                                  qty=250)
    iqc = start_iqc(client, tokens, batch).json()
    results = [{"check_label": "Colour match", "is_mandatory": True,
                "verdict": "NG", "remark": "shade off"}]
    assert put_results(client, tokens, iqc,
                       results).status_code == 200
    r = submit(client, tokens, iqc)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "REJECTED"
    assert body["draft_scar_prompt"] is True
    assert body["scar_id"] is None  # full SCAR is SQM-3
    assert body["quarantine_id"]
    assert any(x["code"] == "MANDATORY_CHECK_NG"
               for x in body["decision_reasons"])
    # Quarantine hold: full lot qty, lot trace, IQC_REJECT source.
    from app.database import SessionLocal
    from app import containment_models as cm
    db = SessionLocal()
    try:
        hold = db.get(cm.QuarantineRecord,
                      uuid.UUID(body["quarantine_id"]))
        assert hold.source_type == "IQC_REJECT"
        assert str(hold.material_batch_id) == batch["id"]
        assert float(hold.qty_initial) == 250
        assert float(hold.qty_remaining) == 250
        assert hold.batch_lot == batch["internal_lot_code"]
        assert hold.supplier_lot == batch["supplier_batch_no"]
        assert hold.status == "HOLD"
        assert hold.machine_id is None  # pre-production hold
        assert len(hold.movements) == 1
        assert hold.movements[0].movement_type == "HOLD_IN"
    finally:
        db.close()
    # Rejected lot can never be released — QE and Store both 409.
    for headers in (auth(tokens, "qe01"), sh(store)):
        r = client.post(
            f"/api/v1/sqm/batches/{batch['id']}/release",
            headers=headers, json={})
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == \
            "RAW_MATERIAL_NOT_APPROVED"
    assert audit_rows("BATCH_RELEASE_DENIED")


def test_numeric_out_of_spec_forced_ng_and_rejected_qty(
        client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "NUM1")
    iqc = start_iqc(client, tokens, batch).json()
    # Client claims OK but 11.2 > spec_max 10.5: server forces NG.
    r = put_results(client, tokens, iqc, [
        {"check_label": "Width", "is_mandatory": True,
         "spec_min": 9.5, "spec_max": 10.5, "unit": "mm",
         "measured_value": 11.2, "verdict": "OK"}])
    assert r.status_code == 200, r.text
    assert r.json()["results"][0]["verdict"] == "NG"
    assert submit(client, tokens, iqc).json()["verdict"] == "REJECTED"

    _s, _p, _g, batch2 = setup_lot(client, tokens, store, "NUM2")
    iqc2 = start_iqc(client, tokens, batch2).json()
    assert put_results(client, tokens, iqc2, OK_RESULTS,
                       rejected=2).status_code == 200
    body = submit(client, tokens, iqc2).json()
    assert body["verdict"] == "REJECTED"
    assert any(x["code"] == "SAMPLE_REJECTS"
               for x in body["decision_reasons"])


def test_non_mandatory_ng_on_hold_quarantine(client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "HOLD1")
    iqc = start_iqc(client, tokens, batch).json()
    results = OK_RESULTS + [
        {"check_label": "Label print quality", "is_mandatory": False,
         "verdict": "NG"}]
    assert put_results(client, tokens, iqc,
                       results).status_code == 200
    body = submit(client, tokens, iqc).json()
    assert body["verdict"] == "ON_HOLD"
    assert body["draft_scar_prompt"] is False
    assert body["quarantine_id"]
    from app.database import SessionLocal
    from app import containment_models as cm
    db = SessionLocal()
    try:
        hold = db.get(cm.QuarantineRecord,
                      uuid.UUID(body["quarantine_id"]))
        assert hold.source_type == "IQC_HOLD"
        assert float(hold.qty_remaining) == 100
    finally:
        db.close()
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 409


def test_tightened_coa_and_photo_mandatory(client, tokens, store):
    _s, _p, grn, batch = setup_lot(client, tokens, store, "TGT1",
                                   mode="TIGHTENED")
    iqc = start_iqc(client, tokens, batch).json()
    assert iqc["inspection_mode"] == "TIGHTENED"
    assert put_results(client, tokens, iqc,
                       OK_RESULTS).status_code == 200
    body = submit(client, tokens, iqc).json()
    assert body["verdict"] == "ON_HOLD"
    codes = {x["code"] for x in body["decision_reasons"]}
    assert {"COA_MISSING", "PHOTO_MISSING"} <= codes

    # With GRN COA + packaging photo, TIGHTENED accepts.
    _s, _p, _g, batch2 = setup_lot(client, tokens, store, "TGT2",
                                   mode="TIGHTENED", coa=True)
    iqc2 = start_iqc(client, tokens, batch2).json()
    assert put_results(client, tokens, iqc2,
                       OK_RESULTS).status_code == 200
    r = client.post(
        f"/api/v1/sqm/iqc/{iqc2['id']}/photos",
        headers=auth(tokens, "inspector01"),
        data={"kind": "PACKAGING"},
        files={"file": ("pack.png", io.BytesIO(PNG_1PX),
                        "image/png")})
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "PACKAGING"
    assert len(r.json()["sha256"]) == 64
    # Photo download is auth-gated + integrity checked.
    photo_id = r.json()["id"]
    r = client.get(f"/api/v1/sqm/iqc/{iqc2['id']}/photos/{photo_id}",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200
    assert client.get(
        f"/api/v1/sqm/iqc/{iqc2['id']}/photos/{photo_id}"
    ).status_code in (401, 403)
    # Fake image bytes are refused by upload_validation.
    r = client.post(
        f"/api/v1/sqm/iqc/{iqc2['id']}/photos",
        headers=auth(tokens, "inspector01"),
        data={"kind": "LABEL"},
        files={"file": ("x.png", io.BytesIO(b"not an image"),
                        "image/png")})
    assert r.status_code == 422, r.text
    assert submit(client, tokens, iqc2).json()["verdict"] == "ACCEPTED"


def test_skip_lot_doc_check_traceable(client, tokens, store):
    # No COA -> ON_HOLD even in SKIP_LOT (doc check still applies).
    _s, _p, _g, batch = setup_lot(client, tokens, store, "SKP1",
                                  mode="SKIP_LOT")
    iqc = start_iqc(client, tokens, batch).json()
    body = submit(client, tokens, iqc).json()
    assert body["verdict"] == "ON_HOLD"
    assert any(x["code"] == "COA_MISSING"
               for x in body["decision_reasons"])
    # With COA, doc-only SKIP_LOT accepts and stays traceable.
    _s, _p, _g, batch2 = setup_lot(client, tokens, store, "SKP2",
                                   mode="SKIP_LOT", coa=True)
    iqc2 = start_iqc(client, tokens, batch2).json()
    body2 = submit(client, tokens, iqc2).json()
    assert body2["verdict"] == "ACCEPTED"
    assert body2["inspection_mode"] == "SKIP_LOT"
    detail = client.get(f"/api/v1/sqm/iqc/{iqc2['id']}",
                        headers=auth(tokens, "admin")).json()
    assert detail["iqc_number"] == body2["iqc_number"]
    assert detail["coa_present"] is True


def test_expired_lot_rejected_and_release_409(client, tokens, store):
    _s, _p, _g, batch = setup_lot(
        client, tokens, store, "EXP1",
        expiry=date.today() - timedelta(days=1))
    iqc = start_iqc(client, tokens, batch).json()
    assert put_results(client, tokens, iqc,
                       OK_RESULTS).status_code == 200
    body = submit(client, tokens, iqc).json()
    assert body["verdict"] == "REJECTED"
    assert any(x["code"] == "MATERIAL_EXPIRED"
               for x in body["decision_reasons"])
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RAW_MATERIAL_EXPIRED"


def test_pending_lot_release_409_and_list_filters(
        client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "PEN1")
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RAW_MATERIAL_NOT_APPROVED"
    r = client.get("/api/v1/sqm/batches?bucket=pending&page_size=200",
                   headers=auth(tokens, "qe01"))
    assert batch["id"] in {b["id"] for b in r.json()["data"]}
    r = client.get(
        f"/api/v1/sqm/batches?search={batch['internal_lot_code']}",
        headers=auth(tokens, "qe01"))
    assert [b["id"] for b in r.json()["data"]] == [batch["id"]]
    assert r.json()["data"][0]["inspection_mode"] == "NORMAL"
    r = client.get("/api/v1/sqm/iqc?verdict=REJECTED&page_size=200",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200
    assert all(i["verdict"] == "REJECTED" for i in r.json()["data"])


def test_iqc_create_idempotent_and_owner_only(client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "IDM1")
    event = f"iqc-{uuid.uuid4()}"
    r1 = start_iqc(client, tokens, batch, client_event_id=event)
    r2 = start_iqc(client, tokens, batch, client_event_id=event)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    # Another inspector cannot record results on someone else's IQC.
    r = put_results(client, tokens, r1.json(), OK_RESULTS, who="qe01")
    assert r.status_code == 403, r.text
    # Scan-by-lot-code create path resolves the same draft.
    r = client.post("/api/v1/sqm/iqc",
                    headers=auth(tokens, "inspector01"),
                    json={"internal_lot_code":
                          batch["internal_lot_code"]})
    assert r.status_code == 200
    assert r.json()["id"] == r1.json()["id"]


# ---------------- release gate + FPA link ----------------

def _machine(client, tokens):
    r = client.get("/api/v1/machines?page_size=200",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    rows = r.json()["data"] if isinstance(r.json(), dict) else r.json()
    assert rows, "seeded machines expected"
    return rows[0]


def test_release_gate_raw_material_block_audited(
        client, tokens, store):
    _s, part, _g, batch = setup_lot(client, tokens, store, "GATE2")
    machine = _machine(client, tokens)
    # Pending lot blocks the gate with the raw-material code.
    r = client.get(
        f"/api/v1/machines/{machine['id']}/release-gate"
        f"?part_id={part['id']}&material_batch_id={batch['id']}",
        headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_release"] is False
    assert body["state"] == "BLOCKED"
    assert any(x["code"] == "RAW_MATERIAL_NOT_APPROVED"
               for x in body["blocking_reasons"])
    assert body["internal_lot_code"] == batch["internal_lot_code"]
    # Release-check: 409 + audited.
    r = client.post(
        f"/api/v1/machines/{machine['id']}/release-check",
        headers=auth(tokens, "qe01"),
        json={"part_id": part["id"],
              "material_batch_id": batch["id"]})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "PRODUCTION_RELEASE_BLOCKED"
    gate = r.json()["error"]["details"]["release_gate"]
    assert any(x["code"] == "RAW_MATERIAL_NOT_APPROVED"
               for x in gate["blocking_reasons"])
    assert audit_rows("PRODUCTION_RELEASE_BLOCKED")


def test_release_gate_expired_lot_code(client, tokens, store):
    _s, part, _g, batch = setup_lot(
        client, tokens, store, "GATE3",
        expiry=date.today() - timedelta(days=2))
    machine = _machine(client, tokens)
    r = client.get(
        f"/api/v1/machines/{machine['id']}/release-gate"
        f"?part_id={part['id']}&material_batch_id={batch['id']}",
        headers=auth(tokens, "qe01"))
    codes = {x["code"] for x in r.json()["blocking_reasons"]}
    assert "RAW_MATERIAL_EXPIRED" in codes


def test_fpa_create_blocks_unapproved_lot(client, tokens, store):
    _s, part, _g, batch = setup_lot(client, tokens, store, "FPA2")
    machine = _machine(client, tokens)
    # Part revision for the lot's part.
    revisions = part.get("revisions") or []
    if not revisions:
        r = client.post(f"/api/v1/parts/{part['id']}/revisions",
                        headers=auth(tokens, "admin"),
                        json={"revision_code": "A"})
        assert r.status_code in (200, 201), r.text
        revisions = r.json().get("revisions") or []
    if not revisions:
        pytest.skip("part has no revision in seed shape")
    r = client.post("/api/v1/inspections",
                    headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": revisions[0]["id"],
                          "material_batch_id": batch["id"]})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "RAW_MATERIAL_NOT_APPROVED"
    assert audit_rows("RAW_MATERIAL_BLOCKED")


# ---------------- TV ----------------

def test_tv_iqc_counts_pii_vendor_free(client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "TV2")
    r = client.get("/api/v1/dashboard/shop-floor/public")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body["iqc_pending_count"], int)
    assert body["iqc_pending_count"] >= 1
    assert isinstance(body["iqc_rejected_today"], int)
    text = r.text
    # No vendor name/code, lot code, supplier batch, PO or person.
    assert "IQC Vendor TV2" not in text
    assert batch["internal_lot_code"] not in text
    assert batch["supplier_batch_no"] not in text
    assert "PO-TEST-1" not in text
    assert "store01" not in text and "inspector01" not in text
