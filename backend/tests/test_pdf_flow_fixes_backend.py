"""PDF-flow fixes (handover guide): Ch5.4 duplicate/invalid barcode
never auto-approves, 11.1 NG/Reject auto-hold, 9.1/9.3 BLOCKED
supplier cannot be waived into receiving. Synthetic data only."""
import uuid

import pytest

from tests.conftest import (attach_barcode_photos,
                            attach_checkpoint_photo, auth, login)


# ---------------- 1. barcode floor (pure status engine) ----------------

def _cp():
    return {"code": "CP-01", "result_value": "OK", "numeric_value": None,
            "snapshot": {"label": "Surface finish", "is_enabled": True,
                         "is_required": True,
                         "result_type": "PASS_FAIL", "ng_values": ["NG"],
                         "config": {}}}


def _barcodes(status):
    return [{"barcode_type": t, "normalized_value": t,
             "validation_status": status if i == 0 else "VALID"}
            for i, t in enumerate(("INTERNAL", "EXTERNAL", "BIN_CARD"))]


def _rules(barcode_policy):
    return {"ng_policy": "REJECT",
            "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
            "barcode_policy": barcode_policy,
            "required_photo_policy": "BLOCK", "rules_configured": True}


@pytest.mark.parametrize("policy", ["WARN", "REVIEW", "BOGUS", None])
def test_duplicate_barcode_never_auto_approves(policy):
    from app.services import calculate_status
    rules = _rules({"invalid_format": "BLOCK", "duplicate": policy})
    result = calculate_status([_cp()], _barcodes("DUPLICATE_WARNING"),
                              "A", rules)
    assert result["status"] == "UNDER_REVIEW"
    assert any(r["code"] == "BARCODE_DUPLICATE_WARNING"
               for r in result["reasons"])


def test_duplicate_barcode_reject_policy_still_rejects():
    from app.services import calculate_status
    rules = _rules({"invalid_format": "BLOCK", "duplicate": "REJECT"})
    result = calculate_status([_cp()], _barcodes("DUPLICATE_WARNING"),
                              "A", rules)
    assert result["status"] == "REJECTED"


@pytest.mark.parametrize("policy", ["REVIEW", "WARN", "BOGUS", None])
def test_invalid_format_barcode_never_auto_approves(policy):
    from app.services import calculate_status
    rules = _rules({"invalid_format": policy, "duplicate": "REVIEW"})
    result = calculate_status([_cp()], _barcodes("INVALID_FORMAT"),
                              "A", rules)
    assert result["status"] == "UNDER_REVIEW"
    assert any(r["code"] == "BARCODE_INVALID_FORMAT"
               for r in result["reasons"])


def test_invalid_format_block_policy_still_blocks_submit():
    from app.services import calculate_status
    rules = _rules({"invalid_format": "BLOCK", "duplicate": "REVIEW"})
    result = calculate_status([_cp()], _barcodes("INVALID_FORMAT"),
                              "A", rules)
    assert result["status"] is None
    assert "barcode_invalid:INTERNAL" in result["missing"]


def test_duplicate_defaults_are_review():
    from app.models import DEFAULT_RULE_SET
    from app.seed import SETTINGS
    assert DEFAULT_RULE_SET["barcode_policy"]["duplicate"] == "REVIEW"
    assert SETTINGS["barcode.duplicate_policy"][0] == "REVIEW"


# ---------------- API helpers ----------------

