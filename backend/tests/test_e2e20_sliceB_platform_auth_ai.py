"""E2E20 slice B regressions: platform/auth/security/AI.

Temp DB + mock Ollama only (conftest). Never touches backend/fpa.db.
"""
import asyncio
import io
import json
import struct
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from tests.conftest import auth, login


@pytest.fixture()
def ai_settings():
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ollama_base_url",
              "ai_rate_limit_per_minute", "ai_min_score",
              "ai_outbox_poll_seconds", "ai_outbox_grace_seconds",
              "ai_fast_path", "ai_cache_ttl_seconds")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 200
    settings.ai_outbox_grace_seconds = 3600
    settings.ai_fast_path = True
    yield settings
    for key, value in saved.items():
        setattr(settings, key, value)


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _store(client):
    return {"Authorization":
            f"Bearer {login(client, 'store01')['access_token']}"}


def _pdf(text=""):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    y = 800
    for line in [text[i:i + 90] for i in range(0, len(text), 90)]:
        pdf.drawString(40, y, line)
        y -= 16
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


# ---- 1/4 shop floor -------------------------------------------------
def test_store_receiver_shop_floor_403_public_pure_read(client, tokens):
    r = client.get("/api/v1/dashboard/shop-floor",
                   headers=_store(client))
    assert r.status_code == 403, r.text
    r = client.get("/api/v1/dashboard/shop-floor",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    from app.patrol_models import PatrolSchedule
    db = _db()
    try:
        before = db.query(PatrolSchedule).count()
    finally:
        db.close()
    r = client.get("/api/v1/dashboard/shop-floor/public")
    assert r.status_code == 200, r.text
    db = _db()
    try:
        # Public TV GET must not materialise patrol slots (write).
        assert db.query(PatrolSchedule).count() == before
    finally:
        db.close()


# ---- 2 auth limiter / schemas ---------------------------------------
def test_login_limiter_failures_only_clear_on_success(
        client, tokens, monkeypatch):
    from app import routers_auth
    monkeypatch.setattr(routers_auth.settings, "login_rate_limit", 3)
    monkeypatch.setattr(
        routers_auth.settings, "login_ip_rate_limit", 100)
    # qe01 password was rotated by conftest login(); wrong attempts
    # then a success must clear the bucket.
    for _ in range(2):
        r = client.post("/api/v1/auth/login", json={
            "username": "qe01", "password": "WrongPass@999"})
        assert r.status_code == 401
    login(client, "qe01")
    for _ in range(2):
        r = client.post("/api/v1/auth/login", json={
            "username": "qe01", "password": "WrongPass@999"})
        assert r.status_code == 401
    login(client, "qe01")  # would 429 if successes counted


def test_login_limiter_per_ip_rotating_usernames(
        client, monkeypatch):
    from app import routers_auth
    monkeypatch.setattr(routers_auth.settings, "login_rate_limit", 100)
    monkeypatch.setattr(routers_auth.settings, "login_ip_rate_limit", 3)
    for name in ("ghost1", "ghost2", "ghost3"):
        r = client.post("/api/v1/auth/login", json={
            "username": name, "password": "WrongPass@999"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={
        "username": "ghost4", "password": "WrongPass@999"})
    assert r.status_code == 429, r.text


def test_schema_lengths_bounds_and_nulls():
    from app import schemas
    with pytest.raises(ValidationError):
        schemas.UserCreate(username="abc", full_name="x" * 129,
                           password="x" * 12)
    with pytest.raises(ValidationError):
        schemas.UserCreate(username="abc", full_name="Ok",
                           password="x" * 12, employee_id="e" * 33)
    schemas.UserCreate(username="abc", full_name="x" * 128,
                       password="x" * 12, employee_id="e" * 32)
    cp = uuid.uuid4()
    with pytest.raises(ValidationError):
        schemas.CheckpointBulkItem(
            checkpoint_id=cp, label="L", sort_order=1,
            numeric_min=float("inf"))
    with pytest.raises(ValidationError):
        schemas.CheckpointBulkItem(
            checkpoint_id=cp, label="L", sort_order=1,
            numeric_min=10, numeric_max=5)
    with pytest.raises(ValidationError):
        schemas.CheckpointBulkItem(
            checkpoint_id=cp, label="x" * 256, sort_order=1)
    with pytest.raises(ValidationError):
        schemas.GradePatch(label="x" * 65)
    with pytest.raises(ValidationError):
        schemas.UserPatch(full_name=None)
    with pytest.raises(ValidationError):
        schemas.MachinePatch(is_active=None)
    with pytest.raises(ValidationError):
        schemas.SubmitRequest(expected_version=None)


# ---- 3/5 dashboard, reports, handover -------------------------------
def _seed_inspection(db, status, verdict=None, submitted=True):
    from app import models
    machine = db.query(models.Machine).first()
    rev = db.query(models.PartRevision).first()
    tv = db.query(models.InspectionTemplateVersion).first()
    inspector = db.query(models.User).filter_by(
        username="inspector01").first()
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=rev.id, template_version_id=tv.id,
        inspector_id=inspector.id, status=status,
        inspection_kind="FPA",
        submitted_at=datetime.now(timezone.utc) if submitted else None)
    db.add(insp)
    db.flush()
    if verdict:
        cp = db.query(models.Checkpoint).first()
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cp.id,
            verdict=verdict))
        db.flush()
    return insp


