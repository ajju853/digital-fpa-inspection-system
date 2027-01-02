"""E2E20 slice A regressions: core/QMS/SQM/master confirmed bugs.

Unit/service tests use a throwaway in-memory DB; API tests use the
conftest temp DB. Assertions encode the fixed behaviour.
"""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from tests.conftest import (attach_barcode_photos,
                            attach_checkpoint_photo, auth)


def _db():
    from app import (changeover_models, containment_models,  # noqa
                     fpa_trigger_models, gauge_models, models,
                     ncr_models, patrol_models, sqm_models)
    from app.database import Base
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


# ---------------- 1/16: status engine + rule-set keys ----------------

def test_required_photo_review_policy_never_auto_approves():
    from app.services import calculate_status
    cp = {"code": "CP-01", "result_value": "OK", "numeric_value": None,
          "snapshot": {"label": "Surface finish", "is_enabled": True,
                       "is_required": True, "result_type": "PASS_FAIL",
                       "ng_values": ["NG"], "config": {}}}
    barcodes = [{"barcode_type": t, "normalized_value": t,
                 "validation_status": "VALID"}
                for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")]
    rules = {"ng_policy": "REVIEW",
             "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
             "barcode_policy": {"invalid_format": "BLOCK",
                                "duplicate": "WARN"},
             "required_photo_policy": "REVIEW", "rules_configured": True}
    result = calculate_status([cp], barcodes, "A", rules,
                              required_photos_ready=False)
    assert result["status"] == "UNDER_REVIEW"
    assert any(r["code"] == "REQUIRED_PHOTO_PENDING"
               for r in result["reasons"])
    ok = calculate_status([cp], barcodes, "A", rules,
                          required_photos_ready=True)
    assert ok["status"] == "APPROVED"


def test_grade_policy_keys_a_b_c_only():
    from app.deps import ApiError
    from app.routers_master import _validate_rule_set_values
    with pytest.raises(ApiError):
        _validate_rule_set_values({"grade_policy": {"D": "PASS"}})
    _validate_rule_set_values({"grade_policy": {"A": "PASS"}})


def test_gauge_code_serial_union_uniqueness():
    from app.deps import ApiError
    from app.gauge_models import Gauge
    from app.routers_gauges import _validate_gauge_fields
    db = _db()
    db.add(Gauge(code="G-1", name="Mic", gauge_type="MICROMETER",
                 serial_number="S-1"))
    db.commit()
    with pytest.raises(ApiError):  # code == other's serial
        _validate_gauge_fields(db, {"code": "s-1"})
    with pytest.raises(ApiError):  # serial == other's code
        _validate_gauge_fields(db, {"code": "G-2",
                                    "serial_number": "g-1"})
    with pytest.raises(ApiError):  # own code == own serial
        _validate_gauge_fields(db, {"code": "G-3",
                                    "serial_number": "g-3"})
    _validate_gauge_fields(db, {"code": "G-2", "serial_number": "S-2"})


# ---------------- 13/15: IQC verdict ASL + NORMAL sample ----------------

def _iqc_stub(mode="NORMAL", sample=10, inspected=10,
              asl_status="APPROVED"):
    batch = SimpleNamespace(
        expiry_date=None, grn=None,
        supplier=SimpleNamespace(approval_status="APPROVED",
                                 deleted_at=None),
        supplier_material=SimpleNamespace(
            approval_status=asl_status, valid_until=None,
            updated_at=datetime.now(timezone.utc)))
    result = SimpleNamespace(
        spec_min=None, spec_max=None, measured_value=None,
        verdict="OK", is_mandatory=True, check_label="Visual")
    return SimpleNamespace(
        batch=batch, supplier=batch.supplier, inspection_mode=mode,
        results=[result], photos=[], rejected_qty=Decimal("0"),
        inspected_qty=Decimal(str(inspected)),
        sample_qty=Decimal(str(sample)))


def test_iqc_asl_suspended_holds_and_normal_below_sample_holds():
    from app.sqm_service import compute_iqc_verdict
    verdict, reasons = compute_iqc_verdict(
        _iqc_stub(asl_status="SUSPENDED"))
    assert verdict == "ON_HOLD"
    assert any(r["code"] == "ASL_NOT_APPROVED" for r in reasons)
    verdict, reasons = compute_iqc_verdict(
        _iqc_stub(sample=10, inspected=5))
    assert verdict == "ON_HOLD"
    assert any(r["code"] == "INSPECTED_BELOW_SAMPLE" for r in reasons)
    verdict, _ = compute_iqc_verdict(_iqc_stub())
    assert verdict == "ACCEPTED"


def test_scorecard_acceptance_and_repeat_weights_must_be_positive():
    from app.deps import ApiError
    from app.sqm_service import create_scorecard_config
    db = _db()
    user = SimpleNamespace(id=uuid.uuid4())
    with pytest.raises(ApiError):
        create_scorecard_config(db, user, {
            "acceptance_weight": 0, "scar_timeliness_weight": 50,
            "repeat_penalty_weight": 50})
    with pytest.raises(ApiError):
        create_scorecard_config(db, user, {
            "acceptance_weight": 50, "scar_timeliness_weight": 50,
            "repeat_penalty_weight": 0})


# ---------------- 3/8: release candidates ----------------

def test_release_candidates_material_only_and_superseded_excluded():
    from app import models
    from app.release_gate import _approved_candidates
    db = _db()
    area = models.ProductionArea(code="A1", name="Area")
    db.add(area); db.flush()
    machine = models.Machine(area_id=area.id, code="M1", name="M1")
    part = models.Part(part_number="P1", name="Part")
    db.add_all([machine, part]); db.flush()
    rev = models.PartRevision(part_id=part.id, revision_code="A",
                              is_current=True)
    db.add(rev); db.flush()
    lot1, lot2 = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(timezone.utc)
    insp1 = models.Inspection(
        machine_id=machine.id, area_id=area.id,
        part_revision_id=rev.id, template_version_id=uuid.uuid4(),
        inspector_id=uuid.uuid4(), status="APPROVED",
        batch_lot="LOT-1", material_batch_id=lot1, submitted_at=now)
    insp2 = models.Inspection(
        machine_id=machine.id, area_id=area.id,
        part_revision_id=rev.id, template_version_id=uuid.uuid4(),
        inspector_id=uuid.uuid4(), status="APPROVED",
        batch_lot="LOT-2", material_batch_id=lot2, submitted_at=now)
    db.add_all([insp1, insp2]); db.commit()
    material = SimpleNamespace(id=lot1, internal_lot_code="LOT-1",
                               supplier_batch_no="SUP-1")
    rows = _approved_candidates(db, machine.id, part.id,
                                material_batch=material)
    assert [r.id for r in rows] == [insp1.id]
    db.add(models.InspectionRevision(
        inspection_id=insp1.id, superseding_inspection_id=insp2.id,
        revision_number=2, requested_by=uuid.uuid4(), reason="fix",
        status="COMPLETED"))
    db.commit()
    rows = _approved_candidates(db, machine.id, part.id,
                                material_batch=material)
    assert rows == []


# ---------------- 7: closed-from-rejected cannot fulfil ----------------

def test_closed_from_rejected_cannot_fulfil_requirement():
    from app import fpa_trigger_models as tm
    from app import models
    from app.change_trigger import link_inspection
    from app.deps import ApiError
    db = _db()
    area = models.ProductionArea(code="A1", name="Area")
    db.add(area); db.flush()
    machine = models.Machine(area_id=area.id, code="M1", name="M1")
    part = models.Part(part_number="P1", name="Part")
    db.add_all([machine, part]); db.flush()
    rev = models.PartRevision(part_id=part.id, revision_code="A")
    db.add(rev); db.flush()
    user = SimpleNamespace(id=uuid.uuid4(), roles=[])
    now = datetime.now(timezone.utc)

    def make_req():
        req = tm.FpaRequirement(change_event_id=uuid.uuid4(),
                                machine_id=machine.id, area_id=area.id,
                                part_id=part.id, status="PENDING",
                                reasons=["x"])
        db.add(req); db.commit()
        return req

    def make_insp(status):
        insp = models.Inspection(
            machine_id=machine.id, area_id=area.id,
            part_revision_id=rev.id, template_version_id=uuid.uuid4(),
            inspector_id=uuid.uuid4(), status=status,
            batch_lot="L1", submitted_at=now)
        db.add(insp); db.commit()
        return insp

    with pytest.raises(ApiError):
        link_inspection(db, user, make_req(), make_insp("CLOSED"))
    req = make_req()
    link_inspection(db, user, req, make_insp("UNDER_REVIEW"))
    assert req.status == "FULFILLED"


# ---------------- 14: disposition syncs material buckets ----------------

def test_disposition_syncs_material_batch_buckets():
    from app import containment_models as cm
    from app import models, sqm_models as sm
    from app.containment_service import _sync_material_batch
    db = _db()
    part = models.Part(part_number="P1", name="Part")
    db.add(part); db.flush()
    batch = sm.MaterialBatch(
        internal_lot_code="LOT-1", grn_id=uuid.uuid4(),
        supplier_id=uuid.uuid4(), part_id=part.id,
        material_category="RAW_MATERIAL", supplier_batch_no="S1",
        qty_received=Decimal("100"), qty_available=Decimal("60"),
        qty_quarantined=Decimal("40"), qty_consumed=Decimal("0"),
        qty_returned=Decimal("0"), unit="NOS", iqc_status="ACCEPTED")
    db.add(batch); db.flush()
    hold = cm.QuarantineRecord(
        hold_tag_no="H1", client_event_id="e1", part_id=part.id,
        material_batch_id=batch.id, batch_lot="LOT-1",
        qty_initial=Decimal("40"), qty_remaining=Decimal("0"),
        qty_unit="PCS", status="RELEASED", current_location="x",
        reason="r", held_by=uuid.uuid4())
    db.add(hold); db.flush()
    _sync_material_batch(db, hold, "RELEASE", Decimal("40"))
    assert batch.qty_quarantined == 0
    assert batch.qty_available == 100
    assert batch.iqc_status == "RELEASED"
    # scrap moves quarantined -> consumed, balance preserved
    batch.qty_quarantined = Decimal("30")
    batch.qty_available = Decimal("70")
    batch.iqc_status = "ON_HOLD"
    hold.qty_remaining = Decimal("0")
    _sync_material_batch(db, hold, "SCRAP", Decimal("30"))
    assert batch.qty_quarantined == 0
    assert batch.qty_consumed == 30
    assert (batch.qty_available + batch.qty_quarantined
            + batch.qty_consumed + batch.qty_returned) == 100


# ---------------- 9: patrol sync cap prioritisation ----------------

def test_patrol_sync_current_slot_not_starved_by_old_completed():
    from app import models, patrol_models as pm
    from app.patrol_service import sync_patrol_slots
    db = _db()
    area = models.ProductionArea(code="A1", name="Area")
    db.add(area); db.flush()
    machine = models.Machine(area_id=area.id, code="M1", name="M1")
    db.add(machine); db.flush()
    now = datetime.now(timezone.utc)
    db.add(pm.MachineRunningState(
        machine_id=machine.id, status="RUNNING",
        running_since=now - timedelta(days=4)))
    old = now - timedelta(days=3)
    for i in range(1005):
        db.add(pm.PatrolSchedule(
            machine_id=machine.id, area_id=area.id, shift_name="A",
            window_start=old + timedelta(minutes=i),
            window_end=old + timedelta(minutes=i + 30),
            grace_end=old + timedelta(minutes=i + 60),
            status="COMPLETED_OK"))
    current = pm.PatrolSchedule(
        machine_id=machine.id, area_id=area.id, shift_name="A",
        window_start=now - timedelta(minutes=10),
        window_end=now + timedelta(minutes=50),
        grace_end=now + timedelta(minutes=80), status="UPCOMING")
    db.add(current)
    db.commit()
    sync_patrol_slots(db, now_utc=now, force=True, dispatch=False)
    db.refresh(current)
    assert current.status == "DUE"


# ---------------- 12/15: traceability SCAR redaction + genealogy ----

def test_traceability_redacts_scars_and_code_linked_inspections():
    from app import models, ncr_models as nm, sqm_models as sm
    from app.sqm_service import traceability
    db = _db()
    area = models.ProductionArea(code="A1", name="Area")
    supplier = sm.Supplier(supplier_code="SUP1", legal_name="Sup",
                           approval_status="APPROVED")
    part = models.Part(part_number="P1", name="Part")
    db.add_all([area, supplier, part]); db.flush()
    machine = models.Machine(area_id=area.id, code="M1", name="M1")
    rev = models.PartRevision(part_id=part.id, revision_code="A")
    grn = sm.GrnReceipt(grn_number="GRN-1", client_event_id="g1",
                        supplier_id=supplier.id,
                        received_by=uuid.uuid4(), status="ACCEPTED")
    db.add_all([machine, rev, grn]); db.flush()
    batch = sm.MaterialBatch(
        internal_lot_code="LOT-1", grn_id=grn.id,
        supplier_id=supplier.id, part_id=part.id,
        material_category="RAW_MATERIAL", supplier_batch_no="SUP-B1",
        qty_received=Decimal("10"), qty_available=Decimal("10"),
        qty_quarantined=Decimal("0"), qty_consumed=Decimal("0"),
        qty_returned=Decimal("0"), unit="NOS", iqc_status="RELEASED")
    db.add(batch); db.flush()
    db.add(nm.NcrRecord(
        ncr_number="SCAR-2027-0001", client_event_id="s1",
        source_type="IQC_REJECT", ncr_kind="SUPPLIER_SCAR",
        supplier_id=supplier.id, material_batch_id=batch.id,
        part_id=part.id, severity="MAJOR", status="OPEN",
        problem_statement="bad", owner_id=uuid.uuid4(),
        created_by=uuid.uuid4()))
    # code-linked inspection: no material_batch_id, batch_lot names lot
    db.add(models.Inspection(
        machine_id=machine.id, area_id=area.id,
        part_revision_id=rev.id, template_version_id=uuid.uuid4(),
        inspector_id=uuid.uuid4(), status="APPROVED",
        batch_lot="sup-b1", submitted_at=datetime.now(timezone.utc)))
    db.commit()
    redacted = traceability(db, "LOT-1", include_scars=False)
    tree = redacted["trees"][0]
    assert tree["scars"] == []
    assert tree["impact"]["open_scars"] is None
    assert redacted["impact"]["open_scars"] is None
    assert tree["impact"]["fpa_inspections"] == 1  # code-linked
    full = traceability(db, "LOT-1", include_scars=True)
    assert len(full["trees"][0]["scars"]) == 1
    assert full["impact"]["open_scars"] == 1


# ---------------- API: batch required, duplicate policy, superseded --

def _master(client, tokens):
    h = auth(tokens, "inspector01")
    machine = client.get("/api/v1/machines?limit=5",
                         headers=h).json()["data"][0]
    part = client.get("/api/v1/parts?limit=5",
                      headers=h).json()["data"][0]
    grade = next(g for g in client.get(
        "/api/v1/surface-grades", headers=h).json()
        if g["code"] == "A")
    return machine, part["revisions"][0], grade


def _complete_draft(client, tokens, batch_lot=None, ng=False,
                    barcode_tag=None):
    machine, rev, grade = _master(client, tokens)
    h = auth(tokens, "inspector01")
    body = {"machine_id": machine["id"], "part_revision_id": rev["id"]}
    if batch_lot:
        body["batch_lot"] = batch_lot
    r = client.post("/api/v1/inspections", headers=h, json=body)
    assert r.status_code == 201, r.text
    insp = r.json()
    iid, ver = insp["id"], insp["version"]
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
        results[0] = {"checkpoint_id": insp["checkpoints"][0]
                      ["checkpoint_id"], "result_value": "NG",
                      "remark": "flash"}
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


def test_api_submit_requires_batch_lot(client, tokens):
    iid, ver = _complete_draft(client, tokens, batch_lot=None)
    h = auth(tokens, "inspector01")
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": ver})
    assert r.status_code == 422, r.text
    assert "batch_lot" in str(r.json())
    r = client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
        "batch_lot": "LOT-API-1", "expected_version": ver})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": r.json()["version"]})
    assert r.status_code == 200, r.text


