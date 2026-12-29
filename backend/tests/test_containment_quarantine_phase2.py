"""Phase 2: Containment / Quarantine hold + custody ledger.

Synthetic data in the isolated test DB only; each test uses its own
machine/part so shared state cannot create false history.
"""
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import auth
from tests.test_repeat_defect_warning_change_trigger import (
    _db, _machine_part, make_inspection)


def fresh(tag):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, tag)
        db.commit()
        return machine.id, part.id, rev.id, machine.area_id
    finally:
        db.close()


def create(client, tokens, who, machine_id, part_id, rev_id, **over):
    body = {
        "client_event_id": f"evt-{uuid.uuid4().hex}",
        "machine_id": str(machine_id), "part_id": str(part_id),
        "part_revision_id": str(rev_id), "batch_lot": "LOT-P2-001",
        "qty_initial": 40, "qty_unit": "PCS",
        "current_location": "Red Cage B2",
        "reason": "NG flash on first piece",
    }
    body.update(over)
    return client.post("/api/v1/containment", headers=auth(tokens, who),
                       json=body), body


def audit_actions(entity_id):
    db = _db()
    try:
        from app import models
        return [a.action for a in db.query(models.AuditLog).filter(
            models.AuditLog.entity_id == entity_id).all()]
    finally:
        db.close()


def test_create_hold_happy_tag_ledger_notify_and_list(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("HOLD1")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    assert r.status_code == 201, r.text
    body = r.json()
    assert re.fullmatch(r"HLD-\d{4}-\d{4}", body["hold_tag_no"])
    assert body["status"] == "HOLD" and body["is_open"] is True
    assert body["qty_initial"] == 40 and body["qty_remaining"] == 40
    assert body["batch_lot"] == "LOT-P2-001"
    assert r.headers["location"] == f"/api/v1/containment/{body['id']}"

    detail = client.get(f"/api/v1/containment/{body['id']}",
                        headers=auth(tokens, "admin")).json()
    assert [m["movement_type"] for m in detail["movements"]] == ["HOLD_IN"]
    assert detail["movements"][0]["qty_delta"] == 40
    assert detail["movements"][0]["qty_after"] == 40
    assert "QUARANTINE_CREATED" in audit_actions(uuid.UUID(body["id"]))

    listing = client.get(
        f"/api/v1/containment?machine_id={machine_id}&status=HOLD"
        "&batch_lot=lot-p2-001",
        headers=auth(tokens, "qe01")).json()
    assert listing["total"] == 1
    assert listing["summary"]["open_holds"] >= 1
    assert listing["summary"]["qty_held"] >= 40


def test_create_requires_batch_lot_traceability(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("LOTREQ")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, batch_lot=None)
    assert r.status_code == 422, r.text
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=0)
    assert r.status_code == 422, r.text


def test_create_from_rejected_inspection_prefills_traceability(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("FROMINSP")
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, machine_id)
        rev = db.get(models.PartRevision, rev_id)
        insp = make_inspection(db, machine, rev, status="REJECTED",
                               submitted_at=datetime.now(timezone.utc))
        insp.batch_lot = "LOT-INSP-9"
        db.add(models.InspectionBarcode(
            inspection_id=insp.id, barcode_type="BIN_CARD",
            value="BIN-123", normalized_value="BIN-123"))
        db.commit()
        inspection_id = insp.id
    finally:
        db.close()
    r = client.post("/api/v1/containment",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"evt-{uuid.uuid4().hex}",
                        "inspection_id": str(inspection_id),
                        "qty_initial": 12,
                        "current_location": "Red Cage A1",
                        "reason": "Rejected FPA lot"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["machine_id"] == str(machine_id)
    assert body["part_id"] == str(part_id)
    assert body["batch_lot"] == "LOT-INSP-9"
    assert body["bin_card_barcode"] == "BIN-123"
    # Batch mismatch against the source inspection is rejected.
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, inspection_id=str(inspection_id),
                  batch_lot="OTHER-LOT")
    assert r.status_code == 422, r.text


