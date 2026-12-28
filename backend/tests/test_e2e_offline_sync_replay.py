"""E2E offline-sync replay contract (area 5/10), backend side.

Pins the exact semantics mobile's syncDraftInspection recovery relies on:
- create with client UUID + Idempotency-Key; identical replay returns
  the same inspection (no duplicate);
- same key with an edited payload (create applied, response lost,
  inspector edited batch/machine before retry) is 422
  IDEMPOTENCY_KEY_REUSE — mobile then recovers by GET-ing the client
  UUID, PATCHes the batch edit, and conflicts on a machine edit;
- stale expected_version is a 409 the mobile versioned-retry handles;
- submit of an incomplete draft is a deterministic 422 (mobile outbox
  now marks it conflict immediately instead of retrying 8 times).
"""
import uuid

from tests.conftest import auth


def _machine_and_revision(client, tokens):
    part = client.post(
        "/api/v1/parts", headers=auth(tokens, "admin"),
        json={"part_number": f"PN-{uuid.uuid4().hex[:8]}",
              "name": "Offline Replay Bracket", "revision_code": "A"})
    assert part.status_code == 201, part.text
    machines = client.get(
        "/api/v1/machines?page_size=200",
        headers=auth(tokens, "inspector01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-01")
    other = next(m for m in machines if m["code"] != "MLD-01")
    return machine, other, part.json()["revisions"][0]["id"]


def _create(client, tokens, body, key):
    headers = {**auth(tokens, "inspector01"), "Idempotency-Key": key}
    return client.post("/api/v1/inspections", headers=headers, json=body)


def test_create_replay_identical_payload_no_duplicate(client, tokens):
    machine, _, revision_id = _machine_and_revision(client, tokens)
    client_id = str(uuid.uuid4())
    body = {"id": client_id, "machine_id": machine["id"],
            "part_revision_id": revision_id, "batch_lot": "LOT-1"}
    key = f"idem-{uuid.uuid4().hex}:create"
    first = _create(client, tokens, body, key)
    assert first.status_code == 201, first.text
    replay = _create(client, tokens, body, key)
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == client_id == first.json()["id"]
    # Client-UUID-only retry (no key) also returns the same record.
    headers = auth(tokens, "inspector01")
    again = client.post("/api/v1/inspections", headers=headers, json=body)
    assert again.status_code in (200, 201), again.text
    assert again.json()["id"] == client_id


def test_create_replay_edited_batch_422_then_client_uuid_recovery(
        client, tokens):
    machine, _, revision_id = _machine_and_revision(client, tokens)
    client_id = str(uuid.uuid4())
    key = f"idem-{uuid.uuid4().hex}:create"
    body = {"id": client_id, "machine_id": machine["id"],
            "part_revision_id": revision_id, "batch_lot": "LOT-1"}
    assert _create(client, tokens, body, key).status_code == 201
    # Response "lost"; inspector edits batch lot, then sync retries.
    edited = {**body, "batch_lot": "LOT-2"}
    retry = _create(client, tokens, edited, key)
    assert retry.status_code == 422, retry.text
    assert retry.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
    # Mobile recovery: GET by client UUID, then PATCH the edit in.
    headers = auth(tokens, "inspector01")
    got = client.get(f"/api/v1/inspections/{client_id}", headers=headers)
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "DRAFT"
    assert got.json()["machine_id"] == machine["id"]
    patched = client.patch(
        f"/api/v1/inspections/{client_id}", headers=headers,
        json={"batch_lot": "LOT-2",
              "expected_version": got.json()["version"]})
    assert patched.status_code == 200, patched.text
    assert patched.json()["batch_lot"] == "LOT-2"


def test_create_replay_edited_machine_original_visible_for_conflict(
        client, tokens):
    machine, other, revision_id = _machine_and_revision(client, tokens)
    client_id = str(uuid.uuid4())
    key = f"idem-{uuid.uuid4().hex}:create"
    body = {"id": client_id, "machine_id": machine["id"],
            "part_revision_id": revision_id, "batch_lot": "LOT-1"}
    assert _create(client, tokens, body, key).status_code == 201
    retry = _create(client, tokens, {**body, "machine_id": other["id"]}, key)
    assert retry.status_code == 422, retry.text
    assert retry.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
    # GET shows the ORIGINAL machine — mobile compares and raises its
    # 409 conflict instead of submitting the old record.
    got = client.get(f"/api/v1/inspections/{client_id}",
                     headers=auth(tokens, "inspector01"))
    assert got.status_code == 200, got.text
    assert got.json()["machine_id"] == machine["id"] != other["id"]


def test_stale_version_409_and_incomplete_submit_422(client, tokens):
    machine, _, revision_id = _machine_and_revision(client, tokens)
    client_id = str(uuid.uuid4())
    created = _create(
        client, tokens,
        {"id": client_id, "machine_id": machine["id"],
         "part_revision_id": revision_id, "batch_lot": "LOT-1"},
        f"idem-{uuid.uuid4().hex}:create")
    assert created.status_code == 201, created.text
    headers = auth(tokens, "inspector01")
    version = created.json()["version"]
    stale = client.patch(
        f"/api/v1/inspections/{client_id}", headers=headers,
        json={"batch_lot": "LOT-X", "expected_version": version + 99})
    assert stale.status_code == 409, stale.text
    # Deterministic submit rejection (missing checkpoints/photos):
    # mobile must not burn 8 FIFO-blocking retries on this.
    submit = client.post(
        f"/api/v1/inspections/{client_id}/submit",
        headers={**headers,
                 "Idempotency-Key": f"idem-{uuid.uuid4().hex}:submit"},
        json={"expected_version": version})
    assert submit.status_code == 422, submit.text
    # Still a DRAFT afterwards — a failed submit mutates nothing.
    got = client.get(f"/api/v1/inspections/{client_id}", headers=headers)
    assert got.json()["status"] == "DRAFT"
