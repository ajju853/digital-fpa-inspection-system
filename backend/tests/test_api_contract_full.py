"""End-to-end API contract tests for every /api/v1 route.

Ajju's mandate: har API ka response proper check karo — status codes,
fields, types, error format, contract ke hisaab se; koi route bina
contract case ke na rahe.

How coverage is enforced
-------------------------
Every success-shape test registers the route(s) it exercises with the
``@contract_case(method, path)`` decorator. ``test_route_coverage_meta``
enumerates the route inventory from the OpenAPI document (NOT
``app.routes`` — QA-10: lazy router inclusion makes that vacuous on this
FastAPI version) and fails if any OpenAPI operation lacks a registered
case, or if a registered case names a route that no longer exists.
Adding a route without a contract case therefore turns CI red.

On top of the per-route success cases, parametrized sweeps verify, for
every route where applicable: no-auth -> 401, wrong role -> 403,
invalid payload -> 422, unknown id -> 404 — always in the standard
error envelope ``{error: {code, message, details, request_id}}`` with
an ``X-Request-Id`` header (docs/API-CONTRACT-AND-PERFORMANCE.md §1.2).

Known contract breaks were encoded as ``xfail(strict=True)``
(GAP-C1..C6); all six were fixed 2026-12-26 and the markers removed —
see the Resolution section of docs/API-CONTRACT-REPORT.md. The gap
tests at the end of this file now pin the fixed behaviour.

Shapes asserted here are the *actual* wire shapes (verified against
backend/app/schemas.py + serializers.py), with strict types: UUIDs are
UUID strings, numbers are JSON numbers (never strings, never bool),
booleans are bool, enums stay inside their closed sets, nullable
fields are present-and-null rather than absent.
"""
import io
import re
import uuid
from datetime import datetime

import pytest

from app.main import app
from tests.conftest import attach_barcode_photos, auth, login

# ---------------------------------------------------------------- registry
CONTRACT_CASES: dict[tuple[str, str], str] = {}


def contract_case(method: str, path: str):
    """Register that the decorated test exercises (method, path) success."""
    def deco(fn):
        key = (method.upper(), path)
        assert key not in CONTRACT_CASES, f"duplicate contract case {key}"
        CONTRACT_CASES[key] = fn.__name__
        return fn
    return deco


PUBLIC_ROUTES = {
    ("GET", "/api/v1/health"), ("GET", "/api/v1/ready"),
    ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/refresh"),
}
HTTP_METHODS = ("get", "post", "put", "patch", "delete")
DUMMY = "00000000-0000-0000-0000-000000000001"


def openapi_operations():
    paths = app.openapi()["paths"]
    ops = {(m.upper(), p) for p, item in paths.items()
           if p.startswith("/api/v1")
           for m in item if m in HTTP_METHODS}
    assert len(ops) >= 60, (
        f"Only {len(ops)} /api/v1 operations in OpenAPI — enumeration is "
        "broken and contract tests would be vacuous (QA-10)")
    return ops


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}",
                  lambda m: "retention.years" if m.group(0) == "{key}" else DUMMY,
                  path)


# ---------------------------------------------------------------- helpers
def uniq(prefix="CT"):
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def assert_keys(obj, expected, ctx=""):
    assert isinstance(obj, dict), f"{ctx} expected object, got {type(obj)}"
    assert set(obj.keys()) == set(expected), (
        f"{ctx} keys {sorted(obj.keys())} != {sorted(expected)}")


def assert_uuid(value, ctx=""):
    assert isinstance(value, str), f"{ctx} id must be string, got {value!r}"
    uuid.UUID(value)  # raises unless canonical UUID string


def assert_iso(value, ctx=""):
    assert isinstance(value, str), f"{ctx} timestamp must be string: {value!r}"
    datetime.fromisoformat(value.replace("Z", "+00:00"))


def assert_int(value, ctx=""):
    assert isinstance(value, int) and not isinstance(value, bool), (
        f"{ctx} must be JSON int, got {value!r}")


def assert_number(value, ctx=""):
    assert isinstance(value, (int, float)) and not isinstance(value, bool), (
        f"{ctx} must be JSON number, got {value!r}")


def assert_bool(value, ctx=""):
    assert isinstance(value, bool), f"{ctx} must be bool, got {value!r}"


def assert_str_or_none(value, ctx=""):
    assert value is None or isinstance(value, str), f"{ctx}: {value!r}"


def assert_error(resp, status, code=None):
    assert resp.status_code == status, resp.text
    assert resp.headers.get("x-request-id"), "error must carry X-Request-Id"
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert_keys(body, {"error"}, "error envelope")
    err = body["error"]
    assert_keys(err, {"code", "message", "details", "request_id"}, "error body")
    assert isinstance(err["code"], str) and re.fullmatch(r"[A-Z0-9_]+", err["code"])
    assert isinstance(err["message"], str) and err["message"]
    assert isinstance(err["details"], dict)
    assert isinstance(err["request_id"], str) and err["request_id"]
    if code is not None:
        assert err["code"] == code, err
    return err


def assert_ok(resp, status=200):
    assert resp.status_code == status, resp.text
    assert resp.headers.get("x-request-id"), "response must carry X-Request-Id"
    return resp


def assert_message(resp, status=200):
    body = assert_ok(resp, status).json()
    assert_keys(body, {"message"}, "MessageOut")
    assert isinstance(body["message"], str) and body["message"]
    return body


def assert_page(body, ctx="page"):
    # Actual envelope is data/total/page/page_size (docs example said
    # "items"; the wire shape below is what clients depend on).
    assert_keys(body, {"data", "total", "page", "page_size"}, ctx)
    assert isinstance(body["data"], list)
    assert_int(body["total"], f"{ctx}.total")
    assert_int(body["page"], f"{ctx}.page")
    assert_int(body["page_size"], f"{ctx}.page_size")
    assert body["total"] >= len(body["data"])


def assert_cursor_page(body, ctx="cursor page"):
    assert_keys(body, {"data", "next_cursor", "has_more"}, ctx)
    assert isinstance(body["data"], list)
    assert body["next_cursor"] is None or isinstance(body["next_cursor"], str)
    assert_bool(body["has_more"], f"{ctx}.has_more")
    if body["has_more"]:
        assert body["next_cursor"], "has_more=True requires a next_cursor"


USER_KEYS = {"id", "username", "full_name", "email", "employee_id",
             "is_active", "must_change_password", "roles", "permissions"}
ROLES = {"INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR"}
INSPECTION_STATUSES = {"DRAFT", "PENDING", "SUBMITTED", "APPROVED",
                       "REJECTED", "UNDER_REVIEW", "CLOSED"}


def assert_user_out(u, ctx="user"):
    assert_keys(u, USER_KEYS, ctx)
    assert_uuid(u["id"], ctx)
    assert isinstance(u["username"], str) and u["username"]
    assert isinstance(u["full_name"], str)
    assert_str_or_none(u["email"], ctx)
    assert_str_or_none(u["employee_id"], ctx)
    assert_bool(u["is_active"], ctx)
    assert_bool(u["must_change_password"], ctx)
    assert isinstance(u["roles"], list) and set(u["roles"]) <= ROLES
    assert isinstance(u["permissions"], list)
    assert all(isinstance(p, str) and ":" in p for p in u["permissions"])


def assert_token_response(body, ctx="token"):
    assert_keys(body, {"access_token", "token_type", "expires_in",
                       "refresh_token", "user"}, ctx)
    assert isinstance(body["access_token"], str) and len(body["access_token"]) > 20
    assert body["token_type"] == "bearer"
    assert_int(body["expires_in"], "expires_in")
    assert body["expires_in"] > 0
    assert isinstance(body["refresh_token"], str) and body["refresh_token"]
    assert_user_out(body["user"], f"{ctx}.user")


AREA_KEYS = {"id", "code", "name", "is_active", "sort_order", "machine_count"}


def assert_area_out(a, ctx="area"):
    assert_keys(a, AREA_KEYS, ctx)
    assert_uuid(a["id"], ctx)
    assert isinstance(a["code"], str) and isinstance(a["name"], str)
    assert_bool(a["is_active"], ctx)
    assert_int(a["sort_order"], ctx)
    assert_int(a["machine_count"], ctx)


MACHINE_KEYS = {"id", "code", "name", "description", "is_active", "version",
                "area", "area_name", "qr_payload", "qr_id"}


def assert_machine_out(m, ctx="machine"):
    assert_keys(m, MACHINE_KEYS, ctx)
    assert_uuid(m["id"], ctx)
    assert isinstance(m["code"], str) and isinstance(m["name"], str)
    assert_str_or_none(m["description"], ctx)
    assert_bool(m["is_active"], ctx)
    assert_int(m["version"], ctx)
    if m["area"] is not None:
        assert_area_out(m["area"], f"{ctx}.area")
    assert_str_or_none(m["area_name"], ctx)
    if m["qr_payload"] is not None:
        assert re.fullmatch(r"FPA1:[0-9a-f-]{36}:[0-9a-f]{4}", m["qr_payload"])
    # qr_id (revoke identifier, GAP-C2) is present exactly with qr_payload.
    assert (m["qr_payload"] is None) == (m["qr_id"] is None), m
    if m["qr_id"] is not None:
        assert_uuid(m["qr_id"], f"{ctx}.qr_id")
        assert m["qr_id"] != m["qr_payload"].split(":")[1]


PART_KEYS = {"id", "part_number", "name", "description", "is_active",
             "version", "revisions"}


def assert_part_out(p, ctx="part"):
    assert_keys(p, PART_KEYS, ctx)
    assert_uuid(p["id"], ctx)
    assert isinstance(p["part_number"], str) and isinstance(p["name"], str)
    assert_str_or_none(p["description"], ctx)
    assert_bool(p["is_active"], ctx)
    assert_int(p["version"], ctx)
    assert isinstance(p["revisions"], list)
    for rev in p["revisions"]:
        assert_keys(rev, {"id", "revision_code", "is_current"}, f"{ctx}.revision")
        assert_uuid(rev["id"], ctx)
        assert isinstance(rev["revision_code"], str)
        assert_bool(rev["is_current"], ctx)


CHECKPOINT_VERSION_KEYS = {
    "id", "checkpoint_id", "code", "label", "instruction",
    "acceptance_criteria", "result_type", "is_required", "is_enabled",
    "sort_order", "numeric_min", "numeric_max", "unit", "select_options",
    "ng_values", "photo_required", "config"}
RESULT_TYPES = {"PASS_FAIL", "NUMERIC", "TEXT", "SELECT", "GRADE"}


def assert_checkpoint_version_out(cv, ctx="checkpoint_version"):
    assert_keys(cv, CHECKPOINT_VERSION_KEYS, ctx)
    assert_uuid(cv["id"], ctx)
    assert_uuid(cv["checkpoint_id"], ctx)
    assert isinstance(cv["code"], str)
    assert isinstance(cv["label"], str)
    assert_str_or_none(cv["instruction"], ctx)
    assert_str_or_none(cv["acceptance_criteria"], ctx)
    assert cv["result_type"] in RESULT_TYPES, cv["result_type"]
    assert_bool(cv["is_required"], ctx)
    assert_bool(cv["is_enabled"], ctx)
    assert_int(cv["sort_order"], ctx)
    for f in ("numeric_min", "numeric_max"):
        assert cv[f] is None or isinstance(cv[f], (int, float)), (ctx, f, cv[f])
    assert_str_or_none(cv["unit"], ctx)
    assert cv["select_options"] is None or isinstance(cv["select_options"], list)
    assert cv["ng_values"] is None or isinstance(cv["ng_values"], list)
    assert_bool(cv["photo_required"], ctx)
    assert isinstance(cv["config"], dict)


TEMPLATE_VERSION_KEYS = {"id", "template_id", "version_number", "status",
                         "rule_set", "rule_set_version", "change_note",
                         "checkpoints"}


def assert_template_version_out(tv, ctx="template_version"):
    assert_keys(tv, TEMPLATE_VERSION_KEYS, ctx)
    assert_uuid(tv["id"], ctx)
    assert_uuid(tv["template_id"], ctx)
    assert_int(tv["version_number"], ctx)
    assert tv["status"] in {"DRAFT", "PUBLISHED", "RETIRED"}
    assert isinstance(tv["rule_set"], dict)
    assert_int(tv["rule_set_version"], ctx)
    assert_str_or_none(tv["change_note"], ctx)
    assert isinstance(tv["checkpoints"], list)
    for cv in tv["checkpoints"]:
        assert_checkpoint_version_out(cv, f"{ctx}.checkpoint")


TEMPLATE_KEYS = {"id", "code", "name", "description", "area_id", "part_id",
                 "is_active", "published_version"}


def assert_template_out(t, ctx="template"):
    assert_keys(t, TEMPLATE_KEYS, ctx)
    assert_uuid(t["id"], ctx)
    assert isinstance(t["code"], str) and isinstance(t["name"], str)
    assert_str_or_none(t["description"], ctx)
    for f in ("area_id", "part_id"):
        assert t[f] is None or _is_uuid(t[f]), (ctx, f)
    assert_bool(t["is_active"], ctx)
    if t["published_version"] is not None:
        assert_template_version_out(t["published_version"], f"{ctx}.published")


def _is_uuid(v):
    try:
        uuid.UUID(v)
        return True
    except (ValueError, AttributeError, TypeError):
        return False


GRADE_KEYS = {"id", "code", "label", "description", "sort_order",
              "is_active", "reference_photos"}


