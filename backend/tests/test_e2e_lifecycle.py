"""E2E inspection lifecycle (Agent 2/10): machine QR / manual selection ->
part -> 3 barcodes (+ manual-entry reason) -> 3 barcode photos ->
20 checkpoints OK/NG (NG remark mandatory) -> grade -> submit ->
approve / reject-confirm / request-revision, plus the submit+approve
completeness gates, duplicate-submit idempotency, submitted-record
immutability and the four-eyes rule. DEMO data only, via the public API
(DB access only to simulate legacy/corrupt rows behind the approve gate).
"""
import io
import uuid

from app import models
from app.database import SessionLocal
from tests.conftest import (PNG_1PX, attach_barcode_photos,
                            attach_checkpoint_photo, auth)


# ---------------------------------------------------------------- helpers

def _machine(client, tokens, code, user="inspector01"):
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, user)).json()["data"]
    return next(m for m in machines if m["code"] == code)


def _part(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"LC-{uuid.uuid4().hex[:8]}", "name": "Lifecycle Part",
        "revision_code": "A"})
    assert r.status_code == 201, r.text
    return r.json()


def _draft(client, tokens, machine_code="MLD-22", user="inspector01",
           machine_id=None):
    part = _part(client, tokens)
    # Part select: the created part is findable in the part master list.
    listed = client.get(f"/api/v1/parts?q={part['part_number']}",
                        headers=auth(tokens, user))
    assert listed.status_code == 200, listed.text
    assert [p["id"] for p in listed.json()["data"]] == [part["id"]]
    r = client.post("/api/v1/inspections", headers=auth(tokens, user), json={
        "machine_id": machine_id or _machine(client, tokens, machine_code, user)["id"],
        "part_revision_id": part["revisions"][0]["id"],
        "batch_lot": "LOT-LC"})
    assert r.status_code == 201, r.text
    insp = r.json()
    assert insp["status"] == "DRAFT"
    assert len(insp["checkpoints"]) == 20
    assert all(c["is_required"] and c["is_enabled"]
               for c in insp["checkpoints"])
    return insp


def _fill(client, tokens, insp, user="inspector01", ng_code=None,
          ng_remark="lifecycle NG defect", skip_code=None, overrides=None):
    results = []
    for c in insp["checkpoints"]:
        if c["code"] == skip_code:
            continue
        if overrides and c["code"] in overrides:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            **overrides[c["code"]]})
        elif c["code"] == ng_code:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "NG", "remark": ng_remark})
        else:
            results.append({"checkpoint_id": c["checkpoint_id"],
                            "result_value": "OK"})
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=auth(tokens, user),
                   json={"results": results,
                         "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    return r.json()["version"]


def _grade_barcodes(client, tokens, insp, version, user="inspector01",
                    grade="A", manual_type=None):
    headers = auth(tokens, user)
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == grade)
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    suffix = uuid.uuid4().hex[:8]
    barcodes = []
    for btype, prefix in (("INTERNAL", "INT"), ("EXTERNAL", "EXT"),
                          ("BIN_CARD", "BIN")):
        item = {"barcode_type": btype, "value": f"LC-{prefix}-{suffix}"}
        if btype == manual_type:
            item.update({"scan_source": "MANUAL",
                         "manual_reason": "label damaged, typed from traveller"})
        barcodes.append(item)
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers,
                   json={"barcodes": barcodes, "expected_version": version})
    assert r.status_code == 200, r.text
    assert all(b["validation_status"] == "VALID" for b in r.json()["barcodes"])
    return r.json()["version"]


def _complete(client, tokens, insp, user="inspector01", photos=True,
              ng_photo=True, **kw):
    ng_code = kw.pop("ng_code", None)
    overrides = kw.pop("overrides", None)
    version = _fill(client, tokens, insp, user=user,
                    ng_code=ng_code,
                    ng_remark=kw.pop("ng_remark", "lifecycle NG defect"),
                    skip_code=kw.pop("skip_code", None),
                    overrides=overrides)
    version = _grade_barcodes(client, tokens, insp, version, user=user, **kw)
    if photos:
        attach_barcode_photos(client, auth(tokens, user), insp["id"])
        if ng_photo:
            # DEF-002: every NG checkpoint needs a READY CHECKPOINT
            # photo at submit, regardless of photo_required.
            ng_codes = {ng_code} if ng_code else set()
            ng_codes |= {code for code, item in (overrides or {}).items()
                         if item.get("result_value") == "NG"}
            for c in insp["checkpoints"]:
                if c["code"] in ng_codes:
                    attach_checkpoint_photo(
                        client, auth(tokens, user), insp["id"],
                        c["checkpoint_id"])
    return version


