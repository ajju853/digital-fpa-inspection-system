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
                            "disposition": "SCRAP", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                            "expected_version": 1,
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
                    json={"to_location": "Red Cage C1", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                           "expected_version": 1})
    assert r.status_code == 403, r.text


def test_four_eyes_holder_cannot_release_even_as_qe(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("FOUR")
    r, _ = create(client, tokens, "qe01", machine_id, part_id, rev_id)
    assert r.status_code == 201, r.text
    hold_id = r.json()["id"]
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "RELEASE", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                        "expected_version": 1,
                        "remarks": "self release attempt"})
    assert r.status_code == 403, r.text
    assert "CONTAINMENT_RELEASE_DENIED" in audit_actions(
        uuid.UUID(hold_id))
    # A different QE/QM can release with mandatory remarks.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "RELEASE", "remarks": "  ",
                        "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": 1})
    assert r.status_code == 422, r.text
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "RELEASE", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                        "expected_version": 1,
                        "remarks": "Sorted OK, verified by QM"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RELEASED"
    assert r.json()["qty_remaining"] == 0
    # Terminal record cannot be disposed or moved again (409, audited).
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "SCRAP", "remarks": "again",
                        "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": 2})
    assert r.status_code == 409, r.text
    r = client.post(f"/api/v1/containment/{hold_id}/move",
                    headers=auth(tokens, "inspector01"),
                    json={"to_location": "Elsewhere", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                           "expected_version": 2})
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
                        "remarks": "moved to cage", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                        "expected_version": hold["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["qty_remaining"] == 40
    assert r.json()["current_location"] == "Red Cage B3"
    # Stale version conflicts.
    r = client.post(f"/api/v1/containment/{hold_id}/move",
                    headers=auth(tokens, "inspector01"), json={
                        "to_location": "Red Cage B4", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                        "expected_version": hold["version"]})
    assert r.status_code == 409, r.text
    # Partial release of sorted-OK subset.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "PARTIAL_RELEASE", "qty": 15,
                        "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": 2,
                        "remarks": "15 sorted OK"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PARTIAL_RELEASE"
    assert r.json()["qty_remaining"] == 25
    # Partial qty must be < remaining.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qe01"), json={
                        "disposition": "PARTIAL_RELEASE", "qty": 25,
                        "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": 3,
                        "remarks": "all of it"})
    assert r.status_code == 422, r.text
    # Scrap the rest.
    r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                    headers=auth(tokens, "qm01"), json={
                        "disposition": "SCRAP", "qty": 25,
                        "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": 3,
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
                        "disposition": "REWORK", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                        "expected_version": 1,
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
                            "expected_version": 1,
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
                        "disposition": "SCRAP", "client_event_id": f"evt-{uuid.uuid4().hex}", 
                        "expected_version": 1,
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
                "disposition": "RELEASE", "remarks": "release it",
                "client_event_id": f"evt-{uuid.uuid4().hex}",
                "expected_version": record.version},
                ncr_block_checker=lambda _db, _r: True)
        assert exc.value.status_code == 409
    finally:
        db.close()
    assert "CONTAINMENT_RELEASE_DENIED" in audit_actions(
        uuid.UUID(hold_id))


# ---- GROUP B hardening: alias / replay scope / strict qty /
# required event+version / partial status / photo_key / IQC ----

def _evt():
    return f"evt-{uuid.uuid4().hex}"


def _move(client, tokens, who, hold_id, version, **over):
    body = {"to_location": "Red Cage Z1", "client_event_id": _evt(),
            "expected_version": version}
    body.update(over)
    return client.post(f"/api/v1/containment/{hold_id}/move",
                       headers=auth(tokens, who), json=body), body


def _dispose(client, tokens, who, hold_id, version, **over):
    body = {"disposition": "RELEASE", "remarks": "disposed",
            "client_event_id": _evt(), "expected_version": version}
    body.update(over)
    return client.post(f"/api/v1/containment/{hold_id}/dispose",
                       headers=auth(tokens, who), json=body), body