def assert_grade_out(g, ctx="grade"):
    assert_keys(g, GRADE_KEYS, ctx)
    assert_uuid(g["id"], ctx)
    assert isinstance(g["code"], str) and isinstance(g["label"], str)
    assert_str_or_none(g["description"], ctx)
    assert_int(g["sort_order"], ctx)
    assert_bool(g["is_active"], ctx)
    assert isinstance(g["reference_photos"], list)
    for p in g["reference_photos"]:
        assert_keys(p, {"id", "object_key", "caption", "content_type",
                        "part_id", "area_id"}, f"{ctx}.reference_photo")
        assert_uuid(p["id"], ctx)
        assert isinstance(p["object_key"], str)
        assert isinstance(p["content_type"], str)


INSPECTION_KEYS = {
    "id", "inspection_number", "status", "version", "revision_number",
    "machine_id", "area_id", "part_revision_id", "template_version_id",
    "inspector_id", "surface_grade_id", "grade_note", "batch_lot",
    "status_reasons", "submitted_at", "created_at", "updated_at",
    "machine", "part", "inspector", "machine_name", "inspector_name",
    "area_name", "checkpoints", "barcodes", "photos", "reviews"}


def assert_inspection_out(i, ctx="inspection"):
    assert_keys(i, INSPECTION_KEYS, ctx)
    assert_uuid(i["id"], ctx)
    assert_str_or_none(i["inspection_number"], ctx)
    assert i["status"] in INSPECTION_STATUSES, i["status"]
    assert_int(i["version"], ctx)
    assert_int(i["revision_number"], ctx)
    for f in ("machine_id", "area_id", "part_revision_id",
              "template_version_id", "inspector_id"):
        assert_uuid(i[f], f"{ctx}.{f}")
    assert i["surface_grade_id"] is None or _is_uuid(i["surface_grade_id"])
    assert_str_or_none(i["grade_note"], ctx)
    assert_str_or_none(i["batch_lot"], ctx)
    assert isinstance(i["status_reasons"], list)
    for reason in i["status_reasons"]:
        assert isinstance(reason, dict)
        assert isinstance(reason.get("code"), str) and reason["code"]
        assert isinstance(reason.get("message"), str)
    assert i["submitted_at"] is None or _iso_ok(i["submitted_at"])
    assert_iso(i["created_at"], f"{ctx}.created_at")
    assert_iso(i["updated_at"], f"{ctx}.updated_at")
    if i["machine"] is not None:
        assert_keys(i["machine"], {"id", "code", "name"}, f"{ctx}.machine")
        assert_uuid(i["machine"]["id"], ctx)
    if i["part"] is not None:
        assert_keys(i["part"], {"id", "part_number", "name", "revision_code",
                                "part_revision_id"}, f"{ctx}.part")
        assert_uuid(i["part"]["id"], ctx)
        assert_uuid(i["part"]["part_revision_id"], ctx)
    if i["inspector"] is not None:
        assert_keys(i["inspector"], {"id", "full_name", "username"},
                    f"{ctx}.inspector")
        assert_uuid(i["inspector"]["id"], ctx)
    for f in ("machine_name", "inspector_name", "area_name"):
        assert_str_or_none(i[f], f"{ctx}.{f}")
    for cp in i["checkpoints"]:
        assert_keys(cp, {"id", "checkpoint_id", "code", "label", "result_type",
                         "is_required", "is_enabled", "sort_order",
                         "photo_required", "result_value", "numeric_value",
                         "verdict", "remark", "snapshot"}, f"{ctx}.checkpoint")
        assert_uuid(cp["id"], ctx)
        assert_uuid(cp["checkpoint_id"], ctx)
        assert cp["result_type"] is None or cp["result_type"] in RESULT_TYPES
        assert cp["verdict"] in {"PASS", "NG", "NA", "UNSET"}
        assert cp["numeric_value"] is None or isinstance(
            cp["numeric_value"], (int, float))
        assert isinstance(cp["snapshot"], dict)
    for b in i["barcodes"]:
        assert_keys(b, {"id", "barcode_type", "value", "normalized_value",
                        "scan_source", "manual_reason", "validation_status",
                        "scanned_at"}, f"{ctx}.barcode")
        assert_uuid(b["id"], ctx)
        assert b["barcode_type"] in {"INTERNAL", "EXTERNAL", "BIN_CARD"}
        assert b["scan_source"] in {"SCAN", "MANUAL"}
        assert b["validation_status"] in {
            "VALID", "INVALID_FORMAT", "DUPLICATE_WARNING", "UNCHECKED"}
        assert isinstance(b["value"], str)
    for p in i["photos"]:
        assert_keys(p, {"id", "checkpoint_id", "photo_type", "content_type",
                        "size_bytes", "sha256", "upload_status", "caption"},
                    f"{ctx}.photo")
        assert_uuid(p["id"], ctx)
        assert_int(p["size_bytes"], ctx)
        assert p["upload_status"] in {
            "PENDING_UPLOAD", "UPLOADING", "READY", "QUARANTINED", "FAILED"}
    for r in i["reviews"]:
        assert_keys(r, {"id", "reviewer_id", "action", "from_status",
                        "to_status", "reason_code", "comment", "created_at"},
                    f"{ctx}.review")
        assert_uuid(r["id"], ctx)
        assert r["action"] in {"APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION",
                               "CLOSE", "ESCALATE", "COMMENT"}
        assert r["from_status"] in INSPECTION_STATUSES
        assert r["to_status"] in INSPECTION_STATUSES
        assert_iso(r["created_at"], ctx)


def _iso_ok(v):
    try:
        datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


PHOTO_KEYS = {"id", "inspection_id", "checkpoint_id", "photo_type",
              "content_type", "size_bytes", "sha256", "upload_status",
              "caption", "upload_url", "created_at"}


def assert_photo_out(p, ctx="photo"):
    assert_keys(p, PHOTO_KEYS, ctx)
    assert_uuid(p["id"], ctx)
    assert_uuid(p["inspection_id"], ctx)
    assert p["checkpoint_id"] is None or _is_uuid(p["checkpoint_id"])
    assert isinstance(p["photo_type"], str)
    assert p["content_type"] in {"image/jpeg", "image/png", "image/webp"}
    assert_int(p["size_bytes"], ctx)
    assert p["sha256"] is None or re.fullmatch(r"[0-9a-f]{64}", p["sha256"])
    assert p["upload_status"] in {
        "PENDING_UPLOAD", "UPLOADING", "READY", "QUARANTINED", "FAILED"}
    assert_str_or_none(p["caption"], ctx)
    assert_str_or_none(p["upload_url"], ctx)
    assert_iso(p["created_at"], ctx)


def assert_download_url(body, ctx="download-url"):
    assert_keys(body, {"url", "expires_in_seconds"}, ctx)
    assert isinstance(body["url"], str) and body["url"].startswith("/api/v1/")
    assert_int(body["expires_in_seconds"], ctx)
    assert body["expires_in_seconds"] > 0


PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")


# ------------------------------------------------------- scenario builders
def make_area_id(client, tokens):
    areas = assert_ok(client.get("/api/v1/production-areas",
                                 headers=auth(tokens, "inspector01"))).json()
    return areas[0]["id"]


def make_machine(client, tokens):
    r = client.post("/api/v1/machines", headers=auth(tokens, "qm01"), json={
        "area_id": make_area_id(client, tokens), "code": uniq("CTM")[:32],
        "name": "Contract Test Machine"})
    return assert_ok(r, 201).json()


def make_part(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "qm01"), json={
        "part_number": uniq("PN"), "name": "Contract Test Part",
        "revision_code": "A"})
    return assert_ok(r, 201).json()


def make_draft(client, tokens):
    machine, part = make_machine(client, tokens), make_part(client, tokens)
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"],
                          "batch_lot": uniq("LOT")})
    return assert_ok(r, 201).json()


def complete_draft(client, tokens, insp, grade_code="B"):
    """Fill enabled checkpoints OK + grade + 3 barcodes; return version."""
    version = insp["version"]
    enabled = [c for c in insp["checkpoints"] if c["is_enabled"]]
    if enabled:
        r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                       headers=auth(tokens, "inspector01"), json={
                           "results": [{"checkpoint_id": c["checkpoint_id"],
                                        "result_value": "OK"}
                                       for c in enabled],
                           "expected_version": version})
        version = assert_ok(r).json()["version"]
    grades = assert_ok(client.get(
        "/api/v1/surface-grades", headers=auth(tokens, "inspector01"))).json()
    grade_id = next(g["id"] for g in grades if g["code"] == grade_code)
    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"surface_grade_id": grade_id,
                           "expected_version": version})
    version = assert_ok(r).json()["version"]
    suffix = uuid.uuid4().hex[:8]
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"), json={
                       "barcodes": [
                           {"barcode_type": "INTERNAL", "value": f"INT-{suffix}"},
                           {"barcode_type": "EXTERNAL", "value": f"EXT-{suffix}"},
                           {"barcode_type": "BIN_CARD", "value": f"BIN-{suffix}"}],
                       "expected_version": version})
    body = assert_ok(r).json()
    attach_barcode_photos(client, auth(tokens, "inspector01"), insp["id"])
    return body["version"], suffix


# ============================================================ meta / sweeps
def test_route_coverage_meta_every_openapi_route_has_contract_case():
    """Route-coverage meta-test: naya route add ho aur contract case na
    ho to ye test fail karega. Inventory OpenAPI se (QA-10)."""
    ops = openapi_operations()
    missing = sorted(ops - set(CONTRACT_CASES))
    stale = sorted(set(CONTRACT_CASES) - ops)
    assert missing == [], (
        "Routes without a registered contract case "
        f"(add @contract_case + success-shape test): {missing}")
    assert stale == [], f"Contract cases for non-existent routes: {stale}"
    assert PUBLIC_ROUTES <= ops


def test_openapi_every_route_documents_2xx_schema():
    binary = {"/api/v1/machines/{machine_id}/qr-label.pdf",
              "/api/v1/photos/{photo_id}/content",
              "/api/v1/reports/exports/{export_id}/download"}
    problems = []
    for path, item in app.openapi()["paths"].items():
        if not path.startswith("/api/v1") or path in binary:
            continue
        for method, op in item.items():
            if method not in HTTP_METHODS:
                continue
            ok = [r for code, r in op.get("responses", {}).items()
                  if code.startswith("2")]
            if not any(c.get("schema") for r in ok
                       for c in (r.get("content") or {}).values()):
                problems.append(f"{method.upper()} {path}")
    assert problems == [], f"Routes without documented 2xx schema: {problems}"


def test_openapi_documents_error_responses_per_route():
    """GAP-C1 fixed: every operation documents its error responses,
    each with the ErrorResponse envelope schema; 201 documents the
    Location header (GAP-C4)."""
    problems = []
    for path, item in app.openapi()["paths"].items():
        if not path.startswith("/api/v1"):
            continue
        for method, op in item.items():
            if method not in HTTP_METHODS:
                continue
            responses = op.get("responses", {})
            codes = set(responses)
            required = {"422"} if method in ("post", "put", "patch") else set()
            if (method.upper(), path) not in PUBLIC_ROUTES:
                required |= {"401", "403"}
                if method in ("post", "put", "patch", "delete"):
                    required.add("409")
            if "{" in path:
                required.add("404")
            if not required <= codes:
                problems.append(
                    f"{method.upper()} {path} documents {sorted(codes)}, "
                    f"missing {sorted(required - codes)}")
            for code in codes & {"401", "403", "404", "409", "422", "503"}:
                schema = ((responses[code].get("content") or {})
                          .get("application/json") or {}).get("schema") or {}
                if schema.get("$ref") != "#/components/schemas/ErrorResponse":
                    problems.append(
                        f"{method.upper()} {path} {code} schema is not "
                        f"ErrorResponse: {schema}")
            if "201" in responses and "Location" not in (
                    responses["201"].get("headers") or {}):
                problems.append(
                    f"{method.upper()} {path} 201 lacks Location header doc")
    assert problems == [], "\n".join(problems)


_PROTECTED = sorted(openapi_operations() - PUBLIC_ROUTES)


@pytest.mark.parametrize("method,path", _PROTECTED,
                         ids=[f"{m} {p}" for m, p in _PROTECTED])
def test_unauthenticated_returns_401_envelope(client, method, path):
    resp = client.request(method, concrete(path))
    assert_error(resp, 401, "UNAUTHENTICATED")


@pytest.mark.parametrize("method,path", sorted(PUBLIC_ROUTES),
                         ids=[f"{m} {p}" for m, p in sorted(PUBLIC_ROUTES)])
def test_public_routes_do_not_require_auth(client, method, path):
    resp = client.request(method, concrete(path), json={})
    assert resp.status_code != 401, resp.text


