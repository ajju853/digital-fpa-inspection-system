"""Slice B live-E2E regressions (main 4a9a579): SQM supplier/ASL/GRN/
COA/IQC/quarantine/SCAR/scorecard + containment/NCR/CAPA cross-gates.

Confirmed on a live uvicorn server against a temp DB:
- a manual containment hold naming the lot (supplier/internal code,
  no material_batch_id) did not block SQM batch release;
- ASL suspended / supplier soft-deleted after IQC ACCEPTED did not
  block batch release or the raw-material gate;
- partial batch release had no idempotency identity, so an offline
  retry double-issued quantity;
- GRN accepted a future mfg_date and fractional PCS/NOS quantities;
- SCAR issue ignored an iqc_id/batch_id mismatch and accepted a
  past supplier-response due date; the logged supplier response
  could be overwritten/backdated, flipping on-time history;
- repeat-defect counting used batch created_at, so a lot received
  long ago but rejected today did not count as a repeat;
- CAPA complete replay returned success to a non-owner who knew
  the client_event_id;
- a containment hold could be linked to a CLOSED NCR.
Synthetic data only; temp DB via conftest.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier, grn_body,
                                   make_part, make_supplier)
from tests.test_sqm_phase2_iqc import (OK_RESULTS, put_results, setup_lot,
                                       sh, start_iqc, submit)


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def accept_lot(client, tokens, batch):
    iqc = start_iqc(client, tokens, batch).json()
    assert put_results(client, tokens, iqc, OK_RESULTS).status_code == 200
    r = submit(client, tokens, iqc)
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "ACCEPTED", r.text
    return r.json()


def reject_lot(client, tokens, batch, label="Width"):
    iqc = start_iqc(client, tokens, batch).json()
    results = [{"check_label": label, "is_mandatory": True,
                "verdict": "NG"}]
    assert put_results(client, tokens, iqc, results,
                       rejected=2).status_code == 200
    r = submit(client, tokens, iqc)
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "REJECTED", r.text
    return r.json()


def release(client, tokens, batch, who="qe01", **body):
    return client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                       headers=auth(tokens, who), json=body or None)


def machine_id(client, tokens):
    r = client.get("/api/v1/machines", headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    return r.json()["data"][0]["id"]


def test_manual_hold_by_lot_codes_blocks_batch_release(
        client, tokens, store):
    _sup, part, _grn, batch = setup_lot(client, tokens, store, "SB1")
    accept_lot(client, tokens, batch)
    hold = client.post("/api/v1/containment",
                       headers=auth(tokens, "qe01"), json={
                           "client_event_id": f"sb-hold-{uuid.uuid4()}",
                           "machine_id": machine_id(client, tokens),
                           "part_id": part["id"],
                           "batch_lot": batch["supplier_batch_no"],
                           "material_lot": batch["internal_lot_code"],
                           "supplier_lot": batch["supplier_batch_no"],
                           "qty_initial": 100, "qty_unit": "KG",
                           "current_location": "Quarantine cage",
                           "reason": "Suspect lot manual hold"})
    assert hold.status_code == 201, hold.text
    assert hold.json()["material_batch_id"] is None
    r = release(client, tokens, batch, qty=10)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "QUARANTINE_HOLD_OPEN"
    from app.database import SessionLocal
    from app.sqm_service import raw_material_reasons
    db = SessionLocal()
    try:
        _b, reasons = raw_material_reasons(db, uuid.UUID(batch["id"]))
    finally:
        db.close()
    assert any(x["code"] == "QUARANTINE_HOLD_OPEN" for x in reasons)


def test_asl_suspended_after_accept_blocks_release(
        client, tokens, store):
    supplier, part, _grn, batch = setup_lot(
        client, tokens, store, "SB2")
    accept_lot(client, tokens, batch)
    mats = client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qe01")).json()["data"]
    r = client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/"
        f"{mats[0]['id']}", headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert r.json()["approval_status"] == "SUSPENDED"
    r = release(client, tokens, batch, qty=10)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "ASL_NOT_APPROVED"


def test_supplier_deleted_after_accept_blocks_release(
        client, tokens, store):
    supplier, _part, _grn, batch = setup_lot(
        client, tokens, store, "SB3")
    accept_lot(client, tokens, batch)
    r = client.delete(f"/api/v1/sqm/suppliers/{supplier['id']}",
                      headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    r = release(client, tokens, batch, qty=10)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "SUPPLIER_NOT_APPROVED"


def test_partial_release_client_event_replay_no_double_issue(
        client, tokens, store):
    _sup, _part, _grn, batch = setup_lot(client, tokens, store, "SB4")
    accept_lot(client, tokens, batch)
    body = {"qty": 10, "client_event_id": "sb-release-1",
            "remarks": "issue to line"}
    r1 = release(client, tokens, batch, **body)
    assert r1.status_code == 200, r1.text
    assert r1.json()["qty_available"] == 10
    r2 = release(client, tokens, batch, **body)
    assert r2.status_code == 200, r2.text
    assert r2.json()["qty_available"] == 10, r2.text
    assert r2.json().get("duplicate") is True
    r3 = release(client, tokens, batch, qty=5,
                 client_event_id="sb-release-1")
    assert r3.status_code == 409, r3.text
    r4 = release(client, tokens, batch, qty=10,
                 client_event_id="sb-release-2")
    assert r4.status_code == 200, r4.text
    assert r4.json()["qty_available"] == 20


def test_grn_future_mfg_and_fractional_pcs_rejected(
        client, tokens, store):
    part = make_part(client, tokens, "SB5")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "SB5 Vendor"))
    assert add_asl(client, tokens, supplier, part,
                   approval_status="APPROVED",
                   inspection_mode="NORMAL").status_code == 201
    body = grn_body(supplier, part)
    body["lines"][0]["mfg_date"] = "2099-01-01"
    body["lines"][0]["expiry_date"] = "2099-12-31"
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 422, r.text
    body = grn_body(supplier, part, qty=10.5)
    body["lines"][0]["unit"] = "PCS"
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 422, r.text
    body = grn_body(supplier, part, qty=10.5)
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 201, r.text


def test_scar_mismatch_past_due_and_response_overwrite(
        client, tokens, store):
    _s1, _p1, _g1, batch1 = setup_lot(client, tokens, store, "SB6A")
    rej1 = reject_lot(client, tokens, batch1)
    _s2, _p2, _g2, batch2 = setup_lot(client, tokens, store, "SB6B")
    reject_lot(client, tokens, batch2)
    r = client.post("/api/v1/sqm/scars", headers=auth(tokens, "qe01"),
                    json={"iqc_id": rej1["id"],
                          "batch_id": batch2["id"],
                          "client_event_id": f"sb-scar-{uuid.uuid4()}"})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/sqm/scars", headers=auth(tokens, "qe01"),
                    json={"iqc_id": rej1["id"],
                          "client_event_id": f"sb-scar-{uuid.uuid4()}",
                          "supplier_response_due_at": "2020-01-01"})
    assert r.status_code == 422, r.text
    scar = client.post(
        "/api/v1/sqm/scars", headers=auth(tokens, "qe01"),
        json={"iqc_id": rej1["id"],
              "client_event_id": f"sb-scar-{uuid.uuid4()}"})
    assert scar.status_code == 201, scar.text
    scar = scar.json()
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"summary": "first supplier reply"})
    assert r.status_code == 200, r.text
    first_at = r.json()["supplier_response_received_at"]
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qm01"),
        json={"summary": "rewritten reply",
              "received_at": scar["created_at"]})
    assert r.status_code == 409, r.text
    got = client.get(f"/api/v1/sqm/scars/{scar['id']}",
                     headers=auth(tokens, "qe01")).json()
    assert got["supplier_response_summary"] == "first supplier reply"
    assert got["supplier_response_received_at"] == first_at


def test_scar_repeat_counts_decided_at_not_batch_created(
        client, tokens, store):
    supplier, part, _g, batch1 = setup_lot(
        client, tokens, store, "SB7")
    reject_lot(client, tokens, batch1)
    from app.database import SessionLocal
    from app import sqm_models as sm
    db = SessionLocal()
    try:
        row = db.get(sm.MaterialBatch, uuid.UUID(batch1["id"]))
        row.created_at = datetime.now(timezone.utc) - timedelta(
            days=400)
        db.commit()
    finally:
        db.close()
    body = grn_body(supplier, part)
    body["lines"][0]["supplier_batch_no"] = "SB7-SECOND"
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 201, r.text
    batch2 = r.json()["batches"][0]
    rej2 = reject_lot(client, tokens, batch2)
    r = client.post("/api/v1/sqm/scars", headers=auth(tokens, "qe01"),
                    json={"iqc_id": rej2["id"],
                          "discipline": "QUICK_CAPA",
                          "client_event_id": f"sb-scar-{uuid.uuid4()}"})
    assert r.status_code == 409, r.text


def test_capa_complete_replay_non_owner_forbidden(
        client, tokens, store):
    _sup, part, _grn, _batch = setup_lot(client, tokens, store, "SB8")
    ncr = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                      json={"client_event_id": f"sb-ncr-{uuid.uuid4()}",
                            "machine_id": machine_id(client, tokens),
                            "part_id": part["id"], "severity": "MINOR",
                            "problem_statement": "slice B probe"})
    assert ncr.status_code == 201, ncr.text
    ncr = ncr.json()
    assignees = client.get("/api/v1/ncr/assignees",
                           headers=auth(tokens, "qe01")).json()["data"]
    inspector = next(u for u in assignees
                     if u["username"] == "inspector01")
    act = client.post(f"/api/v1/ncr/{ncr['id']}/actions",
                      headers=auth(tokens, "qe01"),
                      json={"action_type": "CORRECTION",
                            "description": "fix it",
                            "owner_id": inspector["id"]})
    assert act.status_code == 201, act.text
    act = act.json()
    r = client.post(f"/api/v1/ncr/actions/{act['id']}/complete",
                    headers=auth(tokens, "inspector01"),
                    json={"completion_note": "done",
                          "client_event_id": "sb-capa-1"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/ncr/actions/{act['id']}/complete",
                    headers=auth(tokens, "qe01"),
                    json={"completion_note": "done",
                          "client_event_id": "sb-capa-1"})
    assert r.status_code == 403, r.text
    r = client.post(f"/api/v1/ncr/actions/{act['id']}/complete",
                    headers=auth(tokens, "inspector01"),
                    json={"completion_note": "done",
                          "client_event_id": "sb-capa-1"})
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is True


def test_containment_hold_cannot_link_closed_ncr(
        client, tokens, store):
    _sup, part, _grn, _batch = setup_lot(client, tokens, store, "SB9")
    mid = machine_id(client, tokens)
    ncr = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                      json={"client_event_id": f"sb-ncr-{uuid.uuid4()}",
                            "machine_id": mid, "part_id": part["id"],
                            "severity": "MINOR",
                            "problem_statement": "to be closed"})
    assert ncr.status_code == 201, ncr.text
    ncr = ncr.json()
    assignees = client.get("/api/v1/ncr/assignees",
                           headers=auth(tokens, "qe01")).json()["data"]
    inspector = next(u for u in assignees
                     if u["username"] == "inspector01")
    act = client.post(f"/api/v1/ncr/{ncr['id']}/actions",
                      headers=auth(tokens, "qe01"),
                      json={"action_type": "CORRECTION",
                            "description": "fix",
                            "owner_id": inspector["id"]}).json()
    assert client.post(
        f"/api/v1/ncr/actions/{act['id']}/complete",
        headers=auth(tokens, "inspector01"),
        json={"completion_note": "done"}).status_code == 200
    assert client.post(f"/api/v1/ncr/actions/{act['id']}/verify",
                       headers=auth(tokens, "qm01"),
                       json={"outcome": "VERIFIED"}).status_code == 200
    closed = client.post(f"/api/v1/ncr/{ncr['id']}/close",
                         headers=auth(tokens, "qm01"),
                         json={"closure_note": "done"})
    assert closed.status_code == 200, closed.text
    hold = client.post("/api/v1/containment",
                       headers=auth(tokens, "qe01"), json={
                           "client_event_id": f"sb-hold-{uuid.uuid4()}",
                           "ncr_id": ncr["id"], "machine_id": mid,
                           "part_id": part["id"],
                           "batch_lot": "SB9-LOT", "qty_initial": 5,
                           "qty_unit": "PCS",
                           "current_location": "Cage",
                           "reason": "link to closed NCR"})
    assert hold.status_code == 409, hold.text
