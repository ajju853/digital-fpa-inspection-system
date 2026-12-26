"""Audit findings 4+5: API rate limiting, report caps, audit-chain
verification.

Limits are tightened per-test via monkeypatching the shared Settings
object (the same object the middleware/routers read) and buckets are
reset around every test, so production/demo defaults are untouched
and no other module inherits counts or settings.
"""
import io
import json

import pytest

from app.config import Settings, get_settings
from app.rate_limit import SlidingWindowLimiter, reset_rate_limits
from tests.conftest import auth


@pytest.fixture(autouse=True)
def _clean_buckets():
    reset_rate_limits()
    yield
    reset_rate_limits()


def set_limits(monkeypatch, **overrides):
    settings = get_settings()
    for name, value in overrides.items():
        monkeypatch.setattr(settings, name, value)
    return settings


def assert_rate_limited(resp, bucket):
    assert resp.status_code == 429, resp.text
    err = resp.json()["error"]
    assert err["code"] == "RATE_LIMITED"
    assert err["details"]["bucket"] == bucket
    assert err["details"]["retry_after_seconds"] >= 1
    assert int(resp.headers["Retry-After"]) >= 1
    assert resp.headers.get("X-Request-Id")
    return err


# ---------------- limiter unit behaviour ----------------

def test_sliding_window_expires_and_rejections_are_not_recorded():
    limiter = SlidingWindowLimiter()
    buckets = [("b", "k", 2)]
    assert limiter.acquire(buckets, 60, now=1000.0)[0]
    assert limiter.acquire(buckets, 60, now=1001.0)[0]
    ok, rejection = limiter.acquire(buckets, 60, now=1002.0)
    assert not ok and rejection["retry_after_seconds"] == 58
    # The rejection itself must not extend the window: at t=1060 the
    # first hit has expired, so exactly one slot is free.
    assert limiter.acquire(buckets, 60, now=1060.5)[0]
    assert not limiter.acquire(buckets, 60, now=1060.6)[0]
    # Disabled buckets (limit <= 0) never reject.
    assert limiter.acquire([("b", "k2", 0)], 60, now=1060.6)[0]


def test_rate_limit_and_report_cap_config_defaults_and_env():
    defaults = Settings({})
    assert defaults.rate_limit_window_seconds == 60
    assert defaults.rate_limit_global_per_user == 2400
    assert defaults.rate_limit_global_per_ip == 6000
    assert defaults.rate_limit_report_exports_per_user == 60
    assert defaults.rate_limit_bulk_import_per_user == 60
    assert defaults.report_max_rows == 5000
    assert defaults.report_max_date_range_days == 366
    assert defaults.report_max_size_bytes == 25 * 1024 * 1024
    custom = Settings({"RATE_LIMIT_GLOBAL_PER_USER": "7",
                       "REPORT_MAX_ROWS": "9",
                       "REPORT_MAX_DATE_RANGE_DAYS": "30",
                       "REPORT_MAX_SIZE_BYTES": "123"})
    assert custom.rate_limit_global_per_user == 7
    assert custom.report_max_rows == 9
    assert custom.report_max_date_range_days == 30
    assert custom.report_max_size_bytes == 123


# ---------------- global buckets ----------------

def test_global_per_user_429_and_health_exempt(client, tokens, monkeypatch):
    set_limits(monkeypatch, rate_limit_global_per_user=3,
               rate_limit_global_per_ip=100000)
    for _ in range(3):
        assert client.get("/api/v1/auth/me",
                          headers=auth(tokens, "qm01")).status_code == 200
    assert_rate_limited(
        client.get("/api/v1/auth/me", headers=auth(tokens, "qm01")),
        "global_user")
    # A different user has their own bucket.
    assert client.get("/api/v1/auth/me",
                      headers=auth(tokens, "admin")).status_code == 200
    # Health/ready are exempt even while the user bucket is exhausted.
    for _ in range(5):
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/ready").status_code == 200


def test_global_per_ip_429(client, tokens, monkeypatch):
    set_limits(monkeypatch, rate_limit_global_per_user=100000,
               rate_limit_global_per_ip=3)
    # Unauthenticated requests still consume the per-IP bucket (401s).
    for _ in range(3):
        assert client.get("/api/v1/auth/me").status_code == 401
    assert_rate_limited(client.get("/api/v1/auth/me"), "global_ip")
    # ...and the IP bucket also blocks authenticated traffic from it.
    assert_rate_limited(
        client.get("/api/v1/auth/me", headers=auth(tokens, "qm01")),
        "global_ip")


# ---------------- stricter expensive-endpoint buckets ----------------

def test_report_exports_stricter_bucket_429(client, tokens, monkeypatch):
    set_limits(monkeypatch, rate_limit_global_per_user=100000,
               rate_limit_global_per_ip=100000,
               rate_limit_report_exports_per_user=2,
               rate_limit_report_exports_per_ip=100000)
    body = {"report_code": "R7", "format": "EXCEL", "parameters": {}}
    for _ in range(2):
        r = client.post("/api/v1/reports/exports",
                        headers=auth(tokens, "qm01"), json=body)
        assert r.status_code == 201, r.text
    assert_rate_limited(
        client.post("/api/v1/reports/exports",
                    headers=auth(tokens, "qm01"), json=body),
        "report_exports_user")
    # Non-export report reads are not in the strict bucket.
    assert client.get("/api/v1/reports/exports",
                      headers=auth(tokens, "qm01")).status_code == 200


