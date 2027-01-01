"""SQM Group F core hardening: ASL/supplier QM gates, GRN strict
Decimal + replay + waiver rules, lot label QR/expired whitelist,
IQC template mandatory floor, sample/supplier-blocked accept and
release gates, ON_HOLD re-IQC supersede, COA freeze, SCAR read
scope, supplier PII gating. Synthetic data only, temp DB."""
import io
import uuid

import pytest

from tests.conftest import PNG_1PX, auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier, grn_body,
                                   make_part, make_supplier,
                                   set_status)
from tests.test_sqm_phase2_iqc import OK_RESULTS, setup_lot, sh


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def grn(client, headers, supplier, part, **extra):
    return client.post("/api/v1/sqm/grn", headers=headers,
                       json=grn_body(supplier, part, **extra))


def start(client, tokens, batch, who="inspector01", **extra):
    body = {"batch_id": batch["id"], "sample_qty": 10}
    body.update(extra)
    return client.post("/api/v1/sqm/iqc", headers=auth(tokens, who),
                       json=body)


def put(client, tokens, iqc, results, inspected=10, rejected=0,
        sample=10, who="inspector01"):
    return client.put(
        f"/api/v1/sqm/iqc/{iqc['id']}/results",
        headers=auth(tokens, who),
        json={"results": results, "sample_qty": sample,
              "inspected_qty": inspected, "rejected_qty": rejected})


def submit(client, tokens, iqc, who="inspector01", body=None):
    return client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                       headers=auth(tokens, who), json=body or {})


# ---------------- ASL / supplier QM gates ----------------

def test_qe_asl_approved_or_skip_lot_requires_qm(client, tokens):
    part = make_part(client, tokens, "GF-ASL1")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "GF ASL Vendor"))
    for extra in ({"approval_status": "APPROVED"},
                  {"inspection_mode": "SKIP_LOT"},
                  {"approval_status": "APPROVED",
                   "inspection_mode": "SKIP_LOT"}):
        body = {"part_id": part["id"],
                "material_category": "RAW_MATERIAL",
                "inspection_mode": "NORMAL"}
        body.update(extra)
        r = client.post(
            f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
            headers=auth(tokens, "qe01"), json=body)
        assert r.status_code == 403, (extra, r.text)
    # QE probation NORMAL is fine; QM approved SKIP_LOT is fine.
    r = add_asl(client, tokens, supplier, part,
                inspection_mode="NORMAL")
    assert r.status_code == 201, r.text
    assert r.json()["approval_status"] == "PROBATION"
    part2 = make_part(client, tokens, "GF-ASL2")
    r = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qm01"),
        json={"part_id": part2["id"],
              "material_category": "RAW_MATERIAL",
              "inspection_mode": "SKIP_LOT",
              "approval_status": "APPROVED"})
    assert r.status_code == 201, r.text


def test_probation_supplier_grn_needs_qm_waiver(client, tokens, store):
    part = make_part(client, tokens, "GF-PROB1")
    supplier = make_supplier(client, tokens, "GF Probation Vendor")
    assert supplier["approval_status"] == "PROBATION"
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode="NORMAL")
    assert r.status_code == 201, r.text
    denied = grn(client, sh(store), supplier, part)
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["code"] == "SUPPLIER_NOT_APPROVED"
    # Short waiver reason is not an explanation.
    short = grn(client, auth(tokens, "qm01"), supplier, part,
                waiver_reason="ok")
    assert short.status_code == 422, short.text
    waived = grn(client, auth(tokens, "qm01"), supplier, part,
                 waiver_reason="QM waiver: probation trial lot, "
                               "tightened IQC (test)")
    assert waived.status_code == 201, waived.text
    assert waived.json()["waiver_by"] == tokens["qm01"]["user"]["id"]
    # CONDITIONAL receives without a waiver.
    part2 = make_part(client, tokens, "GF-PROB2")
    supplier2 = make_supplier(client, tokens, "GF Conditional Vendor")
    r = set_status(client, tokens, supplier2, "CONDITIONAL",
                   remarks="Conditional approval (test)")
    assert r.status_code == 200, r.text
    assert add_asl(client, tokens, r.json(), part2,
                   approval_status="APPROVED",
                   inspection_mode="NORMAL").status_code == 201
    ok = grn(client, sh(store), r.json(), part2)
    assert ok.status_code == 201, ok.text
    assert ok.json()["waiver_reason"] is None


