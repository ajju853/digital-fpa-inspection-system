"""Concurrency regression (E2E perf/concurrency agent, 2026-12-26).

Measured bug: 10 inspectors submitting distinct inspections in parallel
gave 1x200 + 9x500 (both rounds). Root cause: inspection_number was
allocated as count+1 with no serialisation, so concurrent submits read
the same count, collided on the unique constraint, and the detection
try/except swallowed the flush IntegrityError leaving the session in
PendingRollbackError at commit -> 500 instead of a clean result.

Fix: serialised number allocation (PostgreSQL advisory xact lock /
SQLite write-lock flush + busy_timeout) deriving from the max suffix,
and the submission flush moved outside the detection try/except.
"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import attach_barcode_photos, auth
from tests.test_api import _machine, _setup_part

N = 10


def _submit_ready_draft(client, tokens, machine, part_rev_id, tag):
    h = auth(tokens, "inspector01")
    insp = client.post("/api/v1/inspections", headers=h, json={
        "machine_id": machine["id"], "part_revision_id": part_rev_id,
        "batch_lot": f"CONC-{tag}"}).json()
    version = insp["version"]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": t, "value": f"{tag}-{t}"}
                       for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    if enabled:
        r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                       headers=h,
                       json={"results": [
                           {"checkpoint_id": c["checkpoint_id"],
                            "result_value": "OK"} for c in enabled],
                           "expected_version": version})
        assert r.status_code == 200, r.text
        version = r.json()["version"]
    grades = client.get("/api/v1/surface-grades", headers=h).json()
    grade_a = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"surface_grade_id": grade_a,
                           "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    attach_barcode_photos(client, h, insp["id"])
    return insp["id"], version


def _parallel(jobs):
    barrier = threading.Barrier(len(jobs))

    def run(job):
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait(timeout=60)
            return job(c)

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        return list(ex.map(run, jobs))


def test_concurrent_submits_all_succeed_distinct_numbers(client, tokens):
    part = _setup_part(client, tokens)
    part_rev_id = part["revisions"][0]["id"]
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    drafts = [
        _submit_ready_draft(client, tokens, machines[i], part_rev_id,
                            f"S{i}-{uuid.uuid4().hex[:6]}")
        for i in range(N)
    ]
    h = auth(tokens, "inspector01")
    jobs = [
        (lambda iid, ver: lambda c: c.post(
            f"/api/v1/inspections/{iid}/submit",
            headers={**h, "Idempotency-Key": f"conc-submit-{iid}"},
            json={"expected_version": ver}))(iid, ver)
        for iid, ver in drafts
    ]
    responses = _parallel(jobs)
    codes = [r.status_code for r in responses]
    assert codes == [200] * N, [(r.status_code, r.text[:200])
                                for r in responses]
    numbers = [r.json()["inspection_number"] for r in responses]
    assert len(set(numbers)) == N, numbers
    assert all(r.json()["status"] in ("APPROVED", "UNDER_REVIEW", "REJECTED")
               for r in responses)


def test_concurrent_idempotent_creates_exactly_one(client, tokens):
    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-02")
    h = auth(tokens, "inspector01")
    key = f"conc-idem-{uuid.uuid4().hex[:8]}"
    payload = {"machine_id": machine["id"],
               "part_revision_id": part["revisions"][0]["id"],
               "batch_lot": "CONC-IDEM"}
    jobs = [lambda c: c.post("/api/v1/inspections",
                             headers={**h, "Idempotency-Key": key},
                             json=payload) for _ in range(N)]
    responses = _parallel(jobs)
    codes = [r.status_code for r in responses]
    # SEC-FPA-019: losers replay the winner — all 201, one record,
    # never a 409 for asking for exactly what the winner created.
    assert codes == [201] * N, codes
    created_ids = {r.json()["id"] for r in responses}
    assert len(created_ids) == 1, created_ids
