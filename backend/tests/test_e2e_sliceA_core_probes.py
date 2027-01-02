"""Slice A E2E probes: backend core FPA/auth/RBAC/inspections/photos/
offline-sync. Written as live TestClient probes against a temp DB
(conftest), all roles incl. forbidden ops and negative cases.
Suspected-bug assertions encode the CORRECT behaviour; failures here
were confirmed bugs, fixed with these as regression tests.
"""
import io
import uuid

from tests.conftest import (PNG_1PX, attach_barcode_photos,
                            attach_checkpoint_photo, auth, login)


def _master(client, tokens, who="inspector01"):
    h = auth(tokens, who)
    machine = client.get("/api/v1/machines?limit=5", headers=h).json()["data"][0]
    part = client.get("/api/v1/parts?limit=5", headers=h).json()["data"][0]
    grade = next(g for g in client.get(
        "/api/v1/surface-grades", headers=h).json() if g["code"] == "A")
    return machine, part["revisions"][0], grade


def _draft(client, tokens, who="inspector01", **kw):
    machine, rev, grade = _master(client, tokens, who)
    body = {"machine_id": machine["id"], "part_revision_id": rev["id"]}
    body.update(kw)
    r = client.post("/api/v1/inspections", headers=auth(tokens, who), json=body)
    assert r.status_code == 201, r.text
    return r.json(), grade


def _complete(client, tokens, insp, grade, who="inspector01", ng_first=False):
    h = auth(tokens, who)
    iid, ver = insp["id"], insp["version"]
    r = client.patch(f"/api/v1/inspections/{iid}", headers=h,
                     json={"surface_grade_id": grade["id"],
                           "batch_lot": "LOT-SLICEA",
                           "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    tag = uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{iid}/barcodes", headers=h, json={
        "barcodes": [{"barcode_type": t, "value": f"{t}-{tag}"}
                     for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
        "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    results = [{"checkpoint_id": c["checkpoint_id"], "result_value": "OK"}
               for c in insp["checkpoints"]]
    if ng_first:
        results[0] = {"checkpoint_id": insp["checkpoints"][0]["checkpoint_id"],
                      "result_value": "NG", "remark": "flash"}
    r = client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h,
                   json={"results": results, "expected_version": ver})
    assert r.status_code == 200, r.text
    ver = r.json()["version"]
    attach_barcode_photos(client, h, iid)
    if ng_first:
        attach_checkpoint_photo(
            client, h, iid, insp["checkpoints"][0]["checkpoint_id"])
    return ver


def _submitted(client, tokens, who="inspector01", ng_first=False):
    insp, grade = _draft(client, tokens, who)
    ver = _complete(client, tokens, insp, grade, who, ng_first)
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers=auth(tokens, who),
                    json={"expected_version": ver})
    assert r.status_code == 200, r.text
    return insp, r.json()


# ---------------- Auth / RBAC ----------------

def test_auth_negative_and_forbidden_matrix(client, tokens):
    store = login(client, "store01")
    hs = {"Authorization": f"Bearer {store['access_token']}"}
    # unauthenticated / garbage / wrong-type token
    assert client.get("/api/v1/inspections").status_code == 401
    assert client.get("/api/v1/inspections", headers={
        "Authorization": "Bearer garbage"}).status_code == 401
    assert client.get("/api/v1/inspections", headers={
        "Authorization": f"Bearer {tokens['inspector01']['refresh_token']}"
    }).status_code == 401
    # generic login errors (no enumeration): unknown == wrong password
    a = client.post("/api/v1/auth/login", json={
        "username": "no-such-user", "password": "Whatever@12345"})
    b = client.post("/api/v1/auth/login", json={
        "username": "inspector01", "password": "WrongPass@12345"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]
    # forbidden per role
    insp, _grade = _draft(client, tokens)
    machine, rev, _ = _master(client, tokens)
    create_body = {"machine_id": machine["id"], "part_revision_id": rev["id"]}
    for who in ("admin",):
        h = auth(tokens, who)
        assert client.post("/api/v1/inspections", headers=h,
                           json=create_body).status_code == 403
        assert client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                           headers=h, json={"action": "APPROVE",
                                            "comment": "x"}).status_code == 403
        assert client.post(f"/api/v1/inspections/{insp['id']}/photos",
                           headers=h, json={"photo_type": "GENERAL"}
                           ).status_code == 403
        # admin view-only: can read inspection + queue
        assert client.get(f"/api/v1/inspections/{insp['id']}",
                          headers=h).status_code == 200
        assert client.get("/api/v1/reviews/queue", headers=h).status_code == 200
    for who in ("inspector01", "qe01"):
        assert client.get("/api/v1/users",
                          headers=auth(tokens, who)).status_code == 403
        assert client.post("/api/v1/users", headers=auth(tokens, who), json={
            "username": f"probe{uuid.uuid4().hex[:6]}", "full_name": "P",
            "password": "TempPass@12345", "roles": ["INSPECTOR"]}
        ).status_code == 403
    # QM: users view, not manage; settings view, not manage
    assert client.get("/api/v1/users",
                      headers=auth(tokens, "qm01")).status_code == 200
    assert client.post("/api/v1/users", headers=auth(tokens, "qm01"), json={
        "username": f"probe{uuid.uuid4().hex[:6]}", "full_name": "P",
        "password": "TempPass@12345", "roles": ["INSPECTOR"]}
    ).status_code == 403
    assert client.get("/api/v1/settings",
                      headers=auth(tokens, "inspector01")).status_code == 403
    # store receiver: no inspections/dashboard/users/review
    assert client.get("/api/v1/inspections", headers=hs).status_code == 403
    assert client.post("/api/v1/inspections", headers=hs,
                       json=create_body).status_code == 403
    assert client.get("/api/v1/dashboard/summary", headers=hs).status_code == 403
    assert client.get("/api/v1/users", headers=hs).status_code == 403
    assert client.get("/api/v1/reviews/queue", headers=hs).status_code == 403
    # inspector cannot review / queue / barcode-lookup
    h = auth(tokens, "inspector01")
    assert client.get("/api/v1/reviews/queue", headers=h).status_code == 403
    assert client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                       headers=h, json={"action": "APPROVE",
                                        "comment": "x"}).status_code == 403
    assert client.post("/api/v1/inspections/barcode-lookup?value=X1",
                       headers=h).status_code == 403