def test_status_version_required_and_approved_by_cleared_on_block(
        client, tokens):
    supplier = make_supplier(client, tokens, "GF Version Vendor")
    missing = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/status",
        headers=auth(tokens, "qm01"),
        json={"approval_status": "APPROVED", "remarks": "approve"})
    assert missing.status_code == 422, missing.text
    approved = approve_supplier(client, tokens, supplier)
    assert approved["approved_by"] is not None
    stale = set_status(client, tokens, supplier, "BLOCKED",
                       remarks="stale block attempt")
    assert stale.status_code == 409, stale.text
    blocked = set_status(client, tokens, approved, "BLOCKED",
                         remarks="Blocked for repeat rejects (test)")
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["approval_status"] == "BLOCKED"
    assert blocked.json()["approved_by"] is None
    assert blocked.json()["approved_at"] is None


def test_delete_qm_approved_blocked_and_restore(client, tokens):
    # Fresh PROBATION: QE may delete; restore is QM-only.
    fresh = make_supplier(client, tokens, "GF Fresh Vendor")
    r = client.delete(f"/api/v1/sqm/suppliers/{fresh['id']}",
                      headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert client.post(
        f"/api/v1/sqm/suppliers/{fresh['id']}/restore",
        headers=auth(tokens, "qe01")).status_code == 403
    r = client.post(f"/api/v1/sqm/suppliers/{fresh['id']}/restore",
                    headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    assert r.json()["deleted_at"] is None
    # QM-approved: QE delete blocked even after QM blocks it
    # (approved_by cleared, status decision remains QM's).
    approved = approve_supplier(
        client, tokens, make_supplier(client, tokens, "GF Del Vendor"))
    assert client.delete(
        f"/api/v1/sqm/suppliers/{approved['id']}",
        headers=auth(tokens, "qe01")).status_code == 403
    blocked = set_status(client, tokens, approved, "BLOCKED",
                         remarks="block then delete attempt (test)")
    assert blocked.status_code == 200, blocked.text
    assert client.delete(
        f"/api/v1/sqm/suppliers/{approved['id']}",
        headers=auth(tokens, "qe01")).status_code == 403
    assert client.delete(
        f"/api/v1/sqm/suppliers/{approved['id']}",
        headers=auth(tokens, "qm01")).status_code == 200


def test_asl_restore_gates(client, tokens):
    part = make_part(client, tokens, "GF-ASLR1")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "GF ASLR Vendor"))
    asl = add_asl(client, tokens, supplier, part,
                  approval_status="APPROVED",
                  inspection_mode="NORMAL").json()
    assert client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/{asl['id']}",
        headers=auth(tokens, "qe01")).status_code == 200
    # QE restore to APPROVED blocked; to PROBATION allowed.
    r = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/"
        f"{asl['id']}/restore", headers=auth(tokens, "qe01"),
        json={"approval_status": "APPROVED"})
    assert r.status_code == 403, r.text
    r = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/"
        f"{asl['id']}/restore", headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["approval_status"] == "PROBATION"


# ---------------- GRN strictness / replay / waiver ----------------

def test_grn_qty_decimal_finite_bounds_3dp(client, tokens, store):
    supplier, part, _g, _b = setup_lot(client, tokens, store,
                                       "GF-QTY0")
    for qty in (1.2345, 100000000000, "NaN", "Infinity", -5, 0):
        r = grn(client, sh(store), supplier, part, qty=qty)
        assert r.status_code == 422, (qty, r.text)
    ok = grn(client, sh(store), supplier, part, qty=1.234)
    assert ok.status_code == 201, ok.text
    assert ok.json()["batches"][0]["qty_received"] == 1.234


def test_grn_asl_revision_match(client, tokens, store):
    part = make_part(client, tokens, "GF-REV1")
    # Part creation seeds revision A; add B as the wrong revision.
    r = client.post(f"/api/v1/parts/{part['id']}/revisions",
                    headers=auth(tokens, "admin"),
                    json={"revision_code": "B"})
    assert r.status_code in (200, 201), r.text
    revs = r.json().get("revisions") or part.get("revisions") or []
    assert len(revs) >= 2, revs
    rev_a = next(r for r in revs if r["revision_code"] == "A")
    rev_b = next(r for r in revs if r["revision_code"] == "B")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "GF Rev Vendor"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode="NORMAL",
                part_revision_id=rev_a["id"])
    assert r.status_code == 201, r.text
    # No revision stated / wrong revision: not the approved ASL.
    assert grn(client, sh(store), supplier, part).status_code == 409
    body = grn_body(supplier, part)
    body["lines"][0]["part_revision_id"] = rev_b["id"]
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 409, r.text
    body = grn_body(supplier, part)
    body["lines"][0]["part_revision_id"] = rev_a["id"]
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 201, r.text
    assert r.json()["batches"][0]["part_revision_id"] == rev_a["id"]


