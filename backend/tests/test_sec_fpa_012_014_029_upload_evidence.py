"""SEC-FPA-012 / 014 / 029: upload & evidence hardening.

012 Pillow CVE-2026-137940 (no fix published): TIFF — the CVE's
    carrier format — is rejected by magic bytes before Pillow runs,
    for every declared type; ImageMath is never used.
014 EXIF/GPS stripped on every image ingest (inspection photo,
    finalize, gauge certificate image; golden/reference share the
    same sanitize helper), orientation applied, format/quality kept,
    clean files stored bit-identical.
029 Gauge certificates: PDF structural validation (not magic-only),
    versioned replacement with retained prior file and audit
    before/after sha256, idempotent identical re-upload, download
    sha256 integrity check.
"""
import hashlib
import io
import os
import uuid

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from app.config import get_settings
from app.upload_validation import (InvalidImageError, InvalidUploadError,
                                   sanitize_image_bytes, validate_pdf_bytes)
from tests.conftest import auth
from tests.test_e2e_barcode_qr_photo import _create_photo, _draft, _upload
from tests.test_gauges import _make_gauge

INSPECTOR = "inspector01"


def _jpeg_with_gps(size=(16, 12), orientation=6):
    img = Image.new("RGB", size, (200, 30, 30))
    exif = img.getexif()
    exif[271] = "TestCam"          # Make
    exif[274] = orientation        # Orientation
    gps = exif.get_ifd(0x8825)     # GPSInfo IFD
    gps[1] = "N"
    gps[2] = (18.0, 31.0, 0.0)     # latitude
    gps[3] = "E"
    gps[4] = (73.0, 51.0, 0.0)     # longitude
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, exif=exif.tobytes(),
             comment=b"secret comment")
    return buf.getvalue()


def _pdf(text="calibration certificate"):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, text)
    c.save()
    return buf.getvalue()


