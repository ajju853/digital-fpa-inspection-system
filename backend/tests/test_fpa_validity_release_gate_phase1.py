"""Phase 1: FPA validity + PROCESS trigger + unified release gate.

Synthetic data in the isolated test DB only; each test uses its own
machine/part so shared state cannot create false history.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_repeat_defect_warning_change_trigger import (
    _db, _machine_part, make_inspection, post_change)

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def fresh(tag):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, tag)
        db.commit()
        return machine.id, part.id, rev.id
    finally:
        db.close()


def gate(client, tokens, machine_id, who="inspector01", part_id=None):
    qs = f"?part_id={part_id}" if part_id else ""
    r = client.get(f"/api/v1/machines/{machine_id}/release-gate{qs}",
                   headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()


def seed_approved(machine_id, part_id, rev_id, *, valid_until=None,
                  submitted_at=None, kind="FPA", batch_lot=None):
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, machine_id)
        rev = db.get(models.PartRevision, rev_id)
        insp = make_inspection(
            db, machine, rev, status="APPROVED",
            submitted_at=submitted_at or NOW() - timedelta(hours=1))
        insp.inspection_kind = kind
        insp.valid_until = valid_until
        insp.batch_lot = batch_lot
        db.commit()
        return insp.id
    finally:
        db.close()


def audit_actions(entity_id):
    db = _db()
    try:
        from app import models
        return [a.action for a in db.query(models.AuditLog).filter(
            models.AuditLog.entity_id == entity_id).all()]
    finally:
        db.close()


# ---------------- PROCESS trigger ----------------
def test_process_change_triggers_fpa_and_stores_fields(client, tokens):
    machine_id, part_id, _ = fresh("PROC")
    r, _ = post_change(
        client, tokens, machine_id, part_id, change_types=["PROCESS"],
        previous_mould=None, new_mould=None,
        previous_process="PROC-A", new_process="PROC-B",
        reason="process parameter change")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["previous_process"] == "PROC-A"
    assert body["new_process"] == "PROC-B"
    assert body["fpa_required"] is True
    assert body["requirement"]["status"] == "PENDING"
    assert any("PROCESS" in x for x in body["requirement"]["reasons"])
    # Config advertises PROCESS on, SHIFT off (defaults).
    cfg = client.get("/api/v1/change-trigger-config",
                     headers=auth(tokens, "qe01")).json()
    assert cfg["rules"]["PROCESS"]["enabled"] is True
    assert cfg["rules"]["SHIFT"]["enabled"] is False


def test_process_change_validation(client, tokens):
    machine_id, part_id, _ = fresh("PROCV")
    r, _ = post_change(client, tokens, machine_id, part_id,
                       change_types=["PROCESS"], previous_mould=None,
                       new_mould=None, previous_process="P1",
                       new_process="p1", reason="same process")
    assert r.status_code == 422, r.text
    r, _ = post_change(client, tokens, machine_id, part_id,
                       change_types=["PROCESS"], previous_mould=None,
                       new_mould=None, reason="missing new process")
    assert r.status_code == 422, r.text


# ---------------- validity policy ----------------
def test_validity_policy_defaults_demo_and_rbac(client, tokens):
    r = client.get("/api/v1/fpa-triggers/validity-policy",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    policy = r.json()
    assert policy["validity_hours"] == 24
    assert policy["expiring_soon_minutes"] == 60
    assert policy["expire_on_shift_change"] is False
    assert policy["is_demo"] is True
    assert "DEMO" in policy["disclaimer"]
    body = {k: policy[k] for k in (
        "validity_hours", "expiring_soon_minutes", "expire_on_shift_change",
        "block_on_expired", "block_on_missing_fpa",
        "block_on_open_requirement", "block_on_quarantine",
        "block_on_changeover")}
    # Inspector + Administrator (view-only) cannot configure.
    for who in ("inspector01", "admin"):
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, who), json=body)
        assert r.status_code == 403, (who, r.text)
    # QE can; a real change clears DEMO, version increments. Restore after.
    try:
        r = client.put("/api/v1/fpa-triggers/validity-policy",
                       headers=auth(tokens, "qe01"),
                       json={**body, "validity_hours": 12})
        assert r.status_code == 200, r.text
        assert r.json()["validity_hours"] == 12
        assert r.json()["is_demo"] is False
        assert r.json()["version"] == policy["version"] + 1
    finally:
        client.put("/api/v1/fpa-triggers/validity-policy",
                   headers=auth(tokens, "qe01"), json=body)


# ---------------- release gate states ----------------
def test_gate_fpa_required_and_release_check_blocked_audited(client, tokens):
    machine_id, part_id, rev_id = fresh("GATE0")
    result = gate(client, tokens, machine_id, part_id=part_id)
    assert result["state"] == "FPA_REQUIRED"
    assert result["can_release"] is False
    assert result["blocking_reasons"][0]["code"] == "NO_APPROVED_FPA"
    # Inspector cannot release; Administrator view-only cannot release.
    for who in ("inspector01", "admin"):
        r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                        headers=auth(tokens, who), json={"part_id": str(part_id)})
        assert r.status_code == 403, (who, r.text)
    # QE release check is blocked 409 + audited.
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qe01"),
                    json={"part_id": str(part_id),
                          "part_revision_id": str(rev_id),
                          "batch_lot": "LOT-GATE0"})
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "PRODUCTION_RELEASE_BLOCKED"
    assert r.json()["error"]["details"]["release_gate"]["state"] == "FPA_REQUIRED"
    assert "PRODUCTION_RELEASE_BLOCKED" in audit_actions(machine_id)


def test_gate_valid_expiring_soon_expired(client, tokens):
    machine_id, part_id, rev_id = fresh("GATE1")
    seed_approved(machine_id, part_id, rev_id,
                  valid_until=NOW() + timedelta(hours=10),
                  batch_lot="LOT-GATE1")
    result = gate(client, tokens, machine_id, part_id=part_id)
    assert result["state"] == "VALID" and result["can_release"] is True
    assert result["blocking_reasons"] == []
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qm01"),
                    json={"part_id": str(part_id),
                          "part_revision_id": str(rev_id),
                          "batch_lot": "LOT-GATE1"})
    assert r.status_code == 200, r.text
    assert "PRODUCTION_RELEASE_CHECK_PASSED" in audit_actions(machine_id)

    machine2, part2, rev2 = fresh("GATE2")
    seed_approved(machine2, part2, rev2,
                  valid_until=NOW() + timedelta(minutes=30))
    result = gate(client, tokens, machine2, part_id=part2)
    assert result["state"] == "EXPIRING_SOON"
    assert result["can_release"] is True
    assert result["warnings"][0]["code"] == "FPA_EXPIRING_SOON"

    machine3, part3, rev3 = fresh("GATE3")
    seed_approved(machine3, part3, rev3,
                  valid_until=NOW() - timedelta(minutes=5))
    result = gate(client, tokens, machine3, part_id=part3)
    assert result["state"] == "EXPIRED" and result["can_release"] is False
    assert result["blocking_reasons"][0]["code"] == "FPA_EXPIRED"


def test_gate_open_requirement_blocks_despite_valid_fpa(client, tokens):
    machine_id, part_id, rev_id = fresh("GATE4")
    seed_approved(machine_id, part_id, rev_id,
                  valid_until=NOW() + timedelta(hours=10))
    r, _ = post_change(client, tokens, machine_id, part_id)
    assert r.status_code == 201, r.text
    result = gate(client, tokens, machine_id, part_id=part_id)
    assert result["state"] == "FPA_REQUIRED"
    assert result["can_release"] is False
    assert any(x["code"] == "FPA_REQUIREMENT_OPEN"
               for x in result["blocking_reasons"])


def test_patrol_approval_never_satisfies_gate(client, tokens):
    machine_id, part_id, rev_id = fresh("GATE5")
    seed_approved(machine_id, part_id, rev_id, kind="PATROL",
                  valid_until=NOW() + timedelta(hours=10))
    result = gate(client, tokens, machine_id, part_id=part_id)
    assert result["state"] == "FPA_REQUIRED"
    assert result["approved_inspection_id"] is None


def test_release_status_table_endpoint(client, tokens):
    machine_id, _part_id, _ = fresh("GATE6")
    r = client.get("/api/v1/fpa-triggers/release-status",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    rows = {row["machine_id"]: row for row in r.json()["data"]}
    assert rows[str(machine_id)]["state"] == "FPA_REQUIRED"
    assert r.json()["policy"]["validity_hours"] == 24


# ---------------- valid_until stamping ----------------
def test_stamp_valid_until_unit_rules(client, tokens):
    from app.release_gate import stamp_valid_until
    machine_id, part_id, rev_id = fresh("STAMP")
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, machine_id)
        rev = db.get(models.PartRevision, rev_id)
        insp = make_inspection(db, machine, rev, status="APPROVED",
                               submitted_at=NOW())
        stamped = stamp_valid_until(db, insp, approved_at=NOW())
        assert stamped is not None
        # Re-stamp never rewrites an approved record's validity.
        again = stamp_valid_until(db, insp,
                                  approved_at=NOW() + timedelta(days=9))
        assert again == stamped
        patrol = make_inspection(db, machine, rev, status="APPROVED",
                                 submitted_at=NOW())
        patrol.inspection_kind = "PATROL"
        assert stamp_valid_until(db, patrol) is None
        assert patrol.valid_until is None
        db.commit()
    finally:
        db.close()


def test_review_approve_stamps_valid_until(client, tokens):
    from tests.test_e2e_lifecycle import _detail, _review, _submitted
    insp, body = _submitted(client, tokens, "MLD-15", grade="B")
    assert body["status"] == "UNDER_REVIEW"
    assert _detail(client, tokens, insp["id"])["valid_until"] is None
    r = _review(client, tokens, insp["id"], "APPROVE")
    assert r.status_code == 200, r.text
    detail = _detail(client, tokens, insp["id"])
    assert detail["status"] == "APPROVED"
    assert detail["inspection_kind"] == "FPA"
    assert detail["valid_until"] is not None


# ---------------- KPI non-pollution ----------------
def test_patrol_does_not_pollute_first_pass_kpis(client, tokens):
    machine_id, part_id, rev_id = fresh("KPI")
    before = client.get("/api/v1/dashboard/summary",
                        headers=auth(tokens, "qe01")).json()
    seed_approved(machine_id, part_id, rev_id, kind="PATROL",
                  submitted_at=NOW(), valid_until=NOW() + timedelta(hours=5))
    seed_approved(machine_id, part_id, rev_id, kind="CHANGEOVER",
                  submitted_at=NOW(), valid_until=NOW() + timedelta(hours=5))
    after = client.get("/api/v1/dashboard/summary",
                       headers=auth(tokens, "qe01")).json()
    assert after["submitted_count"] == before["submitted_count"]
    assert after["first_pass_approved"] == before["first_pass_approved"]
    assert after["first_pass_rate"] == before["first_pass_rate"]
    assert after["total"] == before["total"]
    # TV first-pass (public, PII-free) is likewise unpolluted.
    tv = client.get("/api/v1/dashboard/shop-floor/public")
    assert tv.status_code == 200, tv.text
    assert "inspector" not in tv.text.lower()


def test_gate_key_batch_and_revision_mismatch_block(client, tokens):
    """Ajju correction: gate key = machine+part+batch/lot+revision."""
    machine_id, part_id, rev_id = fresh("KEY")
    db = _db()
    try:
        from app import models
        machine = db.get(models.Machine, machine_id)
        rev = db.get(models.PartRevision, rev_id)
        insp = make_inspection(db, machine, rev, status="APPROVED",
                               submitted_at=NOW() - timedelta(hours=1))
        insp.batch_lot = "LOT-100"
        insp.valid_until = NOW() + timedelta(hours=10)
        # Second revision of same part (no approval for it).
        rev2 = models.PartRevision(part_id=part_id, revision_code="B",
                                   is_current=False)
        db.add(rev2)
        db.commit()
        rev2_id = rev2.id
    finally:
        db.close()
    # Exact key releases.
    r = client.get(
        f"/api/v1/machines/{machine_id}/release-gate?part_id={part_id}"
        f"&part_revision_id={rev_id}&batch_lot=LOT-100",
        headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "VALID"
    assert r.json()["scope"] == "machine+part+batch+revision"
    # Different batch/lot blocks with mismatch reason.
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qe01"),
                    json={"part_id": str(part_id),
                          "part_revision_id": str(rev_id),
                          "batch_lot": "LOT-999"})
    assert r.status_code == 409, r.text
    codes = [x["code"] for x in
             r.json()["error"]["details"]["release_gate"]["blocking_reasons"]]
    assert "BATCH_LOT_MISMATCH" in codes
    # Different (non-current) revision blocks outright.
    r = client.post(f"/api/v1/machines/{machine_id}/release-check",
                    headers=auth(tokens, "qe01"),
                    json={"part_id": str(part_id),
                          "part_revision_id": str(rev2_id),
                          "batch_lot": "LOT-100"})
    assert r.status_code == 409, r.text
    codes = [x["code"] for x in
             r.json()["error"]["details"]["release_gate"]["blocking_reasons"]]
    assert "PART_REVISION_NOT_CURRENT" in codes
