"""SEC-FPA-002/003/016/017/019/020/035 regression tests.

Backend concurrency/workflow fixes:
- 002 photo-delete race defeats submit gate
- 003 expected_version optional (stale overwrite)
- 016 optimistic locking check-then-act
- 017 original disposition while revision open
- 019 concurrent idempotent create 409 / key length
- 020 review atomic claim (+ review idempotency)
- 035 idempotency replay stale/ghost + client timestamps
"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import attach_barcode_photos, auth, fill_unset_checkpoints
from tests.test_api import _complete_and_submit, _create_draft, _machine, _setup_part


def _parallel(jobs):
    barrier = threading.Barrier(len(jobs))

    def run(job):
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait(timeout=60)
            return job(c)

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        return list(ex.map(run, jobs))


def _complete_draft(client, tokens, insp):
    """Complete a draft (grade/barcodes/checkpoints/photos); return the
    version a submit must send. Does not submit."""
    h = auth(tokens, "inspector01")
    suffix = uuid.uuid4().hex[:6]
    grades = client.get("/api/v1/surface-grades", headers=h).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"surface_grade_id": grade_id,
                           "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": t, "value": f"{t}-{suffix}"}
                       for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = fill_unset_checkpoints(client, h, insp["id"],
                                     r.json()["version"])
    attach_barcode_photos(client, h, insp["id"])
    return version


def _detail(client, tokens, iid, who="qe01"):
    r = client.get(f"/api/v1/inspections/{iid}", headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- SEC-FPA-003: expected_version required ----------------

def test_missing_expected_version_blocks_draft_mutations_and_submit(
        client, tokens):
    h = auth(tokens, "inspector01")
    insp = _create_draft(client, tokens, "MLD-04")
    cp_id = insp["checkpoints"][0]["checkpoint_id"]

    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"batch_lot": "STALE-WRITE"})
    assert r.status_code == 422, r.text
    assert "expected_version" in r.json()["error"]["details"]["fields"]

    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=h, json={"results": [
                       {"checkpoint_id": cp_id, "result_value": "OK"}]})
    assert r.status_code == 422, r.text

    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [{"barcode_type": "INTERNAL",
                                       "value": "X-1"}]})
    assert r.status_code == 422, r.text

    # Nothing was written by the version-less attempts.
    detail = _detail(client, tokens, insp["id"], "inspector01")
    assert detail["version"] == insp["version"]
    assert detail["batch_lot"] == "LOT-1"
    assert detail["barcodes"] == []

    version = _complete_draft(client, tokens, insp)
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit", headers=h,
                    json={})
    assert r.status_code == 422, r.text
    assert "expected_version" in r.json()["error"]["details"]["fields"]
    assert _detail(client, tokens, insp["id"],
                   "inspector01")["status"] == "DRAFT"
    # With the version it submits normally.
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit", headers=h,
                    json={"expected_version": version})
    assert r.status_code == 200, r.text


# ---------------- SEC-FPA-016: atomic optimistic-lock claim ----------------

def test_concurrent_checkpoint_puts_exactly_one_wins(client, tokens):
    h = auth(tokens, "inspector01")
    insp = _create_draft(client, tokens, "MLD-05")
    cp_id = insp["checkpoints"][0]["checkpoint_id"]
    jobs = [
        (lambda val: lambda c: c.put(
            f"/api/v1/inspections/{insp['id']}/checkpoints", headers=h,
            json={"results": [{"checkpoint_id": cp_id,
                               "result_value": val,
                               "remark": val}],
                  "expected_version": insp["version"]}))(
            f"VAL-{i}")
        for i in range(6)
    ]
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200] + [409] * 5, [(r.status_code, r.text[:200])
                                        for r in responses]
    winner = next(r for r in responses if r.status_code == 200)
    assert winner.json()["version"] == insp["version"] + 1
    detail = _detail(client, tokens, insp["id"], "inspector01")
    assert detail["version"] == insp["version"] + 1


def test_concurrent_gauge_patch_exactly_one_wins(client, tokens):
    h = auth(tokens, "qm01")
    suffix = uuid.uuid4().hex[:8]
    created = client.post("/api/v1/gauges", headers=h, json={
        "code": f"SEC16-{suffix}", "name": "Sec16",
        "gauge_type": "Micrometer"})
    assert created.status_code == 201, created.text
    gauge = created.json()
    jobs = [
        (lambda name: lambda c: c.patch(
            f"/api/v1/gauges/{gauge['id']}", headers=h,
            json={"name": name,
                  "expected_version": gauge["version"]}))(
            f"Name-{i}")
        for i in range(4)
    ]
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200, 409, 409, 409], codes


# ---------------- SEC-FPA-002: photo-delete vs submit race ----------------

def test_photo_delete_cannot_defeat_submit_gate(client, tokens):
    h = auth(tokens, "inspector01")
    for machine_code in ("MLD-06", "MLD-07", "MLD-08"):
        insp = _create_draft(client, tokens, machine_code)
        version = _complete_draft(client, tokens, insp)
        detail = _detail(client, tokens, insp["id"], "inspector01")
        barcode_photo = next(p for p in detail["photos"]
                             if p["photo_type"] == "BARCODE_INTERNAL"
                             and p["upload_status"] == "READY")
        jobs = [
            lambda c: c.post(f"/api/v1/inspections/{insp['id']}/submit",
                             headers=h,
                             json={"expected_version": version}),
            lambda c: c.delete(f"/api/v1/photos/{barcode_photo['id']}",
                               headers=h),
        ]
        submit_r, delete_r = _parallel(jobs)
        assert submit_r.status_code in (200, 409, 422), submit_r.text
        assert delete_r.status_code in (200, 409), delete_r.text
        # The invariant: never a submitted record missing the deleted
        # mandatory barcode photo.
        assert not (submit_r.status_code == 200
                    and delete_r.status_code == 200), (
            submit_r.text, delete_r.text)
        final = _detail(client, tokens, insp["id"], "inspector01")
        if final["status"] != "DRAFT":
            ready_types = {p["photo_type"] for p in final["photos"]
                           if p["upload_status"] == "READY"}
            assert {"BARCODE_INTERNAL", "BARCODE_EXTERNAL",
                    "BARCODE_BIN_CARD"} <= ready_types
        else:
            # Delete won: a fresh submit must hit the completeness
            # gate, not slip through on the stale gate computation.
            r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                            headers=h,
                            json={"expected_version": final["version"]})
            assert r.status_code == 422, r.text
            assert "barcode_photo:INTERNAL" in \
                r.json()["error"]["details"]["missing"]


# ---------------- SEC-FPA-017: disposition while revision open ----------------

def test_no_disposition_of_original_while_revision_open(client, tokens):
    insp = _create_draft(client, tokens, "MLD-09")
    r = _complete_and_submit(client, tokens, insp)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "UNDER_REVIEW"
    qe = auth(tokens, "qe01")
    rev = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                      headers=qe,
                      json={"action": "REQUEST_REVISION",
                            "comment": "redo barcode photo"})
    assert rev.status_code == 200, rev.text
    assert rev.json()["revision_inspection_id"]

    for action in ("APPROVE", "REJECT_CONFIRM", "CLOSE"):
        r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=qe,
                        json={"action": action, "comment": "decide now"})
        assert r.status_code == 409, (action, r.text)
    # COMMENT remains allowed and the original is untouched.
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=qe,
                    json={"action": "COMMENT", "comment": "waiting"})
    assert r.status_code == 200, r.text
    assert _detail(client, tokens, insp["id"])["status"] == "UNDER_REVIEW"


# ---------------- SEC-FPA-019: concurrent idempotent create ----------------

def test_concurrent_idempotent_create_all_replay_winner(client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-10")
    h = {**auth(tokens, "inspector01"),
         "Idempotency-Key": f"sec019-{uuid.uuid4().hex}"}
    payload = {"machine_id": machine["id"],
               "part_revision_id": part["revisions"][0]["id"],
               "batch_lot": f"SEC019-{uuid.uuid4().hex[:6]}"}
    jobs = [lambda c: c.post("/api/v1/inspections", headers=h,
                             json=payload) for _ in range(8)]
    responses = _parallel(jobs)
    assert [r.status_code for r in responses] == [201] * 8, \
        [(r.status_code, r.text[:200]) for r in responses]
    assert len({r.json()["id"] for r in responses}) == 1


def test_idempotency_key_length_validated(client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-11")
    payload = {"machine_id": machine["id"],
               "part_revision_id": part["revisions"][0]["id"]}
    too_long = "k" * 129
    r = client.post("/api/v1/inspections",
                    headers={**auth(tokens, "inspector01"),
                             "Idempotency-Key": too_long},
                    json=payload)
    assert r.status_code == 422, r.text
    # Exactly 128 (the column length) is accepted.
    r = client.post("/api/v1/inspections",
                    headers={**auth(tokens, "inspector01"),
                             "Idempotency-Key": "k" * 128},
                    json=payload)
    assert r.status_code == 201, r.text
    insp = r.json()
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers={**auth(tokens, "inspector01"),
                             "Idempotency-Key": too_long},
                    json={"expected_version": insp["version"]})
    assert r.status_code == 422, r.text
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers={**auth(tokens, "qe01"),
                             "Idempotency-Key": too_long},
                    json={"action": "COMMENT", "comment": "x"})
    assert r.status_code == 422, r.text


# ---------------- SEC-FPA-020: review atomic claim + idempotency ----------------

def test_concurrent_reviews_exactly_one_wins(client, tokens):
    insp = _create_draft(client, tokens, "MLD-12")
    r = _complete_and_submit(client, tokens, insp)
    assert r.status_code == 200, r.text
    jobs = [
        lambda c: c.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"),
                         json={"action": "APPROVE", "comment": "ok"}),
        lambda c: c.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qm01"),
                         json={"action": "CLOSE", "comment": "close it"}),
        lambda c: c.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qe01"),
                         json={"action": "REQUEST_REVISION",
                               "comment": "redo"}),
        lambda c: c.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=auth(tokens, "qm01"),
                         json={"action": "REQUEST_REVISION",
                               "comment": "redo too"}),
    ]
    responses = _parallel(jobs)
    codes = sorted(r.status_code for r in responses)
    assert codes == [200, 409, 409, 409], \
        [(r.status_code, r.text[:200]) for r in responses]
    detail = _detail(client, tokens, insp["id"])
    winner = next(r for r in responses if r.status_code == 200)
    assert detail["status"] == winner.json()["to_status"]


def test_review_idempotency_and_expected_version(client, tokens):
    insp = _create_draft(client, tokens, "MLD-13")
    r = _complete_and_submit(client, tokens, insp)
    assert r.status_code == 200, r.text
    detail = _detail(client, tokens, insp["id"])
    qe = {**auth(tokens, "qe01"),
          "Idempotency-Key": f"sec020-{uuid.uuid4().hex}"}
    # Stale expected_version is refused before any decision.
    stale = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=auth(tokens, "qe01"),
                        json={"action": "APPROVE", "comment": "ok",
                              "expected_version": detail["version"] + 9})
    assert stale.status_code == 409, stale.text

    body = {"action": "APPROVE", "comment": "verified",
            "expected_version": detail["version"]}
    first = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=qe, json=body)
    assert first.status_code == 200, first.text
    replay = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                         headers=qe, json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    # Same key, different payload -> reuse refusal, no second decision.
    reuse = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=qe,
                        json={"action": "CLOSE", "comment": "changed"})
    assert reuse.status_code == 422, reuse.text
    assert _detail(client, tokens, insp["id"])["status"] == "APPROVED"


# ---------------- SEC-FPA-035: replay stale/ghost + client timestamps ----------------

def test_create_replay_returns_current_state_not_stale_snapshot(
        client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-14")
    h = {**auth(tokens, "inspector01"),
         "Idempotency-Key": f"sec035-{uuid.uuid4().hex}:create"}
    payload = {"id": str(uuid.uuid4()), "machine_id": machine["id"],
               "part_revision_id": part["revisions"][0]["id"],
               "batch_lot": "ORIGINAL"}
    first = client.post("/api/v1/inspections", headers=h, json=payload)
    assert first.status_code == 201, first.text
    patched = client.patch(
        f"/api/v1/inspections/{first.json()['id']}",
        headers=auth(tokens, "inspector01"),
        json={"batch_lot": "EDITED",
              "expected_version": first.json()["version"]})
    assert patched.status_code == 200, patched.text
    replay = client.post("/api/v1/inspections", headers=h, json=payload)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == first.json()["id"]
    assert replay.json()["batch_lot"] == "EDITED"
    assert replay.json()["version"] == patched.json()["version"]


def test_create_replay_after_draft_deleted_recreates_not_ghost(
        client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-15")
    h = {**auth(tokens, "inspector01"),
         "Idempotency-Key": f"sec035-{uuid.uuid4().hex}:create"}
    payload = {"id": str(uuid.uuid4()), "machine_id": machine["id"],
               "part_revision_id": part["revisions"][0]["id"]}
    first = client.post("/api/v1/inspections", headers=h, json=payload)
    assert first.status_code == 201, first.text
    deleted = client.delete(
        f"/api/v1/inspections/{first.json()['id']}",
        headers=auth(tokens, "inspector01"))
    assert deleted.status_code == 200, deleted.text
    replay = client.post("/api/v1/inspections", headers=h, json=payload)
    assert replay.status_code == 201, replay.text
    # The replayed record must actually exist now (not a ghost 201).
    got = client.get(f"/api/v1/inspections/{replay.json()['id']}",
                     headers=auth(tokens, "inspector01"))
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "DRAFT"


def test_client_timestamps_window_validated(client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-16")
    h = auth(tokens, "inspector01")
    now = datetime.now(timezone.utc)
    base = {"machine_id": machine["id"],
            "part_revision_id": part["revisions"][0]["id"]}
    for bad in (now + timedelta(days=2), now - timedelta(days=100)):
        r = client.post("/api/v1/inspections", headers=h, json={
            **base, "client_created_at": bad.isoformat()})
        assert r.status_code == 422, (bad, r.text)
    # Recent offline creation (with a non-UTC offset) is fine.
    recent_ist = (now - timedelta(hours=3)).astimezone(
        timezone(timedelta(hours=5, minutes=30)))
    r = client.post("/api/v1/inspections", headers=h, json={
        **base, "client_created_at": recent_ist.isoformat()})
    assert r.status_code == 201, r.text
    insp = r.json()

    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [{
                       "barcode_type": "INTERNAL", "value": "TS-1",
                       "scanned_at": (now + timedelta(days=30)).isoformat()}],
                       "expected_version": insp["version"]})
    assert r.status_code == 422, r.text

    r = client.post(f"/api/v1/inspections/{insp['id']}/photos", headers=h,
                    json={"photo_type": "SURFACE",
                          "content_type": "image/png",
                          "captured_at": (now - timedelta(days=365))
                          .isoformat()})
    assert r.status_code == 422, r.text
