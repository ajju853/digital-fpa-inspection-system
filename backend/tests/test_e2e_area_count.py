"""Regression E2E-BUG-1 (found by full-app E2E journeys on seeded DEMO data):
area machine_count included INACTIVE machines, so deactivating a machine
inflated the Moulding count from 29 to 30 in mobile/web area lists."""
from tests.conftest import auth


def test_area_machine_count_excludes_inactive(client, tokens):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "admin")).json()
    moulding = next(a for a in areas if a["code"] == "MOULDING")
    before = moulding["machine_count"]

    created = client.post("/api/v1/machines", headers=auth(tokens, "admin"),
                          json={"area_id": moulding["id"], "code": "E2E-COUNT-1",
                                "name": "E2E Count Machine (DEMO)"})
    assert created.status_code == 201, created.text
    mid = created.json()["id"]

    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "admin")).json()
    assert next(a for a in areas if a["code"] == "MOULDING")["machine_count"] == before + 1

    r = client.patch(f"/api/v1/machines/{mid}", headers=auth(tokens, "admin"),
                     json={"is_active": False})
    assert r.status_code == 200, r.text

    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "admin")).json()
    assert next(a for a in areas if a["code"] == "MOULDING")["machine_count"] == before