def test_cross_owner_and_reviewer_cannot_edit_draft(client, tokens):
    # second inspector via admin
    uname = f"insp{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": uname, "full_name": "Probe Inspector",
        "password": "TempPass@12345", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    other = login(client, uname, "TempPass@12345")
    ho = {"Authorization": f"Bearer {other['access_token']}"}
    insp, _ = _draft(client, tokens)
    iid, ver = insp["id"], insp["version"]
    cp = insp["checkpoints"][0]["checkpoint_id"]
    for h in (ho, auth(tokens, "qe01"), auth(tokens, "qm01")):
        # other inspector: invisible (404); QE/QM: visible but not editable
        assert client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
            "batch_lot": "HACK", "expected_version": ver}
        ).status_code in (403, 404)
        assert client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h,
                          json={"results": [{"checkpoint_id": cp,
                                             "result_value": "OK"}],
                                "expected_version": ver}
                          ).status_code in (403, 404)
        assert client.put(f"/api/v1/inspections/{iid}/barcodes", headers=h,
                          json={"barcodes": [{"barcode_type": "INTERNAL",
                                              "value": "HACK1"}],
                                "expected_version": ver}
                          ).status_code in (403, 404)
        assert client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                           json={"expected_version": ver}
                           ).status_code in (403, 404)
        assert client.delete(f"/api/v1/inspections/{iid}",
                             headers=h).status_code in (403, 404)
        assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h,
                           json={"photo_type": "GENERAL"}
                           ).status_code in (403, 404)
    assert client.get(f"/api/v1/inspections/{iid}", headers=ho).status_code == 404
    assert client.get(f"/api/v1/inspections/{iid}/revisions",
                      headers=ho).status_code == 404
    # list scoping: other inspector sees none of inspector01's; admin sees it
    lst = client.get("/api/v1/inspections?limit=100", headers=ho).json()
    assert all(i["id"] != iid for i in lst["data"])
    lst = client.get("/api/v1/inspections?limit=100",
                     headers=auth(tokens, "admin")).json()
    assert any(i["id"] == iid for i in lst["data"])
    # draft untouched
    got = client.get(f"/api/v1/inspections/{iid}",
                     headers=auth(tokens, "inspector01")).json()
    assert got["version"] == ver and got["batch_lot"] is None