# Wrong-role map: route -> demo user lacking the required permission.
# Routes absent here are either auth-only (any role) or every demo role
# holds the permission (e.g. machines:read, inspections:create) — those
# have no 403 case by construction; see report.
FORBIDDEN_CASES = [
    ("GET", "/api/v1/users", "inspector01"),
    ("POST", "/api/v1/users", "inspector01"),
    ("GET", "/api/v1/users/{user_id}", "inspector01"),
    ("PATCH", "/api/v1/users/{user_id}", "inspector01"),
    ("POST", "/api/v1/users/{user_id}/roles", "inspector01"),
    ("POST", "/api/v1/users/{user_id}/deactivate", "inspector01"),
    ("GET", "/api/v1/roles", "inspector01"),
    ("GET", "/api/v1/permissions", "inspector01"),
    ("POST", "/api/v1/machines", "qe01"),
    ("PATCH", "/api/v1/machines/{machine_id}", "qe01"),
    ("DELETE", "/api/v1/machines/{machine_id}", "qe01"),
    ("POST", "/api/v1/machines/{machine_id}/qr-codes", "qe01"),
    ("POST", "/api/v1/machines/{machine_id}/qr-codes/{qr_id}/revoke", "qe01"),
    ("GET", "/api/v1/machines/{machine_id}/qr-label.pdf", "qe01"),
    ("POST", "/api/v1/parts", "inspector01"),
    ("PATCH", "/api/v1/parts/{part_id}", "inspector01"),
    ("POST", "/api/v1/parts/{part_id}/revisions", "inspector01"),
    ("GET", "/api/v1/inspection-templates", "inspector01"),
    ("POST", "/api/v1/inspection-templates", "inspector01"),
    ("GET", "/api/v1/inspection-templates/{template_id}/versions", "inspector01"),
    ("POST", "/api/v1/inspection-templates/{template_id}/versions", "inspector01"),
    ("GET", "/api/v1/template-versions/{version_id}", "inspector01"),
    ("PATCH", "/api/v1/template-versions/{version_id}", "inspector01"),
    ("PUT", "/api/v1/template-versions/{version_id}/checkpoints", "inspector01"),
    ("POST", "/api/v1/template-versions/{version_id}/publish", "qe01"),
    ("POST", "/api/v1/template-versions/{version_id}/retire", "qe01"),
    ("GET", "/api/v1/checkpoints", "inspector01"),
    ("PATCH", "/api/v1/surface-grades/{grade_id}", "inspector01"),
    ("POST", "/api/v1/surface-grades/{grade_id}/reference-photos", "inspector01"),
    ("DELETE", "/api/v1/surface-grades/{grade_id}/reference-photos/{photo_id}",
     "inspector01"),
    ("POST", "/api/v1/inspections/barcode-lookup", "inspector01"),
    ("POST", "/api/v1/inspections/{inspection_id}/reviews", "inspector01"),
    # Separation of duties: Administrator has every permission EXCEPT review.
    ("POST", "/api/v1/inspections/{inspection_id}/reviews", "admin"),
    ("POST", "/api/v1/inspections/{inspection_id}/close", "admin"),
    ("GET", "/api/v1/reviews/queue", "inspector01"),
    ("GET", "/api/v1/dashboard/summary", "inspector01"),
    ("GET", "/api/v1/dashboard/ng-pareto", "inspector01"),
    ("GET", "/api/v1/dashboard/aging", "inspector01"),
    ("GET", "/api/v1/audit-logs", "qe01"),
    ("GET", "/api/v1/settings", "qe01"),
    ("PATCH", "/api/v1/settings/{key}", "qm01"),  # QM: settings:read only
]


@pytest.mark.parametrize("method,path,user", FORBIDDEN_CASES,
                         ids=[f"{m} {p} as {u}" for m, p, u in FORBIDDEN_CASES])
def test_wrong_role_returns_403_envelope(client, tokens, method, path, user):
    url = concrete(path)
    if path.endswith("barcode-lookup"):
        url += "?value=CT-NONE"
    resp = client.request(method, url, headers=auth(tokens, user), json={})
    assert_error(resp, 403, "FORBIDDEN")


# Invalid-payload sweep: (method, path, user-or-None, json-or-None, params)
VALIDATION_CASES = [
    ("POST", "/api/v1/auth/login", None, {"username": 123}, None),
    ("POST", "/api/v1/auth/login", None, {}, None),
    ("POST", "/api/v1/auth/refresh", None, {}, None),
    ("POST", "/api/v1/auth/logout", "inspector01", {}, None),
    ("POST", "/api/v1/auth/change-password", "inspector01",
     {"current_password": "x", "new_password": "short"}, None),
    ("POST", "/api/v1/users", "admin",
     {"username": "ab", "full_name": "X", "password": "short"}, None),
    ("PATCH", "/api/v1/users/{user_id}", "admin", {"is_active": "not-a-bool"}, None),
    ("POST", "/api/v1/users/{user_id}/roles", "admin", {"roles": "INSPECTOR"}, None),
    ("POST", "/api/v1/machines", "qm01", {"code": "X"}, None),
    ("PATCH", "/api/v1/machines/{machine_id}", "qm01", {"is_active": 1.5}, None),
    ("POST", "/api/v1/machines/qr/validate", "inspector01", {}, None),
    ("POST", "/api/v1/machines/qr/validate", "inspector01",
     {"qr_payload": "not-a-qr"}, None),
    ("POST", "/api/v1/parts", "qm01", {"part_number": "X"}, None),
    ("PATCH", "/api/v1/parts/{part_id}", "qm01", {"is_active": "maybe"}, None),
    ("POST", "/api/v1/parts/{part_id}/revisions", "qm01", {}, None),
    ("POST", "/api/v1/inspection-templates", "qe01", {"code": "X"}, None),
    ("PATCH", "/api/v1/template-versions/{version_id}", "qe01",
     {"rule_set": "not-a-dict"}, None),
    ("PUT", "/api/v1/template-versions/{version_id}/checkpoints", "qe01",
     {"checkpoints": [{"checkpoint_id": "not-a-uuid", "label": "x",
                       "sort_order": 1}]}, None),
    ("PATCH", "/api/v1/surface-grades/{grade_id}", "qe01",
     {"is_active": "perhaps"}, None),
    ("POST", "/api/v1/inspections", "inspector01",
     {"machine_id": "not-a-uuid", "part_revision_id": DUMMY}, None),
    ("PATCH", "/api/v1/inspections/{inspection_id}", "inspector01",
     {"expected_version": "one"}, None),
    ("PUT", "/api/v1/inspections/{inspection_id}/checkpoints", "inspector01",
     {"results": [{"checkpoint_id": "nope"}]}, None),
    ("PUT", "/api/v1/inspections/{inspection_id}/barcodes", "inspector01",
     {"barcodes": [{"barcode_type": "INTERNAL", "value": "V1",
                    "scan_source": "TELEPATHY"}]}, None),
    ("POST", "/api/v1/inspections/{inspection_id}/submit", "inspector01",
     {"expected_version": "v1"}, None),
    ("POST", "/api/v1/inspections/{inspection_id}/reviews", "qe01",
     {"action": 42}, None),
    ("POST", "/api/v1/devices/push-token", "inspector01", {"device_id": "d"}, None),
    ("POST", "/api/v1/reports/exports", "qm01",
     {"report_code": "R99", "format": "EXCEL"}, None),
    ("POST", "/api/v1/reports/exports", "qm01",
     {"report_code": "R7", "format": "WORD"}, None),
    ("PATCH", "/api/v1/settings/{key}", "admin", {}, None),
    ("POST", "/api/v1/sync/sessions", "inspector01", {}, None),
    ("GET", "/api/v1/machines", "inspector01", None, {"page": 0}),
    ("GET", "/api/v1/machines", "inspector01", None, {"page_size": 10000}),
    ("GET", "/api/v1/inspections", "inspector01", None, {"status": "BOGUS"}),
    ("GET", "/api/v1/inspections", "inspector01", None, {"limit": 0}),
    ("POST", "/api/v1/inspections/barcode-lookup", "qe01", None, None),
    ("GET", "/api/v1/dashboard/summary", "qm01", None, {"date_from": "bogus"}),
    ("GET", "/api/v1/audit-logs", "qm01", None, {"cursor": "!!!not-base64!!!"}),
    ("GET", "/api/v1/machines/not-a-uuid", "inspector01", None, None),
]


@pytest.mark.parametrize(
    "method,path,user,payload,params", VALIDATION_CASES,
    ids=[f"{c[0]} {c[1]} #{i}" for i, c in enumerate(VALIDATION_CASES)])
def test_invalid_payload_returns_422_envelope(
        client, tokens, method, path, user, payload, params):
    headers = auth(tokens, user) if user else {}
    resp = client.request(method, concrete(path), headers=headers,
                          json=payload, params=params)
    err = assert_error(resp, 422)
    assert err["code"] in {"VALIDATION_ERROR", "INCOMPLETE_INSPECTION"}
    if err["code"] == "VALIDATION_ERROR":
        # Field-level detail contract: details.fields {field: [messages]}
        fields = err["details"].get("fields")
        assert isinstance(fields, dict) and fields, err
        for field, messages in fields.items():
            assert isinstance(field, str)
            assert isinstance(messages, list) and messages
            assert all(isinstance(m, str) for m in messages)


# Unknown-id sweep: authorized role, well-formed but non-existent UUID.
NOT_FOUND_CASES = [
    ("GET", "/api/v1/users/{user_id}", "admin"),
    ("PATCH", "/api/v1/users/{user_id}", "admin"),
    ("POST", "/api/v1/users/{user_id}/roles", "admin"),
    ("POST", "/api/v1/users/{user_id}/deactivate", "admin"),
    ("GET", "/api/v1/machines/{machine_id}", "inspector01"),
    ("PATCH", "/api/v1/machines/{machine_id}", "qm01"),
    ("DELETE", "/api/v1/machines/{machine_id}", "qm01"),
    ("POST", "/api/v1/machines/{machine_id}/qr-codes", "qm01"),
    ("GET", "/api/v1/machines/{machine_id}/qr-label.pdf", "qm01"),
    ("PATCH", "/api/v1/parts/{part_id}", "qm01"),
    ("POST", "/api/v1/parts/{part_id}/revisions", "qm01"),
    ("POST", "/api/v1/inspection-templates/{template_id}/versions", "qe01"),
    ("GET", "/api/v1/template-versions/{version_id}", "qe01"),
    ("PATCH", "/api/v1/template-versions/{version_id}", "qe01"),
    ("PUT", "/api/v1/template-versions/{version_id}/checkpoints", "qe01"),
    ("POST", "/api/v1/template-versions/{version_id}/publish", "qm01"),
    ("POST", "/api/v1/template-versions/{version_id}/retire", "qm01"),
    ("PATCH", "/api/v1/surface-grades/{grade_id}", "qe01"),
    ("GET", "/api/v1/inspections/{inspection_id}", "qe01"),
    ("PATCH", "/api/v1/inspections/{inspection_id}", "inspector01"),
    ("DELETE", "/api/v1/inspections/{inspection_id}", "inspector01"),
    ("PUT", "/api/v1/inspections/{inspection_id}/checkpoints", "inspector01"),
    ("PUT", "/api/v1/inspections/{inspection_id}/barcodes", "inspector01"),
    ("POST", "/api/v1/inspections/{inspection_id}/submit", "inspector01"),
    ("POST", "/api/v1/inspections/{inspection_id}/photos", "inspector01"),
    ("POST", "/api/v1/inspections/{inspection_id}/reviews", "qe01"),
    ("POST", "/api/v1/inspections/{inspection_id}/close", "qe01"),
    ("GET", "/api/v1/inspections/{inspection_id}/revisions", "qe01"),
    ("POST", "/api/v1/photos/{photo_id}/upload", "inspector01"),
    ("POST", "/api/v1/photos/{photo_id}/finalize", "inspector01"),
    ("GET", "/api/v1/photos/{photo_id}/download-url", "qe01"),
    ("GET", "/api/v1/photos/{photo_id}/content", "qe01"),
    ("DELETE", "/api/v1/photos/{photo_id}", "inspector01"),
    ("POST", "/api/v1/notifications/{notification_id}/read", "inspector01"),
    ("GET", "/api/v1/reports/exports/{export_id}", "qm01"),
    ("GET", "/api/v1/reports/exports/{export_id}/download-url", "qm01"),
    ("GET", "/api/v1/reports/exports/{export_id}/download", "qm01"),
    ("PATCH", "/api/v1/settings/{key}", "admin"),
]


@pytest.mark.parametrize("method,path,user", NOT_FOUND_CASES,
                         ids=[f"{m} {p}" for m, p, _ in NOT_FOUND_CASES])
def test_unknown_id_returns_404_envelope(client, tokens, method, path, user):
    url = concrete(path)
    if path == "/api/v1/settings/{key}":
        url = "/api/v1/settings/no.such.key"
    kwargs = {"headers": auth(tokens, user)}
    if path.endswith("/upload"):
        kwargs["files"] = {"file": ("x.png", io.BytesIO(PNG_1PX), "image/png")}
    elif method in ("POST", "PATCH", "PUT"):
        # Valid body so validation passes and the handler's 404 is tested.
        kwargs["json"] = {
            "/api/v1/users/{user_id}/roles": {"roles": ["INSPECTOR"]},
            "/api/v1/parts/{part_id}/revisions": {"revision_code": "Z"},
            "/api/v1/template-versions/{version_id}/checkpoints":
                {"checkpoints": []},
            "/api/v1/inspections/{inspection_id}/checkpoints": {"results": []},
            "/api/v1/inspections/{inspection_id}/barcodes": {"barcodes": []},
            "/api/v1/inspections/{inspection_id}/reviews":
                {"action": "COMMENT", "comment": "probe"},
            "/api/v1/inspections/{inspection_id}/close":
                {"action": "CLOSE", "comment": "probe"},
            "/api/v1/settings/{key}": {"value": 1},
        }.get(path, {})
    resp = client.request(method, url, **kwargs)
    assert_error(resp, 404, "NOT_FOUND")


# ============================================================ health / auth
@contract_case("GET", "/api/v1/health")
@contract_case("GET", "/api/v1/ready")
def test_health_and_ready_shape(client):
    for path, status in (("/api/v1/health", "ok"), ("/api/v1/ready", "ready")):
        body = assert_ok(client.get(path)).json()
        assert_keys(body, {"status", "service", "version"}, path)
        assert body["status"] == status
        assert isinstance(body["service"], str) and body["service"]
        assert isinstance(body["version"], str) and body["version"]


