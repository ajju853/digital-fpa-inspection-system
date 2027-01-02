"""Gauge Calibration Tracker: master data, calibration history,
backend-enforced expired/inactive blocking (no inspector bypass),
historical validity snapshots, reports, reminders, certificates, RBAC.
"""
import io
import uuid
from datetime import date, timedelta

from app.gauge_service import today_ist
from tests.conftest import attach_barcode_photos, auth
from tests.test_api import _machine

EXPIRED_MESSAGE = ("Calibration Expired — This gauge cannot be used "
                   "for this inspection.")
# Backend calibration status is plant-local (Asia/Kolkata); a UTC
# date.today() is yesterday IST after 18:30 UTC and flips due-today
# gauges to EXPIRED.
TODAY = today_ist()


def _suffix():
    return uuid.uuid4().hex[:8].upper()


def _make_gauge(client, tokens, *, due_offset=180, cal_offset=-30,
                gauge_type="Micrometer", range_min=0, range_max=25,
                unit="mm", active=True, with_calibration=True, who="qm01"):
    suffix = _suffix()
    body = {
        "code": f"G-{suffix}", "name": f"Gauge {suffix}",
        "gauge_type": gauge_type, "serial_number": f"SN-{suffix}",
        "range_min": range_min, "range_max": range_max, "range_unit": unit,
        "resolution": 0.001, "resolution_unit": unit, "is_active": active,
    }
    if with_calibration:
        body.update({
            "certificate_number": f"CERT-{suffix}",
            "last_calibration_date": (TODAY + timedelta(days=cal_offset)).isoformat(),
            "calibration_due_date": (TODAY + timedelta(days=due_offset)).isoformat(),
            "calibrated_by": "Test Calibration Lab",
        })
    r = client.post("/api/v1/gauges", headers=auth(tokens, who), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _gauge_inspection(client, tokens):
    """Inspection whose CP-01 is a NUMERIC, gauge-required checkpoint
    (approved type Micrometer, required range 0–25 mm) via QM config."""
    suffix = _suffix()
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"GAUGE-{suffix}", "name": "Gauge Part",
        "revision_code": "A"})
    assert part.status_code == 201, part.text
    part = part.json()
    template = client.post("/api/v1/inspection-templates",
                           headers=auth(tokens, "qm01"), json={
                               "code": f"GAUGE-TPL-{suffix}",
                               "name": "Gauge template",
                               "part_id": part["id"]}).json()
    version = client.post(
        f"/api/v1/inspection-templates/{template['id']}/versions",
        headers=auth(tokens, "qm01")).json()
    checkpoints = client.get("/api/v1/checkpoints",
                             headers=auth(tokens, "qe01")).json()
    items = []
    for i, cp in enumerate(sorted(checkpoints, key=lambda c: c["code"])):
        item = {"checkpoint_id": cp["id"], "label": f"Checkpoint {cp['code']}",
                "result_type": "PASS_FAIL", "is_required": True,
                "is_enabled": True, "sort_order": i + 1,
                "ng_values": ["NG"], "config": {}}
        if cp["code"] == "CP-01":
            item.update({
                "label": "Measured dimension", "result_type": "NUMERIC",
                "numeric_min": 0, "numeric_max": 25, "unit": "mm",
                "config": {"gauge_required": True,
                           "gauge_types": ["Micrometer"],
                           "gauge_range": {"min": 0, "max": 25, "unit": "mm"}}})
        items.append(item)
    bulk = client.put(f"/api/v1/template-versions/{version['id']}/checkpoints",
                      headers=auth(tokens, "qm01"), json={"checkpoints": items})
    assert bulk.status_code == 200, bulk.text
    published = client.post(f"/api/v1/template-versions/{version['id']}/publish",
                            headers=auth(tokens, "qm01"))
    assert published.status_code == 200, published.text
    machine = _machine(client, tokens, "MLD-01")
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"],
                          "batch_lot": "GAUGE-LOT"})
    assert r.status_code == 201, r.text
    insp = r.json()
    cp01 = next(c for c in insp["checkpoints"] if c["code"] == "CP-01")
    return insp, cp01