def test_four_eyes_qe_and_qm_own_submission(client, tokens):
    for who, approver in (("qe01", "qm01"), ("qm01", "qe01")):
        insp, sub = _submitted(client, tokens, who=who)
        assert sub["status"] in ("UNDER_REVIEW", "REJECTED", "APPROVED")
        if sub["status"] == "APPROVED":
            continue
        for action in ("APPROVE", "REJECT_CONFIRM", "CLOSE",
                       "REQUEST_REVISION", "ESCALATE"):
            r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                            headers=auth(tokens, who),
                            json={"action": action, "comment": "self"})
            assert r.status_code == 403, (who, action, r.text)
        # other reviewer can approve
        r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                        headers=auth(tokens, approver),
                        json={"action": "APPROVE", "comment": "verified"})
        assert r.status_code == 200, r.text
        assert r.json()["to_status"] == "APPROVED"


def test_refresh_logout_and_must_change_gate(client, tokens):
    body = login(client, "inspector01")
    h = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200
    out = client.post("/api/v1/auth/logout", headers=h,
                      json={"refresh_token": body["refresh_token"]})
    assert out.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401
    assert client.post("/api/v1/auth/refresh",
                       json={"refresh_token": body["refresh_token"]}
                       ).status_code == 401
    # must_change_password: fresh admin-created user blocked from data
    uname = f"gate{uuid.uuid4().hex[:8]}"
    assert client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": uname, "full_name": "Gate", "password": "TempPass@12345",
        "roles": ["INSPECTOR"]}).status_code == 201
    raw = client.post("/api/v1/auth/login", json={
        "username": uname, "password": "TempPass@12345"}).json()
    assert raw["user"]["must_change_password"] is True
    hg = {"Authorization": f"Bearer {raw['access_token']}"}
    assert client.get("/api/v1/inspections", headers=hg).status_code == 403
    assert client.get("/api/v1/sync/reference-data", headers=hg).status_code == 403
    assert client.post("/api/v1/sync/sessions", headers=hg,
                       json={"device_id": "d1"}).status_code == 403
    # same-password change refused; real change revokes old tokens
    assert client.post("/api/v1/auth/change-password", headers=hg, json={
        "current_password": "TempPass@12345",
        "new_password": "TempPass@12345"}).status_code == 422
    assert client.post("/api/v1/auth/change-password", headers=hg, json={
        "current_password": "TempPass@12345",
        "new_password": "NewPass@123456"}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=hg).status_code == 401


# ---------------- Inspections core ----------------

