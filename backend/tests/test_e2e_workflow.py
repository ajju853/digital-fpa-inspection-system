"""Full end-to-end workflow (Ajju instruction): login -> QR scan -> part ->
3 barcodes -> 20 checkpoints -> photo -> submit -> status -> QE review ->
manager dashboard -> PDF/Excel -> history/audit. One continuous story."""
import io

from tests.conftest import attach_barcode_photos, auth
from tests.test_api import PNG_1PX, _machine, _setup_part


def test_full_fpa_journey(client, tokens):
    # 1. Inspector logs in (tokens fixture) and scans machine QR
    machine = _machine(client, tokens, "MLD-11")
    qr = client.post("/api/v1/machines/qr/validate",
                     headers=auth(tokens, "inspector01"),
                     json={"qr_payload": machine["qr_payload"]})
    assert qr.status_code == 200
    assert qr.json()["machine"]["code"] == "MLD-11"

    # 2. Part selection + draft creation
    part = _setup_part(client, tokens)
    insp = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                       json={"machine_id": machine["id"],
                             "part_revision_id": part["revisions"][0]["id"],
                             "batch_lot": "LOT-E2E"}).json()
    assert len(insp["checkpoints"]) == 20
    version = insp["version"]

    # 3. Three barcodes
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": "E2E-INT-1"},
                       {"barcode_type": "EXTERNAL", "value": "E2E-EXT-1"},
                       {"barcode_type": "BIN_CARD", "value": "E2E-BIN-1"}],
                       "expected_version": version})
    assert r.status_code == 200
    assert all(b["validation_status"] == "VALID" for b in r.json()["barcodes"])
    version = r.json()["version"]

    # 4. Checkpoint results for every enabled checkpoint
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    if enabled:
        r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                       headers=auth(tokens, "inspector01"),
                       json={"results": [{"checkpoint_id": c["checkpoint_id"],
                                           "result_value": "OK"} for c in enabled],
                             "expected_version": version})
        assert r.status_code == 200
        version = r.json()["version"]

    # 5. Surface grade + photo evidence
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "inspector01")).json()
    grade_a = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": grade_a, "expected_version": version})
    version = r.json()["version"]
    photo = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=auth(tokens, "inspector01"),
                        json={"photo_type": "SURFACE",
                              "content_type": "image/png"}).json()
    up = client.post(f"/api/v1/photos/{photo['id']}/upload",
                     headers=auth(tokens, "inspector01"),
                     files={"file": ("surface.png", io.BytesIO(PNG_1PX), "image/png")})
    assert up.json()["upload_status"] == "READY"

    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])

    # 6. Submit -> backend calculates status
    submitted = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                            headers={**auth(tokens, "inspector01"),
                                     "Idempotency-Key": "e2e-submit-1"},
                            json={"expected_version": version})
    assert submitted.status_code == 200, submitted.text
    status = submitted.json()["status"]
    assert status in ("APPROVED", "UNDER_REVIEW")
    number = submitted.json()["inspection_number"]
    assert number.startswith("FPA-")

    # 7. QE review if routed to review
    if status == "UNDER_REVIEW":
        queue = client.get("/api/v1/reviews/queue", headers=auth(tokens, "qe01")).json()
        assert any(i["id"] == insp["id"] for i in queue["data"])
        review = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                             headers=auth(tokens, "qe01"),
                             json={"action": "APPROVE", "comment": "E2E verified"})
        assert review.json()["to_status"] == "APPROVED"

    # 8. Manager dashboard reflects it
    summary = client.get("/api/v1/dashboard/summary", headers=auth(tokens, "qm01")).json()
    assert summary["by_status"]["APPROVED"] >= 1
    assert any(r["inspection_number"] == number for r in summary["recent"]) or \
        summary["total"] >= 1

    # 9. PDF + Excel reports for this inspection
    for fmt in ("PDF", "EXCEL"):
        export = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                             json={"report_code": "R1", "format": fmt,
                                   "parameters": {"inspection_id": insp["id"]}})
        assert export.status_code == 201
        assert export.json()["status"] == "COMPLETED"
        download = client.get(
            f"/api/v1/reports/exports/{export.json()['id']}/download",
            headers=auth(tokens, "qm01"))
        assert download.status_code == 200 and len(download.content) > 500

    # 10. History + audit trail complete
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qm01")).json()
    assert detail["status"] == "APPROVED"
    assert len(detail["barcodes"]) == 3
    assert len(detail["photos"]) == 4  # surface + 3 barcode photos
    audit = client.get(
        f"/api/v1/audit-logs?entity_type=inspection&entity_id={insp['id']}&limit=50",
        headers=auth(tokens, "qm01")).json()
    actions = {a["action"] for a in audit["data"]}
    assert "INSPECTION_CREATED" in actions
    assert "INSPECTION_SUBMITTED" in actions
