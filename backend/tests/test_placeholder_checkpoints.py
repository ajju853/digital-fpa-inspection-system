"""Audit finding 3: placeholder checkpoints must never be presented as
approved quality criteria.

- Production seed: 20 placeholders disabled + not required.
- Startup/re-seed never re-enables/re-requires a disabled placeholder.
- Demo seed: enabled+required, labelled DEMO/UNAPPROVED/[QE TO CONFIGURE].
- Production approval (manual + auto) blocked on placeholder criteria;
  demo submit/approve flow still works.
"""
import os
import tempfile

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models
from app.database import Base
from app.seed import seed
from app.services import calculate_status, checkpoint_is_configured
from tests.conftest import auth
from tests.test_api import _complete_and_submit, _create_draft

BARCODES = [{"barcode_type": t, "normalized_value": f"BC-{t}",
             "validation_status": "VALID"}
            for t in ("INTERNAL", "EXTERNAL", "BIN_CARD")]
CONFIGURED_RULES = {
    "ng_policy": "REJECT",
    "grade_policy": {"A": "PASS", "B": "REVIEW", "C": "REJECT"},
    "barcode_policy": {"invalid_format": "BLOCK", "duplicate": "WARN"},
    "required_photo_policy": "BLOCK", "rules_configured": True}


def _isolated_db():
    tmp = tempfile.mkdtemp(prefix="fpa-placeholder-")
    engine = create_engine(f"sqlite:///{tmp}/isolated.db")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def _global_checkpoints(db):
    template = (db.query(models.InspectionTemplate)
                .filter_by(code="GLOBAL-FPA").first())
    assert template is not None
    published = (db.query(models.InspectionTemplateVersion)
                 .filter_by(template_id=template.id, status="PUBLISHED")
                 .first())
    assert published is not None
    return sorted(published.checkpoint_versions, key=lambda cv: cv.sort_order)


