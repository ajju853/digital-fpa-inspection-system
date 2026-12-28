"""Golden Sample photo comparison: QM-managed master photos, approval +
supersession, inspector RBAC, effective-only serving, comparison evidence
linkage with original preservation, and file validation.

Visual aid only — nothing here asserts any automated defect/dimensional
judgement, because the feature makes none.
"""
import hashlib
import io
import uuid

from tests.conftest import PNG_1PX, auth, login

def _real_jpeg():
    # FPA-QA-011: uploads are decode-verified, so the fixture must be a
    # genuinely decodable JPEG, not just JPEG magic bytes.
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(buf, "JPEG")
    return buf.getvalue()


JPEG_MIN = _real_jpeg()


def _part(client, tokens, revision_code="A"):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"GS-{uuid.uuid4().hex[:8]}",
                          "name": "Golden Test Part",
                          "revision_code": revision_code})
    assert r.status_code == 201, r.text
    return r.json()


def _upload(client, tokens, who, part, view="Front", data=PNG_1PX,
            ctype="image/png", name="master.png", revision_id=None, **extra):
    form = {"part_revision_id": revision_id or part["revisions"][0]["id"],
            "view_label": view,
            "reference_description": "Master reference as approved by Quality"}
    form.update(extra)
    return client.post(f"/api/v1/parts/{part['id']}/golden-samples",
                       headers=auth(tokens, who), data=form,
                       files={"file": (name, io.BytesIO(data), ctype)})


_QM2_HEADERS = None


def _qm2(client, tokens):
    """Second Quality Manager: golden manage is QM-only and four-eyes
    forbids the uploader approving, so approval needs another QM."""
    global _QM2_HEADERS
    if _QM2_HEADERS is not None and client.get(
            "/api/v1/auth/me", headers=_QM2_HEADERS).status_code != 200:
        _QM2_HEADERS = None  # per-module DB reset dropped qm02
    if _QM2_HEADERS is None:
        r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
            "username": "qm02", "full_name": "Second Quality Manager",
            "password": "TempPass@123", "roles": ["QUALITY_MANAGER"]})
        assert r.status_code in (201, 409), r.text
        session = login(client, "qm02", "TempPass@123")
        _QM2_HEADERS = {"Authorization": f"Bearer {session['access_token']}"}
    return _QM2_HEADERS


def _approved(client, tokens, part, view="Front", data=PNG_1PX):
    r = _upload(client, tokens, "qm01", part, view=view, data=data)
    assert r.status_code == 201, r.text
    sample = r.json()
    a = client.post(f"/api/v1/golden-samples/{sample['id']}/approve",
                    headers=_qm2(client, tokens), json={})
    assert a.status_code == 200, a.text
    return a.json()


def _machine(client, tokens, code="MLD-01"):
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    return next(m for m in machines if m["code"] == code)


def _draft_inspection(client, tokens, part):
    machine = _machine(client, tokens)
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"],
                          "batch_lot": "LOT-GS"})
    assert r.status_code == 201, r.text
    return r.json(), machine


# ---- part / revision mapping ----
def test_upload_maps_part_revision_view_and_starts_draft(client, tokens):
    part = _part(client, tokens)
    r = _upload(client, tokens, "qm01", part, view="Front")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["part_id"] == part["id"]
    assert body["part_number"] == part["part_number"]
    assert body["part_revision_id"] == part["revisions"][0]["id"]
    assert body["part_revision_code"] == "A"
    assert body["view_label"] == "Front"
    assert body["revision_number"] == 1
    assert body["status"] == "DRAFT"
    assert body["is_effective"] is False
    assert body["approved_by"] is None
    assert body["sha256"] == hashlib.sha256(PNG_1PX).hexdigest()
    assert body["visual_aid_only"] is True
    # Second upload of same view = next revision; different view restarts.
    r2 = _upload(client, tokens, "qm01", part, view="Front")
    assert r2.json()["revision_number"] == 2
    r3 = _upload(client, tokens, "qm01", part, view="Back")
    assert r3.json()["revision_number"] == 1


def test_upload_rejects_revision_of_another_part(client, tokens):
    part, other = _part(client, tokens), _part(client, tokens)
    r = _upload(client, tokens, "qm01", part,
                revision_id=other["revisions"][0]["id"])
    assert r.status_code == 422, r.text