def _submit(client, tokens, insp, version, user="inspector01", key=None):
    headers = auth(tokens, user)
    if key:
        headers = {**headers, "Idempotency-Key": key}
    return client.post(f"/api/v1/inspections/{insp['id']}/submit",
                       headers=headers, json={"expected_version": version})


def _submitted(client, tokens, machine_code, user="inspector01", **kw):
    insp = _draft(client, tokens, machine_code, user=user)
    version = _complete(client, tokens, insp, user=user, **kw)
    resp = _submit(client, tokens, insp, version, user=user)
    assert resp.status_code == 200, resp.text
    return insp, resp.json()


def _detail(client, tokens, insp_id, user="qe01"):
    r = client.get(f"/api/v1/inspections/{insp_id}", headers=auth(tokens, user))
    assert r.status_code == 200, r.text
    return r.json()


def _review(client, tokens, insp_id, action, user="qe01", comment="reviewed"):
    body = {"action": action}
    if comment is not None:
        body["comment"] = comment
    return client.post(f"/api/v1/inspections/{insp_id}/reviews",
                       headers=auth(tokens, user), json=body)


def _queue_ids(client, tokens):
    r = client.get("/api/v1/reviews/queue?limit=100",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    return {i["id"] for i in r.json()["data"]}


def _notifs(client, tokens, user, entity_id):
    r = client.get("/api/v1/notifications?limit=100",
                   headers=auth(tokens, user))
    assert r.status_code == 200, r.text
    return [n for n in r.json()["data"] if n["entity_id"] == entity_id]


# ------------------------------------------------------- entry: QR / manual

def test_qr_and_manual_machine_entry_full_journey_to_approve(client, tokens):
    # SEC-FPA-021: qr_payload is only exposed to machines:manage users,
    # so fetch it as admin; the inspector list must hide it.
    assert _machine(client, tokens, "MLD-22")["qr_payload"] is None
    machine = _machine(client, tokens, "MLD-22", user="admin")
    assert machine["qr_payload"]
    qr = client.post("/api/v1/machines/qr/validate",
                     headers=auth(tokens, "inspector01"),
                     json={"qr_payload": machine["qr_payload"]})
    assert qr.status_code == 200, qr.text
    assert qr.json()["machine"]["code"] == "MLD-22"
    assert qr.json()["applicable_template"]["version_number"] >= 1
    # Tampered checksum is refused, never silently accepted.
    payload = machine["qr_payload"]
    tampered = payload[:-1] + ("0" if payload[-1] != "0" else "1")
    bad = client.post("/api/v1/machines/qr/validate",
                      headers=auth(tokens, "inspector01"),
                      json={"qr_payload": tampered})
    assert bad.status_code == 422, bad.text

    # Manual machine selection: area -> search by code -> select.
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "inspector01")).json()
    moulding = next(a for a in areas if a["code"] == "MOULDING")
    found = client.get(
        f"/api/v1/machines?area_id={moulding['id']}&q=MLD-22",
        headers=auth(tokens, "inspector01")).json()["data"]
    assert [m["code"] for m in found] == ["MLD-22"]

    insp = _draft(client, tokens, machine_id=found[0]["id"])
    version = _complete(client, tokens, insp, manual_type="EXTERNAL")
    detail = _detail(client, tokens, insp["id"], user="inspector01")
    assert {b["barcode_type"] for b in detail["barcodes"]} == {
        "INTERNAL", "EXTERNAL", "BIN_CARD"}
    manual = next(b for b in detail["barcodes"]
                  if b["barcode_type"] == "EXTERNAL")
    assert manual["scan_source"] == "MANUAL"
    assert manual["manual_reason"] == "label damaged, typed from traveller"
    assert {p["photo_type"] for p in detail["photos"]
            if p["upload_status"] == "READY"} == {
        "BARCODE_INTERNAL", "BARCODE_EXTERNAL", "BARCODE_BIN_CARD"}

    submitted = _submit(client, tokens, insp, version)
    assert submitted.status_code == 200, submitted.text
    # Rules unconfigured -> never auto-approved; QE decides.
    assert submitted.json()["status"] == "UNDER_REVIEW"
    assert insp["id"] in _queue_ids(client, tokens)
    assert any(n["type"] == "REVIEW_REQUESTED"
               for n in _notifs(client, tokens, "qe01", insp["id"]))

    approved = _review(client, tokens, insp["id"], "APPROVE",
                       comment="lifecycle verified")
    assert approved.status_code == 200, approved.text
    assert approved.json()["from_status"] == "UNDER_REVIEW"
    assert approved.json()["to_status"] == "APPROVED"
    assert _detail(client, tokens, insp["id"])["status"] == "APPROVED"
    assert insp["id"] not in _queue_ids(client, tokens)
    assert any(n["type"] == "INSPECTION_APPROVED"
               for n in _notifs(client, tokens, "inspector01", insp["id"]))