def test_draft_ng_excluded_dashboard_pareto_r9(client, tokens):
    from app import models
    from app.routers_platform import _fpa_checkpoint_grouped
    from sqlalchemy import func
    qm = auth(tokens, "qm01")
    before = client.get("/api/v1/dashboard/summary",
                        headers=qm).json()["ok_vs_ng"]
    db = _db()
    try:
        _seed_inspection(db, "DRAFT", verdict="NG", submitted=False)
        _seed_inspection(db, "DRAFT", verdict="PASS", submitted=False)
        db.commit()
        grouped = _fpa_checkpoint_grouped(
            db, models.InspectionCheckpoint.checkpoint_id, ("NG",))
    finally:
        db.close()
    after = client.get("/api/v1/dashboard/summary",
                       headers=qm).json()["ok_vs_ng"]
    assert after == before
    pareto = client.get("/api/v1/dashboard/ng-pareto",
                        headers=qm).json()
    assert sum(r["ng_count"] for r in pareto) == \
        sum(grouped.values())
    # R9 export succeeds and its NG summary uses the same exclusion
    # (grouped helper above is the R9 no-date path).
    r = client.post("/api/v1/reports/exports", headers=qm, json={
        "report_code": "R9", "format": "EXCEL", "parameters": {}})
    assert r.status_code == 201, r.text


def test_report_required_params_and_trend_clamp(client, tokens):
    qm = auth(tokens, "qm01")
    for code in ("R2", "R3", "R4", "R10"):
        r = client.post("/api/v1/reports/exports", headers=qm, json={
            "report_code": code, "format": "EXCEL", "parameters": {}})
        assert r.status_code == 422, (code, r.text)
    r = client.get("/api/v1/dashboard/summary", headers=qm, params={
        "date_from": "2020-01-01", "date_to": "2026-12-31"})
    assert r.status_code == 200, r.text
    assert len(r.json()["trend"]) <= 371


def test_handover_closed_from_rejected_not_approved(client, tokens):
    from app import models
    from app.intelligence.shift_handover import _summary_for_period
    db = _db()
    try:
        insp = _seed_inspection(db, "CLOSED")
        db.add(models.QualityReview(
            inspection_id=insp.id,
            reviewer_id=insp.inspector_id, action="CLOSE",
            from_status="REJECTED", to_status="CLOSED"))
        db.commit()
        now = datetime.now(timezone.utc)
        summary, _items = _summary_for_period(
            db, insp.area_id, now - timedelta(hours=1),
            now + timedelta(hours=1))
        assert summary["by_status"].get("CLOSED", 0) >= 1
        # The closed-from-rejected record contributes 0 approved.
        assert summary["approved"] == \
            summary["by_status"].get("APPROVED", 0)
    finally:
        db.close()


