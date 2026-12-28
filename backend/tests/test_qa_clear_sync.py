"""FPA-QA-006: offline clears/deletions propagate to the server.

Explicit-null semantics on DRAFT inspections only:
- PATCH surface_grade_id/batch_lot null clears; omitted leaves unchanged
- PUT barcodes value null deletes that barcode row; omitted type stays
- PUT checkpoints nulls clear result/numeric/remark (and gauge usage)
- Submitted records reject every clear with 409 (never mutated)
"""
import uuid

from tests.conftest import auth


def _draft(client, tokens):
    part = client.post(
        "/api/v1/parts", headers=auth(tokens, "admin"),
        json={"part_number": f"PN-{uuid.uuid4().hex[:8]}",
              "name": "Clear Test Bracket", "revision_code": "A"})
    assert part.status_code == 201, part.text
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-01")
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part.json()["revisions"][0]["id"],
                          "batch_lot": "LOT-CLEAR"})
    assert r.status_code == 201, r.text
    return r.json()


def _grade_id(client, tokens):
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "inspector01")).json()
    return next(g["id"] for g in grades if g["code"] == "A")


def _fill(client, tokens, insp):
    """Set grade, one checkpoint result and two barcodes; return latest."""
    h = auth(tokens, "inspector01")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"surface_grade_id": _grade_id(client, tokens),
                           "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    insp = r.json()
    cp = next(c for c in insp["checkpoints"] if c["is_enabled"])
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
                   json={"results": [{
                       "checkpoint_id": cp["checkpoint_id"],
                       "result_value": "NG", "numeric_value": 2.5,
                       "remark": "flash on edge"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    insp = r.json()
    suffix = uuid.uuid4().hex[:6]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": f"INT-{suffix}",
                        "scan_source": "SCAN"},
                       {"barcode_type": "EXTERNAL", "value": f"EXT-{suffix}",
                        "scan_source": "SCAN"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    return r.json(), cp["checkpoint_id"]


def test_patch_explicit_null_clears_grade_and_batch(client, tokens):
    insp, _ = _fill(client, tokens, _draft(client, tokens))
    assert insp["surface_grade_id"] is not None
    assert insp["batch_lot"] == "LOT-CLEAR"
    h = auth(tokens, "inspector01")
    # Omitted fields stay unchanged.
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["surface_grade_id"] == insp["surface_grade_id"]
    assert r.json()["batch_lot"] == "LOT-CLEAR"
    # Explicit nulls clear.
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"surface_grade_id": None, "batch_lot": None,
                           "expected_version": r.json()["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["surface_grade_id"] is None
    assert r.json()["batch_lot"] is None


def test_barcode_value_null_deletes_row_omitted_type_stays(client, tokens):
    insp, _ = _fill(client, tokens, _draft(client, tokens))
    assert {b["barcode_type"] for b in insp["barcodes"]} == {
        "INTERNAL", "EXTERNAL"}
    h = auth(tokens, "inspector01")
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": "EXTERNAL", "value": None,
                        "scan_source": "SCAN"},
                       {"barcode_type": "BIN_CARD", "value": None,
                        "scan_source": "SCAN"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    # EXTERNAL deleted, INTERNAL (omitted) untouched, BIN_CARD clear of a
    # non-existent row is a no-op.
    assert [b["barcode_type"] for b in r.json()["barcodes"]] == ["INTERNAL"]
    # Empty string is still invalid — only explicit null means clear.
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": "  ",
                        "scan_source": "SCAN"}]})
    assert r.status_code == 422, r.text


def test_checkpoint_nulls_clear_result_numeric_remark(client, tokens):
    insp, cp_id = _fill(client, tokens, _draft(client, tokens))
    row = next(c for c in insp["checkpoints"] if c["checkpoint_id"] == cp_id)
    assert row["result_value"] == "NG" and row["remark"] == "flash on edge"
    h = auth(tokens, "inspector01")
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
                   json={"results": [{
                       "checkpoint_id": cp_id, "result_value": None,
                       "numeric_value": None, "remark": None,
                       "gauge_id": None, "gauge_code": None,
                       "measurement_unit": None}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    row = next(c for c in r.json()["checkpoints"]
               if c["checkpoint_id"] == cp_id)
    assert row["result_value"] is None
    assert row["numeric_value"] is None
    assert row["remark"] is None


def test_submitted_record_rejects_all_clears(client, tokens):
    # Complete + submit a draft, then every clear path must 409 and the
    # submitted record must be byte-identical afterwards.
    from tests.conftest import attach_barcode_photos, fill_unset_checkpoints
    insp, cp_id = _fill(client, tokens, _draft(client, tokens))
    h = auth(tokens, "inspector01")
    # Fix the NG checkpoint to OK and complete the rest for submit.
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
                   json={"results": [{"checkpoint_id": cp_id,
                                      "result_value": "OK"}],
                         "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = fill_unset_checkpoints(client, h, insp['id'], r.json()['version'])
    insp = {**insp, 'version': version}
    suffix = uuid.uuid4().hex[:6]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": "BIN_CARD", "value": f"BIN-{suffix}",
                        "scan_source": "SCAN"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    attach_barcode_photos(client, h, insp['id'])
    insp = client.get(f"/api/v1/inspections/{insp['id']}", headers=h).json()
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit", headers=h,
                    json={"expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] != "DRAFT"
    before = client.get(f"/api/v1/inspections/{insp['id']}", headers=h).json()

    clears = [
        client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"surface_grade_id": None, "batch_lot": None}),
        client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [{"barcode_type": "INTERNAL",
                                       "value": None, "scan_source": "SCAN"}]}),
        client.put(f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
                   json={"results": [{"checkpoint_id": cp_id,
                                      "result_value": None, "remark": None}]}),
    ]
    assert [c.status_code for c in clears] == [409, 409, 409]
    after = client.get(f"/api/v1/inspections/{insp['id']}", headers=h).json()
    assert after["surface_grade_id"] == before["surface_grade_id"]
    assert after["batch_lot"] == before["batch_lot"]
    assert after["barcodes"] == before["barcodes"]
    assert after["version"] == before["version"]