def test_create_negative_and_idempotent_retry_payload_mismatch(client, tokens):
    h = auth(tokens, "inspector01")
    machine, rev, _ = _master(client, tokens)
    assert client.post("/api/v1/inspections", headers=h, json={
        "machine_id": str(uuid.uuid4()), "part_revision_id": rev["id"]}
    ).status_code == 422
    assert client.post("/api/v1/inspections", headers=h, json={
        "machine_id": machine["id"], "part_revision_id": str(uuid.uuid4())}
    ).status_code == 422
    assert client.post("/api/v1/inspections", headers=h, json={
        "machine_id": machine["id"], "part_revision_id": rev["id"],
        "status": "APPROVED"}).status_code == 422  # unknown field, no client status
    cid = str(uuid.uuid4())
    body = {"id": cid, "machine_id": machine["id"],
            "part_revision_id": rev["id"], "batch_lot": "LOT-A"}
    r1 = client.post("/api/v1/inspections", headers=h, json=body)
    assert r1.status_code == 201, r1.text
    # exact retry: same record
    r2 = client.post("/api/v1/inspections", headers=h, json=body)
    assert r2.status_code == 201 and r2.json()["id"] == cid
    # same client UUID, different batch: must NOT silently drop the change
    r3 = client.post("/api/v1/inspections", headers=h,
                     json={**body, "batch_lot": "LOT-B"})
    assert r3.status_code == 409, r3.text
    # another user reusing the UUID: conflict, no leak of the record
    r4 = client.post("/api/v1/inspections", headers=auth(tokens, "qe01"),
                     json=body)
    assert r4.status_code == 409


def test_draft_mutation_version_and_validation_negatives(client, tokens):
    insp, grade = _draft(client, tokens)
    h = auth(tokens, "inspector01")
    iid, ver = insp["id"], insp["version"]
    cp = insp["checkpoints"][0]["checkpoint_id"]
    # missing / stale expected_version
    assert client.patch(f"/api/v1/inspections/{iid}", headers=h,
                        json={"batch_lot": "X"}).status_code == 422
    assert client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
        "batch_lot": "X", "expected_version": ver + 9}).status_code == 409
    assert client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
        "batch_lot": "X", "expected_version": str(ver)}).status_code == 422
    assert client.patch(f"/api/v1/inspections/{iid}", headers=h, json={
        "surface_grade_id": str(uuid.uuid4()),
        "expected_version": ver}).status_code == 422
    # checkpoints: duplicate / unknown / garbage result stays UNSET at submit
    assert client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h, json={
        "results": [{"checkpoint_id": cp, "result_value": "OK"},
                    {"checkpoint_id": cp, "result_value": "NG"}],
        "expected_version": ver}).status_code == 422
    assert client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h, json={
        "results": [{"checkpoint_id": str(uuid.uuid4()),
                     "result_value": "OK"}],
        "expected_version": ver}).status_code == 422
    # empty mutation must not bump version (offline client version drift)
    r = client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h,
                   json={"results": [], "expected_version": ver})
    assert r.status_code == 200 and r.json()["version"] == ver, r.text
    r = client.put(f"/api/v1/inspections/{iid}/barcodes", headers=h,
                   json={"barcodes": [], "expected_version": ver})
    assert r.status_code == 200 and r.json()["version"] == ver, r.text
    r = client.patch(f"/api/v1/inspections/{iid}", headers=h,
                     json={"expected_version": ver})
    assert r.status_code == 200 and r.json()["version"] == ver, r.text
    # barcodes negatives
    for payload in (
            [{"barcode_type": "BOGUS", "value": "X1"}],
            [{"barcode_type": "INTERNAL", "value": "  "}],
            [{"barcode_type": "INTERNAL", "value": "X" * 129}],
            [{"barcode_type": "INTERNAL", "value": "X1",
              "scan_source": "MANUAL"}],
            [{"barcode_type": "INTERNAL", "value": "X1"},
             {"barcode_type": "INTERNAL", "value": "X2"}],
            [{"barcode_type": "INTERNAL", "value": "SAME"},
             {"barcode_type": "EXTERNAL", "value": "same"}]):
        assert client.put(f"/api/v1/inspections/{iid}/barcodes", headers=h,
                          json={"barcodes": payload,
                                "expected_version": ver}
                          ).status_code == 422, payload
    # submit incomplete: missing list names barcodes/grade/photos/checkpoints
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": ver})
    assert r.status_code == 422
    missing = r.json()["error"]["details"]["missing"]
    assert "surface_grade" in missing and "barcode:INTERNAL" in missing
    assert any(m.startswith("barcode_photo:") for m in missing)
    # delete draft ok, then gone; submitted cannot delete (covered elsewhere)
    assert client.delete(f"/api/v1/inspections/{iid}", headers=h).status_code == 200
    assert client.get(f"/api/v1/inspections/{iid}", headers=h).status_code == 404
    assert client.delete(f"/api/v1/inspections/{iid}", headers=h).status_code == 404


