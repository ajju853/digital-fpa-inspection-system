"""SQM Phase 1: suppliers + ASL + GRN + material lots (internal V1).

Covers: PROBATION/UNRATED/No-Data creation, score-override refusal,
optimistic 409, QM-only status with mandatory remarks, ASL unique +
soft-suspend, ASL guard (missing/suspended/expired -> 409), BLOCKED
supplier GRN rejection + QM waiver (receiver cannot self-waive),
idempotent GRN, qty-balance CHECK at DB level, soft-delete supplier,
RBAC (STORE_RECEIVER receives only; Inspector cannot receive or
approve; Admin view-only), COA upload validation, lot label PDF,
denied-attempt audit. Synthetic data only.
"""
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import PNG_1PX, auth, login


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def make_part(client, tokens, suffix):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"SQM-PN-{suffix}",
                          "name": f"SQM part {suffix}"})
    assert r.status_code in (200, 201), r.text
    return r.json()


def make_supplier(client, tokens, name, who="qe01"):
    r = client.post("/api/v1/sqm/suppliers",
                    headers=auth(tokens, who),
                    json={"legal_name": name,
                          "contact_person": "Test Contact",
                          "email": "vendor@example.invalid",
                          "gst_or_tax_id": "27TEST0000A1Z5"})
    assert r.status_code == 201, r.text
    return r.json()


def set_status(client, tokens, supplier, status, who="qm01",
               remarks="QM decision (test)"):
    return client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/status",
        headers=auth(tokens, who),
        json={"approval_status": status, "remarks": remarks,
              "version": supplier["version"]})


def approve_supplier(client, tokens, supplier):
    r = set_status(client, tokens, supplier, "APPROVED")
    assert r.status_code == 200, r.text
    return r.json()


def add_asl(client, tokens, supplier, part, category="RAW_MATERIAL",
            who="qe01", **extra):
    body = {"part_id": part["id"], "material_category": category,
            "inspection_mode": "TIGHTENED", "is_primary": True}
    body.update(extra)
    # APPROVED ASL / SKIP_LOT creation is QM-only (Group F gate);
    # helpers that need those go through QM unless told otherwise.
    if who == "qe01" and (body.get("approval_status") == "APPROVED"
                          or body.get("inspection_mode") == "SKIP_LOT"):
        who = "qm01"
    return client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, who), json=body)


def grn_body(supplier, part, event=None, qty=100, **extra):
    body = {
        "client_event_id": event or f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"],
        "invoice_no": "INV-TEST-1", "po_no": "PO-TEST-1",
        "lines": [{"part_id": part["id"],
                   "material_category": "RAW_MATERIAL",
                   "supplier_batch_no": "SUP-BATCH-1",
                   "qty_received": qty, "unit": "KG",
                   "storage_bin": "BIN-A1"}],
    }
    body.update(extra)
    return body


def audit_actions():
    from app.database import SessionLocal
    from app import models
    db = SessionLocal()
    try:
        return [a.action for a in db.query(models.AuditLog)
                .order_by(models.AuditLog.created_at).all()]
    finally:
        db.close()


def approved_setup(client, tokens, suffix):
    part = make_part(client, tokens, suffix)
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens,
                                      f"Vendor {suffix}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED")
    assert r.status_code == 201, r.text
    return supplier, part, r.json()


# ---------------- supplier master ----------------

def test_create_supplier_probation_unrated_no_fake_score(
        client, tokens):
    supplier = make_supplier(client, tokens, "Alpha Polymers")
    assert supplier["supplier_code"].startswith("SUP-")
    assert supplier["approval_status"] == "PROBATION"
    assert supplier["quality_tier"] == "UNRATED"
    assert supplier["cached_score"] is None
    assert supplier["score_label"] == "No IQC data"
    assert supplier["external_portal_enabled"] is False
    detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                        headers=auth(tokens, "inspector01"))
    assert detail.status_code == 200
    assert detail.json()["scorecard"] is None
    # Inspector has no sqm:reports: metrics hidden, honest label
    assert detail.json()["scorecard_label"] == "No Data"