# ---- inspector (and admin) cannot create / edit / approve / supersede ----
def test_inspector_forbidden_create_edit_approve_supersede_delete(client, tokens):
    part = _part(client, tokens)
    assert _upload(client, tokens, "inspector01", part).status_code == 403
    draft = _upload(client, tokens, "qm01", part).json()
    insp = auth(tokens, "inspector01")
    assert client.patch(f"/api/v1/golden-samples/{draft['id']}", headers=insp,
                        json={"reference_description": "x"}).status_code == 403
    assert client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=insp, json={}).status_code == 403
    assert client.post(f"/api/v1/golden-samples/{draft['id']}/supersede",
                       headers=insp, json={}).status_code == 403
    assert client.delete(f"/api/v1/golden-samples/{draft['id']}",
                         headers=insp).status_code == 403
    # Matrix Golden View/View/Yes/View: QE and Administrator view only.
    assert _upload(client, tokens, "qe01", part).status_code == 403
    assert client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=auth(tokens, "qe01"), json={}).status_code == 403
    # Separation of duties: Administrator manages the system, does not
    # approve quality master data.
    assert client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                       headers=auth(tokens, "admin"), json={}).status_code == 403


# ---- approval + supersession ----
def test_approve_supersedes_previous_and_records_approval(client, tokens):
    part = _part(client, tokens)
    first = _approved(client, tokens, part)
    assert first["status"] == "APPROVED" and first["is_effective"] is True
    assert first["approved_by_name"] == "Second Quality Manager"
    assert first["approved_at"] and first["effective_date"]

    second_draft = _upload(client, tokens, "qm01", part,
                           data=JPEG_MIN, ctype="image/jpeg",
                           name="master2.jpg").json()
    assert second_draft["revision_number"] == 2
    # Four-eyes (DEF-005): qm01 uploaded, so a second QM must approve.
    approved = client.post(
        f"/api/v1/golden-samples/{second_draft['id']}/approve",
        headers=_qm2(client, tokens), json={"note": "New master photo"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["is_effective"] is True

    old = client.get(f"/api/v1/golden-samples/{first['id']}",
                     headers=auth(tokens, "qe01")).json()
    assert old["status"] == "SUPERSEDED"
    assert old["is_effective"] is False
    assert old["superseded_by_id"] == second_draft["id"]
    assert old["superseded_at"]

    # History shows both revisions, newest first.
    hist = client.get(f"/api/v1/golden-samples/{second_draft['id']}/history",
                      headers=auth(tokens, "qe01")).json()
    assert [h["revision_number"] for h in hist["data"]] == [2, 1]
    assert [h["status"] for h in hist["data"]] == ["APPROVED", "SUPERSEDED"]


def test_approve_rejects_non_draft_and_future_effective_date(client, tokens):
    part = _part(client, tokens)
    approved = _approved(client, tokens, part)
    again = client.post(f"/api/v1/golden-samples/{approved['id']}/approve",
                        headers=_qm2(client, tokens), json={})
    assert again.status_code == 409
    draft = _upload(client, tokens, "qm01", part, view="Side").json()
    # Approver is the second QM (not the uploader qm01) so the
    # future-date validation, not four-eyes, is what rejects this.
    future = client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                         headers=_qm2(client, tokens),
                         json={"effective_date": "2999-01-01"})
    assert future.status_code == 422


def test_manual_supersede_retires_approved(client, tokens):
    part = _part(client, tokens)
    approved = _approved(client, tokens, part)
    r = client.post(f"/api/v1/golden-samples/{approved['id']}/supersede",
                    headers=auth(tokens, "qm01"),
                    json={"reason": "Master part scrapped"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SUPERSEDED"
    assert r.json()["supersede_reason"] == "Master part scrapped"
    eff = client.get(
        f"/api/v1/parts/{part['id']}/golden-samples/effective",
        headers=auth(tokens, "inspector01"),
        params={"part_revision_id": part["revisions"][0]["id"]}).json()
    assert eff["total"] == 0


def test_edit_only_draft_and_delete_only_draft(client, tokens):
    part = _part(client, tokens)
    draft = _upload(client, tokens, "qm01", part).json()
    patched = client.patch(f"/api/v1/golden-samples/{draft['id']}",
                           headers=auth(tokens, "qm01"),
                           json={"reference_description": "Updated note"})
    assert patched.status_code == 200
    assert patched.json()["reference_description"] == "Updated note"
    approved = _approved(client, tokens, part, view="Back")
    assert client.patch(f"/api/v1/golden-samples/{approved['id']}",
                        headers=auth(tokens, "qm01"),
                        json={"reference_description": "x"}).status_code == 409
    assert client.delete(f"/api/v1/golden-samples/{approved['id']}",
                         headers=auth(tokens, "qm01")).status_code == 409
    assert client.delete(f"/api/v1/golden-samples/{draft['id']}",
                         headers=auth(tokens, "qm01")).status_code == 200


# ---- only approved + effective is served ----
def test_only_approved_effective_served_to_inspector(client, tokens):
    part = _part(client, tokens)
    draft = _upload(client, tokens, "qm01", part, view="Front").json()
    approved = _approved(client, tokens, part, view="Back")
    rev_id = part["revisions"][0]["id"]

    eff = client.get(f"/api/v1/parts/{part['id']}/golden-samples/effective",
                     headers=auth(tokens, "inspector01"),
                     params={"part_revision_id": rev_id})
    assert eff.status_code == 200, eff.text
    assert [s["id"] for s in eff.json()["data"]] == [approved["id"]]

    # Inspector list / detail / content never expose the draft.
    listing = client.get(f"/api/v1/parts/{part['id']}/golden-samples",
                         headers=auth(tokens, "inspector01")).json()
    assert [s["id"] for s in listing["data"]] == [approved["id"]]
    assert client.get(f"/api/v1/golden-samples/{draft['id']}",
                      headers=auth(tokens, "inspector01")).status_code == 404
    assert client.get(f"/api/v1/golden-samples/{draft['id']}/content",
                      headers=auth(tokens, "inspector01")).status_code == 404
    content = client.get(f"/api/v1/golden-samples/{approved['id']}/content",
                         headers=auth(tokens, "inspector01"))
    assert content.status_code == 200
    assert content.content == PNG_1PX
    assert content.headers["x-golden-revision"] == "1"


# ---- file validation ----
def test_file_validation_type_magic_size_empty(client, tokens):
    part = _part(client, tokens)
    # Declared PNG but bytes are not an image.
    bad_magic = _upload(client, tokens, "qm01", part, data=b"not-an-image")
    assert bad_magic.status_code == 422
    # Declared type disagrees with magic bytes.
    mismatch = _upload(client, tokens, "qm01", part, data=JPEG_MIN,
                       ctype="image/png", name="x.png")
    assert mismatch.status_code == 422
    # Unsupported type.
    gif = _upload(client, tokens, "qm01", part, data=b"GIF89a" + b"\x00" * 20,
                  ctype="image/gif", name="x.gif")
    assert gif.status_code == 422
    # Empty.
    empty = _upload(client, tokens, "qm01", part, data=b"")
    assert empty.status_code == 422
    # Oversize (>10 MB) with valid PNG magic.
    big = PNG_1PX + b"\x00" * (10 * 1024 * 1024)
    oversize = _upload(client, tokens, "qm01", part, data=big)
    assert oversize.status_code == 422


# ---- comparison evidence linkage + original preservation ----
def test_evidence_linkage_revision_recorded_original_preserved(client, tokens):
    part = _part(client, tokens)
    approved = _approved(client, tokens, part)
    insp, machine = _draft_inspection(client, tokens, part)
    captured = JPEG_MIN + b"captured-original-bytes"
    r = client.post(
        f"/api/v1/inspections/{insp['id']}/golden-comparison-evidence",
        headers=auth(tokens, "inspector01"),
        data={"golden_sample_id": approved["id"],
              "overlay_settings": '{"opacity_percent": 50, "zoom": 1.2,'
                                  ' "rotation_deg": 0}'},
        files={"file": ("capture.jpg", io.BytesIO(captured), "image/jpeg")})
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["inspection_id"] == insp["id"]
    assert ev["machine_id"] == machine["id"]
    assert ev["part_id"] == part["id"]
    assert ev["part_revision_id"] == part["revisions"][0]["id"]
    assert ev["golden_sample_id"] == approved["id"]
    assert ev["golden_revision_number"] == approved["revision_number"]
    assert ev["photo_type"] == "GOLDEN_COMPARISON"
    assert ev["overlay_settings"]["opacity_percent"] == 50
    # Capture stored separately from the reference (different content,
    # reference unchanged). SEC-FPA-014: bytes trailing after the JPEG
    # EOI marker are stripped on ingest (polyglot smuggling), so the
    # stored evidence is the clean JPEG, not the appended junk.
    assert ev["photo_sha256"] == hashlib.sha256(JPEG_MIN).hexdigest()
    photo = client.get(ev["photo_content_url"],
                       headers=auth(tokens, "inspector01"))
    assert photo.status_code == 200 and photo.content == JPEG_MIN
    reference = client.get(ev["golden_content_url"],
                           headers=auth(tokens, "inspector01"))
    assert reference.content == PNG_1PX

    listing = client.get(
        f"/api/v1/inspections/{insp['id']}/golden-comparison-evidence",
        headers=auth(tokens, "inspector01")).json()
    assert listing["total"] == 1
    assert listing["data"][0]["golden_revision_number"] == 1


def test_evidence_rejects_draft_sample_and_revision_mismatch(client, tokens):
    part = _part(client, tokens)
    draft = _upload(client, tokens, "qm01", part).json()
    insp, _machine_row = _draft_inspection(client, tokens, part)
    r = client.post(
        f"/api/v1/inspections/{insp['id']}/golden-comparison-evidence",
        headers=auth(tokens, "inspector01"),
        data={"golden_sample_id": draft["id"]},
        files={"file": ("c.jpg", io.BytesIO(JPEG_MIN), "image/jpeg")})
    assert r.status_code == 422

    other = _part(client, tokens)
    other_approved = _approved(client, tokens, other)
    r2 = client.post(
        f"/api/v1/inspections/{insp['id']}/golden-comparison-evidence",
        headers=auth(tokens, "inspector01"),
        data={"golden_sample_id": other_approved["id"]},
        files={"file": ("c.jpg", io.BytesIO(JPEG_MIN), "image/jpeg")})
    assert r2.status_code == 422

    # Opacity outside 10-90 is rejected.
    approved = _approved(client, tokens, part, view="Back")
    r3 = client.post(
        f"/api/v1/inspections/{insp['id']}/golden-comparison-evidence",
        headers=auth(tokens, "inspector01"),
        data={"golden_sample_id": approved["id"],
              "overlay_settings": '{"opacity_percent": 95}'},
        files={"file": ("c.jpg", io.BytesIO(JPEG_MIN), "image/jpeg")})
    assert r3.status_code == 422


def test_audit_trail_recorded(client, tokens):
    part = _part(client, tokens)
    approved = _approved(client, tokens, part)
    logs = client.get("/api/v1/audit-logs", headers=auth(tokens, "qm01"),
                      params={"entity_type": "golden_sample",
                              "limit": 100})
    if logs.status_code != 200:
        # Audit list shape/params may differ; fall back to unfiltered page.
        logs = client.get("/api/v1/audit-logs", headers=auth(tokens, "qm01"))
    assert logs.status_code == 200, logs.text
    body = logs.json()
    rows = body.get("data", body if isinstance(body, list) else [])
    actions = {row.get("action") for row in rows
               if str(row.get("entity_id")) == approved["id"]}
    assert {"GOLDEN_SAMPLE_CREATED", "GOLDEN_SAMPLE_APPROVED"} <= actions


def test_evidence_overlay_settings_must_be_numeric_in_bounds(client, tokens):
    """Regression (E2E agent 6): non-numeric overlay values reached
    float() unguarded -> HTTP 500, and a string "50" was stored as
    traceability garbage. Known overlay fields must be finite numbers
    within the mobile control bounds, else 422."""
    part = _part(client, tokens)
    approved = _approved(client, tokens, part)
    insp, _machine_row = _draft_inspection(client, tokens, part)
    url = f"/api/v1/inspections/{insp['id']}/golden-comparison-evidence"
    for bad in ('{"opacity_percent": "abc"}', '{"opacity_percent": [50]}',
                '{"opacity_percent": "50"}', '{"opacity_percent": true}',
                '{"opacity_percent": NaN}', '{"zoom": "wide"}',
                '{"zoom": 99}', '{"rotation_deg": 999}',
                '{"offset_x": "left"}'):
        r = client.post(url, headers=auth(tokens, "inspector01"),
                        data={"golden_sample_id": approved["id"],
                              "overlay_settings": bad},
                        files={"file": ("c.jpg", io.BytesIO(JPEG_MIN),
                                        "image/jpeg")})
        assert r.status_code == 422, (bad, r.status_code, r.text)
    ok = client.post(url, headers=auth(tokens, "inspector01"),
                     data={"golden_sample_id": approved["id"],
                           "overlay_settings":
                           '{"opacity_percent": 50, "zoom": 1.2,'
                           ' "rotation_deg": -10, "offset_x": 5,'
                           ' "offset_y": -5}'},
                     files={"file": ("c.jpg", io.BytesIO(JPEG_MIN),
                                     "image/jpeg")})
    assert ok.status_code == 201, ok.text
