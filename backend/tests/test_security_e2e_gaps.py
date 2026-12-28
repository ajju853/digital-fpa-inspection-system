"""Security E2E gaps (agent 8/10): import error-report owner scope,
bulk error-report formula-injection guard parity with reports._safe,
other-inspector object-level authz, new-route RBAC spot matrix."""
import io
import uuid

from openpyxl import load_workbook

from app.bulk_import import _safe_cell
from app.reports import _safe
from tests.conftest import PNG_1PX, auth, login
from tests.test_api import _create_draft
from tests.test_bulk_import_qr import MACHINE_HEADERS, make_xlsx, preview, suffix


def test_safe_cell_matches_reports_guard():
    for payload in ("=2+2", "+2+2", "-2+2", "@SUM(1)", " =2+2",
                    "\t=2+2", "\r=2+2", "|calc", "%2+2", "  @SUM(1)"):
        assert _safe_cell(payload).startswith("'"), payload
        assert _safe(payload).startswith("'"), payload
    assert _safe_cell("normal text") == "normal text"
    assert _safe_cell(None) == ""
    assert _safe_cell(42) == "42"


def test_import_error_report_owner_scoped_404(client, tokens):
    s = suffix()
    rows = [
        [f"SEC-{s}-E1", "|calc", "WRONG-AREA", "", "", "", "ACTIVE"],
        [f"SEC-{s}-E2", "=cmd|' /C calc'!A0", "WRONG-AREA", "", "", "",
         "ACTIVE"],
    ]
    job = preview(client, tokens, "machines",
                  make_xlsx(MACHINE_HEADERS, rows)).json()
    # Owner can download; the formula-ish names are neutralised cells.
    r = client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content)).active
    values = [str(c.value) for row in ws.iter_rows() for c in row
              if c.value]
    assert not any(v.startswith(("=", "|")) for v in values), values
    # Non-owner with the entity permission, and a role without it, both
    # get the same 404 as an unknown job (no existence leak).
    for who in ("qm01", "qe01", "inspector01"):
        assert client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                          headers=auth(tokens, who)).status_code == 404, who
    assert client.get(f"/api/v1/imports/{uuid.uuid4()}/errors.xlsx",
                      headers=auth(tokens, "inspector01")).status_code == 404
    # Commit by a non-owner is likewise owner-scoped 404.
    assert client.post("/api/v1/imports/machines/commit",
                       headers=auth(tokens, "qm01"),
                       json={"job_id": job["job_id"]}).status_code == 404


def test_other_inspector_draft_and_photo_404(client, tokens):
    client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": "inspector-sec2", "full_name": "Second Sec",
        "password": "ChangeMe@123", "roles": ["INSPECTOR"]})
    other = login(client, "inspector-sec2")
    other_h = {"Authorization": f"Bearer {other['access_token']}"}
    insp = _create_draft(client, tokens, "MLD-11")
    assert client.get(f"/api/v1/inspections/{insp['id']}",
                      headers=other_h).status_code == 404
    assert client.patch(f"/api/v1/inspections/{insp['id']}",
                        headers=other_h,
                        json={"batch_lot": "EVIL"}).status_code == 404
    photo = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                        headers=auth(tokens, "inspector01"),
                        json={"photo_type": "SURFACE",
                              "content_type": "image/png"}).json()
    assert client.post(f"/api/v1/photos/{photo['id']}/upload",
                       headers=other_h,
                       files={"file": ("e.png", io.BytesIO(PNG_1PX),
                                       "image/png")}).status_code == 404
    assert client.post(f"/api/v1/photos/{photo['id']}/finalize",
                       headers=other_h).status_code == 404
    # Fake image by the owner: rejected + quarantined, never servable.
    fake = client.post(f"/api/v1/inspections/{insp['id']}/photos",
                       headers=auth(tokens, "inspector01"),
                       json={"photo_type": "SURFACE",
                             "content_type": "image/png"}).json()
    r = client.post(f"/api/v1/photos/{fake['id']}/upload",
                    headers=auth(tokens, "inspector01"),
                    files={"file": ("fake.png",
                                    io.BytesIO(b"MZ\x90\x00 evil"),
                                    "image/png")})
    assert r.status_code == 422
    from app import models
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = db.query(models.InspectionPhoto).filter_by(
            id=uuid.UUID(fake["id"])).first()
        assert row.upload_status == "QUARANTINED"
    finally:
        db.close()
    assert client.get(f"/api/v1/photos/{fake['id']}/content",
                      headers=auth(tokens, "inspector01")).status_code == 404


def test_new_routes_rbac_spot_matrix(client, tokens):
    # (method, path, wrong-role user) — 401 without token, 403 wrong role.
    cases = [
        ("GET", "/api/v1/gauges/expired", "inspector01"),
        ("POST", "/api/v1/gauges", "inspector01"),
        ("GET", "/api/v1/qr-labels/machines", "qe01"),
        ("GET", "/api/v1/imports/templates/machines", "qe01"),
        ("GET", "/api/v1/imports/history", "inspector01"),
        ("PUT", "/api/v1/change-trigger-config", "inspector01"),
        ("GET", "/api/v1/reviews/queue", "inspector01"),  # Review No for inspector
    ]
    for method, path, who in cases:
        assert client.request(method, path).status_code == 401, path
        r = client.request(method, path, headers=auth(tokens, who),
                           json={"rules": {}} if method == "PUT" else None)
        assert r.status_code == 403, (path, who, r.status_code)
    # Admin review queue is View-only (200); deciding stays 403.
    assert client.get("/api/v1/reviews/queue",
                      headers=auth(tokens, "admin")).status_code == 200
    # Shop-floor TV feed: any authenticated role, never anonymous.
    assert client.get("/api/v1/dashboard/shop-floor").status_code == 401
    for who in ("admin", "inspector01", "qe01", "qm01"):
        assert client.get("/api/v1/dashboard/shop-floor",
                          headers=auth(tokens, who)).status_code == 200