def test_qty_alias_create_and_dispose_resolve_and_conflict(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("ALIAS")
    # Create via qty alias only (qty_initial absent/null).
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=None, qty=12)
    assert r.status_code == 201, r.text
    assert r.json()["qty_initial"] == 12
    hold_id = r.json()["id"]
    # Both names agreeing is fine; conflicting names are 422.
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=12, qty=12)
    assert r.status_code == 201, r.text
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=12, qty=13)
    assert r.status_code == 422, r.text
    # Dispose via qty_released alias only.
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    disposition="PARTIAL_RELEASE", qty_released=5,
                    remarks="5 sorted ok")
    assert r.status_code == 200, r.text
    assert r.json()["qty_remaining"] == 7
    # qty + qty_released agreeing works, conflicting is 422.
    r, _ = _dispose(client, tokens, "qe01", hold_id, 2,
                    disposition="PARTIAL_RELEASE", qty=2, qty_released=2,
                    remarks="2 more ok")
    assert r.status_code == 200, r.text
    r, _ = _dispose(client, tokens, "qe01", hold_id, 3,
                    disposition="PARTIAL_RELEASE", qty=2, qty_released=3,
                    remarks="conflict")
    assert r.status_code == 422, r.text
    detail = client.get(f"/api/v1/containment/{hold_id}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["qty_remaining"] == 5


def test_qty_strict_decimal_bounds_and_unit_integers(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("STRICTQ")
    for over in ({"qty_initial": "40"}, {"qty_initial": True},
                 {"qty_initial": 1.5},                      # PCS fractional
                 {"qty_initial": 2.5, "qty_unit": "BIN"},   # BIN fractional
                 {"qty_initial": 1.2345, "qty_unit": "KG"},  # >3dp
                 {"qty_initial": 100000000000},             # > Numeric(14,3)
                 {"qty_initial": -5}):
        r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                      rev_id, **over)
        assert r.status_code == 422, (over, r.text)
    # KG may be fractional to 3dp.
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id, qty_initial=1.234, qty_unit="KG")
    assert r.status_code == 201, r.text
    assert r.json()["qty_initial"] == 1.234
    # Dispose qty is equally strict.
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold_id = r.json()["id"]
    for bad_qty in ("10", True, 1.5, 1.0001):
        r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                        disposition="SCRAP", qty=bad_qty,
                        remarks="bad qty")
        assert r.status_code == 422, (bad_qty, r.text)