def test_ng_submit_gates_and_review_transitions(client, tokens):
    insp, grade = _draft(client, tokens)
    h = auth(tokens, "inspector01")
    iid = insp["id"]
    ver = _complete(client, tokens, insp, grade, ng_first=True)
    # remove NG remark by re-saving checkpoints without it -> blocked
    results = [{"checkpoint_id": c["checkpoint_id"], "result_value": "OK"}
               for c in insp["checkpoints"]]
    results[0] = {"checkpoint_id": insp["checkpoints"][0]["checkpoint_id"],
                  "result_value": "NG"}
    r = client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h,
                   json={"results": results, "expected_version": ver})
    ver = r.json()["version"]
    r = client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                    json={"expected_version": ver})
    assert r.status_code == 422
    assert any(m.startswith("remark:")
               for m in r.json()["error"]["details"]["missing"])
    # restore remark -> submits REJECTED (mandatory NG)
    results[0]["remark"] = "flash"
    r = client.put(f"/api/v1/inspections/{iid}/checkpoints", headers=h,
                   json={"results": results, "expected_version": ver})
    ver = r.json()["version"]
    key = {"Idempotency-Key": str(uuid.uuid4())}
    r = client.post(f"/api/v1/inspections/{iid}/submit",
                    headers={**h, **key}, json={"expected_version": ver})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED", r.text
    # idempotent submit replay; fresh submit on submitted -> 409
    r2 = client.post(f"/api/v1/inspections/{iid}/submit",
                     headers={**h, **key}, json={"expected_version": ver})
    assert r2.status_code == 200 and r2.json() == r.json()
    assert client.post(f"/api/v1/inspections/{iid}/submit", headers=h,
                       json={"expected_version": ver + 1}).status_code == 409
    assert client.delete(f"/api/v1/inspections/{iid}", headers=h).status_code == 409
    # review negatives
    qe = auth(tokens, "qe01")
    assert client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                       json={"action": "BOGUS", "comment": "x"}).status_code == 422
    assert client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                       json={"action": "APPROVE", "comment": "  "}
                       ).status_code == 422
    assert client.post(f"/api/v1/inspections/{uuid.uuid4()}/reviews",
                       headers=qe, json={"action": "APPROVE",
                                         "comment": "x"}).status_code == 404
    # reject-confirm, double-confirm 409, direct approve after confirm 409,
    # escalate re-arms, then approve
    r = client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                    json={"action": "REJECT_CONFIRM", "comment": "confirmed NG"})
    assert r.status_code == 200 and r.json()["to_status"] == "REJECTED"
    assert client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                       json={"action": "REJECT_CONFIRM",
                             "comment": "again"}).status_code == 409
    assert client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                       json={"action": "APPROVE",
                             "comment": "undo"}).status_code == 409
    r = client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                    json={"action": "ESCALATE", "comment": "QM please"})
    assert r.status_code == 200 and r.json()["to_status"] == "UNDER_REVIEW"
    # request revision -> new draft; disposition of original blocked
    r = client.post(f"/api/v1/inspections/{iid}/reviews",
                    headers=auth(tokens, "qm01"),
                    json={"action": "REQUEST_REVISION", "comment": "rework"})
    assert r.status_code == 200, r.text
    rev_id = r.json()["revision_inspection_id"]
    assert rev_id
    assert client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                       json={"action": "APPROVE",
                             "comment": "x"}).status_code == 409
    assert client.post(f"/api/v1/inspections/{iid}/reviews",
                       headers=auth(tokens, "qm01"),
                       json={"action": "REQUEST_REVISION",
                             "comment": "again"}).status_code == 409
    rev = client.get(f"/api/v1/inspections/{rev_id}", headers=h).json()
    assert rev["status"] == "DRAFT" and len(rev["barcodes"]) == 3
    assert len(rev["photos"]) >= 3
    # deleting revision draft unblocks original disposition
    assert client.delete(f"/api/v1/inspections/{rev_id}",
                         headers=h).status_code == 200
    r = client.post(f"/api/v1/inspections/{iid}/close", headers=qe,
                    json={"comment": "closed after review"})
    assert r.status_code == 200 and r.json()["to_status"] == "CLOSED"
    assert client.post(f"/api/v1/inspections/{iid}/reviews", headers=qe,
                       json={"action": "APPROVE",
                             "comment": "late"}).status_code == 409