def _put_cp01(client, tokens, insp, cp01, version, **extra):
    item = {"checkpoint_id": cp01["checkpoint_id"], "numeric_value": 12.5}
    item.update(extra)
    return client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                      headers=auth(tokens, "inspector01"),
                      json={"results": [item], "expected_version": version})


# ---------------- RBAC ----------------
def test_gauge_rbac_inspector_cannot_manage_qe_can(client, tokens):
    # Matrix Gauges No/Yes/Yes/Yes: Inspector operational read/select
    # only; QE/QM/Admin manage.
    gauge = _make_gauge(client, tokens)
    body = {"code": f"G-{_suffix()}", "name": "Nope", "gauge_type": "Micrometer"}
    who = "inspector01"
    assert client.post("/api/v1/gauges", headers=auth(tokens, who),
                       json=body).status_code == 403
    assert client.patch(f"/api/v1/gauges/{gauge['id']}",
                        headers=auth(tokens, who),
                        json={"name": "Hacked"}).status_code == 403
    assert client.post(f"/api/v1/gauges/{gauge['id']}/calibrations",
                       headers=auth(tokens, who), json={
                           "certificate_number": "X",
                           "calibration_date": TODAY.isoformat(),
                           "due_date": (TODAY + timedelta(days=365)).isoformat(),
                       }).status_code == 403
    assert client.delete(f"/api/v1/gauges/{gauge['id']}",
                         headers=auth(tokens, who)).status_code == 403
    assert client.get("/api/v1/gauges/expired",
                      headers=auth(tokens, who)).status_code == 403
    assert client.get("/api/v1/gauges/upcoming?within_days=30",
                      headers=auth(tokens, who)).status_code == 403
    assert client.get(f"/api/v1/gauges/{gauge['id']}/usage",
                      headers=auth(tokens, who)).status_code == 403
    assert client.get(f"/api/v1/gauges/{gauge['id']}/calibrations",
                      headers=auth(tokens, who)).status_code == 403
    # ...but read/select is allowed so they can pick a valid gauge.
    assert client.get("/api/v1/gauges",
                      headers=auth(tokens, who)).status_code == 200
    assert client.get(f"/api/v1/gauges/lookup?code={gauge['code']}",
                      headers=auth(tokens, who)).status_code == 200
    assert client.get("/api/v1/gauges").status_code == 401
    # QE manages gauges now (matrix Yes), as does Administrator.
    qe_gauge = _make_gauge(client, tokens, who="qe01")
    assert qe_gauge["calibration_status"] == "VALID"
    assert client.get("/api/v1/gauges/expired",
                      headers=auth(tokens, "qe01")).status_code == 200
    admin_gauge = _make_gauge(client, tokens, who="admin")
    assert admin_gauge["calibration_status"] == "VALID"
    # Lookup also resolves by serial number (scan value); unknown -> 404.
    by_serial = client.get(
        f"/api/v1/gauges/lookup?code={gauge['serial_number']}",
        headers=auth(tokens, "inspector01"))
    assert by_serial.status_code == 200
    assert by_serial.json()["id"] == gauge["id"]
    assert client.get("/api/v1/gauges/lookup?code=NO-SUCH-GAUGE",
                      headers=auth(tokens, "inspector01")).status_code == 404


def test_gauge_master_validation(client, tokens):
    gauge = _make_gauge(client, tokens)
    dup_code = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"), json={
        "code": gauge["code"], "name": "Dup", "gauge_type": "Micrometer"})
    assert dup_code.status_code == 422
    dup_serial = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"), json={
        "code": f"G-{_suffix()}", "name": "Dup", "gauge_type": "Micrometer",
        "serial_number": gauge["serial_number"]})
    assert dup_serial.status_code == 422
    bad_range = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"), json={
        "code": f"G-{_suffix()}", "name": "Bad", "gauge_type": "Micrometer",
        "range_min": 30, "range_max": 25})
    assert bad_range.status_code == 422
    bad_dates = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"), json={
        "code": f"G-{_suffix()}", "name": "Bad", "gauge_type": "Micrometer",
        "certificate_number": "C1",
        "last_calibration_date": TODAY.isoformat(),
        "calibration_due_date": (TODAY - timedelta(days=1)).isoformat()})
    assert bad_dates.status_code == 422
    # Calibration dates/cert cannot be edited via PATCH (history rewrite).
    patch_dates = client.patch(f"/api/v1/gauges/{gauge['id']}",
                               headers=auth(tokens, "qm01"), json={
                                   "calibration_due_date":
                                       (TODAY + timedelta(days=999)).isoformat()})
    assert patch_dates.status_code == 422
    # Derived status: no calibration record -> NO_CALIBRATION, not usable.
    bare = _make_gauge(client, tokens, with_calibration=False)
    assert bare["calibration_status"] == "NO_CALIBRATION"
    assert bare["usable"] is False


