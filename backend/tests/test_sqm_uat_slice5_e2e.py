"""Slice 5 UAT: Store Receiver + SQM end-to-end (sandbox DB only).

One continuous chain through the real API with distinct role
logins: QM approves supplier/ASL -> Store Receiver GRN (lot QR
label) -> receiver/inspector segregation -> IQC accept + Store
release -> IQC reject (quarantine + SCAR) -> supplier response +
verified correction + 3 clean lots -> QM SCAR close -> scorecard
(No Data for a zero-lot supplier, real score after min lots) ->
genealogy by internal lot and supplier batch. Synthetic data;
conftest points DATABASE_URL at a throwaway tmp DB, never
backend/fpa.db.
"""
import uuid

import pytest

from tests.conftest import auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier,
                                   make_part, make_supplier)
from tests.test_sqm_phase3_scorecard_scar import verified_action


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def setup_supplier(client, tokens, suffix):
    part = make_part(client, tokens, suffix)
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens,
                                      f"UAT5 Vendor {suffix}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED",
                inspection_mode="NORMAL")
    assert r.status_code == 201, r.text
    return supplier, part


def receive(client, headers, supplier, part, batch_no, **line):
    body = {"client_event_id": f"uat5-{uuid.uuid4()}",
            "supplier_id": supplier["id"],
            "lines": [{"part_id": part["id"],
                       "material_category": "RAW_MATERIAL",
                       "supplier_batch_no": batch_no,
                       "qty_received": 100, "unit": "NOS",
                       **line}]}
    r = client.post("/api/v1/sqm/grn", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json(), body


def decide(client, tokens, batch, ok=True):
    r = client.post("/api/v1/sqm/iqc",
                    headers=auth(tokens, "inspector01"),
                    json={"batch_id": batch["id"], "sample_qty": 10})
    assert r.status_code == 201, r.text
    iqc = r.json()
    rows = [{"check_label": label, "is_mandatory": True,
             "verdict": "OK" if ok else "NG"}
            for label in ("Packaging intact / no damage",
                          "Label & supplier batch match GRN",
                          "COA verified against specification",
                          "Visual / dimensional sample check")]
    r = client.put(f"/api/v1/sqm/iqc/{iqc['id']}/results",
                   headers=auth(tokens, "inspector01"),
                   json={"results": rows, "sample_qty": 10,
                         "inspected_qty": 10,
                         "rejected_qty": 0 if ok else 2})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200, r.text
    return r.json()


def test_store_receiver_sqm_full_chain(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "U5A")
    nodata, _ = setup_supplier(client, tokens, "U5B")

    # Scorecard No Data: zero lots -> nulls, never a fake score.
    r = client.get(f"/api/v1/sqm/suppliers/{nodata['id']}/scorecard",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["decided_lots"] == 0
    assert card["composite_score"] is None
    assert card["acceptance_rate"] is None
    assert card["tier"] == "UNRATED"
    assert card["score_label"] == "No Data"

    # Store Receiver GRN: lot PENDING_IQC, fully quarantined,
    # supplier_status exposed for app/web pre-submit warnings.
    grn, body = receive(client, sh(store), supplier, part,
                        "U5-BATCH-OK", expiry_date="2099-01-01")
    lot = grn["batches"][0]
    assert lot["internal_lot_code"].startswith("MAT-")
    assert lot["iqc_status"] == "PENDING_IQC"
    assert lot["qty_quarantined"] == 100
    assert lot["qty_available"] == 0
    assert lot["supplier_status"] == "APPROVED"
    assert lot["received_by"] == store["user"]["id"]

    # Idempotent replay: same client_event_id, same GRN, no dup lot.
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is True
    assert r.json()["grn_number"] == grn["grn_number"]

    # Lot QR label PDF carries the MAT code the mobile scanner parses.
    r = client.get(f"/api/v1/sqm/batches/{lot['id']}/label-pdf",
                   headers=sh(store))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert lot["internal_lot_code"].encode() in r.content

    # Segregation: Store cannot inspect; Inspector cannot receive;
    # QE cannot inspect a lot QE received.
    r = client.post("/api/v1/sqm/iqc", headers=sh(store),
                    json={"batch_id": lot["id"]})
    assert r.status_code == 403, r.text
    r = client.post("/api/v1/sqm/grn",
                    headers=auth(tokens, "inspector01"), json=body)
    assert r.status_code == 403, r.text
    qe_grn, _ = receive(client, auth(tokens, "qe01"), supplier,
                        part, "U5-BATCH-QE")
    r = client.post(
        "/api/v1/sqm/iqc", headers=auth(tokens, "qe01"),
        json={"batch_id": qe_grn["batches"][0]["id"]})
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "SEGREGATION_OF_DUTIES"

    # IQC accept by Inspector; only Store/QE/QM release, once.
    decided = decide(client, tokens, lot, ok=True)
    assert decided["verdict"] == "ACCEPTED"
    r = client.post(f"/api/v1/sqm/batches/{lot['id']}/release",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 403, r.text
    r = client.post(f"/api/v1/sqm/batches/{lot['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 200, r.text
    assert r.json()["iqc_status"] == "RELEASED"
    r = client.post(f"/api/v1/sqm/batches/{lot['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 409, r.text

    # IQC reject: quarantine + draft-SCAR prompt; release refused.
    rej_grn, _ = receive(client, sh(store), supplier, part,
                         "U5-BATCH-REJ")
    rej_lot = rej_grn["batches"][0]
    rejected = decide(client, tokens, rej_lot, ok=False)
    assert rejected["verdict"] == "REJECTED"
    assert rejected["quarantine_id"]
    assert rejected["draft_scar_prompt"] is True
    r = client.post(f"/api/v1/sqm/batches/{rej_lot['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 409, r.text

    # SCAR: QE issues, early QM close blocked, response + verified
    # correction + monitoring + 3 clean lots -> PASS -> QM closes;
    # QE can never close.
    r = client.post("/api/v1/sqm/scars",
                    headers=auth(tokens, "qe01"),
                    json={"iqc_id": rejected["id"],
                          "client_event_id": f"uat5-{uuid.uuid4()}"})
    assert r.status_code == 201, r.text
    scar = r.json()
    r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                    headers=auth(tokens, "qm01"),
                    json={"closure_note": "too early"})
    assert r.status_code == 409, r.text
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"supplier_response_summary":
              "Die wear; replaced, SPC added."})
    assert r.status_code == 200, r.text
    verified_action(client, tokens, scar)
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/effectiveness/monitoring",
        headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["effectiveness_status"] == "MONITORING"
    for i in range(3):
        clean_grn, _ = receive(client, sh(store), supplier, part,
                               f"U5-CLEAN-{i}")
        clean = decide(client, tokens, clean_grn["batches"][0],
                       ok=True)
        assert clean["verdict"] == "ACCEPTED"
    r = client.get(f"/api/v1/sqm/scars/{scar['id']}",
                   headers=auth(tokens, "qe01"))
    assert r.json()["effectiveness_status"] == "PASS"
    assert r.json()["effectiveness_clean_lots_count"] == 3
    r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                    headers=auth(tokens, "qe01"),
                    json={"closure_note": "qe cannot close"})
    assert r.status_code == 403, r.text
    r = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                    headers=auth(tokens, "qm01"),
                    json={"closure_note": "3 clean lots verified"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED"

    # Scorecard after >= min lots: real computed score (4 accepted
    # + 1 rejected decided; QE-received lot still pending).
    r = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}/scorecard",
                   headers=auth(tokens, "qe01"))
    card = r.json()
    assert card["decided_lots"] == 5
    assert card["accepted_lots"] == 4
    assert card["rejected_lots"] == 1
    assert card["acceptance_rate"] == 80.0
    assert card["composite_score"] is not None
    assert card["score_label"] != "No Data"

    # Genealogy: internal lot, supplier batch (case-insensitive),
    # unknown -> 404; rejected tree carries quarantine + SCAR.
    for query in (rej_lot["internal_lot_code"], "u5-batch-rej"):
        r = client.get("/api/v1/sqm/traceability", headers=sh(store),
                       params={"batch_no": query})
        assert r.status_code == 200, r.text
        tree = r.json()["trees"][0]
        assert tree["batch"]["internal_lot_code"] == \
            rej_lot["internal_lot_code"]
        assert tree["supplier"]["id"] == supplier["id"]
        assert len(tree["quarantine"]) == 1
        # SCAR read scope: Store gets SCARs redacted (see QE below).
        assert tree["scars"] == []
        assert r.json()["impact"]["open_scars"] is None
        assert r.json()["impact"]["open_holds"] == 1
    r = client.get("/api/v1/sqm/traceability",
                   headers=auth(tokens, "qe01"),
                   params={"batch_no": rej_lot["internal_lot_code"]})
    assert r.status_code == 200, r.text
    tree = r.json()["trees"][0]
    assert len(tree["quarantine"]) == 1
    assert len(tree["scars"]) == 1
    assert r.json()["impact"]["open_holds"] == 1
    r = client.get("/api/v1/sqm/traceability", headers=sh(store),
                   params={"batch_no": "U5-NOPE-404"})
    assert r.status_code == 404, r.text


def test_expired_and_blocked_supplier_lots_never_accept(
        client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "U5C")
    grn, _ = receive(client, sh(store), supplier, part,
                     "U5-EXPIRED", expiry_date="2020-01-01")
    lot = grn["batches"][0]
    assert lot["expired"] is True
    decided = decide(client, tokens, lot, ok=True)
    assert decided["verdict"] == "REJECTED"
    assert any(reason["code"] == "MATERIAL_EXPIRED"
               for reason in decided["decision_reasons"])

    # Supplier blocked after GRN: IQC holds, never accepts, and
    # the batch payload says so for app/web warnings.
    grn, _ = receive(client, sh(store), supplier, part,
                     "U5-BLOCKED-AFTER")
    lot = grn["batches"][0]
    detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                        headers=auth(tokens, "qm01")).json()
    r = client.post(f"/api/v1/sqm/suppliers/{supplier['id']}/status",
                    headers=auth(tokens, "qm01"),
                    json={"approval_status": "BLOCKED",
                          "remarks": "UAT5 block",
                          "version": detail["version"]})
    assert r.status_code == 200, r.text
    r = client.get(f"/api/v1/sqm/batches/{lot['id']}",
                   headers=sh(store))
    assert r.json()["supplier_status"] == "BLOCKED"
    decided = decide(client, tokens, lot, ok=True)
    assert decided["verdict"] == "ON_HOLD"
    assert any(reason["code"] == "SUPPLIER_NOT_APPROVED"
               for reason in decided["decision_reasons"])
    # New GRN from a blocked supplier is refused outright.
    body = {"client_event_id": f"uat5-{uuid.uuid4()}",
            "supplier_id": supplier["id"],
            "lines": [{"part_id": part["id"],
                       "material_category": "RAW_MATERIAL",
                       "supplier_batch_no": "U5-BLOCKED-NEW",
                       "qty_received": 10, "unit": "NOS"}]}
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "SUPPLIER_BLOCKED"