def test_score_and_status_override_refused(client, tokens):
    for field, value in (("cached_score", 100),
                         ("quality_tier", "A"),
                         ("approval_status", "APPROVED"),
                         ("external_portal_enabled", True)):
        r = client.post("/api/v1/sqm/suppliers",
                        headers=auth(tokens, "qe01"),
                        json={"legal_name": "Forged Vendor",
                              field: value})
        assert r.status_code == 422, (field, r.text)
    supplier = make_supplier(client, tokens, "Patch Guard Vendor")
    r = client.patch(f"/api/v1/sqm/suppliers/{supplier['id']}",
                     headers=auth(tokens, "qe01"),
                     json={"version": supplier["version"],
                           "cached_score": 99})
    assert r.status_code == 422, r.text


def test_optimistic_lock_409_and_denied_audit(client, tokens):
    supplier = make_supplier(client, tokens, "Versioned Vendor")
    ok = client.patch(f"/api/v1/sqm/suppliers/{supplier['id']}",
                      headers=auth(tokens, "qe01"),
                      json={"version": supplier["version"],
                            "phone": "+91-9000000000"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["version"] == supplier["version"] + 1
    stale = client.patch(f"/api/v1/sqm/suppliers/{supplier['id']}",
                         headers=auth(tokens, "qe01"),
                         json={"version": supplier["version"],
                               "phone": "+91-9111111111"})
    assert stale.status_code == 409, stale.text
    assert "SQM_DENIED" in audit_actions()


def test_status_qm_only_mandatory_remarks(client, tokens, store):
    supplier = make_supplier(client, tokens, "Status Vendor")
    for who in ("inspector01", "qe01", "admin"):
        r = set_status(client, tokens, supplier, "APPROVED", who=who)
        assert r.status_code == 403, (who, r.text)
    r = client.post(f"/api/v1/sqm/suppliers/{supplier['id']}/status",
                    headers=sh(store),
                    json={"approval_status": "APPROVED",
                          "remarks": "store tries",
                          "version": supplier["version"]})
    assert r.status_code == 403, r.text
    no_remarks = client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/status",
        headers=auth(tokens, "qm01"),
        json={"approval_status": "APPROVED", "remarks": "  ",
              "version": supplier["version"]})
    assert no_remarks.status_code == 422, no_remarks.text
    approved = approve_supplier(client, tokens, supplier)
    assert approved["approval_status"] == "APPROVED"
    assert approved["approved_by"] is not None
    assert approved["approved_at"] is not None
    assert "SUPPLIER_STATUS_CHANGED" in audit_actions()
    assert "SQM_DENIED" in audit_actions()


def test_supplier_soft_delete_keeps_history(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "DEL1")
    grn = client.post("/api/v1/sqm/grn", headers=sh(store),
                      json=grn_body(supplier, part))
    assert grn.status_code == 201, grn.text
    # QM-approved supplier: QE delete is blocked, QM deletes.
    assert client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}",
        headers=auth(tokens, "qe01")).status_code == 403
    deleted = client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}",
        headers=auth(tokens, "qm01"))
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted_at"] is not None
    gone = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                      headers=auth(tokens, "qe01"))
    assert gone.status_code == 404
    listed = client.get("/api/v1/sqm/suppliers?search=Vendor DEL1",
                        headers=auth(tokens, "qe01")).json()
    assert listed["total"] == 0
    # GRN history still resolves its (soft-deleted) vendor.
    history = client.get(f"/api/v1/sqm/grn/{grn.json()['id']}",
                         headers=auth(tokens, "qe01"))
    assert history.status_code == 200
    assert history.json()["supplier_code"] == supplier["supplier_code"]


# ---------------- ASL ----------------

def test_asl_unique_and_soft_suspend(client, tokens):
    supplier, part, asl = approved_setup(client, tokens, "ASL1")
    dup = add_asl(client, tokens, supplier, part)
    assert dup.status_code == 409, dup.text
    lookup = client.get(f"/api/v1/sqm/materials/{part['id']}/suppliers",
                        headers=auth(tokens, "inspector01"))
    assert lookup.status_code == 200
    assert lookup.json()["total"] == 1
    assert lookup.json()["data"][0]["inspection_mode"] == "TIGHTENED"
    suspended = client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/{asl['id']}",
        headers=auth(tokens, "qe01"))
    assert suspended.status_code == 200, suspended.text
    assert suspended.json()["approval_status"] == "SUSPENDED"
    rows = client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qe01")).json()
    assert rows["total"] == 1  # row preserved, only suspended