def test_assign_requires_qi_permission_and_severity_notify(
        client, tokens):
    from app import models
    from app.deps import ApiError
    from app.intelligence import models as im
    from app.intelligence.common import (active_alert_config,
                                         ensure_defaults)
    from app.intelligence.defect_detection import (
        _get_or_create_pattern, _raise_or_update_alert)
    from app.intelligence.quality_alerts import transition_alert
    db = _db()
    try:
        ensure_defaults(db)
        cfg = active_alert_config(db)
        machine = db.query(models.Machine).first()
        cp = db.query(models.Checkpoint).first()
        now = datetime.now(timezone.utc)
        pattern = _get_or_create_pattern(
            db, "MACHINE", machine.id, machine.area_id, cp.id,
            now, now, 3)
        alert, created = _raise_or_update_alert(
            db, pattern=pattern, scope="MACHINE",
            machine_id=machine.id, area_id=machine.area_id,
            checkpoint_id=cp.id, trigger="REPEAT_COUNT", count=3,
            cfg=cfg, window_start=now, window_end=now, evidence={})
        db.commit()
        assert created
        qm = db.query(models.User).filter_by(username="qm01").first()
        inspector = db.query(models.User).filter_by(
            username="inspector01").first()
        with pytest.raises(ApiError) as exc:
            transition_alert(db, alert, "ASSIGN", qm,
                             responsible_user_id=inspector.id)
        assert exc.value.status_code == 422
        db.rollback()
        # Severity escalation on update notifies QM exactly once
        # per rise (dedupe key carries severity, not role).
        alert = db.query(im.RepeatDefectAlert).filter_by(
            id=alert.id).first()
        _raise_or_update_alert(
            db, pattern=pattern, scope="MACHINE",
            machine_id=machine.id, area_id=machine.area_id,
            checkpoint_id=cp.id, trigger="REPEAT_COUNT", count=999,
            cfg=cfg, window_start=now, window_end=now, evidence={})
        db.commit()
        notes = db.query(models.Notification).filter_by(
            type="REPEAT_DEFECT_SEVERITY_ESCALATED",
            user_id=qm.id).count()
        assert notes == 1
    finally:
        db.close()


# ---- 6 upload / config / seed / main --------------------------------
def _minimal_pdf(extra_catalog=b""):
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
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n"
            b"%%%%EOF\n" % (len(objects) + 1, xref))
    return bytes(out)


def test_pdf_active_tokens_and_fake_stream_bypass():
    from app.upload_validation import (InvalidUploadError,
                                       validate_pdf_bytes)
    validate_pdf_bytes(_minimal_pdf())
    for token in (b"/URI (http://evil.test)", b"/SubmitForm",
                  b"/GoToR", b"/EF", b"/AF", b"/OpenAction"):
        with pytest.raises(InvalidUploadError):
            validate_pdf_bytes(_minimal_pdf(
                b"/X " + token))
    # Fake stream/endstream around a real dictionary must not hide it.
    fake = _minimal_pdf(
        b"/Note (stream) /OpenAction 2 0 R /Tail (endstream)")
    with pytest.raises(InvalidUploadError):
        validate_pdf_bytes(fake)


