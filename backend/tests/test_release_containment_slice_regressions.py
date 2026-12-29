"""Slice regressions (validity/release-gate/containment agent pass):

1. Quarantine alias bypass: a manual hold keyed by the supplier batch
   no (no material_batch_id link) must block a release-check naming
   the internal lot code, and vice versa.
2. Containment create replay: same client_event_id with a different
   actor or payload is 409, never a false duplicate success; an exact
   replay still succeeds even after the hold was moved.
3. Create-from-inspection part/revision override: the hold must stay
   scoped to the inspection's gate key (422 on mismatch).
Synthetic data in the isolated test DB only.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_repeat_defect_warning_change_trigger import (
    _db, _machine_part, make_inspection)
from tests.test_release_gate_group_a_regressions import (
    fresh, seed_approved, seed_material)

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def _check(client, tokens, mid, pid, rid, batch_lot):
    return client.post(
        f"/api/v1/machines/{mid}/release-check",
        headers=auth(tokens, "qe01"),
        json={"part_id": str(pid), "part_revision_id": str(rid),
              "batch_lot": batch_lot})


def _create(client, tokens, who, mid, pid, rid, **over):
    body = {"client_event_id": f"evt-{uuid.uuid4().hex}",
            "machine_id": str(mid), "part_id": str(pid),
            "part_revision_id": str(rid), "batch_lot": "LOT-SLICE",
            "qty_initial": 40, "qty_unit": "PCS",
            "current_location": "Cage 1", "reason": "NG flash"}
    body.update(over)
    return client.post("/api/v1/containment", headers=auth(tokens, who),
                       json=body), body


def _alias_setup(client, tokens, tag, *, hold_batch, approved_batch):
    mid, pid, rid = fresh(tag)
    batch_id, internal, supplier_no = seed_material(
        pid, rid, iqc_status="ACCEPTED", tag=tag)
    codes = {"internal": internal, "supplier": supplier_no}
    seed_approved(mid, rid, batch_lot=codes[approved_batch],
                  valid_until=NOW() + timedelta(hours=5),
                  material_batch_id=batch_id)
    r, _ = _create(client, tokens, "inspector01", mid, pid, rid,
                   batch_lot=codes[hold_batch])
    assert r.status_code == 201, r.text
    assert r.json()["material_batch_id"] is None
    return mid, pid, rid, codes


def test_hold_by_supplier_code_blocks_release_by_internal_code(
        client, tokens):
    mid, pid, rid, codes = _alias_setup(
        client, tokens, "ALIAS1", hold_batch="supplier",
        approved_batch="internal")
    r = _check(client, tokens, mid, pid, rid, codes["internal"])
    assert r.status_code == 409, r.text
    gate = r.json()["error"]["details"]["release_gate"]
    assert gate["state"] == "QUARANTINED" and gate["can_release"] is False


def test_hold_by_internal_code_blocks_release_by_supplier_code(
        client, tokens):
    mid, pid, rid, codes = _alias_setup(
        client, tokens, "ALIAS2", hold_batch="internal",
        approved_batch="supplier")
    r = _check(client, tokens, mid, pid, rid, codes["supplier"])
    assert r.status_code == 409, r.text
    gate = r.json()["error"]["details"]["release_gate"]
    assert gate["state"] == "QUARANTINED" and gate["can_release"] is False


def test_create_replay_mismatch_is_409_exact_replay_ok(client, tokens):
    mid, pid, rid = fresh("REPLAYX")
    r1, body = _create(client, tokens, "inspector01", mid, pid, rid)
    assert r1.status_code == 201, r1.text
    # Different actor, same event id -> 409, not somebody else's hold.
    r, _ = _create(client, tokens, "qe01", mid, pid, rid,
                   client_event_id=body["client_event_id"])
    assert r.status_code == 409, r.text
    # Same actor, different qty/batch -> 409.
    for over in ({"qty_initial": 41}, {"batch_lot": "OTHER-LOT"},
                 {"reason": "different"}, {"current_location": "Cage 2"}):
        r, _ = _create(client, tokens, "inspector01", mid, pid, rid,
                       client_event_id=body["client_event_id"], **over)
        assert r.status_code == 409, (over, r.text)
    # Move the hold, then exact replay of the original create still
    # succeeds as duplicate (location compared to HOLD_IN, not current).
    hid = r1.json()["id"]
    r = client.post(f"/api/v1/containment/{hid}/move",
                    headers=auth(tokens, "inspector01"),
                    json={"to_location": "Cage 9", "expected_version": 1,
                          "client_event_id": f"evt-{uuid.uuid4().hex}"})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/containment",
                    headers=auth(tokens, "inspector01"), json=body)
    assert r.status_code == 200 and r.json()["duplicate"] is True
    assert r.json()["id"] == hid
    listing = client.get(f"/api/v1/containment?machine_id={mid}",
                         headers=auth(tokens, "qe01")).json()
    assert listing["total"] == 1


def test_create_from_inspection_part_revision_override_422(client, tokens):
    mid, pid, rid = fresh("INSPOVR")
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, mid)
        rev = db.get(models.PartRevision, rid)
        insp = make_inspection(db, machine, rev, status="REJECTED",
                               submitted_at=NOW())
        insp.batch_lot = "LOT-OVR"
        rev_b = models.PartRevision(part_id=pid, revision_code="B",
                                    is_current=False)
        db.add(rev_b)
        _m2, part2, rev2 = _machine_part(db, "INSPOVR2")
        db.commit()
        insp_id, rev_b_id = insp.id, rev_b.id
        part2_id, rev2_id = part2.id, rev2.id
    finally:
        db.close()
    # Same part, other revision -> 422 (hold would escape the gate key).
    r, _ = _create(client, tokens, "inspector01", mid, pid, rev_b_id,
                   inspection_id=str(insp_id), batch_lot="LOT-OVR")
    assert r.status_code == 422, r.text
    # Other part + its revision -> 422.
    r, _ = _create(client, tokens, "inspector01", mid, part2_id, rev2_id,
                   inspection_id=str(insp_id), batch_lot="LOT-OVR")
    assert r.status_code == 422, r.text
    # Matching scope still creates.
    r, _ = _create(client, tokens, "inspector01", mid, pid, rid,
                   inspection_id=str(insp_id), batch_lot="LOT-OVR")
    assert r.status_code == 201, r.text