def test_manual_barcode_reason_required_and_correction_audited(client, tokens):
    insp = _draft(client, tokens, "MLD-23")
    headers = auth(tokens, "inspector01")
    for reason in (None, "   "):
        item = {"barcode_type": "INTERNAL", "value": "LC-MAN-1",
                "scan_source": "MANUAL"}
        if reason is not None:
            item["manual_reason"] = reason
        r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                       headers=headers, json={"barcodes": [item]})
        assert r.status_code == 422, r.text
        assert "manual_reason" in r.json()["error"]["details"]["fields"]
    # Nothing was persisted by the rejected payloads.
    assert _detail(client, tokens, insp["id"],
                   user="inspector01")["barcodes"] == []

    suffix = uuid.uuid4().hex[:6]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers, json={"barcodes": [
                       {"barcode_type": "INTERNAL",
                        "value": f"LC-OLD-{suffix}"}],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    # Correcting the value is allowed in DRAFT but always audited.
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers, json={"barcodes": [
                       {"barcode_type": "INTERNAL",
                        "value": f"LC-NEW-{suffix}", "scan_source": "MANUAL",
                        "manual_reason": "first label misread"}],
                       "expected_version": r.json()["version"]})
    assert r.status_code == 200, r.text
    audit = client.get(
        f"/api/v1/audit-logs?entity_type=inspection&entity_id={insp['id']}"
        "&action=BARCODE_CORRECTED&limit=10",
        headers=auth(tokens, "qm01")).json()["data"]
    assert len(audit) == 1
    assert audit[0]["before"]["value"] == f"LC-OLD-{suffix}"
    assert audit[0]["after"]["value"] == f"LC-NEW-{suffix}"


# ------------------------------------------------------------- submit gates

def test_submit_gate_unset_garbage_ng_remark_and_pending_photo(client, tokens):
    # 19/20 answered -> 422 naming the UNSET checkpoint.
    insp = _draft(client, tokens, "MLD-24")
    version = _complete(client, tokens, insp, skip_code="CP-20")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "INCOMPLETE_INSPECTION"
    assert resp.json()["error"]["details"]["missing"] == ["checkpoint:CP-20"]
    assert _detail(client, tokens, insp["id"],
                   user="inspector01")["status"] == "DRAFT"

    # Garbage verdict value is UNSET, never a silent PASS.
    insp = _draft(client, tokens, "MLD-25")
    version = _complete(client, tokens, insp, overrides={
        "CP-01": {"result_value": "MAYBE"}})
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert "checkpoint:CP-01" in resp.json()["error"]["details"]["missing"]

    # NG with whitespace-only remark -> 422 remark gate.
    insp = _draft(client, tokens, "MLD-26")
    version = _complete(client, tokens, insp, ng_code="CP-02",
                        ng_remark="   ")
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["details"]["missing"] == ["remark:CP-02"]

    # Barcode photo created but not uploaded (PENDING) does not count;
    # uploading it unblocks the very same draft.
    insp = _draft(client, tokens, "MLD-27")
    version = _complete(client, tokens, insp, photos=False)
    headers = auth(tokens, "inspector01")
    for btype in ("INTERNAL", "EXTERNAL"):
        p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=headers,
                        json={"photo_type": f"BARCODE_{btype}",
                              "content_type": "image/png"})
        up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                         headers=headers,
                         files={"file": ("b.png", io.BytesIO(PNG_1PX),
                                         "image/png")})
        assert up.json()["upload_status"] == "READY"
    pending = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                          headers=headers,
                          json={"photo_type": "BARCODE_BIN_CARD",
                                "content_type": "image/png"})
    assert pending.status_code == 201, pending.text
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["details"]["missing"] == [
        "barcode_photo:BIN_CARD"]
    up = client.post(f"/api/v1/photos/{pending.json()['id']}/upload",
                     headers=headers,
                     files={"file": ("bin.png", io.BytesIO(PNG_1PX),
                                     "image/png")})
    assert up.json()["upload_status"] == "READY"
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "UNDER_REVIEW"