def test_list_filters_cursor_and_status_validation(client, tokens):
    insp, sub = _submitted(client, tokens)
    h = auth(tokens, "inspector01")
    r = client.get("/api/v1/inspections?status=DRAFT,UNDER_REVIEW&limit=100",
                   headers=h)
    assert r.status_code == 200
    assert client.get("/api/v1/inspections?status=bogus",
                      headers=h).status_code == 422
    # lowercase status from a client must not 422 / silently empty
    r = client.get("/api/v1/inspections?status=under_review&limit=100",
                   headers=h)
    assert r.status_code == 200, r.text
    assert any(i["id"] == insp["id"] for i in r.json()["data"])
    assert client.get("/api/v1/inspections?cursor=!!!bad",
                      headers=h).status_code == 422
    assert client.get("/api/v1/inspections?limit=0", headers=h).status_code == 422
    assert client.get("/api/v1/inspections?limit=101",
                      headers=h).status_code == 422
    # cursor walk: no duplicates
    seen, cursor = [], None
    for _ in range(10):
        url = "/api/v1/inspections?limit=2" + (
            f"&cursor={cursor}" if cursor else "")
        page = client.get(url, headers=auth(tokens, "admin")).json()
        seen += [i["id"] for i in page["data"]]
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert len(seen) == len(set(seen))
    # search wildcard is literal, not match-all
    r = client.get("/api/v1/inspections?search=%25&limit=100", headers=h)
    assert r.status_code == 200 and r.json()["data"] == []
    # overlong barcode filters are 422 (stored values are String(128))
    assert client.get(f"/api/v1/inspections?barcode={'X' * 129}",
                      headers=h).status_code == 422
    assert client.post(f"/api/v1/inspections/barcode-lookup?value={'X' * 129}",
                       headers=auth(tokens, "qe01")).status_code == 422
    # review queue status validation + lowercase
    assert client.get("/api/v1/reviews/queue?status=bogus",
                      headers=auth(tokens, "qe01")).status_code == 422
    assert client.get("/api/v1/reviews/queue?status=under_review",
                      headers=auth(tokens, "qe01")).status_code == 200


# ---------------- Photos ----------------