@contract_case("POST", "/api/v1/auth/login")
@contract_case("GET", "/api/v1/auth/me")
def test_login_and_me_shape(client):
    # login() helper completes the mandatory password change for the
    # seeded demo user; raw login + /auth/me is blocked until then.
    body = login(client, "inspector01")
    assert_token_response(body)
    assert body["user"]["username"] == "inspector01"
    assert body["user"]["roles"] == ["INSPECTOR"]
    me = assert_ok(client.get("/api/v1/auth/me", headers={
        "Authorization": f"Bearer {body['access_token']}"})).json()
    assert_user_out(me, "me")
    assert me["id"] == body["user"]["id"]
    # Wrong password: generic 401, no user-existence leak in code/message.
    assert_error(client.post("/api/v1/auth/login", json={
        "username": "inspector01", "password": "wrong-password"}),
        401, "UNAUTHENTICATED")
    assert_error(client.post("/api/v1/auth/login", json={
        "username": "no-such-user", "password": "wrong-password"}),
        401, "UNAUTHENTICATED")
    # Garbage bearer token -> 401 envelope, not 500.
    assert_error(client.get("/api/v1/auth/me", headers={
        "Authorization": "Bearer not-a-jwt"}), 401, "UNAUTHENTICATED")


@contract_case("POST", "/api/v1/auth/refresh")
@contract_case("POST", "/api/v1/auth/logout")
def test_refresh_and_logout_shape(client):
    session = login(client, "inspector01")
    refreshed = assert_ok(client.post("/api/v1/auth/refresh", json={
        "refresh_token": session["refresh_token"]})).json()
    assert_token_response(refreshed, "refresh")
    assert refreshed["refresh_token"] != session["refresh_token"]
    # Rotated-out token reuse is detected and rejected.
    assert_error(client.post("/api/v1/auth/refresh", json={
        "refresh_token": session["refresh_token"]}), 401, "TOKEN_REUSE_DETECTED")
    # Logout revokes the refresh token; response is MessageOut.
    session2 = login(client, "inspector01")
    assert_message(client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {session2['access_token']}"},
        json={"refresh_token": session2["refresh_token"]}))
    assert_error(client.post("/api/v1/auth/refresh", json={
        "refresh_token": session2["refresh_token"]}), 401)


@contract_case("POST", "/api/v1/auth/change-password")
def test_change_password_shape(client, tokens):
    username = uniq("ctuser").lower()
    created = assert_ok(client.post("/api/v1/users", headers=auth(tokens, "admin"),
                                    json={"username": username,
                                          "full_name": "Contract User",
                                          "password": "ChangeMe@123",
                                          "roles": ["INSPECTOR"]}), 201).json()
    assert_user_out(created, "created user")
    session = login(client, username, change_password_if_required=False)
    assert_message(client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {session['access_token']}"},
        json={"current_password": "ChangeMe@123",
              "new_password": "NewPass@456"}))
    # Old password dead, new password works.
    assert_error(client.post("/api/v1/auth/login", json={
        "username": username, "password": "ChangeMe@123"}), 401)
    assert_token_response(login(client, username, "NewPass@456"))


# ============================================================ users / RBAC
@contract_case("GET", "/api/v1/users")
@contract_case("POST", "/api/v1/users")
@contract_case("GET", "/api/v1/users/{user_id}")
@contract_case("PATCH", "/api/v1/users/{user_id}")
@contract_case("POST", "/api/v1/users/{user_id}/roles")
@contract_case("POST", "/api/v1/users/{user_id}/deactivate")
def test_users_crud_shape(client, tokens):
    page = assert_ok(client.get("/api/v1/users?page=1&page_size=5",
                                headers=auth(tokens, "admin"))).json()
    assert_page(page, "users page")
    assert page["page"] == 1 and page["page_size"] == 5
    for u in page["data"]:
        assert_user_out(u, "users[]")

    username = uniq("ctuser").lower()
    created = assert_ok(client.post("/api/v1/users", headers=auth(tokens, "admin"),
                                    json={"username": username,
                                          "full_name": "Contract CRUD",
                                          "password": "ChangeMe@123",
                                          "email": f"{username}@example.com",
                                          "roles": ["INSPECTOR"]}), 201).json()
    assert_user_out(created, "POST /users")
    assert created["is_active"] is True
    assert created["roles"] == ["INSPECTOR"]

    fetched = assert_ok(client.get(f"/api/v1/users/{created['id']}",
                                   headers=auth(tokens, "admin"))).json()
    assert_user_out(fetched, "GET /users/{id}")
    assert fetched["id"] == created["id"]

    patched = assert_ok(client.patch(
        f"/api/v1/users/{created['id']}", headers=auth(tokens, "admin"),
        json={"full_name": "Contract CRUD Renamed"})).json()
    assert_user_out(patched, "PATCH /users/{id}")
    assert patched["full_name"] == "Contract CRUD Renamed"

    roled = assert_ok(client.post(
        f"/api/v1/users/{created['id']}/roles", headers=auth(tokens, "admin"),
        json={"roles": ["INSPECTOR", "QUALITY_ENGINEER"]})).json()
    assert_user_out(roled, "POST /users/{id}/roles")
    assert set(roled["roles"]) == {"INSPECTOR", "QUALITY_ENGINEER"}
    assert "inspections:review" in roled["permissions"]

    deactivated = assert_ok(client.post(
        f"/api/v1/users/{created['id']}/deactivate",
        headers=auth(tokens, "admin"))).json()
    assert_user_out(deactivated, "POST /users/{id}/deactivate")
    assert deactivated["is_active"] is False


@contract_case("GET", "/api/v1/roles")
@contract_case("GET", "/api/v1/permissions")
def test_roles_and_permissions_shape(client, tokens):
    roles = assert_ok(client.get("/api/v1/roles",
                                 headers=auth(tokens, "admin"))).json()
    assert isinstance(roles, list)
    assert {r["code"] for r in roles} == ROLES
    for r in roles:
        assert_keys(r, {"id", "code", "name", "permissions"}, "role")
        assert_uuid(r["id"], "role")
        assert isinstance(r["name"], str)
        assert isinstance(r["permissions"], list)
    admin_role = next(r for r in roles if r["code"] == "ADMINISTRATOR")
    assert "inspections:review" not in admin_role["permissions"]

    perms = assert_ok(client.get("/api/v1/permissions",
                                 headers=auth(tokens, "admin"))).json()
    assert isinstance(perms, list) and perms
    for p in perms:
        assert_keys(p, {"id", "code", "description"}, "permission")
        assert_uuid(p["id"], "permission")
        assert re.fullmatch(r"[a-z_]+:[a-z_]+", p["code"])
        assert_str_or_none(p["description"], "permission")


# ============================================================ master data
@contract_case("GET", "/api/v1/production-areas")
def test_production_areas_shape(client, tokens):
    areas = assert_ok(client.get("/api/v1/production-areas",
                                 headers=auth(tokens, "inspector01"))).json()
    assert isinstance(areas, list) and len(areas) == 3
    for a in areas:
        assert_area_out(a)
    assert {a["code"] for a in areas} == {
        "MOULDING", "ASSEMBLY_ONLINE", "FIREWALL"}
    assert sum(a["machine_count"] for a in areas) >= 41


@contract_case("GET", "/api/v1/machines")
@contract_case("POST", "/api/v1/machines")
@contract_case("GET", "/api/v1/machines/{machine_id}")
@contract_case("PATCH", "/api/v1/machines/{machine_id}")
@contract_case("DELETE", "/api/v1/machines/{machine_id}")
@contract_case("POST", "/api/v1/machines/{machine_id}/qr-codes")
@contract_case("GET", "/api/v1/machines/{machine_id}/qr-label.pdf")
def test_machines_crud_and_qr_label_shape(client, tokens):
    page = assert_ok(client.get("/api/v1/machines?page=1&page_size=5",
                                headers=auth(tokens, "inspector01"))).json()
    assert_page(page, "machines page")
    assert page["total"] >= 41
    for m in page["data"]:
        assert_machine_out(m, "machines[]")
        assert m["qr_payload"], "list view carries QR payload for scanning"

    created = make_machine(client, tokens)
    assert_machine_out(created, "POST /machines")
    assert created["is_active"] is True and created["qr_payload"]

    fetched = assert_ok(client.get(f"/api/v1/machines/{created['id']}",
                                   headers=auth(tokens, "inspector01"))).json()
    assert_machine_out(fetched, "GET /machines/{id}")
    assert fetched["id"] == created["id"]

    patched = assert_ok(client.patch(
        f"/api/v1/machines/{created['id']}", headers=auth(tokens, "qm01"),
        json={"name": "Contract Machine Renamed"})).json()
    assert_machine_out(patched, "PATCH /machines/{id}")
    assert patched["name"] == "Contract Machine Renamed"
    assert patched["version"] > created["version"]

    replaced = assert_ok(client.post(
        f"/api/v1/machines/{created['id']}/qr-codes",
        headers=auth(tokens, "qm01"))).json()
    assert_machine_out(replaced, "POST /machines/{id}/qr-codes")
    assert replaced["qr_payload"] != created["qr_payload"]

    label = assert_ok(client.get(
        f"/api/v1/machines/{created['id']}/qr-label.pdf",
        headers=auth(tokens, "qm01")))
    assert label.headers["content-type"].startswith("application/pdf")
    assert label.content.startswith(b"%PDF")
    assert "attachment" in label.headers.get("content-disposition", "")
    assert ".pdf" in label.headers["content-disposition"]

    assert_message(client.delete(f"/api/v1/machines/{created['id']}",
                                 headers=auth(tokens, "qm01")))
    # Soft-deleted machine no longer readable.
    assert_error(client.get(f"/api/v1/machines/{created['id']}",
                            headers=auth(tokens, "inspector01")), 404, "NOT_FOUND")


@contract_case("POST", "/api/v1/machines/qr/validate")
def test_qr_validate_shape(client, tokens):
    machine = make_machine(client, tokens)
    body = assert_ok(client.post("/api/v1/machines/qr/validate",
                                 headers=auth(tokens, "inspector01"),
                                 json={"qr_payload": machine["qr_payload"]})).json()
    assert_keys(body, {"machine", "applicable_template", "last_inspection"},
                "qr validate")
    assert_machine_out(body["machine"], "qr.machine")
    assert body["machine"]["id"] == machine["id"]
    if body["applicable_template"] is not None:
        assert_keys(body["applicable_template"],
                    {"template_id", "template_version_id", "version_number"},
                    "qr.applicable_template")
        assert_uuid(body["applicable_template"]["template_id"])
        assert_uuid(body["applicable_template"]["template_version_id"])
        assert_int(body["applicable_template"]["version_number"])
    if body["last_inspection"] is not None:
        assert_keys(body["last_inspection"],
                    {"inspection_number", "status", "submitted_at"},
                    "qr.last_inspection")
        assert body["last_inspection"]["status"] in INSPECTION_STATUSES
    # Well-formed payload, unknown token -> 404; malformed -> 422.
    unknown = f"FPA1:{uuid.uuid4()}:0000"
    resp = client.post("/api/v1/machines/qr/validate",
                       headers=auth(tokens, "inspector01"),
                       json={"qr_payload": unknown})
    assert resp.status_code in (404, 422), resp.text
    assert_error(resp, resp.status_code)


@contract_case("POST", "/api/v1/machines/{machine_id}/qr-codes/{qr_id}/revoke")
def test_qr_revoke_success_via_public_api(client, tokens):
    """GAP-C2 fixed: MachineOut.qr_id exposes the QR row id, and revoke
    also accepts the payload token from a printed label."""
    machine = make_machine(client, tokens)
    assert machine["qr_id"], "machine response must expose qr_id"
    resp = client.post(
        f"/api/v1/machines/{machine['id']}/qr-codes/{machine['qr_id']}/revoke",
        headers=auth(tokens, "qm01"))
    assert_message(resp)
    after = assert_ok(client.get(f"/api/v1/machines/{machine['id']}",
                                 headers=auth(tokens, "qm01"))).json()
    assert after["qr_payload"] is None and after["qr_id"] is None
    # Revoked label no longer validates.
    assert_error(client.post("/api/v1/machines/qr/validate",
                             headers=auth(tokens, "inspector01"),
                             json={"qr_payload": machine["qr_payload"]}), 404)

    machine2 = make_machine(client, tokens)
    public_token = machine2["qr_payload"].split(":")[1]
    resp = client.post(
        f"/api/v1/machines/{machine2['id']}/qr-codes/{public_token}/revoke",
        headers=auth(tokens, "qm01"))
    assert_message(resp)
    # Cleanup: revoked-QR machines must not leak into sync reference-data
    # (which asserts every synced machine carries a QR payload).
    for m in (machine, machine2):
        assert_message(client.delete(f"/api/v1/machines/{m['id']}",
                                     headers=auth(tokens, "qm01")))


@contract_case("GET", "/api/v1/parts")
@contract_case("POST", "/api/v1/parts")
@contract_case("PATCH", "/api/v1/parts/{part_id}")
@contract_case("POST", "/api/v1/parts/{part_id}/revisions")
def test_parts_crud_shape(client, tokens):
    created = make_part(client, tokens)
    assert_part_out(created, "POST /parts")
    assert len(created["revisions"]) == 1
    assert created["revisions"][0]["is_current"] is True

    page = assert_ok(client.get(
        f"/api/v1/parts?q={created['part_number']}",
        headers=auth(tokens, "inspector01"))).json()
    assert_page(page, "parts page")
    assert any(p["id"] == created["id"] for p in page["data"])
    for p in page["data"]:
        assert_part_out(p, "parts[]")

    patched = assert_ok(client.patch(
        f"/api/v1/parts/{created['id']}", headers=auth(tokens, "qm01"),
        json={"name": "Contract Part Renamed"})).json()
    assert_part_out(patched, "PATCH /parts/{id}")
    assert patched["name"] == "Contract Part Renamed"

    revised = assert_ok(client.post(
        f"/api/v1/parts/{created['id']}/revisions", headers=auth(tokens, "qm01"),
        json={"revision_code": "B", "make_current": True}), 201).json()
    assert_part_out(revised, "POST /parts/{id}/revisions")
    current = [r for r in revised["revisions"] if r["is_current"]]
    assert len(current) == 1 and current[0]["revision_code"] == "B"


