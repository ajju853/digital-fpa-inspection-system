"""Multi-language checkpoint translations + voice remarks.

Covers: language list, translation fallback (missing -> english_label,
label None), QM manage vs QE/inspector forbidden, canonical-English guard,
unsupported language, voice remark create/list/patch, object-level authz
(other inspector 404, reviewer read-only), checkpoint-not-in-inspection,
submitted-inspection immutability, verbatim no-translate preservation,
audio-field rejection (transcript-only), offline client_mutation_id
idempotency + payload-reuse rejection.
"""
import uuid

from tests.conftest import attach_barcode_photos, auth, fill_unset_checkpoints, login


def _part(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"PN-I18N-{uuid.uuid4().hex[:8]}",
                          "name": "I18N Test Part", "revision_code": "A"})
    assert r.status_code == 201, r.text
    return r.json()


def _inspection(client, tokens, owner="inspector01"):
    part = _part(client, tokens)
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, owner)).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-01")
    r = client.post("/api/v1/inspections", headers=auth(tokens, owner),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"]})
    assert r.status_code == 201, r.text
    return r.json()


def _checkpoint_id(client, tokens, code="CP-01"):
    r = client.get("/api/v1/i18n/checkpoint-translations?language=hi",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    return next(d["checkpoint_id"] for d in r.json()["data"]
                if d["checkpoint_code"] == code)


# ---------------- languages / translations --------------------------
def test_languages_list_and_transcript_only_default(client, tokens):
    r = client.get("/api/v1/i18n/languages",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["default_language"] == "en"
    assert [x["code"] for x in body["languages"]] == ["en", "hi", "mr"]
    # No company policy flag set -> transcript-only.
    assert body["voice"] == {"audio_storage_enabled": False,
                             "transcript_only": True}
    assert client.get("/api/v1/i18n/languages").status_code == 401


def test_translation_fallback_and_qm_manage(client, tokens):
    cp_id = _checkpoint_id(client, tokens, "CP-02")
    # Missing translation: label None, canonical English provided.
    r = client.get("/api/v1/i18n/checkpoint-translations?language=mr",
                   headers=auth(tokens, "inspector01"))
    row = next(d for d in r.json()["data"] if d["checkpoint_id"] == cp_id)
    if not row["has_translation"]:
        assert row["label"] is None
        assert row["english_label"]  # fallback text exists
        assert row["is_reviewed"] is False

    # Inspector/QE cannot manage translations (templates QM-only); QM can.
    payload = {"label": "तपासणी बिंदू CP-02 [उदाहरण]",
               "instruction": "उदाहरण सूचना", "is_reviewed": False}
    denied = client.put(
        f"/api/v1/i18n/checkpoint-translations/{cp_id}/mr",
        headers=auth(tokens, "inspector01"), json=payload)
    assert denied.status_code == 403, denied.text
    assert client.put(f"/api/v1/i18n/checkpoint-translations/{cp_id}/mr",
                      headers=auth(tokens, "qe01"),
                      json=payload).status_code == 403
    ok = client.put(f"/api/v1/i18n/checkpoint-translations/{cp_id}/mr",
                    headers=auth(tokens, "qm01"), json=payload)
    assert ok.status_code == 200, ok.text
    assert ok.json()["label"] == payload["label"]
    assert ok.json()["checkpoint_code"] == "CP-02"
    assert ok.json()["has_translation"] is True

    # Upsert updates in place (one row per checkpoint+language).
    payload2 = {**payload, "label": "तपासणी बिंदू CP-02 [सुधारित उदाहरण]",
                "is_reviewed": True}
    ok2 = client.put(f"/api/v1/i18n/checkpoint-translations/{cp_id}/mr",
                     headers=auth(tokens, "qm01"), json=payload2)
    assert ok2.status_code == 200 and ok2.json()["is_reviewed"] is True
    listing = client.get(
        "/api/v1/i18n/checkpoint-translations?language=mr",
        headers=auth(tokens, "inspector01")).json()["data"]
    matches = [d for d in listing if d["checkpoint_id"] == cp_id]
    assert len(matches) == 1
    assert matches[0]["label"] == payload2["label"]


def test_translation_language_guards(client, tokens):
    cp_id = _checkpoint_id(client, tokens, "CP-03")
    # Unsupported language.
    r = client.get("/api/v1/i18n/checkpoint-translations?language=fr",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 422, r.text
    # English is canonical: not editable via translations.
    r = client.put(f"/api/v1/i18n/checkpoint-translations/{cp_id}/en",
                   headers=auth(tokens, "qm01"), json={"label": "Nope"})
    assert r.status_code == 422, r.text
    # Unknown checkpoint.
    r = client.put(
        f"/api/v1/i18n/checkpoint-translations/{uuid.uuid4()}/hi",
        headers=auth(tokens, "qm01"), json={"label": "उदाहरण"})
    assert r.status_code == 404, r.text
    # Blank label rejected.
    r = client.put(f"/api/v1/i18n/checkpoint-translations/{cp_id}/hi",
                   headers=auth(tokens, "qm01"), json={"label": "   "})
    assert r.status_code == 422, r.text


def test_translation_never_written_into_inspection(client, tokens):
    """Switching/displaying a translation must not alter inspection
    records: checkpoint snapshot label stays canonical English."""
    cp_id = _checkpoint_id(client, tokens, "CP-04")
    client.put(f"/api/v1/i18n/checkpoint-translations/{cp_id}/hi",
               headers=auth(tokens, "qm01"),
               json={"label": "केवल प्रदर्शन अनुवाद CP-04"})
    insp = _inspection(client, tokens)
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    labels = [c["label"] for c in detail["checkpoints"]]
    assert all("केवल प्रदर्शन" not in (x or "") for x in labels)


# ---------------- voice remarks -------------------------------------
def test_voice_remark_create_list_patch_verbatim(client, tokens):
    insp = _inspection(client, tokens)
    cp_id = insp["checkpoints"][0]["checkpoint_id"]
    transcript = "  पृष्ठभागावर ओरखडा आहे, CP-01 जवळ.  "  # verbatim incl. spaces
    r = client.post(f"/api/v1/inspections/{insp['id']}/voice-remarks",
                    headers=auth(tokens, "inspector01"),
                    json={"checkpoint_id": cp_id, "transcript": transcript,
                          "language_code": "mr", "source": "VOICE",
                          "client_mutation_id": f"mut-{uuid.uuid4().hex}"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["transcript"] == transcript  # never translated/altered
    assert body["language_code"] == "mr"
    assert body["checkpoint_code"] == insp["checkpoints"][0]["code"]
    assert body["audio_stored"] is False
    assert body["inspector_id"]
    assert r.headers.get("location", "").endswith(body["id"])

    listing = client.get(
        f"/api/v1/inspections/{insp['id']}/voice-remarks",
        headers=auth(tokens, "inspector01")).json()["data"]
    assert [x["id"] for x in listing] == [body["id"]]
    filtered = client.get(
        f"/api/v1/inspections/{insp['id']}/voice-remarks"
        f"?checkpoint_id={uuid.uuid4()}",
        headers=auth(tokens, "inspector01")).json()["data"]
    assert filtered == []

    # Inspector correction (still verbatim, still Marathi).
    corrected = "पृष्ठभागावर खोल ओरखडा आहे."
    p = client.patch(
        f"/api/v1/inspections/{insp['id']}/voice-remarks/{body['id']}",
        headers=auth(tokens, "inspector01"),
        json={"transcript": corrected})
    assert p.status_code == 200, p.text
    assert p.json()["transcript"] == corrected
    assert p.json()["language_code"] == "mr"


def test_voice_remark_authz_and_validation(client, tokens):
    insp = _inspection(client, tokens)
    cp_id = insp["checkpoints"][0]["checkpoint_id"]
    url = f"/api/v1/inspections/{insp['id']}/voice-remarks"
    payload = {"checkpoint_id": cp_id, "transcript": "खरोंच है",
               "language_code": "hi"}

    # Unauthenticated.
    assert client.post(url, json=payload).status_code == 401
    # Reviewer (QE) can read but cannot create on another's draft.
    assert client.get(url, headers=auth(tokens, "qe01")).status_code == 200
    r = client.post(url, headers=auth(tokens, "qe01"), json=payload)
    assert r.status_code == 403, r.text
    # Unsupported language / blank transcript / bad source.
    for bad in ({**payload, "language_code": "fr"},
                {**payload, "transcript": "   "},
                {**payload, "source": "CLOUD"},
                {**payload, "audio_object_key": "s3://x/y.wav"}):
        r = client.post(url, headers=auth(tokens, "inspector01"), json=bad)
        assert r.status_code == 422, (bad, r.text)
    # Checkpoint not part of this inspection.
    r = client.post(url, headers=auth(tokens, "inspector01"),
                    json={**payload, "checkpoint_id": str(uuid.uuid4())})
    assert r.status_code == 422, r.text
    # Unknown inspection.
    r = client.post(f"/api/v1/inspections/{uuid.uuid4()}/voice-remarks",
                    headers=auth(tokens, "inspector01"), json=payload)
    assert r.status_code == 404, r.text


def test_voice_remark_other_inspector_cannot_see(client, tokens):
    # Second inspector account created by admin.
    username = f"insp-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"),
                    json={"username": username, "full_name": "Other Insp",
                          "password": "ChangeMe@123",
                          "roles": ["INSPECTOR"]})
    assert r.status_code in (200, 201), r.text
    other = login(client, username)
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    insp = _inspection(client, tokens)
    cp_id = insp["checkpoints"][0]["checkpoint_id"]
    url = f"/api/v1/inspections/{insp['id']}/voice-remarks"
    created = client.post(url, headers=auth(tokens, "inspector01"),
                          json={"checkpoint_id": cp_id,
                                "transcript": "defect near edge",
                                "language_code": "en"})
    assert created.status_code == 201, created.text
    # Object-level: other inspector gets 404 (no existence leak) on
    # both read and create.
    assert client.get(url, headers=other_headers).status_code == 404
    r = client.post(url, headers=other_headers,
                    json={"checkpoint_id": cp_id, "transcript": "x",
                          "language_code": "en"})
    assert r.status_code == 404, r.text


def test_voice_remark_offline_idempotency(client, tokens):
    insp = _inspection(client, tokens)
    cp_id = insp["checkpoints"][1]["checkpoint_id"]
    url = f"/api/v1/inspections/{insp['id']}/voice-remarks"
    mutation = f"offline-{uuid.uuid4().hex}"
    payload = {"checkpoint_id": cp_id, "transcript": "किनारे पर गड़गड़ाहट",
               "language_code": "hi", "source": "VOICE",
               "client_mutation_id": mutation}
    first = client.post(url, headers=auth(tokens, "inspector01"),
                        json=payload)
    assert first.status_code == 201, first.text
    retry = client.post(url, headers=auth(tokens, "inspector01"),
                        json=payload)
    assert retry.status_code == 200, retry.text
    assert retry.json()["id"] == first.json()["id"]
    listing = client.get(url, headers=auth(tokens, "inspector01")).json()
    assert len(listing["data"]) == 1
    # Same mutation id, different payload -> rejected, not overwritten.
    clash = client.post(url, headers=auth(tokens, "inspector01"),
                        json={**payload, "transcript": "different"})
    assert clash.status_code == 422, clash.text


def test_voice_remark_manual_fallback_and_submitted_immutable(
        client, tokens):
    insp = _inspection(client, tokens)
    cp_id = insp["checkpoints"][0]["checkpoint_id"]
    url = f"/api/v1/inspections/{insp['id']}/voice-remarks"
    r = client.post(url, headers=auth(tokens, "inspector01"),
                    json={"checkpoint_id": cp_id,
                          "transcript": "typed manually, no mic",
                          "language_code": "en", "source": "MANUAL"})
    assert r.status_code == 201 and r.json()["source"] == "MANUAL"

    # Submit the inspection fully, then voice remarks are immutable.
    headers = auth(tokens, "inspector01")
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "batch_lot": "LOT-I18N-1",
                           "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    suffix = uuid.uuid4().hex[:6]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers,
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL", "value": f"INT-{suffix}"},
                       {"barcode_type": "EXTERNAL", "value": f"EXT-{suffix}"},
                       {"barcode_type": "BIN_CARD", "value": f"BIN-{suffix}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    version = fill_unset_checkpoints(client, headers, insp["id"],
                                     r.json()["version"])
    attach_barcode_photos(client, headers, insp["id"])
    r = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                    headers=headers, json={"expected_version": version})
    assert r.status_code == 200, r.text
    assert r.json()["status"] != "DRAFT"
    # Create + patch after submit -> 409; read still works for reviewer.
    r = client.post(url, headers=headers,
                    json={"checkpoint_id": cp_id, "transcript": "late",
                          "language_code": "en"})
    assert r.status_code == 409, r.text
    listing = client.get(url, headers=auth(tokens, "qe01")).json()["data"]
    assert len(listing) == 1
    r = client.patch(f"{url}/{listing[0]['id']}", headers=headers,
                     json={"transcript": "edited after submit"})
    assert r.status_code == 409, r.text


def test_voice_remark_replay_after_submit_returns_original(client, tokens):
    """Regression (E2E agent 6): offline-queue retry of a remark that
    already landed, retried after the inspection was submitted
    (response-lost window), returned 409 instead of replaying the
    original record — the queue then reported a conflict for a remark
    that was in fact saved. New remarks after submit still 409."""
    insp = _inspection(client, tokens)
    cp_id = insp["checkpoints"][0]["checkpoint_id"]
    url = f"/api/v1/inspections/{insp['id']}/voice-remarks"
    payload = {"checkpoint_id": cp_id, "transcript": "किनारा ठीक आहे",
               "language_code": "mr", "source": "VOICE",
               "client_mutation_id": f"replay-{uuid.uuid4().hex}"}
    first = client.post(url, headers=auth(tokens, "inspector01"),
                        json=payload)
    assert first.status_code == 201, first.text

    headers = auth(tokens, "inspector01")
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    version = client.patch(f"/api/v1/inspections/{insp['id']}",
                           headers=headers,
                           json={"surface_grade_id": grade_id,
                                 "batch_lot": "LOT-I18N-2",
                                 "expected_version": insp["version"]}
                           ).json()["version"]
    suffix = uuid.uuid4().hex[:6]
    version = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                         headers=headers, json={"barcodes": [
                             {"barcode_type": t,
                              "value": f"{t[:3]}-{suffix}"}
                             for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")],
                             "expected_version": version}).json()["version"]
    version = fill_unset_checkpoints(client, headers, insp["id"], version)
    attach_barcode_photos(client, headers, insp["id"])
    submit = client.post(f"/api/v1/inspections/{insp['id']}/submit",
                         headers=headers,
                         json={"expected_version": version})
    assert submit.status_code == 200, submit.text

    retry = client.post(url, headers=headers, json=payload)
    assert retry.status_code == 200, retry.text
    assert retry.json()["id"] == first.json()["id"]
    assert len(client.get(url, headers=headers).json()["data"]) == 1
    # Same mutation id with a different source is payload reuse, not replay.
    clash = client.post(url, headers=headers,
                        json={**payload, "source": "MANUAL"})
    assert clash.status_code == 422, clash.text
    # A genuinely new remark after submit is still immutable-blocked.
    late = client.post(url, headers=headers, json={
        "checkpoint_id": cp_id, "transcript": "late",
        "language_code": "en",
        "client_mutation_id": f"late-{uuid.uuid4().hex}"})
    assert late.status_code == 409, late.text
