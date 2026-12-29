"""Group C: NCR/CAPA/SCAR integrity gates.

Stage jumps (any severity), escalation reset, universal close
gates, 5-Why shape/lock, effectiveness PASS/FAIL/invalidation,
corrective proof + evidence download, assignee permission, SCAR
re-open escalation + clean-lot criteria, overdue sweep/list.
Synthetic data in the isolated test DB only.
"""
import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import PNG_1PX, auth, login
from tests.test_containment_quarantine_phase2 import fresh
from tests.test_ncr_8d_capa_phase3 import (add_action, complete,
                                           create_ncr, stage, uid,
                                           verify, whys)
from tests.test_sqm_phase3_scorecard_scar import (decide_lot,
                                                  issue_scar,
                                                  setup_supplier)


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def eff(client, tokens, who, nid, result):
    return client.post(f"/api/v1/ncr/{nid}/effectiveness",
                       headers=auth(tokens, who),
                       json={"result": result, "note": f"{result} note"})


def walk(client, tokens, who, nid, targets, **kw):
    for target in targets:
        r = stage(client, tokens, who, nid, target, **kw)
        assert r.status_code == 200, (target, r.text)
    return r


def major_at_d6(client, tokens, tag):
    machine_id, part_id, rev_id, _ = fresh(tag)
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MAJOR",
                      containment_summary="lot held")
    nid = r.json()["id"]
    walk(client, tokens, "qe01", nid, ("D2", "D3", "D4"))
    assert whys(client, tokens, "qe01", nid, 3).status_code == 200
    walk(client, tokens, "qe01", nid, ("D5",))
    action = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                        uid(tokens, "inspector01"), "Fix root cause")
    walk(client, tokens, "qe01", nid, ("D6",))
    return nid, action


def test_minor_no_stage_jump_escalate_resets_containment(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("GCMIN")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR",
                      containment_summary="held",
                      preventive_summary="old note")
    nid = r.json()["id"]
    assert stage(client, tokens, "qe01", nid, "D3").status_code == 409
    assert stage(client, tokens, "qe01", nid, "D8").status_code == 409
    assert stage(client, tokens, "qe01", nid, "D2").status_code == 200
    esc = client.patch(f"/api/v1/ncr/{nid}/severity",
                       headers=auth(tokens, "qe01"),
                       json={"severity": "MAJOR", "reason": "repeat"})
    assert esc.status_code == 200, esc.text
    body = esc.json()
    assert body["current_stage"] == "D1"
    assert body["containment_summary"] is None
    assert body["preventive_summary"] is None
    walk(client, tokens, "qe01", nid, ("D2", "D3"))
    # Containment must be re-confirmed before D4.
    assert stage(client, tokens, "qe01", nid, "D4").status_code == 409
    ok = stage(client, tokens, "qe01", nid, "D4",
               containment_summary="re-contained in Red Cage")
    assert ok.status_code == 200, ok.text


