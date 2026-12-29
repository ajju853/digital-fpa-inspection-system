import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_tmp = tempfile.mkdtemp(prefix="fpa-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["STORAGE_DIR"] = os.path.join(_tmp, "storage")
# Explicit dev mode: tests use a throwaway SQLite DB, so opt into the
# dev-only AUTO_CREATE_SCHEMA escape hatch (production startup verifies
# the Alembic head instead and refuses this flag).
os.environ["APP_ENV"] = "development"
os.environ["AUTO_CREATE_SCHEMA"] = "1"
os.environ["SEED_DEMO_USERS"] = "1"
os.environ["DEMO_USER_PASSWORD"] = "ChangeMe@123"

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


_CHANGED_PASSWORDS = {}


def login(client, username, password="ChangeMe@123",
          change_password_if_required=True):
    """Log in; if the account must change its password (seeded demo users
    and admin-created users do), change it once and log in again, because
    every data route is blocked until then. The new password is cached so
    repeat logins with the original password keep working in tests."""
    effective = _CHANGED_PASSWORDS.get(username, password)
    r = client.post("/api/v1/auth/login",
                    json={"username": username, "password": effective})
    if r.status_code != 200 and effective != password:
        r = client.post("/api/v1/auth/login",
                        json={"username": username, "password": password})
        effective = password
    assert r.status_code == 200, r.text
    body = r.json()
    if change_password_if_required and body["user"]["must_change_password"]:
        new_password = "Fpa-Test!Quokka-7392-zx"
        changed = client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {body['access_token']}"},
            json={"current_password": effective, "new_password": new_password})
        assert changed.status_code == 200, changed.text
        _CHANGED_PASSWORDS[username] = new_password
        r = client.post("/api/v1/auth/login",
                        json={"username": username, "password": new_password})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["user"]["must_change_password"] is False
    return body


def _reset_auth_rate_limits():
    """Clear the login/password-reset attempt buckets in routers_auth.

    These are process-wide sliding windows (login: 20/min per IP+username)
    separate from app.rate_limit; reset_rate_limits() clears the login
    buckets too since DEF-009, but not the password-reset buckets, so
    this helper still clears both explicitly. On a fast machine the
    full suite logs the same demo users in
    >20 times within one 60s window across modules, and a later module's
    tokens fixture then errors with 429 RATE_LIMITED — speed-dependent
    order-dependence, not a product bug (the limiter itself is exercised
    within single tests, which do all their attempts in one test)."""
    from app import routers_auth
    with routers_auth._login_attempts_lock:
        routers_auth._login_attempts.clear()
    routers_auth._reset_attempts.clear()


@pytest.fixture(scope="module", autouse=True)
def _reset_db_per_module(client):
    """Test isolation: every test module starts from the pristine seeded
    state (41 machines 29/7/5, 20 checkpoints, demo users, default
    settings). Modules mutate global state (extra machines, published
    templates, settings, inspections); without this reset later modules
    fail on earlier modules' leftovers — order-dependence, not product
    bugs. Assertions are unchanged; each module simply gets the same
    starting state it has when run alone."""
    from app.database import Base, SessionLocal, engine
    from app.rate_limit import reset_rate_limits
    from app.routers_platform import _DASHBOARD_CACHE
    from app.seed import seed
    from app.intelligence.common import ensure_defaults

    engine.dispose()
    # FK enforcement is ON for app connections (app/database.py), but
    # quarantine_records.ncr_id <-> ncr_records.quarantine_id is an FK
    # cycle: with linked rows present, DROP TABLE on either side
    # violates the other side's FK, so drop_all cannot order its way
    # out. Disable enforcement for the drop only, on an AUTOCOMMIT
    # connection (the pragma is a no-op inside a transaction), then
    # restore it before the connection returns to the pool.
    with engine.connect().execution_options(
            isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        try:
            Base.metadata.drop_all(bind=conn)
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed(db)
        ensure_defaults(db)
        db.commit()
    finally:
        db.close()
    _DASHBOARD_CACHE.clear()
    # Rate-limit buckets are process-wide; a module must not inherit
    # another module's request counts (finding 4 limiter). This must run
    # here, not only per-test: the module-scoped tokens fixture logs in
    # before any function-scoped fixture gets a chance to reset.
    reset_rate_limits()
    _reset_auth_rate_limits()
    _CHANGED_PASSWORDS.clear()
    yield


@pytest.fixture(autouse=True)
def _reset_rate_limits_per_test():
    """Limit-aware isolation (finding 4): rate-limit buckets are
    process-wide and time-windowed, so a fast module doing 50+
    bulk-import/report calls would otherwise trip production defaults
    depending on machine speed. Each test starts with empty buckets;
    tests that verify limiting tighten limits explicitly."""
    from app.rate_limit import reset_rate_limits
    reset_rate_limits()
    _reset_auth_rate_limits()
    yield
    reset_rate_limits()
    _reset_auth_rate_limits()


@pytest.fixture(scope="module")
def tokens(client, _reset_db_per_module):
    return {name: login(client, name) for name in
            ("admin", "inspector01", "qe01", "qm01")}


def auth(tokens, name):
    return {"Authorization": f"Bearer {tokens[name]['access_token']}"}


PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")


def attach_barcode_photos(client, headers, inspection_id):
    """Upload READY INTERNAL/EXTERNAL/BIN_CARD barcode photos (mandatory
    evidence at submit)."""
    import io
    for btype in ("INTERNAL", "EXTERNAL", "BIN_CARD"):
        p = client.post(f"/api/v1/inspections/{inspection_id}/photos",
                        headers=headers,
                        json={"photo_type": f"BARCODE_{btype}",
                              "content_type": "image/png"})
        assert p.status_code == 201, p.text
        up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                         headers=headers,
                         files={"file": (f"{btype.lower()}.png",
                                         io.BytesIO(PNG_1PX), "image/png")})
        assert up.status_code == 200, up.text
        assert up.json()["upload_status"] == "READY"


def attach_checkpoint_photo(client, headers, inspection_id, checkpoint_id):
    """Upload a READY CHECKPOINT photo for one checkpoint (mandatory
    evidence for every NG checkpoint at submit, DEF-002)."""
    import io
    p = client.post(f"/api/v1/inspections/{inspection_id}/photos",
                    headers=headers,
                    json={"photo_type": "CHECKPOINT",
                          "checkpoint_id": checkpoint_id,
                          "content_type": "image/png"})
    assert p.status_code == 201, p.text
    up = client.post(f"/api/v1/photos/{p.json()['id']}/upload",
                     headers=headers,
                     files={"file": ("checkpoint.png",
                                     io.BytesIO(PNG_1PX), "image/png")})
    assert up.status_code == 200, up.text
    assert up.json()["upload_status"] == "READY"
    return p.json()["id"]


def fill_unset_checkpoints(client, headers, inspection_id, version):
    """Answer every still-UNSET checkpoint OK (all 20 required checkpoints
    must have a verdict at submit). Returns the new version."""
    detail = client.get(f"/api/v1/inspections/{inspection_id}",
                        headers=headers).json()
    unset = [c for c in detail["checkpoints"] if not c["result_value"]]
    if not unset:
        return version
    r = client.put(f"/api/v1/inspections/{inspection_id}/checkpoints",
                   headers=headers,
                   json={"results": [{"checkpoint_id": c["checkpoint_id"],
                                      "result_value": "OK"} for c in unset],
                         "expected_version": version})
    assert r.status_code == 200, r.text
    return r.json()["version"]