def test_rbac_admin_view_only_inspector_cannot_release(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("RBAC2")
    # Administrator can never create a hold (view-only), denial audited.
    r, _ = create(client, tokens, "admin", machine_id, part_id, rev_id)
    assert r.status_code == 403, r.text
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    assert r.status_code == 201, r.text
    hold_id = r.json()["id"]
    # Admin + Inspector cannot dispose; both denials audit-logged.
    for who in ("admin", "inspector01"):
        r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                        headers=auth(tokens, who), json={
                            "disposition": "SCRAP",
                            "remarks": "trying to scrap"})
        assert r.status_code == 403, (who, r.text)
    assert audit_actions(uuid.UUID(hold_id)).count(
        "CONTAINMENT_RELEASE_DENIED") == 2
    # Admin can read.
    assert client.get(f"/api/v1/containment/{hold_id}",
                      headers=auth(tokens, "admin")).status_code == 200
    # Admin cannot move either.
    r = client.post(f"/api/v1/containment/{hold_id}/move",
                    headers=auth(tokens, "admin"),
                    json={"to_location": "Red Cage C1"})
    assert r.status_code == 403, r.text


def test_four_eyes_holder_cannot_release_even_as_qe(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("FOUR")
    r, _ = create(client, tokens, "qe01", machine_id, part_id, rev_id)
    assert r.status_code == 201, r.text
    hold_id = r.json()["id"]
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "RELEASE",
                        "remarks": "self release attempt"})
    assert r.status_code == 403, r.text
    assert "CONTAINMENT_RELEASE_DENIED" in audit_actions(
        uuid.UUID(hold_id))
    # A different QE/QM can release with mandatory remarks.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "RELEASE", "remarks": "  "})
    assert r.status_code == 422, r.text
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "RELEASE",
                        "remarks": "Sorted OK, verified by QM"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RELEASED"
    assert r.json()["qty_remaining"] == 0
    # Terminal record cannot be disposed or moved again (409, audited).
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "SCRAP", "remarks": "again"})
    assert r.status_code == 409, r.text
    r = client.post(f"/api/v1/containment/{hold_id}/move",
                    headers=auth(tokens, "inspector01"),
                    json={"to_location": "Elsewhere"})
    assert r.status_code == 409, r.text


