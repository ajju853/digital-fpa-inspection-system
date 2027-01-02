"""E2E area 3/10: barcode / QR / photo evidence.

Covers the 3 barcode types (INTERNAL/EXTERNAL/BIN_CARD), manual-entry
reason, duplicate + invalid-format policy (incl. revalidation at submit
so stale statuses cannot decide a submission), barcode-lookup
traceability, machine QR validate/revoke/regenerate/label, photo
upload magic-byte validation + quarantine + finalize + download, and
surface-grade reference photos. Public API only, except writing bytes
directly into storage to simulate the presigned-upload finalize path
and checking the file is gone after photo delete.
"""
import hashlib
import io
import os
import uuid

import pytest
from PIL import Image

from app.config import get_settings
from app.security import qr_payload
from tests.conftest import PNG_1PX, attach_barcode_photos, auth

INSPECTOR = "inspector01"


def _img(fmt, color=(200, 30, 30), size=(8, 8)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


JPEG = _img("JPEG")
WEBP = _img("WEBP")
GIF = _img("GIF")


# ---------------------------------------------------------------- helpers
def _machine(client, tokens, code="MLD-22", user=INSPECTOR):
    rows = client.get("/api/v1/machines?page_size=200",
                      headers=auth(tokens, user)).json()["data"]
    return next(m for m in rows if m["code"] == code)


def _draft(client, tokens, user=INSPECTOR):
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"BQ-{uuid.uuid4().hex[:8]}", "name": "Barcode Part",
        "revision_code": "A"})
    assert part.status_code == 201, part.text
    r = client.post("/api/v1/inspections", headers=auth(tokens, user), json={
        "machine_id": _machine(client, tokens, user=user)["id"],
        "part_revision_id": part.json()["revisions"][0]["id"]})
    assert r.status_code == 201, r.text
    return r.json()


def _put_barcodes(client, tokens, insp_id, items, user=INSPECTOR):
    # SEC-FPA-003: expected_version is required for draft mutations.
    version = _detail(client, tokens, insp_id, user)["version"]
    return client.put(f"/api/v1/inspections/{insp_id}/barcodes",
                      headers=auth(tokens, user),
                      json={"barcodes": items,
                            "expected_version": version})


def _three(suffix, **kw):
    return [{"barcode_type": t, "value": f"{p}-{suffix}", **kw}
            for t, p in (("INTERNAL", "INT"), ("EXTERNAL", "EXT"),
                         ("BIN_CARD", "BIN"))]


def _complete(client, tokens, insp, suffix, user=INSPECTOR):
    """Fill checkpoints OK + grade A + 3 barcodes + barcode photos.
    Returns the version to submit with."""
    headers = auth(tokens, user)
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=headers, json={
                       "results": [{"checkpoint_id": c["checkpoint_id"],
                                    "result_value": "OK"}
                                   for c in insp["checkpoints"]],
                       "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    grades = client.get("/api/v1/surface-grades", headers=headers).json()
    grade_id = next(g["id"] for g in grades if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=headers,
                     json={"surface_grade_id": grade_id,
                           "batch_lot": f"LOT-BQ-{suffix}",
                           "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=headers,
                   json={"barcodes": _three(suffix),
                         "expected_version": version})
    assert r.status_code == 200, r.text
    attach_barcode_photos(client, headers, insp["id"])
    return r.json()["version"]


def _submit(client, tokens, insp_id, version, user=INSPECTOR):
    return client.post(f"/api/v1/inspections/{insp_id}/submit",
                       headers=auth(tokens, user),
                       json={"expected_version": version})


def _detail(client, tokens, insp_id, user="qe01"):
    r = client.get(f"/api/v1/inspections/{insp_id}",
                   headers=auth(tokens, user))
    assert r.status_code == 200, r.text
    return r.json()


def _create_photo(client, tokens, insp_id, photo_type="GENERAL",
                  content_type="image/png", user=INSPECTOR, **kw):
    return client.post(f"/api/v1/inspections/{insp_id}/photos",
                       headers=auth(tokens, user),
                       json={"photo_type": photo_type,
                             "content_type": content_type, **kw})


def _upload(client, tokens, photo_id, content, content_type="image/png",
            name="evidence.png", user=INSPECTOR):
    return client.post(f"/api/v1/photos/{photo_id}/upload",
                       headers=auth(tokens, user),
                       files={"file": (name, io.BytesIO(content),
                                       content_type)})


def _set_patterns(client, tokens, patterns):
    r = client.patch("/api/v1/settings/barcode.patterns",
                     headers=auth(tokens, "admin"), json={"value": patterns})
    assert r.status_code == 200, r.text


@pytest.fixture()
def patterns(client, tokens):
    yield lambda p: _set_patterns(client, tokens, p)
    _set_patterns(client, tokens,
                  {"INTERNAL": None, "EXTERNAL": None, "BIN_CARD": None})


# ------------------------------------------------------------- barcodes
def test_three_barcodes_normalized_and_persisted(client, tokens):
    insp = _draft(client, tokens)
    suffix = uuid.uuid4().hex[:6]
    items = _three(suffix)
    items[0]["value"] = f" int-{suffix} "          # trim + upper-case
    items[1]["value"] = f"EXT - {suffix}"          # inner spaces removed
    r = _put_barcodes(client, tokens, insp["id"], items)
    assert r.status_code == 200, r.text
    by_type = {b["barcode_type"]: b for b in r.json()["barcodes"]}
    assert set(by_type) == {"INTERNAL", "EXTERNAL", "BIN_CARD"}
    assert by_type["INTERNAL"]["normalized_value"] == f"INT-{suffix.upper()}"
    assert by_type["EXTERNAL"]["normalized_value"] == f"EXT-{suffix.upper()}"
    assert all(b["validation_status"] == "VALID" for b in by_type.values())
    assert all(b["scan_source"] == "SCAN" for b in by_type.values())
    # Partial PUT (one type) leaves the other two untouched.
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "BIN_CARD", "value": f"BIN2-{suffix}"}])
    assert r.status_code == 200, r.text
    assert len(r.json()["barcodes"]) == 3