def test_close_blocked_any_unverified_and_fail_minor(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("GCCLOSE")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR")
    nid = r.json()["id"]
    correction = add_action(client, tokens, "qe01", nid, "CORRECTION",
                            uid(tokens, "inspector01"))
    preventive = add_action(client, tokens, "qe01", nid, "PREVENTIVE",
                            uid(tokens, "inspector01"))
    assert complete(client, tokens, "inspector01",
                    correction["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  correction["id"]).status_code == 200
    # Open PREVENTIVE blocks closure even for MINOR.
    blocked = client.post(f"/api/v1/ncr/{nid}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text
    assert "Every action" in blocked.text
    assert complete(client, tokens, "inspector01",
                    preventive["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  preventive["id"]).status_code == 200
    # Effectiveness FAIL blocks MINOR closure too.
    assert eff(client, tokens, "qm01", nid, "FAIL").status_code == 200
    blocked = client.post(f"/api/v1/ncr/{nid}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text
    assert "FAILED" in blocked.text
    # FAIL needs a NEW corrective: adding + verifying it clears
    # the FAIL into a closable state.
    corrective = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                            uid(tokens, "inspector01"))
    detail = client.get(f"/api/v1/ncr/{nid}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["effectiveness_status"] == "NOT_CHECKED"
    assert complete(client, tokens, "inspector01",
                    corrective["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  corrective["id"]).status_code == 200
    closed = client.post(f"/api/v1/ncr/{nid}/close",
                         headers=auth(tokens, "qm01"), json={})
    assert closed.status_code == 200, closed.text


def test_five_why_shape_and_lock_after_d5(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("GCWHY")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MAJOR",
                      containment_summary="held")
    nid = r.json()["id"]

    def put(rows):
        return client.put(f"/api/v1/ncr/{nid}/five-whys",
                          headers=auth(tokens, "qe01"),
                          json={"five_whys": rows})
    # Gap (starts at 2), shallow root, two roots: all 422.
    assert put([{"level": 2, "answer": "a",
                 "is_root_cause": True}]).status_code == 422
    assert put([{"level": 1, "answer": "a", "is_root_cause": True},
                {"level": 2, "answer": "b"}]).status_code == 422
    assert put([{"level": 1, "answer": "a", "is_root_cause": True},
                {"level": 2, "answer": "b",
                 "is_root_cause": True}]).status_code == 422
    assert put([{"level": 1, "answer": "a"},
                {"level": 3, "answer": "c",
                 "is_root_cause": True}]).status_code == 422
    assert whys(client, tokens, "qe01", nid, 3).status_code == 200
    walk(client, tokens, "qe01", nid, ("D2", "D3", "D4", "D5"))
    locked = whys(client, tokens, "qe01", nid, 3)
    assert locked.status_code == 409, locked.text


def test_corrective_proof_evidence_and_assignee(client, tokens, store):
    machine_id, part_id, rev_id, _ = fresh("GCPROOF")
    # Assignee must hold ncr:update_own (Admin/Store cannot).
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR",
                      owner_id=uid(tokens, "admin"))
    assert r.status_code == 422, r.text
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MINOR")
    nid = r.json()["id"]
    for bad_owner in (uid(tokens, "admin"), store["user"]["id"]):
        bad = client.post(f"/api/v1/ncr/{nid}/actions",
                          headers=auth(tokens, "qe01"), json={
                              "action_type": "CORRECTIVE",
                              "description": "x",
                              "owner_id": bad_owner})
        assert bad.status_code == 422, bad.text
    assignees = client.get("/api/v1/ncr/assignees",
                           headers=auth(tokens, "qe01")).json()
    assert all(a["username"] not in ("admin", "store01")
               for a in assignees["data"])

    action = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                        uid(tokens, "inspector01"))
    # Note without photo, and photo without note: both 422.
    no_photo = client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        json={"completion_note": "done"})
    assert no_photo.status_code == 422, no_photo.text
    no_note = client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        files={"file": ("p.png", io.BytesIO(PNG_1PX), "image/png")},
        data={})
    assert no_note.status_code == 422, no_note.text
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    # Evidence download is auth-gated (ncr:read).
    assert client.get(
        f"/api/v1/ncr/actions/{action['id']}/evidence"
    ).status_code == 401
    assert client.get(
        f"/api/v1/ncr/actions/{action['id']}/evidence",
        headers=sh(store)).status_code == 403
    ok = client.get(f"/api/v1/ncr/actions/{action['id']}/evidence",
                    headers=auth(tokens, "admin"))
    assert ok.status_code == 200, ok.text
    assert ok.headers["content-type"].startswith("image/png")
    assert ok.content
    # Reject clears the evidence.
    rejected = client.post(
        f"/api/v1/ncr/actions/{action['id']}/verify",
        headers=auth(tokens, "qe01"),
        json={"outcome": "REJECTED",
              "verification_note": "photo does not prove fix"})
    assert rejected.status_code == 200, rejected.text
    body = rejected.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["evidence_photo_key"] is None
    assert body["evidence_sha256"] is None
    assert body["completion_note"] is None
    assert client.get(
        f"/api/v1/ncr/actions/{action['id']}/evidence",
        headers=auth(tokens, "qe01")).status_code == 404


def test_effectiveness_pass_gates_and_invalidation(client, tokens):
    nid, action = major_at_d6(client, tokens, "GCEFF")
    # PASS before corrective verified (still OPEN): 409.
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 409
    assert complete(client, tokens, "inspector01",
                    action["id"]).status_code == 200
    # DONE is not VERIFIED.
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 409
    assert verify(client, tokens, "qe01",
                  action["id"]).status_code == 200
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 200
    walk(client, tokens, "qe01", nid, ("D7",))
    # Rejecting another action invalidates the PASS.
    preventive = add_action(client, tokens, "qe01", nid, "PREVENTIVE",
                            uid(tokens, "inspector01"))
    assert complete(client, tokens, "inspector01",
                    preventive["id"]).status_code == 200
    rejected = client.post(
        f"/api/v1/ncr/actions/{preventive['id']}/verify",
        headers=auth(tokens, "qe01"),
        json={"outcome": "REJECTED", "verification_note": "not done"})
    assert rejected.status_code == 200, rejected.text
    detail = client.get(f"/api/v1/ncr/{nid}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["effectiveness_status"] == "NOT_CHECKED"
    assert complete(client, tokens, "inspector01",
                    preventive["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  preventive["id"]).status_code == 200
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 200
    # A new corrective invalidates PASS and blocks close.
    extra = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                       uid(tokens, "inspector01"), "Second fix")
    detail = client.get(f"/api/v1/ncr/{nid}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["effectiveness_status"] == "NOT_CHECKED"
    assert complete(client, tokens, "inspector01",
                    extra["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  extra["id"]).status_code == 200
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 200
    ok = stage(client, tokens, "qe01", nid, "D8",
               preventive_summary="CP updated")
    assert ok.status_code == 200, ok.text
    closed = client.post(f"/api/v1/ncr/{nid}/close",
                         headers=auth(tokens, "qm01"), json={})
    assert closed.status_code == 200, closed.text


def test_effectiveness_checker_and_stage_and_fail_new_corrective(
        client, tokens):
    # PASS before D6: verified corrective at D5 still 409.
    machine_id, part_id, rev_id, _ = fresh("GCSTAGE")
    r, _ = create_ncr(client, tokens, "qe01", machine_id, part_id,
                      rev_id, severity="MAJOR",
                      containment_summary="held")
    nid = r.json()["id"]
    walk(client, tokens, "qe01", nid, ("D2", "D3", "D4"))
    assert whys(client, tokens, "qe01", nid, 3).status_code == 200
    walk(client, tokens, "qe01", nid, ("D5",))
    action = add_action(client, tokens, "qe01", nid, "CORRECTIVE",
                        uid(tokens, "qm01"), "QM-owned fix")
    assert complete(client, tokens, "qm01",
                    action["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  action["id"]).status_code == 200
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 403
    walk(client, tokens, "qe01", nid, ("D6",))
    # Checker = corrective owner/completer: four-eyes 403.
    assert eff(client, tokens, "qm01", nid, "PASS").status_code == 403

    # FAIL: old plan cannot be re-PASSed; new corrective required.
    nid2, action2 = major_at_d6(client, tokens, "GCFAIL")
    assert complete(client, tokens, "inspector01",
                    action2["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  action2["id"]).status_code == 200
    fail = eff(client, tokens, "qm01", nid2, "FAIL")
    assert fail.status_code == 200, fail.text
    assert fail.json()["current_stage"] == "D5"
    walk(client, tokens, "qe01", nid2, ("D6",))
    assert eff(client, tokens, "qm01", nid2, "PASS").status_code == 409
    new_action = add_action(client, tokens, "qe01", nid2,
                            "CORRECTIVE", uid(tokens, "inspector01"),
                            "New fix after FAIL")
    assert complete(client, tokens, "inspector01",
                    new_action["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  new_action["id"]).status_code == 200
    assert eff(client, tokens, "qm01", nid2, "PASS").status_code == 200


def pending_lot(client, tokens, store, supplier, part, batch_no,
                label="Width", inspected=10):
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json={
        "client_event_id": f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"],
        "lines": [{"part_id": part["id"],
                   "material_category": "RAW_MATERIAL",
                   "supplier_batch_no": batch_no,
                   "qty_received": 100, "unit": "NOS"}]})
    assert r.status_code == 201, r.text
    batch = r.json()["batches"][0]
    r = client.post("/api/v1/sqm/iqc",
                    headers=auth(tokens, "inspector01"),
                    json={"batch_id": batch["id"], "sample_qty": 10})
    assert r.status_code == 201, r.text
    iqc = r.json()
    r = client.put(f"/api/v1/sqm/iqc/{iqc['id']}/results",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{"check_label": label,
                                    "is_mandatory": True,
                                    "verdict": "OK"}],
                       "sample_qty": 10, "inspected_qty": inspected,
                       "rejected_qty": 0})
    assert r.status_code == 200, r.text
    return batch, iqc


def scar_detail(client, tokens, scar_id):
    r = client.get(f"/api/v1/sqm/scars/{scar_id}",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    return r.json()


def test_scar_defect_validate_clean_lots_reopen_full(
        client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GCSCAR")
    _b, bad = decide_lot(client, tokens, store, supplier, part,
                         "GCSCAR-BAD", ok=False)
    # Free-typed defect that is not the NG check: 422.
    r = issue_scar(client, tokens, bad, defect_category="Height")
    assert r.status_code == 422, r.text
    # Owner without ncr:update_own: 422.
    r = issue_scar(client, tokens, bad,
                   owner_id=uid(tokens, "admin"))
    assert r.status_code == 422, r.text
    r = issue_scar(client, tokens, bad, defect_category="width")
    assert r.status_code == 201, r.text
    scar = r.json()
    assert scar["defect_category"] == "Width"  # canonical NG label
    assert scar["scar_discipline"] == "QUICK_CAPA"

    # Lot received BEFORE monitoring starts (decided after).
    _pb, pending = pending_lot(client, tokens, store, supplier,
                               part, "GCSCAR-PRE")
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"supplier_response_summary": "Die replaced."})
    assert r.status_code == 200, r.text
    correction = add_action(client, tokens, "qe01", scar["id"],
                            "CORRECTION", uid(tokens, "qe01"))
    assert complete(client, tokens, "qe01",
                    correction["id"]).status_code == 200
    assert verify(client, tokens, "qm01",
                  correction["id"]).status_code == 200
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/effectiveness/monitoring",
        headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text

    # Received-before-start lot does not count.
    r = client.post(f"/api/v1/sqm/iqc/{pending['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200, r.text
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_clean_lots_count"] == 0
    # Defect check absent (different label OK): does not count.
    decide_lot(client, tokens, store, supplier, part,
               "GCSCAR-HEIGHT", ok=True, label="Height")
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_clean_lots_count"] == 0
    # Sample not met (inspected 5 of 10): does not count.
    decide_lot(client, tokens, store, supplier, part,
               "GCSCAR-SHORT", ok=True, inspected=5)
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_clean_lots_count"] == 0
    # Wrong revision lot does not count.
    _b, rev_iqc = pending_lot(client, tokens, store, supplier, part,
                              "GCSCAR-REV")
    from app import models as app_models, sqm_models as sm
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        revision = app_models.PartRevision(
            part_id=uuid.UUID(part["id"]), revision_code="GC-REV-B",
            is_current=False)
        db.add(revision)
        db.flush()
        batch = db.query(sm.MaterialBatch).filter_by(
            id=uuid.UUID(_b["id"])).one()
        batch.part_revision_id = revision.id
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/sqm/iqc/{rev_iqc['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.json()["verdict"] == "ACCEPTED", r.text
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_clean_lots_count"] == 0
    # SKIP_LOT (not actually inspected) does not count.
    _b, skip_iqc = pending_lot(client, tokens, store, supplier, part,
                               "GCSCAR-SKIP")
    db = SessionLocal()
    try:
        row = db.get(sm.IqcInspection, uuid.UUID(skip_iqc["id"]))
        row.inspection_mode = "SKIP_LOT"
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/sqm/iqc/{skip_iqc['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    data={"kind": "COA"},
                    files={"file": ("coa.png", io.BytesIO(PNG_1PX),
                                    "image/png")})
    assert r.status_code == 201, r.text
    r = client.post(f"/api/v1/sqm/iqc/{skip_iqc['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.json()["verdict"] == "ACCEPTED", r.text
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_clean_lots_count"] == 0
    # Proper clean lot counts.
    decide_lot(client, tokens, store, supplier, part,
               "GCSCAR-CLEAN-0", ok=True)
    assert scar_detail(client, tokens,
                       scar["id"])["effectiveness_clean_lots_count"] == 1

    # Repeat defect re-opens escalated to FULL_8D at D1, FAIL.
    decide_lot(client, tokens, store, supplier, part,
               "GCSCAR-REPEAT", ok=False)
    reopened = scar_detail(client, tokens, scar["id"])
    assert reopened["status"] == "OPEN"
    assert reopened["scar_discipline"] == "FULL_8D"
    assert reopened["severity"] == "MAJOR"
    assert reopened["current_stage"] == "D1"
    assert reopened["effectiveness_status"] == "FAIL"
    assert reopened["effectiveness_clean_lots_count"] == 0
    blocked = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                          headers=auth(tokens, "qm01"), json={})
    assert blocked.status_code == 409, blocked.text

    # Old verified correction cannot restart monitoring.
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"),
        json={"supplier_response_summary": "New die + SPC."})
    assert r.status_code == 200, r.text
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/effectiveness/monitoring",
        headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409, r.text
    # New corrective verified after re-open restarts monitoring.
    corrective = add_action(client, tokens, "qe01", scar["id"],
                            "CORRECTIVE", uid(tokens, "inspector01"))
    assert complete(client, tokens, "inspector01",
                    corrective["id"]).status_code == 200
    assert verify(client, tokens, "qe01",
                  corrective["id"]).status_code == 200
    assert whys(client, tokens, "qe01", scar["id"], 3).status_code == 200
    r = client.post(
        f"/api/v1/sqm/scars/{scar['id']}/effectiveness/monitoring",
        headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["effectiveness_status"] == "MONITORING"
    # Full 8D walk + 3 clean lots -> PASS -> D8 -> close.
    walk(client, tokens, "qe01", scar["id"],
         ("D2", "D3", "D4", "D5", "D6", "D7"))
    for i in range(3):
        # ASL is TIGHTENED after re-open: COA + sample photo are
        # mandatory for an ACCEPTED verdict.
        _b, iqc = pending_lot(client, tokens, store, supplier, part,
                              f"GCSCAR-CLEAN2-{i}")
        for kind in ("COA", "SAMPLE"):
            r = client.post(
                f"/api/v1/sqm/iqc/{iqc['id']}/photos",
                headers=auth(tokens, "inspector01"),
                data={"kind": kind},
                files={"file": (f"{kind.lower()}.png",
                                io.BytesIO(PNG_1PX), "image/png")})
            assert r.status_code == 201, r.text
        r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                        headers=auth(tokens, "inspector01"), json={})
        assert r.status_code == 200, r.text
        assert r.json()["verdict"] == "ACCEPTED", r.text
    detail = scar_detail(client, tokens, scar["id"])
    assert detail["effectiveness_clean_lots_count"] == 3
    assert detail["effectiveness_status"] == "PASS"
    ok = stage(client, tokens, "qe01", scar["id"], "D8",
               preventive_summary="Supplier CP updated")
    assert ok.status_code == 200, ok.text
    closed = client.post(f"/api/v1/sqm/scars/{scar['id']}/close",
                         headers=auth(tokens, "qm01"), json={})
    assert closed.status_code == 200, closed.text


def test_scar_overdue_filter_pagination_and_sweep_recheck(
        client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GCOVER")
    scars = []
    for i in range(3):
        _b, bad = decide_lot(client, tokens, store, supplier, part,
                             f"GCOVER-BAD-{i}", ok=False)
        r = issue_scar(client, tokens, bad)
        assert r.status_code == 201, r.text
        scars.append(r.json())
    from app import ncr_models as nm, sqm_models as sm
    from app.database import SessionLocal
    past = datetime.now(timezone.utc) - timedelta(days=2)
    db = SessionLocal()
    try:
        for scar in scars[:2]:
            record = db.get(nm.NcrRecord, uuid.UUID(scar["id"]))
            record.supplier_response_due_at = past
        # Stale pending row: response arrives before dispatch.
        stale = scars[0]
        db.add(sm.SqmNotificationOutbox(
            dedupe_key=(f"scar-overdue:{stale['id']}:"
                        f"{past.date().isoformat()}:QUALITY_ENGINEER"),
            ncr_id=uuid.UUID(stale["id"]), kind="SCAR_OVERDUE",
            target_role="QUALITY_ENGINEER", title="stale",
            body="stale", status="PENDING"))
        # Row for a role with no recipients.
        empty = scars[1]
        db.add(sm.SqmNotificationOutbox(
            dedupe_key=(f"scar-overdue:{empty['id']}:"
                        f"{past.date().isoformat()}:NO_SUCH_ROLE"),
            ncr_id=uuid.UUID(empty["id"]), kind="SCAR_OVERDUE",
            target_role="NO_SUCH_ROLE", title="empty",
            body="empty", status="PENDING"))
        db.commit()
        record = db.get(nm.NcrRecord, uuid.UUID(stale["id"]))
        record.supplier_response_received_at = datetime.now(
            timezone.utc)
        record.supplier_response_summary = "replied"
        db.commit()
    finally:
        db.close()
    # Overdue filter before pagination: total is the filtered
    # count (only scars[1] still overdue), page_size=1.
    listed = client.get(
        "/api/v1/sqm/scars?overdue=true&page=1&page_size=1",
        headers=auth(tokens, "qe01")).json()
    assert listed["total"] == 1, listed
    assert listed["data"][0]["id"] == scars[1]["id"]
    db = SessionLocal()
    try:
        rows = {row.target_role: row for row in db.query(
            sm.SqmNotificationOutbox).filter(
                sm.SqmNotificationOutbox.ncr_id.in_(
                    [uuid.UUID(scars[0]["id"]),
                     uuid.UUID(scars[1]["id"])])).all()}
        # Stale QE row for the replied SCAR: FAILED, never SENT.
        stale_rows = [r for r in db.query(sm.SqmNotificationOutbox)
                      .filter_by(ncr_id=uuid.UUID(scars[0]["id"]))
                      .all()]
        assert stale_rows and all(
            r.status == "FAILED" for r in stale_rows)
        # Empty-role row stays PENDING (not SENT).
        assert rows["NO_SUCH_ROLE"].status == "PENDING"
        assert "no active recipients" in (
            rows["NO_SUCH_ROLE"].last_error or "")
        # Real QE/QM rows for the still-overdue SCAR are SENT.
        sent = [r for r in db.query(sm.SqmNotificationOutbox)
                .filter_by(ncr_id=uuid.UUID(scars[1]["id"]),
                           status="SENT").all()]
        assert {r.target_role for r in sent} == {
            "QUALITY_ENGINEER", "QUALITY_MANAGER"}
    finally:
        db.close()
