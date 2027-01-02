"""Module 2 Operator Skill Matrix / ILUO: matrix honesty (missing =
level 0/No Data, DEMO WARN default), certify four-eyes, check +
ranked backups, expiry flags, WARN stamp + deduped QE notification
on inspection create, BLOCK 409 + QE/QM override (max 12h), policy
QM-only, evidence PDF magic-byte validation, expiry-alert dedupe,
Excel/PDF export, OPERATOR 4M hook, AI skill_cert extractor +
SQL role/owner prefilter."""
import io
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth


def _uid(tokens, name):
    return tokens[name]["user"]["id"]


def _machine(client, tokens, code="MLD-01"):
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "admin")).json()["data"]
    return next(m for m in machines if m["code"] == code)


def _certify(client, tokens, assessor, operator, machine_id, level,
             **extra):
    return client.put(
        "/api/v1/skills/certifications", headers=auth(tokens, assessor),
        json={"user_id": _uid(tokens, operator),
              "machine_id": machine_id, "level": level, **extra})


def _check(client, tokens, who, operator, machine_id):
    r = client.get(
        f"/api/v1/skills/check?user_id={_uid(tokens, operator)}"
        f"&machine_id={machine_id}", headers=auth(tokens, who))
    assert r.status_code == 200, r.text
    return r.json()


def _part_revision(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": f"PN-{uuid.uuid4().hex[:8]}",
                          "name": "Skill Test Bracket",
                          "revision_code": "A"})
    assert r.status_code == 201, r.text
    return r.json()["revisions"][0]["id"]


def _create_inspection(client, tokens, machine_id, part_revision_id):
    return client.post(
        "/api/v1/inspections", headers=auth(tokens, "inspector01"),
        json={"machine_id": machine_id,
              "part_revision_id": part_revision_id,
              "batch_lot": f"LOT-{uuid.uuid4().hex[:6]}"})


def _notifications(entity_type=None, type_=None):
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        q = db.query(models.Notification)
        if entity_type:
            q = q.filter_by(entity_type=entity_type)
        if type_:
            q = q.filter_by(type=type_)
        return q.count()
    finally:
        db.close()