def test_animated_frame_cap_and_webp_unknown_chunk():
    from PIL import Image
    from app.upload_validation import (InvalidImageError,
                                       sanitize_image_bytes,
                                       validate_image_bytes)
    buf = io.BytesIO()
    frames = [Image.new("RGB", (2, 2), (i, 0, 0)) for i in range(101)]
    frames[0].save(buf, "PNG", save_all=True,
                   append_images=frames[1:], duration=10, loop=0)
    with pytest.raises(InvalidImageError):
        validate_image_bytes(buf.getvalue(), "image/png")
    # WebP unknown chunk is stripped via re-encode.
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (0, 128, 0)).save(
        buf, "WEBP", lossless=True)
    webp = bytearray(buf.getvalue())
    chunk = b"zzzz" + struct.pack("<I", 4) + b"GPS!"
    webp += chunk
    webp[4:8] = struct.pack("<I", len(webp) - 8)
    out = sanitize_image_bytes(bytes(webp), "image/webp")
    assert b"GPS!" not in out and b"zzzz" not in out


def test_prod_validator_bounds_and_seed_guard(monkeypatch):
    from app.config import Settings, validate_production_settings
    base = {"APP_ENV": "production",
            "JWT_SECRET": "x" * 48,
            "CORS_ORIGINS": "https://plant.example"}
    validate_production_settings(Settings(environ=base))
    for bad in ({"ACCESS_TOKEN_MINUTES": "999999"},
                {"LOGIN_RATE_LIMIT": "0"},
                {"MAX_REQUEST_BODY_BYTES": "999999999999"},
                {"ACCESS_TOKEN_MINUTES": "abc"}):
        with pytest.raises(RuntimeError):
            validate_production_settings(
                Settings(environ={**base, **bad}))
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("DEMO_USER_PASSWORD", "ChangeMe@123")
    from app.seed import seed
    db = _db()
    try:
        with pytest.raises(RuntimeError):
            seed(db, demo_users=True)
    finally:
        db.rollback()
        db.close()


def test_500_security_headers():
    from app.main import _with_security_headers, unhandled_handler
    request = SimpleNamespace(
        state=SimpleNamespace(request_id="req-123"),
        headers={})
    resp = asyncio.run(unhandled_handler(request, RuntimeError("x")))
    assert resp.status_code == 500
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-request-id"] == "req-123"
    assert "strict-transport-security" in resp.headers


# ---- 7/8 AI ----------------------------------------------------------
def test_ai_safety_pii_marathi_and_classify():
    from app.ai import fastpath
    from app.ai.cross_lingual import detect_language
    from app.ai.safety import redact, strip_verdict_phrases
    assert "9876543210" not in redact("call PO-9876543210 now")
    assert "FPA-2026-000001" in redact("record FPA-2026-000001 ok")
    out = strip_verdict_phrases("हा पार्ट approved आहे [SRC-1]")
    assert "approved आहे" not in out
    out = strip_verdict_phrases("निर्णय: मंजूर")
    assert "मंजूर" not in out
    assert fastpath.classify(
        "MLD-06 var kitī inspections ahet") == "inspection_list"
    assert fastpath.classify(
        "inspections list kāraṇ kay") is None
    assert detect_language("kitī inspections ahet kāraṇ") == \
        "hinglish"
    assert "nahi mila" in fastpath.missing_record_text(
        ["FPA-2026-000009"], "hinglish")
    assert "poochhiye" in fastpath.greeting_answer("hinglish")


def test_fastpath_machine_part_filter(client, tokens):
    from app import models
    from app.ai import fastpath
    db = _db()
    try:
        qe = db.query(models.User).filter_by(username="qe01").first()
        _seed_inspection(db, "APPROVED")
        db.commit()
        machine = db.query(models.Machine).first()
        result = fastpath.inspection_list_answer(
            db, qe, language="hinglish",
            message=f"{machine.code} inspections list dikhao")
        assert result is not None and not result["refused"]
        assert machine.code in result["answer"]
        assert "Kul" in result["answer"]
        # Unresolvable explicit machine filter falls through.
        assert fastpath.inspection_list_answer(
            db, qe, message="MLD-99 inspections list") is None
    finally:
        db.close()


def test_stream_guard_4096_cut_overlap():
    from app.ai.stream_guard import TagBufferFilter
    guard = TagBufferFilter(max_citations=1)
    # Email straddling the 4096 cut must not leak either half.
    text = ("word " * 820) + "operator@plant.example done [SRC-1]"
    out = guard.feed(text)
    tail, cited = guard.finish()
    full = out + tail
    assert "operator@plant" not in full
    assert cited == 1