@contract_case("GET", "/api/v1/inspection-templates")
@contract_case("POST", "/api/v1/inspection-templates")
@contract_case("GET", "/api/v1/inspection-templates/{template_id}/versions")
@contract_case("POST", "/api/v1/inspection-templates/{template_id}/versions")
@contract_case("GET", "/api/v1/template-versions/{version_id}")
@contract_case("PATCH", "/api/v1/template-versions/{version_id}")
@contract_case("PUT", "/api/v1/template-versions/{version_id}/checkpoints")
@contract_case("POST", "/api/v1/template-versions/{version_id}/publish")
@contract_case("POST", "/api/v1/template-versions/{version_id}/retire")
@contract_case("GET", "/api/v1/checkpoints")
def test_templates_checkpoints_shape(client, tokens):
    templates = assert_ok(client.get("/api/v1/inspection-templates",
                                     headers=auth(tokens, "qe01"))).json()
    assert isinstance(templates, list) and templates
    for t in templates:
        assert_template_out(t, "templates[]")
    global_tpl = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    assert global_tpl["published_version"] is not None
    assert len(global_tpl["published_version"]["checkpoints"]) == 20

    checkpoints = assert_ok(client.get("/api/v1/checkpoints",
                                       headers=auth(tokens, "qe01"))).json()
    assert isinstance(checkpoints, list) and len(checkpoints) == 20
    for cp in checkpoints:
        assert_keys(cp, {"id", "code", "is_active"}, "checkpoint")
        assert_uuid(cp["id"], "checkpoint")
        assert re.fullmatch(r"CP-\d{2}", cp["code"])
        assert_bool(cp["is_active"], "checkpoint")

    # Own template scoped to an own part so publish/retire can never
    # hijack the global template resolution for other tests.
    part = make_part(client, tokens)
    created = assert_ok(client.post(
        "/api/v1/inspection-templates", headers=auth(tokens, "qe01"), json={
            "code": uniq("TPL"), "name": "Contract Template",
            "part_id": part["id"]}), 201).json()
    assert_template_out(created, "POST /inspection-templates")
    assert created["published_version"] is None

    version = assert_ok(client.post(
        f"/api/v1/inspection-templates/{created['id']}/versions",
        headers=auth(tokens, "qe01")), 201).json()
    assert_template_version_out(version, "POST .../versions")
    assert version["status"] == "DRAFT" and version["version_number"] == 1

    versions = assert_ok(client.get(
        f"/api/v1/inspection-templates/{created['id']}/versions",
        headers=auth(tokens, "qe01"))).json()
    assert isinstance(versions, list) and len(versions) == 1
    assert_template_version_out(versions[0], "GET .../versions[]")

    fetched = assert_ok(client.get(f"/api/v1/template-versions/{version['id']}",
                                   headers=auth(tokens, "qe01"))).json()
    assert_template_version_out(fetched, "GET /template-versions/{id}")

    # Bulk-assign one existing checkpoint definition (label copied from
    # the seeded placeholder — no checkpoint name/limit invented here).
    bulk = assert_ok(client.put(
        f"/api/v1/template-versions/{version['id']}/checkpoints",
        headers=auth(tokens, "qe01"), json={"checkpoints": [{
            "checkpoint_id": cp["checkpoint_id"],
            "label": cp["label"], "sort_order": cp["sort_order"],
            "result_type": cp["result_type"],
            "is_required": True,
            "is_enabled": True, "ng_values": cp["ng_values"]}
            for cp in global_tpl["published_version"]["checkpoints"]]})).json()
    assert_template_version_out(bulk, "PUT .../checkpoints")
    assert len(bulk["checkpoints"]) == 20

    patched = assert_ok(client.patch(
        f"/api/v1/template-versions/{version['id']}",
        headers=auth(tokens, "qe01"),
        json={"change_note": "contract test draft"})).json()
    assert_template_version_out(patched, "PATCH /template-versions/{id}")
    assert patched["change_note"] == "contract test draft"

    published = assert_ok(client.post(
        f"/api/v1/template-versions/{version['id']}/publish",
        headers=auth(tokens, "qm01"))).json()
    assert_template_version_out(published, "POST .../publish")
    assert published["status"] == "PUBLISHED"
    # Published version is immutable: patch -> 409 envelope.
    assert_error(client.patch(f"/api/v1/template-versions/{version['id']}",
                              headers=auth(tokens, "qe01"),
                              json={"change_note": "too late"}),
                 409, "INVALID_STATE_TRANSITION")

    retired = assert_ok(client.post(
        f"/api/v1/template-versions/{version['id']}/retire",
        headers=auth(tokens, "qm01"))).json()
    assert_template_version_out(retired, "POST .../retire")
    assert retired["status"] == "RETIRED"


@contract_case("GET", "/api/v1/surface-grades")
@contract_case("PATCH", "/api/v1/surface-grades/{grade_id}")
@contract_case("POST", "/api/v1/surface-grades/{grade_id}/reference-photos")
@contract_case("DELETE",
               "/api/v1/surface-grades/{grade_id}/reference-photos/{photo_id}")
def test_surface_grades_shape(client, tokens):
    grades = assert_ok(client.get("/api/v1/surface-grades",
                                  headers=auth(tokens, "inspector01"))).json()
    assert isinstance(grades, list)
    assert [g["code"] for g in grades] == ["A", "B", "C"]
    for g in grades:
        assert_grade_out(g, "grades[]")
    grade_a = grades[0]

    patched = assert_ok(client.patch(
        f"/api/v1/surface-grades/{grade_a['id']}", headers=auth(tokens, "qe01"),
        json={"label": grade_a["label"]})).json()  # no-op value, shape only
    assert_grade_out(patched, "PATCH /surface-grades/{id}")

    before_ids = {p["id"] for p in patched["reference_photos"]}
    uploaded = assert_ok(client.post(
        f"/api/v1/surface-grades/{grade_a['id']}/reference-photos",
        headers=auth(tokens, "qe01"),
        files={"file": ("ref.png", io.BytesIO(PNG_1PX), "image/png")}), 201).json()
    assert_grade_out(uploaded, "POST .../reference-photos")
    new_photos = [p for p in uploaded["reference_photos"]
                  if p["id"] not in before_ids]
    assert len(new_photos) == 1

    assert_message(client.delete(
        f"/api/v1/surface-grades/{grade_a['id']}"
        f"/reference-photos/{new_photos[0]['id']}",
        headers=auth(tokens, "qe01")))


# ============================================================ inspections
@contract_case("POST", "/api/v1/inspections")
@contract_case("GET", "/api/v1/inspections")
@contract_case("GET", "/api/v1/inspections/{inspection_id}")
@contract_case("PATCH", "/api/v1/inspections/{inspection_id}")
@contract_case("PUT", "/api/v1/inspections/{inspection_id}/checkpoints")
@contract_case("PUT", "/api/v1/inspections/{inspection_id}/barcodes")
@contract_case("POST", "/api/v1/inspections/{inspection_id}/submit")
@contract_case("POST", "/api/v1/inspections/barcode-lookup")
def test_inspection_lifecycle_shape(client, tokens):
    insp = make_draft(client, tokens)
    assert_inspection_out(insp, "POST /inspections")
    assert insp["status"] == "DRAFT"
    assert insp["inspection_number"] is None
    assert insp["submitted_at"] is None
    assert len(insp["checkpoints"]) == 20
    assert insp["barcodes"] == [] and insp["photos"] == []
    assert insp["machine_name"] == insp["machine"]["name"]
    assert insp["inspector_name"] == insp["inspector"]["full_name"]
    assert insp["area_name"]

    page = assert_ok(client.get("/api/v1/inspections?limit=5",
                                headers=auth(tokens, "inspector01"))).json()
    assert_cursor_page(page, "inspections page")
    for row in page["data"]:
        assert_inspection_out(row, "inspections[]")

    detail = assert_ok(client.get(f"/api/v1/inspections/{insp['id']}",
                                  headers=auth(tokens, "inspector01"))).json()
    assert_inspection_out(detail, "GET /inspections/{id}")

    # Checkpoint results round-trip with strict types.
    first = detail["checkpoints"][0]
    updated = assert_ok(client.put(
        f"/api/v1/inspections/{insp['id']}/checkpoints",
        headers=auth(tokens, "inspector01"), json={
            "results": [{"checkpoint_id": first["checkpoint_id"],
                         "result_value": "OK", "numeric_value": 1.25,
                         "remark": "contract"}],
            "expected_version": detail["version"]})).json()
    assert_inspection_out(updated, "PUT .../checkpoints")
    stored = next(c for c in updated["checkpoints"]
                  if c["checkpoint_id"] == first["checkpoint_id"])
    assert stored["result_value"] == "OK"
    assert_number(stored["numeric_value"], "numeric_value")
    assert stored["numeric_value"] == 1.25

    # Rebuild a clean completable draft for patch/barcodes/submit so the
    # checkpoint probe above cannot skew the status-engine outcome.
    insp2 = make_draft(client, tokens)
    version, suffix = complete_draft(client, tokens, insp2, grade_code="B")

    ready = assert_ok(client.get(f"/api/v1/inspections/{insp2['id']}",
                                 headers=auth(tokens, "inspector01"))).json()
    assert_inspection_out(ready, "GET ready draft")
    assert {b["barcode_type"] for b in ready["barcodes"]} == {
        "INTERNAL", "EXTERNAL", "BIN_CARD"}
    assert ready["surface_grade_id"] is not None

    submitted = assert_ok(client.post(
        f"/api/v1/inspections/{insp2['id']}/submit",
        headers=auth(tokens, "inspector01"),
        json={"expected_version": version})).json()
    assert_keys(submitted, {"id", "inspection_number", "status",
                            "status_reasons", "submitted_at", "version"},
                "SubmitResponse")
    assert_uuid(submitted["id"], "submit")
    assert isinstance(submitted["inspection_number"], str)
    assert submitted["inspection_number"].startswith("FPA-")
    assert submitted["status"] in INSPECTION_STATUSES
    assert submitted["status"] != "DRAFT"
    assert isinstance(submitted["status_reasons"], list)
    assert submitted["status_reasons"], "status engine must explain itself"
    for reason in submitted["status_reasons"]:
        assert isinstance(reason["code"], str) and reason["code"]
        assert isinstance(reason["message"], str)
    assert_iso(submitted["submitted_at"], "submitted_at")
    assert_int(submitted["version"], "submit.version")

    # Submitted record is immutable.
    assert_error(client.patch(f"/api/v1/inspections/{insp2['id']}",
                              headers=auth(tokens, "inspector01"),
                              json={"batch_lot": "HACK"}), 409)

    lookup = assert_ok(client.post(
        f"/api/v1/inspections/barcode-lookup?value=INT-{suffix}",
        headers=auth(tokens, "qe01"))).json()
    assert_cursor_page(lookup, "barcode lookup")
    assert any(r["id"] == insp2["id"] for r in lookup["data"])
    for row in lookup["data"]:
        assert_inspection_out(row, "barcode-lookup[]")


@contract_case("DELETE", "/api/v1/inspections/{inspection_id}")
def test_delete_draft_inspection_shape(client, tokens):
    insp = make_draft(client, tokens)
    assert_message(client.delete(f"/api/v1/inspections/{insp['id']}",
                                 headers=auth(tokens, "inspector01")))
    assert_error(client.get(f"/api/v1/inspections/{insp['id']}",
                            headers=auth(tokens, "inspector01")), 404)