# ---------------- Inspection integration ----------------
def test_valid_gauge_measurement_accepted_with_snapshot(client, tokens):
    gauge = _make_gauge(client, tokens)
    insp, cp01 = _gauge_inspection(client, tokens)
    # Select by scanned code.
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_code=gauge["code"], measurement_unit="mm")
    assert r.status_code == 200, r.text
    detail = r.json()
    assert len(detail["gauge_usages"]) == 1
    usage = detail["gauge_usages"][0]
    assert usage["gauge_id"] == gauge["id"]
    assert usage["measurement_value"] == 12.5
    assert usage["measurement_unit"] == "mm"
    snap = usage["snapshot"]
    assert snap["calibration_status_at_use"] == "VALID"
    assert snap["gauge_code"] == gauge["code"]
    assert snap["certificate_number"] == gauge["certificate_number"]
    assert snap["calibration_due_date"] == gauge["calibration_due_date"]
    cp_out = next(c for c in detail["checkpoints"] if c["code"] == "CP-01")
    assert cp_out["gauge"]["snapshot"]["gauge_code"] == gauge["code"]
    # Usage history (QM) shows the inspection + checkpoint.
    history = client.get(f"/api/v1/gauges/{gauge['id']}/usage",
                         headers=auth(tokens, "qm01")).json()
    assert history["total"] == 1
    assert history["data"][0]["checkpoint_code"] == "CP-01"
    assert history["data"][0]["inspection_id"] == insp["id"]


def test_expired_gauge_blocked_exact_message_no_bypass(client, tokens):
    gauge = _make_gauge(client, tokens, due_offset=-1, cal_offset=-365)
    assert gauge["calibration_status"] == "EXPIRED"
    assert gauge["usable"] is False
    insp, cp01 = _gauge_inspection(client, tokens)
    # Direct API attempt (inspector) — backend blocks, exact message.
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=gauge["id"])
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "CALIBRATION_EXPIRED"
    assert err["message"] == EXPIRED_MESSAGE
    # Measurement was NOT accepted / stored.
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    cp_out = next(c for c in detail["checkpoints"] if c["code"] == "CP-01")
    assert cp_out["numeric_value"] is None
    assert detail["gauge_usages"] == []
    # QM/Admin get no bypass either: a QM-owned draft is blocked the same.
    # (Owner-only draft rule means QM creates their own inspection.)
    insp2, cp01b = _gauge_inspection(client, tokens)
    r2 = client.put(f"/api/v1/inspections/{insp2['id']}/checkpoints",
                    headers=auth(tokens, "inspector01"), json={
                        "results": [{"checkpoint_id": cp01b["checkpoint_id"],
                                     "numeric_value": 1.0,
                                     "gauge_code": gauge["serial_number"]}],
                        "expected_version": insp2["version"]})
    assert r2.status_code == 422
    assert r2.json()["error"]["message"] == EXPIRED_MESSAGE


def test_inactive_and_uncalibrated_gauges_blocked(client, tokens):
    insp, cp01 = _gauge_inspection(client, tokens)
    inactive = _make_gauge(client, tokens, active=False)
    assert inactive["calibration_status"] == "INACTIVE"
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=inactive["id"])
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_INACTIVE"
    bare = _make_gauge(client, tokens, with_calibration=False)
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=bare["id"])
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_NOT_CALIBRATED"
    # Deactivating a valid gauge (QM) then blocks its use too.
    gauge = _make_gauge(client, tokens)
    assert client.delete(f"/api/v1/gauges/{gauge['id']}",
                         headers=auth(tokens, "qm01")).status_code == 200
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=gauge["id"])
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_INACTIVE"