def test_move_dispose_require_client_event_id_and_expected_version(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("REQEV")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold_id = r.json()["id"]
    for body in ({"to_location": "Cage Q1"},
                 {"to_location": "Cage Q1", "client_event_id": _evt()},
                 {"to_location": "Cage Q1", "expected_version": 1},
                 {"to_location": "Cage Q1", "client_event_id": _evt(),
                  "expected_version": "1"},
                 {"to_location": "Cage Q1", "client_event_id": _evt(),
                  "expected_version": True},
                 {"to_location": "Cage Q1", "client_event_id": _evt(),
                  "expected_version": 0}):
        r = client.post(f"/api/v1/containment/{hold_id}/move",
                        headers=auth(tokens, "inspector01"), json=body)
        assert r.status_code == 422, (body, r.text)
    for body in ({"disposition": "SCRAP", "remarks": "x"},
                 {"disposition": "SCRAP", "remarks": "x",
                  "client_event_id": _evt()},
                 {"disposition": "SCRAP", "remarks": "x",
                  "expected_version": 1}):
        r = client.post(f"/api/v1/containment/{hold_id}/dispose",
                        headers=auth(tokens, "qe01"), json=body)
        assert r.status_code == 422, (body, r.text)


def test_movement_replay_scoped_record_action_actor_payload(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("REPLAY")
    r_a, _ = create(client, tokens, "inspector01", machine_id, part_id,
                    rev_id)
    r_b, _ = create(client, tokens, "inspector01", machine_id, part_id,
                    rev_id)
    hold_a, hold_b = r_a.json()["id"], r_b.json()["id"]
    move_event = _evt()
    r, _ = _move(client, tokens, "inspector01", hold_a, 1,
                 client_event_id=move_event, remarks="to cage z1")
    assert r.status_code == 200 and r.json()["duplicate"] is False
    # Exact replay: duplicate success, no second movement/version bump.
    r, _ = _move(client, tokens, "inspector01", hold_a, 1,
                 client_event_id=move_event, remarks="to cage z1")
    assert r.status_code == 200 and r.json()["duplicate"] is True
    assert r.json()["version"] == 2
    # Same event on another record / other payload / other actor: 409.
    r, _ = _move(client, tokens, "inspector01", hold_b, 1,
                 client_event_id=move_event, remarks="to cage z1")
    assert r.status_code == 409, r.text
    r, _ = _move(client, tokens, "inspector01", hold_a, 2,
                 client_event_id=move_event, to_location="Red Cage Z2",
                 remarks="to cage z1")
    assert r.status_code == 409, r.text
    r, _ = _move(client, tokens, "qe01", hold_a, 1,
                 client_event_id=move_event, remarks="to cage z1")
    assert r.status_code == 409, r.text
    # A move event cannot be replayed as a disposition.
    r, _ = _dispose(client, tokens, "qe01", hold_a, 2,
                    client_event_id=move_event, disposition="SCRAP",
                    remarks="to cage z1")
    assert r.status_code == 409, r.text

    # Dispose replay scope.
    dispose_event = _evt()
    r, _ = _dispose(client, tokens, "qe01", hold_a, 2,
                    client_event_id=dispose_event,
                    disposition="PARTIAL_RELEASE", qty=10,
                    remarks="10 sorted ok")
    assert r.status_code == 200, r.text
    r, _ = _dispose(client, tokens, "qe01", hold_a, 2,
                    client_event_id=dispose_event,
                    disposition="PARTIAL_RELEASE", qty=10,
                    remarks="10 sorted ok")
    assert r.status_code == 200 and r.json()["duplicate"] is True
    assert r.json()["qty_remaining"] == 30
    for who, over in (
            ("qm01", {}),                                  # other actor
            ("qe01", {"qty": 11}),                         # other qty
            ("qe01", {"remarks": "different remarks"}),    # other remarks
            ("qe01", {"disposition": "SCRAP"})):           # other action
        body = {"client_event_id": dispose_event,
                "disposition": "PARTIAL_RELEASE", "qty": 10,
                "remarks": "10 sorted ok"}
        body.update(over)
        r, _ = _dispose(client, tokens, who, hold_a, 3, **body)
        assert r.status_code == 409, (who, over, r.text)
    # Other record with the dispose event: 409, hold B untouched.
    r, _ = _dispose(client, tokens, "qe01", hold_b, 1,
                    client_event_id=dispose_event,
                    disposition="PARTIAL_RELEASE", qty=10,
                    remarks="10 sorted ok")
    assert r.status_code == 409, r.text
    detail_b = client.get(f"/api/v1/containment/{hold_b}",
                          headers=auth(tokens, "qe01")).json()
    assert detail_b["qty_remaining"] == 40
    assert [m["movement_type"] for m in detail_b["movements"]] == \
        ["HOLD_IN"]


def test_dispose_replay_never_bypasses_four_eyes(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("REPLAY4")
    r, _ = create(client, tokens, "qe01", machine_id, part_id, rev_id)
    hold_id = r.json()["id"]
    event = _evt()
    r, _ = _dispose(client, tokens, "qm01", hold_id, 1,
                    client_event_id=event, remarks="qm releases")
    assert r.status_code == 200, r.text
    # Holder replaying QM's exact event is still four-eyes 403,
    # never a duplicate success.
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    client_event_id=event, remarks="qm releases")
    assert r.status_code == 403, r.text


def test_long_client_event_id_hold_in_hash_no_collision(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("LONGID")
    prefix = "e" * 120
    ids = []
    for suffix in ("-AAAAAAA", "-BBBBBBB"):
        event = prefix + suffix
        assert len(event) == 128
        r, _ = create(client, tokens, "inspector01", machine_id,
                      part_id, rev_id, client_event_id=event)
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    assert ids[0] != ids[1]
    db = _db()
    try:
        from app import containment_models as cm
        hold_ins = [m.client_event_id for m in
                    db.query(cm.QuarantineMovement).filter(
                        cm.QuarantineMovement.quarantine_id.in_(
                            [uuid.UUID(i) for i in ids]),
                        cm.QuarantineMovement.movement_type
                        == "HOLD_IN").all()]
        assert len(set(hold_ins)) == 2
        assert all(h.startswith("hold-in:") and len(h) <= 128
                   for h in hold_ins)
    finally:
        db.close()


def test_partial_scrap_rework_status_stays_hold(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("PARTSTAT")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold_id = r.json()["id"]
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    disposition="SCRAP", qty=10, remarks="10 scrapped")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "HOLD" and r.json()["is_open"] is True
    assert r.json()["qty_remaining"] == 30
    r, _ = _dispose(client, tokens, "qe01", hold_id, 2,
                    disposition="REWORK", qty=10, remarks="10 rework")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "HOLD"
    assert r.json()["qty_remaining"] == 20
    # A genuine partial release does report PARTIAL_RELEASE.
    r, _ = _dispose(client, tokens, "qe01", hold_id, 3,
                    disposition="PARTIAL_RELEASE", qty=5,
                    remarks="5 sorted ok")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PARTIAL_RELEASE"
    r, _ = _dispose(client, tokens, "qm01", hold_id, 4,
                    disposition="SCRAP", qty=15, remarks="rest scrapped")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SCRAPPED"


def test_photo_key_rejects_path_traversal(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("PHOTOKEY")
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    hold_id = r.json()["id"]
    for bad in ("../etc/passwd", "a/../../b.jpg", "/abs/photo.jpg",
                "a\\b.jpg", "%2e%2e%2fsecret.jpg", "C:/photo.jpg",
                "https://example.com/photo.jpg", "./photo.jpg",
                "a//b.jpg", "photo.jpg?x=1"):
        r, _ = _move(client, tokens, "inspector01", hold_id, 1,
                     photo_key=bad)
        assert r.status_code == 422, (bad, r.text)
    r, _ = _move(client, tokens, "inspector01", hold_id, 1,
                 photo_key="containment/2026/photo-1.jpg")
    assert r.status_code == 200, r.text
    detail = client.get(f"/api/v1/containment/{hold_id}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["movements"][-1]["photo_key"] == \
        "containment/2026/photo-1.jpg"
    r, _ = _dispose(client, tokens, "qe01", hold_id, 2,
                    disposition="SCRAP", remarks="scrap",
                    photo_key="../../secret")
    assert r.status_code == 422, r.text


def _iqc_hold(client, tokens, machine_id, part_id, rev_id, *,
              batch_status=None, scar_status=None,
              scar_link="batch"):
    """Manual hold reclassified as an IQC_REJECT hold in the DB,
    optionally with a material batch / SCAR in the given state."""
    r, _ = create(client, tokens, "inspector01", machine_id, part_id,
                  rev_id)
    assert r.status_code == 201, r.text
    hold_id = uuid.UUID(r.json()["id"])
    db = _db()
    try:
        from app import containment_models as cm
        from app import models
        from app import ncr_models as nm
        from app import sqm_models as sm
        record = db.get(cm.QuarantineRecord, hold_id)
        record.source_type = "IQC_REJECT"
        qe = db.query(models.User).filter_by(username="qe01").first()
        batch = None
        if batch_status is not None:
            tag = uuid.uuid4().hex[:8]
            supplier = sm.Supplier(supplier_code=f"SUP-{tag}",
                                   legal_name=f"Supplier {tag}")
            db.add(supplier)
            db.flush()
            grn = sm.GrnReceipt(grn_number=f"GRN-{tag}",
                                client_event_id=f"grn-{tag}",
                                supplier_id=supplier.id,
                                received_by=qe.id)
            db.add(grn)
            db.flush()
            batch = sm.MaterialBatch(
                internal_lot_code=f"MAT-{tag}", grn_id=grn.id,
                supplier_id=supplier.id, part_id=part_id,
                part_revision_id=rev_id,
                material_category="RAW_MATERIAL",
                supplier_batch_no=f"SUP-LOT-{tag}",
                qty_received=Decimal("40"),
                qty_quarantined=Decimal("40"),
                iqc_status=batch_status)
            db.add(batch)
            db.flush()
            record.material_batch_id = batch.id
        if scar_status is not None:
            tag = uuid.uuid4().hex[:8]
            db.add(nm.NcrRecord(
                ncr_number=f"SCAR-2099-{tag}",
                client_event_id=f"scar-{tag}",
                source_type="IQC_REJECT", ncr_kind="SUPPLIER_SCAR",
                quarantine_id=hold_id if scar_link == "hold" else None,
                material_batch_id=(batch.id if batch is not None
                                   and scar_link == "batch" else None),
                part_id=part_id, part_revision_id=rev_id,
                severity="MAJOR", status=scar_status,
                problem_statement="IQC rejected lot",
                owner_id=qe.id, created_by=qe.id))
        db.commit()
        return str(hold_id)
    finally:
        db.close()


def test_iqc_reject_hold_release_blocked_until_resolved(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("IQCBLOCK")
    # No batch, no SCAR: release fails closed; partial scrap (not a
    # release) stays allowed and the remainder stays on HOLD.
    hold_id = _iqc_hold(client, tokens, machine_id, part_id, rev_id)
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    remarks="release it")
    assert r.status_code == 409, r.text
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    disposition="PARTIAL_RELEASE", qty=5,
                    remarks="partial release")
    assert r.status_code == 409, r.text
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    disposition="SCRAP", qty=5, remarks="scrap NG part")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "HOLD"

    # Rejected batch + open SCAR linked only by batch: blocked.
    hold_id = _iqc_hold(client, tokens, machine_id, part_id, rev_id,
                        batch_status="REJECTED", scar_status="OPEN")
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    remarks="release it")
    assert r.status_code == 409, r.text

    # SCAR resolved (CLOSED): release allowed even though the
    # batch row still reads REJECTED.
    hold_id = _iqc_hold(client, tokens, machine_id, part_id, rev_id,
                        batch_status="REJECTED", scar_status="CLOSED")
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    remarks="SCAR resolved, release")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RELEASED"

    # Batch accepted at IQC: release allowed with no SCAR.
    hold_id = _iqc_hold(client, tokens, machine_id, part_id, rev_id,
                        batch_status="ACCEPTED")
    r, _ = _dispose(client, tokens, "qe01", hold_id, 1,
                    remarks="batch accepted, release")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RELEASED"