def test_grn_replay_payload_mismatch(client, tokens, store):
    supplier, part, _g, _b = setup_lot(client, tokens, store,
                                       "GF-RPL0")
    body = grn_body(supplier, part, event=f"gf-{uuid.uuid4()}")
    first = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert first.status_code == 201, first.text
    replay = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert replay.status_code == 200 and replay.json()["duplicate"]
    changed = dict(body)
    changed["lines"] = [dict(body["lines"][0], qty_received=999)]
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=changed)
    assert r.status_code == 409, r.text
    assert "lines[0].qty_received" in \
        r.json()["error"]["details"]["mismatched_fields"]
    # Same payload, different receiver: not their replay.
    r = client.post("/api/v1/sqm/grn", headers=auth(tokens, "qe01"),
                    json=body)
    assert r.status_code == 409, r.text


def test_waiver_only_when_needed(client, tokens, store):
    supplier, part, _g, _b = setup_lot(client, tokens, store,
                                       "GF-WAV0")
    r = grn(client, auth(tokens, "qm01"), supplier, part,
            waiver_reason="QM waiver that is not needed (test)")
    assert r.status_code == 422, r.text


def test_lot_label_qr_payload_and_expired_red_whitelist(monkeypatch):
    from app import qr_labels
    captured = {}
    real_draw = qr_labels._draw_qr

    def capture(c, payload, x, y, size):
        captured["payload"] = payload
        return real_draw(c, payload, x, y, size)

    monkeypatch.setattr(qr_labels, "_draw_qr", capture)
    base = {"internal_lot_code": "MAT-2026-0007", "grn_number": "GRN-1",
            "supplier_code": "SUP-0001", "supplier_name": "Vendor",
            "part_number": "PN-1", "supplier_batch_no": "B1",
            "qty_received": 10, "qty_quarantined": 10, "unit": "KG",
            "storage_bin": "A1", "expiry_date": "2020-01-01"}
    pdf = qr_labels.render_lot_label_pdf(
        {**base, "iqc_status": "ACCEPTED", "expired": True})
    # QR encodes the MAT code mobile scanning parses.
    assert captured["payload"] == "MAT-2026-0007"
    # Expired ACCEPTED is red EXPIRED, never green.
    assert b"EXPIRED" in pdf and b"DO NOT USE" in pdf
    pdf = qr_labels.render_lot_label_pdf(
        {**base, "iqc_status": "CONSUMED", "expired": False,
         "expiry_date": "2999-01-01"})
    assert b"DO NOT USE" in pdf  # whitelist: not ACCEPTED/RELEASED
    pdf = qr_labels.render_lot_label_pdf(
        {**base, "iqc_status": "ACCEPTED", "expired": False,
         "expiry_date": "2999-01-01"})
    assert b"DO NOT USE" not in pdf


# ---------------- IQC template floor / numeric ----------------

def _make_template(part_id, suffix):
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        template = models.InspectionTemplate(
            code=f"GF-TPL-{suffix}", name=f"GF template {suffix}",
            part_id=uuid.UUID(part_id), is_active=True)
        db.add(template)
        db.flush()
        version = models.InspectionTemplateVersion(
            template_id=template.id, version_number=1,
            status="PUBLISHED")
        db.add(version)
        db.flush()
        for i, (label, rtype, lo, hi, unit) in enumerate((
                ("Packaging intact", "PASS_FAIL", None, None, None),
                ("Width", "NUMERIC", -5, 5, "mm"))):
            cp = models.Checkpoint(code=f"GF{suffix}{i}"[:16],
                                   is_active=True)
            db.add(cp)
            db.flush()
            db.add(models.CheckpointVersion(
                checkpoint_id=cp.id, template_version_id=version.id,
                label=label, result_type=rtype, is_required=True,
                is_enabled=True, sort_order=i, numeric_min=lo,
                numeric_max=hi, unit=unit))
        db.commit()
        return str(template.id)
    finally:
        db.close()