def test_grade_b_and_c_route_to_review_never_auto_decide(client, tokens):
    for grade, machine in (("B", "MLD-28"), ("C", "MLD-29")):
        insp, body = _submitted(client, tokens, machine, grade=grade)
        assert body["status"] == "UNDER_REVIEW", body
        assert any(r["code"] == "GRADE_OUTCOME"
                   for r in body["status_reasons"])
        assert insp["id"] in _queue_ids(client, tokens)


# ------------------------------------------------------------ approve gates

def _corrupt(insp_id, fn):
    db = SessionLocal()
    try:
        insp = db.query(models.Inspection).filter_by(
            id=uuid.UUID(insp_id)).first()
        fn(db, insp)
        db.commit()
    finally:
        db.close()


def test_approve_gate_mirrors_submit_completeness(client, tokens):
    """Legacy/corrupt UNDER_REVIEW rows must not be approvable: stale
    verdict with cleared result, NG without remark, manual barcode
    without reason, missing grade, non-READY barcode photo, missing
    required CHECKPOINT photo, missing VALID gauge usage."""
    cases = []

    insp, _ = _submitted(client, tokens, "ASM-03")
    def clear_result(db, row):
        cp = next(r for r in row.checkpoint_results
                  if r.checkpoint.code == "CP-03")
        cp.result_value = None  # verdict stays PASS (stale)
    _corrupt(insp["id"], clear_result)
    cases.append((insp, "checkpoint:CP-03"))

    insp, _ = _submitted(client, tokens, "ASM-04", ng_code="CP-04")
    # Mandatory NG submits REJECTED; QE override-approve is the path
    # under test, so strip the remark behind the gate first.
    def clear_remark(db, row):
        cp = next(r for r in row.checkpoint_results
                  if r.checkpoint.code == "CP-04")
        cp.remark = "  "
    _corrupt(insp["id"], clear_remark)
    cases.append((insp, "remark:CP-04"))

    insp, _ = _submitted(client, tokens, "ASM-05", manual_type="INTERNAL")
    def clear_reason(db, row):
        bc = next(b for b in row.barcodes if b.barcode_type == "INTERNAL")
        bc.manual_reason = None
    _corrupt(insp["id"], clear_reason)
    cases.append((insp, "manual_reason:INTERNAL"))

    insp, _ = _submitted(client, tokens, "ASM-06")
    _corrupt(insp["id"], lambda db, row: setattr(row, "surface_grade_id", None))
    cases.append((insp, "surface_grade"))

    insp, _ = _submitted(client, tokens, "ASM-07")
    def pending_photo(db, row):
        photo = next(p for p in row.photos
                     if p.photo_type == "BARCODE_EXTERNAL")
        photo.upload_status = "PENDING_UPLOAD"
    _corrupt(insp["id"], pending_photo)
    cases.append((insp, "barcode_photo:EXTERNAL"))

    # photo_required checkpoint with no CHECKPOINT photo: the submit
    # gate blocks this, so the approve gate must too (legacy rows).
    insp, _ = _submitted(client, tokens, "FWL-01")
    def require_photo(db, row):
        cp = next(r for r in row.checkpoint_results
                  if r.checkpoint.code == "CP-08")
        snap = dict(cp.snapshot or {})
        snap["photo_required"] = True
        cp.snapshot = snap
    _corrupt(insp["id"], require_photo)
    cases.append((insp, "checkpoint_photo:CP-08"))

    # Gauge-required checkpoint with a result but no VALID usage
    # snapshot: same submit/approve mirror.
    insp, _ = _submitted(client, tokens, "FWL-02")
    def require_gauge(db, row):
        cp = next(r for r in row.checkpoint_results
                  if r.checkpoint.code == "CP-09")
        snap = dict(cp.snapshot or {})
        snap["config"] = {**(snap.get("config") or {}),
                          "gauge_required": True}
        cp.snapshot = snap
    _corrupt(insp["id"], require_gauge)
    cases.append((insp, "gauge:CP-09"))

    for insp, missing_code in cases:
        before = _detail(client, tokens, insp["id"])["status"]
        resp = _review(client, tokens, insp["id"], "APPROVE",
                       comment="gate probe")
        assert resp.status_code == 422, (missing_code, resp.text)
        assert resp.json()["error"]["code"] == "INCOMPLETE_INSPECTION"
        assert missing_code in resp.json()["error"]["details"]["missing"]
        assert _detail(client, tokens, insp["id"])["status"] == before


