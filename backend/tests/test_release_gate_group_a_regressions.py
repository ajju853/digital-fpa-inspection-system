"""Group A regressions: release gate / validity / change-trigger scope.

Covers full-key release-check, blank batch, deleted/inactive/non-current
part, machine-NULL IQC holds, free-text material-lot resolution (gate +
FPA create/PATCH null-clear guard), fail-closed lookups, CLOSED-was-
approved, legacy expiry non-resurrection, still-valid ordering, PROCESS
suppression scope + backdate bound, partial/strict config PUTs.
Synthetic data in the isolated test DB only.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_repeat_defect_warning_change_trigger import (
    _db, _machine_part, _user, make_inspection, post_change)

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def fresh(tag):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, tag)
        db.commit()
        return machine.id, part.id, rev.id
    finally:
        db.close()


def seed_approved(machine_id, rev_id, *, batch_lot="LOT-A", status="APPROVED",
                  valid_until=None, submitted_at=None, material_batch_id=None):
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, machine_id)
        rev = db.get(models.PartRevision, rev_id)
        insp = make_inspection(
            db, machine, rev, status=status,
            submitted_at=submitted_at or NOW() - timedelta(hours=1))
        insp.batch_lot = batch_lot
        insp.valid_until = valid_until
        insp.material_batch_id = material_batch_id
        db.commit()
        return insp.id
    finally:
        db.close()


def seed_material(part_id, rev_id, *, iqc_status="REJECTED", tag="MAT"):
    suffix = uuid.uuid4().hex[:8].upper()
    internal = f"MAT-{tag}-{suffix}"[:20]
    supplier_no = f"SUP-{tag}-{suffix}"
    db = _db()
    try:
        from app import sqm_models as sm
        user = _user(db, "inspector01")
        supplier = sm.Supplier(supplier_code=f"S-{suffix}"[:16],
                               legal_name="Group A synthetic supplier",
                               approval_status="APPROVED")
        db.add(supplier)
        db.flush()
        grn = sm.GrnReceipt(grn_number=f"G-{suffix}"[:20],
                            client_event_id=f"grn-{uuid.uuid4().hex}",
                            supplier_id=supplier.id, received_by=user.id)
        db.add(grn)
        db.flush()
        accepted = iqc_status in ("ACCEPTED", "RELEASED")
        batch = sm.MaterialBatch(
            internal_lot_code=internal, grn_id=grn.id,
            supplier_id=supplier.id, part_id=part_id,
            part_revision_id=rev_id, material_category="RAW_MATERIAL",
            supplier_batch_no=supplier_no, qty_received=100,
            qty_available=100 if accepted else 0,
            qty_quarantined=0 if accepted else 100,
            qty_consumed=0, qty_returned=0, unit="NOS",
            iqc_status=iqc_status)
        db.add(batch)
        db.commit()
        return batch.id, internal, supplier_no
    finally:
        db.close()


def seed_hold(part_id, rev_id, *, batch_lot, machine_id=None,
              material_batch_id=None):
    suffix = uuid.uuid4().hex[:8].upper()
    db = _db()
    try:
        from app import containment_models as cm
        record = cm.QuarantineRecord(
            hold_tag_no=f"HLD-A-{suffix}", client_event_id=f"hold-{uuid.uuid4().hex}",
            machine_id=machine_id, material_batch_id=material_batch_id,
            source_type="IQC_HOLD" if machine_id is None else "MANUAL",
            part_id=part_id, part_revision_id=rev_id, batch_lot=batch_lot,
            qty_initial=10, qty_remaining=10, qty_unit="PCS", status="HOLD",
            current_location="IQC hold area", reason="synthetic IQC hold",
            held_by=_user(db, "qe01").id, version=1)
        db.add(record)
        db.commit()
        return record.id
    finally:
        db.close()


def gate(client, tokens, machine_id, **params):
    qs = "&".join(f"{k}={v}" for k, v in params.items() if v is not None)
    r = client.get(f"/api/v1/machines/{machine_id}/release-gate?{qs}",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    return r.json()


def codes(result):
    return [x["code"] for x in result["blocking_reasons"]]


def full_key(part_id, rev_id, batch="LOT-A", **extra):
    return {"part_id": str(part_id), "part_revision_id": str(rev_id),
            "batch_lot": batch, **extra}


# ---------------- full key / blank batch / part identity ----------------
def test_release_check_requires_full_key(client, tokens):
    machine_id, part_id, rev_id = fresh("FULLKEY")
    seed_approved(machine_id, rev_id, valid_until=NOW() + timedelta(hours=5))
    for body in (None, {}, {"part_id": str(part_id)},
                 {"part_id": str(part_id), "part_revision_id": str(rev_id)},
                 full_key(part_id, rev_id, batch="   "),
                 {"part_revision_id": str(rev_id), "batch_lot": "LOT-A"}):
        r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                        headers=auth(tokens, "qe01"), json=body)
        assert r.status_code == 409, (body, r.text)
        assert r.json()["error"]["code"] == "PRODUCTION_RELEASE_BLOCKED"
        assert "RELEASE_KEY_INCOMPLETE" in codes(
            r.json()["error"]["details"]["release_gate"])
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qe01"),
                    json=full_key(part_id, rev_id))
    assert r.status_code == 200, r.text
    assert r.json()["can_release"] is True


def test_blank_batch_never_matches(client, tokens):
    machine_id, part_id, rev_id = fresh("BLANK")
    seed_approved(machine_id, rev_id, batch_lot=None,
                  valid_until=NOW() + timedelta(hours=5))
    seed_approved(machine_id, rev_id, batch_lot="  ",
                  valid_until=NOW() + timedelta(hours=5))
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="%20%20")
    assert result["can_release"] is False
    assert result["approved_inspection_id"] is None
    assert "NO_APPROVED_FPA" in codes(result)


def test_deleted_inactive_noncurrent_part_blocked(client, tokens):
    # Inactive part.
    machine_id, part_id, rev_id = fresh("INACTIVE")
    seed_approved(machine_id, rev_id, valid_until=NOW() + timedelta(hours=5))
    db = _db()
    try:
        from app import models
        db.get(models.Part, part_id).is_active = False
        db.commit()
    finally:
        db.close()
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["state"] == "BLOCKED" and result["can_release"] is False
    assert "PART_INACTIVE" in codes(result)

    # Deleted part.
    machine_id, part_id, rev_id = fresh("DELETED")
    seed_approved(machine_id, rev_id, valid_until=NOW() + timedelta(hours=5))
    db = _db()
    try:
        from app import models
        db.get(models.Part, part_id).deleted_at = NOW()
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qe01"),
                    json=full_key(part_id, rev_id))
    assert r.status_code == 409, r.text
    assert "PART_INACTIVE" in codes(
        r.json()["error"]["details"]["release_gate"])

    # Non-current revision (approval exists for it).
    machine_id, part_id, rev_id = fresh("NONCUR")
    db = _db()
    try:
        from app import models
        rev2 = models.PartRevision(part_id=part_id, revision_code="B",
                                   is_current=False)
        db.add(rev2)
        db.commit()
        rev2_id = rev2.id
    finally:
        db.close()
    seed_approved(machine_id, rev2_id, valid_until=NOW() + timedelta(hours=5))
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev2_id, batch_lot="LOT-A")
    assert result["state"] == "BLOCKED"
    assert "PART_REVISION_NOT_CURRENT" in codes(result)


# ---------------- IQC hold machine NULL / material resolution ----------------
def test_iqc_hold_machine_null_blocks_by_part_batch_material(client, tokens):
    machine_id, part_id, rev_id = fresh("IQCHOLD")
    seed_approved(machine_id, rev_id, valid_until=NOW() + timedelta(hours=5))
    batch_id, internal, _supplier = seed_material(part_id, rev_id)
    seed_hold(part_id, rev_id, batch_lot=internal,
              material_batch_id=batch_id)
    # By part+batch (batch text is the lot code).
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot=internal)
    assert result["can_release"] is False
    assert "QUARANTINED" in codes(result)
    # By material id even when the production batch text differs.
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A",
                  material_batch_id=batch_id)
    assert result["can_release"] is False
    assert "QUARANTINED" in codes(result)
    # A different batch with no material link is not held by this lot.
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert "QUARANTINED" not in codes(result)


def test_free_text_batch_resolves_material_lot_in_gate(client, tokens):
    machine_id, part_id, rev_id = fresh("FREETEXT")
    _batch_id, internal, supplier_no = seed_material(part_id, rev_id)
    seed_approved(machine_id, rev_id, batch_lot=internal,
                  valid_until=NOW() + timedelta(hours=5))
    for text in (internal, supplier_no, internal.lower()):
        result = gate(client, tokens, machine_id, part_id=part_id,
                      part_revision_id=rev_id, batch_lot=text)
        assert result["can_release"] is False, text
        assert "RAW_MATERIAL_NOT_APPROVED" in codes(result), text
        assert result["internal_lot_code"] == internal


def test_fpa_create_patch_batch_pair_guard(client, tokens):
    machine_id, part_id, rev_id = fresh("PAIR")
    _rej_id, rej_internal, _ = seed_material(part_id, rev_id, tag="REJ")
    acc_id, acc_internal, acc_supplier = seed_material(
        part_id, rev_id, iqc_status="ACCEPTED", tag="ACC")
    # Free-text rejected lot code at create: blocked, no bypass.
    r = client.post("/api/v1/inspections",
                    headers=auth(tokens, "inspector01"),
                    json={"machine_id": str(machine_id),
                          "part_revision_id": str(rev_id),
                          "batch_lot": rej_internal})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "RAW_MATERIAL_NOT_APPROVED"
    # Free-text supplier code of an accepted lot links + canonicalizes.
    r = client.post("/api/v1/inspections",
                    headers=auth(tokens, "inspector01"),
                    json={"machine_id": str(machine_id),
                          "part_revision_id": str(rev_id),
                          "batch_lot": acc_supplier})
    assert r.status_code == 201, r.text
    insp = r.json()
    assert insp["material_batch_id"] == str(acc_id)
    assert insp["batch_lot"] == acc_internal
    # Null-clearing material only: re-linked, guard not cleared.
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"expected_version": insp["version"],
                           "material_batch_id": None})
    assert r.status_code == 200, r.text
    insp = r.json()
    assert insp["material_batch_id"] == str(acc_id)
    assert insp["batch_lot"] == acc_internal
    # Null-clearing batch only: canonical batch restored.
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"expected_version": insp["version"],
                           "batch_lot": None})
    assert r.status_code == 200, r.text
    insp = r.json()
    assert insp["batch_lot"] == acc_internal
    assert insp["material_batch_id"] == str(acc_id)
    # Patching batch to a rejected lot code: blocked.
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"expected_version": insp["version"],
                           "batch_lot": rej_internal,
                           "material_batch_id": None})
    assert r.status_code == 409, r.text
    # Clearing both together unlinks.
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"expected_version": insp["version"],
                           "batch_lot": None, "material_batch_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["batch_lot"] is None
    assert r.json()["material_batch_id"] is None


# ---------------- fail-closed lookups ----------------
def test_quarantine_changeover_lookup_fail_closed(client, tokens,
                                                   monkeypatch):
    machine_id, part_id, rev_id = fresh("FAILCLOSED")
    seed_approved(machine_id, rev_id, valid_until=NOW() + timedelta(hours=5))
    from app import release_gate as rg

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic lookup failure")

    monkeypatch.setattr(rg, "_open_holds_for_gate", boom)
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["can_release"] is False
    assert "QUARANTINE_LOOKUP_FAILED" in codes(result)
    monkeypatch.undo()
    monkeypatch.setattr(rg, "_open_changeovers_for_gate", boom)
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["can_release"] is False
    assert "CHANGEOVER_LOOKUP_FAILED" in codes(result)


# ---------------- CLOSED / legacy / ordering ----------------
def test_closed_was_approved_still_valid_closed_rejected_not(client, tokens):
    machine_id, part_id, rev_id = fresh("CLOSEDOK")
    seed_approved(machine_id, rev_id, status="CLOSED",
                  valid_until=NOW() + timedelta(hours=5))
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["state"] == "VALID" and result["can_release"] is True

    machine_id, part_id, rev_id = fresh("CLOSEDREJ")
    seed_approved(machine_id, rev_id, status="CLOSED", valid_until=None)
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["can_release"] is False
    assert result["approved_inspection_id"] is None


def test_legacy_expiry_not_resurrected_by_policy_increase(client, tokens):
    machine_id, part_id, rev_id = fresh("LEGACY")
    # Legacy approval submitted 30h ago, no stamp: expired under the
    # 24h DEMO policy in force at submission.
    seed_approved(machine_id, rev_id, valid_until=None,
                  submitted_at=NOW() - timedelta(hours=30))
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["state"] == "EXPIRED"
    policy = client.get("/api/v1/fpa-triggers/validity-policy",
                        headers=auth(tokens, "qe01")).json()
    try:
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, "qe01"),
                       json={"validity_hours": 720,
                             "expiring_soon_minutes": 60})
        assert r.status_code == 200, r.text
        result = gate(client, tokens, machine_id, part_id=part_id,
                      part_revision_id=rev_id, batch_lot="LOT-A")
        assert result["state"] == "EXPIRED", result
        assert result["can_release"] is False
    finally:
        client.put("/api/v1/fpa-triggers/validity-policy",
                   headers=auth(tokens, "qe01"),
                   json={"validity_hours": policy["validity_hours"],
                         "expiring_soon_minutes":
                         policy["expiring_soon_minutes"]})


def test_approved_ordering_picks_still_valid(client, tokens):
    machine_id, part_id, rev_id = fresh("ORDER")
    older_valid = seed_approved(
        machine_id, rev_id, submitted_at=NOW() - timedelta(hours=3),
        valid_until=NOW() + timedelta(hours=5))
    # Newer submission, already expired: must not shadow the valid one.
    seed_approved(machine_id, rev_id,
                  submitted_at=NOW() - timedelta(hours=1),
                  valid_until=NOW() - timedelta(minutes=5))
    result = gate(client, tokens, machine_id, part_id=part_id,
                  part_revision_id=rev_id, batch_lot="LOT-A")
    assert result["state"] == "VALID"
    assert result["approved_inspection_id"] == str(older_valid)


# ---------------- PROCESS suppression / backdate ----------------
def _process_change(client, tokens, machine_id, part_id, **overrides):
    return post_change(
        client, tokens, machine_id, part_id, change_types=["PROCESS"],
        previous_mould=None, new_mould=None,
        previous_process="PROC-A", new_process="PROC-B",
        reason="process parameter change", **overrides)


def test_process_suppression_scope_batch_revision(client, tokens):
    # Approval with blank batch never suppresses a PROCESS change.
    machine_id, part_id, rev_id = fresh("PSUP1")
    seed_approved(machine_id, rev_id, batch_lot=None,
                  valid_until=NOW() + timedelta(hours=5),
                  submitted_at=NOW())
    r, _ = _process_change(client, tokens, machine_id, part_id,
                           occurred_at=(NOW() - timedelta(hours=1)).isoformat())
    assert r.status_code == 201, r.text
    assert r.json()["fpa_required"] is True

    # Approval for a different batch never suppresses.
    machine_id, part_id, rev_id = fresh("PSUP2")
    seed_approved(machine_id, rev_id, batch_lot="LOT-OTHER",
                  valid_until=NOW() + timedelta(hours=5),
                  submitted_at=NOW())
    r, _ = _process_change(client, tokens, machine_id, part_id,
                           batch_lot="LOT-A",
                           occurred_at=(NOW() - timedelta(hours=1)).isoformat())
    assert r.json()["fpa_required"] is True

    # Approval for a different (non-current) revision never suppresses.
    machine_id, part_id, rev_id = fresh("PSUP3")
    db = _db()
    try:
        from app import models
        rev2 = models.PartRevision(part_id=part_id, revision_code="B",
                                   is_current=False)
        db.add(rev2)
        db.commit()
        rev2_id = rev2.id
    finally:
        db.close()
    seed_approved(machine_id, rev2_id, batch_lot="LOT-A",
                  valid_until=NOW() + timedelta(hours=5),
                  submitted_at=NOW())
    r, _ = _process_change(client, tokens, machine_id, part_id,
                           part_revision_id=str(rev_id), batch_lot="LOT-A",
                           occurred_at=(NOW() - timedelta(hours=1)).isoformat())
    assert r.json()["fpa_required"] is True

    # Matching batch+revision still-valid approval does suppress.
    machine_id, part_id, rev_id = fresh("PSUP4")
    seed_approved(machine_id, rev_id, batch_lot="LOT-A",
                  valid_until=NOW() + timedelta(hours=5),
                  submitted_at=NOW())
    r, _ = _process_change(client, tokens, machine_id, part_id,
                           part_revision_id=str(rev_id), batch_lot="LOT-A",
                           occurred_at=(NOW() - timedelta(hours=1)).isoformat())
    assert r.json()["fpa_required"] is False
    assert r.json()["evaluation"]["outcome"] == \
        "APPROVED_FPA_ALREADY_AFTER_CHANGE"


def test_change_backdate_bound_and_expired_approval_no_suppress(
        client, tokens):
    machine_id, part_id, rev_id = fresh("BACKDATE")
    r, _ = _process_change(
        client, tokens, machine_id, part_id,
        occurred_at=(NOW() - timedelta(days=30)).isoformat())
    assert r.status_code == 422, r.text
    # Within the backdate window but the only approval after it is
    # already expired: no suppression.
    seed_approved(machine_id, rev_id, batch_lot="LOT-A",
                  submitted_at=NOW() - timedelta(days=2),
                  valid_until=NOW() - timedelta(days=1))
    r, _ = _process_change(
        client, tokens, machine_id, part_id, batch_lot="LOT-A",
        occurred_at=(NOW() - timedelta(days=3)).isoformat())
    assert r.status_code == 201, r.text
    assert r.json()["fpa_required"] is True


# ---------------- config PUT partial / strict ----------------
def test_trigger_put_omit_process_preserves_strict_bool(client, tokens):
    original = client.get("/api/v1/change-trigger-config",
                          headers=auth(tokens, "qe01")).json()
    try:
        assert original["rules"]["PROCESS"]["enabled"] is True
        r = client.put("/api/v1/change-trigger-config",
                       headers=auth(tokens, "qe01"),
                       json={"rules": {"MOULD": {"enabled": False}}})
        assert r.status_code == 200, r.text
        assert r.json()["rules"]["MOULD"]["enabled"] is False
        assert r.json()["rules"]["PROCESS"]["enabled"] is True
        assert r.json()["minimum_conditions"] == \
            original["minimum_conditions"]
        for bad in ({"rules": {"PROCESS": {"enabled": "false"}}},
                    {"rules": {"PROCESS": {"enabled": 0}}},
                    {"rules": {"PROCESS": {"enabled": 1}}},
                    {"minimum_conditions": {"require_reason": "true"}},
                    {"minimum_conditions": {"require_reason": 1}}):
            r = client.put("/api/v1/change-trigger-config",
                           headers=auth(tokens, "qe01"), json=bad)
            assert r.status_code == 422, (bad, r.text)
    finally:
        client.put("/api/v1/change-trigger-config",
                   headers=auth(tokens, "qe01"),
                   json={"rules": original["rules"],
                         "exclusions": original["exclusions"],
                         "minimum_conditions": original["minimum_conditions"],
                         "note": original.get("note")})


def test_validity_put_partial_preserves_flags_strict(client, tokens):
    original = client.get("/api/v1/fpa-triggers/validity-policy",
                          headers=auth(tokens, "qe01")).json()
    try:
        # Turn a flag off, then a partial numeric-only PUT must keep it.
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, "qe01"),
                       json={"block_on_quarantine": False,
                             "expire_on_shift_change": True})
        assert r.status_code == 200, r.text
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, "qe01"),
                       json={"validity_hours": 12})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["validity_hours"] == 12
        assert body["block_on_quarantine"] is False
        assert body["expire_on_shift_change"] is True
        assert body["block_on_expired"] == original["block_on_expired"]
        # Expiring-soon longer than validity: rejected (merged values).
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, "qe01"),
                       json={"validity_hours": 1,
                             "expiring_soon_minutes": 61})
        assert r.status_code == 422, r.text
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, "qe01"),
                       json={"expiring_soon_minutes": 12 * 60 + 1})
        assert r.status_code == 422, r.text
        # Strict types.
        for bad in ({"validity_hours": "12"}, {"validity_hours": 12.0},
                    {"validity_hours": True},
                    {"block_on_expired": 1},
                    {"block_on_expired": "false"},
                    {"expiring_soon_minutes": "60"},
                    {"validity_hours": None}):
            r = client.put("/api/v1/fpa-triggers/validity-policy",
                           headers=auth(tokens, "qe01"), json=bad)
            assert r.status_code == 422, (bad, r.text)
    finally:
        client.put("/api/v1/fpa-triggers/validity-policy",
                   headers=auth(tokens, "qe01"),
                   json={k: original[k] for k in (
                       "validity_hours", "expiring_soon_minutes",
                       "expire_on_shift_change", "block_on_expired",
                       "block_on_missing_fpa", "block_on_open_requirement",
                       "block_on_quarantine", "block_on_changeover",
                       "note")})