def test_iqc_template_mandatory_floor(client, tokens, store):
    part = make_part(client, tokens, "GF-TPL1")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "GF Tpl Vendor"))
    template_id = _make_template(part["id"], "TPL1")
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED", inspection_mode="NORMAL",
                iqc_template_id=template_id)
    assert r.status_code == 201, r.text
    batch = grn(client, sh(store), supplier, part).json()["batches"][0]
    iqc = start(client, tokens, batch).json()
    width = {"check_label": "Width", "is_mandatory": True,
             "spec_min": -5, "spec_max": 5, "unit": "mm",
             "measured_value": -1.25, "verdict": "OK"}
    pack = {"check_label": "Packaging intact", "is_mandatory": True,
            "verdict": "OK"}
    # Downgrade a mandatory template check: refused on save.
    r = put(client, tokens, iqc,
            [dict(pack, is_mandatory=False), width])
    assert r.status_code == 422, r.text
    # Loosen template spec bounds: refused on save.
    r = put(client, tokens, iqc, [pack, dict(width, spec_max=6)])
    assert r.status_code == 422, r.text
    # Numeric OK without a measurement: refused on save.
    r = put(client, tokens, iqc,
            [pack, dict(width, measured_value=None)])
    assert r.status_code == 422, r.text
    # Omit a mandatory template check: draft saves, submit refuses.
    r = put(client, tokens, iqc, [pack])
    assert r.status_code == 200, r.text
    r = submit(client, tokens, iqc)
    assert r.status_code == 422, r.text
    assert "Width" in r.text
    # Full floor with a negative measured value inside the
    # negative lower bound: accepts.
    r = put(client, tokens, iqc, [pack, width])
    assert r.status_code == 200, r.text
    r = submit(client, tokens, iqc)
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "ACCEPTED"


def test_iqc_numeric_finite_bounds_and_na_single(client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "GF-NUM1")
    iqc = start(client, tokens, batch).json()
    for measured in (1.23456, "NaN", "Infinity", 10000000000):
        r = put(client, tokens, iqc, [
            {"check_label": "Width", "is_mandatory": True,
             "spec_min": -0.05, "spec_max": 0.05, "unit": "mm",
             "measured_value": measured, "verdict": "OK"}])
        assert r.status_code == 422, (measured, r.text)
    # Negative spec + negative measured inside bounds: OK.
    r = put(client, tokens, iqc, [
        {"check_label": "Width", "is_mandatory": True,
         "spec_min": -0.05, "spec_max": 0.05, "unit": "mm",
         "measured_value": -0.01, "verdict": "OK"}])
    assert r.status_code == 200, r.text
    assert submit(client, tokens, iqc).json()["verdict"] == "ACCEPTED"

    # A single NA check never accepts a lot.
    _s, _p, _g, batch2 = setup_lot(client, tokens, store, "GF-NA1")
    iqc2 = start(client, tokens, batch2).json()
    assert put(client, tokens, iqc2, [
        {"check_label": "Visual", "is_mandatory": True,
         "verdict": "NA"}]).status_code == 200
    body = submit(client, tokens, iqc2).json()
    assert body["verdict"] == "ON_HOLD", body
    # Optional-only results cannot submit at all.
    _s, _p, _g, batch3 = setup_lot(client, tokens, store, "GF-NA2")
    iqc3 = start(client, tokens, batch3).json()
    assert put(client, tokens, iqc3, [
        {"check_label": "Visual", "is_mandatory": False,
         "verdict": "NA"}]).status_code == 200
    assert submit(client, tokens, iqc3).status_code == 422


def test_tightened_sample_qty_submit_validation(client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "GF-SMP1",
                                  mode="TIGHTENED", coa=True)
    iqc = start(client, tokens, batch, sample_qty=0).json()
    assert put(client, tokens, iqc, OK_RESULTS, sample=0,
               inspected=10).status_code == 200
    assert submit(client, tokens, iqc).status_code == 422
    assert put(client, tokens, iqc, OK_RESULTS, sample=10,
               inspected=5).status_code == 200
    r = submit(client, tokens, iqc)
    assert r.status_code == 422, r.text  # inspected < sample
    assert put(client, tokens, iqc, OK_RESULTS, sample=10,
               inspected=10).status_code == 200
    r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    data={"kind": "PACKAGING"},
                    files={"file": ("pack.png", io.BytesIO(PNG_1PX),
                                    "image/png")})
    assert r.status_code == 201, r.text
    assert submit(client, tokens, iqc).json()["verdict"] == "ACCEPTED"


# ---------------- supplier blocked / re-IQC / release ----------------