def test_api_duplicate_policy_block_and_review(client, tokens):
    tag = uuid.uuid4().hex[:8]
    iid, ver = _complete_draft(client, tokens, batch_lot="LOT-D1",
                               barcode_tag=tag)
    h = auth(tokens, "inspector01")
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": ver})
    assert r.status_code == 200, r.text
    iid2, ver2 = _complete_draft(client, tokens, batch_lot="LOT-D2",
                                 barcode_tag=tag)
    admin = auth(tokens, "admin")
    try:
        r = client.patch(
            "/api/v1/settings/barcode.duplicate_policy",
            headers=admin, json={"value": "BLOCK"})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/v1/inspections/{iid2}/submit",
                        headers=h, json={"expected_version": ver2})
        assert r.status_code == 422, r.text
        assert "barcode_duplicate" in str(r.json())
        r = client.patch(
            "/api/v1/settings/barcode.duplicate_policy",
            headers=admin, json={"value": "REVIEW"})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/v1/inspections/{iid2}/submit",
                        headers=h, json={"expected_version": ver2})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "UNDER_REVIEW"
    finally:
        client.patch("/api/v1/settings/barcode.duplicate_policy",
                     headers=admin, json={"value": "WARN"})


def test_api_superseded_original_only_comment_close(client, tokens):
    iid, ver = _complete_draft(client, tokens, batch_lot="LOT-S1",
                               ng=True)
    h = auth(tokens, "inspector01")
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": ver})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REJECTED"
    qe = auth(tokens, "qe01")
    r = client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                    json={"action": "REQUEST_REVISION",
                          "comment": "correct it"})
    assert r.status_code == 200, r.text
    revision_id = r.json()["revision_inspection_id"]
    detail = client.get(f"/api/v1/inspections/{revision_id}",
                        headers=h).json()
    r = client.post(f"/api/v1/inspections/{revision_id}/submit",
                    headers=h,
                    json={"expected_version": detail["version"]})
    assert r.status_code == 200, r.text
    # original now superseded: approve/escalate blocked, comment ok
    for action in ("APPROVE", "ESCALATE", "REQUEST_REVISION"):
        r = client.post(f"/api/v1/inspections/{iid}/reviews",
                        headers=qe,
                        json={"action": action, "comment": "x"})
        assert r.status_code == 409, (action, r.text)
    r = client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                    json={"action": "COMMENT", "comment": "noted"})
    assert r.status_code == 200, r.text