@contract_case("GET", "/api/v1/reviews/queue")
@contract_case("POST", "/api/v1/inspections/{inspection_id}/reviews")
@contract_case("POST", "/api/v1/inspections/{inspection_id}/close")
@contract_case("GET", "/api/v1/inspections/{inspection_id}/revisions")
def test_review_queue_review_close_revisions_shape(client, tokens):
    insp = make_draft(client, tokens)
    version, _ = complete_draft(client, tokens, insp, grade_code="B")
    submitted = assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/submit",
        headers=auth(tokens, "inspector01"),
        json={"expected_version": version})).json()
    assert submitted["status"] in {"UNDER_REVIEW", "REJECTED"}, submitted

    queue = assert_ok(client.get("/api/v1/reviews/queue?limit=100",
                                 headers=auth(tokens, "qe01"))).json()
    assert_cursor_page(queue, "review queue")
    for row in queue["data"]:
        assert_inspection_out(row, "queue[]")
        assert row["status"] in {"REJECTED", "UNDER_REVIEW"}
    assert any(r["id"] == insp["id"] for r in queue["data"])

    # Revision request first (original preserved), then approve + close.
    revision = assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/reviews",
        headers=auth(tokens, "qe01"),
        json={"action": "REQUEST_REVISION",
              "comment": "contract: redo please"})).json()
    assert_keys(revision, {"inspection_id", "from_status", "to_status",
                           "review_id", "revision_inspection_id"},
                "ReviewResponse")
    assert_uuid(revision["inspection_id"])
    assert_uuid(revision["review_id"])
    assert_uuid(revision["revision_inspection_id"])
    assert revision["from_status"] in INSPECTION_STATUSES
    assert revision["to_status"] in INSPECTION_STATUSES

    revisions = assert_ok(client.get(
        f"/api/v1/inspections/{insp['id']}/revisions",
        headers=auth(tokens, "qe01"))).json()
    assert isinstance(revisions, list) and revisions
    for rev in revisions:
        assert_keys(rev, {"id", "inspection_id", "superseding_inspection_id",
                          "revision_number", "reason", "status", "created_at"},
                    "revision")
        assert_uuid(rev["id"])
        assert_uuid(rev["inspection_id"])
        assert_int(rev["revision_number"])
        assert rev["status"] in {"REQUESTED", "IN_PROGRESS", "COMPLETED",
                                 "CANCELLED"}
        assert_iso(rev["created_at"], "revision.created_at")

    approved = assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/reviews",
        headers=auth(tokens, "qe01"),
        json={"action": "APPROVE", "comment": "contract: verified"})).json()
    assert approved["to_status"] == "APPROVED"
    assert approved["revision_inspection_id"] is None

    closed = assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/close",
        headers=auth(tokens, "qm01"),
        json={"action": "CLOSE", "comment": "contract: done"})).json()
    assert_keys(closed, {"inspection_id", "from_status", "to_status",
                         "review_id", "revision_inspection_id"}, "close")
    assert closed["from_status"] == "APPROVED"
    assert closed["to_status"] == "CLOSED"

    detail = assert_ok(client.get(f"/api/v1/inspections/{insp['id']}",
                                  headers=auth(tokens, "qe01"))).json()
    assert_inspection_out(detail, "closed inspection")
    assert detail["status"] == "CLOSED"
    assert {r["action"] for r in detail["reviews"]} >= {
        "REQUEST_REVISION", "APPROVE", "CLOSE"}


@contract_case("POST", "/api/v1/inspections/{inspection_id}/photos")
@contract_case("POST", "/api/v1/photos/{photo_id}/upload")
@contract_case("POST", "/api/v1/photos/{photo_id}/finalize")
@contract_case("GET", "/api/v1/photos/{photo_id}/download-url")
@contract_case("GET", "/api/v1/photos/{photo_id}/content")
@contract_case("DELETE", "/api/v1/photos/{photo_id}")
def test_photo_lifecycle_shape(client, tokens):
    insp = make_draft(client, tokens)
    created = assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/photos",
        headers=auth(tokens, "inspector01"),
        json={"photo_type": "SURFACE", "content_type": "image/png",
              "caption": "contract evidence"}), 201).json()
    assert_photo_out(created, "POST .../photos")
    assert created["upload_status"] == "PENDING_UPLOAD"
    assert created["size_bytes"] == 0
    assert created["sha256"] is None
    assert created["upload_url"] == f"/api/v1/photos/{created['id']}/upload"
    # Invalid content type on a real draft -> 422 envelope with fields.
    err = assert_error(client.post(
        f"/api/v1/inspections/{insp['id']}/photos",
        headers=auth(tokens, "inspector01"),
        json={"photo_type": "SURFACE", "content_type": "application/pdf"}),
        422, "VALIDATION_ERROR")
    assert "content_type" in err["details"]["fields"]

    uploaded = assert_ok(client.post(
        f"/api/v1/photos/{created['id']}/upload",
        headers=auth(tokens, "inspector01"),
        files={"file": ("evidence.png", io.BytesIO(PNG_1PX), "image/png")})).json()
    assert_photo_out(uploaded, "POST /photos/{id}/upload")
    assert uploaded["upload_status"] == "READY"
    assert uploaded["size_bytes"] == len(PNG_1PX)
    assert re.fullmatch(r"[0-9a-f]{64}", uploaded["sha256"])

    finalized = assert_ok(client.post(
        f"/api/v1/photos/{created['id']}/finalize",
        headers=auth(tokens, "inspector01"))).json()
    assert_photo_out(finalized, "POST /photos/{id}/finalize")
    assert finalized["upload_status"] == "READY"

    url_body = assert_ok(client.get(
        f"/api/v1/photos/{created['id']}/download-url",
        headers=auth(tokens, "qe01"))).json()
    assert_download_url(url_body, "photo download-url")
    assert url_body["url"] == f"/api/v1/photos/{created['id']}/content"

    content = assert_ok(client.get(f"/api/v1/photos/{created['id']}/content",
                                   headers=auth(tokens, "qe01")))
    assert content.headers["content-type"].startswith("image/png")
    assert content.content == PNG_1PX

    # Second photo exercises DELETE success shape.
    extra = assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/photos",
        headers=auth(tokens, "inspector01"),
        json={"photo_type": "SURFACE", "content_type": "image/png"}), 201).json()
    assert_message(client.delete(f"/api/v1/photos/{extra['id']}",
                                 headers=auth(tokens, "inspector01")))


# ============================================================ platform
@contract_case("GET", "/api/v1/notifications")
@contract_case("GET", "/api/v1/notifications/unread-count")
@contract_case("POST", "/api/v1/notifications/{notification_id}/read")
@contract_case("POST", "/api/v1/notifications/read-all")
@contract_case("POST", "/api/v1/devices/push-token")
def test_notifications_and_push_token_shape(client, tokens):
    # Generate a fresh notification for the inspector via a review.
    insp = make_draft(client, tokens)
    version, _ = complete_draft(client, tokens, insp, grade_code="B")
    assert_ok(client.post(f"/api/v1/inspections/{insp['id']}/submit",
                          headers=auth(tokens, "inspector01"),
                          json={"expected_version": version}))
    assert_ok(client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                          headers=auth(tokens, "qe01"),
                          json={"action": "APPROVE",
                                "comment": "contract: notify"}))

    page = assert_ok(client.get("/api/v1/notifications?limit=10",
                                headers=auth(tokens, "inspector01"))).json()
    assert_cursor_page(page, "notifications page")
    assert page["data"], "approval must notify the inspector"
    for n in page["data"]:
        assert_keys(n, {"id", "type", "title", "body", "entity_type",
                        "entity_id", "is_read", "created_at"}, "notification")
        assert_uuid(n["id"], "notification")
        assert isinstance(n["type"], str) and n["type"]
        assert isinstance(n["title"], str) and isinstance(n["body"], str)
        assert_str_or_none(n["entity_type"], "notification")
        assert n["entity_id"] is None or _is_uuid(n["entity_id"])
        assert_bool(n["is_read"], "notification")
        assert_iso(n["created_at"], "notification.created_at")

    unread = assert_ok(client.get("/api/v1/notifications/unread-count",
                                  headers=auth(tokens, "inspector01"))).json()
    assert_keys(unread, {"unread_count"}, "unread-count")
    assert_int(unread["unread_count"], "unread_count")
    assert unread["unread_count"] >= 0

    target = page["data"][0]
    assert_message(client.post(
        f"/api/v1/notifications/{target['id']}/read",
        headers=auth(tokens, "inspector01")))
    assert_message(client.post("/api/v1/notifications/read-all",
                               headers=auth(tokens, "inspector01")))
    after = assert_ok(client.get("/api/v1/notifications/unread-count",
                                 headers=auth(tokens, "inspector01"))).json()
    assert after["unread_count"] == 0

    assert_message(client.post("/api/v1/devices/push-token",
                               headers=auth(tokens, "inspector01"), json={
                                   "device_id": uniq("dev"),
                                   "push_token": "contract-token",
                                   "platform": "android"}))


@contract_case("GET", "/api/v1/dashboard/summary")
@contract_case("GET", "/api/v1/dashboard/ng-pareto")
@contract_case("GET", "/api/v1/dashboard/aging")
def test_dashboard_shape(client, tokens):
    summary = assert_ok(client.get("/api/v1/dashboard/summary",
                                   headers=auth(tokens, "qm01"))).json()
    assert_keys(summary, {"total", "by_status", "approval_rate", "ok_vs_ng",
                          "by_area", "by_machine", "by_inspector", "trend",
                          "recent"}, "dashboard summary")
    assert_int(summary["total"], "summary.total")
    assert set(summary["by_status"]) == INSPECTION_STATUSES
    assert all(isinstance(v, int) and not isinstance(v, bool)
               for v in summary["by_status"].values())
    assert summary["total"] == sum(summary["by_status"].values())
    assert summary["approval_rate"] is None or isinstance(
        summary["approval_rate"], (int, float))
    assert_keys(summary["ok_vs_ng"], {"OK", "NG"}, "ok_vs_ng")
    assert all(isinstance(v, int) for v in summary["ok_vs_ng"].values())
    assert len(summary["by_area"]) == 3
    for row in summary["by_area"]:
        assert_keys(row, {"area_id", "code", "name", "total", "by_status"},
                    "by_area[]")
        assert_uuid(row["area_id"])
        assert_int(row["total"])
        assert set(row["by_status"]) <= INSPECTION_STATUSES
    for row in summary["by_machine"]:
        assert_keys(row, {"machine_code", "total", "by_status"}, "by_machine[]")
        assert isinstance(row["machine_code"], str)
        assert_int(row["total"])
    for row in summary["by_inspector"]:
        assert_keys(row, {"inspector", "total", "by_status"}, "by_inspector[]")
        assert_int(row["total"])
    for row in summary["trend"]:
        assert_keys(row, {"date", "total", "by_status"}, "trend[]")
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["date"])
        assert_int(row["total"])
    for row in summary["recent"]:
        assert_keys(row, {"id", "inspection_number", "status", "machine_code",
                          "inspector", "created_at"}, "recent[]")
        assert_uuid(row["id"])
        assert row["status"] in INSPECTION_STATUSES
        assert_iso(row["created_at"], "recent.created_at")

    pareto = assert_ok(client.get("/api/v1/dashboard/ng-pareto",
                                  headers=auth(tokens, "qm01"))).json()
    assert isinstance(pareto, list)
    for row in pareto:
        assert_keys(row, {"checkpoint_code", "ng_count", "share",
                          "cumulative_share"}, "ng-pareto[]")
        assert re.fullmatch(r"CP-\d{2}", row["checkpoint_code"])
        assert_int(row["ng_count"])
        assert_number(row["share"], "share")
        assert_number(row["cumulative_share"], "cumulative_share")
        assert 0 <= row["share"] <= 1

    aging = assert_ok(client.get("/api/v1/dashboard/aging",
                                 headers=auth(tokens, "qm01"))).json()
    assert isinstance(aging, list)
    for row in aging:
        assert_keys(row, {"id", "inspection_number", "status", "machine_code",
                          "submitted_at", "age_hours"}, "aging[]")
        assert_uuid(row["id"])
        assert row["status"] in {"REJECTED", "UNDER_REVIEW", "PENDING"}
        assert row["age_hours"] is None or isinstance(
            row["age_hours"], (int, float))


REPORT_EXPORT_KEYS = {"id", "report_code", "format", "parameters", "status",
                      "size_bytes", "row_count", "error_message", "created_at"}


def assert_report_export_out(e, ctx="report export"):
    assert_keys(e, REPORT_EXPORT_KEYS, ctx)
    assert_uuid(e["id"], ctx)
    assert re.fullmatch(r"R([1-9]|10)", e["report_code"])
    assert e["format"] in {"EXCEL", "PDF"}
    assert isinstance(e["parameters"], dict)
    assert e["status"] in {"PENDING", "RUNNING", "COMPLETED", "FAILED",
                           "EXPIRED"}
    assert e["size_bytes"] is None or isinstance(e["size_bytes"], int)
    assert e["row_count"] is None or isinstance(e["row_count"], int)
    assert_str_or_none(e["error_message"], ctx)
    assert_iso(e["created_at"], ctx)


@contract_case("GET", "/api/v1/reports/catalog")
@contract_case("POST", "/api/v1/reports/exports")
@contract_case("GET", "/api/v1/reports/exports")
@contract_case("GET", "/api/v1/reports/exports/{export_id}")
@contract_case("GET", "/api/v1/reports/exports/{export_id}/download-url")
@contract_case("GET", "/api/v1/reports/exports/{export_id}/download")
def test_reports_shape_and_content_types(client, tokens):
    catalog = assert_ok(client.get("/api/v1/reports/catalog",
                                   headers=auth(tokens, "qm01"))).json()
    assert isinstance(catalog, list) and len(catalog) == 10
    for entry in catalog:
        assert_keys(entry, {"code", "name", "params"}, "catalog[]")
        assert re.fullmatch(r"R([1-9]|10)", entry["code"])
        assert isinstance(entry["name"], str) and entry["name"]
        assert isinstance(entry["params"], list)

    excel = assert_ok(client.post("/api/v1/reports/exports",
                                  headers=auth(tokens, "qm01"), json={
                                      "report_code": "R7", "format": "EXCEL",
                                      "parameters": {}}), 201).json()
    assert_report_export_out(excel, "POST /reports/exports EXCEL")
    assert excel["status"] == "COMPLETED"
    assert_int(excel["size_bytes"])
    assert excel["size_bytes"] > 0
    assert_int(excel["row_count"])

    pdf = assert_ok(client.post("/api/v1/reports/exports",
                                headers=auth(tokens, "qm01"), json={
                                    "report_code": "R8", "format": "PDF",
                                    "parameters": {}}), 201).json()
    assert_report_export_out(pdf, "POST /reports/exports PDF")
    assert pdf["status"] == "COMPLETED"

    # Inspector may export only own-activity R6; R7 -> 403 envelope.
    assert_error(client.post("/api/v1/reports/exports",
                             headers=auth(tokens, "inspector01"), json={
                                 "report_code": "R7", "format": "EXCEL",
                                 "parameters": {}}), 403, "FORBIDDEN")

    exports = assert_ok(client.get("/api/v1/reports/exports",
                                   headers=auth(tokens, "qm01"))).json()
    assert isinstance(exports, list)
    assert any(e["id"] == excel["id"] for e in exports)
    for e in exports:
        assert_report_export_out(e, "exports[]")

    fetched = assert_ok(client.get(f"/api/v1/reports/exports/{excel['id']}",
                                   headers=auth(tokens, "qm01"))).json()
    assert_report_export_out(fetched, "GET /reports/exports/{id}")

    url_body = assert_ok(client.get(
        f"/api/v1/reports/exports/{excel['id']}/download-url",
        headers=auth(tokens, "qm01"))).json()
    assert_download_url(url_body, "report download-url")

    download = assert_ok(client.get(
        f"/api/v1/reports/exports/{excel['id']}/download",
        headers=auth(tokens, "qm01")))
    assert download.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert download.content[:2] == b"PK"  # xlsx is a zip
    assert ".xlsx" in download.headers.get("content-disposition", "")

    pdf_download = assert_ok(client.get(
        f"/api/v1/reports/exports/{pdf['id']}/download",
        headers=auth(tokens, "qm01")))
    assert pdf_download.headers["content-type"].startswith("application/pdf")
    assert pdf_download.content.startswith(b"%PDF")