def test_submit_checkpoint_photo_must_be_checkpoint_type(client, tokens):
    """A BARCODE_* photo linked to a checkpoint is barcode evidence
    only; it must not double-count as the checkpoint's required photo.
    A required-but-disabled legacy checkpoint keeps its photo gate."""
    insp = _draft(client, tokens, "MLD-06")
    def require_photo(db, row):
        cp = next(r for r in row.checkpoint_results
                  if r.checkpoint.code == "CP-01")
        snap = dict(cp.snapshot or {})
        snap["photo_required"] = True
        cp.snapshot = snap
    _corrupt(insp["id"], require_photo)
    version = _complete(client, tokens, insp, photos=False)
    headers = auth(tokens, "inspector01")
    cp01 = next(c for c in insp["checkpoints"] if c["code"] == "CP-01")
    for btype in ("INTERNAL", "EXTERNAL", "BIN_CARD"):
        body = {"photo_type": f"BARCODE_{btype}",
                "content_type": "image/png"}
        if btype == "INTERNAL":
            body["checkpoint_id"] = cp01["checkpoint_id"]
        p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=headers, json=body)
        assert p.status_code == 201, p.text
        up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                         headers=headers,
                         files={"file": ("b.png", io.BytesIO(PNG_1PX),
                                         "image/png")})
        assert up.json()["upload_status"] == "READY"
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["details"]["missing"] == ["photo:required"]
    # A real READY CHECKPOINT photo unblocks submit and approve.
    p = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=headers,
                    json={"photo_type": "CHECKPOINT",
                          "checkpoint_id": cp01["checkpoint_id"],
                          "content_type": "image/png"})
    assert p.status_code == 201, p.text
    up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                     headers=headers,
                     files={"file": ("cp.png", io.BytesIO(PNG_1PX),
                                     "image/png")})
    assert up.json()["upload_status"] == "READY"
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 200, resp.text
    assert _review(client, tokens, insp["id"], "APPROVE",
                   comment="checkpoint evidence present").status_code == 200

    insp = _draft(client, tokens, "MLD-07")
    def require_photo_disabled(db, row):
        cp = next(r for r in row.checkpoint_results
                  if r.checkpoint.code == "CP-02")
        snap = dict(cp.snapshot or {})
        snap.update({"is_enabled": False, "is_required": True,
                     "photo_required": True})
        cp.snapshot = snap
    _corrupt(insp["id"], require_photo_disabled)
    version = _complete(client, tokens, insp)
    resp = _submit(client, tokens, insp, version)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["details"]["missing"] == ["photo:required"]


# ---------------------------------------------- mandatory NG + review paths