def test_manual_reason_required_and_scan_clears_it(client, tokens):
    insp = _draft(client, tokens)
    for item in ({"barcode_type": "INTERNAL", "value": "MAN-1",
                  "scan_source": "MANUAL"},
                 {"barcode_type": "INTERNAL", "value": "MAN-1",
                  "scan_source": "MANUAL", "manual_reason": "  "}):
        r = _put_barcodes(client, tokens, insp["id"], [item])
        assert r.status_code == 422, r.text
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "INTERNAL", "value": "MAN-1",
         "scan_source": "MANUAL", "manual_reason": "label torn"}])
    assert r.status_code == 200, r.text
    b = r.json()["barcodes"][0]
    assert b["scan_source"] == "MANUAL" and b["manual_reason"] == "label torn"
    # Re-scan (CAMERA alias) of the same value drops the manual reason.
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "INTERNAL", "value": "MAN-1",
         "scan_source": "CAMERA"}])
    assert r.status_code == 200, r.text
    b = r.json()["barcodes"][0]
    assert b["scan_source"] == "SCAN" and not b["manual_reason"]
    # Garbage scan_source is a 422, never a poisoned enum row.
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "INTERNAL", "value": "MAN-1",
         "scan_source": "TELEPATHY"}])
    assert r.status_code == 422, r.text


def test_barcode_payload_rejections_leave_no_partial_rows(client, tokens):
    insp = _draft(client, tokens)
    suffix = uuid.uuid4().hex[:6]
    bad_payloads = [
        # same value for two types in one payload
        [{"barcode_type": "INTERNAL", "value": f"DUP-{suffix}"},
         {"barcode_type": "EXTERNAL", "value": f" dup-{suffix} "}],
        # duplicate type
        [{"barcode_type": "INTERNAL", "value": "A-1"},
         {"barcode_type": "INTERNAL", "value": "A-2"}],
        # unknown type
        [{"barcode_type": "CUSTOMER", "value": "A-1"}],
        # empty / whitespace-only value
        [{"barcode_type": "INTERNAL", "value": "   "}],
        # one good + one manual-without-reason: whole payload rejected
        [{"barcode_type": "INTERNAL", "value": f"OK-{suffix}"},
         {"barcode_type": "EXTERNAL", "value": f"OK2-{suffix}",
          "scan_source": "MANUAL"}],
    ]
    for payload in bad_payloads:
        r = _put_barcodes(client, tokens, insp["id"], payload)
        assert r.status_code == 422, (payload, r.text)
        assert _detail(client, tokens, insp["id"], INSPECTOR)["barcodes"] == []


def test_same_value_two_types_across_sequential_puts_rejected(client, tokens):
    """Regression: the within-inspection duplicate check only looked at
    the current payload, so INTERNAL=X then (separately) EXTERNAL=X
    silently put one physical label on two barcode types."""
    insp = _draft(client, tokens)
    value = f"SEQ-{uuid.uuid4().hex[:6]}"
    r = _put_barcodes(client, tokens, insp["id"],
                      [{"barcode_type": "INTERNAL", "value": value}])
    assert r.status_code == 200, r.text
    r = _put_barcodes(client, tokens, insp["id"],
                      [{"barcode_type": "EXTERNAL", "value": value.lower()}])
    assert r.status_code == 422, r.text
    barcodes = _detail(client, tokens, insp["id"], INSPECTOR)["barcodes"]
    assert [(b["barcode_type"], b["normalized_value"]) for b in barcodes] == [
        ("INTERNAL", value.upper())]
    # Clearing INTERNAL first frees the value for EXTERNAL.
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "INTERNAL", "value": None},
        {"barcode_type": "EXTERNAL", "value": value}])
    assert r.status_code == 200, r.text
    assert [b["barcode_type"] for b in r.json()["barcodes"]] == ["EXTERNAL"]