def test_move_partial_release_rework_scrap_ledger_reconciles(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("LEDGER")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold = r.json()
    hold_id = hold["id"]
    r = client.post(f"/api/v1/containment/{hold_id}/move",
                    headers=auth(tokens, "inspector01"), json={
                        "to_location": "Red Cage B3",
                        "remarks": "moved to cage",
                        "expected_version": hold["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["qty_remaining"] == 40
    assert r.json()["current_location"] == "Red Cage B3"
    # Stale version conflicts.
    r = client.post(f"/api/v1/containment/{hold_id}/move",
                    headers=auth(tokens, "inspector01"), json={
                        "to_location": "Red Cage B4",
                        "expected_version": hold["version"]})
    assert r.status_code == 409, r.text
    # Partial release of sorted-OK subset.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "PARTIAL_RELEASE", "qty": 15,
                        "remarks": "15 sorted OK"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PARTIAL_RELEASE"
    assert r.json()["qty_remaining"] == 25
    # Partial qty must be < remaining.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "PARTIAL_RELEASE", "qty": 25,
                        "remarks": "all of it"})
    assert r.status_code == 422, r.text
    # Scrap the rest.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "SCRAP", "qty": 25,
                        "remarks": "NG remainder scrapped"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SCRAPPED"
    detail = client.get(f"/api/v1/containment/{hold_id}",
                        headers=auth(tokens, "qe01")).json()
    types = [m["movement_type"] for m in detail["movements"]]
    assert types == ["HOLD_IN", "MOVE_LOCATION", "RELEASE_OUT",
                     "SCRAP_OUT"]
    assert sum(m["qty_delta"] for m in detail["movements"]) == \
        detail["qty_remaining"] == 0
    assert "QUARANTINE_MOVED" in audit_actions(uuid.UUID(hold_id))
    assert "QUARANTINE_DISPOSED" in audit_actions(uuid.UUID(hold_id))


def test_rework_terminal_status(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("REWORK")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=5)
    hold_id = r.json()["id"]
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "REWORK",
                        "remarks": "sent for deburring rework"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "REWORKED"


def test_idempotency_client_event_id_replay(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("IDEMP")
    event = f"evt-{uuid.uuid4().hex}"
    r1, _ = create(client, tokens, "inspector01", machine_id, part_id,
                   rev_id, client_event_id=event)
    r2, _ = create(client, tokens, "inspector01", machine_id, part_id,
                   rev_id, client_event_id=event)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert r2.json()["duplicate"] is True
    listing = client.get(f"/api/v1/containment?machine_id={machine_id}",
                         headers=auth(tokens, "qe01")).json()
    assert listing["total"] == 1
    # Dispose replay via movement client_event_id is also idempotent.
    hold_id = r1.json()["id"]
    move_event = f"evt-{uuid.uuid4().hex}"
    for _ in range(2):
        r = client.post(f"/api/v1/containment/{hold_id}/move",
                        headers=auth(tokens, "inspector01"), json={
                            "to_location": "Red Cage D1",
                            "client_event_id": move_event})
        assert r.status_code == 200, r.text
    detail = client.get(f"/api/v1/containment/{hold_id}",
                        headers=auth(tokens, "qe01")).json()
    assert [m["movement_type"] for m in detail["movements"]] == \
        ["HOLD_IN", "MOVE_LOCATION"]


def test_qty_check_constraint_and_append_only_ledger(client, tokens):
    machine_id, part_id, rev_id, area_id = fresh("CHECKQ")
    db = _db()
    try:
        from app import containment_models as cm
        from app import models
        inspector = db.query(models.User).filter_by(
            username="inspector01").first()
        bad = cm.QuarantineRecord(
            hold_tag_no=f"HLD-2099-{uuid.uuid4().hex[:4]}",
            client_event_id=f"evt-{uuid.uuid4().hex}",
            machine_id=machine_id, area_id=area_id, part_id=part_id,
            part_revision_id=rev_id, batch_lot="LOT-BAD",
            qty_initial=Decimal("10"), qty_remaining=Decimal("11"),
            qty_unit="PCS", status="HOLD", current_location="Cage",
            reason="bad qty", held_by=inspector.id)
        db.add(bad)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()
    # Append-only: ORM update/delete of a movement raises.
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold_id = uuid.UUID(r.json()["id"])
    db = _db()
    try:
        from app import containment_models as cm
        movement = db.query(cm.QuarantineMovement).filter_by(
            quarantine_id=hold_id).first()
        movement.remarks = "tampered"
        with pytest.raises(ValueError, match="append-only"):
            db.commit()
        db.rollback()
        movement = db.query(cm.QuarantineMovement).filter_by(
            quarantine_id=hold_id).first()
        db.delete(movement)
        with pytest.raises(ValueError, match="append-only"):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_release_gate_quarantined_scoped_machine_part_batch_revision(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("GATEQ")
    # Approved FPA for the exact key first (gate would be VALID).
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, machine_id)
        rev = db.get(models.PartRevision, rev_id)
        insp = make_inspection(
            db, machine, rev, status="APPROVED",
            submitted_at=datetime.now(timezone.utc) - timedelta(hours=1))
        insp.batch_lot = "LOT-P2-001"
        insp.valid_until = datetime.now(timezone.utc) + timedelta(hours=10)
        db.commit()
    finally:
        db.close()
    gate_url = (f"/api/v1/machines/{machine_id}/release-gate"
                f"?part_id={part_id}&batch_lot=LOT-P2-001"
                f"&part_revision_id={rev_id}")
    gate = client.get(gate_url, headers=auth(tokens, "qe01")).json()
    assert gate["state"] == "VALID" and gate["can_release"] is True
    assert gate["open_quarantine_count"] == 0

    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    assert r.status_code == 201, r.text
    hold_id = r.json()["id"]
    gate = client.get(gate_url, headers=auth(tokens, "qe01")).json()
    assert gate["state"] == "QUARANTINED"
    assert gate["can_release"] is False
    assert gate["open_quarantine_count"] == 1
    assert any(x["code"] == "QUARANTINED"
               for x in gate["blocking_reasons"])
    # Different batch key is not blocked by this hold.
    other = client.get(
        f"/api/v1/machines/{machine_id}/release-gate?part_id={part_id}"
        f"&batch_lot=OTHER-LOT&part_revision_id={rev_id}",
        headers=auth(tokens, "qe01")).json()
    assert other["state"] != "QUARANTINED"
    assert other["open_quarantine_count"] == 0
    # Release-check is hard-blocked 409 while quarantined.
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qe01"), json={
                        "part_id": str(part_id),
                        "batch_lot": "LOT-P2-001",
                        "part_revision_id": str(rev_id)})
    assert r.status_code == 409, r.text
    # Disposing the hold (four-eyes) clears the gate; a new FPA
    # approval alone never auto-releases (hold stayed until disposed).
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "SCRAP",
                        "remarks": "NG lot scrapped"})
    assert r.status_code == 200, r.text
    gate = client.get(gate_url, headers=auth(tokens, "qe01")).json()
    assert gate["state"] == "VALID" and gate["can_release"] is True