def test_supplier_blocked_after_grn_hold_reiqc_release(
        client, tokens, store):
    supplier, _p, _g, batch = setup_lot(client, tokens, store,
                                        "GF-BLK1")
    blocked = set_status(client, tokens, supplier, "BLOCKED",
                         remarks="Blocked after GRN (test)")
    assert blocked.status_code == 200, blocked.text
    iqc = start(client, tokens, batch).json()
    assert put(client, tokens, iqc, OK_RESULTS).status_code == 200
    body = submit(client, tokens, iqc).json()
    assert body["verdict"] == "ON_HOLD", body
    assert any(x["code"] == "SUPPLIER_NOT_APPROVED"
               for x in body["decision_reasons"])
    hold_id = body["quarantine_id"]
    assert hold_id
    # QM re-approves; a NEW IQC supersedes the held decision.
    current = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                         headers=auth(tokens, "qm01")).json()
    r = set_status(client, tokens, current, "APPROVED",
                   remarks="Re-approved after CAPA (test)")
    assert r.status_code == 200, r.text
    iqc2 = start(client, tokens, batch)
    assert iqc2.status_code == 201, iqc2.text
    assert iqc2.json()["id"] != iqc["id"]
    assert put(client, tokens, iqc2.json(),
               OK_RESULTS).status_code == 200
    body2 = submit(client, tokens, iqc2.json()).json()
    assert body2["verdict"] == "ACCEPTED", body2
    # Open quarantine from the held IQC still blocks release.
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "QUARANTINE_HOLD_OPEN"
    # Four-eyes disposition by QE (holder was the inspector).
    hold = client.get(f"/api/v1/containment/{hold_id}",
                      headers=auth(tokens, "qe01"))
    assert hold.status_code == 200, hold.text
    r = client.post(
        f"/api/v1/containment/{hold_id}/dispose",
        headers=auth(tokens, "qe01"),
        json={"disposition": "RELEASE",
              "remarks": "Re-IQC accepted, supplier re-approved",
              "client_event_id": f"gf-{uuid.uuid4()}",
              "expected_version": hold.json()["version"]})
    assert r.status_code == 200, r.text
    # Disposition bucket sync: RELEASE disposition already moved the
    # lot quarantined -> available and set it RELEASED, so a second
    # batch release is a double-release 409, not another 200.
    r = client.get(f"/api/v1/sqm/batches/{batch['id']}",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert r.json()["iqc_status"] == "RELEASED"
    assert r.json()["qty_quarantined"] == 0
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 409, r.text


def test_supplier_blocked_after_accept_blocks_release(
        client, tokens, store):
    supplier, _p, _g, batch = setup_lot(client, tokens, store,
                                        "GF-BLK2")
    iqc = start(client, tokens, batch).json()
    assert put(client, tokens, iqc, OK_RESULTS).status_code == 200
    assert submit(client, tokens, iqc).json()["verdict"] == "ACCEPTED"
    assert set_status(client, tokens, supplier, "BLOCKED",
                      remarks="Blocked after accept (test)"
                      ).status_code == 200
    r = client.post(f"/api/v1/sqm/batches/{batch['id']}/release",
                    headers=sh(store), json={})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "SUPPLIER_NOT_APPROVED"


# ---------------- replay segregation / COA ----------------

def test_iqc_replay_segregation_and_batch_mismatch(
        client, tokens, store):
    part = make_part(client, tokens, "GF-SEG1")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "GF Seg Vendor"))
    assert add_asl(client, tokens, supplier, part,
                   approval_status="APPROVED",
                   inspection_mode="NORMAL").status_code == 201
    # QE receives; inspector starts IQC with a client event id.
    batch = grn(client, auth(tokens, "qe01"), supplier,
                part).json()["batches"][0]
    event = f"gf-iqc-{uuid.uuid4()}"
    iqc = start(client, tokens, batch, client_event_id=event)
    assert iqc.status_code == 201, iqc.text
    # Receiver replaying the event: segregation 403, no record.
    r = start(client, tokens, batch, who="qe01",
              client_event_id=event)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "SEGREGATION_OF_DUTIES"
    # Another inspector replaying: 403.
    r = start(client, tokens, batch, who="qm01",
              client_event_id=event)
    assert r.status_code == 403, r.text
    # Same inspector, same event, different lot: 409 mismatch.
    batch2 = grn(client, sh(store), supplier,
                 part).json()["batches"][0]
    r = start(client, tokens, batch2, client_event_id=event)
    assert r.status_code == 409, r.text
    # True replay still works.
    r = start(client, tokens, batch, client_event_id=event)
    assert r.status_code == 200 and r.json()["duplicate"] is True
    # Decided submit replay with different qty: 409.
    assert put(client, tokens, iqc.json(),
               OK_RESULTS).status_code == 200
    assert submit(client, tokens, iqc.json()).json()["verdict"] == \
        "ACCEPTED"
    r = submit(client, tokens, iqc.json(), body={"inspected_qty": 9})
    assert r.status_code == 409, r.text
    r = submit(client, tokens, iqc.json(), body={"inspected_qty": 10})
    assert r.status_code == 200 and r.json()["duplicate"] is True


