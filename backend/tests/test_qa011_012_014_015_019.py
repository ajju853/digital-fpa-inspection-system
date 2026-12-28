"""Regression tests: FPA-QA-011/012/014/015/019 (all LOW).

011 upload validation (magic vs declared type, decode-verify, zip caps)
012 lockfile reproducibility (no npm fallback, exact base tags, docs)
014 alembic index drift (model representation matches migrations)
015 documented migration command carries PYTHONPATH=.
019 report caps pre-checked (range incl. lone date_to / R10 month /
    no window, row count, estimated size before generation)
"""
import io
import os
import re
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from app import bulk_import
from app.bulk_import import parse_upload
from app.config import get_settings
from app.deps import ApiError
from app.upload_validation import InvalidImageError, validate_image_bytes
from tests.conftest import PNG_1PX, auth
from tests.test_api import _create_draft

REPO = os.path.join(os.path.dirname(__file__), "..", "..")


def _img(fmt):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(buf, fmt)
    return buf.getvalue()


JPEG = _img("JPEG")
WEBP = _img("WEBP")
# Header-only / corrupt payloads that magic-byte checks alone accepted.
PNG_HEADER_ONLY = PNG_1PX[:33]  # signature + IHDR, no image data
JPEG_HEADER_ONLY = b"\xff\xd8\xff\xe0" + b"\x00" * 32 + b"\xff\xd9"


# ---------------- FPA-QA-011: image validation unit ----------------
def test_validate_image_accepts_real_images_of_declared_type():
    validate_image_bytes(PNG_1PX, "image/png")
    validate_image_bytes(JPEG, "image/jpeg")
    validate_image_bytes(WEBP, "image/webp")


@pytest.mark.parametrize("content,declared", [
    (PNG_1PX, "image/jpeg"),   # the reported bug: PNG declared JPEG
    (JPEG, "image/png"),
    (WEBP, "image/png"),
    (PNG_1PX, "image/webp"),
    (PNG_HEADER_ONLY, "image/png"),    # corrupt: magic ok, no decode
    (JPEG_HEADER_ONLY, "image/jpeg"),  # corrupt: magic ok, no decode
    (PNG_1PX[:40], "image/png"),       # truncated mid-stream
    (b"", "image/png"),
    (b"not an image", "image/png"),
])
def test_validate_image_rejects_mismatch_and_corrupt(content, declared):
    with pytest.raises(InvalidImageError):
        validate_image_bytes(content, declared)


def test_validate_image_pixel_cap(monkeypatch):
    monkeypatch.setattr("app.upload_validation.MAX_IMAGE_PIXELS", 0)
    with pytest.raises(InvalidImageError):
        validate_image_bytes(PNG_1PX, "image/png")


# ---------------- FPA-QA-011: upload routes ----------------
def _photo(client, tokens, insp_id, declared):
    r = client.post(f"/api/v1/inspections/{insp_id}/photos",
                    headers=auth(tokens, "inspector01"),
                    json={"photo_type": "SURFACE", "content_type": declared})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client, tokens, photo_id, data, ctype, name="evidence.bin"):
    return client.post(f"/api/v1/photos/{photo_id}/upload",
                       headers=auth(tokens, "inspector01"),
                       files={"file": (name, io.BytesIO(data), ctype)})


def test_photo_png_declared_jpeg_rejected_not_ready(client, tokens):
    insp = _create_draft(client, tokens, "MLD-04")
    pid = _photo(client, tokens, insp["id"], "image/jpeg")
    r = _upload(client, tokens, pid, PNG_1PX, "image/jpeg", "evidence.jpg")
    assert r.status_code == 422, r.text
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "inspector01")).json()
    photo = next(p for p in detail["photos"] if p["id"] == pid)
    assert photo["upload_status"] == "QUARANTINED"


def test_photo_upload_type_must_match_photo_record(client, tokens):
    insp = _create_draft(client, tokens, "MLD-05")
    pid = _photo(client, tokens, insp["id"], "image/png")
    # Real JPEG, honestly declared as JPEG, but the record says PNG
    # (object key + served type come from the record): reject.
    r = _upload(client, tokens, pid, JPEG, "image/jpeg", "evidence.jpg")
    assert r.status_code == 422, r.text


def test_photo_corrupt_header_only_rejected_not_ready(client, tokens):
    insp = _create_draft(client, tokens, "MLD-06")
    pid = _photo(client, tokens, insp["id"], "image/png")
    r = _upload(client, tokens, pid, PNG_HEADER_ONLY, "image/png", "e.png")
    assert r.status_code == 422, r.text
    content = client.get(f"/api/v1/photos/{pid}/content",
                         headers=auth(tokens, "inspector01"))
    assert content.status_code == 404  # never became READY evidence