def test_matrix_demo_default_missing_is_level_zero(client, tokens):
    r = client.get("/api/v1/skills/matrix",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    matrix = r.json()
    assert matrix["policy"]["enforcement_mode"] == "WARN"
    assert matrix["policy"]["min_independent_level"] == "L"
    assert matrix["policy"]["is_demo"] is True
    assert matrix["timezone"] == "Asia/Kolkata"
    assert len(matrix["machines"]) == 41
    cell = next(c for c in matrix["cells"]
                if c["user_id"] == _uid(tokens, "inspector01"))
    assert cell["level"] == "0" and cell["has_record"] is False
    assert cell["flags"] == ["NO_DATA"]
    # No U/O anywhere yet: every machine is single-point risk.
    assert matrix["single_point_risk"]["count"] == 41
    # Admin view-only read works.
    assert client.get("/api/v1/skills/matrix",
                      headers=auth(tokens, "admin")).status_code == 200


def test_certify_check_and_ranked_backups(client, tokens):
    machine = _machine(client, tokens, "MLD-01")
    r = _certify(client, tokens, "qe01", "inspector01",
                 machine["id"], "L")
    assert r.status_code == 200, r.text
    assert r.json()["level"] == "L" and r.json()["flags"] == []
    assert r.json()["expires_at"] is not None  # 12-month default
    # Backups ranked O > U.
    assert _certify(client, tokens, "qm01", "qe01",
                    machine["id"], "O").status_code == 200
    assert _certify(client, tokens, "qe01", "qm01",
                    machine["id"], "U").status_code == 200
    result = _check(client, tokens, "inspector01", "inspector01",
                    machine["id"])
    assert result["verdict"] == "OK" and result["allowed"] is True
    assert result["skill_warning"] is None
    assert [b["level"] for b in result["backups"]] == ["O", "U"]
    # Two U/O operators: MLD-01 leaves single-point risk.
    matrix = client.get("/api/v1/skills/matrix",
                        headers=auth(tokens, "qe01")).json()
    assert machine["id"] not in {
        m["machine_id"] for m in matrix["single_point_risk"]["machines"]}


def test_four_eyes_and_rbac(client, tokens):
    machine = _machine(client, tokens, "MLD-01")
    # Self-certification blocked even for QE.
    r = _certify(client, tokens, "qe01", "qe01", machine["id"], "O")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
    # Inspector + Admin cannot certify (Admin view-only).
    assert _certify(client, tokens, "inspector01", "qe01",
                    machine["id"], "L").status_code == 403
    assert _certify(client, tokens, "admin", "inspector01",
                    machine["id"], "L").status_code == 403
    # Policy is QM only; QM save clears DEMO.
    r = client.put("/api/v1/skills/policy",
                   headers=auth(tokens, "qe01"),
                   json={"enforcement_mode": "WARN"})
    assert r.status_code == 403
    r = client.put("/api/v1/skills/policy",
                   headers=auth(tokens, "admin"),
                   json={"enforcement_mode": "WARN"})
    assert r.status_code == 403
    r = client.put("/api/v1/skills/policy",
                   headers=auth(tokens, "qm01"),
                   json={"enforcement_mode": "WARN"})
    assert r.status_code == 200, r.text
    assert r.json()["is_demo"] is False


def test_expired_and_expiring_soon_flags(client, tokens):
    now = datetime.now(timezone.utc)
    expired_machine = _machine(client, tokens, "MLD-02")
    r = _certify(
        client, tokens, "qe01", "inspector01", expired_machine["id"],
        "U", certified_at=(now - timedelta(days=400)).isoformat(),
        expires_at=(now - timedelta(days=30)).isoformat())
    assert r.status_code == 200, r.text
    assert r.json()["flags"] == ["EXPIRED"]
    assert r.json()["effective_level"] == "0"
    result = _check(client, tokens, "qe01", "inspector01",
                    expired_machine["id"])
    assert result["verdict"] == "WARN" and result["level"] == "0"
    assert result["stored_level"] == "U"

    soon_machine = _machine(client, tokens, "MLD-03")
    r = _certify(
        client, tokens, "qe01", "inspector01", soon_machine["id"],
        "L", certified_at=(now - timedelta(days=350)).isoformat(),
        expires_at=(now + timedelta(days=10)).isoformat())
    assert r.json()["flags"] == ["EXPIRING_SOON"]
    result = _check(client, tokens, "qe01", "inspector01",
                    soon_machine["id"])
    assert result["verdict"] == "OK"
    assert result["flags"] == ["EXPIRING_SOON"]


def test_warn_inspection_create_stamps_and_notifies_once(client, tokens):
    machine = _machine(client, tokens, "MLD-04")  # no cert: level 0
    part_revision_id = _part_revision(client, tokens)
    before = _notifications("inspection", "SKILL_CERT_WARNING")
    r = _create_inspection(client, tokens, machine["id"],
                           part_revision_id)
    assert r.status_code == 201, r.text
    warning = r.json()["skill_warning"]
    assert warning["code"] == "SKILL_CERT_WARNING"
    assert warning["level"] == "0"
    assert warning["required_level"] == "L"
    # Exactly one QE notification for this inspection.
    assert _notifications("inspection", "SKILL_CERT_WARNING") \
        == before + 1
    # Certified machine (MLD-01, level L): no stamp.
    ok_machine = _machine(client, tokens, "MLD-01")
    r = _create_inspection(client, tokens, ok_machine["id"],
                           part_revision_id)
    assert r.status_code == 201, r.text
    assert r.json()["skill_warning"] is None


def test_block_policy_409_then_override_allows(client, tokens):
    machine = _machine(client, tokens, "MLD-05")  # level 0
    part_revision_id = _part_revision(client, tokens)
    r = client.put("/api/v1/skills/policy",
                   headers=auth(tokens, "qm01"),
                   json={"enforcement_mode": "BLOCK"})
    assert r.status_code == 200, r.text
    try:
        r = _create_inspection(client, tokens, machine["id"],
                               part_revision_id)
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "SKILL_CERT_REQUIRED"
        # Override caps: >12h refused, self-approval refused.
        r = client.post(
            "/api/v1/skills/overrides", headers=auth(tokens, "qe01"),
            json={"user_id": _uid(tokens, "inspector01"),
                  "machine_id": machine["id"],
                  "reason": "Cover shift", "hours": 13})
        assert r.status_code == 422
        r = client.post(
            "/api/v1/skills/overrides", headers=auth(tokens, "qe01"),
            json={"user_id": _uid(tokens, "qe01"),
                  "machine_id": machine["id"],
                  "reason": "Self cover", "hours": 2})
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
        # Inspector cannot approve overrides; Admin neither.
        for who in ("inspector01", "admin"):
            r = client.post(
                "/api/v1/skills/overrides", headers=auth(tokens, who),
                json={"user_id": _uid(tokens, "inspector01"),
                      "machine_id": machine["id"],
                      "reason": "Cover", "hours": 2})
            assert r.status_code == 403
        r = client.post(
            "/api/v1/skills/overrides", headers=auth(tokens, "qe01"),
            json={"user_id": _uid(tokens, "inspector01"),
                  "machine_id": machine["id"],
                  "reason": "QE supervised cover", "hours": 2})
        assert r.status_code == 201, r.text
        r = _create_inspection(client, tokens, machine["id"],
                               part_revision_id)
        assert r.status_code == 201, r.text
        assert r.json()["skill_warning"]["code"] \
            == "SKILL_OVERRIDE_APPLIED"
    finally:
        client.put("/api/v1/skills/policy",
                   headers=auth(tokens, "qm01"),
                   json={"enforcement_mode": "WARN"})


def test_override_request_notifies_qe_deduped(client, tokens):
    machine = _machine(client, tokens, "MLD-06")
    before = _notifications("machine", "SKILL_OVERRIDE_REQUESTED")
    for _ in range(2):
        r = client.post(
            "/api/v1/skills/overrides/request",
            headers=auth(tokens, "inspector01"),
            json={"machine_id": machine["id"],
                  "reason": "No certified operator on shift"})
        assert r.status_code == 200, r.text
        assert r.json()["requested"] is True
    assert _notifications("machine", "SKILL_OVERRIDE_REQUESTED") \
        == before + 1


def test_evidence_pdf_magic_bytes_and_four_eyes(client, tokens):
    machine = _machine(client, tokens, "MLD-07")
    cert = _certify(client, tokens, "qe01", "inspector01",
                    machine["id"], "L").json()
    # Fake PDF bytes refused by structural validation.
    r = client.post(
        f"/api/v1/skills/certifications/{cert['id']}/evidence",
        headers=auth(tokens, "qe01"),
        files={"file": ("evidence.pdf", io.BytesIO(b"%PDF-fake"),
                        "application/pdf")})
    assert r.status_code == 422
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 720, "ILUO assessment evidence")
    pdf.showPage(); pdf.save()
    r = client.post(
        f"/api/v1/skills/certifications/{cert['id']}/evidence",
        headers=auth(tokens, "qe01"),
        files={"file": ("evidence.pdf", io.BytesIO(buf.getvalue()),
                        "application/pdf")})
    assert r.status_code == 200, r.text
    assert r.json()["has_evidence"] is True
    # Operator cannot upload evidence for their own cert: certify QE
    # (by QM), then QE uploading to own cert is four-eyes blocked.
    qe_cert = _certify(client, tokens, "qm01", "qe01",
                       machine["id"], "U").json()
    r = client.post(
        f"/api/v1/skills/certifications/{qe_cert['id']}/evidence",
        headers=auth(tokens, "qe01"),
        files={"file": ("evidence.pdf", io.BytesIO(buf.getvalue()),
                        "application/pdf")})
    assert r.status_code == 403


