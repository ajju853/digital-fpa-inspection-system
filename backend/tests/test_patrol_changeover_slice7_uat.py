"""Slice 7 UAT regressions: patrol + changeover E2E edge cases.

Found by probing a copy of the UAT sandbox (never backend/fpa.db):
- Encoded bin-card labels for parts whose part_number contains a
  separator (``SL7/PN-9001``, ``SL7:PN-9002``) resolved to
  BARCODE_UNREGISTERED, so such a changeover could never clear;
  the duplicate guard also compared raw vs canonical forms, so a
  separator-bearing label could clear a second line.
- An empty / remarks-only checks PATCH audited
  CHANGEOVER_CHECKS_UPDATED, making a QM who merely annotated the
  record a four-eyes "checks preparer" barred from clearing it.
- ``from_part_rev_id`` without ``from_part_id`` was silently
  dropped (stored record != submitted payload; identical replay
  then 409'd as a payload mismatch).
- Patrol start accepted a part revision of an inactive part,
  bypassing the identity rule inspection-create/changeover enforce.
Synthetic data only.
"""
import uuid

from tests.conftest import auth
from tests.test_containment_quarantine_phase2 import fresh
from tests.test_patrol_changeover_phase4 import (
    ALL_CHECKS, create_co, due_slot, set_running, upload_photo)


def code(r):
    return r.json()["error"]["code"]


def make_part(client, tokens, part_number, revision_code="A"):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": part_number,
                          "name": "Slice7 synthetic part",
                          "revision_code": revision_code})
    assert r.status_code == 201, r.text
    body = r.json()
    return body["id"], body["revisions"][0]["id"]


def verify(client, tokens, who, record_id, barcode):
    return client.post(
        f"/api/v1/changeovers/{record_id}/verify-barcode",
        headers=auth(tokens, who), json={"barcode": barcode})


def test_separator_part_number_barcode_resolves_and_dedupes(
        client, tokens):
    machine_id, from_part, from_rev, _ = fresh("S7SLASHFROM")
    suffix = uuid.uuid4().hex[:6].upper()
    slash_pn = f"S7/{suffix}-9001"
    colon_pn = f"S7:{suffix}-9002"
    slash_part, slash_rev = make_part(client, tokens, slash_pn)
    colon_part, colon_rev = make_part(client, tokens, colon_pn)

    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, slash_part, slash_rev)
    assert r.status_code == 201, r.text
    rec = r.json()
    # Bare separator-bearing part number: revision unproven, not
    # unregistered and not mixing.
    r = verify(client, tokens, "inspector01", rec["id"], slash_pn)
    assert r.status_code == 422, r.text
    assert code(r) == "BARCODE_REVISION_MISMATCH"
    # Wrong revision of the right (slash) part.
    r = verify(client, tokens, "inspector01", rec["id"],
               f"{slash_pn}|ZZ")
    assert r.status_code == 422, r.text
    assert code(r) == "BARCODE_REVISION_MISMATCH"
    # Correct encoded label passes (was BARCODE_UNREGISTERED).
    r = verify(client, tokens, "inspector01", rec["id"],
               f"{slash_pn}|A")
    assert r.status_code == 200, r.text
    assert r.json()["barcode_match_ok"] is True

    # The same label (separator variant) cannot clear a second line.
    machine2, _p, _r, _a = fresh("S7SLASHDUP")
    r, _ = create_co(client, tokens, "inspector01", machine2,
                     from_part, from_rev, slash_part, slash_rev)
    assert r.status_code == 201, r.text
    dup = verify(client, tokens, "inspector01", r.json()["id"],
                 f"{slash_pn}/A")
    assert dup.status_code == 422, dup.text
    assert code(dup) == "BARCODE_DUPLICATE"

    # Colon-bearing part number, full clear E2E: checks + photo
    # proof by inspector, four-eyes clear by QM.
    machine3, _p, _r, _a = fresh("S7COLON")
    r, _ = create_co(client, tokens, "inspector01", machine3,
                     slash_part, slash_rev, colon_part, colon_rev)
    assert r.status_code == 201, r.text
    rec = r.json()
    # Old (slash) part label is mixing on the new line.
    r = verify(client, tokens, "inspector01", rec["id"],
               f"{slash_pn}|A")
    assert r.status_code == 422, r.text
    assert code(r) == "PART_MIXING_RISK"
    r = verify(client, tokens, "inspector01", rec["id"],
               f"{colon_pn}|A")
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                     headers=auth(tokens, "inspector01"),
                     json=ALL_CHECKS)
    assert r.status_code == 200, r.text
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        assert upload_photo(client, tokens, "inspector01",
                            rec["id"], kind).status_code == 201
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 403, r.text
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLEARED"
    assert r.json()["fpa_requirement_id"]


