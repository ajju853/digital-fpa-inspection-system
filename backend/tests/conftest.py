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


def login(client, username, password="ChangeMe@123"):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="session")
def tokens(client):
    return {name: login(client, name) for name in
            ("admin", "inspector01", "qe01", "qm01")}


def auth(tokens, name):
    return {"Authorization": f"Bearer {tokens[name]['access_token']}"}