def test_mandatory_ng_rejected_queue_notified_then_qe_override(client, tokens):
    insp, body = _submitted(client, tokens, "FWL-03", ng_code="CP-05",
                            ng_remark="visible crack on rib")
    assert body["status"] == "REJECTED"
    assert any(r["code"] == "NG_CHECKPOINT" and r["mandatory"]
               and r["checkpoint"] == "CP-05"
               for r in body["status_reasons"])
    assert insp["id"] in _queue_ids(client, tokens)
    assert any(n["type"] == "INSPECTION_REJECTED"
               for n in _notifs(client, tokens, "qe01", insp["id"]))
    detail = _detail(client, tokens, insp["id"])
    cp05 = next(c for c in detail["checkpoints"] if c["code"] == "CP-05")
    assert cp05["verdict"] == "NG" and cp05["remark"] == "visible crack on rib"

    # QE may override a mandatory-NG rejection only via a recorded review.
    resp = _review(client, tokens, insp["id"], "APPROVE",
                   comment="QE disposition: use-as-is, deviation approved")
    assert resp.status_code == 200, resp.text
    assert resp.json()["from_status"] == "REJECTED"
    assert resp.json()["to_status"] == "APPROVED"
    assert any(n["type"] == "INSPECTION_APPROVED"
               for n in _notifs(client, tokens, "inspector01", insp["id"]))


def test_reject_confirm_path_and_terminal_state_guard(client, tokens):
    insp, body = _submitted(client, tokens, "FWL-04", grade="B")
    assert body["status"] == "UNDER_REVIEW"
    # Comment is mandatory for a rejection decision.
    resp = _review(client, tokens, insp["id"], "REJECT_CONFIRM", comment=None)
    assert resp.status_code == 422, resp.text
    resp = _review(client, tokens, insp["id"], "REJECT_CONFIRM",
                   user="qm01", comment="rejection confirmed after review")
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "REJECTED"
    assert _detail(client, tokens, insp["id"])["status"] == "REJECTED"
    assert any(n["type"] == "INSPECTION_REJECTED"
               for n in _notifs(client, tokens, "inspector01", insp["id"]))

    # APPROVED is terminal for review decisions other than CLOSE/COMMENT.
    insp2, _ = _submitted(client, tokens, "FWL-05")
    assert _review(client, tokens, insp2["id"], "APPROVE").status_code == 200
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION"):
        resp = _review(client, tokens, insp2["id"], action)
        assert resp.status_code == 409, (action, resp.text)


# ------------------------------------------------- idempotency / immutability

def test_duplicate_submit_idempotent_no_duplicate_effects(client, tokens):
    insp = _draft(client, tokens, "MLD-01")
    version = _complete(client, tokens, insp)
    key = f"lc-submit-{uuid.uuid4().hex}"
    first = _submit(client, tokens, insp, version, key=key)
    assert first.status_code == 200, first.text
    replay = _submit(client, tokens, insp, version, key=key)
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    # Same key, different payload: refused, not replayed.
    reuse = _submit(client, tokens, insp, version + 1, key=key)
    assert reuse.status_code == 422, reuse.text
    assert reuse.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
    # No key: second submit is a state conflict.
    second = _submit(client, tokens, insp, first.json()["version"])
    assert second.status_code == 409, second.text
    # Exactly one submission notification / audit entry despite retries.
    submitted_notifs = [n for n in _notifs(client, tokens, "inspector01",
                                           insp["id"])
                        if n["type"] == "INSPECTION_SUBMITTED"]
    assert len(submitted_notifs) == 1
    audit = client.get(
        f"/api/v1/audit-logs?entity_type=inspection&entity_id={insp['id']}"
        "&action=INSPECTION_SUBMITTED&limit=10",
        headers=auth(tokens, "qm01")).json()["data"]
    assert len(audit) == 1