def test_gauge_required_type_range_and_value_gates(client, tokens):
    insp, cp01 = _gauge_inspection(client, tokens)
    # No gauge at all on a gauge-required checkpoint.
    r = _put_cp01(client, tokens, insp, cp01, insp["version"])
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_REQUIRED"
    # Unapproved gauge type.
    caliper = _make_gauge(client, tokens, gauge_type="Vernier Caliper",
                          range_max=150)
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=caliper["id"])
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_TYPE_NOT_APPROVED"
    # Approved type but range does not cover 0–25 mm.
    small = _make_gauge(client, tokens, range_max=10)
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=small["id"], numeric_value=5.0)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_RANGE_NOT_APPROVED"
    # Measurement outside the gauge's own range.
    gauge = _make_gauge(client, tokens)
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=gauge["id"], numeric_value=30.0)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "MEASUREMENT_OUT_OF_GAUGE_RANGE"
    # Unknown gauge id/code.
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_code="G-DOES-NOT-EXIST")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "GAUGE_NOT_FOUND"


def test_renewal_restores_validity_and_preserves_history(client, tokens):
    gauge = _make_gauge(client, tokens, due_offset=-10, cal_offset=-375)
    insp, cp01 = _gauge_inspection(client, tokens)
    blocked = _put_cp01(client, tokens, insp, cp01, insp["version"],
                        gauge_id=gauge["id"])
    assert blocked.status_code == 422
    renewal = client.post(f"/api/v1/gauges/{gauge['id']}/calibrations",
                          headers=auth(tokens, "qm01"), json={
                              "certificate_number": f"CERT-NEW-{_suffix()}",
                              "calibration_date": TODAY.isoformat(),
                              "due_date": (TODAY + timedelta(days=365)).isoformat(),
                              "calibrated_by": "Test Calibration Lab"})
    assert renewal.status_code == 201, renewal.text
    assert renewal.json()["gauge"]["calibration_status"] == "VALID"
    # Now the same measurement is accepted.
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=gauge["id"])
    assert r.status_code == 200, r.text
    # History: both records, newest first, old record untouched.
    history = client.get(f"/api/v1/gauges/{gauge['id']}/calibrations",
                         headers=auth(tokens, "qe01")).json()
    assert len(history) == 2
    assert history[0]["certificate_number"] == renewal.json()["certificate_number"]
    assert history[1]["certificate_number"] == gauge["certificate_number"]
    assert history[1]["due_date"] == gauge["calibration_due_date"]


def test_historical_snapshot_preserved_after_renewal(client, tokens):
    gauge = _make_gauge(client, tokens, due_offset=20)
    insp, cp01 = _gauge_inspection(client, tokens)
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=gauge["id"])
    assert r.status_code == 200, r.text
    # Renew with a different certificate / due date afterwards.
    renewal = client.post(f"/api/v1/gauges/{gauge['id']}/calibrations",
                          headers=auth(tokens, "qm01"), json={
                              "certificate_number": f"CERT-LATER-{_suffix()}",
                              "calibration_date": TODAY.isoformat(),
                              "due_date": (TODAY + timedelta(days=730)).isoformat()})
    assert renewal.status_code == 201, renewal.text
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    snap = detail["gauge_usages"][0]["snapshot"]
    # Snapshot still shows the certificate/due date valid at use time.
    assert snap["certificate_number"] == gauge["certificate_number"]
    assert snap["calibration_due_date"] == gauge["calibration_due_date"]
    assert snap["calibration_status_at_use"] == "VALID"
    usage = client.get(f"/api/v1/gauges/{gauge['id']}/usage",
                       headers=auth(tokens, "qm01")).json()["data"][0]
    assert usage["snapshot"]["certificate_number"] == gauge["certificate_number"]