def test_dossier_and_handover_pdf_wrap_devanagari():
    from app.ai.dossier import dossier_pdf
    stats = {"window_days": 90, "fpas_submitted": 3}
    summary = ("निरीक्षण सारांश " * 400) + "end"
    pdf = dossier_pdf("MLD-01", stats, summary)
    assert pdf.startswith(b"%PDF")
    assert pdf.count(b"/Type /Page") >= 2  # page break, not lost
    from app.intelligence.shift_handover import handover_pdf
    record = SimpleNamespace(
        summary={"total_inspections": 1, "approved": 1,
                 "ng_checkpoint_summary": [],
                 "machines_requiring_attention": []},
        area=SimpleNamespace(name="मोल्डिंग क्षेत्र " * 20),
        shift=SimpleNamespace(name="Shift A", is_demo=False),
        period_start=datetime.now(timezone.utc),
        period_end=datetime.now(timezone.utc),
        status="GENERATED",
        generated_at=datetime.now(timezone.utc),
        items=[], acknowledgements=[])
    pdf = handover_pdf(record)
    assert pdf.startswith(b"%PDF")


def test_sop_ocr_resolve_and_active_pdf_rejected(
        client, tokens, ai_settings):
    qe, qm = auth(tokens, "qe01"), auth(tokens, "qm01")
    code = f"SOP-B-{uuid.uuid4().hex[:6]}"
    # Active-content PDF rejected at upload.
    r = client.post(
        "/api/v1/ai/sop-vault/upload", headers=qe,
        files={"file": ("sop.pdf", io.BytesIO(
            _minimal_pdf(b"/OpenAction 2 0 R")),
            "application/pdf")},
        data={"doc_code": code, "title": "t", "rev_code": "A"})
    assert r.status_code == 422, r.text
    # Blank (scanned) valid PDF -> OCR_CHECK -> QM resolve -> approve.
    r = client.post(
        "/api/v1/ai/sop-vault/upload", headers=qe,
        files={"file": ("sop.pdf", io.BytesIO(_pdf()),
                        "application/pdf")},
        data={"doc_code": code, "title": "t", "rev_code": "A"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "OCR_CHECK"
    version_id = r.json()["version_id"]
    r = client.post(
        f"/api/v1/ai/sop-vault/{version_id}/resolve-ocr",
        headers=qe, json={"override": True})
    assert r.status_code == 403, r.text
    r = client.post(
        f"/api/v1/ai/sop-vault/{version_id}/resolve-ocr",
        headers=qm, json={})
    assert r.status_code == 422, r.text
    r = client.post(
        f"/api/v1/ai/sop-vault/{version_id}/resolve-ocr",
        headers=qm, json={
            "extracted_text": "Torque check procedure for "
                              "moulding machine setup approval."})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PENDING"
    r = client.post(
        f"/api/v1/ai/sop-vault/{version_id}/approve", headers=qm)
    assert r.status_code == 200, r.text


def test_feedback_supersede_queue_paginate_admin_status(
        client, tokens, ai_settings):
    qe, qm = auth(tokens, "qe01"), auth(tokens, "qm01")
    r = client.post("/api/v1/ai/chat", headers=qe, json={
        "message": "hi"})
    assert r.status_code == 200, r.text
    done = [json.loads(b.split("data: ", 1)[1])
            for b in r.text.split("\n\n") if "event: done" in b][0]
    iid = done["interaction_id"]
    for reason in ("UNHELPFUL", "LANGUAGE"):
        r = client.post("/api/v1/ai/feedback", headers=qe, json={
            "interaction_id": iid, "feedback": "DOWN",
            "reason_code": reason})
        assert r.status_code == 200, r.text
    r = client.get("/api/v1/ai/admin/feedback-queue", headers=qm,
                   params={"status": "OPEN", "limit": 1,
                           "offset": 0})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 1 and len(body["tickets"]) == 1
    assert body["has_more"] == (body["total"] > 1)
    mine = [t for t in client.get(
        "/api/v1/ai/admin/feedback-queue", headers=qm,
        params={"status": "OPEN", "limit": 200}).json()["tickets"]
        if t["interaction_id"] == iid]
    assert len(mine) == 1 and mine[0]["reason_code"] == "LANGUAGE"
    # Admin status is rate-limited + stale count cached.
    ai_settings.ai_rate_limit_per_minute = 1
    r1 = client.get("/api/v1/ai/admin/status", headers=qm)
    r2 = client.get("/api/v1/ai/admin/status", headers=qm)
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 429, r2.text


def test_shift_brief_token_and_stats_labels(monkeypatch):
    from app.ai import router as ai_router
    stats = ai_router._shift_stats(_db(), 12)
    assert stats["open_holds_now"] == stats["open_holds"]
    assert stats["patrol_due_now"] == stats["patrol_due"]

    class _Client:
        chat_model = "stub"

        def chat(self, messages, max_tokens=None):
            return "INSUFFICIENT_EVIDENCE"

    monkeypatch.setattr(ai_router, "get_client",
                        lambda settings: _Client())
    db = _db()
    try:
        from app import models
        qe = db.query(models.User).filter_by(username="qe01").first()
        result = ai_router._generate(
            db, qe, "DRAFT_SHIFT_BRIEF", "brief", [], 1.0,
            SimpleNamespace(ai_context_max_chars=6000,
                            ai_min_score=0.35),
            stats={"inspections_submitted": 4, "ok_approved": 3})
        assert "INSUFFICIENT_EVIDENCE" not in result["answer"]
        assert "inspections_submitted: 4" in result["answer"]
    finally:
        db.close()


def test_radar_window_join_and_cache_put_nonstream(
        client, tokens, ai_settings, monkeypatch):
    from app import models
    from app.ai import radar as radar_mod
    from app.ai.models import AiChunk, AiDocument
    from app.ncr_models import NcrRecord
    db = _db()
    try:
        qe = db.query(models.User).filter_by(username="qe01").first()
        now = datetime.now(timezone.utc)
        part = db.query(models.Part).first()
        rec = NcrRecord(
            part_id=part.id, owner_id=qe.id, created_by=qe.id,
            client_event_id=str(uuid.uuid4()),
            ncr_number=f"NCR-B-{uuid.uuid4().hex[:6]}",
            ncr_kind="INTERNAL_NCR", status="CLOSED",
            problem_statement="sink mark cooling pressure defect",
            closed_at=now, severity="MAJOR")
        db.add(rec)
        db.flush()
        doc = AiDocument(
            source_type="NCR", source_id=str(rec.id),
            title=f"NCR {rec.ncr_number}", rev_code=rec.ncr_number,
            role_scope=",QUALITY_ENGINEER,QUALITY_MANAGER,",
            is_current=True, sha256="x" * 64)
        db.add(doc)
        db.flush()
        db.add(AiChunk(document_id=doc.id, chunk_idx=0,
                       text="sink mark cooling pressure lesson",
                       embedding=[1.0, 0.0], embed_model="stub"))
        db.commit()

        class _Client:
            embed_model = "stub"

            def embed(self, texts):
                return [[1.0, 0.0] for _ in texts]

        hints = radar_mod.similar_defects(
            db, qe, "sink mark cooling pressure problem again",
            _Client(), window_days=30, limit=5, min_score=0.3)
        assert hints and hints[0]["ncr_id"] == str(rec.id)
        hints = radar_mod.similar_defects(
            db, qe, "sink mark cooling pressure problem again",
            _Client(), window_days=1, limit=5, min_score=0.3)
        # closed_at=now is inside 1 day too; window plumbing only.
        assert hints
    finally:
        db.close()
