#!/usr/bin/env python3
"""Automated E2E smoke: supplier -> GRN -> IQC -> FPA -> review ->
release gate -> NG containment -> NCR, via FastAPI TestClient.

Safety: a fresh temp dir is created and DATABASE_URL / STORAGE_DIR are
pointed inside it BEFORE the app is imported, and the resolved DB path
is asserted to live in that temp dir (never backend/fpa.db).

Run (from repo root):
    backend/.venv/bin/python scripts/e2e_smoke_chain.py
Exit code 0 = every step passed, 1 = a step failed (details printed).
Synthetic data only; seeded demo users (admin/inspector01/qe01/qm01/
store01) with the dev seed password, changed on first login as the
API requires.
"""
import io
import os
import sys
import tempfile
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

_TMP = tempfile.mkdtemp(prefix="fpa-e2e-smoke-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/smoke.db"
os.environ["STORAGE_DIR"] = os.path.join(_TMP, "storage")
os.environ["APP_ENV"] = "development"
os.environ["AUTO_CREATE_SCHEMA"] = "1"
os.environ["SEED_DEMO_USERS"] = "1"
os.environ["DEMO_USER_PASSWORD"] = "ChangeMe@123"

# Hard guard: refuse to run against anything but the temp DB.
_db_path = Path(os.environ["DATABASE_URL"].removeprefix("sqlite:///"))
assert str(_db_path).startswith(_TMP), _db_path
assert _db_path.resolve() != (BACKEND / "fpa.db").resolve()

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")
SFX = uuid.uuid4().hex[:8].upper()
RESULTS = []


def check(step, cond, detail=""):
    RESULTS.append((step, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {step}"
          + (f" -- {detail}" if detail else ""))
    if not cond:
        raise AssertionError(f"{step}: {detail}")


def expect(step, resp, status):
    ok = resp.status_code == status
    detail = f"HTTP {resp.status_code} (want {status})"
    if not ok:  # body only on failure, tokens redacted
        import re
        detail += " " + re.sub(r'"access_token":"[^"]+"',
                                '"access_token":"<redacted>"',
                                resp.text[:300])
    check(step, ok, detail)
    return resp.json() if resp.content else {}


def login(client, username):
    r = client.post("/api/v1/auth/login",
                    json={"username": username,
                          "password": "ChangeMe@123"})
    body = expect(f"login {username}", r, 200)
    if body["user"]["must_change_password"]:
        new_pw = "Fpa-Smoke!Quokka-7392-zx"
        expect(f"change-password {username}",
               client.post("/api/v1/auth/change-password",
                           headers={"Authorization":
                                    f"Bearer {body['access_token']}"},
                           json={"current_password": "ChangeMe@123",
                                 "new_password": new_pw}), 200)
        body = expect(f"re-login {username}",
                      client.post("/api/v1/auth/login",
                                  json={"username": username,
                                        "password": new_pw}), 200)
    return {"Authorization": f"Bearer {body['access_token']}"}, body


def upload_photo(client, headers, insp_id, photo_type, checkpoint_id=None):
    payload = {"photo_type": photo_type, "content_type": "image/png"}
    if checkpoint_id:
        payload["checkpoint_id"] = checkpoint_id
    photo = expect(f"photo slot {photo_type}",
                   client.post(f"/api/v1/inspections/{insp_id}/photos",
                               headers=headers, json=payload), 201)
    up = expect(f"photo upload {photo_type}",
                client.post(f"/api/v1/photos/{photo['id']}/upload",
                            headers=headers,
                            files={"file": ("p.png", io.BytesIO(PNG_1PX),
                                            "image/png")}), 200)
    check(f"photo READY {photo_type}", up["upload_status"] == "READY")


def run_fpa(client, insp_h, machine_id, rev_id, batch_id, grade,
            ng_code=None):
    """Create + fill + submit one FPA linked to the material batch."""
    insp = expect("FPA create (material_batch linked)",
                  client.post("/api/v1/inspections", headers=insp_h,
                              json={"machine_id": machine_id,
                                    "part_revision_id": rev_id,
                                    "material_batch_id": batch_id}), 201)
    check("FPA draft has 20 checkpoints", len(insp["checkpoints"]) == 20,
          f"got {len(insp['checkpoints'])}")
    version = insp["version"]
    results, ng_cp_id = [], None
    for c in insp["checkpoints"]:
        if ng_code and c["code"] == ng_code:
            ng_cp_id = c["checkpoint_id"]
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "NG",
                            "remark": "smoke NG: visible flash on rib"})
        else:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "OK"})
    r = expect("FPA checkpoints", client.put(
        f"/api/v1/inspections/{insp['id']}/checkpoints", headers=insp_h,
        json={"results": results, "expected_version": version}), 200)
    version = r["version"]
    grades = expect("surface grades",
                    client.get("/api/v1/surface-grades", headers=insp_h),
                    200)
    grade_id = next(g["id"] for g in grades if g["code"] == grade)
    r = expect(f"FPA grade {grade}", client.patch(
        f"/api/v1/inspections/{insp['id']}", headers=insp_h,
        json={"surface_grade_id": grade_id,
              "expected_version": version}), 200)
    version = r["version"]
    tag = uuid.uuid4().hex[:8]
    r = expect("FPA barcodes", client.put(
        f"/api/v1/inspections/{insp['id']}/barcodes", headers=insp_h,
        json={"barcodes": [
            {"barcode_type": t, "value": f"SMK-{t[:3]}-{tag}"}
            for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
            "expected_version": version}), 200)
    check("barcodes VALID",
          all(b["validation_status"] == "VALID" for b in r["barcodes"]))
    version = r["version"]
    for t in ("INTERNAL", "EXTERNAL", "BIN_CARD"):
        upload_photo(client, insp_h, insp["id"], f"BARCODE_{t}")
    if ng_cp_id:
        upload_photo(client, insp_h, insp["id"], "CHECKPOINT", ng_cp_id)
    submitted = expect("FPA submit", client.post(
        f"/api/v1/inspections/{insp['id']}/submit",
        headers={**insp_h, "Idempotency-Key": f"smoke-{tag}"},
        json={"expected_version": version}), 200)
    return insp, submitted


def main():
    print(f"temp DB: {_db_path} (backend/fpa.db untouched)")
    with TestClient(app) as client:
        admin, _ = login(client, "admin")
        inspector, _ = login(client, "inspector01")
        qe, _ = login(client, "qe01")
        qm, _ = login(client, "qm01")
        store, _ = login(client, "store01")

        machines = expect("machines list", client.get(
            "/api/v1/machines?page_size=200", headers=inspector), 200)
        rows = machines["data"] if isinstance(machines, dict) else machines
        machine = next((m for m in rows if m["code"] == "MLD-11"), rows[0])
        print(f"machine: {machine['code']}")

        # 1) Part (+revision A) -> supplier -> QM approve -> ASL approved
        part = expect("part create", client.post(
            "/api/v1/parts", headers=admin,
            json={"part_number": f"SMK-PN-{SFX}",
                  "name": f"Smoke part {SFX}", "revision_code": "A"}), 201)
        rev_id = part["revisions"][0]["id"]
        supplier = expect("supplier create", client.post(
            "/api/v1/sqm/suppliers", headers=qe,
            json={"legal_name": f"Smoke Vendor {SFX}",
                  "contact_person": "Test Contact",
                  "email": "vendor@example.invalid",
                  "gst_or_tax_id": "27TEST0000A1Z5"}), 201)
        supplier = expect("supplier QM approve", client.post(
            f"/api/v1/sqm/suppliers/{supplier['id']}/status", headers=qm,
            json={"approval_status": "APPROVED",
                  "remarks": "smoke QM approval",
                  "version": supplier["version"]}), 200)
        expect("ASL approved (NORMAL)", client.post(
            f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
            headers=qm,
            json={"part_id": part["id"],
                  "material_category": "RAW_MATERIAL",
                  "inspection_mode": "NORMAL", "is_primary": True,
                  "approval_status": "APPROVED"}), 201)

        # 2) GRN by Store Receiver -> lot pending IQC; gate blocked
        grn = expect("GRN create (store01)", client.post(
            "/api/v1/sqm/grn", headers=store,
            json={"client_event_id": f"grn-{uuid.uuid4()}",
                  "supplier_id": supplier["id"],
                  "invoice_no": f"INV-{SFX}", "po_no": f"PO-{SFX}",
                  "lines": [{"part_id": part["id"],
                             "material_category": "RAW_MATERIAL",
                             "supplier_batch_no": f"SUP-{SFX}",
                             "qty_received": 100, "unit": "KG",
                             "storage_bin": "BIN-A1"}]}), 201)
        batch = grn["batches"][0]
        lot = batch["internal_lot_code"]
        print(f"lot: {lot} iqc_status={batch.get('iqc_status')}")
        gate = expect("release-gate pre-IQC", client.get(
            f"/api/v1/machines/{machine['id']}/release-gate"
            f"?part_id={part['id']}&material_batch_id={batch['id']}",
            headers=qe), 200)
        check("gate blocked pre-IQC (raw material)",
              gate["can_release"] is False and any(
                  x["code"] == "RAW_MATERIAL_NOT_APPROVED"
                  for x in gate["blocking_reasons"]),
              f"state={gate['state']}")

        # 3) IQC by Inspector (not the receiver) -> ACCEPTED -> release
        iqc = expect("IQC start (inspector01)", client.post(
            "/api/v1/sqm/iqc", headers=inspector,
            json={"batch_id": batch["id"], "sample_qty": 10}), 201)
        expect("IQC results OK", client.put(
            f"/api/v1/sqm/iqc/{iqc['id']}/results", headers=inspector,
            json={"results": [
                {"check_label": "Packaging intact",
                 "is_mandatory": True, "verdict": "OK"},
                {"check_label": "Width", "is_mandatory": True,
                 "spec_min": 9.5, "spec_max": 10.5, "unit": "mm",
                 "measured_value": 10.1, "verdict": "OK"}],
                "sample_qty": 10, "inspected_qty": 10,
                "rejected_qty": 0}), 200)
        iqc_done = expect("IQC submit", client.post(
            f"/api/v1/sqm/iqc/{iqc['id']}/submit", headers=inspector,
            json={}), 200)
        check("IQC ACCEPTED", iqc_done["verdict"] == "ACCEPTED"
              and iqc_done["batch_iqc_status"] == "ACCEPTED",
              str({k: iqc_done.get(k) for k in
                   ("verdict", "batch_iqc_status")}))
        released = expect("batch release (QE, full)", client.post(
            f"/api/v1/sqm/batches/{batch['id']}/release", headers=qe,
            json={}), 200)
        check("batch RELEASED qty_available=100",
              released["iqc_status"] == "RELEASED"
              and released["qty_available"] == 100,
              f"{released['iqc_status']} avail={released['qty_available']}")

        # 4) FPA (grade B -> review) -> QE approve -> release gate VALID
        insp, submitted = run_fpa(client, inspector, machine["id"],
                                  rev_id, batch["id"], grade="B")
        check("FPA UNDER_REVIEW (grade B)",
              submitted["status"] == "UNDER_REVIEW",
              submitted["status"])
        queue = expect("reviews queue", client.get(
            "/api/v1/reviews/queue", headers=qe), 200)
        check("FPA in QE queue",
              any(i["id"] == insp["id"] for i in queue["data"]))
        review = expect("QE review APPROVE", client.post(
            f"/api/v1/inspections/{insp['id']}/reviews", headers=qe,
            json={"action": "APPROVE", "comment": "smoke verified"}), 200)
        check("review -> APPROVED", review["to_status"] == "APPROVED")
        detail = expect("FPA detail", client.get(
            f"/api/v1/inspections/{insp['id']}", headers=qe), 200)
        check("valid_until stamped + batch_lot = lot",
              detail["valid_until"] is not None
              and detail["batch_lot"] == lot,
              f"batch_lot={detail['batch_lot']} lot={lot}")

        gate_qs = (f"?part_id={part['id']}&part_revision_id={rev_id}"
                   f"&batch_lot={lot}&material_batch_id={batch['id']}")
        gate = expect("release-gate post-approval", client.get(
            f"/api/v1/machines/{machine['id']}/release-gate{gate_qs}",
            headers=qe), 200)
        check("gate can_release", gate["can_release"] is True
              and gate["state"] in ("VALID", "EXPIRING_SOON"),
              f"state={gate['state']}")
        expect("release-check passes (QE)", client.post(
            f"/api/v1/machines/{machine['id']}/release-check",
            headers=qe,
            json={"part_id": part["id"], "part_revision_id": rev_id,
                  "batch_lot": lot, "material_batch_id": batch["id"]}),
            200)

        # 5) NG FPA on same lot -> REJECTED -> containment hold -> gate
        #    QUARANTINED -> NCR linked -> hold release blocked by NCR
        ng_insp, ng_sub = run_fpa(client, inspector, machine["id"],
                                  rev_id, batch["id"], grade="A",
                                  ng_code="CP-05")
        check("NG FPA REJECTED", ng_sub["status"] == "REJECTED",
              ng_sub["status"])
        hold = expect("containment create from NG inspection",
                      client.post(
                          "/api/v1/containment", headers=inspector,
                          json={"client_event_id":
                                f"evt-{uuid.uuid4().hex}",
                                "inspection_id": ng_insp["id"],
                                "qty_initial": 12,
                                "current_location": "Red Cage B2",
                                "reason": "NG flash on first piece"}), 201)
        check("hold HOLD + traceability prefilled",
              hold["status"] == "HOLD" and hold["batch_lot"] == lot
              and hold["machine_id"] == machine["id"]
              and hold["part_id"] == part["id"],
              f"{hold.get('hold_tag_no')} batch_lot={hold['batch_lot']}")
        hold_detail = expect("containment detail", client.get(
            f"/api/v1/containment/{hold['id']}", headers=qe), 200)
        check("custody ledger HOLD_IN",
              [m["movement_type"]
               for m in hold_detail["movements"]] == ["HOLD_IN"])

        gate = expect("release-gate quarantined", client.get(
            f"/api/v1/machines/{machine['id']}/release-gate{gate_qs}",
            headers=qe), 200)
        check("gate QUARANTINED blocks release",
              gate["state"] == "QUARANTINED"
              and gate["can_release"] is False
              and gate["open_quarantine_count"] >= 1,
              f"state={gate['state']}")
        expect("release-check 409 while quarantined", client.post(
            f"/api/v1/machines/{machine['id']}/release-check",
            headers=qe,
            json={"part_id": part["id"], "part_revision_id": rev_id,
                  "batch_lot": lot, "material_batch_id": batch["id"]}),
            409)

        ncr = expect("NCR create (QE, MAJOR, linked)", client.post(
            "/api/v1/ncr", headers=qe,
            json={"client_event_id": f"evt-{uuid.uuid4().hex}",
                  "inspection_id": ng_insp["id"],
                  "quarantine_id": hold["id"],
                  "machine_id": machine["id"], "part_id": part["id"],
                  "part_revision_id": rev_id, "severity": "MAJOR",
                  "problem_statement":
                      "Flash on moulded edge, batch NG (smoke)",
                  "containment_summary":
                      f"Lot {lot} held {hold['hold_tag_no']}"}), 201)
        check("NCR OPEN D1 full-8D linked both ways",
              ncr["status"] == "OPEN" and ncr["current_stage"] == "D1"
              and ncr["requires_full_8d"]
              and ncr["quarantine_id"] == hold["id"],
              f"{ncr.get('ncr_number')} stage={ncr['current_stage']}")
        hold_now = expect("containment after NCR", client.get(
            f"/api/v1/containment/{hold['id']}", headers=qe), 200)
        check("hold.ncr_id linked", hold_now["ncr_id"] == ncr["id"])
        blocked = client.post(
            f"/api/v1/containment/{hold['id']}/dispose", headers=qe,
            json={"disposition": "RELEASE", "remarks": "try release",
                  "client_event_id": f"evt-{uuid.uuid4().hex}",
                  "expected_version": hold_now["version"]})
        check("hold RELEASE blocked by open NCR (409)",
              blocked.status_code == 409
              and "open NCR" in blocked.text,
              f"HTTP {blocked.status_code} {blocked.text[:200]}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nSMOKE RESULT: {passed}/{len(RESULTS)} checks PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        passed = sum(1 for _, ok, _ in RESULTS if ok)
        print(f"\nSMOKE RESULT: FAIL after {passed} passes -- {exc}")
        sys.exit(1)