def test_unchanged_measurement_keeps_snapshot_changed_revalidates(client, tokens):
    """Gauge expires after a valid measurement (simulated by moving the
    due date into the past in DB): re-saving the same value keeps the
    frozen VALID snapshot; entering a new value is blocked as expired."""
    from app.database import SessionLocal
    from app.gauge_models import Gauge

    gauge = _make_gauge(client, tokens, due_offset=0)  # due today: valid
    assert gauge["calibration_status"] == "VALID"
    insp, cp01 = _gauge_inspection(client, tokens)
    r = _put_cp01(client, tokens, insp, cp01, insp["version"],
                  gauge_id=gauge["id"])
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    db = SessionLocal()
    try:
        row = db.query(Gauge).filter_by(id=uuid.UUID(gauge["id"])).first()
        row.calibration_due_date = TODAY - timedelta(days=1)
        db.commit()
    finally:
        db.close()
    # Same value re-sent (whole-checklist save): accepted, snapshot kept.
    r = _put_cp01(client, tokens, insp, cp01, version, gauge_id=gauge["id"])
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    assert r.json()["gauge_usages"][0]["snapshot"][
        "calibration_status_at_use"] == "VALID"
    # Changed value with now-expired gauge: blocked, exact message.
    r = _put_cp01(client, tokens, insp, cp01, version, gauge_id=gauge["id"],
                  numeric_value=13.0)
    assert r.status_code == 422
    assert r.json()["error"]["message"] == EXPIRED_MESSAGE
    # Omitting the gauge field cannot smuggle a changed value either.
    r = _put_cp01(client, tokens, insp, cp01, version, numeric_value=13.0)
    assert r.status_code == 422
    assert r.json()["error"]["message"] == EXPIRED_MESSAGE


def test_submit_gate_and_full_flow_with_gauge(client, tokens):
    gauge = _make_gauge(client, tokens)
    insp, cp01 = _gauge_inspection(client, tokens)
    headers = auth(tokens, "inspector01")
    results = []
    for c in insp["checkpoints"]:
        if c["code"] == "CP-01":
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "numeric_value": 12.5, "gauge_id": gauge["id"],
                            "measurement_unit": "mm"})
        else:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "OK"})
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=headers, json={"results": results,
                                          "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    version = r.json()["version"]
    suffix = _suffix()
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers, json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": f"GI-{suffix}"},
                           {"barcode_type": "EXTERNAL", "value": f"GE-{suffix}"},
                           {"barcode_type": "BIN_CARD", "value": f"GB-{suffix}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    attach_barcode_photos(client, headers, insp["id"])
    submit = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                         headers=headers, json={"expected_version": version})
    assert submit.status_code == 200, submit.text

    # Defense in depth: usage row removed behind the API -> submit blocks.
    insp2, cp01b = _gauge_inspection(client, tokens)
    r = _put_cp01(client, tokens, insp2, cp01b, insp2["version"],
                  gauge_id=gauge["id"])
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    others = [{"checkpoint_id": c["checkpoint_id"], "result_value": "OK"}
              for c in insp2["checkpoints"] if c["code"] != "CP-01"]
    r = client.put(f"/api/v1/inspections/{insp2['id']}/checkpoints",
                   headers=headers, json={"results": others,
                                          "expected_version": version})
    version = r.json()["version"]
    r = client.patch(f"/api/v1/inspections/{insp2['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    version = r.json()["version"]
    suffix = _suffix()
    r = client.put(f"/api/v1/inspections/{insp2['id']}/barcodes",
                   headers=headers, json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": f"GI-{suffix}"},
                           {"barcode_type": "EXTERNAL", "value": f"GE-{suffix}"},
                           {"barcode_type": "BIN_CARD", "value": f"GB-{suffix}"}],
                       "expected_version": version})
    version = r.json()["version"]
    attach_barcode_photos(client, headers, insp2["id"])
    from app.database import SessionLocal
    from app.gauge_models import GaugeUsage
    db = SessionLocal()
    try:
        db.query(GaugeUsage).filter_by(
            inspection_id=uuid.UUID(insp2["id"])).delete()
        db.commit()
    finally:
        db.close()
    submit = client.post(f"/api/v1/inspections/{insp2['id']}/submit",
                         headers=headers, json={"expected_version": version})
    assert submit.status_code == 422, submit.text
    assert "gauge:CP-01" in submit.json()["error"]["details"]["missing"]