def test_coa_present_iqc_photo_and_coa_freeze(client, tokens, store):
    _s, _p, grn_row, batch = setup_lot(client, tokens, store,
                                       "GF-COA1")
    iqc = start(client, tokens, batch).json()
    assert iqc["coa_present"] is False
    r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/photos",
                    headers=auth(tokens, "inspector01"),
                    data={"kind": "COA"},
                    files={"file": ("coa.png", io.BytesIO(PNG_1PX),
                                    "image/png")})
    assert r.status_code == 201, r.text
    detail = client.get(f"/api/v1/sqm/iqc/{iqc['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["coa_present"] is True
    assert put(client, tokens, iqc, OK_RESULTS).status_code == 200
    assert submit(client, tokens, iqc).json()["verdict"] == "ACCEPTED"
    # GRN COA frozen after the decided IQC (different bytes).
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (2, 2), (10, 200, 30)).save(buf, format="PNG")
    r = client.post(f"/api/v1/sqm/grn/{grn_row['id']}/coa",
                    headers=sh(store),
                    files={"file": ("coa2.png",
                                    io.BytesIO(buf.getvalue()),
                                    "image/png")})
    assert r.status_code == 409, r.text


# ---------------- SCAR scope + PII ----------------

def test_scar_read_scope_restricts_store(client, tokens, store):
    _s, _p, _g, batch = setup_lot(client, tokens, store, "GF-SCAR1")
    iqc = start(client, tokens, batch).json()
    assert put(client, tokens, iqc, [
        {"check_label": "Colour", "is_mandatory": True,
         "verdict": "NG"}], rejected=2).status_code == 200
    decided = submit(client, tokens, iqc).json()
    assert decided["verdict"] == "REJECTED"
    scar = client.post("/api/v1/sqm/scars",
                       headers=auth(tokens, "qe01"),
                       json={"iqc_id": decided["id"],
                             "client_event_id": f"gf-{uuid.uuid4()}"})
    assert scar.status_code == 201, scar.text
    scar_id = scar.json()["id"]
    for headers in (sh(store), auth(tokens, "inspector01")):
        assert client.get("/api/v1/sqm/scars",
                          headers=headers).status_code == 403
        assert client.get(f"/api/v1/sqm/scars/{scar_id}",
                          headers=headers).status_code == 403
    for who in ("qe01", "qm01", "admin"):
        assert client.get("/api/v1/sqm/scars",
                          headers=auth(tokens, who)).status_code == 200
        assert client.get(f"/api/v1/sqm/scars/{scar_id}",
                          headers=auth(tokens, who)).status_code == 200


def test_supplier_pii_gated_to_manage_or_reports(
        client, tokens, store):
    supplier = make_supplier(client, tokens, "GF PII Vendor")
    # QE (sqm:manage) sees PII.
    detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["email"] == "vendor@example.invalid"
    assert detail["gst_or_tax_id"]
    # Admin (sqm:reports) sees PII.
    detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                        headers=auth(tokens, "admin")).json()
    assert detail["email"] == "vendor@example.invalid"
    # Store + Inspector: keys present, values null; no search oracle.
    for headers in (sh(store), auth(tokens, "inspector01")):
        detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                            headers=headers).json()
        for field in ("contact_person", "email", "phone", "address",
                      "gst_or_tax_id"):
            assert detail[field] is None, field
        listed = client.get(
            "/api/v1/sqm/suppliers?search=vendor@example.invalid",
            headers=headers).json()
        assert all(s["id"] != supplier["id"]
                   for s in listed["data"])
    listed = client.get(
        "/api/v1/sqm/suppliers?search=vendor@example.invalid",
        headers=auth(tokens, "qe01")).json()
    assert any(s["id"] == supplier["id"] for s in listed["data"])
