"""Slice B full-chain E2E (AI branch tree): supplier -> GRN -> IQC
-> batch release -> FPA NG -> containment -> NCR -> release gate,
plus patrol/changeover, scorecard/reports/genealogy and
negative/RBAC probes. Temp DB via conftest only.

Regression confirmed live: a containment hold / NCR created from an
FPA inspection that consumed a released material lot carried
material_batch_id=None, and genealogy matched holds only by
material_batch_id — so traceability showed quarantine=[] /
open_holds=0 for a lot with an open hold (recall undercount).
Manual holds naming the lot by code were likewise invisible.
"""
import uuid

import pytest

from tests.conftest import (attach_barcode_photos,
                            attach_checkpoint_photo, auth,
                            fill_unset_checkpoints, login)
from tests.test_sqm_phase1 import (add_asl, approve_supplier,
                                   make_supplier)
from tests.test_sqm_uat_slice5_e2e import decide, receive, sh


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def test_supplier_to_gate_chain_and_genealogy(client, tokens, store):
    sfx = uuid.uuid4().hex[:6].upper()
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"SLB-{sfx}",
                          "name": "SliceB part", "revision_code": "A"})
    assert r.status_code == 201, r.text
    part = r.json()
    rev_id = part["revisions"][0]["id"]
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens,
                                      f"SLB Vendor {sfx}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode="NORMAL")
    assert r.status_code == 201, r.text

    grn, _body = receive(client, sh(store), supplier, part,
                         f"SLB-BATCH-{sfx}", expiry_date="2099-01-01")
    lot = grn["batches"][0]
    decided = decide(client, tokens, lot, ok=True)
    assert decided["verdict"] == "ACCEPTED"
    r = client.post(f"/api/v1/sqm/batches/{lot['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 200, r.text
    assert r.json()["iqc_status"] == "RELEASED"

    machines = client.get(
        "/api/v1/machines?page_size=200",
        headers=auth(tokens, "admin")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-01")
    r = client.post("/api/v1/inspections",
                    headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": rev_id,
                          "batch_lot": lot["internal_lot_code"],
                          "material_batch_id": lot["id"]})
    assert r.status_code == 201, r.text
    insp = r.json()
    assert insp["material_batch_id"] == lot["id"]
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "inspector01")).json()
    gid = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": gid,
                           "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [
                       {"barcode_type": t, "value": f"{t}-{sfx}"}
                       for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                       "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    cp0 = insp["checkpoints"][0]
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, "inspector01"),
                   json={"results": [{
                       "checkpoint_id": cp0["checkpoint_id"],
                       "result_value": "NG", "remark": "flash defect"}],
                       "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = fill_unset_checkpoints(client, auth(tokens, "inspector01"),
                                 insp["id"], r.json()["version"])
    attach_barcode_photos(client, auth(tokens, "inspector01"),
                          insp["id"])
    attach_checkpoint_photo(client, auth(tokens, "inspector01"),
                            insp["id"], cp0["checkpoint_id"])
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers=auth(tokens, "inspector01"),
                    json={"expected_version": ver})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REJECTED", r.json()

    # Containment + NCR inherit the material lot from the inspection.
    r = client.post("/api/v1/containment",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"slb-{uuid.uuid4().hex}",
                        "inspection_id": insp["id"], "qty_initial": 40,
                        "qty_unit": "PCS",
                        "current_location": "Red Cage SLB",
                        "reason": "NG FPA lot"})
    assert r.status_code == 201, r.text
    hold = r.json()
    assert hold["material_batch_id"] == lot["id"], hold
    r = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"), json={
        "client_event_id": f"slb-{uuid.uuid4().hex}",
        "machine_id": machine["id"], "part_id": part["id"],
        "part_revision_id": rev_id, "severity": "MAJOR",
        "problem_statement": "Flash NG sliceB",
        "inspection_id": insp["id"], "quarantine_id": hold["id"]})
    assert r.status_code == 201, r.text
    ncr = r.json()
    assert ncr["material_batch_id"] == lot["id"], ncr

    # Genealogy sees the open hold (was quarantine=[]/open_holds=0).
    tr = client.get("/api/v1/sqm/traceability",
                    headers=auth(tokens, "qe01"),
                    params={"batch_no": lot["internal_lot_code"]})
    assert tr.status_code == 200, tr.text
    tree = tr.json()["trees"][0]
    assert [h["id"] for h in tree["quarantine"]] == [hold["id"]]
    assert tree["impact"]["open_holds"] == 1
    assert tr.json()["impact"]["open_holds"] == 1
    assert tree["impact"]["fpa_inspections"] == 1

    # Manual hold naming a second lot only by code is also visible.
    grn2, _ = receive(client, sh(store), supplier, part,
                      f"SLB-BATCH2-{sfx}", expiry_date="2099-01-01")
    lot2 = grn2["batches"][0]
    r = client.post("/api/v1/containment",
                    headers=auth(tokens, "qe01"), json={
                        "client_event_id": f"slb-{uuid.uuid4().hex}",
                        "machine_id": machine["id"],
                        "part_id": part["id"],
                        "batch_lot": lot2["supplier_batch_no"],
                        "material_lot": lot2["internal_lot_code"],
                        "qty_initial": 10, "qty_unit": "PCS",
                        "current_location": "Red Cage SLB",
                        "reason": "Suspect lot manual hold"})
    assert r.status_code == 201, r.text
    assert r.json()["material_batch_id"] is None
    tr = client.get("/api/v1/sqm/traceability",
                    headers=auth(tokens, "qe01"),
                    params={"batch_no": lot2["internal_lot_code"]})
    tree = tr.json()["trees"][0]
    assert [h["id"] for h in tree["quarantine"]] == [r.json()["id"]]
    assert tree["impact"]["open_holds"] == 1

    # Release gate blocks; release-check RBAC + full-key discipline.
    gate = client.get(
        f"/api/v1/machines/{machine['id']}/release-gate",
        headers=auth(tokens, "qe01"),
        params={"part_id": part["id"], "part_revision_id": rev_id,
                "batch_lot": lot["internal_lot_code"]})
    assert gate.status_code == 200, gate.text
    assert gate.json()["can_release"] is False, gate.json()
    assert gate.json()["blocking_reasons"]
    for who in ("inspector01", "admin"):
        r = client.post(
            f"/api/v1/machines/{machine['id']}/release-check",
            headers=auth(tokens, who),
            json={"part_id": part["id"], "part_revision_id": rev_id,
                  "batch_lot": lot["internal_lot_code"]})
        assert r.status_code == 403, (who, r.text)
    r = client.post(f"/api/v1/machines/{machine['id']}/release-check",
                    headers=auth(tokens, "qe01"),
                    json={"part_id": part["id"],
                          "part_revision_id": rev_id,
                          "batch_lot": lot["internal_lot_code"]})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "PRODUCTION_RELEASE_BLOCKED"

    # Patrol board + open changeover also blocks the gate.
    assert client.get("/api/v1/patrol/board",
                      headers=auth(tokens, "qe01")).status_code == 200
    r = client.post("/api/v1/changeovers",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"slb-{uuid.uuid4().hex}",
                        "machine_id": machine["id"],
                        "to_part_id": part["id"],
                        "to_part_rev_id": rev_id})
    assert r.status_code == 201, r.text
    co = r.json()
    gate = client.get(
        f"/api/v1/machines/{machine['id']}/release-gate",
        headers=auth(tokens, "qe01"),
        params={"part_id": part["id"]}).json()
    assert gate["can_release"] is False

    # Scorecard + S1-S4 reports respond with real decided-lot data.
    card = client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/scorecard",
        headers=auth(tokens, "qe01"))
    assert card.status_code == 200, card.text
    assert card.json()["decided_lots"] >= 1
    for code in ("S1", "S2", "S3", "S4"):
        r = client.get(f"/api/v1/sqm/reports/{code}",
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, (code, r.text)

    # ---- negative / RBAC probes (62-probe sweep, key cases) ----
    A = lambda w: auth(tokens, w)  # noqa: E731
    for url in ("/api/v1/sqm/suppliers", "/api/v1/containment",
                "/api/v1/ncr", "/api/v1/patrol/board",
                "/api/v1/changeovers"):
        assert client.get(url).status_code == 401, url
    assert client.post("/api/v1/sqm/suppliers", headers=A("admin"),
                       json={"legal_name": "X"}).status_code == 403
    assert client.get("/api/v1/ncr",
                      headers=sh(store)).status_code == 403
    assert client.get("/api/v1/patrol/board",
                      headers=sh(store)).status_code == 403
    # GRN validation
    for line in ({"qty_received": 0}, {"qty_received": -5},
                 {"qty_received": 1.5}, {"supplier_batch_no": "  "}):
        body = {"client_event_id": f"p-{uuid.uuid4().hex}",
                "supplier_id": supplier["id"],
                "lines": [{"part_id": part["id"],
                           "material_category": "RAW_MATERIAL",
                           "supplier_batch_no": f"P-{uuid.uuid4().hex[:6]}",
                           "qty_received": 10, "unit": "NOS", **line}]}
        r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
        assert r.status_code == 422, (line, r.text)
    # IQC/SCAR state discipline
    assert client.post("/api/v1/sqm/iqc", headers=A("inspector01"),
                       json={"batch_id": lot["id"]}
                       ).status_code == 409
    assert client.post("/api/v1/sqm/scars", headers=A("qe01"), json={
        "iqc_id": decided["id"],
        "client_event_id": f"p-{uuid.uuid4().hex}"}).status_code == 409
    # Containment four-eyes / version / qty (valid payloads)
    hold_now = client.get(f"/api/v1/containment/{hold['id']}",
                          headers=A("qe01")).json()
    r = client.post(f"/api/v1/containment/{hold['id']}/dispose",
                    headers=A("inspector01"), json={
                        "client_event_id": f"p-{uuid.uuid4().hex}",
                        "expected_version": hold_now["version"],
                        "disposition": "RELEASE", "qty": 40,
                        "remarks": "holder tries"})
    assert r.status_code == 403, r.text
    r = client.post(f"/api/v1/containment/{hold['id']}/move",
                    headers=A("qe01"), json={
                        "client_event_id": f"p-{uuid.uuid4().hex}",
                        "expected_version": 999,
                        "to_location": "Elsewhere"})
    assert r.status_code in (409, 422), r.text
    # NCR gates
    assert client.post(f"/api/v1/ncr/{ncr['id']}/close",
                       headers=A("qm01"),
                       json={"closure_note": "early"}
                       ).status_code == 409
    assert client.patch(f"/api/v1/ncr/{ncr['id']}/stage",
                        headers=A("qe01"),
                        json={"stage": "D8"}).status_code == 409
    assert client.patch(f"/api/v1/ncr/{ncr['id']}/severity",
                        headers=A("qe01"),
                        json={"severity": "MINOR"}
                        ).status_code == 409
    # Patrol / changeover RBAC + gates
    assert client.put("/api/v1/patrol/config", headers=A("inspector01"),
                      json={"interval_minutes": 30}
                      ).status_code == 403
    assert client.post(f"/api/v1/changeovers/{co['id']}/clear",
                       headers=A("inspector01"),
                       json={}).status_code == 403
    assert client.post(f"/api/v1/changeovers/{co['id']}/clear",
                       headers=A("qe01"), json={}).status_code == 409
    # Genealogy wildcards match literally, never dump all lots.
    for needle in ("%", "_"):
        r = client.get("/api/v1/sqm/traceability", headers=A("qe01"),
                       params={"batch_no": needle})
        assert r.status_code == 404, (needle, r.text)