def test_photo_lifecycle_and_negatives(client, tokens):
    insp, grade = _draft(client, tokens)
    h = auth(tokens, "inspector01")
    iid = insp["id"]
    cp = insp["checkpoints"][0]["checkpoint_id"]
    assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h,
                       json={"photo_type": "BOGUS"}).status_code == 422
    assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h,
                       json={"photo_type": "CHECKPOINT"}).status_code == 422
    assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h, json={
        "photo_type": "CHECKPOINT", "checkpoint_id": str(uuid.uuid4())}
    ).status_code == 422
    assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h, json={
        "photo_type": "GENERAL", "content_type": "image/gif"}
    ).status_code == 422
    pid = str(uuid.uuid4())
    r = client.post(f"/api/v1/inspections/{iid}/photos", headers=h, json={
        "id": pid, "photo_type": "CHECKPOINT", "checkpoint_id": cp,
        "content_type": "image/png"})
    assert r.status_code == 201 and r.json()["upload_url"], r.text
    # idempotent replay same payload; different type with same id -> 409
    r = client.post(f"/api/v1/inspections/{iid}/photos", headers=h, json={
        "id": pid, "photo_type": "CHECKPOINT", "checkpoint_id": cp,
        "content_type": "image/png"})
    assert r.status_code == 201 and r.json()["upload_url"]
    assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h, json={
        "id": pid, "photo_type": "GENERAL", "content_type": "image/png"}
    ).status_code == 409
    # finalize with no bytes: pinned contract is 200 still-PENDING,
    # never fake-READY (test_e2e_barcode_qr_photo)
    r = client.post(f"/api/v1/photos/{pid}/finalize", headers=h)
    assert r.status_code == 200 and r.json()["upload_status"] == "PENDING_UPLOAD"
    # download-url / content before READY
    assert client.get(f"/api/v1/photos/{pid}/download-url",
                      headers=h).status_code == 404
    assert client.get(f"/api/v1/photos/{pid}/content",
                      headers=h).status_code == 404
    # invalid bytes -> 422 + quarantined; type mismatch -> 422
    r = client.post(f"/api/v1/photos/{pid}/upload", headers=h,
                    files={"file": ("x.png", io.BytesIO(b"not an image"),
                                    "image/png")})
    assert r.status_code == 422
    # quarantined photo cannot be finalized into READY
    r = client.post(f"/api/v1/photos/{pid}/finalize", headers=h)
    assert r.json()["upload_status"] == "QUARANTINED"
    # fresh photo, valid upload, READY immutability, signed download
    pid2 = str(uuid.uuid4())
    assert client.post(f"/api/v1/inspections/{iid}/photos", headers=h, json={
        "id": pid2, "photo_type": "GENERAL", "content_type": "image/png"}
    ).status_code == 201
    assert client.post(f"/api/v1/photos/{pid2}/upload", headers=h,
                       files={"file": ("x.jpg", io.BytesIO(PNG_1PX),
                                       "image/jpeg")}).status_code == 422
    # after quarantine from mismatch, a correct upload still recovers? (probe:
    # either 200 READY or explicit 409 — never silent READY with wrong bytes)
    r = client.post(f"/api/v1/photos/{pid2}/upload", headers=h,
                    files={"file": ("x.png", io.BytesIO(PNG_1PX),
                                    "image/png")})
    assert r.status_code in (200, 409), r.text
    if r.status_code == 200:
        assert r.json()["upload_status"] == "READY"
        # same bytes retry ok; different valid bytes -> 409
        assert client.post(f"/api/v1/photos/{pid2}/upload", headers=h,
                           files={"file": ("x.png", io.BytesIO(PNG_1PX),
                                           "image/png")}).status_code == 200
        url = client.get(f"/api/v1/photos/{pid2}/download-url",
                         headers=h).json()["url"]
        assert client.get(url).status_code == 200  # signed, no auth
        assert client.get(f"/api/v1/photos/{pid2}/content").status_code == 401
        assert client.get(
            f"/api/v1/photos/{pid2}/content?exp=9999999999&sig=bad"
        ).status_code == 401
        # other inspector cannot download-url
        uname = f"insp{uuid.uuid4().hex[:8]}"
        client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
            "username": uname, "full_name": "Other",
            "password": "TempPass@12345", "roles": ["INSPECTOR"]})
        other = login(client, uname, "TempPass@12345")
        ho = {"Authorization": f"Bearer {other['access_token']}"}
        assert client.get(f"/api/v1/photos/{pid2}/download-url",
                          headers=ho).status_code == 404
        assert client.delete(f"/api/v1/photos/{pid2}",
                             headers=ho).status_code in (403, 404)
        # owner delete on draft ok
        assert client.delete(f"/api/v1/photos/{pid2}",
                             headers=h).status_code == 200
        assert client.get(f"/api/v1/photos/{pid2}/content",
                          headers=h).status_code == 404