def test_submitted_record_not_overwritable_by_any_route(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-02", ng_code="CP-06",
                            ng_remark="original NG remark")
    assert body["status"] == "REJECTED"
    before = _detail(client, tokens, insp["id"])
    headers = auth(tokens, "inspector01")
    cp = before["checkpoints"][0]
    photo = before["photos"][0]
    attempts = [
        client.patch(f"/api/v1/inspections/{insp['id']}", headers=headers,
                     json={"batch_lot": "HACKED"}),
        client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=headers, json={"results": [
                       {"checkpoint_id": cp["checkpoint_id"],
                        "result_value": "OK"}]}),
        client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers, json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": "HACKED-1"}]}),
        client.post(f"/api/v1/inspections/{insp['id']}/photos",
                    headers=headers, json={"photo_type": "SURFACE",
                                           "content_type": "image/png"}),
        client.post(f"/api/v1/photos/{photo['id']}/upload", headers=headers,
                    files={"file": ("x.png", io.BytesIO(PNG_1PX),
                                    "image/png")}),
        client.delete(f"/api/v1/photos/{photo['id']}", headers=headers),
        client.delete(f"/api/v1/inspections/{insp['id']}", headers=headers),
    ]
    assert [r.status_code for r in attempts] == [409] * len(attempts), \
        [r.text for r in attempts]
    after = _detail(client, tokens, insp["id"])
    assert after["status"] == before["status"] == "REJECTED"
    assert after["batch_lot"] == before["batch_lot"]
    assert after["version"] == before["version"]
    assert [(c["code"], c["result_value"], c["verdict"], c["remark"])
            for c in after["checkpoints"]] == \
           [(c["code"], c["result_value"], c["verdict"], c["remark"])
            for c in before["checkpoints"]]
    assert sorted(b["value"] for b in after["barcodes"]) == \
        sorted(b["value"] for b in before["barcodes"])
    # 3 barcode photos + 1 mandatory NG checkpoint photo (DEF-002).
    assert len(after["photos"]) == len(before["photos"]) == 4


# ---------------------------------------------------------------- four-eyes

def test_four_eyes_own_inspection_cannot_be_reviewed(client, tokens):
    # QE holds create+submit+review, so four-eyes is the only barrier.
    insp, body = _submitted(client, tokens, "MLD-03", user="qe01")
    assert body["status"] == "UNDER_REVIEW"
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION", "CLOSE"):
        resp = _review(client, tokens, insp["id"], action, user="qe01",
                       comment="own work")
        assert resp.status_code == 403, (action, resp.text)
        assert "Four-eyes" in resp.json()["error"]["message"]
    assert _detail(client, tokens, insp["id"])["status"] == "UNDER_REVIEW"
    # Commenting on own record is allowed; another reviewer can decide.
    assert _review(client, tokens, insp["id"], "COMMENT", user="qe01",
                   comment="note to self").status_code == 200
    resp = _review(client, tokens, insp["id"], "APPROVE", user="qm01",
                   comment="independent review")
    assert resp.status_code == 200, resp.text
    assert resp.json()["to_status"] == "APPROVED"
    # Inspector has no review permission at all.
    insp2, _ = _submitted(client, tokens, "MLD-04")
    assert _review(client, tokens, insp2["id"], "APPROVE",
                   user="inspector01").status_code == 403


# ----------------------------------------------------------------- revision

