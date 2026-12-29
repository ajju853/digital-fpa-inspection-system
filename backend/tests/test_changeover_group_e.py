"""GROUP E changeover hardening.

Revision-only A->B clearable, mixing scan clears barcode_match_ok,
canonical barcode separator variants duplicate-blocked,
preparer/verifier/photo-uploader != clearer, identical proof
photos sha-deduped across kinds/clearances, BLOCKED immutable +
requester cannot cancel blocked, expected_version checked,
create-replay payload mismatch 409. Synthetic data only.
"""
import uuid

from tests.conftest import auth
from tests.test_containment_quarantine_phase2 import fresh
from tests.test_patrol_changeover_phase4 import (
    ALL_CHECKS, create_co, part_number, unique_png, upload_photo)
from tests.test_repeat_defect_warning_change_trigger import _db


def verify(client, tokens, who, record_id, barcode, **over):
    return client.post(
        f"/api/v1/changeovers/{record_id}/verify-barcode",
        headers=auth(tokens, who),
        json={"barcode": barcode, **over})


def get(client, tokens, record_id, who="qe01"):
    r = client.get(f"/api/v1/changeovers/{record_id}",
                   headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()


def checks(client, tokens, who, record_id, **over):
    return client.patch(f"/api/v1/changeovers/{record_id}/checks",
                        headers=auth(tokens, who),
                        json={**ALL_CHECKS, **over})


def clear(client, tokens, who, record_id, **over):
    return client.post(f"/api/v1/changeovers/{record_id}/clear",
                       headers=auth(tokens, who), json=over)


def make_ready(client, tokens, record, to_part, *, preparer="inspector01",
               verifier=None, uploader=None, rev="A"):
    verifier = verifier or preparer
    uploader = uploader or preparer
    r = verify(client, tokens, verifier, record["id"],
               f"{part_number(to_part)}|{rev}")
    assert r.status_code == 200, r.text
    r = checks(client, tokens, preparer, record["id"])
    assert r.status_code == 200, r.text
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        r = upload_photo(client, tokens, uploader, record["id"], kind)
        assert r.status_code == 201, r.text
    return r.json()


def add_revision(part_id, code="B"):
    db = _db()
    try:
        from app import models
        rev = models.PartRevision(part_id=part_id, revision_code=code,
                                  is_current=False)
        db.add(rev)
        db.commit()
        return rev.id
    finally:
        db.close()


def test_revision_only_a_to_b_clearable(client, tokens):
    machine_id, part_id, rev_a, _a = fresh("COE-REV")
    rev_b = add_revision(part_id, "B")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     part_id, rev_a, part_id, rev_b)
    assert r.status_code == 201, r.text
    record = r.json()
    # Old revision label is mixing; bare part number proves nothing.
    old = verify(client, tokens, "inspector01", record["id"],
                 f"{part_number(part_id)}|A")
    assert old.status_code == 422, old.text
    assert old.json()["error"]["code"] == "PART_MIXING_RISK"
    bare = verify(client, tokens, "inspector01", record["id"],
                  part_number(part_id))
    assert bare.status_code == 422
    assert bare.json()["error"]["code"] == (
        "BARCODE_REVISION_MISMATCH")
    # New revision label passes and the clearance can clear.
    ready = make_ready(client, tokens, record, part_id, rev="B")
    assert ready["barcode_match_ok"] is True
    assert ready["can_clear"] is True
    cleared = clear(client, tokens, "qe01", record["id"])
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["status"] == "CLEARED"
    assert cleared.json()["fpa_requirement_id"]