def test_submitted_photo_immutable(client, tokens):
    insp, sub = _submitted(client, tokens)
    h = auth(tokens, "inspector01")
    detail = client.get(f"/api/v1/inspections/{insp['id']}", headers=h).json()
    pid = detail["photos"][0]["id"]
    assert client.post(f"/api/v1/inspections/{insp['id']}/photos", headers=h,
                       json={"photo_type": "GENERAL"}).status_code == 409
    assert client.delete(f"/api/v1/photos/{pid}", headers=h).status_code == 409
    assert client.post(f"/api/v1/photos/{pid}/finalize",
                       headers=h).status_code == 409
    assert client.post(f"/api/v1/photos/{pid}/upload", headers=h,
                       files={"file": ("x.png", io.BytesIO(PNG_1PX),
                                       "image/png")}).status_code == 409


# ---------------- Offline sync ----------------

def test_sync_reference_data_and_sessions(client, tokens):
    h = auth(tokens, "inspector01")
    r = client.get("/api/v1/sync/reference-data", headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["machines"]) == 41 and data["templates"]
    assert all(m["qr_payload"] is None for m in data["machines"])
    assert client.get("/api/v1/sync/reference-data").status_code == 401
    # store receiver has no FPA operational reads: reference-data is the
    # FPA offline bundle (machines/parts/templates) -> forbidden
    store = login(client, "store01")
    hs = {"Authorization": f"Bearer {store['access_token']}"}
    assert client.get("/api/v1/sync/reference-data", headers=hs).status_code == 403
    # sync session idempotency
    key = {"Idempotency-Key": str(uuid.uuid4())}
    body = {"device_id": "dev-1", "operations_applied": 3,
            "operations_failed": 0, "conflicts": 0}
    assert client.post("/api/v1/sync/sessions", headers={**h, **key},
                       json=body).status_code == 200
    assert client.post("/api/v1/sync/sessions", headers={**h, **key},
                       json=body).status_code == 200
    assert client.post("/api/v1/sync/sessions", headers={**h, **key},
                       json={**body, "operations_applied": 9}
                       ).status_code == 422
    # legacy alias still works
    assert client.post("/api/v1/sync/sessions", headers=h,
                       json={"device": "dev-old", "pending": 2}
                       ).status_code == 200
    # bounded fields: overlong / negative / int-overflow are 422, never
    # a PostgreSQL truncation/overflow 500 (SQLite silently accepts)
    for bad in ({"device_id": "d" * 129},
                {"device_id": "d1", "app_version": "v" * 33},
                {"device_id": "d1", "platform": "p" * 17},
                {"device_id": "d1", "pending": -1},
                {"device_id": "d1", "operations_applied": 2**31},
                {"device_id": "   "},
                {"operations_applied": -1}):
        r = client.post("/api/v1/sync/sessions", headers=h, json=bad)
        assert r.status_code == 422, (bad, r.text)


def test_status_engine_empty_text_and_numeric_ng_not_pass():
    from app.services import evaluate_checkpoint
    # empty/whitespace TEXT answer is not a PASS verdict
    for val in ("", "   "):
        assert evaluate_checkpoint(
            {"result_type": "TEXT", "ng_values": ["NG"]}, val, None) == "UNSET"
        assert evaluate_checkpoint(
            {"result_type": "GRADE", "ng_values": ["C"]}, val, None) == "UNSET"
    # NUMERIC: explicit NG result must not PASS on an in-range number
    assert evaluate_checkpoint(
        {"result_type": "NUMERIC", "numeric_min": 0, "numeric_max": 10,
         "ng_values": ["NG"]}, "NG", 5) == "NG"
    assert evaluate_checkpoint(
        {"result_type": "NUMERIC", "numeric_min": 0, "numeric_max": 10},
        None, 5) == "PASS"
    assert evaluate_checkpoint(
        {"result_type": "TEXT", "ng_values": ["NG"]}, "looks fine", None) == "PASS"