def test_request_revision_full_cycle_original_preserved(client, tokens):
    insp, body = _submitted(client, tokens, "MLD-05", ng_code="CP-07",
                            ng_remark="flash on edge")
    assert body["status"] == "REJECTED"
    original = _detail(client, tokens, insp["id"])
    original_photo_ids = {p["id"] for p in original["photos"]}
    # 3 barcode photos + 1 mandatory NG checkpoint photo (DEF-002).
    assert len(original_photo_ids) == 4

    resp = _review(client, tokens, insp["id"], "REQUEST_REVISION",
                   comment="re-inspect after trimming flash")
    assert resp.status_code == 200, resp.text
    revision_id = resp.json()["revision_inspection_id"]
    assert revision_id and revision_id != insp["id"]
    # One open correction at a time: clean 409, never a 500.
    again = _review(client, tokens, insp["id"], "REQUEST_REVISION",
                    comment="second correction")
    assert again.status_code == 409, again.text
    assert any(n["type"] == "CORRECTION_REQUESTED"
               for n in _notifs(client, tokens, "inspector01", revision_id))

    revision = _detail(client, tokens, revision_id, user="inspector01")
    assert revision["status"] == "DRAFT"
    assert revision["revision_number"] == original["revision_number"] + 1
    assert len(revision["barcodes"]) == 3
    assert len(revision["checkpoints"]) == 20
    # LLD 7.6: photos are referenced into the revision draft (new rows,
    # same evidence), so resubmission needs no re-upload of the same
    # barcode photos and the original photo set is untouched.
    assert {p["photo_type"] for p in revision["photos"]
            if p["upload_status"] == "READY"} == {
        "BARCODE_INTERNAL", "BARCODE_EXTERNAL", "BARCODE_BIN_CARD",
        "CHECKPOINT"}
    assert not ({p["id"] for p in revision["photos"]} & original_photo_ids)
    for p in revision["photos"]:
        content = client.get(f"/api/v1/photos/{p['id']}/content",
                             headers=auth(tokens, "inspector01"))
        assert content.status_code == 200 and content.content == PNG_1PX

    # Inspector corrects the NG checkpoint on the revision only.
    cp07 = next(c for c in revision["checkpoints"] if c["code"] == "CP-07")
    r = client.put(f"/api/v1/inspections/{revision_id}/checkpoints",
                   headers=auth(tokens, "inspector01"), json={
                       "results": [{"checkpoint_id": cp07["checkpoint_id"],
                                    "result_value": "OK", "remark": None}],
                       "expected_version": revision["version"]})
    assert r.status_code == 200, r.text
    submitted = _submit(client, tokens, {"id": revision_id},
                        r.json()["version"])
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "UNDER_REVIEW"
    assert submitted.json()["inspection_number"] != \
        original["inspection_number"]

    # Original is byte-for-byte the submitted record; chain is auditable.
    after = _detail(client, tokens, insp["id"])
    assert after["status"] == "REJECTED"
    assert after["version"] == original["version"]
    assert next(c for c in after["checkpoints"]
                if c["code"] == "CP-07")["result_value"] == "NG"
    assert {p["id"] for p in after["photos"]} == original_photo_ids
    chain = client.get(f"/api/v1/inspections/{insp['id']}/revisions",
                       headers=auth(tokens, "qe01")).json()
    entry = next(r for r in chain
                 if r["superseding_inspection_id"] == revision_id)
    assert entry["status"] == "COMPLETED"
    assert entry["reason"] == "re-inspect after trimming flash"
    audit = client.get(
        f"/api/v1/audit-logs?entity_type=inspection&entity_id={insp['id']}"
        "&action=REVIEW_REQUEST_REVISION&limit=10",
        headers=auth(tokens, "qm01")).json()["data"]
    assert len(audit) == 1

    # The original is superseded by the completed correction: only
    # COMMENT/CLOSE remain on it, a further correction must target
    # the current revision, never resurrect the original.
    resp = _review(client, tokens, insp["id"], "REQUEST_REVISION",
                   comment="second correction cycle on original")
    assert resp.status_code == 409, resp.text
    assert "superseded" in resp.json()["error"]["message"]
    # A further correction of the current revision is possible
    # (next revision number, no unique-constraint 500).
    resp = _review(client, tokens, revision_id, "REQUEST_REVISION",
                   comment="second correction cycle")
    assert resp.status_code == 200, resp.text
    revision2 = _detail(client, tokens,
                        resp.json()["revision_inspection_id"],
                        user="inspector01")
    assert revision2["revision_number"] == revision["revision_number"] + 1
    # Deleting that correction draft cancels the open revision instead of
    # leaving the current record stuck behind a dangling IN_PROGRESS row.
    deleted = client.delete(
        f"/api/v1/inspections/{revision2['id']}",
        headers=auth(tokens, "inspector01"))
    assert deleted.status_code == 200, deleted.text
    chain = client.get(f"/api/v1/inspections/{revision_id}/revisions",
                       headers=auth(tokens, "qe01")).json()
    assert not any(r["status"] == "IN_PROGRESS" for r in chain)
    resp = _review(client, tokens, revision_id, "REQUEST_REVISION",
                   comment="third correction cycle")
    assert resp.status_code == 200, resp.text
    # Clean up the open correction, then the revision completes the
    # normal review cycle.
    deleted = client.delete(
        f"/api/v1/inspections/{resp.json()['revision_inspection_id']}",
        headers=auth(tokens, "inspector01"))
    assert deleted.status_code == 200, deleted.text
    assert _review(client, tokens, revision_id, "APPROVE",
                   comment="correction verified").status_code == 200
