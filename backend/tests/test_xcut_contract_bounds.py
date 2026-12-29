"""Cross-cutting API contract regressions (null/contract sweep).

Each test pins a bug found by sweeping all GET endpoints x 4 roles +
unauthenticated and probing validation bounds on an isolated DB:
case-variant duplicate master codes, gauge strings wider than their
DB columns, lax type coercion on optimistic-lock versions and
measurement values, invalid supplier email, and OpenAPI documenting
401/403 for body-token auth routes that never return them.
"""
from tests.conftest import auth


def _area_id(client, tokens):
    r = client.get("/api/v1/production-areas", headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    return r.json()[0]["id"]


def test_machine_code_case_variant_duplicate_rejected(client, tokens):
    # ASM-01 is seeded; asm-01 used to create a look-alike machine.
    r = client.post("/api/v1/machines", headers=auth(tokens, "admin"),
                    json={"area_id": _area_id(client, tokens),
                          "code": "asm-01", "name": "Look alike"})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"]["fields"]["code"] == ["duplicate"]


def test_part_number_case_variant_duplicate_rejected(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                    json={"part_number": "demo-pn-0001", "name": "Look alike"})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"]["fields"]["part_number"] == ["duplicate"]


def test_revision_code_case_variant_duplicate_rejected(client, tokens):
    parts = client.get("/api/v1/parts", headers=auth(tokens, "admin")).json()
    part = parts["data"][0]
    existing = part["revisions"][0]["revision_code"]
    r = client.post(f"/api/v1/parts/{part['id']}/revisions",
                    headers=auth(tokens, "admin"),
                    json={"revision_code": existing.swapcase()})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"]["fields"]["revision_code"] == ["duplicate"]


def test_gauge_strings_bounded_by_column_width(client, tokens):
    base = {"code": "XCUT-G1", "name": "Gauge", "gauge_type": "VERNIER"}
    for field, value in [("code", "G" * 65), ("name", "n" * 256),
                         ("gauge_type", "t" * 129),
                         ("serial_number", "s" * 129),
                         ("range_unit", "u" * 33),
                         ("certificate_number", "c" * 129)]:
        r = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"),
                        json={**base, field: value})
        assert r.status_code == 422, (field, r.text)


def test_supplier_email_must_be_a_mailbox(client, tokens):
    r = client.post("/api/v1/sqm/suppliers", headers=auth(tokens, "qm01"),
                    json={"legal_name": "Xcut Supplier", "email": "nope"})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/sqm/suppliers", headers=auth(tokens, "qm01"),
                    json={"legal_name": "Xcut Supplier 2",
                          "email": " QA@Xcut.Example "})
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "qa@xcut.example"


def _draft(client, tokens):
    machines = client.get("/api/v1/machines?page_size=1",
                          headers=auth(tokens, "admin")).json()["data"]
    parts = client.get("/api/v1/parts", headers=auth(tokens, "admin")).json()
    r = client.post("/api/v1/inspections",
                    headers=auth(tokens, "inspector01"),
                    json={"machine_id": machines[0]["id"],
                          "part_revision_id":
                              parts["data"][0]["revisions"][0]["id"]})
    assert r.status_code == 201, r.text
    return r.json()


def test_expected_version_and_numeric_value_are_strict(client, tokens):
    insp = _draft(client, tokens)
    ck = insp["checkpoints"][0]["checkpoint_id"]
    url = f"/api/v1/inspections/{insp['id']}/checkpoints"
    headers = auth(tokens, "inspector01")
    for bad_version in (str(insp["version"]), float(insp["version"]), True):
        r = client.put(url, headers=headers, json={
            "results": [{"checkpoint_id": ck, "result_value": "OK"}],
            "expected_version": bad_version})
        assert r.status_code == 422, (bad_version, r.text)
    for bad_numeric in ("5.5", True):
        r = client.put(url, headers=headers, json={
            "results": [{"checkpoint_id": ck, "result_value": "OK",
                         "numeric_value": bad_numeric}],
            "expected_version": insp["version"]})
        assert r.status_code == 422, (bad_numeric, r.text)
    # The real integer version + numeric measurement still work.
    r = client.put(url, headers=headers, json={
        "results": [{"checkpoint_id": ck, "result_value": "OK",
                     "numeric_value": 5.5}],
        "expected_version": insp["version"]})
    assert r.status_code == 200, r.text


def test_openapi_body_token_auth_routes_do_not_document_401_403(client):
    spec = client.get("/openapi.json").json()
    for path in ("/api/v1/auth/forgot-password",
                 "/api/v1/auth/reset-password",
                 "/api/v1/auth/logout"):
        codes = spec["paths"][path]["post"]["responses"]
        assert "401" not in codes and "403" not in codes, (path, codes)
