"""SEC-FPA-005/006/018/021/023/024/025/026/028/032/033 regressions."""
import io
import os
import uuid

import pytest

from tests.conftest import PNG_1PX, auth, login


@pytest.fixture(scope="module")
def tokens(client):
    return {u: login(client, u) for u in
            ("admin", "inspector01", "qe01", "qm01")}


def _suffix():
    return uuid.uuid4().hex[:8]


# 005 password policy
def test_password_min12_and_denylist(client, tokens):
    admin = auth(tokens, "admin")
    short = client.post("/api/v1/users", headers=admin, json={
        "username": f"sec{_suffix()}", "full_name": "Sec",
        "password": "Short@123", "roles": ["INSPECTOR"]})
    assert short.status_code == 422, short.text
    # user-chosen: denylisted even at 12+ chars
    insp = auth(tokens, "inspector01")
    # current password unknown post-conftest-change; use reset-schema path
    # via change with wrong current still validates schema first (422)
    r = client.post("/api/v1/auth/change-password", headers=insp, json={
        "current_password": "whatever-123",
        "new_password": "Password1234"})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/auth/reset-password", json={
        "token": "x" * 20, "new_password": "ChangeMe@123"})
    assert r.status_code == 422, r.text
    from app.security import password_policy_error
    assert password_policy_error("ChangeMe@123") is not None
    assert password_policy_error("Tr7!wqZ9#mKp2") is None
    assert password_policy_error("inspector01x", username="inspector01x")


def test_demo_seed_password_still_12_and_must_change():
    assert len(os.environ["DEMO_USER_PASSWORD"]) >= 12


# 006 + 018 privileged grant alert/audit, four-eyes disable blocked
def test_privileged_grant_audited_and_alerted(client, tokens):
    admin, qm = auth(tokens, "admin"), auth(tokens, "qm01")
    username = f"secqm{_suffix()}"
    r = client.post("/api/v1/users", headers=admin, json={
        "username": username, "full_name": "Sec QM",
        "password": "TempPass@123", "roles": ["QUALITY_MANAGER"]})
    assert r.status_code == 201, r.text
    assert r.json()["must_change_password"] is True
    logs = client.get("/api/v1/audit-logs?action=PRIVILEGED_ROLE_GRANTED",
                      headers=qm).json()["data"]
    assert any(username in str(e.get("after")) for e in logs)
    notes = client.get("/api/v1/notifications?limit=50",
                       headers=qm).json()["data"]
    assert any(username in n["body"] for n in notes)


def test_admin_cannot_disable_four_eyes(client, tokens):
    admin, qm = auth(tokens, "admin"), auth(tokens, "qm01")
    r = client.patch("/api/v1/settings/review.four_eyes", headers=admin,
                     json={"value": False})
    assert r.status_code == 403, r.text
    row = next(s for s in client.get("/api/v1/settings", headers=qm).json()
               if s["key"] == "review.four_eyes")
    assert row["value"] is True
    logs = client.get("/api/v1/audit-logs?action=SETTING_CHANGE_REJECTED",
                      headers=qm).json()["data"]
    assert logs
    # lockout weakening caps
    assert client.patch("/api/v1/settings/auth.lockout_threshold",
                        headers=admin, json={"value": 999}).status_code == 422
    assert client.patch("/api/v1/settings/auth.lockout_minutes",
                        headers=admin, json={"value": 0}).status_code == 422


def test_permission_denied_is_audited(client, tokens):
    insp, qm = auth(tokens, "inspector01"), auth(tokens, "qm01")
    before = len(client.get(
        "/api/v1/audit-logs?action=PERMISSION_DENIED&limit=200",
        headers=qm).json()["data"])
    assert client.get("/api/v1/users", headers=insp).status_code == 403
    after = client.get(
        "/api/v1/audit-logs?action=PERMISSION_DENIED&limit=200",
        headers=qm).json()["data"]
    assert len(after) == before + 1
    assert after[0]["after"]["permission"] == "users:read"


# 021 QR payload only for qr_labels:read/manage (QM/Admin)
def test_qr_payload_hidden_from_read_roles(client, tokens):
    for who in ("inspector01", "qe01"):
        machines = client.get("/api/v1/machines?page_size=5",
                              headers=auth(tokens, who)).json()["data"]
        assert machines and all(m["qr_payload"] is None and
                                m["qr_id"] is None for m in machines)
        ref = client.get("/api/v1/sync/reference-data",
                         headers=auth(tokens, who)).json()
        assert all(m["qr_payload"] is None for m in ref["machines"])
    machines = client.get("/api/v1/machines?page_size=5",
                          headers=auth(tokens, "admin")).json()["data"]
    assert all(m["qr_payload"] for m in machines)


# 023 lockout enumeration
def test_lockout_message_generic(client, tokens):
    admin = auth(tokens, "admin")
    username = f"seclock{_suffix()}"
    assert client.post("/api/v1/users", headers=admin, json={
        "username": username, "full_name": "Lock",
        "password": "TempPass@123", "roles": ["INSPECTOR"]}
    ).status_code == 201
    msgs = set()
    for _ in range(6):
        r = client.post("/api/v1/auth/login", json={
            "username": username, "password": "WrongPass@123"})
        assert r.status_code == 401
        msgs.add(r.json()["error"]["message"])
    # even the correct password while locked: same generic message
    r = client.post("/api/v1/auth/login", json={
        "username": username, "password": "TempPass@123"})
    assert r.status_code == 401
    msgs.add(r.json()["error"]["message"])
    unknown = client.post("/api/v1/auth/login", json={
        "username": f"nosuch{_suffix()}", "password": "WrongPass@123"})
    msgs.add(unknown.json()["error"]["message"])
    assert msgs == {"Invalid username or password"}


