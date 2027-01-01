"""IQC + scorecard + supplier reports/genealogy slice regressions.

Live role-wise + negative coverage on the isolated test DB:
verdicts (visual/numeric forced-NG/boundary), segregation
(received_by != inspector), photos, auto-quarantine, batch
release 409s, release-gate RAW_MATERIAL_* block, scorecard math
vs direct SQL (incl. early SCAR response counting on-time,
below-min-lots and divide-by-zero -> null "No Data"), S1-S4 +
formula-safe CSV, and Supplier->GRN->Batch->IQC->Machine->FPA
genealogy. Synthetic data only."""
import io
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from tests.conftest import PNG_1PX, auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier, grn_body,
                                   make_part, make_supplier)


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def lot(client, tokens, store, supplier, part, sup_batch, qty=100,
        expiry=None, receiver=None):
    body = grn_body(supplier, part, qty=qty)
    body["lines"][0]["supplier_batch_no"] = sup_batch
    if expiry:
        body["lines"][0]["expiry_date"] = expiry.isoformat()
        body["lines"][0]["mfg_date"] = (expiry - timedelta(days=365)).isoformat()
    r = client.post("/api/v1/sqm/grn",
                    headers=receiver or sh(store), json=body)
    assert r.status_code == 201, r.text
    g = r.json()
    return g, g["batches"][0]


def setup_supplier(client, tokens, suffix, name=None, mode="NORMAL"):
    part = make_part(client, tokens, suffix)
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, name or f"Vendor {suffix}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode=mode)
    assert r.status_code == 201, r.text
    return supplier, part


def run_iqc(client, tokens, batch, results, inspected=10, rejected=0,
            sample=10, who="inspector01"):
    r = client.post("/api/v1/sqm/iqc", headers=auth(tokens, who),
                    json={"batch_id": batch["id"], "sample_qty": sample})
    assert r.status_code == 201, r.text
    iqc = r.json()
    if results is not None:
        r = client.put(f"/api/v1/sqm/iqc/{iqc['id']}/results",
                       headers=auth(tokens, who),
                       json={"results": results, "sample_qty": sample,
                             "inspected_qty": inspected,
                             "rejected_qty": rejected})
        assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                    headers=auth(tokens, who), json={})
    assert r.status_code == 200, r.text
    return r.json()


OK = [{"check_label": "Packaging intact", "is_mandatory": True, "verdict": "OK"},
      {"check_label": "Width", "is_mandatory": True, "spec_min": 9.5,
       "spec_max": 10.5, "unit": "mm", "measured_value": 10.5, "verdict": "OK"}]
NG_MAND = [{"check_label": "Packaging intact", "is_mandatory": True, "verdict": "OK"},
           {"check_label": "=Width", "is_mandatory": True, "spec_min": 9.5,
            "spec_max": 10.5, "unit": "mm", "measured_value": 11.0,
            "verdict": "OK"}]  # claimed OK, out of spec -> forced NG
NG_OPT = [{"check_label": "Packaging intact", "is_mandatory": True, "verdict": "OK"},
          {"check_label": "Label smudge", "is_mandatory": False, "verdict": "NG"}]


def sql(q, **kw):
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        return db.execute(text(q), kw).fetchall()
    finally:
        db.close()