def _crafted_pdf(extra_catalog=b""):
    """Minimal structurally valid PDF; extra_catalog goes into the
    catalog dictionary (e.g. an OpenAction) with correct xref."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R " + extra_catalog + b" >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref))
    return bytes(out)


# ---------------- SEC-FPA-012 ----------------
def test_tiff_rejected_before_pillow_for_every_declared_type():
    buf = io.BytesIO()
    Image.new("I", (4, 4), -2147483648).save(buf, "TIFF")  # INT32_MIN
    tiff = buf.getvalue()
    for declared in ("image/jpeg", "image/png", "image/webp",
                     "image/tiff"):
        with pytest.raises(InvalidImageError):
            sanitize_image_bytes(tiff, declared)


def test_no_imagemath_usage_in_service():
    app_dir = os.path.join(os.path.dirname(__file__), "..", "app")
    for root, _dirs, files in os.walk(app_dir):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(root, name)) as fh:
                    assert "ImageMath" not in fh.read() or \
                        "upload_validation" in name, name


# ---------------- SEC-FPA-014: unit ----------------
def test_jpeg_exif_gps_comment_stripped_orientation_applied():
    out = sanitize_image_bytes(_jpeg_with_gps(), "image/jpeg")
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG"
    assert img.size == (12, 16)  # orientation 6 applied to pixels
    assert dict(img.getexif()) == {}
    assert not img.getexif().get_ifd(0x8825)
    assert b"TestCam" not in out and b"secret comment" not in out


def test_png_text_chunk_stripped_pixels_lossless():
    img = Image.new("RGBA", (8, 8), (0, 255, 0, 128))
    info = PngInfo()
    info.add_text("GPS", "18.52,73.85")
    buf = io.BytesIO()
    img.save(buf, "PNG", pnginfo=info)
    out = sanitize_image_bytes(buf.getvalue(), "image/png")
    clean = Image.open(io.BytesIO(out))
    assert clean.format == "PNG" and clean.info == {}
    assert clean.getpixel((0, 0)) == (0, 255, 0, 128)
    assert b"18.52" not in out


def test_webp_exif_stripped_lossless_kept():
    img = Image.new("RGB", (10, 10), (0, 0, 255))
    exif = img.getexif()
    exif[271] = "TestCam"
    buf = io.BytesIO()
    img.save(buf, "WEBP", lossless=True, exif=exif.tobytes())
    out = sanitize_image_bytes(buf.getvalue(), "image/webp")
    assert b"EXIF" not in out and b"TestCam" not in out
    assert Image.open(io.BytesIO(out)).getpixel((0, 0)) == (0, 0, 255)


def test_clean_image_stored_bit_identical_and_polyglot_trimmed():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buf, "JPEG", quality=90)
    clean = buf.getvalue()
    assert sanitize_image_bytes(clean, "image/jpeg") == clean
    assert sanitize_image_bytes(clean + b"<script>x</script>",
                                "image/jpeg") == clean


# ---------------- SEC-FPA-014: API ingest ----------------
def test_photo_upload_strips_exif_and_retry_stays_idempotent(client, tokens):
    insp = _draft(client, tokens)
    pid = _create_photo(client, tokens, insp["id"],
                        content_type="image/jpeg").json()["id"]
    raw = _jpeg_with_gps()
    up = _upload(client, tokens, pid, raw, "image/jpeg", "evidence.jpg")
    assert up.status_code == 200, up.text
    content = client.get(f"/api/v1/photos/{pid}/content",
                         headers=auth(tokens, INSPECTOR))
    assert content.status_code == 200
    img = Image.open(io.BytesIO(content.content))
    assert dict(img.getexif()) == {} and img.size == (12, 16)
    assert up.json()["sha256"] == \
        hashlib.sha256(content.content).hexdigest()
    assert up.json()["sha256"] != hashlib.sha256(raw).hexdigest()
    # Identical original retry: idempotent, not a 409, not quarantined.
    retry = _upload(client, tokens, pid, raw, "image/jpeg", "evidence.jpg")
    assert retry.status_code == 200, retry.text
    assert retry.json()["sha256"] == up.json()["sha256"]


def test_finalize_strips_exif_from_stored_bytes(client, tokens):
    insp = _draft(client, tokens)
    pid = _create_photo(client, tokens, insp["id"],
                        content_type="image/jpeg").json()["id"]
    path = os.path.join(get_settings().storage_dir, "inspections",
                        insp["id"], f"{pid}.jpg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(_jpeg_with_gps())
    r = client.post(f"/api/v1/photos/{pid}/finalize",
                    headers=auth(tokens, INSPECTOR))
    assert r.status_code == 200, r.text
    assert r.json()["upload_status"] == "READY"
    with open(path, "rb") as fh:
        stored = fh.read()
    assert dict(Image.open(io.BytesIO(stored)).getexif()) == {}
    assert r.json()["sha256"] == hashlib.sha256(stored).hexdigest()


# ---------------- SEC-FPA-029: PDF validation ----------------
def test_pdf_structural_validation():
    validate_pdf_bytes(_pdf())
    validate_pdf_bytes(_crafted_pdf())
    for bad in (b"%PDF-1.4\n% magic only, no trailer\n",
                _pdf() + b"trailing junk",
                _crafted_pdf(b"/OpenAction << /S /JavaScript "
                             b"/JS (app.alert()) >>"),
                _crafted_pdf(b"/AA << /O << /S /Launch >> >>")):
        with pytest.raises(InvalidUploadError):
            validate_pdf_bytes(bad)


def _cert_url(client, tokens):
    gauge = _make_gauge(client, tokens)
    record = client.get(f"/api/v1/gauges/{gauge['id']}/calibrations",
                        headers=auth(tokens, "qm01")).json()[0]
    return gauge, record, (f"/api/v1/gauges/{gauge['id']}"
                           f"/calibrations/{record['id']}/certificate")


def test_certificate_magic_only_pdf_rejected_via_api(client, tokens):
    _gauge, _record, url = _cert_url(client, tokens)
    r = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.pdf", io.BytesIO(b"%PDF-1.4\n% fake\n"),
                 "application/pdf")})
    assert r.status_code == 422, r.text


def test_certificate_versioned_replacement_audit_hashes(client, tokens):
    gauge, record, url = _cert_url(client, tokens)
    pdf1, pdf2 = _pdf("certificate v1"), _pdf("certificate v2 corrected")
    r1 = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.pdf", io.BytesIO(pdf1), "application/pdf")})
    assert r1.status_code == 200, r1.text
    cert1 = r1.json()["certificate"]
    assert cert1["version"] == 1
    assert cert1["sha256"] == hashlib.sha256(pdf1).hexdigest()

    # Identical re-upload: idempotent, still version 1.
    again = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.pdf", io.BytesIO(pdf1), "application/pdf")})
    assert again.json()["certificate"]["version"] == 1

    r2 = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.pdf", io.BytesIO(pdf2), "application/pdf")})
    assert r2.status_code == 200, r2.text
    cert2 = r2.json()["certificate"]
    assert cert2["version"] == 2
    assert cert2["sha256"] == hashlib.sha256(pdf2).hexdigest()
    # Gauges No/Yes/Yes/Yes: Inspector operational select only --
    # calibration certificates are manage-side documents.
    assert client.get(url, headers=auth(tokens, INSPECTOR)).status_code == 403
    download = client.get(url, headers=auth(tokens, "qm01"))
    assert download.content == pdf2

    # Audit carries before/after sha256 + version; prior file retained.
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        rows = (db.query(models.AuditLog)
                .filter_by(entity_type="gauge",
                           entity_id=uuid.UUID(gauge["id"]))
                .order_by(models.AuditLog.created_at).all())
        replaced = [r for r in rows
                    if r.action == "GAUGE_CERTIFICATE_REPLACED"]
        assert len(replaced) == 1
        entry = replaced[0]
        assert entry.before["version"] == 1
        assert entry.before["sha256"] == cert1["sha256"]
        assert entry.after["version"] == 2
        assert entry.after["sha256"] == cert2["sha256"]
        old_path = os.path.join(get_settings().storage_dir,
                                entry.before["object_key"])
        assert os.path.exists(old_path)  # retained, not deleted
        with open(old_path, "rb") as fh:
            assert fh.read() == pdf1
    finally:
        db.close()


def test_certificate_image_exif_stripped_and_tamper_detected(client, tokens):
    _gauge, _record, url = _cert_url(client, tokens)
    r = client.post(url, headers=auth(tokens, "qm01"), files={
        "file": ("cert.jpg", io.BytesIO(_jpeg_with_gps(orientation=1)),
                 "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["certificate"]["version"] == 1
    download = client.get(url, headers=auth(tokens, "qm01"))
    assert dict(Image.open(io.BytesIO(download.content)).getexif()) == {}

    # Tamper with the stored file: download must fail closed.
    from app.database import SessionLocal
    from app.gauge_models import GaugeCalibrationRecord
    db = SessionLocal()
    try:
        record = db.query(GaugeCalibrationRecord).filter_by(
            id=uuid.UUID(_record["id"])).first()
        path = os.path.join(get_settings().storage_dir,
                            record.certificate_object_key)
    finally:
        db.close()
    with open(path, "ab") as fh:
        fh.write(b"tampered")
    r = client.get(url, headers=auth(tokens, "qm01"))
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "CERTIFICATE_INTEGRITY_ERROR"