# ---------------- Certificates ----------------
def test_certificate_upload_validation_and_download(client, tokens):
    gauge = _make_gauge(client, tokens)
    record = client.get(f"/api/v1/gauges/{gauge['id']}/calibrations",
                        headers=auth(tokens, "qm01")).json()[0]
    url = f"/api/v1/gauges/{gauge['id']}/calibrations/{record['id']}/certificate"
    from reportlab.pdfgen import canvas
    _buf = io.BytesIO()
    _c = canvas.Canvas(_buf)
    _c.drawString(72, 720, "test certificate")
    _c.save()
    pdf = _buf.getvalue()
    # Inspector cannot upload.
    assert client.post(url, headers=auth(tokens, "inspector01"), files={
        "file": ("cert.pdf", io.BytesIO(pdf), "application/pdf")
    }).status_code == 403
    # Magic-byte mismatch (declared PDF, actual text) rejected.
    bad = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.pdf", io.BytesIO(b"not a pdf at all"),
                 "application/pdf")})
    assert bad.status_code == 422
    # Disallowed type rejected.
    bad_type = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.exe", io.BytesIO(b"MZ...."),
                 "application/octet-stream")})
    assert bad_type.status_code == 422
    ok = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("my cert.pdf", io.BytesIO(pdf), "application/pdf")})
    assert ok.status_code == 200, ok.text
    cert = ok.json()["certificate"]
    assert cert["content_type"] == "application/pdf"
    assert cert["size_bytes"] == len(pdf)
    assert cert["sha256"]
    # Certificate download is gauges:manage (QE/QM/Admin); the
    # inspector's operational select does not include certificates.
    assert client.get(url, headers=auth(tokens, "inspector01")).status_code == 403
    download = client.get(url, headers=auth(tokens, "qe01"))
    assert download.status_code == 200
    assert download.content == pdf
    assert "attachment" in download.headers["content-disposition"]


# ---------------- Reports + reminders ----------------
def test_expired_upcoming_reports_and_reminders(client, tokens):
    expired = _make_gauge(client, tokens, due_offset=-5, cal_offset=-370)
    due_soon = _make_gauge(client, tokens, due_offset=10)
    far = _make_gauge(client, tokens, due_offset=300)
    inactive_expired = _make_gauge(client, tokens, due_offset=-5,
                                   cal_offset=-370, active=False)

    expired_report = client.get("/api/v1/gauges/expired?page_size=200",
                                headers=auth(tokens, "qm01")).json()
    codes = [g["code"] for g in expired_report["data"]]
    assert expired["code"] in codes
    assert due_soon["code"] not in codes
    assert far["code"] not in codes
    assert inactive_expired["code"] not in codes  # active only by default
    with_inactive = client.get(
        "/api/v1/gauges/expired?page_size=200&include_inactive=true",
        headers=auth(tokens, "admin")).json()
    assert inactive_expired["code"] in [g["code"] for g in with_inactive["data"]]
    assert all(g["calibration_status"] in ("EXPIRED", "INACTIVE")
               for g in expired_report["data"])

    upcoming = client.get("/api/v1/gauges/upcoming?within_days=30&page_size=200",
                          headers=auth(tokens, "qm01")).json()
    codes = [g["code"] for g in upcoming["data"]]
    assert due_soon["code"] in codes
    assert expired["code"] not in codes
    assert far["code"] not in codes
    dues = [g["calibration_due_date"] for g in upcoming["data"]]
    assert dues == sorted(dues)  # soonest first

    # Reminders: in-app notifications to QM/Admin, idempotent on re-run.
    run1 = client.post("/api/v1/gauges/reminders/run",
                       headers=auth(tokens, "qm01"), json={"within_days": 30})
    assert run1.status_code == 200, run1.text
    flagged = [g["code"] for g in run1.json()["gauges_flagged"]]
    assert expired["code"] in flagged and due_soon["code"] in flagged
    assert far["code"] not in flagged
    run2 = client.post("/api/v1/gauges/reminders/run",
                       headers=auth(tokens, "qm01"), json={"within_days": 30})
    assert run2.json()["notifications_created"] == 0
    notifs = client.get("/api/v1/notifications?limit=100",
                        headers=auth(tokens, "qm01")).json()
    rows = notifs["data"] if isinstance(notifs, dict) else notifs
    assert any(expired["code"] in (n.get("title") or "") for n in rows)
    # Inspector cannot run reminders.
    assert client.post("/api/v1/gauges/reminders/run",
                       headers=auth(tokens, "inspector01"),
                       json={"within_days": 30}).status_code == 403