def test_reference_photo_png_declared_jpeg_rejected(client, tokens):
    grades = client.get("/api/v1/surface-grades",
                        headers=auth(tokens, "qe01")).json()
    r = client.post(
        f"/api/v1/surface-grades/{grades[0]['id']}/reference-photos",
        headers=auth(tokens, "qm01"),  # grades:manage QM-only
        files={"file": ("ref.jpg", io.BytesIO(PNG_1PX), "image/jpeg")})
    assert r.status_code == 422, r.text


# ---------------- FPA-QA-011: bulk-import zip caps ----------------
def _zip_bytes(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def test_bulk_zip_entry_cap():
    content = _zip_bytes([(f"xl/part{i}.xml", b"<x/>")
                          for i in range(bulk_import.MAX_ZIP_ENTRIES + 1)])
    with pytest.raises(ApiError) as exc:
        parse_upload("parts", "import.xlsx", content)
    assert exc.value.status_code == 422
    assert "too many zip entries" in exc.value.message


def test_bulk_zip_uncompressed_cap(monkeypatch):
    monkeypatch.setattr(bulk_import, "MAX_ZIP_UNCOMPRESSED_BYTES", 1024)
    monkeypatch.setattr(bulk_import, "MAX_ZIP_COMPRESSION_RATIO", 10 ** 9)
    content = _zip_bytes([("xl/worksheets/sheet1.xml", b"A" * 4096)])
    with pytest.raises(ApiError) as exc:
        parse_upload("parts", "import.xlsx", content)
    assert "uncompressed size" in exc.value.message


def test_bulk_zip_compression_ratio_cap():
    # 2 MB of zeros deflates to ~2 KB: ratio ~1000:1, a zip bomb shape
    # well under the 5 MB file cap.
    content = _zip_bytes([("xl/worksheets/sheet1.xml", b"\x00" * 2_000_000)])
    assert len(content) < bulk_import.MAX_FILE_BYTES
    with pytest.raises(ApiError) as exc:
        parse_upload("parts", "import.xlsx", content)
    assert "compression ratio" in exc.value.message


def test_bulk_valid_template_still_parses():
    content = bulk_import.build_template(None, "parts")
    rows = parse_upload("parts", "import.xlsx", content)
    assert isinstance(rows, list) and rows  # DEMO example row present


# ---------------- FPA-QA-014: model/migration index alignment ----------------
def test_unique_index_representation_matches_migrations():
    from sqlalchemy import UniqueConstraint

    from app.bulk_import_models import MachineDetails, PartDetails
    from app.gauge_models import Gauge
    for model, column, index_name in (
            (Gauge, "code", "ix_gauges_code"),
            (MachineDetails, "machine_id", "ix_machine_details_machine_id"),
            (PartDetails, "part_id", "ix_part_details_part_id")):
        table = model.__table__
        index = next(i for i in table.indexes if i.name == index_name)
        # Migrations created a plain index + a unique constraint;
        # a UNIQUE index here is what made `alembic check` drift.
        assert index.unique is False, index_name
        assert any(isinstance(c, UniqueConstraint)
                   and [col.name for col in c.columns] == [column]
                   for c in table.constraints), (model, column)


# ---------------- FPA-QA-015: documented migration command ----------------
def test_migration_command_documented_with_pythonpath():
    readme = open(os.path.join(REPO, "README.md")).read()
    assert "PYTHONPATH=. .venv/bin/alembic upgrade head" in readme
    assert "\n.venv/bin/alembic upgrade head" not in readme
    from app.schema_guard import _UPGRADE_HINT
    assert "cd backend && PYTHONPATH=. alembic upgrade head" in _UPGRADE_HINT


# ---------------- FPA-QA-012: reproducibility ----------------
def test_no_npm_install_fallback_and_exact_base_tags():
    web_docker = open(os.path.join(REPO, "web", "Dockerfile")).read()
    backend_docker = open(os.path.join(REPO, "backend", "Dockerfile")).read()
    ci = open(os.path.join(REPO, ".github", "workflows", "ci.yml")).read()
    compose = open(os.path.join(REPO, "docker-compose.yml")).read()
    for text in (web_docker, ci):
        assert "npm ci ||" not in text
        assert "npm ci" in text
    # Exact version tags (x.y.z; postgres publishes x.y), not
    # mutable major/minor-only tags like node:22-alpine.
    for text in (web_docker, backend_docker, compose):
        for ref in re.findall(r"(?m)^(?:FROM|    image:)\s+(\S+)", text):
            assert re.search(r":\d+\.\d+(\.\d+)?[-@]", ref), ref
    audit = open(os.path.join(REPO, "docs", "DEPENDENCY-AUDIT.md")).read()
    assert "FPA-QA-012" in audit
    assert "digest" in audit and "hash" in audit  # honest limitations


# ---------------- FPA-QA-019: report cap pre-checks ----------------
def _set_caps(monkeypatch, **overrides):
    settings = get_settings()
    for name, value in overrides.items():
        monkeypatch.setattr(settings, name, value)


def _insert_inspection_at(created_at):
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        machine = db.query(models.Machine).first()
        area = db.query(models.ProductionArea).first()
        revision = db.query(models.PartRevision).first()
        if revision is None:
            part = models.Part(part_number=f"QA019-{uuid.uuid4().hex[:8]}",
                               name="QA019 part")
            db.add(part)
            db.flush()
            revision = models.PartRevision(part_id=part.id,
                                           revision_code="A")
            db.add(revision)
            db.flush()
        version = db.query(models.InspectionTemplateVersion).first()
        if version is None:
            template = models.InspectionTemplate(
                code=f"QA019-{uuid.uuid4().hex[:8]}", name="QA019 template")
            db.add(template)
            db.flush()
            version = models.InspectionTemplateVersion(
                template_id=template.id, version_number=1,
                status="PUBLISHED")
            db.add(version)
            db.flush()
        inspector = db.query(models.User).filter_by(
            username="inspector01").first()
        db.add(models.Inspection(
            machine_id=machine.id, area_id=area.id,
            part_revision_id=revision.id, template_version_id=version.id,
            inspector_id=inspector.id, status="APPROVED",
            created_at=created_at))
        db.commit()
    finally:
        db.close()


def _export(client, tokens, code="R7", params=None, fmt="EXCEL"):
    return client.post("/api/v1/reports/exports",
                       headers=auth(tokens, "qm01"),
                       json={"report_code": code, "format": fmt,
                             "parameters": params or {}})


def test_report_lone_date_to_and_no_window_range_cap(client, tokens,
                                                     monkeypatch):
    now = datetime.now(timezone.utc)
    _insert_inspection_at(now - timedelta(days=60))
    _insert_inspection_at(now)
    _set_caps(monkeypatch, report_max_date_range_days=7)
    # Tomorrow (UTC) so the IST-day date_to bound includes both rows
    # regardless of the time of day the suite runs.
    today = (now + timedelta(days=1)).date().isoformat()
    # Lone date_to used to bypass the range cap entirely.
    r = _export(client, tokens, params={"date_to": today})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "REPORT_DATE_RANGE_EXCEEDED"
    # No window at all likewise.
    r = _export(client, tokens)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "REPORT_DATE_RANGE_EXCEEDED"
    # A window inside the cap still works.
    r = _export(client, tokens, params={
        "date_from": (now - timedelta(days=1)).date().isoformat(),
        "date_to": today})
    assert r.status_code == 201, r.text


def test_report_r10_month_range_cap(client, tokens, monkeypatch):
    _set_caps(monkeypatch, report_max_date_range_days=7)
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    r = _export(client, tokens, code="R10", params={"month": month})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REPORT_DATE_RANGE_EXCEEDED"
    assert err["details"]["requested_days"] >= 28  # a whole month


def test_report_row_count_precheck(client, tokens, monkeypatch):
    _insert_inspection_at(datetime.now(timezone.utc))
    _insert_inspection_at(datetime.now(timezone.utc))
    _set_caps(monkeypatch, report_max_rows=1)
    r = _export(client, tokens)
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REPORT_ROW_LIMIT_EXCEEDED"
    assert err["details"]["matching_rows"] >= 2


def test_report_size_precheck_before_generation(client, tokens, monkeypatch):
    from app import models, reports
    from app.database import SessionLocal

    def boom(*args, **kwargs):
        raise AssertionError("build_excel must not run when the size "
                             "pre-check rejects the report")
    monkeypatch.setattr(reports, "build_excel", boom)
    _set_caps(monkeypatch, report_max_size_bytes=100)
    db = SessionLocal()
    try:
        before = db.query(models.ReportExport).count()
    finally:
        db.close()
    r = _export(client, tokens)
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REPORT_SIZE_LIMIT_EXCEEDED"
    assert err["details"]["estimated_bytes"] > 100
    db = SessionLocal()
    try:
        assert db.query(models.ReportExport).count() == before
    finally:
        db.close()