@contract_case("GET", "/api/v1/audit-logs")
def test_audit_logs_shape(client, tokens):
    page = assert_ok(client.get("/api/v1/audit-logs?limit=5",
                                headers=auth(tokens, "qm01"))).json()
    assert_cursor_page(page, "audit page")
    assert page["data"]
    for row in page["data"]:
        assert_keys(row, {"id", "actor_id", "actor_role", "action",
                          "entity_type", "entity_id", "before", "after",
                          "created_at"}, "audit[]")
        assert_uuid(row["id"], "audit")
        assert row["actor_id"] is None or _is_uuid(row["actor_id"])
        assert_str_or_none(row["actor_role"], "audit")
        assert isinstance(row["action"], str) and row["action"]
        assert isinstance(row["entity_type"], str)
        assert row["entity_id"] is None or _is_uuid(row["entity_id"])
        assert row["before"] is None or isinstance(row["before"], dict)
        assert row["after"] is None or isinstance(row["after"], dict)
        assert_iso(row["created_at"], "audit.created_at")
    # Cursor actually advances.
    if page["has_more"]:
        page2 = assert_ok(client.get(
            f"/api/v1/audit-logs?limit=5&cursor={page['next_cursor']}",
            headers=auth(tokens, "qm01"))).json()
        assert_cursor_page(page2, "audit page 2")
        assert {r["id"] for r in page["data"]}.isdisjoint(
            {r["id"] for r in page2["data"]})


@contract_case("GET", "/api/v1/settings")
@contract_case("PATCH", "/api/v1/settings/{key}")
def test_settings_shape(client, tokens):
    settings = assert_ok(client.get("/api/v1/settings",
                                    headers=auth(tokens, "qm01"))).json()
    assert isinstance(settings, list) and settings
    for s in settings:
        assert_keys(s, {"key", "value", "value_type", "description"}, "setting")
        assert isinstance(s["key"], str) and "." in s["key"]
        assert s["value_type"] in {"STRING", "INT", "BOOL", "JSON"}
        assert_str_or_none(s["description"], "setting")
        # Declared type matches the JSON type on the wire.
        if s["value_type"] == "INT":
            assert_int(s["value"], s["key"])
        elif s["value_type"] == "BOOL":
            assert_bool(s["value"], s["key"])
        elif s["value_type"] == "STRING":
            assert isinstance(s["value"], str), s
    retention = next(s for s in settings if s["key"] == "retention.years")
    patched = assert_ok(client.patch(
        "/api/v1/settings/retention.years", headers=auth(tokens, "admin"),
        json={"value": retention["value"]})).json()  # same value: shape only
    assert_keys(patched, {"key", "value", "value_type", "description"},
                "PATCH /settings/{key}")
    assert patched["key"] == "retention.years"
    assert_int(patched["value"], "retention.years")


@contract_case("GET", "/api/v1/sync/reference-data")
@contract_case("POST", "/api/v1/sync/sessions")
def test_sync_shape(client, tokens):
    ref = assert_ok(client.get("/api/v1/sync/reference-data",
                               headers=auth(tokens, "inspector01"))).json()
    assert_keys(ref, {"synced_at", "areas", "machines", "parts", "grades",
                      "templates"}, "reference-data")
    assert_iso(ref["synced_at"], "synced_at")
    assert len(ref["areas"]) == 3
    for a in ref["areas"]:
        assert_area_out(a, "ref.areas[]")
    assert len(ref["machines"]) >= 41
    for m in ref["machines"]:
        assert_machine_out(m, "ref.machines[]")
        assert m["qr_payload"], "offline sync needs QR payloads"
    for p in ref["parts"]:
        assert_part_out(p, "ref.parts[]")
    assert [g["code"] for g in ref["grades"]] == ["A", "B", "C"]
    for g in ref["grades"]:
        assert_grade_out(g, "ref.grades[]")
    assert ref["templates"], "published template must sync"
    for t in ref["templates"]:
        assert_keys(t, {"id", "code", "name", "area_id", "part_id",
                        "published_version"}, "ref.templates[]")
        assert_uuid(t["id"])
        assert_template_version_out(t["published_version"],
                                    "ref.published_version")

    assert_message(client.post("/api/v1/sync/sessions",
                               headers=auth(tokens, "inspector01"), json={
                                   "device_id": uniq("dev"),
                                   "platform": "android",
                                   "operations_applied": 2,
                                   "operations_failed": 0, "conflicts": 0}))


# ============================================================ gap fixes
# GAP-C1..C6 (docs/API-CONTRACT-REPORT.md) were fixed 2026-12-26; these
# tests pin the fixed behaviour (formerly xfail(strict=True)).

def test_unknown_request_fields_rejected(client, tokens):
    """GAP-C3: extra="forbid" on every request model (design §1.1)."""
    resp = client.post("/api/v1/auth/login", json={
        "username": "inspector01", "password": "ChangeMe@123",
        "bogus_extra_field": 1})
    err = assert_error(resp, 422, "VALIDATION_ERROR")
    assert "bogus_extra_field" in err["details"]["fields"]

    machine, part = make_machine(client, tokens), make_part(client, tokens)
    resp = client.post("/api/v1/inspections",
                       headers=auth(tokens, "inspector01"), json={
                           "machine_id": machine["id"],
                           "part_revision_id": part["revisions"][0]["id"],
                           "status": "APPROVED"})  # client must not set status
    assert_error(resp, 422, "VALIDATION_ERROR")

    # Nested items are strict too...
    insp = make_draft(client, tokens)
    resp = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                      headers=auth(tokens, "inspector01"), json={
                          "barcodes": [{"barcode_type": "INTERNAL",
                                        "value": uniq("BC"),
                                        "bogus": True}]})
    assert_error(resp, 422, "VALIDATION_ERROR")
    # ...but the mobile round-trip field validation_status (merged into
    # draft.barcodes by barcode-verify, re-sent at submit) is a declared
    # field: accepted, ignored, and recomputed by the server.
    resp = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                      headers=auth(tokens, "inspector01"), json={
                          "barcodes": [{"barcode_type": "INTERNAL",
                                        "value": uniq("BC"),
                                        "scan_source": "SCAN",
                                        "validation_status": "VALID"}]})
    body = assert_ok(resp).json()
    assert body["barcodes"][0]["validation_status"] in {
        "VALID", "INVALID_FORMAT", "DUPLICATE_WARNING"}


def test_created_responses_carry_location_header(client, tokens):
    """GAP-C4: 201 + Location of the created resource (design §1.3)."""
    resp = client.post("/api/v1/parts", headers=auth(tokens, "qm01"), json={
        "part_number": uniq("PN"), "name": "Location Probe"})
    assert resp.status_code == 201, resp.text
    assert resp.headers.get("location") == \
        f"/api/v1/parts/{resp.json()['id']}"

    resp = client.post("/api/v1/machines", headers=auth(tokens, "qm01"), json={
        "area_id": make_area_id(client, tokens), "code": uniq("CTM")[:32],
        "name": "Location Machine"})
    assert resp.status_code == 201, resp.text
    assert resp.headers.get("location") == \
        f"/api/v1/machines/{resp.json()['id']}"

    machine, part = make_machine(client, tokens), make_part(client, tokens)
    resp = client.post("/api/v1/inspections",
                       headers=auth(tokens, "inspector01"), json={
                           "machine_id": machine["id"],
                           "part_revision_id": part["revisions"][0]["id"]})
    assert resp.status_code == 201, resp.text
    assert resp.headers.get("location") == \
        f"/api/v1/inspections/{resp.json()['id']}"


def test_timestamps_are_utc_z_suffixed(client, tokens):
    """GAP-C5: ISO-8601 UTC with Z suffix (design §1.4), including
    timestamps nested inside cursor-page rows and sync payloads."""
    insp = make_draft(client, tokens)
    assert insp["created_at"].endswith("Z"), insp["created_at"]
    assert insp["updated_at"].endswith("Z"), insp["updated_at"]

    page = assert_ok(client.get("/api/v1/inspections?limit=5",
                                headers=auth(tokens, "inspector01"))).json()
    assert page["data"], "inspector must see the draft just created"
    for row in page["data"]:
        assert row["created_at"].endswith("Z"), row["created_at"]
        assert row["submitted_at"] is None or \
            row["submitted_at"].endswith("Z"), row["submitted_at"]

    ref = assert_ok(client.get("/api/v1/sync/reference-data",
                               headers=auth(tokens, "inspector01"))).json()
    assert ref["synced_at"].endswith("Z"), ref["synced_at"]

    notes = assert_ok(client.get("/api/v1/notifications?limit=5",
                                 headers=auth(tokens, "inspector01"))).json()
    for row in notes["data"]:
        assert row["created_at"].endswith("Z"), row["created_at"]


def test_cursor_pages_report_has_more_truthfully(client, tokens):
    """GAP-C6: /notifications, /reviews/queue and barcode-lookup page
    with real keyset cursors (has_more/next_cursor, disjoint pages)."""
    # Two submits -> two INSPECTION_SUBMITTED notifications for inspector.
    for _ in range(2):
        insp = make_draft(client, tokens)
        version, _suffix = complete_draft(client, tokens, insp)
        assert_ok(client.post(f"/api/v1/inspections/{insp['id']}/submit",
                              headers=auth(tokens, "inspector01"),
                              json={"expected_version": version}))
    page1 = assert_ok(client.get("/api/v1/notifications?limit=1",
                                 headers=auth(tokens, "inspector01"))).json()
    assert_cursor_page(page1, "notifications limit=1")
    assert page1["has_more"] is True and page1["next_cursor"]
    page2 = assert_ok(client.get(
        f"/api/v1/notifications?limit=1&cursor={page1['next_cursor']}",
        headers=auth(tokens, "inspector01"))).json()
    assert_cursor_page(page2, "notifications page 2")
    assert page2["data"] and \
        page2["data"][0]["id"] != page1["data"][0]["id"]
    assert_error(client.get("/api/v1/notifications?cursor=not-a-cursor",
                            headers=auth(tokens, "inspector01")),
                 422, "VALIDATION_ERROR")

    # Review queue across all statuses (drafts exercise NULL submitted_at).
    all_statuses = ",".join(sorted(INSPECTION_STATUSES))
    q1 = assert_ok(client.get(
        f"/api/v1/reviews/queue?status={all_statuses}&limit=1",
        headers=auth(tokens, "qe01"))).json()
    assert_cursor_page(q1, "queue limit=1")
    assert q1["has_more"] is True and q1["next_cursor"]
    q2 = assert_ok(client.get(
        f"/api/v1/reviews/queue?status={all_statuses}&limit=1"
        f"&cursor={q1['next_cursor']}",
        headers=auth(tokens, "qe01"))).json()
    assert q2["data"] and q2["data"][0]["id"] != q1["data"][0]["id"]
    assert_error(client.get("/api/v1/reviews/queue?cursor=not-a-cursor",
                            headers=auth(tokens, "qe01")),
                 422, "VALIDATION_ERROR")

    # Same barcode value on two inspections (DUPLICATE_WARNING) pages.
    shared = uniq("DUPBC")
    ids = []
    for _ in range(2):
        insp = make_draft(client, tokens)
        assert_ok(client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                             headers=auth(tokens, "inspector01"), json={
                                 "barcodes": [{"barcode_type": "INTERNAL",
                                               "value": shared}]}))
        ids.append(insp["id"])
    b1 = assert_ok(client.post(
        f"/api/v1/inspections/barcode-lookup?value={shared}&limit=1",
        headers=auth(tokens, "qe01"))).json()
    assert_cursor_page(b1, "barcode-lookup limit=1")
    assert b1["has_more"] is True and b1["next_cursor"]
    b2 = assert_ok(client.post(
        f"/api/v1/inspections/barcode-lookup?value={shared}&limit=1"
        f"&cursor={b1['next_cursor']}",
        headers=auth(tokens, "qe01"))).json()
    assert {b1["data"][0]["id"], b2["data"][0]["id"]} == set(ids)
    assert_error(client.post(
        f"/api/v1/inspections/barcode-lookup?value={shared}&cursor=junk",
        headers=auth(tokens, "qe01")), 422, "VALIDATION_ERROR")


# ============================================================ quality intelligence
# Advanced Quality Intelligence routes (repeat-defect alerts, machine
# health, shift handover) — success-shape contract cases per route.
_QI_STATE: dict = {}