def test_mixing_scan_clears_barcode_match_ok(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-MIXFROM")
    _m, to_part, to_rev, _a = fresh("COE-MIXTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    ready = make_ready(client, tokens, record, to_part)
    assert ready["status"] == "SETUP_VERIFIED"
    assert ready["can_clear"] is True
    mixing = verify(client, tokens, "inspector01", record["id"],
                    f"{part_number(from_part)}|A")
    assert mixing.status_code == 422, mixing.text
    assert mixing.json()["error"]["code"] == "PART_MIXING_RISK"
    after = get(client, tokens, record["id"])
    assert after["barcode_match_ok"] is False
    assert after["can_clear"] is False
    assert after["status"] != "SETUP_VERIFIED"
    assert after["version"] > ready["version"]
    denied = clear(client, tokens, "qe01", record["id"])
    assert denied.status_code == 409, denied.text
    assert "barcode_match_ok" in (
        denied.json()["error"]["details"]["blockers"])
    # Re-scanning the correct label restores clearability.
    again = verify(client, tokens, "inspector01", record["id"],
                   f"{part_number(to_part).upper()}|A")
    assert again.status_code == 200, again.text
    assert again.json()["barcode_match_ok"] is True
    assert clear(client, tokens, "qe01",
                 record["id"]).status_code == 200


def test_canonical_barcode_separator_variants_duplicate(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-SEPFROM")
    _m, to_part, to_rev, _a = fresh("COE-SEPTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    ok = verify(client, tokens, "inspector01", record["id"],
                f" {part_number(to_part).lower()} / a ")
    assert ok.status_code == 200, ok.text
    # Stored canonically regardless of the scanned separator/case.
    assert ok.json()["scanned_new_barcode"] == (
        f"{part_number(to_part).upper()}|A")
    machine2, _p, _r, _a = fresh("COE-SEP2")
    r2, _ = create_co(client, tokens, "inspector01", machine2,
                      from_part, from_rev, to_part, to_rev)
    assert r2.status_code == 201, r2.text
    for variant in (f"{part_number(to_part)}|A",
                    f"{part_number(to_part)}/A",
                    f"{part_number(to_part)}:A"):
        dup = verify(client, tokens, "inspector01", r2.json()["id"],
                     variant)
        assert dup.status_code == 422, (variant, dup.text)
        assert dup.json()["error"]["code"] == "BARCODE_DUPLICATE"


def test_clearer_differs_from_preparer_verifier_uploader(client, tokens):
    # Barcode verifier (QE) cannot clear; QM can.
    machine_id, from_part, from_rev, _a = fresh("COE-EYE1")
    _m, to_part, to_rev, _a = fresh("COE-EYE1TO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    make_ready(client, tokens, record, to_part, verifier="qe01")
    denied = clear(client, tokens, "qe01", record["id"])
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
    assert clear(client, tokens, "qm01",
                 record["id"]).status_code == 200

    # Proof-photo uploader (QE) cannot clear; QM can.
    machine_id, from_part, from_rev, _a = fresh("COE-EYE2")
    _m, to_part, to_rev, _a = fresh("COE-EYE2TO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    make_ready(client, tokens, record, to_part, uploader="qe01")
    denied = clear(client, tokens, "qe01", record["id"])
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
    assert clear(client, tokens, "qm01",
                 record["id"]).status_code == 200

    # Preparer/requester (QE) cannot clear even when someone else
    # verified the barcode and uploaded the photos; QM can.
    machine_id, from_part, from_rev, _a = fresh("COE-EYE3")
    _m, to_part, to_rev, _a = fresh("COE-EYE3TO")
    r, _ = create_co(client, tokens, "qe01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    make_ready(client, tokens, record, to_part,
               preparer="inspector01")
    denied = clear(client, tokens, "qe01", record["id"])
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
    assert clear(client, tokens, "qm01",
                 record["id"]).status_code == 200


def test_identical_proof_photos_sha_dedupe(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-PHOTO")
    _m, to_part, to_rev, _a = fresh("COE-PHOTOTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    same = unique_png()
    first = upload_photo(client, tokens, "inspector01", record["id"],
                         "EMPTY_LINE", content=same)
    assert first.status_code == 201, first.text
    # Same bytes, other kind: cannot prove both checks.
    other_kind = upload_photo(client, tokens, "inspector01",
                              record["id"], "NEW_LABEL", content=same)
    assert other_kind.status_code == 409, other_kind.text
    assert other_kind.json()["error"]["code"] == "PHOTO_DUPLICATE"
    # Exact same record+kind re-upload dedupes to one proof row.
    retry = upload_photo(client, tokens, "inspector01", record["id"],
                         "EMPTY_LINE", content=same)
    assert retry.status_code == 201, retry.text
    assert [p["photo_kind"] for p in retry.json()["photos"]] == [
        "EMPTY_LINE"]
    # Same bytes on another clearance: rejected across records.
    machine2, _p, _r, _a = fresh("COE-PHOTO2")
    r2, _ = create_co(client, tokens, "inspector01", machine2,
                      from_part, from_rev, to_part, to_rev)
    across = upload_photo(client, tokens, "inspector01",
                          r2.json()["id"], "EMPTY_LINE", content=same)
    assert across.status_code == 409, across.text
    assert across.json()["error"]["code"] == "PHOTO_DUPLICATE"
    # A distinct NEW_LABEL photo completes the proof set.
    distinct = upload_photo(client, tokens, "inspector01",
                            record["id"], "NEW_LABEL")
    assert distinct.status_code == 201, distinct.text
    assert len({p["sha256"] for p in distinct.json()["photos"]}) == 2


def test_legacy_duplicate_sha_photos_block_clear(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-LEGACY")
    _m, to_part, to_rev, _a = fresh("COE-LEGACYTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    assert verify(client, tokens, "inspector01", record["id"],
                  f"{part_number(to_part).upper()}|A").status_code == 200
    assert checks(client, tokens, "inspector01",
                  record["id"]).status_code == 200
    up = upload_photo(client, tokens, "inspector01", record["id"],
                      "EMPTY_LINE")
    assert up.status_code == 201, up.text
    # Simulate a pre-hardening duplicate row for the other kind.
    db = _db()
    try:
        from app import changeover_models as cm
        existing = db.query(cm.ChangeoverPhoto).filter_by(
            changeover_id=uuid.UUID(record["id"])).one()
        db.add(cm.ChangeoverPhoto(
            changeover_id=existing.changeover_id,
            photo_kind="NEW_LABEL",
            object_key=f"changeover/legacy-{uuid.uuid4().hex}.png",
            content_type="image/png", size_bytes=existing.size_bytes,
            sha256=existing.sha256,
            uploaded_by=existing.uploaded_by))
        db.commit()
    finally:
        db.close()
    after = get(client, tokens, record["id"])
    assert after["can_clear"] is False
    assert "photos:duplicate_sha" in after["clear_blockers"]
    denied = clear(client, tokens, "qe01", record["id"])
    assert denied.status_code == 409, denied.text
    assert "photos:duplicate_sha" in (
        denied.json()["error"]["details"]["blockers"])


def test_blocked_immutable_and_requester_cannot_cancel(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-BLOCK")
    _m, to_part, to_rev, _a = fresh("COE-BLOCKTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    blocked = client.post(f"/api/v1/changeovers/{record['id']}/block",
                          headers=auth(tokens, "qe01"),
                          json={"reason": "wrong tool fitted"})
    assert blocked.status_code == 200, blocked.text
    version = blocked.json()["version"]
    # Immutable while BLOCKED: checks / barcode / photo / re-block.
    assert checks(client, tokens, "inspector01",
                  record["id"]).status_code == 409
    assert verify(client, tokens, "inspector01", record["id"],
                  f"{part_number(to_part).upper()}|A").status_code == 409
    assert upload_photo(client, tokens, "inspector01", record["id"],
                        "EMPTY_LINE").status_code == 409
    reblock = client.post(f"/api/v1/changeovers/{record['id']}/block",
                          headers=auth(tokens, "qm01"),
                          json={"reason": "another reason"})
    assert reblock.status_code == 409, reblock.text
    assert clear(client, tokens, "qm01",
                 record["id"]).status_code == 409
    after = get(client, tokens, record["id"])
    assert after["status"] == "BLOCKED"
    assert after["block_reason"] == "wrong tool fitted"
    assert after["version"] == version
    assert after["barcode_match_ok"] is False
    assert after["photos"] == []
    # Requester cannot cancel the blocked record away.
    denied = client.post(f"/api/v1/changeovers/{record['id']}/cancel",
                         headers=auth(tokens, "inspector01"),
                         json={"reason": "skip it"})
    assert denied.status_code == 403, denied.text
    assert get(client, tokens, record["id"])["status"] == "BLOCKED"
    # A non-requester QE/QM manager can disposition-cancel it.
    cancelled = client.post(
        f"/api/v1/changeovers/{record['id']}/cancel",
        headers=auth(tokens, "qm01"), json={"reason": "line scrapped"})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"

    # Even a QE requester (who holds changeover:clear) cannot
    # cancel their own blocked record; unblock first, then cancel.
    machine2, _p, _r, _a = fresh("COE-BLOCK2")
    r, _ = create_co(client, tokens, "qe01", machine2,
                     from_part, from_rev, to_part, to_rev)
    record2 = r.json()
    assert client.post(f"/api/v1/changeovers/{record2['id']}/block",
                       headers=auth(tokens, "qm01"),
                       json={"reason": "hold"}).status_code == 200
    denied = client.post(f"/api/v1/changeovers/{record2['id']}/cancel",
                         headers=auth(tokens, "qe01"), json={})
    assert denied.status_code == 403, denied.text
    assert client.post(f"/api/v1/changeovers/{record2['id']}/unblock",
                       headers=auth(tokens, "qm01"),
                       json={}).status_code == 200
    assert client.post(f"/api/v1/changeovers/{record2['id']}/cancel",
                       headers=auth(tokens, "qe01"),
                       json={}).status_code == 200


def test_expected_version_checked_on_mutations(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-VER")
    _m, to_part, to_rev, _a = fresh("COE-VERTO")
    r, _ = create_co(client, tokens, "inspector01", machine_id,
                     from_part, from_rev, to_part, to_rev)
    record = r.json()
    stale = record["version"] + 99
    assert checks(client, tokens, "inspector01", record["id"],
                  expected_version=stale).status_code == 409
    ok = checks(client, tokens, "inspector01", record["id"],
                expected_version=record["version"])
    assert ok.status_code == 200, ok.text
    version = ok.json()["version"]
    assert verify(client, tokens, "inspector01", record["id"],
                  f"{part_number(to_part)}|A",
                  expected_version=stale).status_code == 409
    ok = verify(client, tokens, "inspector01", record["id"],
                f"{part_number(to_part)}|A", expected_version=version)
    assert ok.status_code == 200, ok.text
    version = ok.json()["version"]
    assert upload_photo(client, tokens, "inspector01", record["id"],
                        "EMPTY_LINE",
                        expected_version=stale).status_code == 409
    for kind in ("EMPTY_LINE", "NEW_LABEL"):
        ok = upload_photo(client, tokens, "inspector01", record["id"],
                          kind, expected_version=version)
        assert ok.status_code == 201, ok.text
        version = ok.json()["version"]
    assert clear(client, tokens, "qe01", record["id"],
                 expected_version=stale).status_code == 409
    cleared = clear(client, tokens, "qe01", record["id"],
                    expected_version=version)
    assert cleared.status_code == 200, cleared.text

    # Block / unblock / cancel honour the version too.
    machine2, _p, _r, _a = fresh("COE-VER2")
    r, _ = create_co(client, tokens, "inspector01", machine2,
                     from_part, from_rev, to_part, to_rev)
    record2 = r.json()
    assert client.post(
        f"/api/v1/changeovers/{record2['id']}/block",
        headers=auth(tokens, "qe01"),
        json={"reason": "hold",
              "expected_version": stale}).status_code == 409
    blocked = client.post(
        f"/api/v1/changeovers/{record2['id']}/block",
        headers=auth(tokens, "qe01"),
        json={"reason": "hold",
              "expected_version": record2["version"]})
    assert blocked.status_code == 200, blocked.text
    assert client.post(
        f"/api/v1/changeovers/{record2['id']}/unblock",
        headers=auth(tokens, "qm01"),
        json={"expected_version": stale}).status_code == 409
    unblocked = client.post(
        f"/api/v1/changeovers/{record2['id']}/unblock",
        headers=auth(tokens, "qm01"),
        json={"expected_version": blocked.json()["version"]})
    assert unblocked.status_code == 200, unblocked.text
    assert client.post(
        f"/api/v1/changeovers/{record2['id']}/cancel",
        headers=auth(tokens, "inspector01"),
        json={"expected_version": stale}).status_code == 409
    assert client.post(
        f"/api/v1/changeovers/{record2['id']}/cancel",
        headers=auth(tokens, "inspector01"),
        json={"expected_version": unblocked.json()["version"]}
    ).status_code == 200


def test_create_replay_payload_mismatch_409(client, tokens):
    machine_id, from_part, from_rev, _a = fresh("COE-REPLAY")
    _m, to_part, to_rev, _a = fresh("COE-REPLAYTO")
    r, body = create_co(client, tokens, "inspector01", machine_id,
                        from_part, from_rev, to_part, to_rev)
    assert r.status_code == 201, r.text
    record = r.json()
    # Exact replay: idempotent 200, same record.
    replay = client.post("/api/v1/changeovers",
                         headers=auth(tokens, "inspector01"), json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == record["id"]
    assert replay.json()["duplicate"] is True
    # Same client_event_id, different machine: 409.
    machine2, _p, _r, _a = fresh("COE-REPLAY2")
    mismatch = client.post(
        "/api/v1/changeovers", headers=auth(tokens, "inspector01"),
        json={**body, "machine_id": str(machine2)})
    assert mismatch.status_code == 409, mismatch.text
    # Same client_event_id, different to-part: 409.
    _m, other_part, other_rev, _a = fresh("COE-REPLAYOTHER")
    mismatch = client.post(
        "/api/v1/changeovers", headers=auth(tokens, "inspector01"),
        json={**body, "to_part_id": str(other_part),
              "to_part_rev_id": str(other_rev)})
    assert mismatch.status_code == 409, mismatch.text
    # Same payload from a different user: 409.
    mismatch = client.post("/api/v1/changeovers",
                           headers=auth(tokens, "qe01"), json=body)
    assert mismatch.status_code == 409, mismatch.text
    # Original untouched.
    after = get(client, tokens, record["id"])
    assert after["machine_id"] == str(machine_id)
    assert after["to_part_id"] == str(to_part)
    assert after["status"] == "DRAFT"