def test_overlong_and_control_char_barcodes_rejected(client, tokens):
    """Regression: >128-char values were stored (String(128) column ->
    500 on PostgreSQL) and NUL/control chars likewise."""
    insp = _draft(client, tokens)
    for value in ("X" * 129, "ABC\x00DEF", "ABC\x07DEF", "ABC\u200bDEF" + "Y" * 130):
        r = _put_barcodes(client, tokens, insp["id"],
                          [{"barcode_type": "INTERNAL", "value": value}])
        assert r.status_code == 422, (value[:20], r.text)
    assert _detail(client, tokens, insp["id"], INSPECTOR)["barcodes"] == []
    # Zero-width chars must not create a look-alike distinct barcode:
    # they normalize away, so this collides with the plain value.
    suffix = uuid.uuid4().hex[:6]
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "INTERNAL", "value": f"ZW-{suffix}"}])
    assert r.status_code == 200, r.text
    r = _put_barcodes(client, tokens, insp["id"], [
        {"barcode_type": "EXTERNAL", "value": f"ZW-\u200b{suffix}"}])
    assert r.status_code == 422, r.text


def test_duplicate_across_inspections_warns_and_lookup_traces(client, tokens):
    suffix = uuid.uuid4().hex[:6]
    first = _draft(client, tokens)
    r = _put_barcodes(client, tokens, first["id"], _three(suffix))
    assert r.status_code == 200, r.text
    second = _draft(client, tokens)
    items = _three(uuid.uuid4().hex[:6])
    items[0]["value"] = f"int-{suffix}"      # same INTERNAL, other case
    r = _put_barcodes(client, tokens, second["id"], items)
    assert r.status_code == 200, r.text
    by_type = {b["barcode_type"]: b for b in r.json()["barcodes"]}
    assert by_type["INTERNAL"]["validation_status"] == "DUPLICATE_WARNING"
    assert by_type["EXTERNAL"]["validation_status"] == "VALID"

    # Traceability lookup finds both, newest first, full detail shape.
    r = client.post(f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    page = r.json()
    assert [i["id"] for i in page["data"]] == [second["id"], first["id"]]
    assert all(len(i["barcodes"]) == 3 for i in page["data"])
    # Keyset pagination over the same value.
    r = client.post(
        f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}&limit=1",
        headers=auth(tokens, "qe01"))
    page1 = r.json()
    assert [i["id"] for i in page1["data"]] == [second["id"]]
    assert page1["next_cursor"]
    r = client.post(
        f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}&limit=1"
        f"&cursor={page1['next_cursor']}", headers=auth(tokens, "qe01"))
    assert [i["id"] for i in r.json()["data"]] == [first["id"]]
    # Unknown value -> empty page; blank value / bad cursor -> 422;
    # inspector (no inspections:review) -> 403.
    r = client.post("/api/v1/inspections/barcode-lookup?value=NOPE-404",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 200 and r.json()["data"] == []
    r = client.post("/api/v1/inspections/barcode-lookup?value=%20%20",
                    headers=auth(tokens, "qe01"))
    assert r.status_code == 422, r.text
    r = client.post(
        f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}&cursor=!!bad",
        headers=auth(tokens, "qe01"))
    assert r.status_code == 422, r.text
    r = client.post(f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 403, r.text


def test_invalid_format_blocks_submit_until_fixed(client, tokens, patterns):
    patterns({"INTERNAL": r"INT-\d+", "EXTERNAL": None, "BIN_CARD": None})
    insp = _draft(client, tokens)
    # Force a letter in the suffix: a random hex suffix is all digits
    # ~6% of runs, and INT-<digits> MATCHES INT-\d+ (flaky VALID).
    version = _complete(client, tokens, insp, "Z" + uuid.uuid4().hex[:5])
    # _complete used INT-Z<hex> which violates INT-\d+ -> INVALID_FORMAT.
    detail = _detail(client, tokens, insp["id"], INSPECTOR)
    internal = next(b for b in detail["barcodes"]
                    if b["barcode_type"] == "INTERNAL")
    assert internal["validation_status"] == "INVALID_FORMAT"
    r = _submit(client, tokens, insp["id"], version)
    assert r.status_code == 422, r.text
    assert "barcode_invalid:INTERNAL" in str(r.json())
    # Fix the value -> VALID -> submit goes through (never auto-approve:
    # rules unconfigured routes to review).
    r = _put_barcodes(client, tokens, insp["id"],
                      [{"barcode_type": "INTERNAL", "value": "INT-12345"}])
    assert r.status_code == 200, r.text
    assert r.json()["barcodes"][0]["validation_status"] in (
        "VALID", "DUPLICATE_WARNING")
    r = _submit(client, tokens, insp["id"], r.json()["version"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "UNDER_REVIEW"


def test_submit_revalidates_stale_barcode_status(client, tokens, patterns):
    """Regression: validation_status was frozen at PUT time. A duplicate
    created afterwards (or a pattern tightened afterwards) was invisible
    at submit; a duplicate cleared afterwards still warned."""
    suffix = uuid.uuid4().hex[:6]
    insp = _draft(client, tokens)
    version = _complete(client, tokens, insp, suffix)
    other = _draft(client, tokens)
    r = _put_barcodes(client, tokens, other["id"],
                      [{"barcode_type": "INTERNAL", "value": f"INT-{suffix}"}])
    assert r.status_code == 200, r.text
    # Duplicate now exists but insp's stored status is still VALID.
    r = _submit(client, tokens, insp["id"], version)
    assert r.status_code == 200, r.text
    codes = [x["code"] for x in r.json()["status_reasons"]]
    assert "BARCODE_DUPLICATE_WARNING" in codes, r.text

    # Pattern tightened after PUT: submit must block on the new format.
    # Trailing ZZ guarantees a non-digit suffix (a hex suffix can be
    # all digits, which would match INT-\d+ and flake this test).
    suffix2 = uuid.uuid4().hex[:4] + "ZZ"
    insp2 = _draft(client, tokens)
    version2 = _complete(client, tokens, insp2, suffix2)
    patterns({"INTERNAL": r"INT-\d+", "EXTERNAL": None, "BIN_CARD": None})
    r = _submit(client, tokens, insp2["id"], version2)
    assert r.status_code == 422, r.text
    assert "barcode_invalid:INTERNAL" in str(r.json())

    # Duplicate cleared after PUT: no stale warning at submit.
    patterns({"INTERNAL": None, "EXTERNAL": None, "BIN_CARD": None})
    suffix3 = uuid.uuid4().hex[:6]
    holder = _draft(client, tokens)
    _put_barcodes(client, tokens, holder["id"],
                  [{"barcode_type": "INTERNAL", "value": f"INT-{suffix3}"}])
    insp3 = _draft(client, tokens)
    version3 = _complete(client, tokens, insp3, suffix3)
    detail = _detail(client, tokens, insp3["id"], INSPECTOR)
    assert next(b for b in detail["barcodes"]
                if b["barcode_type"] == "INTERNAL"
                )["validation_status"] == "DUPLICATE_WARNING"
    _put_barcodes(client, tokens, holder["id"],
                  [{"barcode_type": "INTERNAL", "value": None}])
    r = _submit(client, tokens, insp3["id"], version3)
    assert r.status_code == 200, r.text
    codes = [x["code"] for x in r.json()["status_reasons"]]
    assert "BARCODE_DUPLICATE_WARNING" not in codes, r.text


def test_barcode_pattern_setting_validation(client, tokens, patterns):
    # Invalid regex / non-string pattern are refused at settings time,
    # so PUT barcodes can never 500 on a broken pattern.
    for bad in ({"INTERNAL": "([unclosed"}, {"INTERNAL": 123},
                {"INTERNAL": ["INT-.*"]}):
        r = client.patch("/api/v1/settings/barcode.patterns",
                         headers=auth(tokens, "admin"), json={"value": bad})
        assert r.status_code == 422, (bad, r.text)


# ------------------------------------------------------------------- QR
def _new_machine(client, tokens):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "admin")).json()
    r = client.post("/api/v1/machines", headers=auth(tokens, "admin"), json={
        "area_id": areas[0]["id"], "code": f"QR-{uuid.uuid4().hex[:6]}",
        "name": "QR Test Machine"})
    assert r.status_code == 201, r.text
    return r.json()


def _validate_qr(client, tokens, payload, user=INSPECTOR):
    return client.post("/api/v1/machines/qr/validate",
                       headers=auth(tokens, user),
                       json={"qr_payload": payload})


def test_machine_qr_validate_variants(client, tokens):
    machine = _new_machine(client, tokens)
    payload = machine["qr_payload"]
    r = _validate_qr(client, tokens, payload)
    assert r.status_code == 200, r.text
    assert r.json()["machine"]["id"] == machine["id"]
    # Scanner whitespace/newline around the payload is tolerated.
    assert _validate_qr(client, tokens, f"  {payload}\n").status_code == 200
    # Tampered checksum / wrong prefix / garbage -> 422 malformed.
    tampered = payload[:-1] + ("0" if payload[-1] != "0" else "1")
    for bad in (tampered, payload.replace("FPA1", "FPA2"), "hello", "",
                payload + ":extra"):
        assert _validate_qr(client, tokens, bad).status_code == 422, bad
    # Well-formed but unknown token -> 404, not a machine leak.
    assert _validate_qr(client, tokens,
                        qr_payload(uuid.uuid4())).status_code == 404


def test_machine_qr_revoke_and_regenerate(client, tokens):
    machine = _new_machine(client, tokens)
    old_payload, old_qr_id = machine["qr_payload"], machine["qr_id"]
    # Inspector cannot revoke/regenerate (machines:manage only).
    assert client.post(
        f"/api/v1/machines/{machine['id']}/qr-codes/{old_qr_id}/revoke",
        headers=auth(tokens, INSPECTOR)).status_code == 403
    assert client.post(f"/api/v1/machines/{machine['id']}/qr-codes",
                       headers=auth(tokens, INSPECTOR)).status_code == 403
    # Revoke via the wrong machine id -> 404, QR still valid.
    other = _new_machine(client, tokens)
    assert client.post(
        f"/api/v1/machines/{other['id']}/qr-codes/{old_qr_id}/revoke",
        headers=auth(tokens, "admin")).status_code == 404
    assert _validate_qr(client, tokens, old_payload).status_code == 200
    # Revoke by qr_id: validate + label both die.
    r = client.post(
        f"/api/v1/machines/{machine['id']}/qr-codes/{old_qr_id}/revoke",
        headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert _validate_qr(client, tokens, old_payload).status_code == 404
    assert client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                      headers=auth(tokens, "admin")).status_code == 404
    # Regenerate: new payload validates, old stays dead, label is a PDF.
    r = client.post(f"/api/v1/machines/{machine['id']}/qr-codes",
                    headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    new_payload = r.json()["qr_payload"]
    assert new_payload != old_payload
    assert _validate_qr(client, tokens, new_payload).status_code == 200
    assert _validate_qr(client, tokens, old_payload).status_code == 404
    label = client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                       headers=auth(tokens, "admin"))
    assert label.status_code == 200
    assert label.headers["content-type"].startswith("application/pdf")
    assert label.content.startswith(b"%PDF")
    # Regenerating again replaces (previous payload dies too).
    r = client.post(f"/api/v1/machines/{machine['id']}/qr-codes",
                    headers=auth(tokens, "admin"))
    assert _validate_qr(client, tokens, new_payload).status_code == 404
    assert _validate_qr(client, tokens,
                        r.json()["qr_payload"]).status_code == 200


def test_machine_qr_deleted_machine(client, tokens):
    machine = _new_machine(client, tokens)
    payload = machine["qr_payload"]
    r = client.delete(f"/api/v1/machines/{machine['id']}",
                      headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    assert _validate_qr(client, tokens, payload).status_code == 404
    # A deleted machine must not mint a fresh QR or a printable label.
    assert client.post(f"/api/v1/machines/{machine['id']}/qr-codes",
                       headers=auth(tokens, "admin")).status_code == 404
    assert client.get(f"/api/v1/machines/{machine['id']}/qr-label.pdf",
                      headers=auth(tokens, "admin")).status_code == 404


# ---------------------------------------------------------------- photos
def test_photo_happy_path_all_formats_and_download(client, tokens):
    insp = _draft(client, tokens)
    for content, ctype, name in ((PNG_1PX, "image/png", "a.png"),
                                 (JPEG, "image/jpeg", "a.jpg"),
                                 (WEBP, "image/webp", "a.webp")):
        r = _create_photo(client, tokens, insp["id"], content_type=ctype)
        assert r.status_code == 201, r.text
        photo = r.json()
        assert photo["upload_status"] == "PENDING_UPLOAD"
        assert photo["upload_url"] == f"/api/v1/photos/{photo['id']}/upload"
        up = _upload(client, tokens, photo["id"], content, ctype, name)
        assert up.status_code == 200, up.text
        body = up.json()
        assert body["upload_status"] == "READY"
        assert body["size_bytes"] == len(content)
        assert body["sha256"] == hashlib.sha256(content).hexdigest()
        url = client.get(f"/api/v1/photos/{photo['id']}/download-url",
                         headers=auth(tokens, "qe01"))
        assert url.status_code == 200, url.text
        content_r = client.get(url.json()["url"], headers=auth(tokens, "qe01"))
        assert content_r.status_code == 200
        assert content_r.content == content
        assert content_r.headers["x-content-type-options"] == "nosniff"
        assert content_r.headers["content-type"].startswith(ctype)


def test_photo_magic_byte_mismatch_quarantines_then_retry(client, tokens):
    insp = _draft(client, tokens)
    cases = [
        # (declared record type, uploaded bytes, uploaded type)
        ("image/jpeg", PNG_1PX, "image/jpeg"),     # PNG declared JPEG
        ("image/png", JPEG, "image/png"),          # JPEG declared PNG
        ("image/png", GIF, "image/png"),           # GIF not allowed at all
        ("image/png", b"not an image at all", "image/png"),
        ("image/png", b"", "image/png"),           # empty
        ("image/png", PNG_1PX[:40], "image/png"),  # truncated/corrupt
        ("image/png", JPEG, "image/jpeg"),         # != record's type
    ]
    for record_type, content, upload_type in cases:
        r = _create_photo(client, tokens, insp["id"], content_type=record_type)
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        up = _upload(client, tokens, pid, content, upload_type, "x.bin")
        assert up.status_code == 422, (record_type, upload_type, up.text)
        detail = _detail(client, tokens, insp["id"], INSPECTOR)
        photo = next(p for p in detail["photos"] if p["id"] == pid)
        assert photo["upload_status"] == "QUARANTINED"
        # Quarantined evidence is never downloadable.
        assert client.get(f"/api/v1/photos/{pid}/content",
                          headers=auth(tokens, INSPECTOR)).status_code == 404
        assert client.get(f"/api/v1/photos/{pid}/download-url",
                          headers=auth(tokens, INSPECTOR)).status_code == 404
        # Retry with the correct bytes recovers the same photo record.
        good = {"image/png": PNG_1PX, "image/jpeg": JPEG}[record_type]
        up = _upload(client, tokens, pid, good, record_type, "good.img")
        assert up.status_code == 200, up.text
        assert up.json()["upload_status"] == "READY"


def test_photo_oversize_rejected_and_retryable(client, tokens):
    insp = _draft(client, tokens)
    pid = _create_photo(client, tokens, insp["id"]).json()["id"]
    big = PNG_1PX + b"\x00" * (10 * 1024 * 1024)
    up = _upload(client, tokens, pid, big)
    assert up.status_code == 422, up.text
    detail = _detail(client, tokens, insp["id"], INSPECTOR)
    photo = next(p for p in detail["photos"] if p["id"] == pid)
    assert photo["upload_status"] == "PENDING_UPLOAD"   # not quarantined
    assert _upload(client, tokens, pid, PNG_1PX).status_code == 200


def test_photo_create_validation_and_idempotency(client, tokens):
    insp = _draft(client, tokens)
    # Unknown photo_type / bad content_type / CHECKPOINT without link.
    assert _create_photo(client, tokens, insp["id"],
                         photo_type="SELFIE").status_code == 422
    assert _create_photo(client, tokens, insp["id"],
                         content_type="image/gif").status_code == 422
    assert _create_photo(client, tokens, insp["id"],
                         photo_type="CHECKPOINT").status_code == 422
    # Checkpoint that is not part of this inspection is refused.
    other = _draft(client, tokens)
    assert _create_photo(client, tokens, insp["id"], photo_type="CHECKPOINT",
                         checkpoint_id=str(uuid.uuid4())).status_code == 422
    # Overlong caption (String(255) column) is a 422, not a PG 500.
    assert _create_photo(client, tokens, insp["id"],
                         caption="x" * 256).status_code == 422
    # Client-supplied id: exact retry is idempotent...
    pid = str(uuid.uuid4())
    r = _create_photo(client, tokens, insp["id"], id=pid,
                      photo_type="BARCODE_INTERNAL")
    assert r.status_code == 201, r.text
    r = _create_photo(client, tokens, insp["id"], id=pid,
                      photo_type="BARCODE_INTERNAL")
    assert r.status_code == 201 and r.json()["id"] == pid
    # ...but the same id with different evidence meaning conflicts,
    # instead of silently returning the first record.
    r = _create_photo(client, tokens, insp["id"], id=pid,
                      photo_type="BARCODE_EXTERNAL")
    assert r.status_code == 409, r.text
    r = _create_photo(client, tokens, insp["id"], id=pid,
                      photo_type="BARCODE_INTERNAL",
                      content_type="image/jpeg")
    assert r.status_code == 409, r.text
    # Same id on another inspection conflicts too.
    r = _create_photo(client, tokens, other["id"], id=pid,
                      photo_type="BARCODE_INTERNAL")
    assert r.status_code == 409, r.text


def test_ready_photo_cannot_be_overwritten_with_different_bytes(client, tokens):
    """Regression: re-uploading to a READY photo silently replaced the
    evidence bytes + sha256. Same-bytes retry stays idempotent."""
    insp = _draft(client, tokens)
    pid = _create_photo(client, tokens, insp["id"]).json()["id"]
    assert _upload(client, tokens, pid, PNG_1PX).status_code == 200
    other_png = _img("PNG", color=(10, 200, 10))
    up = _upload(client, tokens, pid, other_png)
    assert up.status_code == 409, up.text
    content = client.get(f"/api/v1/photos/{pid}/content",
                         headers=auth(tokens, INSPECTOR))
    assert content.content == PNG_1PX
    up = _upload(client, tokens, pid, PNG_1PX)     # identical retry
    assert up.status_code == 200, up.text
    assert up.json()["sha256"] == hashlib.sha256(PNG_1PX).hexdigest()


def test_photo_finalize_validates_stored_bytes(client, tokens):
    insp = _draft(client, tokens)
    settings = get_settings()
    # Simulate presigned/direct-to-storage upload, then finalize.
    pid = _create_photo(client, tokens, insp["id"]).json()["id"]
    path = os.path.join(settings.storage_dir, "inspections", insp["id"],
                        f"{pid}.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(PNG_1PX)
    r = client.post(f"/api/v1/photos/{pid}/finalize",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 200, r.text
    assert r.json()["upload_status"] == "READY"
    assert r.json()["sha256"] == hashlib.sha256(PNG_1PX).hexdigest()
    # Finalize again is a no-op READY.
    r = client.post(f"/api/v1/photos/{pid}/finalize",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 200 and r.json()["upload_status"] == "READY"
    # Corrupt bytes in storage: finalize quarantines, never READY.
    pid2 = _create_photo(client, tokens, insp["id"]).json()["id"]
    path2 = os.path.join(settings.storage_dir, "inspections", insp["id"],
                         f"{pid2}.png")
    with open(path2, "wb") as fh:
        fh.write(JPEG)                       # JPEG bytes, PNG record
    r = client.post(f"/api/v1/photos/{pid2}/finalize",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 422, r.text
    detail = _detail(client, tokens, insp["id"], INSPECTOR)
    assert next(p for p in detail["photos"] if p["id"] == pid2
                )["upload_status"] == "QUARANTINED"
    # Finalize with nothing stored: still PENDING, not fake-READY.
    pid3 = _create_photo(client, tokens, insp["id"]).json()["id"]
    r = client.post(f"/api/v1/photos/{pid3}/finalize",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 200
    assert r.json()["upload_status"] == "PENDING_UPLOAD"
    assert client.get(f"/api/v1/photos/{pid3}/download-url",
                      headers=auth(tokens, INSPECTOR)).status_code == 404


def test_photo_delete_removes_file_and_submitted_is_immutable(client, tokens):
    insp = _draft(client, tokens)
    pid = _create_photo(client, tokens, insp["id"]).json()["id"]
    assert _upload(client, tokens, pid, PNG_1PX).status_code == 200
    path = os.path.join(get_settings().storage_dir, "inspections",
                        insp["id"], f"{pid}.png")
    assert os.path.exists(path)
    r = client.delete(f"/api/v1/photos/{pid}", headers=auth(tokens, INSPECTOR))
    assert r.status_code == 200, r.text
    assert not os.path.exists(path), "deleted evidence file left on disk"
    assert client.get(f"/api/v1/photos/{pid}/content",
                      headers=auth(tokens, INSPECTOR)).status_code == 404

    # After submit: create/upload/finalize/delete all refuse.
    insp2 = _draft(client, tokens)
    version = _complete(client, tokens, insp2, uuid.uuid4().hex[:6])
    pending = _create_photo(client, tokens, insp2["id"]).json()["id"]
    assert _submit(client, tokens, insp2["id"], version).status_code == 200
    assert _create_photo(client, tokens, insp2["id"]).status_code == 409
    assert _upload(client, tokens, pending, PNG_1PX).status_code == 409
    assert client.post(f"/api/v1/photos/{pending}/finalize",
                       headers=auth(tokens, INSPECTOR)).status_code == 409
    ready = next(p for p in _detail(client, tokens, insp2["id"])["photos"]
                 if p["upload_status"] == "READY")
    assert client.delete(f"/api/v1/photos/{ready['id']}",
                         headers=auth(tokens, INSPECTOR)).status_code == 409
    # ...but submitted evidence stays downloadable for review.
    assert client.get(f"/api/v1/photos/{ready['id']}/content",
                      headers=auth(tokens, "qe01")).status_code == 200


def test_barcode_photos_are_mandatory_submit_evidence(client, tokens):
    insp = _draft(client, tokens)
    version = _complete(client, tokens, insp, uuid.uuid4().hex[:6])
    # Remove the BIN_CARD barcode photo -> submit names the missing type.
    detail = _detail(client, tokens, insp["id"], INSPECTOR)
    bin_photo = next(p for p in detail["photos"]
                     if p["photo_type"] == "BARCODE_BIN_CARD")
    assert client.delete(f"/api/v1/photos/{bin_photo['id']}",
                         headers=auth(tokens, INSPECTOR)).status_code == 200
    r = _submit(client, tokens, insp["id"], version)
    assert r.status_code == 422, r.text
    assert "barcode_photo:BIN_CARD" in str(r.json())
    # A PENDING (not READY) replacement does not satisfy the gate.
    pid = _create_photo(client, tokens, insp["id"],
                        photo_type="BARCODE_BIN_CARD").json()["id"]
    r = _submit(client, tokens, insp["id"], version)
    assert r.status_code == 422, r.text
    assert _upload(client, tokens, pid, PNG_1PX).status_code == 200
    assert _submit(client, tokens, insp["id"], version).status_code == 200


# ------------------------------------------------------- grade references
def _grade(client, tokens, code="A", user="qe01"):
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, user)).json()
    return next(g for g in grades if g["code"] == code)


def _upload_ref(client, tokens, grade_id, content=PNG_1PX,
                content_type="image/png", name="ref.png", user="qm01"):
    return client.post(f"/api/v1/surface-grades/{grade_id}/reference-photos",
                       headers=auth(tokens, user),
                       files={"file": (name, io.BytesIO(content), content_type)})


def test_grade_reference_photo_lifecycle(client, tokens):
    grade = _grade(client, tokens, "B")
    before = len(grade["reference_photos"])
    content = _img("PNG", color=(1, 2, 3))
    r = _upload_ref(client, tokens, grade["id"], content)
    assert r.status_code == 201, r.text
    refs = r.json()["reference_photos"]
    assert len(refs) == before + 1
    # SEC-FPA-028: object_key is no longer exposed; identify the new
    # reference by its download_url / Location instead.
    assert all("object_key" not in p for p in refs)
    ref = next(p for p in refs
               if p["download_url"].endswith(
                   r.headers["location"].rsplit("/", 1)[-1]))
    # The Location / reference is actually downloadable (regression:
    # upload returned a Location with no GET route behind it, and the
    # grade payload only exposed a raw object_key).
    location = r.headers["location"]
    got = client.get(location, headers=auth(tokens, INSPECTOR))
    assert got.status_code == 200, got.text
    assert got.content == content
    assert got.headers["x-content-type-options"] == "nosniff"
    # Re-uploading identical bytes does not duplicate the reference.
    r = _upload_ref(client, tokens, grade["id"], content)
    assert r.status_code == 201, r.text
    assert len(r.json()["reference_photos"]) == before + 1
    # Inspector/QE cannot manage references; QM can deactivate, then the
    # photo disappears from the grade and stops downloading.
    assert _upload_ref(client, tokens, grade["id"], _img("PNG", (9, 9, 9)),
                       user=INSPECTOR).status_code == 403
    assert client.delete(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{ref['id']}",
        headers=auth(tokens, INSPECTOR)).status_code == 403
    assert client.delete(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{ref['id']}",
        headers=auth(tokens, "qe01")).status_code == 403
    r = client.delete(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{ref['id']}",
        headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    assert len(_grade(client, tokens, "B")["reference_photos"]) == before
    assert client.get(location,
                      headers=auth(tokens, INSPECTOR)).status_code == 404
    # Wrong grade id for the photo -> 404 on delete.
    assert client.delete(
        f"/api/v1/surface-grades/{_grade(client, tokens, 'A')['id']}"
        f"/reference-photos/{ref['id']}",
        headers=auth(tokens, "qm01")).status_code == 404


def test_grade_reference_photo_validation(client, tokens):
    grade = _grade(client, tokens, "C")
    # Magic-byte mismatch / corrupt / wrong declared type all 422 and
    # add nothing.
    for content, ctype in ((JPEG, "image/png"), (PNG_1PX, "image/jpeg"),
                           (b"junk", "image/png"), (GIF, "image/gif")):
        r = _upload_ref(client, tokens, grade["id"], content, ctype, "x.img")
        assert r.status_code == 422, (ctype, r.text)
    assert _upload_ref(client, tokens, str(uuid.uuid4())).status_code == 404
    # JPEG + WebP references are accepted and downloadable.
    for content, ctype, name in ((JPEG, "image/jpeg", "r.jpg"),
                                 (WEBP, "image/webp", "r.webp")):
        r = _upload_ref(client, tokens, grade["id"], content, ctype, name)
        assert r.status_code == 201, r.text
        got = client.get(r.headers["location"], headers=auth(tokens, "qe01"))
        assert got.status_code == 200 and got.content == content