def _qi_setup(client, tokens):
    if _QI_STATE:
        return _QI_STATE
    from tests.test_quality_intelligence import seed_ng
    seed_ng("FWL-01", "CP-17", 3)
    r = assert_ok(client.post("/api/v1/intelligence/alerts/run-detection",
                              headers=auth(tokens, "qe01")))
    alert = next(a for a in r.json()["alerts_created"] + r.json()["alerts_updated"]
                 if a["machine_code"] == "FWL-01")
    machines = assert_ok(client.get("/api/v1/machines?limit=100",
                                    headers=auth(tokens, "qe01"))).json()
    rows = machines["data"] if isinstance(machines, dict) else machines
    machine_id = next(m["id"] for m in rows if m["code"] == "FWL-01")
    shifts = assert_ok(client.get("/api/v1/intelligence/shifts",
                                  headers=auth(tokens, "qe01"))).json()
    _QI_STATE.update({"alert": alert, "machine_id": machine_id, "shifts": shifts})
    return _QI_STATE


@contract_case("GET", "/api/v1/intelligence/dashboard")
def test_contract_intelligence_dashboard(client, tokens):
    body = assert_ok(client.get("/api/v1/intelligence/dashboard",
                                headers=auth(tokens, "qe01"))).json()
    for key in ("active_alerts", "alerts_by_severity",
                "most_frequent_ng_checkpoints", "historical_trends"):
        assert key in body


@contract_case("GET", "/api/v1/intelligence/defect-history")
def test_contract_intelligence_defect_history(client, tokens):
    _qi_setup(client, tokens)
    body = assert_ok(client.get(
        "/api/v1/intelligence/defect-history?checkpoint_code=CP-17",
        headers=auth(tokens, "qe01"))).json()
    assert isinstance(body, list) and body
    assert body[0]["checkpoint_code"] == "CP-17"


@contract_case("GET", "/api/v1/intelligence/alerts")
def test_contract_intelligence_alerts_list(client, tokens):
    _qi_setup(client, tokens)
    body = assert_ok(client.get("/api/v1/intelligence/alerts",
                                headers=auth(tokens, "qe01"))).json()
    assert isinstance(body, list) and body
    assert {"id", "severity", "status", "repeat_count"} <= set(body[0])


@contract_case("POST", "/api/v1/intelligence/alerts/run-detection")
def test_contract_intelligence_run_detection(client, tokens):
    body = assert_ok(client.post("/api/v1/intelligence/alerts/run-detection",
                                 headers=auth(tokens, "qe01"))).json()
    assert {"alerts_created", "alerts_updated", "config_version"} <= set(body)


@contract_case("POST", "/api/v1/intelligence/alerts/escalate-overdue")
def test_contract_intelligence_escalate_overdue(client, tokens):
    body = assert_ok(client.post("/api/v1/intelligence/alerts/escalate-overdue",
                                 headers=auth(tokens, "qe01"))).json()
    assert isinstance(body["auto_escalated"], list)


@contract_case("GET", "/api/v1/intelligence/alerts/{alert_id}")
def test_contract_intelligence_alert_detail(client, tokens):
    alert = _qi_setup(client, tokens)["alert"]
    body = assert_ok(client.get(f"/api/v1/intelligence/alerts/{alert['id']}",
                                headers=auth(tokens, "qe01"))).json()
    assert body["id"] == alert["id"] and "acknowledgements" in body


@contract_case("POST", "/api/v1/intelligence/alerts/{alert_id}/assign")
def test_contract_intelligence_alert_assign(client, tokens):
    alert = _qi_setup(client, tokens)["alert"]
    body = assert_ok(client.post(
        f"/api/v1/intelligence/alerts/{alert['id']}/assign",
        headers=auth(tokens, "qe01"), json={"remarks": "assigned"})).json()
    assert body["id"] == alert["id"]


@contract_case("POST", "/api/v1/intelligence/alerts/{alert_id}/acknowledge")
def test_contract_intelligence_alert_acknowledge(client, tokens):
    alert = _qi_setup(client, tokens)["alert"]
    body = assert_ok(client.post(
        f"/api/v1/intelligence/alerts/{alert['id']}/acknowledge",
        headers=auth(tokens, "qe01"), json={})).json()
    assert body["status"] == "ACKNOWLEDGED"


@contract_case("POST", "/api/v1/intelligence/alerts/{alert_id}/escalate")
def test_contract_intelligence_alert_escalate(client, tokens):
    alert = _qi_setup(client, tokens)["alert"]
    body = assert_ok(client.post(
        f"/api/v1/intelligence/alerts/{alert['id']}/escalate",
        headers=auth(tokens, "qe01"), json={})).json()
    assert body["status"] == "ESCALATED"


@contract_case("POST", "/api/v1/intelligence/alerts/{alert_id}/resolve")
def test_contract_intelligence_alert_resolve(client, tokens):
    alert = _qi_setup(client, tokens)["alert"]
    body = assert_ok(client.post(
        f"/api/v1/intelligence/alerts/{alert['id']}/resolve",
        headers=auth(tokens, "qe01"),
        json={"remarks": "contract test resolution"})).json()
    assert body["status"] == "RESOLVED"


@contract_case("POST", "/api/v1/intelligence/alerts/{alert_id}/close")
def test_contract_intelligence_alert_close(client, tokens):
    alert = _qi_setup(client, tokens)["alert"]
    body = assert_ok(client.post(
        f"/api/v1/intelligence/alerts/{alert['id']}/close",
        headers=auth(tokens, "qm01"),
        json={"remarks": "contract test closure"})).json()
    assert body["status"] == "CLOSED"


@contract_case("GET", "/api/v1/intelligence/alert-config")
def test_contract_intelligence_alert_config_get(client, tokens):
    body = assert_ok(client.get("/api/v1/intelligence/alert-config",
                                headers=auth(tokens, "qe01"))).json()
    assert {"version", "min_repeat_count", "window_hours", "disclaimer"} <= set(body)


@contract_case("PUT", "/api/v1/intelligence/alert-config")
def test_contract_intelligence_alert_config_put(client, tokens):
    cfg = assert_ok(client.get("/api/v1/intelligence/alert-config",
                               headers=auth(tokens, "qm01"))).json()
    payload = {k: cfg[k] for k in ("min_repeat_count", "window_hours",
                                   "severity_thresholds", "escalation_hours",
                                   "surge_multiplier", "surge_min_count",
                                   "area_detection_enabled", "responsible_role")}
    body = assert_ok(client.put("/api/v1/intelligence/alert-config",
                                headers=auth(tokens, "qm01"), json=payload)).json()
    assert body["version"] == cfg["version"] + 1


@contract_case("GET", "/api/v1/intelligence/machine-health")
def test_contract_intelligence_machine_health(client, tokens):
    body = assert_ok(client.get("/api/v1/intelligence/machine-health",
                                headers=auth(tokens, "qe01"))).json()
    assert len(body["ranking"]) >= 41 and "disclaimer" in body


@contract_case("GET", "/api/v1/intelligence/machine-health/areas/comparison")
def test_contract_intelligence_area_comparison(client, tokens):
    body = assert_ok(client.get(
        "/api/v1/intelligence/machine-health/areas/comparison",
        headers=auth(tokens, "qe01"))).json()
    assert len(body["areas"]) == 3


@contract_case("GET", "/api/v1/intelligence/machine-health/{machine_id}")
def test_contract_intelligence_machine_health_detail(client, tokens):
    machine_id = _qi_setup(client, tokens)["machine_id"]
    body = assert_ok(client.get(
        f"/api/v1/intelligence/machine-health/{machine_id}",
        headers=auth(tokens, "qe01"))).json()
    assert body["machine_id"] == machine_id and "category" in body


@contract_case("GET", "/api/v1/intelligence/machine-health/{machine_id}/history")
def test_contract_intelligence_machine_health_history(client, tokens):
    machine_id = _qi_setup(client, tokens)["machine_id"]
    assert_ok(client.get(f"/api/v1/intelligence/machine-health/{machine_id}",
                         headers=auth(tokens, "qe01")))
    body = assert_ok(client.get(
        f"/api/v1/intelligence/machine-health/{machine_id}/history",
        headers=auth(tokens, "qe01"))).json()
    assert isinstance(body, list) and body


@contract_case("GET", "/api/v1/intelligence/health-config")
def test_contract_intelligence_health_config_get(client, tokens):
    body = assert_ok(client.get("/api/v1/intelligence/health-config",
                                headers=auth(tokens, "qe01"))).json()
    assert {"version", "weights", "bands", "disclaimer"} <= set(body)


@contract_case("PUT", "/api/v1/intelligence/health-config")
def test_contract_intelligence_health_config_put(client, tokens):
    cfg = assert_ok(client.get("/api/v1/intelligence/health-config",
                               headers=auth(tokens, "qm01"))).json()
    body = assert_ok(client.put(
        "/api/v1/intelligence/health-config", headers=auth(tokens, "qm01"),
        json={"weights": cfg["weights"], "bands": cfg["bands"],
              "min_inspections": cfg["min_inspections"]})).json()
    assert body["version"] == cfg["version"] + 1


@contract_case("GET", "/api/v1/intelligence/shifts")
def test_contract_intelligence_shifts_list(client, tokens):
    body = assert_ok(client.get("/api/v1/intelligence/shifts",
                                headers=auth(tokens, "qe01"))).json()
    assert isinstance(body, list) and body and "is_demo" in body[0]


@contract_case("POST", "/api/v1/intelligence/shifts")
def test_contract_intelligence_shifts_create(client, tokens):
    shift = _qi_setup(client, tokens)["shifts"][0]
    body = assert_ok(client.post(
        "/api/v1/intelligence/shifts", headers=auth(tokens, "qm01"),
        json={"area_id": shift["area_id"],
              "name": f"Contract Shift {uuid.uuid4().hex[:6]}",
              "start_time": "07:00", "end_time": "15:00",
              "timezone": "Asia/Kolkata"}), status=201).json()
    assert body["is_demo"] is False
    _QI_STATE["created_shift"] = body


@contract_case("PATCH", "/api/v1/intelligence/shifts/{shift_id}")
def test_contract_intelligence_shifts_patch(client, tokens):
    shift = _QI_STATE.get("created_shift") or _qi_setup(client, tokens)["shifts"][0]
    body = assert_ok(client.patch(
        f"/api/v1/intelligence/shifts/{shift['id']}",
        headers=auth(tokens, "qm01"), json={"start_time": "07:30"})).json()
    assert body["start_time"] == "07:30"


@contract_case("GET", "/api/v1/intelligence/handovers")
def test_contract_intelligence_handovers_list(client, tokens):
    body = assert_ok(client.get("/api/v1/intelligence/handovers",
                                headers=auth(tokens, "qe01"))).json()
    assert isinstance(body, list)


@contract_case("POST", "/api/v1/intelligence/handovers/generate")
def test_contract_intelligence_handover_generate(client, tokens):
    shift = _qi_setup(client, tokens)["shifts"][0]
    body = assert_ok(client.post(
        "/api/v1/intelligence/handovers/generate",
        headers=auth(tokens, "qe01"), json={"shift_id": shift["id"]})).json()
    assert "summary" in body and "items" in body
    _QI_STATE["handover"] = body


@contract_case("POST", "/api/v1/intelligence/handovers/generate-due")
def test_contract_intelligence_handover_generate_due(client, tokens):
    body = assert_ok(client.post("/api/v1/intelligence/handovers/generate-due",
                                 headers=auth(tokens, "qe01"))).json()
    assert isinstance(body["generated"], list) and body["generated"]


@contract_case("GET", "/api/v1/intelligence/handovers/{handover_id}")
def test_contract_intelligence_handover_detail(client, tokens):
    handover = _QI_STATE.get("handover")
    if not handover:
        shift = _qi_setup(client, tokens)["shifts"][0]
        handover = assert_ok(client.post(
            "/api/v1/intelligence/handovers/generate",
            headers=auth(tokens, "qe01"),
            json={"shift_id": shift["id"]})).json()
        _QI_STATE["handover"] = handover
    body = assert_ok(client.get(
        f"/api/v1/intelligence/handovers/{handover['id']}",
        headers=auth(tokens, "qe01"))).json()
    assert body["id"] == handover["id"]


@contract_case("POST", "/api/v1/intelligence/handovers/{handover_id}/acknowledge")
def test_contract_intelligence_handover_acknowledge(client, tokens):
    # Fresh shift + past date guarantees an unacknowledged handover.
    from datetime import date, timedelta
    shift = _QI_STATE.get("created_shift") or _qi_setup(client, tokens)["shifts"][0]
    handover = assert_ok(client.post(
        "/api/v1/intelligence/handovers/generate",
        headers=auth(tokens, "qe01"),
        json={"shift_id": shift["id"],
              "shift_date": (date.today() - timedelta(days=3)).isoformat()})).json()
    _QI_STATE["ack_handover"] = handover
    body = assert_ok(client.post(
        f"/api/v1/intelligence/handovers/{handover['id']}/acknowledge",
        headers=auth(tokens, "qe01"), json={"ack_role": "OUTGOING"})).json()
    assert body["status"] in ("OUTGOING_REVIEWED", "COMPLETED")


@contract_case("GET", "/api/v1/intelligence/handovers/{handover_id}/pdf")
def test_contract_intelligence_handover_pdf(client, tokens):
    handover = _QI_STATE.get("ack_handover") or _QI_STATE.get("handover")
    assert handover, "handover contract case must run first"
    resp = assert_ok(client.get(
        f"/api/v1/intelligence/handovers/{handover['id']}/pdf",
        headers=auth(tokens, "qe01")))
    assert resp.content.startswith(b"%PDF")