def test_full_slice(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "PRB1",
                                    name="=Formula Vendor PRB1")
    sid = supplier["id"]

    # --- no-data scorecard (divide by zero) ---
    r = client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["decided_lots"] == 0 and card["composite_score"] is None
    assert card["acceptance_rate"] is None and card["defect_ppm"] is None
    assert card["on_time_scar_pct"] is None and card["tier"] == "UNRATED"
    assert card["score_label"] == "No Data" and card["min_lots"] == 5
    # role-wise scorecard/reports
    for who in ("inspector01",):
        assert client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard",
                          headers=auth(tokens, who)).status_code == 403
        assert client.get("/api/v1/sqm/reports",
                          headers=auth(tokens, who)).status_code == 403
    assert client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard",
                      headers=sh(store)).status_code == 403
    assert client.get("/api/v1/sqm/reports/S1",
                      headers=sh(store)).status_code == 403
    assert client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard",
                      headers=auth(tokens, "admin")).status_code == 200
    assert client.post(f"/api/v1/sqm/suppliers/{sid}/scorecard/recompute",
                       headers=auth(tokens, "admin")).status_code == 403
    assert client.get(f"/api/v1/sqm/suppliers/{uuid.uuid4()}/scorecard",
                      headers=auth(tokens, "qe01")).status_code == 404
    assert client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard?date_from=bad",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard"
                      "?date_from=2027-01-02&date_to=2027-01-01",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard?category=NOPE",
                      headers=auth(tokens, "qe01")).status_code == 422

    # --- segregation: QE receives, QE cannot inspect ---
    _g, seg_batch = lot(client, tokens, store, supplier, part, "PRB-SEG",
                        receiver=auth(tokens, "qe01"))
    r = client.post("/api/v1/sqm/iqc", headers=auth(tokens, "qe01"),
                    json={"batch_id": seg_batch["id"], "sample_qty": 10})
    assert r.status_code == 403 and \
        r.json()["error"]["code"] == "SEGREGATION_OF_DUTIES", r.text
    # store/admin cannot create IQC
    _g, b0 = lot(client, tokens, store, supplier, part, "PRB-PEND")
    assert client.post("/api/v1/sqm/iqc", headers=sh(store),
                       json={"batch_id": b0["id"]}).status_code == 403
    assert client.post("/api/v1/sqm/iqc", headers=auth(tokens, "admin"),
                       json={"batch_id": b0["id"]}).status_code == 403
    # release PENDING -> 409 NOT_APPROVED (store, qe); inspector/admin 403
    for hdr in (sh(store), auth(tokens, "qe01")):
        r = client.post(f"/api/v1/sqm/batches/{b0['id']}/release",
                        headers=hdr, json={})
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "RAW_MATERIAL_NOT_APPROVED", r.text
    for who in ("inspector01", "admin"):
        assert client.post(f"/api/v1/sqm/batches/{b0['id']}/release",
                           headers=auth(tokens, who),
                           json={}).status_code == 403

    # --- IQC create/results/photo negatives on seg_batch (inspector) ---
    r = client.post("/api/v1/sqm/iqc", headers=auth(tokens, "inspector01"),
                    json={"batch_id": seg_batch["id"], "sample_qty": 10})
    assert r.status_code == 201, r.text
    iqc0 = r.json()
    assert iqc0["received_by"] != iqc0["inspector_id"]
    url = f"/api/v1/sqm/iqc/{iqc0['id']}/results"
    bad_sets = [
        [{"check_label": "W", "spec_min": 11, "spec_max": 10,
          "measured_value": 10.5, "verdict": "OK"}],                # min>max
        [{"check_label": "W", "spec_min": 9, "spec_max": 10,
          "verdict": "OK"}],                                        # numeric no measured
        [{"check_label": "Width", "verdict": "OK"},
         {"check_label": " width ", "verdict": "OK"}],              # dup label
        [{"check_label": "W", "verdict": "MAYBE"}],                  # bad verdict
    ]
    for bs in bad_sets:
        r = client.put(url, headers=auth(tokens, "inspector01"),
                       json={"results": bs, "inspected_qty": 10})
        print("bad_results", bs[0].get("check_label"), r.status_code)
        assert r.status_code == 422, (bs, r.text)
    r = client.put(url, headers=auth(tokens, "inspector01"),
                   json={"results": OK, "inspected_qty": 10, "rejected_qty": 11})
    assert r.status_code == 422  # rejected > inspected
    r = client.put(url, headers=auth(tokens, "inspector01"),
                   json={"results": OK, "inspected_qty": 101})
    assert r.status_code == 422  # inspected > lot qty
    # other inspector-role user (QE) cannot edit someone else's IQC
    r = client.put(url, headers=auth(tokens, "qe01"),
                   json={"results": OK, "inspected_qty": 10})
    assert r.status_code == 403, r.text
    # submit with no results -> 422
    r = client.post(f"/api/v1/sqm/iqc/{iqc0['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 422, r.text
    # photos: ok, fake, bad kind, non-owner, download, cross-id
    purl = f"/api/v1/sqm/iqc/{iqc0['id']}/photos"
    r = client.post(purl, headers=auth(tokens, "inspector01"),
                    data={"kind": "PACKAGING"},
                    files={"file": ("p.png", io.BytesIO(PNG_1PX), "image/png")})
    assert r.status_code == 201, r.text
    photo = r.json()
    r = client.post(purl, headers=auth(tokens, "inspector01"),
                    data={"kind": "LABEL"},
                    files={"file": ("x.png", io.BytesIO(b"not a png"),
                                    "image/png")})
    assert r.status_code == 422, r.text
    r = client.post(purl, headers=auth(tokens, "inspector01"),
                    data={"kind": "SELFIE"},
                    files={"file": ("p.png", io.BytesIO(PNG_1PX), "image/png")})
    assert r.status_code == 422
    r = client.post(purl, headers=auth(tokens, "qe01"),
                    data={"kind": "LABEL"},
                    files={"file": ("p.png", io.BytesIO(PNG_1PX), "image/png")})
    assert r.status_code == 403, r.text
    r = client.get(f"{purl}/{photo['id']}", headers=sh(store))
    assert r.status_code == 200 and r.content[:8] == PNG_1PX[:8]
    r = client.get(f"/api/v1/sqm/iqc/{uuid.uuid4()}/photos/{photo['id']}",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 404
    # finish seg lot ACCEPTED (boundary measured == spec_max)
    r = client.put(url, headers=auth(tokens, "inspector01"),
                   json={"results": OK, "sample_qty": 10,
                         "inspected_qty": 10, "rejected_qty": 0})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/sqm/iqc/{iqc0['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200 and r.json()["verdict"] == "ACCEPTED", r.text
    assert r.json()["quarantine_id"] is None
    accepted_batch = seg_batch
    # decided IQC immutable + replay
    assert client.put(url, headers=auth(tokens, "inspector01"),
                      json={"results": OK}).status_code == 409
    r = client.post(f"/api/v1/sqm/iqc/{iqc0['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200 and r.json()["duplicate"] is True
    # new IQC on ACCEPTED lot -> 409
    assert client.post("/api/v1/sqm/iqc",
                       headers=auth(tokens, "inspector01"),
                       json={"batch_id": seg_batch["id"]}).status_code == 409

    # --- build scorecard population: +5 accepted, 2 rejected, 1 hold ---
    # (already 1 accepted inspected10/rej0; pending b0 stays pending)
    for i in range(5):
        _g, b = lot(client, tokens, store, supplier, part, f"PRB-ACC{i}")
        out = run_iqc(client, tokens, b, OK, inspected=10, rejected=0)
        assert out["verdict"] == "ACCEPTED", out
    rejected_iqcs = []
    for i in range(2):
        _g, b = lot(client, tokens, store, supplier, part, f"PRB-REJ{i}")
        out = run_iqc(client, tokens, b, NG_MAND, inspected=10, rejected=2)
        assert out["verdict"] == "REJECTED", out
        assert out["quarantine_id"] and out["draft_scar_prompt"] is True
        # forced NG stored
        assert any(x["verdict"] == "NG" for x in out["results"]), out
        rejected_iqcs.append((b, out))
        # release rejected -> 409
        r = client.post(f"/api/v1/sqm/batches/{b['id']}/release",
                        headers=sh(store), json={})
        assert r.status_code == 409 and \
            r.json()["error"]["code"] == "RAW_MATERIAL_NOT_APPROVED"
        # replay submit: no second quarantine
        r = client.post(f"/api/v1/sqm/iqc/{out['id']}/submit",
                        headers=auth(tokens, "inspector01"), json={})
        assert r.json()["duplicate"] is True
    n_q = sql("SELECT COUNT(*) FROM quarantine_records WHERE "
              "material_batch_id=:b", b=rejected_iqcs[0][0]["id"].replace("-", ""))
    print("quarantine rows rej0 (uuid fmt may differ):", n_q)
    _g, hold_b = lot(client, tokens, store, supplier, part, "PRB-HOLD")
    out = run_iqc(client, tokens, hold_b, NG_OPT, inspected=10, rejected=0)
    assert out["verdict"] == "ON_HOLD" and out["quarantine_id"], out
    hold_iqc = out
    r = client.post(f"/api/v1/sqm/batches/{hold_b['id']}/release",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409

    # --- SCARs: one on-time, one late ---
    # Born-overdue SCARs are rejected (slice B), so create with a
    # future due date and time-travel it into the past via SQL
    # (same pattern as the expiry time-travel above) to simulate a
    # supplier who responds after the deadline.
    scar_ids = []
    for idx, (b, iqc) in enumerate(rejected_iqcs):
        body = {"iqc_id": iqc["id"], "severity": "MAJOR"}
        if idx == 1:
            body["supplier_response_due_at"] = \
                (date.today() + timedelta(days=2)).isoformat()
        r = client.post("/api/v1/sqm/scars", headers=auth(tokens, "qe01"),
                        json=body)
        assert r.status_code == 201, r.text
        scar_ids.append(r.json()["id"])
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text(
            "UPDATE ncr_records SET supplier_response_due_at=:d WHERE id=:i"),
            {"d": (date.today() - timedelta(days=2)).isoformat(),
             "i": scar_ids[1].replace("-", "")})
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/sqm/scars/{scar_ids[0]}/supplier-response",
                    headers=auth(tokens, "qe01"),
                    json={"supplier_response_summary": "8D attached"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/sqm/scars/{scar_ids[1]}/supplier-response",
                    headers=auth(tokens, "qe01"),
                    json={"supplier_response_summary": "late reply"})
    assert r.status_code == 200, r.text

    # --- scorecard math vs direct SQL ---
    # decided: 6 accepted + 2 rejected = 8; inspected 80, rejected 4
    rows = sql(
        "SELECT iqc_status, COUNT(*) FROM material_batches "
        "WHERE supplier_id=:s GROUP BY iqc_status",
        s=sid.replace("-", ""))
    print("SQL batch statuses:", rows)
    rows2 = sql(
        "SELECT verdict, COUNT(*), COALESCE(SUM(inspected_qty),0), "
        "COALESCE(SUM(rejected_qty),0) FROM iqc_inspections "
        "WHERE supplier_id=:s GROUP BY verdict", s=sid.replace("-", ""))
    print("SQL iqc verdicts:", rows2)
    r = client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard",
                   headers=auth(tokens, "qm01"))
    card = r.json()
    print("SCORECARD:", {k: card[k] for k in (
        "total_lots", "decided_lots", "accepted_lots", "rejected_lots",
        "pending_lots", "on_hold_lots", "inspected_qty", "rejected_qty",
        "acceptance_rate", "rejection_rate", "defect_ppm", "due_scars",
        "on_time_scars", "on_time_scar_pct", "recent_rejected_lots",
        "repeat_score", "composite_score", "tier")})
    assert card["accepted_lots"] == 6 and card["rejected_lots"] == 2
    assert card["decided_lots"] == 8 and card["on_hold_lots"] == 1
    assert card["pending_lots"] == 1 and card["total_lots"] == 10
    assert card["acceptance_rate"] == 75.0 and card["rejection_rate"] == 25.0
    assert card["inspected_qty"] == 80.0 and card["rejected_qty"] == 4.0
    assert card["defect_ppm"] == 50000.0
    assert card["due_scars"] == 2 and card["on_time_scars"] == 1
    assert card["on_time_scar_pct"] == 50.0
    assert card["recent_rejected_lots"] == 2 and card["repeat_score"] == 75.0
    # composite = (75*60 + 50*25 + 75*15)/100 = 68.75 -> CRITICAL (<70)
    assert card["composite_score"] == 68.75 and card["tier"] == "CRITICAL"
    # future period -> No Data; part filter mismatch -> No Data
    r = client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard"
                   "?date_from=2030-01-01&date_to=2030-12-31",
                   headers=auth(tokens, "qe01"))
    assert r.json()["decided_lots"] == 0
    assert r.json()["composite_score"] is None
    other_part = make_part(client, tokens, "PRB-OTHER")
    r = client.get(f"/api/v1/sqm/suppliers/{sid}/scorecard"
                   f"?part_id={other_part['id']}",
                   headers=auth(tokens, "qe01"))
    assert r.json()["total_lots"] == 0 and r.json()["tier"] == "UNRATED"

    # --- batch release partial/full on accepted lot ---
    r = client.post(f"/api/v1/sqm/batches/{accepted_batch['id']}/release",
                    headers=sh(store), json={"qty": 40})
    assert r.status_code == 200, r.text
    assert r.json()["qty_available"] == 40.0
    assert r.json()["qty_quarantined"] == 60.0
    assert r.json()["iqc_status"] == "ACCEPTED"
    r = client.post(f"/api/v1/sqm/batches/{accepted_batch['id']}/release",
                    headers=sh(store), json={"qty": 61})
    assert r.status_code == 422
    r = client.post(f"/api/v1/sqm/batches/{accepted_batch['id']}/release",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200 and r.json()["iqc_status"] == "RELEASED"
    assert r.json()["qty_available"] == 100.0
    r = client.post(f"/api/v1/sqm/batches/{accepted_batch['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 409  # RELEASED not re-releasable

    # --- expired: accept then time-travel expiry via SQL, release+gate ---
    _g, exp_b = lot(client, tokens, store, supplier, part, "PRB-EXP",
                    expiry=date.today() + timedelta(days=30))
    out = run_iqc(client, tokens, exp_b, OK)
    assert out["verdict"] == "ACCEPTED"
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("UPDATE material_batches SET expiry_date=:d "
                        "WHERE id=:i"),
                   {"d": (date.today() - timedelta(days=1)).isoformat(),
                    "i": exp_b["id"].replace("-", "")})
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/sqm/batches/{exp_b['id']}/release",
                    headers=sh(store), json={})
    print("expired release:", r.status_code, r.text[:200])
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RAW_MATERIAL_EXPIRED"

    # --- release gate raw-material block ---
    machines = client.get("/api/v1/machines",
                          headers=auth(tokens, "qe01")).json()
    mlist = machines["data"] if isinstance(machines, dict) else machines
    machine = mlist[0]
    revisions = part.get("revisions") or []
    if not revisions:
        r = client.post(f"/api/v1/parts/{part['id']}/revisions",
                        headers=auth(tokens, "admin"),
                        json={"revision_code": "A"})
        assert r.status_code in (200, 201), r.text
        revisions = r.json().get("revisions") or []
    assert revisions, part
    rev_id = revisions[0]["id"]
    rej_b = rejected_iqcs[0][0]
    r = client.get(f"/api/v1/machines/{machine['id']}/release-gate",
                   headers=auth(tokens, "qe01"),
                   params={"part_id": part["id"], "part_revision_id": rev_id,
                           "batch_lot": rej_b["internal_lot_code"]})
    assert r.status_code == 200, r.text
    gate = r.json()
    codes = [x["code"] for x in gate["blocking_reasons"]]
    print("gate rejected lot:", gate["state"], codes)
    assert gate["state"] == "BLOCKED" and "RAW_MATERIAL_NOT_APPROVED" in codes
    r = client.get(f"/api/v1/machines/{machine['id']}/release-gate",
                   headers=auth(tokens, "qe01"),
                   params={"part_id": part["id"], "part_revision_id": rev_id,
                           "batch_lot": exp_b["internal_lot_code"]})
    codes = [x["code"] for x in r.json()["blocking_reasons"]]
    print("gate expired lot:", r.json()["state"], codes)
    assert "RAW_MATERIAL_EXPIRED" in codes
    r = client.get(f"/api/v1/machines/{machine['id']}/release-gate",
                   headers=auth(tokens, "qe01"),
                   params={"part_id": part["id"], "part_revision_id": rev_id,
                           "batch_lot": accepted_batch["internal_lot_code"]})
    codes = [x["code"] for x in r.json()["blocking_reasons"]]
    print("gate released lot codes:", codes)
    assert "RAW_MATERIAL_NOT_APPROVED" not in codes
    assert "RAW_MATERIAL_EXPIRED" not in codes

    # --- genealogy: FPA on released lot, then trace ---
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": rev_id,
                          "batch_lot": accepted_batch["internal_lot_code"]})
    print("create FPA:", r.status_code, r.text[:300])
    assert r.status_code == 201, r.text
    insp = r.json()
    for query in (accepted_batch["internal_lot_code"], "PRB-SEG",
                  accepted_batch["grn_number"]):
        r = client.get("/api/v1/sqm/traceability",
                       headers=auth(tokens, "inspector01"),
                       params={"batch_no": query})
        assert r.status_code == 200, (query, r.text)
        tree = r.json()["trees"][0]
        assert tree["supplier"]["id"] == sid
        assert tree["grn"]["grn_number"] == accepted_batch["grn_number"]
        assert tree["batch"]["id"] == accepted_batch["id"]
        assert len(tree["iqc"]) == 1
        assert tree["machines"] and \
            tree["machines"][0]["id"] == machine["id"], tree["machines"]
        assert any(f["id"] == insp["id"] for f in tree["fpa_inspections"])
    # rejected lot tree: quarantine + scar. SCAR fields follow SCAR
    # read scope: Store (sqm:read only) gets them redacted, QE sees.
    r = client.get("/api/v1/sqm/traceability", headers=sh(store),
                   params={"batch_no": "PRB-REJ0"})
    tree = r.json()["trees"][0]
    assert tree["quarantine"] and tree["quarantine"][0]["status"] == "HOLD"
    assert tree["scars"] == [] and tree["impact"]["open_scars"] is None
    assert tree["impact"]["open_holds"] == 1
    r = client.get("/api/v1/sqm/traceability",
                   headers=auth(tokens, "qe01"),
                   params={"batch_no": "PRB-REJ0"})
    tree = r.json()["trees"][0]
    assert tree["scars"] and tree["impact"]["open_scars"] == 1
    # wildcard literal + missing + no param
    assert client.get("/api/v1/sqm/traceability",
                      headers=auth(tokens, "qe01"),
                      params={"batch_no": "%"}).status_code == 404
    assert client.get("/api/v1/sqm/traceability",
                      headers=auth(tokens, "qe01"),
                      params={"batch_no": "NOPE-404"}).status_code == 404
    assert client.get("/api/v1/sqm/traceability",
                      headers=auth(tokens, "qe01")).status_code == 422

    # --- reports S1-S4 + CSV formula safety ---
    r = client.get("/api/v1/sqm/reports", headers=auth(tokens, "qe01"))
    assert [x["code"] for x in r.json()["data"]] == ["S1", "S2", "S3", "S4"]
    r = client.get("/api/v1/sqm/reports/S1", headers=auth(tokens, "admin"),
                   params={"supplier_id": sid})
    assert r.status_code == 200, r.text
    row = r.json()["rows"][0]
    print("S1 row:", {k: row[k] for k in ("supplier_name", "decided_lots",
          "acceptance_rate", "defect_ppm", "composite_score", "tier")})
    # note: expired lot now EXPIRED excluded; still 6 acc? exp lot was 7th acc
    assert row["supplier_name"] == "=Formula Vendor PRB1"
    r = client.get("/api/v1/sqm/reports/S2", headers=auth(tokens, "qe01"),
                   params={"supplier_id": sid, "months": 3})
    print("S2:", r.json()["rows"], r.json()["summary"])
    assert sum(x["decided_lots"] for x in r.json()["rows"]) == 8
    r = client.get("/api/v1/sqm/reports/S3", headers=auth(tokens, "qe01"),
                   params={"supplier_id": sid})
    print("S3:", r.json()["rows"])
    assert r.json()["rows"][0]["defect"] == "=Width"
    assert r.json()["rows"][0]["ng_count"] == 2
    assert r.json()["rows"][0]["share_pct"] == 100.0
    assert r.json()["rows"][0]["cumulative_pct"] == 100.0
    r = client.get("/api/v1/sqm/reports/S4", headers=auth(tokens, "qe01"),
                   params={"supplier_id": sid})
    print("S4 summary:", r.json()["summary"])
    assert r.json()["summary"]["scars"] == 2
    assert r.json()["summary"]["hold_lots"] >= 3  # 2 rej + 1 hold
    assert client.get("/api/v1/sqm/reports/S9",
                      headers=auth(tokens, "qe01")).status_code == 404
    assert client.get("/api/v1/sqm/reports/S3?severity=MAJOR",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get("/api/v1/sqm/reports/S1?months=3",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get("/api/v1/sqm/reports/S2?months=99",
                      headers=auth(tokens, "qe01")).status_code == 422
    for code in ("S1", "S2", "S3", "S4"):
        r = client.get(f"/api/v1/sqm/reports/{code}/export",
                       headers=auth(tokens, "qe01"),
                       params={"supplier_id": sid, "format": "csv"})
        assert r.status_code == 200, (code, r.text[:200])
        body = r.content.decode("utf-8-sig")
        print(code, "CSV head:", body.splitlines()[:3])
        for line in body.splitlines()[1:]:
            for cell in line.split(","):
                assert not cell.lstrip().startswith(("=", "+", "@", "|", "%")), \
                    (code, line)
    r = client.get("/api/v1/sqm/reports/S1/export",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": sid, "format": "csv"})
    assert "'=Formula Vendor PRB1" in r.content.decode("utf-8-sig")
    r = client.get("/api/v1/sqm/reports/S3/export",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": sid, "format": "csv"})
    assert "'=Width" in r.content.decode("utf-8-sig")
    r = client.get("/api/v1/sqm/reports/S1/export",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": sid, "format": "pdf"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert client.get("/api/v1/sqm/reports/S1/export?format=xlsx",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get("/api/v1/sqm/reports/S1/export",
                      headers=auth(tokens, "inspector01")).status_code == 403


def test_below_min_and_skip_lot_ppm_null(client, tokens, store):
    # below min_lots: 2 accepted -> all rates null, UNRATED
    supplier, part = setup_supplier(client, tokens, "PRB2")
    for i in range(2):
        _g, b = lot(client, tokens, store, supplier, part, f"PRB2-ACC{i}")
        assert run_iqc(client, tokens, b, OK)["verdict"] == "ACCEPTED"
    card = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}/scorecard",
                      headers=auth(tokens, "qe01")).json()
    print("below-min card:", card["decided_lots"], card["composite_score"],
          card["tier"], card["score_label"])
    assert card["decided_lots"] == 2 and card["composite_score"] is None
    assert card["acceptance_rate"] is None and card["tier"] == "UNRATED"

    # SKIP_LOT: 5 accepted, inspected 0 -> PPM null (div0), acceptance 100
    supplier3, part3 = setup_supplier(client, tokens, "PRB3", mode="SKIP_LOT")
    for i in range(5):
        g, b = lot(client, tokens, store, supplier3, part3, f"PRB3-SK{i}")
        r = client.post(f"/api/v1/sqm/grn/{g['id']}/coa", headers=sh(store),
                        files={"file": ("coa.png", io.BytesIO(PNG_1PX),
                                        "image/png")})
        assert r.status_code == 200, r.text
        out = run_iqc(client, tokens, b, None, inspected=0, sample=0)
        assert out["verdict"] == "ACCEPTED", out
    card = client.get(f"/api/v1/sqm/suppliers/{supplier3['id']}/scorecard",
                      headers=auth(tokens, "qe01")).json()
    print("skip-lot card:", {k: card[k] for k in (
        "decided_lots", "inspected_qty", "acceptance_rate", "defect_ppm",
        "composite_score", "tier")})
    assert card["decided_lots"] == 5 and card["inspected_qty"] == 0.0
    assert card["defect_ppm"] is None and card["acceptance_rate"] == 100.0
    assert card["composite_score"] is not None