def test_expiry_alerts_deduped(client, tokens):
    r = client.post("/api/v1/skills/expiry-alerts/run",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    buckets = {f["bucket"] for f in r.json()["certifications_flagged"]}
    assert "EXPIRED" in buckets and "30D" in buckets
    assert r.json()["notifications_created"] > 0
    r2 = client.post("/api/v1/skills/expiry-alerts/run",
                     headers=auth(tokens, "qe01"), json={})
    assert r2.json()["notifications_created"] == 0
    # Inspector/Admin cannot run the job.
    assert client.post("/api/v1/skills/expiry-alerts/run",
                       headers=auth(tokens, "inspector01"),
                       json={}).status_code == 403
    assert client.post("/api/v1/skills/expiry-alerts/run",
                       headers=auth(tokens, "admin"),
                       json={}).status_code == 403


def test_export_excel_and_pdf(client, tokens):
    r = client.get("/api/v1/skills/export?format=excel",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200
    assert r.content[:2] == b"PK"  # xlsx zip
    r = client.get("/api/v1/skills/export?format=pdf",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")


def test_operator_4m_change_hook(client, tokens):
    machine = _machine(client, tokens, "MLD-08")  # inspector level 0
    r = client.post(
        "/api/v1/production-changes", headers=auth(tokens, "qe01"),
        json={"client_event_id": str(uuid.uuid4()),
              "machine_id": machine["id"],
              "change_types": ["OPERATOR"],
              "previous_operator": "previous-op",
              "new_operator": "inspector01",
              "reason": "Shift rotation"})
    assert r.status_code == 201, r.text
    skill = r.json()["evaluation"]["skill_check"]
    assert skill["resolved"] is True
    assert skill["verdict"] == "WARN" and skill["level"] == "0"
    # Unresolvable free-text name: stamped NO_DATA, never blocks.
    r = client.post(
        "/api/v1/production-changes", headers=auth(tokens, "qe01"),
        json={"client_event_id": str(uuid.uuid4()),
              "machine_id": machine["id"],
              "change_types": ["OPERATOR"],
              "previous_operator": "inspector01",
              "new_operator": "Unknown Person XYZ",
              "reason": "Shift rotation"})
    assert r.status_code == 201, r.text
    skill = r.json()["evaluation"]["skill_check"]
    assert skill["resolved"] is False
    assert skill["verdict"] == "NO_DATA"


def test_ai_skill_cert_extractor_and_prefilter(client, tokens):
    from app import models
    from app.ai.extractors import ENTITY_SOURCE_TYPE, EXTRACTORS
    from app.ai.models import (ROLE_SCOPE_BY_SOURCE, AiChunk,
                               AiDocument, role_scope_str)
    from app.ai.retriever import prefilter_query
    from app.database import SessionLocal
    from app.skill_models import SkillCertification

    assert "skill_cert" in EXTRACTORS
    assert ENTITY_SOURCE_TYPE["skill_cert"] == "SKILL_CERT"
    assert "STORE_RECEIVER" not in ROLE_SCOPE_BY_SOURCE["SKILL_CERT"]

    machine = _machine(client, tokens, "MLD-09")
    cert = _certify(client, tokens, "qe01", "inspector01",
                    machine["id"], "U").json()
    db = SessionLocal()
    try:
        doc = EXTRACTORS["skill_cert"](db, cert["id"])
        assert doc is not None
        assert doc.source_type == "SKILL_CERT"
        assert str(doc.owner_id) == _uid(tokens, "inspector01")
        assert "STORE_RECEIVER" not in doc.role_scope
        # Index it, then prove SQL prefilter: inspector sees own,
        # a different inspector-owned doc is invisible to them.
        row = AiDocument(
            source_type="SKILL_CERT", source_id=cert["id"],
            title=doc.title, rev_code=doc.rev_code,
            sha256="a" * 64, role_scope=doc.role_scope,
            owner_id=doc.owner_id, machine_id=doc.machine_id,
            internal_route="/skill-matrix", is_current=True)
        db.add(row); db.flush()
        db.add(AiChunk(document_id=row.id, chunk_idx=0,
                       text=doc.text))
        other = AiDocument(
            source_type="SKILL_CERT", source_id=str(uuid.uuid4()),
            title="Skill other", rev_code="O", sha256="b" * 64,
            role_scope=role_scope_str(
                ROLE_SCOPE_BY_SOURCE["SKILL_CERT"]),
            owner_id=uuid.UUID(_uid(tokens, "qe01")),
            internal_route="/skill-matrix", is_current=True)
        db.add(other); db.flush()
        db.add(AiChunk(document_id=other.id, chunk_idx=0,
                       text="other operator cert"))
        db.commit()
        inspector = db.query(models.User).filter_by(
            username="inspector01").first()
        visible = {d.source_id for _c, d in prefilter_query(
            db, inspector, source_types=["SKILL_CERT"]).all()}
        assert cert["id"] in visible
        assert other.source_id not in visible
        # Revoked cert archives: extractor returns None.
        cert_row = db.query(SkillCertification).filter_by(
            id=uuid.UUID(cert["id"])).first()
        cert_row.status = "REVOKED"
        db.commit()
        assert EXTRACTORS["skill_cert"](db, cert["id"]) is None
    finally:
        db.close()