def test_asl_guard_missing_suspended_expired(client, tokens, store):
    part = make_part(client, tokens, "GUARD1")
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens, "Guard Vendor"))
    missing = client.post("/api/v1/sqm/grn", headers=sh(store),
                          json=grn_body(supplier, part))
    assert missing.status_code == 409, missing.text
    assert missing.json()["error"]["code"] == "ASL_NOT_APPROVED"

    asl = add_asl(client, tokens, supplier, part,
                  approval_status="APPROVED").json()
    client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/{asl['id']}",
        headers=auth(tokens, "qe01"))
    suspended = client.post("/api/v1/sqm/grn", headers=sh(store),
                            json=grn_body(supplier, part))
    assert suspended.status_code == 409, suspended.text

    part2 = make_part(client, tokens, "GUARD2")
    expired = add_asl(
        client, tokens, supplier, part2, approval_status="APPROVED",
        valid_until=(date.today() - timedelta(days=1)).isoformat())
    assert expired.status_code == 201, expired.text
    r = client.post("/api/v1/sqm/grn", headers=sh(store),
                    json=grn_body(supplier, part2))
    assert r.status_code == 409, r.text
    assert "SQM_DENIED" in audit_actions()


# ---------------- GRN / batches ----------------

def test_grn_happy_path_lot_pending_iqc_quarantined(
        client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "GRN1")
    r = client.post("/api/v1/sqm/grn", headers=sh(store),
                    json=grn_body(supplier, part, qty=250))
    assert r.status_code == 201, r.text
    grn = r.json()
    assert grn["grn_number"].startswith("GRN-")
    assert grn["duplicate"] is False
    assert grn["received_by"] == store["user"]["id"]
    batch = grn["batches"][0]
    assert batch["internal_lot_code"].startswith("MAT-")
    assert batch["iqc_status"] == "PENDING_IQC"
    assert batch["qty_received"] == 250
    assert batch["qty_quarantined"] == 250
    assert batch["qty_available"] == 0
    assert "GRN_CREATED" in audit_actions()
    lots = client.get(
        f"/api/v1/sqm/batches?supplier_id={supplier['id']}",
        headers=auth(tokens, "inspector01")).json()
    assert lots["total"] == 1