def test_production_seed_placeholders_disabled_not_required(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    # Even the demo signals must not enable placeholders in production.
    monkeypatch.setenv("SEED_DEMO_USERS", "1")
    db = _isolated_db()
    try:
        # FPA-QA-002: demo users are refused outright in production...
        import pytest
        with pytest.raises(RuntimeError, match="demo users in production"):
            seed(db, demo_users=True, demo_placeholders=True)
        # ...and the placeholder signal alone never enables them either.
        seed(db, demo_users=False, demo_placeholders=True)
        cvs = _global_checkpoints(db)
        assert len(cvs) == 20
        assert all(not cv.is_enabled for cv in cvs)
        assert all(not cv.is_required for cv in cvs)
        assert all("[QE TO CONFIGURE]" in cv.label for cv in cvs)
        assert all(cv.config.get("placeholder") is True
                   and cv.config.get("approved") is False for cv in cvs)
    finally:
        db.close()


def test_nonproduction_seed_without_demo_also_disabled(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("SEED_DEMO_USERS", raising=False)
    db = _isolated_db()
    try:
        seed(db)
        cvs = _global_checkpoints(db)
        assert len(cvs) == 20
        assert all(not cv.is_enabled and not cv.is_required for cv in cvs)
    finally:
        db.close()


def test_demo_seed_labelled_demo_unapproved_and_enabled(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SEED_DEMO_USERS", "1")
    db = _isolated_db()
    try:
        seed(db)
        cvs = _global_checkpoints(db)
        assert len(cvs) == 20
        assert all(cv.is_enabled and cv.is_required for cv in cvs)
        assert all(cv.label.startswith("DEMO Checkpoint ") for cv in cvs)
        assert all("[UNAPPROVED]" in cv.label
                   and "[QE TO CONFIGURE]" in cv.label for cv in cvs)
        assert all(cv.config.get("placeholder") is True
                   and cv.config.get("approved") is False
                   and cv.config.get("demo") is True for cv in cvs)
    finally:
        db.close()


def test_reseed_never_reenables_disabled_placeholder_template(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SEED_DEMO_USERS", "1")
    db = _isolated_db()
    try:
        seed(db)  # demo: enabled+required
        # QE/admin disables + un-requires the whole placeholder template.
        for cv in _global_checkpoints(db):
            cv.is_enabled = False
            cv.is_required = False
        db.commit()
        seed(db)  # startup re-seed in demo mode
        seed(db, demo_users=True, demo_placeholders=True)
        cvs = _global_checkpoints(db)
        assert all(not cv.is_enabled and not cv.is_required for cv in cvs)
    finally:
        db.close()


def test_production_reseed_disables_legacy_enabled_placeholders(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SEED_DEMO_USERS", "1")
    db = _isolated_db()
    try:
        seed(db)  # legacy/demo DB: placeholders enabled+required
        assert all(cv.is_enabled for cv in _global_checkpoints(db))
        # Same DB now started in production: safety ratchet disables them.
        # (Demo-user signal off, as production startup requires; the
        # operator must also deactivate the known-password demo
        # accounts — production seed fails closed while any is active
        # with must_change_password still pending.)
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.delenv("SEED_DEMO_USERS", raising=False)
        for u in db.query(models.User).all():
            u.is_active = False
        db.commit()
        seed(db)
        cvs = _global_checkpoints(db)
        assert all(not cv.is_enabled and not cv.is_required for cv in cvs)
        # QE-configured rows are never touched by the ratchet.
        cvs[0].label = "Surface finish visual"
        cvs[0].is_enabled = True
        cvs[0].is_required = True
        db.commit()
        seed(db)
        cvs = _global_checkpoints(db)
        assert cvs[0].is_enabled and cvs[0].is_required
        assert all(not cv.is_enabled for cv in cvs[1:])
    finally:
        db.close()


def test_placeholder_never_auto_approvable_even_with_configured_rules():
    # Seeded ng_values=["NG"] must not make a placeholder "configured".
    snap = {"label": "Checkpoint CP-01 [QE TO CONFIGURE]",
            "is_enabled": True, "is_required": True,
            "result_type": "PASS_FAIL", "ng_values": ["NG"], "config": {}}
    assert checkpoint_is_configured(snap) is False
    assert checkpoint_is_configured(
        snap, allow_unapproved_demo=True) is False
    result = calculate_status(
        [{"code": "CP-01", "snapshot": snap, "result_value": "OK",
          "numeric_value": None}],
        BARCODES, "A", dict(CONFIGURED_RULES))
    assert result["status"] == "UNDER_REVIEW"
    # No enabled configured checkpoint at all also never auto-approves.
    disabled = dict(snap, is_enabled=False, is_required=False)
    result = calculate_status(
        [{"code": "CP-01", "snapshot": disabled, "result_value": None,
          "numeric_value": None}],
        BARCODES, "A", dict(CONFIGURED_RULES))
    assert result["status"] == "UNDER_REVIEW"


def test_production_approval_blocked_demo_approval_works(
        client, tokens, monkeypatch):
    insp = _create_draft(client, tokens, "MLD-11")
    # Demo seed (test env): placeholders enabled, clearly DEMO/UNAPPROVED.
    assert len(insp["checkpoints"]) == 20
    assert all(c["is_enabled"] and c["is_required"]
               for c in insp["checkpoints"])
    assert all("DEMO" in c["label"] and "UNAPPROVED" in c["label"]
               and "QE TO CONFIGURE" in c["label"]
               for c in insp["checkpoints"])
    submitted = _complete_and_submit(client, tokens, insp)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "UNDER_REVIEW"  # no auto-approve

    # Production mode: manual APPROVE on placeholder criteria is blocked.
    monkeypatch.setenv("APP_ENV", "production")
    blocked = client.post(
        f"/api/v1/inspections/{insp['id']}/reviews",
        headers=auth(tokens, "qe01"),
        json={"action": "APPROVE", "comment": "looks fine"})
    assert blocked.status_code == 422, blocked.text
    assert blocked.json()["error"]["code"] == \
        "UNAPPROVED_PLACEHOLDER_CHECKPOINTS"
    assert len(blocked.json()["error"]["details"]
               ["placeholder_checkpoints"]) == 20
    detail = client.get(f"/api/v1/inspections/{insp['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert detail["status"] == "UNDER_REVIEW"

    # Back in demo mode the approve gate works as before.
    monkeypatch.setenv("APP_ENV", "development")
    approved = client.post(
        f"/api/v1/inspections/{insp['id']}/reviews",
        headers=auth(tokens, "qe01"),
        json={"action": "APPROVE", "comment": "demo verified"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["to_status"] == "APPROVED"


def test_production_publish_of_placeholder_version_blocked(
        client, tokens, monkeypatch):
    import uuid
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": f"PH-{uuid.uuid4().hex[:8]}", "name": "PH Part",
        "revision_code": "A"}).json()
    template = client.post("/api/v1/inspection-templates",
                           headers=auth(tokens, "qm01"), json={
                               "code": f"PH-TPL-{uuid.uuid4().hex[:6]}",
                               "name": "Placeholder template",
                               "part_id": part["id"]}).json()
    version = client.post(
        f"/api/v1/inspection-templates/{template['id']}/versions",
        headers=auth(tokens, "qm01")).json()
    checkpoints = client.get("/api/v1/checkpoints",
                             headers=auth(tokens, "qe01")).json()
    items = [{"checkpoint_id": cp["id"],
              "label": f"Checkpoint {cp['code']} [QE TO CONFIGURE]",
              "result_type": "PASS_FAIL", "is_required": True,
              "is_enabled": True, "sort_order": i + 1,
              "ng_values": ["NG"], "config": {}}
             for i, cp in enumerate(
                 sorted(checkpoints, key=lambda c: c["code"]))]
    assert client.put(
        f"/api/v1/template-versions/{version['id']}/checkpoints",
        headers=auth(tokens, "qm01"),
        json={"checkpoints": items}).status_code == 200

    monkeypatch.setenv("APP_ENV", "production")
    blocked = client.post(
        f"/api/v1/template-versions/{version['id']}/publish",
        headers=auth(tokens, "qm01"))
    assert blocked.status_code == 422, blocked.text
    assert blocked.json()["error"]["code"] == \
        "UNAPPROVED_PLACEHOLDER_CHECKPOINTS"
    assert os.environ["APP_ENV"] == "production"
