"""Core-inspections slice regressions (10-agent API testing, 2026-12-29).

Confirmed live on an isolated DB before fixing:
- batch_lot / device_id accepted 200 chars (DB String(128) -> PG 500).
- numeric_value=1e20 accepted (DB Numeric(14,4) -> PG overflow 500).
- REQUEST_REVISION draft lost material_batch_id + grade_note.
- Revision resubmit flagged all 3 copied barcodes DUPLICATE_WARNING
  against its own original (breaks correction flow under a
  REVIEW/REJECT duplicate policy).
"""
import uuid

from tests.conftest import attach_barcode_photos, attach_checkpoint_photo, auth


def _master(client, tokens):
    h = auth(tokens, "inspector01")
    machine = client.get("/api/v1/machines?limit=5", headers=h).json()["data"][0]
    part = client.get("/api/v1/parts?limit=5", headers=h).json()["data"][0]
    grade = next(g for g in client.get("/api/v1/surface-grades", headers=h).json()
                 if g["code"] == "A")
    return machine, part, part["revisions"][0], grade


def _create(client, tokens, machine, rev, **kw):
    body = {"machine_id": machine["id"], "part_revision_id": rev["id"]}
    body.update(kw)
    return client.post("/api/v1/inspections",
                       headers=auth(tokens, "inspector01"), json=body)


def test_overlong_batch_lot_and_device_id_are_422(client, tokens):
    machine, part, rev, grade = _master(client, tokens)
    assert _create(client, tokens, machine, rev,
                   batch_lot="B" * 200).status_code == 422
    assert _create(client, tokens, machine, rev,
                   device_id="D" * 200).status_code == 422
    ok = _create(client, tokens, machine, rev, batch_lot="B" * 128)
    assert ok.status_code == 201, ok.text
    iid, ver = ok.json()["id"], ok.json()["version"]
    r = client.patch(f"/api/v1/inspections/{iid}",
                     headers=auth(tokens, "inspector01"),
                     json={"batch_lot": "B" * 129, "expected_version": ver})
    assert r.status_code == 422


def test_numeric_value_beyond_numeric_14_4_is_422(client, tokens):
    machine, part, rev, grade = _master(client, tokens)
    insp = _create(client, tokens, machine, rev).json()
    cp = insp["checkpoints"][0]["checkpoint_id"]
    h = auth(tokens, "inspector01")
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
                   json={"results": [{"checkpoint_id": cp,
                                      "result_value": "OK",
                                      "numeric_value": 1e20}],
                         "expected_version": insp["version"]})
    assert r.status_code == 422, r.text
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
                   json={"results": [{"checkpoint_id": cp,
                                      "result_value": "OK",
                                      "numeric_value": 9999999999.9999,
                                      "measurement_unit": "U" * 33}],
                         "expected_version": insp["version"]})
    assert r.status_code == 422, r.text  # measurement_unit String(32)


def _seed_accepted_lot(part, rev):
    from app import models
    from app import sqm_models as sm
    from app.database import SessionLocal
    suffix = uuid.uuid4().hex[:8].upper()
    db = SessionLocal()
    try:
        user = db.query(models.User).filter_by(username="inspector01").first()
        sup = sm.Supplier(supplier_code=f"S-{suffix}"[:16],
                          legal_name="Slice regression supplier",
                          approval_status="APPROVED")
        db.add(sup)
        db.flush()
        grn = sm.GrnReceipt(grn_number=f"G-{suffix}"[:20],
                            client_event_id=f"grn-{uuid.uuid4().hex}",
                            supplier_id=sup.id, received_by=user.id)
        db.add(grn)
        db.flush()
        batch = sm.MaterialBatch(
            internal_lot_code=f"MAT-{suffix}"[:20], grn_id=grn.id,
            supplier_id=sup.id, part_id=uuid.UUID(part["id"]),
            part_revision_id=uuid.UUID(rev["id"]),
            material_category="RAW_MATERIAL",
            supplier_batch_no=f"SUP-{suffix}", qty_received=100,
            qty_available=100, qty_quarantined=0, qty_consumed=0,
            qty_returned=0, unit="NOS", iqc_status="ACCEPTED")
        db.add(batch)
        db.commit()
        return str(batch.id)
    finally:
        db.close()


def test_revision_copies_material_lot_grade_note_and_barcodes_stay_valid(
        client, tokens):
    machine, part, rev, grade = _master(client, tokens)
    h = auth(tokens, "inspector01")
    insp = _create(client, tokens, machine, rev).json()
    iid, ver, cps = insp["id"], insp["version"], insp["checkpoints"]
    results = [{"checkpoint_id": c["checkpoint_id"], "result_value": "OK"}
               for c in cps]
    results[0] = {"checkpoint_id": cps[0]["checkpoint_id"],
                  "result_value": "NG", "remark": "flash on edge"}
    r = client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h,
                   json={"results": results, "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    tag = uuid.uuid4().hex[:6]
    r = client.put(f"/api/v1/inspections/{iid}/barcodes", headers=h, json={
        "barcodes": [{"barcode_type": t, "value": f"{t}-{tag}"}
                     for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
        "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    batch_id = _seed_accepted_lot(part, rev)
    r = client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
        "surface_grade_id": grade["id"], "grade_note": "grade note xyz",
        "material_batch_id": batch_id, "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    attach_barcode_photos(client, h, iid)
    attach_checkpoint_photo(client, h, iid, cps[0]["checkpoint_id"])
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": ver})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED", r.text

    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "REQUEST_REVISION",
                          "comment": "fix checkpoint 1"})
    assert r.status_code == 200, r.text
    rev_id = r.json()["revision_inspection_id"]
    draft = client.get(f"/api/v1/inspections/{rev_id}", headers=h).json()
    assert draft["material_batch_id"] == batch_id
    assert draft["grade_note"] == "grade note xyz"

    ng = next(c for c in draft["checkpoints"] if c["result_value"] == "NG")
    r = client.put(f"/api/v1/inspections/{rev_id}/checkpoints", headers=h,
                   json={"results": [{"checkpoint_id": ng["checkpoint_id"],
                                      "result_value": "OK",
                                      "remark": "fixed"}],
                         "expected_version": draft["version"]})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/inspections/{rev_id}/submit", headers=h,
                    json={"expected_version": r.json()["version"]})
    assert r.status_code == 200, r.text
    assert "BARCODE_DUPLICATE_WARNING" not in [
        x["code"] for x in r.json()["status_reasons"]]
    detail = client.get(f"/api/v1/inspections/{rev_id}", headers=h).json()
    assert all(b["validation_status"] == "VALID" for b in detail["barcodes"])
