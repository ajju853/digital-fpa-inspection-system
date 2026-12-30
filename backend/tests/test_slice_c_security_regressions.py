"""Slice C security regressions (main 4a9a579 audit):

- LIKE wildcard injection in containment/NCR/SQM search (search oracle:
  q=% dumped every row, q=_ pattern-matched; other searches already
  escaped via escape_like).
- Password-reset token concurrent replay: the used_at claim was not
  atomic, so two parallel resets with one token both succeeded
  (refresh rotation already claims atomically).
- Evidence tamper: inspection-photo / golden-sample / grade-reference
  downloads served bytes without the sha256 integrity check that
  IQC/NCR/gauge/COA downloads already enforce.
- storage_path traversal guard (defense in depth for object keys).
"""
import hashlib
import io
import os
import threading
import uuid
from datetime import timedelta

import pytest

from tests.conftest import PNG_1PX, auth


def _machine_part(client, tokens):
    machines = client.get("/api/v1/machines?page_size=1",
                          headers=auth(tokens, "inspector01")).json()
    parts = client.get("/api/v1/parts?page_size=1",
                       headers=auth(tokens, "inspector01")).json()
    machine = machines["data"][0]
    part = parts["data"][0]
    return machine, part, part["revisions"][0]


def test_like_wildcards_are_literal_in_containment_ncr_sqm(client, tokens):
    machine, part, revision = _machine_part(client, tokens)
    hold = client.post("/api/v1/containment",
                       headers=auth(tokens, "inspector01"), json={
                           "client_event_id": f"evt-{uuid.uuid4().hex}",
                           "machine_id": machine["id"],
                           "part_id": part["id"],
                           "part_revision_id": revision["id"],
                           "batch_lot": "LOT-SLICEC-1",
                           "qty_initial": 5, "qty_unit": "PCS",
                           "current_location": "Red Cage C1",
                           "reason": "slice c wildcard probe"})
    assert hold.status_code == 201, hold.text
    ncr = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"), json={
        "client_event_id": f"evt-{uuid.uuid4().hex}",
        "machine_id": machine["id"], "part_id": part["id"],
        "part_revision_id": revision["id"], "severity": "MINOR",
        "problem_statement": "slice c wildcard probe"})
    assert ncr.status_code == 201, ncr.text
    supplier = client.post("/api/v1/sqm/suppliers",
                           headers=auth(tokens, "qe01"), json={
                               "legal_name": "SliceC Wildcard Vendor",
                               "contact_person": "Probe",
                               "email": "probe@example.invalid",
                               "gst_or_tax_id": "27SLICE0000A1Z5"})
    assert supplier.status_code == 201, supplier.text

    for wildcard in ("%", "_", "%%%%%%%%"):
        r = client.get("/api/v1/containment", params={"q": wildcard},
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 0, (wildcard, r.text)
        r = client.get("/api/v1/ncr", params={"q": wildcard},
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 0, (wildcard, r.text)
        r = client.get("/api/v1/sqm/suppliers",
                       params={"search": wildcard},
                       headers=auth(tokens, "qe01"))
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 0, (wildcard, r.text)
        for path in ("/api/v1/sqm/grn", "/api/v1/sqm/batches",
                     "/api/v1/sqm/iqc"):
            r = client.get(path, params={"search": wildcard},
                           headers=auth(tokens, "qe01"))
            assert r.status_code == 200, r.text
            assert r.json()["total"] == 0, (path, wildcard, r.text)

    r = client.get("/api/v1/containment", params={"q": "LOT-SLICEC"},
                   headers=auth(tokens, "qe01"))
    assert r.json()["total"] == 1
    r = client.get("/api/v1/sqm/suppliers",
                   params={"search": "Wildcard Vendor"},
                   headers=auth(tokens, "qe01"))
    assert r.json()["total"] == 1


def test_password_reset_token_concurrent_replay_only_one_wins(
        client, tokens):
    from app import models
    from app.database import SessionLocal
    from app.security import hash_token
    from app.services import utcnow

    me = client.get("/api/v1/auth/me",
                    headers=auth(tokens, "inspector01")).json()
    raw = f"slicec-{uuid.uuid4().hex}-{uuid.uuid4().hex}"
    db = SessionLocal()
    try:
        db.add(models.PasswordResetToken(
            user_id=uuid.UUID(me["id"]), token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=30)))
        db.commit()
    finally:
        db.close()

    passwords = ["SliceC-Winner-Aa1!x", "SliceC-Winner-Bb2!y"]
    results = []

    def attempt(password):
        r = client.post("/api/v1/auth/reset-password", json={
            "token": raw, "new_password": password})
        results.append((password, r.status_code))

    threads = [threading.Thread(target=attempt, args=(p,))
               for p in passwords]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(code for _, code in results) == [200, 422], results
    winner = next(p for p, code in results if code == 200)
    loser = next(p for p, code in results if code == 422)
    ok = client.post("/api/v1/auth/login", json={
        "username": "inspector01", "password": winner})
    assert ok.status_code == 200, ok.text
    bad = client.post("/api/v1/auth/login", json={
        "username": "inspector01", "password": loser})
    assert bad.status_code == 401
    from tests.conftest import login
    tokens["inspector01"] = login(client, "inspector01",
                                   password=winner)


def _corrupt_stored_file(object_key):
    from app.config import get_settings
    path = os.path.join(get_settings().storage_dir, object_key)
    with open(path, "wb") as fh:
        fh.write(b"tampered-bytes-not-the-evidence")
    return path


def test_inspection_photo_tampered_bytes_not_served(client, tokens):
    from tests.test_api import _create_draft
    insp = _create_draft(client, tokens, "MLD-02")
    headers = auth(tokens, "inspector01")
    created = client.post(
        f"/api/v1/inspections/{insp['id']}/photos", headers=headers,
        json={"photo_type": "BARCODE_INTERNAL",
              "content_type": "image/png"})
    assert created.status_code == 201, created.text
    photo_id = created.json()["id"]
    up = client.post(f"/api/v1/photos/{photo_id}/upload",
                     headers=headers,
                     files={"file": ("evidence.png",
                                     io.BytesIO(PNG_1PX), "image/png")})
    assert up.status_code == 200, up.text
    ok = client.get(f"/api/v1/photos/{photo_id}/content", headers=headers)
    assert ok.status_code == 200 and ok.content == PNG_1PX

    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        photo = db.get(models.InspectionPhoto, uuid.UUID(photo_id))
        object_key = photo.object_key
    finally:
        db.close()
    _corrupt_stored_file(object_key)
    r = client.get(f"/api/v1/photos/{photo_id}/content", headers=headers)
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "PHOTO_INTEGRITY_ERROR"
    assert b"tampered" not in r.content


def test_grade_reference_photo_tampered_bytes_not_served(client, tokens):
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "qm01")).json()
    grade = grades[0]
    up = client.post(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos",
        headers=auth(tokens, "qm01"),
        files={"file": ("ref.png", io.BytesIO(PNG_1PX), "image/png")})
    assert up.status_code == 201, up.text
    photos = up.json()["reference_photos"]
    assert photos, up.text
    photo_id = photos[-1]["id"]
    ok = client.get(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{photo_id}",
        headers=auth(tokens, "inspector01"))
    assert ok.status_code == 200, ok.text

    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = db.get(models.ReferencePhoto, uuid.UUID(photo_id))
        object_key = row.object_key
    finally:
        db.close()
    _corrupt_stored_file(object_key)
    r = client.get(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{photo_id}",
        headers=auth(tokens, "inspector01"))
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "PHOTO_INTEGRITY_ERROR"
    assert b"tampered" not in r.content


def test_storage_path_rejects_traversal():
    from app.routers_master import storage_path
    for key in ("../escape.png", "a/../../escape.png",
                "/etc/passwd", "..\\escape.png"):
        with pytest.raises(ValueError):
            storage_path(key)
    from app.config import get_settings
    path = storage_path("inspections/abc/def.png")
    root = os.path.realpath(get_settings().storage_dir)
    assert os.path.realpath(path).startswith(root + os.sep)
    assert hashlib.sha256(PNG_1PX).hexdigest()
