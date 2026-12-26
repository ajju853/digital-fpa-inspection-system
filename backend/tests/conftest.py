import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_tmp = tempfile.mkdtemp(prefix="fpa-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["STORAGE_DIR"] = os.path.join(_tmp, "storage")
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
        new_password = effective + "!9"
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


@pytest.fixture(scope="session")
def tokens(client):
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