def test_bulk_import_preview_and_commit_stricter_bucket_429(
        client, tokens, monkeypatch):
    set_limits(monkeypatch, rate_limit_global_per_user=100000,
               rate_limit_global_per_ip=100000,
               rate_limit_bulk_import_per_user=2,
               rate_limit_bulk_import_per_ip=100000)
    # Attempts count whether or not the upload parses (garbage -> 422).
    for _ in range(2):
        r = client.post(
            "/api/v1/imports/machines/preview",
            headers=auth(tokens, "admin"),
            files={"file": ("bad.xlsx", io.BytesIO(b"not a workbook"),
                            "application/octet-stream")},
            data={"mode": "create_only"})
        assert r.status_code in (200, 422), r.text
    # Preview and commit share the bulk-import bucket.
    assert_rate_limited(
        client.post("/api/v1/imports/machines/commit",
                    headers=auth(tokens, "admin"),
                    json={"job_id": "00000000-0000-0000-0000-000000000001"}),
        "bulk_import_user")
    assert_rate_limited(
        client.post(
            "/api/v1/imports/machines/preview",
            headers=auth(tokens, "admin"),
            files={"file": ("bad.xlsx", io.BytesIO(b"not a workbook"),
                            "application/octet-stream")},
            data={"mode": "create_only"}),
        "bulk_import_user")


# ---------------- report caps ----------------

def _insert_inspections(count):
    import uuid as _uuid

    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        machine = db.query(models.Machine).first()
        area = db.query(models.ProductionArea).first()
        revision = db.query(models.PartRevision).first()
        if revision is None:  # seed has parts without revisions
            part = models.Part(
                part_number=f"CAP-{_uuid.uuid4().hex[:8]}",
                name="Report cap test part")
            db.add(part)
            db.flush()
            revision = models.PartRevision(part_id=part.id,
                                           revision_code="A")
            db.add(revision)
            db.flush()
        version = db.query(models.InspectionTemplateVersion).first()
        if version is None:
            template = models.InspectionTemplate(
                code=f"CAP-{_uuid.uuid4().hex[:8]}",
                name="Report cap test template")
            db.add(template)
            db.flush()
            version = models.InspectionTemplateVersion(
                template_id=template.id, version_number=1,
                status="PUBLISHED")
            db.add(version)
            db.flush()
        inspector = db.query(models.User).filter_by(
            username="inspector01").first()
        assert machine and area and revision and version and inspector
        for _ in range(count):
            db.add(models.Inspection(
                machine_id=machine.id, area_id=area.id,
                part_revision_id=revision.id,
                template_version_id=version.id,
                inspector_id=inspector.id, status="APPROVED"))
        db.commit()
    finally:
        db.close()


def test_report_row_cap_422_instead_of_silent_truncation(
        client, tokens, monkeypatch):
    _insert_inspections(3)
    set_limits(monkeypatch, report_max_rows=2)
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {}})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REPORT_ROW_LIMIT_EXCEEDED"
    assert err["details"]["limit_rows"] == 2
    # Same report under a sufficient cap succeeds with all rows.
    set_limits(monkeypatch, report_max_rows=5000)
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {}})
    assert r.status_code == 201, r.text
    assert r.json()["row_count"] >= 3


def test_report_date_range_cap_422(client, tokens, monkeypatch):
    set_limits(monkeypatch, report_max_date_range_days=366)
    r = client.post(
        "/api/v1/reports/exports", headers=auth(tokens, "qm01"),
        json={"report_code": "R7", "format": "EXCEL",
              "parameters": {"date_from": "2020-01-01",
                             "date_to": "2026-01-01"}})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REPORT_DATE_RANGE_EXCEEDED"
    assert err["details"]["limit_days"] == 366
    assert err["details"]["requested_days"] > 366
    # Inverted range is a validation error, not an empty report.
    r = client.post(
        "/api/v1/reports/exports", headers=auth(tokens, "qm01"),
        json={"report_code": "R7", "format": "EXCEL",
              "parameters": {"date_from": "2026-01-10",
                             "date_to": "2026-01-01"}})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    # A range inside the cap succeeds.
    r = client.post(
        "/api/v1/reports/exports", headers=auth(tokens, "qm01"),
        json={"report_code": "R7", "format": "EXCEL",
              "parameters": {"date_from": "2026-01-01",
                             "date_to": "2026-12-31"}})
    assert r.status_code == 201, r.text