def _complete_draft(client, tokens, batch_lot, ng=False,
                    barcode_tag=None):
    h = auth(tokens, "inspector01")
    machine = client.get("/api/v1/machines?limit=5",
                         headers=h).json()["data"][0]
    part = client.get("/api/v1/parts?limit=5",
                      headers=h).json()["data"][0]
    grade = next(g for g in client.get(
        "/api/v1/surface-grades", headers=h).json()
        if g["code"] == "A")
    r = client.post("/api/v1/inspections", headers=h, json={
        "machine_id": machine["id"],
        "part_revision_id": part["revisions"][0]["id"],
        "batch_lot": batch_lot})
    assert r.status_code == 201, r.text
    insp, iid, ver = r.json(), r.json()["id"], r.json()["version"]
    r = client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
        "surface_grade_id": grade["id"], "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    tag = barcode_tag or uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{iid}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": t, "value": f"{t}-{tag}"}
                       for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                       "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    results = [{"checkpoint_id": c["checkpoint_id"],
                "result_value": "OK"} for c in insp["checkpoints"]]
    if ng:
        results[0] = {"checkpoint_id":
                      insp["checkpoints"][0]["checkpoint_id"],
                      "result_value": "NG", "remark": "flash NG"}
    r = client.put(f"/api/v1/inspections/{iid}/checkpoints",
                   headers=h, json={"results": results,
                                    "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    attach_barcode_photos(client, h, iid)
    if ng:
        attach_checkpoint_photo(
            client, h, iid, insp["checkpoints"][0]["checkpoint_id"])
    return iid, ver


def _submit(client, tokens, iid, ver):
    return client.post(f"/api/v1/inspections/{iid}/submit",
                       headers=auth(tokens, "inspector01"),
                       json={"expected_version": ver})


def _holds(inspection_id):
    from app import containment_models as cm
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        rows = (db.query(cm.QuarantineRecord)
                .filter_by(inspection_id=uuid.UUID(inspection_id))
                .all())
        return [{"id": str(r.id), "hold_tag_no": r.hold_tag_no,
                 "batch_lot": r.batch_lot, "status": r.status,
                 "qty_initial": float(r.qty_initial),
                 "client_event_id": r.client_event_id,
                 "reason": r.reason,
                 "material_batch_id": (str(r.material_batch_id)
                                       if r.material_batch_id else None)}
                for r in rows]
    finally:
        db.close()


def test_api_duplicate_submit_under_review_even_with_warn_setting(
        client, tokens):
    tag = uuid.uuid4().hex[:8]
    iid, ver = _complete_draft(client, tokens, "LOT-PDF-DUP-1",
                               barcode_tag=tag)
    assert _submit(client, tokens, iid, ver).status_code == 200
    iid2, ver2 = _complete_draft(client, tokens, "LOT-PDF-DUP-2",
                                 barcode_tag=tag)
    admin = auth(tokens, "admin")
    try:
        r = client.patch("/api/v1/settings/barcode.duplicate_policy",
                         headers=admin, json={"value": "WARN"})
        assert r.status_code == 200, r.text
        r = _submit(client, tokens, iid2, ver2)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "UNDER_REVIEW"  # never APPROVED
        assert "BARCODE_DUPLICATE_WARNING" in [
            x["code"] for x in r.json()["status_reasons"]]
    finally:
        client.patch("/api/v1/settings/barcode.duplicate_policy",
                     headers=admin, json={"value": "REVIEW"})


# ---------------- 2. NG auto-hold ----------------

def test_ng_submit_auto_hold_once_and_qe_confirm_no_duplicate(
        client, tokens):
    iid, ver = _complete_draft(client, tokens, "LOT-PDF-NG-1", ng=True)
    r = _submit(client, tokens, iid, ver)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REJECTED"
    holds = _holds(iid)
    assert len(holds) == 1
    assert holds[0]["batch_lot"] == "LOT-PDF-NG-1"
    assert holds[0]["status"] == "HOLD"
    assert holds[0]["client_event_id"] == f"auto-ng:{iid}"
    # qty: inspection has no quantity, schema CHECK qty>0 -> 1 PCS
    # minimum with the unknown-quantity caveat in the reason.
    assert holds[0]["qty_initial"] == 1
    assert "NOT recorded" in holds[0]["reason"]
    # audit entry exists
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        audits = [a for a in db.query(models.AuditLog).filter_by(
            action="QUARANTINE_CREATED",
            entity_id=uuid.UUID(holds[0]["id"])).all()]
        assert len(audits) == 1
        assert audits[0].after["auto"] is True
        assert audits[0].after["qty_unknown"] is True
    finally:
        db.close()
    # QE confirm of the auto-reject: still exactly one hold.
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "REJECT_CONFIRM",
                          "comment": "NG confirmed"})
    assert r.status_code == 200, r.text
    assert len(_holds(iid)) == 1
    # Repeat confirm is refused and still creates no second hold.
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "REJECT_CONFIRM",
                          "comment": "again"})
    assert r.status_code == 409, r.text
    assert len(_holds(iid)) == 1


def test_qe_reject_from_under_review_auto_hold_and_rereject_once(
        client, tokens):
    iid, ver = _complete_draft(client, tokens, "LOT-PDF-QE-1")
    r = _submit(client, tokens, iid, ver)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "UNDER_REVIEW"
    assert _holds(iid) == []
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "REJECT_CONFIRM",
                          "comment": "QE reject: defect found"})
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "REJECTED"
    holds = _holds(iid)
    assert len(holds) == 1
    assert holds[0]["batch_lot"] == "LOT-PDF-QE-1"
    # Escalate then re-reject: no duplicate hold.
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qe01"),
                    json={"action": "ESCALATE",
                          "comment": "QM please re-check"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qm01"),
                    json={"action": "REJECT_CONFIRM",
                          "comment": "QM confirms reject"})
    assert r.status_code == 200, r.text
    assert len(_holds(iid)) == 1


def test_manual_hold_already_exists_qe_reject_skips_auto(
        client, tokens):
    iid, ver = _complete_draft(client, tokens, "LOT-PDF-MAN-1")
    r = _submit(client, tokens, iid, ver)
    assert r.json()["status"] == "UNDER_REVIEW"
    detail = client.get(f"/api/v1/inspections/{iid}",
                        headers=auth(tokens, "qe01")).json()
    r = client.post("/api/v1/containment",
                    headers=auth(tokens, "qe01"), json={
                        "client_event_id": f"manual-{uuid.uuid4().hex}",
                        "inspection_id": iid,
                        "qty_initial": 25, "qty_unit": "PCS",
                        "current_location": "Red cage",
                        "reason": "manual hold before QE decision"})
    assert r.status_code == 201, r.text
    assert detail["batch_lot"] == "LOT-PDF-MAN-1"
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qm01"),
                    json={"action": "REJECT_CONFIRM",
                          "comment": "reject; manual hold stands"})
    assert r.status_code == 200, r.text
    holds = _holds(iid)
    assert len(holds) == 1
    assert holds[0]["qty_initial"] == 25  # manual, not auto 1 PCS