def test_tag_pdf_and_sanitized_header(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("TAGPDF")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold = r.json()
    r = client.get(f"/api/v1/containment/{hold['id']}/tag-pdf",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF")
    assert hold["hold_tag_no"].encode() in r.content
    assert b"QUARANTINE HOLD" in r.content
    assert b"LOT-P2-001" in r.content
    disposition = r.headers["content-disposition"]
    assert disposition == \
        f'attachment; filename="hold-tag-{hold["hold_tag_no"]}.pdf"'
    assert "\r" not in disposition and "\n" not in disposition


def test_tv_quarantine_holds_count_pii_free(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("TVQ")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, reason="SECRET-REASON-TEXT")
    assert r.status_code == 201, r.text
    for path, headers in (
            ("/api/v1/dashboard/shop-floor", auth(tokens, "qe01")),
            ("/api/v1/dashboard/shop-floor/public", {})):
        payload = client.get(path, headers=headers).json()
        assert payload["quarantine_holds_count"] >= 1
        tiles = [m for area in payload["areas"]
                 for m in area["machines"]
                 if m["quarantine_holds_count"] >= 1]
        assert tiles, path
        blob = str(payload)
        assert "SECRET-REASON-TEXT" not in blob
        assert "LOT-P2-001" not in blob
        assert "inspector01" not in blob
        assert "Red Cage" not in blob


def test_open_ncr_hook_blocks_release(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("NCRHOOK")
    # Phase 3: a fake ncr_id is rejected (real FK), never stored.
    bad, _ = create(client, tokens, "inspector01", machine_id, part_id,
                    rev_id, ncr_id=str(uuid.uuid4()))
    assert bad.status_code == 422, bad.text
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold_id = r.json()["id"]
    from app.containment_service import open_ncr_blocks
    db = _db()
    try:
        from app import containment_models as cm
        record = db.get(cm.QuarantineRecord, uuid.UUID(hold_id))
        assert open_ncr_blocks(db, record) is False
    finally:
        db.close()
    # Real linked open NCR (Phase 3) blocks via the real checker.
    ncr = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                      json={
                          "client_event_id": f"evt-{uuid.uuid4().hex}",
                          "quarantine_id": hold_id,
                          "severity": "MINOR",
                          "problem_statement": "hook test NG"})
    assert ncr.status_code == 201, ncr.text
    db = _db()
    try:
        from app import containment_models as cm
        record = db.get(cm.QuarantineRecord, uuid.UUID(hold_id))
        assert str(record.ncr_id) == ncr.json()["id"]
        assert open_ncr_blocks(db, record) is True
        # Injected checker (Phase 3 shape) blocks with 409 + audit.
        from app import containment_service as svc
        from app import models
        qe = db.query(models.User).filter_by(username="qe01").first()
        from app.deps import ApiError
        with pytest.raises(ApiError) as exc:
            svc.dispose_hold(db, qe, uuid.UUID(hold_id), {
                "disposition": "RELEASE", "remarks": "release it"},
                ncr_block_checker=lambda _db, _r: True)
        assert exc.value.status_code == 409
    finally:
        db.close()
    assert "CONTAINMENT_RELEASE_DENIED" in audit_actions(
        uuid.UUID(hold_id))
