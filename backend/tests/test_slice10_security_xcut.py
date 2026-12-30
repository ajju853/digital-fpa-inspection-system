"""Slice 10 cross-cutting security/RBAC/negative E2E.

Unauthenticated surface, mass assignment on every request model,
offline-queue replay owner scope (NCR create), photo upload caps,
audit-chain tamper detection. Isolated test DB only (conftest);
never backend/fpa.db. Synthetic data only.
"""
import io
import re
import uuid

from tests.conftest import PNG_1PX, auth
from tests.test_containment_quarantine_phase2 import fresh

PUBLIC = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/reset-password"),
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/ready"),
    ("GET", "/api/v1/dashboard/shop-floor/public"),
    # Signed-URL or auth; unauth without sig is 404 (no existence leak).
    ("GET", "/api/v1/photos/{photo_id}/content"),
    ("GET", "/api/v1/reports/exports/{export_id}/download"),
}


def test_unauthenticated_surface_is_only_the_public_allowlist(client):
    """Every non-public route rejects no-token requests 401/403 —
    never 200/404/422 (which would mean auth runs after lookup or
    validation, leaking existence / accepting work)."""
    from app.main import app
    from app.rate_limit import reset_rate_limits

    offenders = []
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            if (method.upper(), path) in PUBLIC:
                continue
            url = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
            reset_rate_limits()
            r = client.request(method.upper(), url, json={})
            if r.status_code not in (401, 403):
                offenders.append((method.upper(), path, r.status_code))
    assert offenders == []


def test_mass_assignment_extra_fields_rejected_everywhere(client, tokens):
    """Request models that were plain BaseModel silently ignored
    unknown fields (status/approved_by injection attempts). All
    request bodies must extra=forbid -> 422."""
    qm = auth(tokens, "qm01")
    admin = auth(tokens, "admin")
    fake = str(uuid.uuid4())
    # Golden patch/approve/supersede: injected status/approver fields.
    for method, url, body in (
        ("PATCH", f"/api/v1/golden-samples/{fake}",
         {"view_label": "FRONT", "status": "APPROVED"}),
        ("POST", f"/api/v1/golden-samples/{fake}/approve",
         {"approved_by_id": fake}),
        ("POST", f"/api/v1/golden-samples/{fake}/supersede",
         {"status": "APPROVED", "superseded_by_id": fake}),
    ):
        r = client.request(method, url, headers=qm, json=body)
        assert r.status_code == 422, (method, url, r.text)
    # Bulk commit: injected status/counts.
    r = client.post("/api/v1/imports/machines/commit", headers=admin,
                    json={"job_id": fake, "status": "COMMITTED"})
    assert r.status_code == 422, r.text


def _ncr_body(machine_id, part_id, rev_id, **over):
    body = {
        "client_event_id": f"evt-{uuid.uuid4().hex}",
        "machine_id": str(machine_id), "part_id": str(part_id),
        "part_revision_id": str(rev_id), "severity": "MAJOR",
        "problem_statement": "Slice10 replay probe",
    }
    body.update(over)
    return body


def test_ncr_offline_replay_is_owner_and_payload_scoped(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("S10NCR")
    body = _ncr_body(machine_id, part_id, rev_id)
    r = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                    json=body)
    assert r.status_code == 201, r.text
    ncr_id = r.json()["id"]

    # Same user + same payload: idempotent replay, same record.
    r = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                    json=body)
    assert r.status_code in (200, 201) and r.json()["id"] == ncr_id

    # Different user reusing the queue id with a DIFFERENT problem:
    # must 409, never false-success (their NCR would silently vanish
    # from the offline queue as "synced").
    other = dict(body, problem_statement="Totally different defect")
    r = client.post("/api/v1/ncr", headers=auth(tokens, "qm01"),
                    json=other)
    assert r.status_code == 409, r.text

    # Same user, same id, different payload: also 409.
    r = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                    json=other)
    assert r.status_code == 409, r.text


def test_changeover_photo_oversize_rejected_and_fake_image(client, tokens):
    machine_id, part_id, rev_id, _ = fresh("S10CO")
    _m2, part2_id, rev2_id, _ = fresh("S10CO2")
    r = client.post("/api/v1/changeovers",
                    headers=auth(tokens, "inspector01"), json={
                        "client_event_id": f"evt-{uuid.uuid4().hex}",
                        "machine_id": str(machine_id),
                        "from_part_id": str(part_id),
                        "from_part_rev_id": str(rev_id),
                        "to_part_id": str(part2_id),
                        "to_part_rev_id": str(rev2_id)})
    assert r.status_code == 201, r.text
    record_id = r.json()["id"]
    insp = auth(tokens, "inspector01")
    # Fake image (declared PNG, script bytes) -> 422, nothing stored.
    r = client.post(f"/api/v1/changeovers/{record_id}/photos",
                    headers=insp, data={"photo_kind": "EMPTY_LINE"},
                    files={"file": ("x.png", io.BytesIO(b"<script>1"),
                                    "image/png")})
    assert r.status_code == 422, r.text
    # Oversize valid-magic payload -> 422 (cap enforced).
    big = PNG_1PX + b"\x00" * (11 * 1024 * 1024)
    r = client.post(f"/api/v1/changeovers/{record_id}/photos",
                    headers=insp, data={"photo_kind": "EMPTY_LINE"},
                    files={"file": ("x.png", io.BytesIO(big),
                                    "image/png")})
    assert r.status_code == 422, r.text
    detail = client.get(f"/api/v1/changeovers/{record_id}",
                        headers=insp).json()
    assert not detail.get("photos")


def test_audit_chain_detects_tampered_row(client, tokens):
    from app.audit_verify import verify_audit_chain
    from app.database import SessionLocal
    from app import models

    # Generate at least one audited action.
    machine_id, part_id, rev_id, _ = fresh("S10AUD")
    r = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                    json=_ncr_body(machine_id, part_id, rev_id))
    assert r.status_code == 201, r.text

    db = SessionLocal()
    try:
        assert verify_audit_chain(db)["ok"] is True
        row = (db.query(models.AuditLog)
               .order_by(models.AuditLog.created_at.desc(),
                         models.AuditLog.id.desc()).first())
        assert row is not None
        row.action = "TAMPERED_ACTION"
        db.commit()
        report = verify_audit_chain(db)
        assert report["ok"] is False
        assert report["first_broken"]["reason"] == "ENTRY_HASH_MISMATCH"
    finally:
        db.close()
    # Inspector has no audit:read; verify-chain is not theirs.
    r = client.get("/api/v1/audit-logs/verify-chain",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 403, r.text