# ---------------- 3. blocked supplier waiver ----------------

@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def _sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def _supplier_part_asl(client, tokens, suffix, supplier_status=None,
                       asl_status="APPROVED"):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"PDF-PN-{suffix}",
                          "name": f"PDF part {suffix}"})
    assert r.status_code in (200, 201), r.text
    part = r.json()
    r = client.post("/api/v1/sqm/suppliers",
                    headers=auth(tokens, "qe01"),
                    json={"legal_name": f"PDF Vendor {suffix}",
                          "contact_person": "Test",
                          "email": "vendor@example.invalid",
                          "gst_or_tax_id": "27TEST0000A1Z5"})
    assert r.status_code == 201, r.text
    supplier = r.json()
    who = "qm01" if asl_status == "APPROVED" else "qe01"
    r = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, who),
        json={"part_id": part["id"],
              "material_category": "RAW_MATERIAL",
              "inspection_mode": "TIGHTENED", "is_primary": True,
              "approval_status": asl_status})
    assert r.status_code == 201, r.text
    asl = r.json()
    if supplier_status:
        r = client.post(
            f"/api/v1/sqm/suppliers/{supplier['id']}/status",
            headers=auth(tokens, "qm01"),
            json={"approval_status": supplier_status,
                  "remarks": "QM decision (test)",
                  "version": supplier["version"]})
        assert r.status_code == 200, r.text
        supplier = r.json()
    return supplier, part, asl


def _grn(supplier, part, **extra):
    body = {"client_event_id": f"grn-{uuid.uuid4()}",
            "supplier_id": supplier["id"],
            "lines": [{"part_id": part["id"],
                       "material_category": "RAW_MATERIAL",
                       "supplier_batch_no": "SUP-BATCH-PDF",
                       "qty_received": 10, "unit": "KG",
                       "storage_bin": "BIN-A1"}]}
    body.update(extra)
    return body


def test_blocked_supplier_qm_waiver_still_409(client, tokens, store):
    supplier, part, _asl = _supplier_part_asl(
        client, tokens, "BLK", supplier_status="BLOCKED")
    for headers in (_sh(store), auth(tokens, "qe01"),
                    auth(tokens, "qm01")):
        r = client.post(
            "/api/v1/sqm/grn", headers=headers,
            json=_grn(supplier, part,
                      waiver_reason="QM waiver: sole source, "
                                    "100% IQC (test)"))
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "SUPPLIER_BLOCKED"
    # Nothing was received.
    lots = client.get(
        f"/api/v1/sqm/batches?supplier_id={supplier['id']}",
        headers=auth(tokens, "qe01")).json()
    assert lots["total"] == 0


def test_probation_supplier_qm_waiver_still_works(
        client, tokens, store):
    supplier, part, _asl = _supplier_part_asl(client, tokens, "PROB")
    assert supplier["approval_status"] == "PROBATION"
    denied = client.post("/api/v1/sqm/grn", headers=_sh(store),
                         json=_grn(supplier, part))
    assert denied.status_code == 409, denied.text
    waived = client.post(
        "/api/v1/sqm/grn", headers=auth(tokens, "qm01"),
        json=_grn(supplier, part,
                  waiver_reason="QM waiver: probation vendor, "
                                "100% IQC (test)"))
    assert waived.status_code == 201, waived.text
    assert waived.json()["waiver_reason"]


def test_suspended_asl_qm_waiver_still_works(client, tokens, store):
    supplier, part, asl = _supplier_part_asl(
        client, tokens, "SUSP", supplier_status="APPROVED")
    r = client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/{asl['id']}",
        headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert r.json()["approval_status"] == "SUSPENDED"
    denied = client.post("/api/v1/sqm/grn", headers=_sh(store),
                         json=_grn(supplier, part))
    assert denied.status_code == 409, denied.text
    waived = client.post(
        "/api/v1/sqm/grn", headers=auth(tokens, "qm01"),
        json=_grn(supplier, part,
                  waiver_reason="QM waiver: ASL suspended, "
                                "one lot 100% IQC (test)"))
    assert waived.status_code == 201, waived.text


def test_blocked_after_waiver_grn_not_acceptable_unit():
    """_supplier_accept_block: BLOCKED is never waived downstream,
    PROBATION waiver still is."""
    from types import SimpleNamespace

    from app.sqm_service import _supplier_accept_block
    grn = SimpleNamespace(waiver_by=uuid.uuid4(),
                          waiver_reason="waived at GRN")
    batch = SimpleNamespace(grn=grn)
    blocked = SimpleNamespace(approval_status="BLOCKED",
                              deleted_at=None)
    probation = SimpleNamespace(approval_status="PROBATION",
                                deleted_at=None)
    assert _supplier_accept_block(batch, blocked) == "BLOCKED"
    assert _supplier_accept_block(batch, probation) is None