def test_empty_or_remarks_only_checks_patch_no_four_eyes_lockout(
        client, tokens):
    machine_id, from_part, from_rev, _ = fresh("S7REMARKFROM")
    _m, to_part, to_rev, _ = fresh("S7REMARKTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    rec = r.json()
    from tests.test_patrol_changeover_phase4 import part_number
    r = verify(client, tokens, "inspector01", rec["id"],
               f"{part_number(to_part)}|A")
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                     headers=auth(tokens, "inspector01"),
                     json=ALL_CHECKS)
    assert r.status_code == 200, r.text
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        assert upload_photo(client, tokens, "inspector01",
                            rec["id"], kind).status_code == 201
    ready = client.get(f"/api/v1/changeovers/{rec['id']}",
                       headers=auth(tokens, "qm01")).json()
    assert ready["can_clear"] is True
    # QM annotates only: empty patch is a no-op (no version bump),
    # remarks-only patch must not make QM a checks preparer.
    r = client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                     headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == ready["version"]
    r = client.patch(f"/api/v1/changeovers/{rec['id']}/checks",
                     headers=auth(tokens, "qm01"),
                     json={"checks_remarks": "QM reviewed"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/changeovers/{rec['id']}/clear",
                    headers=auth(tokens, "qm01"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLEARED"


def test_from_revision_without_from_part_rejected(client, tokens):
    machine_id, _p, _r, _a = fresh("S7FROMREV")
    _m, to_part, to_rev, _a = fresh("S7FROMREVTO")
    _m2, orphan_part, orphan_rev, _a = fresh("S7ORPHANREV")
    r = client.post("/api/v1/changeovers",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"evt-{uuid.uuid4().hex}",
                        "machine_id": str(machine_id),
                        "from_part_id": None,
                        "from_part_rev_id": str(orphan_rev),
                        "to_part_id": str(to_part),
                        "to_part_rev_id": str(to_rev)})
    assert r.status_code == 422, r.text
    assert code(r) == "VALIDATION_ERROR"


def test_patrol_start_inactive_part_rejected_slot_stays_due(
        client, tokens):
    machine_id, part_id, rev_id, _ = fresh("S7PATINACTIVE")
    suffix = uuid.uuid4().hex[:6].upper()
    inactive_part, inactive_rev = make_part(
        client, tokens, f"S7-INACTIVE-{suffix}")
    r = client.patch(f"/api/v1/parts/{inactive_part}",
                     headers=auth(tokens, "admin"),
                     json={"is_active": False})
    assert r.status_code == 200, r.text
    assert set_running(client, tokens, "inspector01",
                       machine_id).status_code == 200
    slot = due_slot(client, tokens, machine_id)
    r = client.post(f"/api/v1/patrol/{slot['id']}/start",
                    headers=auth(tokens, "inspector01"),
                    json={"part_revision_id": inactive_rev})
    assert r.status_code == 422, r.text
    # Slot was not consumed by the rejected start.
    slot = due_slot(client, tokens, machine_id)
    r = client.post(f"/api/v1/patrol/{slot['id']}/start",
                    headers=auth(tokens, "inspector01"),
                    json={"part_revision_id": str(rev_id),
                          "batch_lot": "S7-PATROL"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "IN_PROGRESS"
    assert r.json()["inspection_id"]