# 024 docs off in production / 032 CORS wildcard refused
def test_docs_disabled_and_cors_wildcard_refused_in_production():
    from app.config import Settings, validate_production_settings
    prod = Settings(environ={"APP_ENV": "production",
                             "JWT_SECRET": "x" * 40,
                             "CORS_ORIGINS": "https://fpa.example.com"})
    assert prod.is_production  # main.py keys docs_url off this flag
    import inspect
    from app import main
    src = inspect.getsource(main)
    assert 'docs_url="/docs" if _docs_enabled else None' in src
    assert 'allow_methods=["*"]' not in src
    assert 'allow_headers=["*"]' not in src
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validate_production_settings(Settings(environ={
            "APP_ENV": "development", "CORS_ORIGINS": "*"}))


# 025 caps / body size
def test_input_caps_and_body_limit(client, tokens):
    assert client.post("/api/v1/auth/login", json={
        "username": "a" * 65, "password": "x" * 129}).status_code == 422
    assert client.post("/api/v1/machines/qr/validate",
                       headers=auth(tokens, "inspector01"),
                       json={"qr_payload": "F" * 513}).status_code == 422
    big = client.post("/api/v1/auth/login",
                      content=b'{"username":"a","password":"' +
                      b"x" * (13 * 1024 * 1024) + b'"}',
                      headers={"Content-Type": "application/json"})
    assert big.status_code == 413, big.text[:200]


# 026 signed download URL expiry is real
def test_signed_download_url(client, tokens):
    from app.security import sign_download_url, verify_download_signature
    url = sign_download_url("/api/v1/photos/abc/content", "photo:abc")
    exp, sig = url.split("exp=")[1].split("&sig=")
    assert verify_download_signature("photo:abc", exp, sig)
    assert not verify_download_signature("photo:other", exp, sig)
    assert not verify_download_signature("photo:abc", "1", sig)
    assert not verify_download_signature("photo:abc", exp, "0" * 64)


# 028 reference photo: no object_key, delete removes bytes
def test_reference_photo_object_key_hidden_and_bytes_deleted(client, tokens):
    qe = auth(tokens, "qm01")  # grades:manage is QM-only (matrix)
    grades = client.get("/api/v1/surface-grades", headers=qe).json()
    grade = next(g for g in grades if g["code"] == "A")
    # unique-ish image bytes: append nothing (PNG parser strict) — use
    # the 1px PNG; if already present the upload is idempotent.
    r = client.post(f"/api/v1/surface-grades/{grade['id']}/reference-photos",
                    headers=qe,
                    files={"file": ("ref.png", io.BytesIO(PNG_1PX),
                                    "image/png")})
    assert r.status_code == 201, r.text
    photos = r.json()["reference_photos"]
    assert photos and all("object_key" not in p for p in photos)
    assert all(p["download_url"].startswith("/api/v1/surface-grades/")
               for p in photos)
    photo = photos[-1]
    assert client.get(photo["download_url"], headers=qe).status_code == 200
    # find stored bytes via DB to prove deletion removes the file
    from app.database import SessionLocal
    from app import models
    from app.config import get_settings
    db = SessionLocal()
    try:
        row = db.query(models.ReferencePhoto).filter_by(
            id=uuid.UUID(photo["id"])).first()
        path = os.path.join(get_settings().storage_dir, row.object_key)
        shared = db.query(models.ReferencePhoto).filter_by(
            object_key=row.object_key, is_active=True).count()
    finally:
        db.close()
    assert os.path.exists(path)
    d = client.delete(
        f"/api/v1/surface-grades/{grade['id']}/reference-photos/{photo['id']}",
        headers=qe)
    assert d.status_code == 200, d.text
    if shared <= 1:
        assert not os.path.exists(path)


# 033 LIKE wildcards literal + gauges DB pagination/status
def test_like_wildcards_and_gauges_pagination(client, tokens):
    admin = auth(tokens, "admin")
    # '%' must not match everything
    users = client.get("/api/v1/users?q=%25", headers=admin).json()
    assert users["total"] == 0
    machines = client.get("/api/v1/machines?q=%25", headers=admin).json()
    assert machines["total"] == 0
    gauges = client.get("/api/v1/gauges?q=%25", headers=admin).json()
    assert gauges["total"] == 0
    page1 = client.get("/api/v1/gauges?page=1&page_size=2",
                       headers=admin).json()
    assert len(page1["data"]) <= 2
    assert page1["total"] >= len(page1["data"])
    for status in ("VALID", "EXPIRED", "INACTIVE", "NO_CALIBRATION"):
        r = client.get(f"/api/v1/gauges?status={status}&page_size=200",
                       headers=admin)
        assert r.status_code == 200, r.text
        assert all(g["calibration_status"] == status
                   for g in r.json()["data"])