def test_grn_idempotent_replay(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "IDEM1")
    body = grn_body(supplier, part, event=f"idem-{uuid.uuid4()}")
    first = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert first.status_code == 201, first.text
    replay = client.post("/api/v1/sqm/grn", headers=sh(store),
                         json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["duplicate"] is True
    assert replay.json()["id"] == first.json()["id"]
    assert replay.json()["grn_number"] == first.json()["grn_number"]
    lots = client.get(
        f"/api/v1/sqm/batches?supplier_id={supplier['id']}",
        headers=auth(tokens, "qe01")).json()
    assert lots["total"] == 1


def test_blocked_supplier_grn_and_qm_waiver(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "BLK1")
    blocked = set_status(client, tokens, supplier, "BLOCKED",
                         remarks="Repeated IQC rejects (test)")
    assert blocked.status_code == 200, blocked.text

    denied = client.post("/api/v1/sqm/grn", headers=sh(store),
                         json=grn_body(supplier, part))
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["code"] == "SUPPLIER_BLOCKED"

    # Receiver cannot self-waive; QE cannot waive either.
    for headers in (sh(store), auth(tokens, "qe01")):
        r = client.post("/api/v1/sqm/grn", headers=headers,
                        json=grn_body(supplier, part,
                                      waiver_reason="urgent line stop"))
        assert r.status_code == 403, r.text

    waived = client.post(
        "/api/v1/sqm/grn", headers=auth(tokens, "qm01"),
        json=grn_body(supplier, part,
                      waiver_reason="QM waiver: sole-source resin, "
                                    "100% IQC (test)"))
    assert waived.status_code == 201, waived.text
    assert waived.json()["waiver_reason"]
    assert waived.json()["waiver_by"] == tokens["qm01"]["user"]["id"]
    actions = audit_actions()
    assert "GRN_WAIVER_GRANTED" in actions
    assert "SQM_DENIED" in actions


def test_qty_balance_check_constraint_db_level(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "QTY1")
    grn = client.post("/api/v1/sqm/grn", headers=sh(store),
                      json=grn_body(supplier, part, qty=10)).json()
    batch_id = uuid.UUID(grn["batches"][0]["id"])
    from app import sqm_models as sm
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        batch = db.query(sm.MaterialBatch).filter_by(
            id=batch_id).first()
        batch.qty_available = 5  # breaks received = sum of buckets
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        batch = db.query(sm.MaterialBatch).filter_by(
            id=batch_id).first()
        batch.qty_quarantined = -1
        batch.qty_available = 11
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_batch_label_pdf(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "LBL1")
    grn = client.post("/api/v1/sqm/grn", headers=sh(store),
                      json=grn_body(supplier, part)).json()
    batch = grn["batches"][0]
    r = client.get(f"/api/v1/sqm/batches/{batch['id']}/label-pdf",
                   headers=sh(store))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF")
    assert batch["internal_lot_code"].encode() in r.content
    assert b"PENDING IQC" in r.content
    assert "BATCH_LABEL_GENERATED" in audit_actions()


def test_coa_upload_validation_and_download(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "COA1")
    grn = client.post("/api/v1/sqm/grn", headers=sh(store),
                      json=grn_body(supplier, part)).json()
    bad = client.post(
        f"/api/v1/sqm/grn/{grn['id']}/coa", headers=sh(store),
        files={"file": ("coa.pdf", b"not a pdf", "application/pdf")})
    assert bad.status_code == 422, bad.text
    ok = client.post(
        f"/api/v1/sqm/grn/{grn['id']}/coa", headers=sh(store),
        files={"file": ("coa.png", PNG_1PX, "image/png")})
    assert ok.status_code == 200, ok.text
    assert ok.json()["coa"]["content_type"] == "image/png"
    assert ok.json()["coa"]["sha256"]
    download = client.get(f"/api/v1/sqm/grn/{grn['id']}/coa",
                          headers=auth(tokens, "inspector01"))
    assert download.status_code == 200
    assert download.content == PNG_1PX
    assert "GRN_COA_UPLOADED" in audit_actions()


# ---------------- RBAC ----------------

def test_rbac_matrix(client, tokens, store):
    supplier, part, _asl = approved_setup(client, tokens, "RBAC1")
    # Store receiver: receives, views; cannot manage/approve.
    assert client.get("/api/v1/sqm/suppliers",
                      headers=sh(store)).status_code == 200
    assert client.post("/api/v1/sqm/suppliers", headers=sh(store),
                       json={"legal_name": "Store Vendor"}
                       ).status_code == 403
    # Inspector: views, never receives, never manages/approves.
    assert client.get("/api/v1/sqm/grn",
                      headers=auth(tokens, "inspector01")
                      ).status_code == 200
    assert client.post("/api/v1/sqm/grn",
                       headers=auth(tokens, "inspector01"),
                       json=grn_body(supplier, part)).status_code == 403
    assert client.post("/api/v1/sqm/suppliers",
                       headers=auth(tokens, "inspector01"),
                       json={"legal_name": "Inspector Vendor"}
                       ).status_code == 403
    # Admin: view-only quality.
    assert client.get("/api/v1/sqm/suppliers",
                      headers=auth(tokens, "admin")).status_code == 200
    assert client.post("/api/v1/sqm/suppliers",
                       headers=auth(tokens, "admin"),
                       json={"legal_name": "Admin Vendor"}
                       ).status_code == 403
    assert client.post("/api/v1/sqm/grn",
                       headers=auth(tokens, "admin"),
                       json=grn_body(supplier, part)).status_code == 403
    # QE manages + receives, but cannot approve vendor (above) —
    # receiving as QE works:
    r = client.post("/api/v1/sqm/grn", headers=auth(tokens, "qe01"),
                    json=grn_body(supplier, part))
    assert r.status_code == 201, r.text
    assert "SQM_DENIED" in audit_actions()


def test_store_receiver_has_no_other_access(client, tokens, store):
    perms = set(store["user"]["permissions"])
    # SQM-2 adds iqc:release (ACCEPTED lots only, blueprint p.7);
    # Store still cannot IQC (no iqc:inspect). AI Copilot adds
    # ai:use (GRN/material corpus only, SQL RBAC prefilter).
    assert perms == {"sqm:read", "iqc:receive", "iqc:release",
                     "parts:read", "ai:use"}
    assert store["user"]["roles"] == ["STORE_RECEIVER"]
    assert client.get("/api/v1/dashboard/summary",
                      headers=sh(store)).status_code == 403
    assert client.get("/api/v1/inspections",
                      headers=sh(store)).status_code == 403