def test_report_size_cap_422_and_no_export_left_behind(
        client, tokens, monkeypatch):
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        before = db.query(models.ReportExport).count()
    finally:
        db.close()
    set_limits(monkeypatch, report_max_size_bytes=10)
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {}})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REPORT_SIZE_LIMIT_EXCEEDED"
    assert err["details"]["limit_bytes"] == 10
    # FPA-QA-019: rejected by the size pre-check before generation,
    # so the estimate is reported instead of generated bytes.
    assert err["details"]["estimated_bytes"] > 10
    db = SessionLocal()
    try:
        assert db.query(models.ReportExport).count() == before
    finally:
        db.close()


# ---------------- audit chain verification ----------------

def _ensure_audit_rows(client, tokens):
    """Guarantee at least one real audit row (setting update audits)."""
    settings = client.get("/api/v1/settings",
                          headers=auth(tokens, "admin")).json()
    retention = next(s for s in settings if s["key"] == "retention.years")
    r = client.patch("/api/v1/settings/retention.years",
                     headers=auth(tokens, "admin"),
                     json={"value": retention["value"]})
    assert r.status_code == 200, r.text


def test_audit_verify_chain_passes_and_is_permission_gated(client, tokens):
    _ensure_audit_rows(client, tokens)
    for who in ("qm01", "admin"):  # audit:read holders only
        r = client.get("/api/v1/audit-logs/verify-chain",
                       headers=auth(tokens, who))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ok"] is True, body
        assert body["checked"] >= 1
        assert body["first_broken"] is None
        assert body["head_hash"]
    for who in ("qe01", "inspector01"):
        r = client.get("/api/v1/audit-logs/verify-chain",
                       headers=auth(tokens, who))
        assert r.status_code == 403, r.text
        assert r.json()["error"]["code"] == "FORBIDDEN"
    assert client.get("/api/v1/audit-logs/verify-chain").status_code == 401


def test_audit_verify_chain_identifies_tampered_row(client, tokens):
    from app import models
    from app.database import SessionLocal
    _ensure_audit_rows(client, tokens)
    db = SessionLocal()
    try:
        row = (db.query(models.AuditLog)
               .order_by(models.AuditLog.created_at.desc(),
                         models.AuditLog.id.desc()).first())
        row_id, original_after = row.id, row.after
        row.after = {"tampered": True}
        db.commit()
    finally:
        db.close()
    try:
        r = client.get("/api/v1/audit-logs/verify-chain",
                       headers=auth(tokens, "qm01"))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ok"] is False
        assert body["first_broken"]["id"] == str(row_id)
        assert body["first_broken"]["reason"] == "ENTRY_HASH_MISMATCH"
        assert body["first_broken"]["expected_entry_hash"] != \
            body["first_broken"]["actual_entry_hash"]
    finally:
        db = SessionLocal()
        try:
            row = db.query(models.AuditLog).filter_by(id=row_id).first()
            row.after = original_after
            db.commit()
        finally:
            db.close()
    # Restored chain verifies again.
    body = client.get("/api/v1/audit-logs/verify-chain",
                      headers=auth(tokens, "qm01")).json()
    assert body["ok"] is True, body


def test_audit_verify_chain_identifies_broken_prev_link(client, tokens):
    from app import models
    from app.database import SessionLocal
    _ensure_audit_rows(client, tokens)
    _ensure_audit_rows(client, tokens)  # at least two rows
    db = SessionLocal()
    try:
        rows = (db.query(models.AuditLog)
                .order_by(models.AuditLog.created_at.asc(),
                          models.AuditLog.id.asc()).all())
        assert len(rows) >= 2
        target = rows[-1]
        target_id, original_prev = target.id, target.prev_hash
        target.prev_hash = "0" * 64
        db.commit()
    finally:
        db.close()
    try:
        body = client.get("/api/v1/audit-logs/verify-chain",
                          headers=auth(tokens, "admin")).json()
        assert body["ok"] is False
        assert body["first_broken"]["id"] == str(target_id)
        assert body["first_broken"]["reason"] == "PREV_LINK_MISMATCH"
        assert body["first_broken"]["actual_prev_hash"] == "0" * 64
    finally:
        db = SessionLocal()
        try:
            row = db.query(models.AuditLog).filter_by(id=target_id).first()
            row.prev_hash = original_prev
            db.commit()
        finally:
            db.close()


def test_audit_verify_cli_exit_codes(client, tokens, capsys):
    from app import models
    from app.audit_verify import main
    from app.database import SessionLocal
    _ensure_audit_rows(client, tokens)
    assert main(["--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True and report["checked"] >= 1

    db = SessionLocal()
    try:
        row = (db.query(models.AuditLog)
               .order_by(models.AuditLog.created_at.desc(),
                         models.AuditLog.id.desc()).first())
        row_id, original_action = row.id, row.action
        row.action = "TAMPERED_ACTION"
        db.commit()
    finally:
        db.close()
    try:
        assert main(["--json"]) == 1
        report = json.loads(capsys.readouterr().out)
        assert report["ok"] is False
        assert report["first_broken"]["id"] == str(row_id)
    finally:
        db = SessionLocal()
        try:
            row = db.query(models.AuditLog).filter_by(id=row_id).first()
            row.action = original_action
            db.commit()
        finally:
            db.close()
    assert main([]) == 0
    assert "audit chain OK" in capsys.readouterr().out
