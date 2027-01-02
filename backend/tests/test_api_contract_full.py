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
    # Logout authenticates by refresh-token possession (FPA-QA-004) so an
    # expired access token cannot block revocation; no access token needed.
    ("POST", "/api/v1/auth/logout"),
    # Password reset (FPA-QA-016): token-possession / generic response.
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/reset-password"),
    # Factory TV wallboard (Ajju explicit): no-login, allowlist-
    # sanitized machine/status/counts only — zero PII/identifiers.
    ("GET", "/api/v1/dashboard/shop-floor/public"),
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
    assert_keys(body, {"data", "next_cursor", "has_more", "total", "page", "page_size"}, ctx)
    assert isinstance(body["data"], list)
    assert body["next_cursor"] is None or isinstance(body["next_cursor"], str)
    assert_bool(body["has_more"], f"{ctx}.has_more")
    if body["has_more"]:
        assert body["next_cursor"], "has_more=True requires a next_cursor"


USER_KEYS = {"id", "username", "full_name", "email", "employee_id",
             "is_active", "must_change_password", "roles", "permissions"}
ROLES = {"INSPECTOR", "QUALITY_ENGINEER", "QUALITY_MANAGER", "ADMINISTRATOR",
         "STORE_RECEIVER"}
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
                "area", "area_name", "message", "qr_payload", "qr_id"}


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
        assert_keys(rev, {"id", "revision_code", "is_current", "notes",
                          "effective_from"}, f"{ctx}.revision")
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
                         "published_by", "published_at", "checkpoints"}


def assert_template_version_out(tv, ctx="template_version"):
    assert_keys(tv, TEMPLATE_VERSION_KEYS, ctx)
    assert_uuid(tv["id"], ctx)
    assert_uuid(tv["template_id"], ctx)
    assert_int(tv["version_number"], ctx)
    assert tv["status"] in {"DRAFT", "PUBLISHED", "RETIRED"}
    assert isinstance(tv["rule_set"], dict)
    assert_int(tv["rule_set_version"], ctx)
    assert_str_or_none(tv["change_note"], ctx)
    if tv["published_by"] is not None:
        assert_uuid(tv["published_by"], ctx)
    assert_str_or_none(tv["published_at"], ctx)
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
        assert_keys(p, {"id", "download_url", "caption", "content_type",
                        "part_id", "area_id"}, f"{ctx}.reference_photo")
        assert_uuid(p["id"], ctx)
        assert isinstance(p["download_url"], str)
        assert isinstance(p["content_type"], str)


INSPECTION_KEYS = {
    "id", "inspection_number", "status", "version", "revision_number",
    "machine_id", "area_id", "part_revision_id", "template_version_id",
    "inspector_id", "surface_grade_id", "grade_note", "batch_lot",
    "material_batch_id", "internal_lot_code",
    "status_reasons", "submitted_at", "valid_until", "inspection_kind",
    "closed_at", "created_at",
    "updated_at",
    "machine", "part", "inspector", "machine_name", "inspector_name",
    "area_name", "surface_grade", "grade_code", "grade_label",
    "checkpoint_count", "barcode_count", "photo_count", "review_count",
    "checkpoints", "barcodes", "photos", "reviews",
    "gauge_usages"}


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
    assert i["valid_until"] is None or _iso_ok(i["valid_until"])
    assert i["inspection_kind"] in {"FPA", "PATROL", "CHANGEOVER"}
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
    for f in ("machine_name", "inspector_name", "area_name",
              "grade_code", "grade_label"):
        assert_str_or_none(i[f], f"{ctx}.{f}")
    if i["surface_grade"] is not None:
        assert_keys(i["surface_grade"], {"id", "code", "label"},
                    f"{ctx}.surface_grade")
        assert_uuid(i["surface_grade"]["id"], ctx)
        assert i["grade_code"] == i["surface_grade"]["code"]
        assert i["grade_label"] == i["surface_grade"]["label"]
    for f in ("checkpoint_count", "barcode_count", "photo_count",
              "review_count"):
        assert_int(i[f], f"{ctx}.{f}")
        assert i[f] >= 0
    for cp in i["checkpoints"]:
        assert_keys(cp, {"id", "checkpoint_id", "code", "label", "result_type",
                         "is_required", "is_enabled", "sort_order",
                         "photo_required", "result_value", "numeric_value",
                         "verdict", "remark", "snapshot", "gauge"}, f"{ctx}.checkpoint")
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
    r = client.post("/api/v1/machines", headers=auth(tokens, "admin"), json={
        "area_id": make_area_id(client, tokens), "code": uniq("CTM")[:32],
        "name": "Contract Test Machine"})
    return assert_ok(r, 201).json()


def make_part(client, tokens):
    r = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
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
              "/api/v1/reports/exports/{export_id}/download",
              "/api/v1/gauges/{gauge_id}/calibrations/{record_id}/certificate",
              "/api/v1/golden-samples/{sample_id}/content",
              "/api/v1/imports/templates/{entity}",
              "/api/v1/imports/{job_id}/errors.xlsx",
              "/api/v1/qr-labels/machines/{machine_id}/label.pdf",
              "/api/v1/containment/{record_id}/tag-pdf",
              "/api/v1/surface-grades/{grade_id}/reference-photos/{photo_id}"}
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
    if path == "/api/v1/photos/{photo_id}/content":
        # SEC-FPA-026: signed-URL route; unsigned + unauthenticated +
        # nonexistent photo -> 404 envelope (no existence oracle).
        assert_error(resp, 404, "NOT_FOUND")
    else:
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
    ("PATCH", "/api/v1/surface-grades/{grade_id}", "inspector01"),
    ("POST", "/api/v1/surface-grades/{grade_id}/reference-photos", "inspector01"),
    ("DELETE", "/api/v1/surface-grades/{grade_id}/reference-photos/{photo_id}",
     "inspector01"),
    ("POST", "/api/v1/inspections/barcode-lookup", "inspector01"),
    ("POST", "/api/v1/inspections/{inspection_id}/reviews", "inspector01"),
    # Separation of duties: Administrator has NO quality review/create.
    ("POST", "/api/v1/inspections/{inspection_id}/reviews", "admin"),
    ("POST", "/api/v1/inspections/{inspection_id}/close", "admin"),
    ("GET", "/api/v1/reviews/queue", "inspector01"),
    ("GET", "/api/v1/audit-logs/verify-chain", "inspector01"),
    ("GET", "/api/v1/settings", "qe01"),
    ("PATCH", "/api/v1/settings/{key}", "qm01"),  # QM: settings:read only
    # SQM-3: reports QE/QM/Admin, config QM only, SCAR close QM only.
    ("GET", "/api/v1/sqm/suppliers/reports", "inspector01"),
    ("GET", "/api/v1/sqm/reports/S1", "inspector01"),
    ("POST", "/api/v1/sqm/scorecard-config", "qe01"),
    ("POST", "/api/v1/sqm/scorecard-config", "admin"),
    ("POST", "/api/v1/sqm/scars", "inspector01"),
    ("POST", "/api/v1/sqm/scars/{scar_id}/close", "inspector01"),
    ("POST", "/api/v1/sqm/scars/{scar_id}/close", "admin"),
    ("POST", "/api/v1/sqm/scars/{scar_id}/supplier-response", "admin"),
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
    ("POST", "/api/v1/machines", "admin", {"code": "X"}, None),
    ("PATCH", "/api/v1/machines/{machine_id}", "admin", {"is_active": 1.5}, None),
    ("POST", "/api/v1/machines/qr/validate", "inspector01", {}, None),
    ("POST", "/api/v1/machines/qr/validate", "inspector01",
     {"qr_payload": "not-a-qr"}, None),
    ("POST", "/api/v1/parts", "admin", {"part_number": "X"}, None),
    ("PATCH", "/api/v1/parts/{part_id}", "admin", {"is_active": "maybe"}, None),
    ("POST", "/api/v1/parts/{part_id}/revisions", "admin", {}, None),
    ("POST", "/api/v1/inspection-templates", "qm01", {"code": "X"}, None),
    ("PATCH", "/api/v1/template-versions/{version_id}", "qm01",
     {"rule_set": "not-a-dict"}, None),
    ("PUT", "/api/v1/template-versions/{version_id}/checkpoints", "qm01",
     {"checkpoints": [{"checkpoint_id": "not-a-uuid", "label": "x",
                       "sort_order": 1}]}, None),
    ("PATCH", "/api/v1/surface-grades/{grade_id}", "qm01",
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
    ("PATCH", "/api/v1/machines/{machine_id}", "admin"),
    ("DELETE", "/api/v1/machines/{machine_id}", "admin"),
    ("POST", "/api/v1/machines/{machine_id}/qr-codes", "admin"),
    ("GET", "/api/v1/machines/{machine_id}/qr-label.pdf", "admin"),
    ("PATCH", "/api/v1/parts/{part_id}", "admin"),
    ("POST", "/api/v1/parts/{part_id}/revisions", "admin"),
    ("POST", "/api/v1/inspection-templates/{template_id}/versions", "qm01"),
    ("GET", "/api/v1/template-versions/{version_id}", "qe01"),
    ("PATCH", "/api/v1/template-versions/{version_id}", "qm01"),
    ("PUT", "/api/v1/template-versions/{version_id}/checkpoints", "qm01"),
    ("POST", "/api/v1/template-versions/{version_id}/publish", "qm01"),
    ("POST", "/api/v1/template-versions/{version_id}/retire", "qm01"),
    ("PATCH", "/api/v1/surface-grades/{grade_id}", "qm01"),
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


@contract_case("POST", "/api/v1/auth/forgot-password")
@contract_case("POST", "/api/v1/auth/reset-password")
@contract_case("POST", "/api/v1/devices/push-token/unregister")
def test_password_reset_and_push_unregister_shape(client, tokens):
    # Forgot-password: identical generic MessageOut, no enumeration.
    assert_message(client.post("/api/v1/auth/forgot-password", json={
        "email": "nobody-contract@example.com"}))
    assert_error(client.post("/api/v1/auth/forgot-password", json={}),
                 422, "VALIDATION_ERROR")
    # Reset with an unknown token: generic 422, no oracle.
    assert_error(client.post("/api/v1/auth/reset-password", json={
        "token": "contract-unknown-token", "new_password": "NewPass@4567"}),
        422, "VALIDATION_ERROR")
    # Reset success shape: seed a reset token row directly (email delivery
    # is out of contract scope; flow is pinned in test_password_reset_push).
    username = uniq("ctreset").lower()
    created = assert_ok(client.post("/api/v1/users", headers=auth(tokens, "admin"),
                                    json={"username": username,
                                          "full_name": "Contract Reset",
                                          "email": f"{username}@example.com",
                                          "password": "ChangeMe@123",
                                          "roles": ["INSPECTOR"]}), 201).json()
    from datetime import timedelta

    from app import models
    from app.database import SessionLocal
    from app.security import hash_token
    from app.services import utcnow
    raw = f"contract-reset-{uuid.uuid4().hex}"
    db = SessionLocal()
    try:
        db.add(models.PasswordResetToken(
            user_id=uuid.UUID(created["id"]), token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=30)))
        db.commit()
    finally:
        db.close()
    assert_message(client.post("/api/v1/auth/reset-password", json={
        "token": raw, "new_password": "ResetPass@789"}))
    assert_token_response(login(client, username, "ResetPass@789"))
    # Push unregister: authenticated, idempotent MessageOut; 401 without.
    assert_error(client.post("/api/v1/devices/push-token/unregister",
                             json={"device_id": "contract-device"}),
                 401, "UNAUTHENTICATED")
    assert_message(client.post(
        "/api/v1/devices/push-token/unregister",
        headers=auth(tokens, "inspector01"),
        json={"device_id": "contract-device"}))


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
              "new_password": "NewPass@4567"}))
    # Old password dead, new password works.
    assert_error(client.post("/api/v1/auth/login", json={
        "username": username, "password": "ChangeMe@123"}), 401)
    assert_token_response(login(client, username, "NewPass@4567"))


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
        assert m["qr_payload"] is None, "SEC-FPA-021: inspector list hides QR"

    created = make_machine(client, tokens)
    assert_machine_out(created, "POST /machines")
    assert created["is_active"] is True and created["qr_payload"]

    fetched = assert_ok(client.get(f"/api/v1/machines/{created['id']}",
                                   headers=auth(tokens, "inspector01"))).json()
    assert_machine_out(fetched, "GET /machines/{id}")
    assert fetched["id"] == created["id"]

    patched = assert_ok(client.patch(
        f"/api/v1/machines/{created['id']}", headers=auth(tokens, "admin"),
        json={"name": "Contract Machine Renamed"})).json()
    assert_machine_out(patched, "PATCH /machines/{id}")
    assert patched["name"] == "Contract Machine Renamed"
    assert patched["version"] > created["version"]

    replaced = assert_ok(client.post(
        f"/api/v1/machines/{created['id']}/qr-codes",
        headers=auth(tokens, "admin"))).json()
    assert_machine_out(replaced, "POST /machines/{id}/qr-codes")
    assert replaced["qr_payload"] != created["qr_payload"]

    label = assert_ok(client.get(
        f"/api/v1/machines/{created['id']}/qr-label.pdf",
        headers=auth(tokens, "admin")))
    assert label.headers["content-type"].startswith("application/pdf")
    assert label.content.startswith(b"%PDF")
    assert "attachment" in label.headers.get("content-disposition", "")
    assert ".pdf" in label.headers["content-disposition"]

    deleted = assert_ok(client.delete(f"/api/v1/machines/{created['id']}",
                                      headers=auth(tokens, "admin"))).json()
    assert_machine_out(deleted, "machine soft-delete")
    assert deleted["message"]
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
        headers=auth(tokens, "admin"))
    assert_message(resp)
    after = assert_ok(client.get(f"/api/v1/machines/{machine['id']}",
                                 headers=auth(tokens, "admin"))).json()
    assert after["qr_payload"] is None and after["qr_id"] is None
    # Revoked label no longer validates.
    assert_error(client.post("/api/v1/machines/qr/validate",
                             headers=auth(tokens, "inspector01"),
                             json={"qr_payload": machine["qr_payload"]}), 404)

    machine2 = make_machine(client, tokens)
    public_token = machine2["qr_payload"].split(":")[1]
    resp = client.post(
        f"/api/v1/machines/{machine2['id']}/qr-codes/{public_token}/revoke",
        headers=auth(tokens, "admin"))
    assert_message(resp)
    # Cleanup: revoked-QR machines must not leak into sync reference-data
    # (which asserts every synced machine carries a QR payload).
    for m in (machine, machine2):
        deleted = assert_ok(client.delete(f"/api/v1/machines/{m['id']}",
                                          headers=auth(tokens, "admin"))).json()
        assert_machine_out(deleted, "machine soft-delete")
        assert deleted["message"]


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
        f"/api/v1/parts/{created['id']}", headers=auth(tokens, "admin"),
        json={"name": "Contract Part Renamed"})).json()
    assert_part_out(patched, "PATCH /parts/{id}")
    assert patched["name"] == "Contract Part Renamed"

    revised = assert_ok(client.post(
        f"/api/v1/parts/{created['id']}/revisions", headers=auth(tokens, "admin"),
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
                                     headers=auth(tokens, "qm01"))).json()
    assert isinstance(templates, list) and templates
    for t in templates:
        assert_template_out(t, "templates[]")
    global_tpl = next(t for t in templates if t["code"] == "GLOBAL-FPA")
    assert global_tpl["published_version"] is not None
    assert len(global_tpl["published_version"]["checkpoints"]) == 20

    checkpoints = assert_ok(client.get("/api/v1/checkpoints",
                                       headers=auth(tokens, "qm01"))).json()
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
        "/api/v1/inspection-templates", headers=auth(tokens, "qm01"), json={
            "code": uniq("TPL"), "name": "Contract Template",
            "part_id": part["id"]}), 201).json()
    assert_template_out(created, "POST /inspection-templates")
    assert created["published_version"] is None

    version = assert_ok(client.post(
        f"/api/v1/inspection-templates/{created['id']}/versions",
        headers=auth(tokens, "qm01")), 201).json()
    assert_template_version_out(version, "POST .../versions")
    assert version["status"] == "DRAFT" and version["version_number"] == 1

    versions = assert_ok(client.get(
        f"/api/v1/inspection-templates/{created['id']}/versions",
        headers=auth(tokens, "qm01"))).json()
    assert isinstance(versions, list) and len(versions) == 1
    assert_template_version_out(versions[0], "GET .../versions[]")

    fetched = assert_ok(client.get(f"/api/v1/template-versions/{version['id']}",
                                   headers=auth(tokens, "qm01"))).json()
    assert_template_version_out(fetched, "GET /template-versions/{id}")

    # Bulk-assign one existing checkpoint definition (label copied from
    # the seeded placeholder — no checkpoint name/limit invented here).
    bulk = assert_ok(client.put(
        f"/api/v1/template-versions/{version['id']}/checkpoints",
        headers=auth(tokens, "qm01"), json={"checkpoints": [{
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
        headers=auth(tokens, "qm01"),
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
                              headers=auth(tokens, "qm01"),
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
@contract_case("GET",
               "/api/v1/surface-grades/{grade_id}/reference-photos/{photo_id}")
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
        f"/api/v1/surface-grades/{grade_a['id']}", headers=auth(tokens, "qm01"),
        json={"label": grade_a["label"]})).json()  # no-op value, shape only
    assert_grade_out(patched, "PATCH /surface-grades/{id}")

    before_ids = {p["id"] for p in patched["reference_photos"]}
    uploaded = assert_ok(client.post(
        f"/api/v1/surface-grades/{grade_a['id']}/reference-photos",
        headers=auth(tokens, "qm01"),
        files={"file": ("ref.png", io.BytesIO(PNG_1PX), "image/png")}), 201).json()
    assert_grade_out(uploaded, "POST .../reference-photos")
    new_photos = [p for p in uploaded["reference_photos"]
                  if p["id"] not in before_ids]
    assert len(new_photos) == 1

    # Download (170th operation): any authenticated role can view the
    # reference image; bytes round-trip exactly.
    downloaded = assert_ok(client.get(
        f"/api/v1/surface-grades/{grade_a['id']}"
        f"/reference-photos/{new_photos[0]['id']}",
        headers=auth(tokens, "inspector01")))
    assert downloaded.content == PNG_1PX
    assert downloaded.headers["content-type"].startswith("image/png")
    assert downloaded.headers.get("x-content-type-options") == "nosniff"

    assert_message(client.delete(
        f"/api/v1/surface-grades/{grade_a['id']}"
        f"/reference-photos/{new_photos[0]['id']}",
        headers=auth(tokens, "qm01")))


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

    # SEC-FPA-019: disposition of the original is blocked while its
    # correction revision is open.
    assert_error(client.post(
        f"/api/v1/inspections/{insp['id']}/reviews",
        headers=auth(tokens, "qe01"),
        json={"action": "APPROVE", "comment": "contract: too soon"}),
        409, "CONFLICT")

    # Approve + close shape on a fresh submitted inspection.
    insp = make_draft(client, tokens)
    version, _ = complete_draft(client, tokens, insp, grade_code="B")
    assert_ok(client.post(
        f"/api/v1/inspections/{insp['id']}/submit",
        headers=auth(tokens, "inspector01"),
        json={"expected_version": version}))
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
        "APPROVE", "CLOSE"}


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
    # SEC-FPA-026: genuinely signed + expiring URL, not the bare path.
    assert re.fullmatch(
        rf"/api/v1/photos/{created['id']}/content\?exp=\d+&sig=[0-9a-f]{{64}}",
        url_body["url"]), url_body["url"]
    # The signed URL serves the bytes without an auth header...
    signed = assert_ok(client.get(url_body["url"]))
    assert signed.content == PNG_1PX
    # ...while a tampered signature does not.
    assert_error(client.get(url_body["url"][:-1] + (
        "0" if url_body["url"][-1] != "0" else "1")), 401,
        "UNAUTHENTICATED")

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
        assert_keys(n, {"id", "user_id", "type", "title", "body",
                        "entity_type", "entity_id", "is_read",
                        "created_at"}, "notification")
        assert_uuid(n["user_id"], "notification.user_id")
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
    assert_keys(summary, {"total", "by_status", "approval_rate",
                          "first_pass_rate", "first_pass_approved",
                          "submitted_count", "ok_vs_ng",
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


@contract_case("GET", "/api/v1/reports/inspector-options")
@contract_case("GET", "/api/v1/reports/catalog")
@contract_case("POST", "/api/v1/reports/exports")
@contract_case("GET", "/api/v1/reports/exports")
@contract_case("GET", "/api/v1/reports/exports/{export_id}")
@contract_case("GET", "/api/v1/reports/exports/{export_id}/download-url")
@contract_case("GET", "/api/v1/reports/exports/{export_id}/download")
def test_reports_shape_and_content_types(client, tokens):
    # FPA-QA-003: inspector-options contract (401 unauthenticated, 200
    # shape for reports:generate holders incl. QE without users:read).
    assert_error(client.get("/api/v1/reports/inspector-options"),
                 401, "UNAUTHENTICATED")
    options = assert_ok(client.get("/api/v1/reports/inspector-options",
                                   headers=auth(tokens, "qe01"))).json()
    assert isinstance(options, list)
    for entry in options:
        assert_keys(entry, {"id", "full_name", "username",
                            "inspection_count"}, "inspector-options[]")
        assert_uuid(entry["id"], "inspector-options")
        assert isinstance(entry["full_name"], str) and entry["full_name"]
        assert isinstance(entry["username"], str) and entry["username"]
        assert_int(entry["inspection_count"])
        assert entry["inspection_count"] > 0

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
        assert_keys(row, {"id", "actor_id", "actor_role", "actor_name",
                          "actor_username", "action",
                          "entity_type", "entity_id", "before", "after",
                          "created_at"}, "audit[]")
        assert_str_or_none(row["actor_name"], "audit")
        assert_str_or_none(row["actor_username"], "audit")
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


@contract_case("GET", "/api/v1/audit-logs/verify-chain")
def test_audit_verify_chain_shape(client, tokens):
    body = assert_ok(client.get("/api/v1/audit-logs/verify-chain",
                                headers=auth(tokens, "qm01"))).json()
    assert_keys(body, {"ok", "checked", "head_hash", "first_broken",
                       "verified_at"}, "verify-chain")
    assert isinstance(body["ok"], bool)
    assert_int(body["checked"], "verify-chain.checked")
    assert body["checked"] >= 0
    assert_str_or_none(body["head_hash"], "verify-chain")
    assert body["first_broken"] is None or isinstance(
        body["first_broken"], dict)
    assert_iso(body["verified_at"], "verify-chain.verified_at")
    # Admin holds audit:read too.
    assert_ok(client.get("/api/v1/audit-logs/verify-chain",
                         headers=auth(tokens, "admin")))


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
    # SEC-FPA-021: offline sync does not carry QR payloads to
    # read-only roles (scan validates against the printed label).
    assert all(m["qr_payload"] is None for m in ref["machines"])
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
                                        "bogus": True}],
                          "expected_version": insp["version"]})
    err = assert_error(resp, 422, "VALIDATION_ERROR")
    assert "bogus" in str(err["details"]["fields"])
    # ...but the mobile round-trip field validation_status (merged into
    # draft.barcodes by barcode-verify, re-sent at submit) is a declared
    # field: accepted, ignored, and recomputed by the server.
    resp = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                      headers=auth(tokens, "inspector01"), json={
                          "barcodes": [{"barcode_type": "INTERNAL",
                                        "value": uniq("BC"),
                                        "scan_source": "SCAN",
                                        "validation_status": "VALID"}],
                          "expected_version": insp["version"]})
    body = assert_ok(resp).json()
    assert body["barcodes"][0]["validation_status"] in {
        "VALID", "INVALID_FORMAT", "DUPLICATE_WARNING"}


def test_created_responses_carry_location_header(client, tokens):
    """GAP-C4: 201 + Location of the created resource (design §1.3)."""
    resp = client.post("/api/v1/parts", headers=auth(tokens, "admin"), json={
        "part_number": uniq("PN"), "name": "Location Probe"})
    assert resp.status_code == 201, resp.text
    assert resp.headers.get("location") == \
        f"/api/v1/parts/{resp.json()['id']}"

    resp = client.post("/api/v1/machines", headers=auth(tokens, "admin"), json={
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
                                               "value": shared}],
                                 "expected_version": insp["version"]}))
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


# ------------------------------------------------- i18n + voice remarks
@contract_case("GET", "/api/v1/i18n/languages")
def test_contract_i18n_languages(client, tokens):
    body = assert_ok(client.get("/api/v1/i18n/languages",
                                headers=auth(tokens, "inspector01"))).json()
    assert_keys(body, {"default_language", "languages", "voice"})
    assert body["default_language"] == "en"
    assert [x["code"] for x in body["languages"]] == ["en", "hi", "mr"]
    for lang in body["languages"]:
        assert_keys(lang, {"code", "name", "native_name"})
    assert_keys(body["voice"], {"audio_storage_enabled", "transcript_only"})
    assert_bool(body["voice"]["audio_storage_enabled"])
    assert_bool(body["voice"]["transcript_only"])


@contract_case("GET", "/api/v1/i18n/checkpoint-translations")
def test_contract_i18n_checkpoint_translations(client, tokens):
    body = assert_ok(client.get(
        "/api/v1/i18n/checkpoint-translations?language=hi",
        headers=auth(tokens, "inspector01"))).json()
    assert_keys(body, {"language", "default_language", "data"})
    assert body["language"] == "hi" and body["default_language"] == "en"
    assert len(body["data"]) >= 20
    assert "CP-01" in {r["checkpoint_code"] for r in body["data"]}
    for row in body["data"]:
        assert_keys(row, {"checkpoint_id", "checkpoint_code", "language",
                          "label", "instruction", "acceptance_criteria",
                          "is_reviewed", "has_translation",
                          "english_label", "updated_at"})
        assert_uuid(row["checkpoint_id"])
        assert row["checkpoint_code"].startswith("CP-")
        assert_str_or_none(row["label"])
        assert_bool(row["is_reviewed"])
        assert_bool(row["has_translation"])


@contract_case("PUT",
               "/api/v1/i18n/checkpoint-translations/{checkpoint_id}/{language}")
def test_contract_i18n_checkpoint_translation_upsert(client, tokens):
    listing = assert_ok(client.get(
        "/api/v1/i18n/checkpoint-translations?language=mr",
        headers=auth(tokens, "qe01"))).json()["data"]
    cp_id = listing[0]["checkpoint_id"]
    body = assert_ok(client.put(
        f"/api/v1/i18n/checkpoint-translations/{cp_id}/mr",
        headers=auth(tokens, "qm01"),  # translation manage QM-only
        json={"label": "तपासणी बिंदू [उदाहरण]", "is_reviewed": False})).json()
    assert body["checkpoint_id"] == cp_id
    assert body["language"] == "mr"
    assert body["has_translation"] is True
    assert body["is_reviewed"] is False


@contract_case("POST", "/api/v1/inspections/{inspection_id}/voice-remarks")
@contract_case("GET", "/api/v1/inspections/{inspection_id}/voice-remarks")
@contract_case("PATCH",
               "/api/v1/inspections/{inspection_id}/voice-remarks/{remark_id}")
def test_contract_voice_remarks(client, tokens):
    draft = make_draft(client, tokens)
    cp_id = draft["checkpoints"][0]["checkpoint_id"]
    url = f"/api/v1/inspections/{draft['id']}/voice-remarks"
    created = assert_ok(client.post(
        url, headers=auth(tokens, "inspector01"),
        json={"checkpoint_id": cp_id, "transcript": "पृष्ठभागावर ओरखडा",
              "language_code": "mr", "source": "VOICE"}), 201).json()
    assert_keys(created, {"id", "inspection_id", "checkpoint_id",
                          "checkpoint_code", "inspector_id", "transcript",
                          "language_code", "source", "audio_stored",
                          "client_mutation_id", "client_created_at",
                          "created_at", "updated_at"})
    assert_uuid(created["id"])
    assert created["transcript"] == "पृष्ठभागावर ओरखडा"  # verbatim
    assert created["audio_stored"] is False
    assert_iso(created["created_at"])

    listing = assert_ok(client.get(
        url, headers=auth(tokens, "inspector01"))).json()
    assert_keys(listing, {"data"})
    assert [x["id"] for x in listing["data"]] == [created["id"]]

    patched = assert_ok(client.patch(
        f"{url}/{created['id']}", headers=auth(tokens, "inspector01"),
        json={"transcript": "पृष्ठभागावर खोल ओरखडा"})).json()
    assert patched["transcript"] == "पृष्ठभागावर खोल ओरखडा"
    assert patched["language_code"] == "mr"


# ============================================================ gauges
# Gauge Calibration Tracker routes — success-shape contract cases.
GAUGE_KEYS = {
    "id", "code", "name", "gauge_type", "serial_number", "range_min",
    "range_max", "range_unit", "resolution", "resolution_unit",
    "certificate_number", "last_calibration_date", "calibration_due_date",
    "calibration_status", "days_until_due", "is_active", "usable",
    "notes", "version", "created_at", "updated_at"}
GAUGE_STATUSES = {"VALID", "EXPIRED", "INACTIVE", "NO_CALIBRATION",
                  "DUE_SOON"}


def assert_gauge_out(g, ctx="gauge"):
    assert_keys(g, GAUGE_KEYS, ctx)
    assert_uuid(g["id"], ctx)
    assert isinstance(g["code"], str) and g["code"]
    assert isinstance(g["name"], str) and g["name"]
    assert isinstance(g["gauge_type"], str) and g["gauge_type"]
    assert_str_or_none(g["serial_number"], ctx)
    for f in ("range_min", "range_max", "resolution"):
        assert g[f] is None or isinstance(g[f], (int, float)), (ctx, f)
        assert not isinstance(g[f], bool), (ctx, f)
    assert_str_or_none(g["range_unit"], ctx)
    assert_str_or_none(g["resolution_unit"], ctx)
    assert_str_or_none(g["certificate_number"], ctx)
    for f in ("last_calibration_date", "calibration_due_date"):
        assert g[f] is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", g[f]), (ctx, f)
    assert g["calibration_status"] in GAUGE_STATUSES, g["calibration_status"]
    assert g["days_until_due"] is None or isinstance(g["days_until_due"], int)
    assert_bool(g["is_active"], ctx)
    assert_bool(g["usable"], ctx)
    assert_str_or_none(g["notes"], ctx)
    assert_int(g["version"], ctx)
    assert_iso(g["created_at"], f"{ctx}.created_at")
    assert_iso(g["updated_at"], f"{ctx}.updated_at")


def _ct_make_gauge(client, tokens, *, due_offset=180, cal_offset=-30):
    from datetime import date, timedelta
    today = date.today()
    suffix = uuid.uuid4().hex[:8].upper()
    r = client.post("/api/v1/gauges", headers=auth(tokens, "qm01"), json={
        "code": f"G-{suffix}", "name": f"Contract Gauge {suffix}",
        "gauge_type": "Micrometer", "serial_number": f"SN-{suffix}",
        "range_min": 0, "range_max": 25, "range_unit": "mm",
        "resolution": 0.001, "resolution_unit": "mm", "is_active": True,
        "certificate_number": f"CERT-{suffix}",
        "last_calibration_date": (today + timedelta(days=cal_offset)).isoformat(),
        "calibration_due_date": (today + timedelta(days=due_offset)).isoformat(),
        "calibrated_by": "Contract Calibration Lab"})
    return assert_ok(r, 201).json()


@contract_case("POST", "/api/v1/gauges")
@contract_case("GET", "/api/v1/gauges")
@contract_case("GET", "/api/v1/gauges/{gauge_id}")
@contract_case("GET", "/api/v1/gauges/lookup")
@contract_case("PATCH", "/api/v1/gauges/{gauge_id}")
@contract_case("GET", "/api/v1/gauges/{gauge_id}/calibrations")
@contract_case("POST", "/api/v1/gauges/{gauge_id}/calibrations")
@contract_case("POST",
               "/api/v1/gauges/{gauge_id}/calibrations/{record_id}/certificate")
@contract_case("GET",
               "/api/v1/gauges/{gauge_id}/calibrations/{record_id}/certificate")
@contract_case("GET", "/api/v1/gauges/{gauge_id}/usage")
def test_gauge_lifecycle_shape(client, tokens):
    from datetime import date, timedelta
    created = _ct_make_gauge(client, tokens, due_offset=10)
    assert_gauge_out(created, "POST /gauges")
    assert created["calibration_status"] == "VALID"
    assert created["usable"] is True and created["is_active"] is True
    assert 0 <= created["days_until_due"] <= 10
    assert created["range_max"] == 25

    page = assert_ok(client.get("/api/v1/gauges?page=1&page_size=5",
                                headers=auth(tokens, "inspector01"))).json()
    assert_page(page, "gauges page")
    assert page["total"] >= 1
    for g in page["data"]:
        assert_gauge_out(g, "gauges[]")

    fetched = assert_ok(client.get(f"/api/v1/gauges/{created['id']}",
                                   headers=auth(tokens, "inspector01"))).json()
    assert_gauge_out(fetched, "GET /gauges/{id}")
    assert fetched["id"] == created["id"] and fetched["code"] == created["code"]

    for scan_value in (created["code"], created["serial_number"]):
        looked = assert_ok(client.get(
            f"/api/v1/gauges/lookup?code={scan_value}",
            headers=auth(tokens, "inspector01"))).json()
        assert_gauge_out(looked, "GET /gauges/lookup")
        assert looked["id"] == created["id"]

    patched = assert_ok(client.patch(
        f"/api/v1/gauges/{created['id']}", headers=auth(tokens, "qm01"),
        json={"name": "Contract Gauge Renamed"})).json()
    assert_gauge_out(patched, "PATCH /gauges/{id}")
    assert patched["name"] == "Contract Gauge Renamed"
    assert patched["version"] > created["version"]

    history = assert_ok(client.get(
        f"/api/v1/gauges/{created['id']}/calibrations",
        headers=auth(tokens, "qm01"))).json()  # calibration history: manage
    assert isinstance(history, list) and len(history) == 1
    record = history[0]
    assert_keys(record, {"id", "gauge_id", "certificate_number",
                         "calibration_date", "due_date", "calibrated_by",
                         "notes", "certificate", "recorded_by", "created_at"},
                "calibration record")
    assert_uuid(record["id"], "calibration record")
    assert record["gauge_id"] == created["id"]
    assert record["certificate_number"] == created["certificate_number"]
    assert record["certificate"] is None
    assert_iso(record["created_at"], "calibration.created_at")

    today = date.today()
    renewal = assert_ok(client.post(
        f"/api/v1/gauges/{created['id']}/calibrations",
        headers=auth(tokens, "qm01"), json={
            "certificate_number": f"CERT-{uuid.uuid4().hex[:8].upper()}",
            "calibration_date": today.isoformat(),
            "due_date": (today + timedelta(days=365)).isoformat(),
            "calibrated_by": "Contract Calibration Lab"}), 201).json()
    assert renewal["gauge_id"] == created["id"]
    assert renewal["certificate"] is None
    assert_gauge_out(renewal["gauge"], "POST calibration .gauge")
    assert renewal["gauge"]["calibration_status"] == "VALID"
    assert renewal["gauge"]["certificate_number"] == renewal["certificate_number"]

    from reportlab.pdfgen import canvas
    _buf = io.BytesIO()
    _c = canvas.Canvas(_buf)
    _c.drawString(72, 720, "contract certificate")
    _c.save()
    pdf = _buf.getvalue()
    cert_url = (f"/api/v1/gauges/{created['id']}"
                f"/calibrations/{renewal['id']}/certificate")
    uploaded = assert_ok(client.post(
        cert_url, headers=auth(tokens, "qm01"),
        files={"file": ("cert.pdf", io.BytesIO(pdf), "application/pdf")})).json()
    assert uploaded["id"] == renewal["id"]
    cert = uploaded["certificate"]
    assert_keys(cert, {"file_name", "content_type", "size_bytes", "sha256",
                       "version", "download_url"}, "certificate")
    assert cert["version"] == 1  # SEC-FPA-029 certificate versioning
    assert cert["content_type"] == "application/pdf"
    assert cert["size_bytes"] == len(pdf)
    assert re.fullmatch(r"[0-9a-f]{64}", cert["sha256"])
    assert isinstance(cert["download_url"], str) and cert["download_url"]

    download = assert_ok(client.get(cert_url,
                                    headers=auth(tokens, "qm01")))
    assert download.headers["content-type"].startswith("application/pdf")
    assert download.content == pdf
    assert "attachment" in download.headers["content-disposition"]

    usage = assert_ok(client.get(f"/api/v1/gauges/{created['id']}/usage",
                                 headers=auth(tokens, "qm01"))).json()
    assert_page(usage, "gauge usage page")
    assert usage["total"] == 0 and usage["data"] == []


@contract_case("GET", "/api/v1/gauges/expired")
@contract_case("GET", "/api/v1/gauges/upcoming")
@contract_case("POST", "/api/v1/gauges/reminders/run")
@contract_case("DELETE", "/api/v1/gauges/{gauge_id}")
def test_gauge_reports_reminders_delete_shape(client, tokens):
    expired = _ct_make_gauge(client, tokens, due_offset=-5, cal_offset=-370)
    assert expired["calibration_status"] == "EXPIRED"
    assert expired["usable"] is False
    due_soon = _ct_make_gauge(client, tokens, due_offset=10)

    report = assert_ok(client.get("/api/v1/gauges/expired?page_size=200",
                                  headers=auth(tokens, "qm01"))).json()
    assert_page(report, "expired gauges page")
    codes = [g["code"] for g in report["data"]]
    assert expired["code"] in codes
    assert due_soon["code"] not in codes
    for g in report["data"]:
        assert_gauge_out(g, "expired[]")
        assert g["calibration_status"] in ("EXPIRED", "INACTIVE")

    upcoming = assert_ok(client.get(
        "/api/v1/gauges/upcoming?within_days=30&page_size=200",
        headers=auth(tokens, "qm01"))).json()
    assert_page(upcoming, "upcoming gauges page")
    codes = [g["code"] for g in upcoming["data"]]
    assert due_soon["code"] in codes
    assert expired["code"] not in codes
    for g in upcoming["data"]:
        assert_gauge_out(g, "upcoming[]")
    dues = [g["calibration_due_date"] for g in upcoming["data"]]
    assert dues == sorted(dues), "upcoming must be soonest-first"

    run = assert_ok(client.post("/api/v1/gauges/reminders/run",
                                headers=auth(tokens, "qm01"),
                                json={"within_days": 30})).json()
    assert_keys(run, {"within_days", "gauges_flagged",
                      "gauges_flagged_count", "gauges_flagged_truncated",
                      "notifications_created", "recipients"}, "reminders run")
    assert run["within_days"] == 30
    assert_int(run["notifications_created"], "notifications_created")
    assert run["notifications_created"] >= 0
    assert_int(run["recipients"], "recipients")
    assert run["recipients"] >= 1
    flagged = [g["code"] for g in run["gauges_flagged"]]
    assert expired["code"] in flagged and due_soon["code"] in flagged
    for g in run["gauges_flagged"]:
        assert_keys(g, {"gauge_id", "code", "calibration_status",
                        "calibration_due_date"}, "flagged gauge")
        assert_uuid(g["gauge_id"], "flagged gauge")
        assert g["calibration_status"] in GAUGE_STATUSES

    assert_message(client.delete(f"/api/v1/gauges/{expired['id']}",
                                 headers=auth(tokens, "qm01")))
    after = assert_ok(client.get(f"/api/v1/gauges/{expired['id']}",
                                 headers=auth(tokens, "qm01"))).json()
    assert_gauge_out(after, "GET deleted gauge")
    assert after["is_active"] is False
    assert after["calibration_status"] == "INACTIVE"
    assert after["usable"] is False


# ============================================================ golden samples
GOLDEN_KEYS = {
    "id", "part_id", "part_number", "part_revision_id",
    "part_revision_code", "view_label", "revision_number",
    "reference_description", "status", "is_effective", "effective_date",
    "content_type", "size_bytes", "sha256", "original_filename",
    "content_url", "created_by", "created_by_name", "approved_by",
    "approved_by_name", "approved_at", "superseded_by_id",
    "superseded_at", "supersede_reason", "version", "created_at",
    "updated_at", "visual_aid_only"}


def assert_golden_out(s, ctx="golden sample"):
    assert_keys(s, GOLDEN_KEYS, ctx)
    assert_uuid(s["id"], ctx)
    assert_uuid(s["part_id"], ctx)
    assert_uuid(s["part_revision_id"], ctx)
    assert isinstance(s["part_number"], str) and s["part_number"]
    assert isinstance(s["view_label"], str) and s["view_label"]
    assert_int(s["revision_number"], ctx)
    assert s["status"] in {"DRAFT", "APPROVED", "SUPERSEDED"}, s["status"]
    assert_bool(s["is_effective"], ctx)
    assert s["effective_date"] is None or re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", s["effective_date"])
    assert s["content_type"] in {"image/png", "image/jpeg", "image/webp"}
    assert_int(s["size_bytes"], ctx)
    assert s["size_bytes"] > 0
    assert re.fullmatch(r"[0-9a-f]{64}", s["sha256"])
    assert s["content_url"] == f"/api/v1/golden-samples/{s['id']}/content"
    assert_uuid(s["created_by"], ctx)
    assert s["approved_by"] is None or _is_uuid(s["approved_by"])
    assert s["superseded_by_id"] is None or _is_uuid(s["superseded_by_id"])
    assert_int(s["version"], ctx)
    assert_iso(s["created_at"], f"{ctx}.created_at")
    assert_iso(s["updated_at"], f"{ctx}.updated_at")
    assert s["visual_aid_only"] is True


def _ct_upload_golden(client, tokens, part, view="Front"):
    r = client.post(f"/api/v1/parts/{part['id']}/golden-samples",
                    headers=auth(tokens, "qm01"),  # golden manage QM-only
                    data={"part_revision_id": part["revisions"][0]["id"],
                          "view_label": view,
                          "reference_description": "Contract master reference"},
                    files={"file": ("master.png", io.BytesIO(PNG_1PX),
                                    "image/png")})
    return assert_ok(r, 201).json()


def _ct_approved_golden(client, tokens, part, view="Front"):
    draft = _ct_upload_golden(client, tokens, part, view=view)
    from tests.test_golden_samples import _qm2
    r = client.post(f"/api/v1/golden-samples/{draft['id']}/approve",
                    headers=_qm2(client, tokens), json={})  # four-eyes QM
    return assert_ok(r).json()


@contract_case("POST", "/api/v1/parts/{part_id}/golden-samples")
@contract_case("PATCH", "/api/v1/golden-samples/{sample_id}")
@contract_case("GET", "/api/v1/golden-samples/{sample_id}")
@contract_case("POST", "/api/v1/golden-samples/{sample_id}/approve")
@contract_case("GET", "/api/v1/parts/{part_id}/golden-samples")
@contract_case("GET", "/api/v1/parts/{part_id}/golden-samples/effective")
@contract_case("GET", "/api/v1/golden-samples/{sample_id}/content")
@contract_case("GET", "/api/v1/golden-samples/{sample_id}/history")
@contract_case("POST", "/api/v1/golden-samples/{sample_id}/supersede")
@contract_case("DELETE", "/api/v1/golden-samples/{sample_id}")
def test_golden_sample_lifecycle_shape(client, tokens):
    import hashlib
    part = make_part(client, tokens)
    draft = _ct_upload_golden(client, tokens, part)
    assert_golden_out(draft, "POST golden sample")
    assert draft["part_id"] == part["id"]
    assert draft["part_revision_id"] == part["revisions"][0]["id"]
    assert draft["status"] == "DRAFT" and draft["is_effective"] is False
    assert draft["revision_number"] == 1
    assert draft["approved_by"] is None and draft["approved_at"] is None
    assert draft["sha256"] == hashlib.sha256(PNG_1PX).hexdigest()
    assert draft["size_bytes"] == len(PNG_1PX)

    patched = assert_ok(client.patch(
        f"/api/v1/golden-samples/{draft['id']}", headers=auth(tokens, "qm01"),
        json={"reference_description": "Contract master, updated"})).json()
    assert_golden_out(patched, "PATCH golden sample")
    assert patched["reference_description"] == "Contract master, updated"
    assert patched["version"] > draft["version"]

    fetched = assert_ok(client.get(f"/api/v1/golden-samples/{draft['id']}",
                                   headers=auth(tokens, "qe01"))).json()
    assert_golden_out(fetched, "GET golden sample")
    assert fetched["id"] == draft["id"] and fetched["status"] == "DRAFT"

    from tests.test_golden_samples import _qm2
    approved = assert_ok(client.post(
        f"/api/v1/golden-samples/{draft['id']}/approve",
        headers=_qm2(client, tokens),
        json={"note": "Contract approval"})).json()
    assert_golden_out(approved, "POST approve golden sample")
    assert approved["status"] == "APPROVED" and approved["is_effective"] is True
    assert approved["approved_by"] and approved["approved_at"]
    assert approved["effective_date"]

    listing = assert_ok(client.get(f"/api/v1/parts/{part['id']}/golden-samples",
                                   headers=auth(tokens, "inspector01"))).json()
    assert_keys(listing, {"data", "total", "visual_aid_only"}, "golden list")
    assert listing["visual_aid_only"] is True
    assert_int(listing["total"], "golden list.total")
    assert [s["id"] for s in listing["data"]] == [approved["id"]]
    assert_golden_out(listing["data"][0], "golden list[]")

    effective = assert_ok(client.get(
        f"/api/v1/parts/{part['id']}/golden-samples/effective",
        headers=auth(tokens, "inspector01"),
        params={"part_revision_id": part["revisions"][0]["id"]})).json()
    assert_keys(effective, {"data", "total", "visual_aid_only"},
                "golden effective")
    assert [s["id"] for s in effective["data"]] == [approved["id"]]
    assert effective["data"][0]["is_effective"] is True

    content = assert_ok(client.get(
        f"/api/v1/golden-samples/{approved['id']}/content",
        headers=auth(tokens, "inspector01")))
    assert content.headers["content-type"].startswith("image/png")
    assert content.content == PNG_1PX
    assert content.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert content.headers.get("x-golden-revision") == "1"

    history = assert_ok(client.get(
        f"/api/v1/golden-samples/{approved['id']}/history",
        headers=auth(tokens, "qe01"))).json()
    assert_keys(history, {"data", "total", "visual_aid_only"}, "golden history")
    assert [s["revision_number"] for s in history["data"]] == [1]
    assert [s["status"] for s in history["data"]] == ["APPROVED"]
    assert_golden_out(history["data"][0], "golden history[]")

    superseded = assert_ok(client.post(
        f"/api/v1/golden-samples/{approved['id']}/supersede",
        headers=auth(tokens, "qm01"),
        json={"reason": "Contract master retired"})).json()
    assert_golden_out(superseded, "POST supersede golden sample")
    assert superseded["status"] == "SUPERSEDED"
    assert superseded["is_effective"] is False
    assert superseded["supersede_reason"] == "Contract master retired"
    assert superseded["superseded_at"]

    throwaway = _ct_upload_golden(client, tokens, part, view="Back")
    assert_message(client.delete(f"/api/v1/golden-samples/{throwaway['id']}",
                                 headers=auth(tokens, "qm01")))
    assert_error(client.get(f"/api/v1/golden-samples/{throwaway['id']}",
                            headers=auth(tokens, "qe01")), 404, "NOT_FOUND")


@contract_case("POST",
               "/api/v1/inspections/{inspection_id}/golden-comparison-evidence")
@contract_case("GET",
               "/api/v1/inspections/{inspection_id}/golden-comparison-evidence")
def test_golden_comparison_evidence_shape(client, tokens):
    import hashlib
    machine, part = make_machine(client, tokens), make_part(client, tokens)
    approved = _ct_approved_golden(client, tokens, part)
    draft = assert_ok(client.post(
        "/api/v1/inspections", headers=auth(tokens, "inspector01"), json={
            "machine_id": machine["id"],
            "part_revision_id": part["revisions"][0]["id"],
            "batch_lot": uniq("LOT")}), 201).json()
    url = f"/api/v1/inspections/{draft['id']}/golden-comparison-evidence"
    created = assert_ok(client.post(
        url, headers=auth(tokens, "inspector01"),
        data={"golden_sample_id": approved["id"],
              "overlay_settings": '{"opacity_percent": 50, "zoom": 1.2}'},
        files={"file": ("capture.png", io.BytesIO(PNG_1PX), "image/png")}),
        201).json()
    assert_keys(created, {
        "id", "inspection_id", "inspection_photo_id", "photo_type",
        "photo_sha256", "photo_content_url", "golden_sample_id",
        "golden_revision_number", "golden_content_url", "view_label",
        "part_id", "part_revision_id", "machine_id", "captured_by",
        "overlay_settings", "created_at", "visual_aid_only"}, "evidence")
    assert_uuid(created["id"], "evidence")
    assert created["inspection_id"] == draft["id"]
    assert created["machine_id"] == machine["id"]
    assert created["part_id"] == part["id"]
    assert created["golden_sample_id"] == approved["id"]
    assert created["golden_revision_number"] == approved["revision_number"]
    assert created["photo_type"] == "GOLDEN_COMPARISON"
    assert created["photo_sha256"] == hashlib.sha256(PNG_1PX).hexdigest()
    assert created["overlay_settings"]["opacity_percent"] == 50
    assert created["visual_aid_only"] is True
    assert_iso(created["created_at"], "evidence.created_at")

    listing = assert_ok(client.get(
        url, headers=auth(tokens, "inspector01"))).json()
    assert_keys(listing, {"data", "total"}, "evidence list")
    assert listing["total"] == 1
    assert [e["id"] for e in listing["data"]] == [created["id"]]
    assert listing["data"][0]["golden_revision_number"] == 1


# ============================================================ repeat-defect warning
def assert_warning_scope(scope, ctx):
    assert_keys(scope, {"inspections_considered", "has_previous_ng",
                        "repeat_checkpoint_count", "checkpoints",
                        "last_inspections"}, ctx)
    assert_int(scope["inspections_considered"], ctx)
    assert_bool(scope["has_previous_ng"], ctx)
    assert_int(scope["repeat_checkpoint_count"], ctx)
    assert isinstance(scope["checkpoints"], list)
    assert isinstance(scope["last_inspections"], list)


def assert_warning_out(body, ctx="repeat-defect warning"):
    assert_keys(body, {
        "machine_id", "machine_code", "machine_name", "area_id", "part_id",
        "part_number", "warning_only", "blocking", "window_hours",
        "window_start", "window_end", "min_repeat_count",
        "lookback_inspections", "config_is_demo", "config_note",
        "machine_history", "machine_part_history", "part_history",
        "has_warning"} | ({"inspection_id", "inspection_status"}
                          if "inspection_id" in body else set()), ctx)
    assert_uuid(body["machine_id"], ctx)
    assert isinstance(body["machine_code"], str) and body["machine_code"]
    assert body["warning_only"] is True
    assert body["blocking"] is False
    assert_bool(body["has_warning"], ctx)
    assert_int(body["window_hours"], ctx)
    assert body["window_hours"] > 0
    assert_iso(body["window_start"], f"{ctx}.window_start")
    assert_iso(body["window_end"], f"{ctx}.window_end")
    assert_int(body["min_repeat_count"], ctx)
    assert_int(body["lookback_inspections"], ctx)
    assert_bool(body["config_is_demo"], ctx)
    assert_warning_scope(body["machine_history"], f"{ctx}.machine_history")


@contract_case("GET", "/api/v1/machines/{machine_id}/repeat-defects")
@contract_case("GET", "/api/v1/inspections/{inspection_id}/previous-defects")
def test_repeat_defect_warning_shape(client, tokens):
    machine, part = make_machine(client, tokens), make_part(client, tokens)
    body = assert_ok(client.get(
        f"/api/v1/machines/{machine['id']}/repeat-defects",
        headers=auth(tokens, "inspector01"),
        params={"part_id": part["id"]})).json()
    assert_warning_out(body, "GET repeat-defects")
    assert body["machine_id"] == machine["id"]
    assert body["machine_code"] == machine["code"]
    assert body["part_id"] == part["id"]
    assert body["part_number"] == part["part_number"]
    # Fresh machine + part: graceful empty history, never blocking.
    assert body["has_warning"] is False
    for scope_name in ("machine_history", "machine_part_history",
                       "part_history"):
        assert_warning_scope(body[scope_name], scope_name)
        assert body[scope_name]["has_previous_ng"] is False
        assert body[scope_name]["checkpoints"] == []
        assert body[scope_name]["inspections_considered"] == 0

    draft = assert_ok(client.post(
        "/api/v1/inspections", headers=auth(tokens, "inspector01"), json={
            "machine_id": machine["id"],
            "part_revision_id": part["revisions"][0]["id"],
            "batch_lot": uniq("LOT")}), 201).json()
    previous = assert_ok(client.get(
        f"/api/v1/inspections/{draft['id']}/previous-defects",
        headers=auth(tokens, "inspector01"))).json()
    assert_warning_out(previous, "GET previous-defects")
    assert previous["inspection_id"] == draft["id"]
    assert previous["inspection_status"] == "DRAFT"
    assert previous["machine_id"] == machine["id"]
    assert previous["part_id"] == part["id"]
    assert previous["has_warning"] is False
    # Warning lookup must not mutate the draft.
    detail = assert_ok(client.get(f"/api/v1/inspections/{draft['id']}",
                                  headers=auth(tokens, "inspector01"))).json()
    assert detail["status"] == "DRAFT"
    assert all(c["verdict"] == "UNSET" for c in detail["checkpoints"])


@contract_case("GET", "/api/v1/repeat-defect-warning/config")
@contract_case("PUT", "/api/v1/repeat-defect-warning/config")
def test_repeat_defect_warning_config_shape(client, tokens):
    cfg = assert_ok(client.get("/api/v1/repeat-defect-warning/config",
                               headers=auth(tokens, "qe01"))).json()
    assert_keys(cfg, {"window_hours", "min_repeat_count",
                      "lookback_inspections", "is_demo", "note",
                      "disclaimer"}, "repeat-defect-warning config")
    assert_int(cfg["window_hours"], "config.window_hours")
    assert cfg["window_hours"] > 0
    assert_int(cfg["min_repeat_count"], "config.min_repeat_count")
    assert_int(cfg["lookback_inspections"], "config.lookback_inspections")
    assert_bool(cfg["is_demo"], "config.is_demo")
    assert_str_or_none(cfg["note"], "config.note")
    assert isinstance(cfg["disclaimer"], str) and cfg["disclaimer"]

    # Round-trip the live values so other suites keep their thresholds.
    updated = assert_ok(client.put(
        "/api/v1/repeat-defect-warning/config", headers=auth(tokens, "qe01"),
        json={"window_hours": cfg["window_hours"],
              "min_repeat_count": cfg["min_repeat_count"],
              "lookback_inspections": cfg["lookback_inspections"],
              "note": cfg["note"]})).json()
    assert_keys(updated, set(cfg.keys()), "PUT repeat-defect-warning config")
    assert updated["window_hours"] == cfg["window_hours"]
    assert updated["min_repeat_count"] == cfg["min_repeat_count"]
    assert updated["lookback_inspections"] == cfg["lookback_inspections"]
    assert_bool(updated["is_demo"], "updated.is_demo")


# ============================================================ shop-floor TV
@contract_case("GET", "/api/v1/dashboard/shop-floor")
def test_shop_floor_tv_shape(client, tokens):
    body = assert_ok(client.get("/api/v1/dashboard/shop-floor",
                                headers=auth(tokens, "inspector01"))).json()
    assert_keys(body, {
        "server_timestamp", "machine_total", "machine_status_counts",
        "inspection_status_counts", "inspection_total", "first_pass",
        "areas", "machines_under_inspection", "recent_ng_checkpoints",
        "repeat_defect_machines", "expired_gauge_alerts",
        "pending_change_triggered_fpa", "quarantine_holds_count",
        "patrol_missed_count", "iqc_pending_count",
        "iqc_rejected_today"},
        "shop-floor")
    assert_iso(body["server_timestamp"], "shop-floor.server_timestamp")
    assert_int(body["machine_total"], "shop-floor.machine_total")
    assert_int(body["quarantine_holds_count"],
               "shop-floor.quarantine_holds_count")
    assert_int(body["patrol_missed_count"],
               "shop-floor.patrol_missed_count")
    assert body["machine_total"] >= 41
    assert sum(body["machine_status_counts"].values()) == body["machine_total"]
    assert all(isinstance(v, int) and not isinstance(v, bool)
               for v in body["machine_status_counts"].values())
    assert set(body["inspection_status_counts"]) == INSPECTION_STATUSES
    assert body["inspection_total"] == sum(
        body["inspection_status_counts"].values())
    assert {a["area_code"] for a in body["areas"]} == {
        "MOULDING", "ASSEMBLY_ONLINE", "FIREWALL"}
    assert sum(a["machine_total"] for a in body["areas"]) == body["machine_total"]
    for area in body["areas"]:
        assert_keys(area, {"area_code", "area_name", "machine_status_counts",
                           "machine_total", "first_pass", "machines"},
                    "shop-floor area")
        assert_int(area["machine_total"], "area.machine_total")
        assert area["machine_total"] == len(area["machines"])
        assert sum(area["machine_status_counts"].values()) == area["machine_total"]
        for m in area["machines"]:
            assert isinstance(m["machine_code"], str) and m["machine_code"]
            assert isinstance(m["display_status"], str) and m["display_status"]
    for section in ("machines_under_inspection", "recent_ng_checkpoints",
                    "repeat_defect_machines"):
        assert isinstance(body[section], list), section
    for section in ("expired_gauge_alerts", "pending_change_triggered_fpa"):
        alerts = body[section]
        assert_keys(alerts, {"available", "count", "items", "source_tables"},
                    f"shop-floor.{section}")
        assert alerts["available"] is True
        assert_int(alerts["count"], f"{section}.count")
        assert isinstance(alerts["items"], list)
        assert alerts["count"] == len(alerts["items"])
    # TV feed carries no personal fields.
    assert "inspector_id" not in str(body)
    assert "password" not in str(body)


@contract_case("GET", "/api/v1/dashboard/shop-floor/public")
def test_shop_floor_tv_public_shape_no_login(client):
    """Factory TV bina login: unauthenticated 200, same board shape,
    but no inspection numbers / personal fields anywhere."""
    resp = client.get("/api/v1/dashboard/shop-floor/public")
    body = assert_ok(resp).json()
    assert "public" in resp.headers.get("cache-control", "")
    assert_keys(body, {
        "server_timestamp", "machine_total", "machine_status_counts",
        "inspection_status_counts", "inspection_total", "first_pass",
        "areas", "machines_under_inspection", "recent_ng_checkpoints",
        "repeat_defect_machines", "expired_gauge_alerts",
        "pending_change_triggered_fpa", "quarantine_holds_count",
        "patrol_missed_count", "iqc_pending_count",
        "iqc_rejected_today"},
        "shop-floor public")
    assert_iso(body["server_timestamp"], "public.server_timestamp")
    assert sum(body["machine_status_counts"].values()) == \
        body["machine_total"]
    assert {a["area_code"] for a in body["areas"]} == {
        "MOULDING", "ASSEMBLY_ONLINE", "FIREWALL"}
    blob = str(body)
    for forbidden in ("inspection_number", "inspector_id", "username",
                      "password", "part_number", "gauge_name"):
        assert forbidden not in blob, forbidden
    for section in ("expired_gauge_alerts",
                    "pending_change_triggered_fpa"):
        assert body[section]["source_tables"] == []


# ============================================================ change-trigger FPA
@contract_case("GET", "/api/v1/change-trigger-config")
@contract_case("PUT", "/api/v1/change-trigger-config")
def test_change_trigger_config_shape(client, tokens):
    cfg = assert_ok(client.get("/api/v1/change-trigger-config",
                               headers=auth(tokens, "qe01"))).json()
    assert_keys(cfg, {"version", "is_demo", "rules", "exclusions",
                      "minimum_conditions", "note", "disclaimer"},
                "change-trigger config")
    assert_int(cfg["version"], "config.version")
    assert_bool(cfg["is_demo"], "config.is_demo")
    assert {"MOULD", "MATERIAL", "OPERATOR", "SHIFT"} <= set(cfg["rules"])
    for change_type, rule in cfg["rules"].items():
        assert isinstance(rule, dict), change_type
        assert_bool(rule["enabled"], f"rules.{change_type}.enabled")
    assert_keys(cfg["exclusions"], {"machine_ids", "part_ids", "area_ids"},
                "config.exclusions")
    assert isinstance(cfg["minimum_conditions"], dict)
    assert_str_or_none(cfg["note"], "config.note")
    assert isinstance(cfg["disclaimer"], str) and cfg["disclaimer"]

    # Round-trip the live config so trigger behaviour is unchanged.
    updated = assert_ok(client.put(
        "/api/v1/change-trigger-config", headers=auth(tokens, "qe01"),
        json={"rules": cfg["rules"], "exclusions": cfg["exclusions"],
              "minimum_conditions": cfg["minimum_conditions"],
              "note": cfg["note"]})).json()
    assert_keys(updated, set(cfg.keys()), "PUT change-trigger config")
    assert updated["rules"] == cfg["rules"]
    assert updated["exclusions"] == cfg["exclusions"]
    assert_int(updated["version"], "updated.version")
    assert updated["version"] >= cfg["version"]


def assert_production_change_out(ev, ctx="production change"):
    for key in ("id", "client_event_id", "machine_id", "machine_code",
                "area_id", "part_id", "change_types", "reason",
                "changed_by", "occurred_at", "fpa_required", "evaluation",
                "config_version", "requirement_id", "requirement_status",
                "created_at", "updated_at"):
        assert key in ev, f"{ctx} missing {key}"
    assert_uuid(ev["id"], ctx)
    assert_uuid(ev["machine_id"], ctx)
    assert isinstance(ev["change_types"], list) and ev["change_types"]
    assert_bool(ev["fpa_required"], ctx)
    assert isinstance(ev["evaluation"], dict)
    assert isinstance(ev["evaluation"]["outcome"], str)
    assert_int(ev["config_version"], ctx)
    assert_iso(ev["occurred_at"], f"{ctx}.occurred_at")
    assert_iso(ev["created_at"], f"{ctx}.created_at")


def assert_requirement_out(req, ctx="fpa requirement"):
    for key in ("id", "change_event_id", "machine_id", "machine_code",
                "area_id", "part_id", "status", "reasons", "change_types",
                "config_version", "linked_inspection_id",
                "linked_inspection_status", "review_action",
                "review_remarks", "version", "created_at", "updated_at"):
        assert key in req, f"{ctx} missing {key}"
    assert_uuid(req["id"], ctx)
    assert_uuid(req["change_event_id"], ctx)
    assert_uuid(req["machine_id"], ctx)
    assert req["status"] in {"PENDING", "CONFIRMED", "WAIVED", "FULFILLED"}, \
        req["status"]
    assert isinstance(req["reasons"], list) and req["reasons"]
    assert isinstance(req["change_types"], list) and req["change_types"]
    assert_int(req["version"], ctx)
    assert_iso(req["created_at"], f"{ctx}.created_at")


@contract_case("POST", "/api/v1/production-changes")
@contract_case("GET", "/api/v1/production-changes")
@contract_case("GET", "/api/v1/production-changes/{event_id}")
@contract_case("GET", "/api/v1/fpa-requirements")
@contract_case("GET", "/api/v1/fpa-requirements/{requirement_id}")
@contract_case("POST", "/api/v1/fpa-requirements/{requirement_id}/review")
@contract_case("POST",
               "/api/v1/fpa-requirements/{requirement_id}/link-inspection")
def test_production_change_requirement_flow_shape(client, tokens):
    machine, part = make_machine(client, tokens), make_part(client, tokens)
    # A real submitted inspection on the same machine/part to link later.
    draft = assert_ok(client.post(
        "/api/v1/inspections", headers=auth(tokens, "inspector01"), json={
            "machine_id": machine["id"],
            "part_revision_id": part["revisions"][0]["id"],
            "batch_lot": uniq("LOT")}), 201).json()
    version, _suffix = complete_draft(client, tokens, draft)
    submitted = assert_ok(client.post(
        f"/api/v1/inspections/{draft['id']}/submit",
        headers=auth(tokens, "inspector01"),
        json={"expected_version": version})).json()
    assert submitted["status"] in INSPECTION_STATUSES
    assert submitted["status"] != "DRAFT"

    event = assert_ok(client.post(
        "/api/v1/production-changes", headers=auth(tokens, "inspector01"),
        json={"client_event_id": f"evt-{uuid.uuid4().hex}",
              "machine_id": machine["id"], "part_id": part["id"],
              "change_types": ["MOULD"], "previous_mould": "MOULD-A",
              "new_mould": "MOULD-B", "reason": "planned mould change",
              "operator_name": "Contract Operator",
              "shift_name": "Shift A"}), 201).json()
    assert_production_change_out(event, "POST production change")
    assert event["machine_id"] == machine["id"]
    assert event["machine_code"] == machine["code"]
    assert event["part_id"] == part["id"]
    assert event["fpa_required"] is True
    assert event["duplicate"] is False
    assert event["evaluation"]["outcome"] == "REQUIREMENT_CREATED"
    requirement = event["requirement"]
    assert_requirement_out(requirement, "POST production change.requirement")
    assert requirement["status"] == "PENDING"
    assert requirement["change_event_id"] == event["id"]
    assert event["requirement_id"] == requirement["id"]
    assert event["requirement_status"] == "PENDING"

    listing = assert_ok(client.get("/api/v1/production-changes",
                                   headers=auth(tokens, "qe01"))).json()
    assert_keys(listing, {"data"}, "production changes list")
    assert isinstance(listing["data"], list) and listing["data"]
    row = next(e for e in listing["data"] if e["id"] == event["id"])
    assert_production_change_out(row, "production changes[]")

    fetched = assert_ok(client.get(
        f"/api/v1/production-changes/{event['id']}",
        headers=auth(tokens, "inspector01"))).json()
    assert_production_change_out(fetched, "GET production change")
    assert fetched["id"] == event["id"]
    assert fetched["requirement_id"] == requirement["id"]

    queue = assert_ok(client.get(
        "/api/v1/fpa-requirements", headers=auth(tokens, "inspector01"),
        params={"machine_id": machine["id"]})).json()
    assert_keys(queue, {"data"}, "fpa requirements list")
    assert [r["id"] for r in queue["data"]] == [requirement["id"]]
    assert_requirement_out(queue["data"][0], "fpa requirements[]")

    detail = assert_ok(client.get(
        f"/api/v1/fpa-requirements/{requirement['id']}",
        headers=auth(tokens, "inspector01"))).json()
    assert_requirement_out(detail, "GET fpa requirement")
    assert detail["id"] == requirement["id"]
    assert detail["status"] == "PENDING"
    assert detail["change_event"]["id"] == event["id"]

    reviewed = assert_ok(client.post(
        f"/api/v1/fpa-requirements/{requirement['id']}/review",
        headers=auth(tokens, "qe01"),
        json={"action": "CONFIRM", "remarks": "FPA stands"})).json()
    assert_requirement_out(reviewed, "POST requirement review")
    assert reviewed["status"] == "CONFIRMED"
    assert reviewed["review_action"] == "CONFIRM"
    assert reviewed["review_remarks"] == "FPA stands"
    assert reviewed["version"] > requirement["version"]

    linked = assert_ok(client.post(
        f"/api/v1/fpa-requirements/{requirement['id']}/link-inspection",
        headers=auth(tokens, "inspector01"),
        json={"inspection_id": submitted["id"]})).json()
    assert_requirement_out(linked, "POST link inspection")
    assert linked["status"] == "FULFILLED"
    assert linked["linked_inspection_id"] == submitted["id"]
    assert linked["linked_inspection_status"] == submitted["status"]
    # Linking never auto-approves the inspection.
    after = assert_ok(client.get(f"/api/v1/inspections/{submitted['id']}",
                                 headers=auth(tokens, "inspector01"))).json()
    assert after["status"] == submitted["status"]


# ============================================================ bulk import
IMPORT_JOB_KEYS = {
    "id", "job_id", "entity_type", "file_name", "file_sha256",
    "uploaded_by", "uploaded_by_username", "status", "mode", "counts",
    "errors", "created_at", "committed_at", "preview_token", "rows",
    "summary"}


def assert_import_job_out(job, ctx="import job"):
    assert_keys(job, IMPORT_JOB_KEYS, ctx)
    assert_uuid(job["id"], ctx)
    assert job["job_id"] == job["id"]
    assert job["entity_type"] == "machines"
    assert isinstance(job["file_name"], str) and job["file_name"]
    assert re.fullmatch(r"[0-9a-f]{64}", job["file_sha256"])
    assert job["status"] in {"PREVIEWED", "COMMITTED"}, job["status"]
    assert isinstance(job["counts"], dict)
    for key in ("total", "valid", "invalid", "duplicate", "existing",
                "will_create", "will_update", "will_skip"):
        assert_int(job["counts"][key], f"{ctx}.counts.{key}")
    assert isinstance(job["errors"], list)
    assert_iso(job["created_at"], f"{ctx}.created_at")


@contract_case("GET", "/api/v1/imports/templates/{entity}")
@contract_case("POST", "/api/v1/imports/{entity}/preview")
@contract_case("POST", "/api/v1/imports/{entity}/commit")
@contract_case("GET", "/api/v1/imports/history")
@contract_case("GET", "/api/v1/imports/{job_id}/errors.xlsx")
def test_bulk_import_shape(client, tokens):
    from openpyxl import Workbook
    template = assert_ok(client.get("/api/v1/imports/templates/machines",
                                    headers=auth(tokens, "admin")))
    assert "spreadsheetml" in template.headers["content-type"]
    assert template.content.startswith(b"PK\x03\x04")  # xlsx zip magic
    assert len(template.content) > 1000

    suffix = uuid.uuid4().hex[:6].upper()
    wb = Workbook()
    ws = wb.active
    ws.append(["machine_code", "machine_name", "production_area",
               "machine_type", "location", "description", "active_status"])
    # INACTIVE valid row: no active-machine count pollution for other suites.
    ws.append([f"BI-{suffix}-E1", "Contract Import Machine", "MOULDING",
               "", "", "", "INACTIVE"])
    ws.append([f"BI-{suffix}-E2", "Bad Area", "WRONG-AREA",
               "", "", "", "ACTIVE"])
    buf = io.BytesIO()
    wb.save(buf)

    job = assert_ok(client.post(
        "/api/v1/imports/machines/preview", headers=auth(tokens, "admin"),
        files={"file": ("import.xlsx", io.BytesIO(buf.getvalue()),
                        "application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet")},
        data={"mode": "create_only"})).json()
    assert_import_job_out(job, "POST import preview")
    assert job["status"] == "PREVIEWED"
    assert job["counts"]["total"] == 2
    assert job["counts"]["valid"] == 1
    assert job["counts"]["invalid"] == 1
    assert [row["status"] for row in job["rows"]] == ["valid", "invalid"]
    for row in job["rows"]:
        assert_keys(row, {"row_number", "key", "status", "data", "errors"},
                    "import preview row")
        assert_int(row["row_number"], "row.row_number")
        assert isinstance(row["errors"], list)

    committed = assert_ok(client.post(
        "/api/v1/imports/machines/commit", headers=auth(tokens, "admin"),
        json={"job_id": job["job_id"]})).json()
    assert_import_job_out(committed, "POST import commit")
    assert committed["status"] == "COMMITTED"
    assert committed["committed_at"]
    assert committed["summary"]["created"] == 1
    assert committed["summary"]["skipped"] == 1
    assert_int(committed["summary"]["total"], "summary.total")

    history = assert_ok(client.get(
        "/api/v1/imports/history", headers=auth(tokens, "admin"),
        params={"entity": "machines"})).json()
    assert_keys(history, {"data", "total"}, "import history")
    assert_int(history["total"], "import history.total")
    row = next(j for j in history["data"] if j["id"] == job["job_id"])
    assert_import_job_out(row, "import history[]")
    assert row["status"] == "COMMITTED"

    errors = assert_ok(client.get(f"/api/v1/imports/{job['job_id']}/errors.xlsx",
                                  headers=auth(tokens, "admin")))
    assert "spreadsheetml" in errors.headers["content-type"]
    assert errors.content.startswith(b"PK\x03\x04")
    assert len(errors.content) > 1000


# ============================================================ QR labels
@contract_case("GET", "/api/v1/qr-labels/machines")
@contract_case("POST", "/api/v1/qr-labels/pdf")
@contract_case("GET", "/api/v1/qr-labels/machines/{machine_id}/label.pdf")
@contract_case("GET", "/api/v1/qr-labels/history")
def test_qr_labels_shape(client, tokens):
    machine = make_machine(client, tokens)
    listing = assert_ok(client.get("/api/v1/qr-labels/machines",
                                   headers=auth(tokens, "admin"))).json()
    assert_keys(listing, {"data", "total"}, "qr machines list")
    assert_int(listing["total"], "qr machines.total")
    assert listing["total"] == len(listing["data"])
    assert listing["total"] >= 41
    for m in listing["data"]:
        assert_keys(m, {"id", "code", "name", "area", "area_name",
                        "is_active", "has_active_qr", "qr_status",
                        "qr_payload"}, "qr machine")
        assert_uuid(m["id"], "qr machine")
        assert_bool(m["is_active"], "qr machine.is_active")
        assert_bool(m["has_active_qr"], "qr machine.has_active_qr")
        assert m["qr_status"] in {"ACTIVE", "REVOKED", "REPLACED", "NONE"}
    row = next(m for m in listing["data"] if m["id"] == machine["id"])
    assert row["code"] == machine["code"]
    assert row["has_active_qr"] is True
    assert re.fullmatch(r"FPA1:[0-9a-f-]{36}:[0-9a-f]{4}", row["qr_payload"])

    pdf = assert_ok(client.post("/api/v1/qr-labels/pdf",
                                headers=auth(tokens, "admin"),
                                json={"machine_ids": [machine["id"]]}))
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF")
    assert len(pdf.content) > 1000
    assert pdf.headers.get("x-label-count") == "1"
    # PDF streams are compressed (load fix); extract text to verify
    # the machine code is rendered on the label.
    from pypdf import PdfReader
    _text = "\n".join((pg.extract_text() or "")
                        for pg in PdfReader(io.BytesIO(pdf.content)).pages)
    assert machine["code"] in _text

    label = assert_ok(client.get(
        f"/api/v1/qr-labels/machines/{machine['id']}/label.pdf",
        headers=auth(tokens, "admin")))
    assert label.headers["content-type"].startswith("application/pdf")
    assert label.content.startswith(b"%PDF")
    assert label.headers.get("x-label-count") == "1"
    _ltext = "\n".join((pg.extract_text() or "")
                         for pg in PdfReader(io.BytesIO(label.content)).pages)
    assert machine["code"] in _ltext

    history = assert_ok(client.get("/api/v1/qr-labels/history",
                                   headers=auth(tokens, "admin"))).json()
    assert_keys(history, {"data", "total"}, "qr history")
    assert_int(history["total"], "qr history.total")
    assert history["data"]
    for entry in history["data"]:
        assert_keys(entry, {"id", "count", "machine_ids", "regenerated",
                            "generated_by", "generated_by_username",
                            "created_at"}, "qr history entry")
        assert_uuid(entry["id"], "qr history entry")
        assert_int(entry["count"], "qr history.count")
        assert isinstance(entry["machine_ids"], list)
        assert_bool(entry["regenerated"], "qr history.regenerated")
        assert_iso(entry["created_at"], "qr history.created_at")
    mine = [e for e in history["data"] if machine["id"] in e["machine_ids"]]
    assert mine, "label generations for the contract machine not in history"
    assert mine[0]["generated_by_username"] == "admin"
    assert mine[0]["count"] == 1


# ============================================================ Phase 1 validity + release gate
@contract_case("GET", "/api/v1/fpa-triggers/validity-policy")
@contract_case("PUT", "/api/v1/fpa-triggers/validity-policy")
@contract_case("GET", "/api/v1/machines/{machine_id}/release-gate")
@contract_case("POST", "/api/v1/machines/{machine_id}/release-check")
@contract_case("GET", "/api/v1/fpa-triggers/release-status")
def test_validity_policy_and_release_gate_shape(client, tokens):
    policy = assert_ok(client.get("/api/v1/fpa-triggers/validity-policy",
                                  headers=auth(tokens, "qe01"))).json()
    assert_keys(policy, {"version", "is_demo", "validity_hours",
                         "expiring_soon_minutes", "expire_on_shift_change",
                         "block_on_expired", "block_on_missing_fpa",
                         "block_on_open_requirement", "block_on_quarantine",
                         "block_on_changeover", "note", "disclaimer"},
                "validity policy")
    assert_int(policy["validity_hours"], "policy.validity_hours")
    assert_bool(policy["is_demo"], "policy.is_demo")
    # Round-trip unchanged values so gate behaviour is unchanged.
    body = {k: policy[k] for k in (
        "validity_hours", "expiring_soon_minutes", "expire_on_shift_change",
        "block_on_expired", "block_on_missing_fpa",
        "block_on_open_requirement", "block_on_quarantine",
        "block_on_changeover", "note")}
    updated = assert_ok(client.put("/api/v1/fpa-triggers/validity-policy",
                                   headers=auth(tokens, "qe01"),
                                   json=body)).json()
    assert_keys(updated, set(policy.keys()), "PUT validity policy")

    machines = assert_ok(client.get(
        "/api/v1/machines?page_size=1&is_active=true",
        headers=auth(tokens, "qe01"))).json()["data"]
    machine_id = machines[0]["id"]
    gate_keys = {"machine_id", "machine_code", "machine_name", "part_id",
                 "part_number", "batch_lot", "material_batch_id",
                 "internal_lot_code", "material_iqc_status",
                 "part_revision_id",
                 "revision_code", "scope", "state", "can_release",
                 "blocking_reasons", "warnings", "approved_inspection_id",
                 "approved_inspection_number", "approved_at", "valid_until",
                 "valid_until_source", "minutes_remaining",
                 "open_requirement_id", "open_quarantine_count",
                 "active_changeover_id", "open_changeover_count",
                 "policy_version", "policy_is_demo",
                 "disclaimer", "evaluated_at"}
    gate = assert_ok(client.get(
        f"/api/v1/machines/{machine_id}/release-gate",
        headers=auth(tokens, "inspector01"))).json()
    assert_keys(gate, gate_keys, "release gate")
    assert gate["state"] in {"VALID", "EXPIRING_SOON", "EXPIRED",
                             "FPA_REQUIRED", "QUARANTINED",
                             "CHANGEOVER_OPEN", "BLOCKED"}
    assert_bool(gate["can_release"], "gate.can_release")
    assert isinstance(gate["blocking_reasons"], list)

    status = assert_ok(client.get("/api/v1/fpa-triggers/release-status",
                                  headers=auth(tokens, "admin"))).json()
    assert_keys(status, {"data", "policy"}, "release status")
    assert isinstance(status["data"], list) and status["data"]
    assert_keys(status["data"][0], gate_keys, "release status row")

    # Release-check success shape needs a releasable machine: seed an
    # approved FPA (synthetic, test DB) on a fresh machine/part.
    import uuid as _uuid
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from app import models as _models
    from app.database import SessionLocal as _Session
    db = _Session()
    try:
        area = db.query(_models.ProductionArea).first()
        machine = _models.Machine(
            area_id=area.id, code=f"RG-{_uuid.uuid4().hex[:8]}",
            name="Release gate contract machine")
        part = _models.Part(part_number=f"RG-P-{_uuid.uuid4().hex[:8]}",
                            name="Release gate contract part")
        db.add_all([machine, part])
        db.flush()
        revision = _models.PartRevision(part_id=part.id, revision_code="A",
                                        is_current=True)
        template = (db.query(_models.InspectionTemplateVersion)
                    .filter_by(status="PUBLISHED").first())
        inspector = db.query(_models.User).filter_by(
            username="inspector01").first()
        db.add(revision)
        db.flush()
        now = _dt.now(_tz.utc)
        db.add(_models.Inspection(
            machine_id=machine.id, area_id=area.id,
            part_revision_id=revision.id, template_version_id=template.id,
            inspector_id=inspector.id, status="APPROVED",
            submitted_at=now - _td(hours=1),
            valid_until=now + _td(hours=10), batch_lot="LOT-CONTRACT",
            inspection_number=f"RG-{_uuid.uuid4().hex[:10]}"))
        db.commit()
        fresh_machine_id, fresh_part_id, fresh_revision_id = (
            str(machine.id), str(part.id), str(revision.id))
    finally:
        db.close()
    checked = assert_ok(client.post(
        f"/api/v1/machines/{fresh_machine_id}/release-check",
        headers=auth(tokens, "qe01"),
        json={"part_id": fresh_part_id,
              "part_revision_id": fresh_revision_id,
              "batch_lot": "LOT-CONTRACT"})).json()
    assert_keys(checked, gate_keys, "release check")
    assert checked["state"] == "VALID" and checked["can_release"] is True


# ============================================================ Phase 2 containment
@contract_case("POST", "/api/v1/containment")
@contract_case("GET", "/api/v1/containment")
@contract_case("GET", "/api/v1/containment/{record_id}")
@contract_case("POST", "/api/v1/containment/{record_id}/move")
@contract_case("POST", "/api/v1/containment/{record_id}/dispose")
@contract_case("GET", "/api/v1/containment/{record_id}/tag-pdf")
def test_containment_shape(client, tokens):
    machines = assert_ok(client.get(
        "/api/v1/machines?page_size=1&is_active=true",
        headers=auth(tokens, "inspector01"))).json()["data"]
    parts = assert_ok(client.get(
        "/api/v1/parts?page_size=1",
        headers=auth(tokens, "inspector01"))).json()["data"]
    assert machines and parts
    revision_id = (parts[0].get("revisions") or [{}])[0].get("id")
    created = client.post("/api/v1/containment",
                          headers=auth(tokens, "inspector01"), json={
                              "client_event_id": f"ct-{uuid.uuid4().hex}",
                              "machine_id": machines[0]["id"],
                              "part_id": parts[0]["id"],
                              "part_revision_id": revision_id,
                              "batch_lot": "LOT-CONTRACT-P2",
                              "qty_initial": 10, "qty_unit": "PCS",
                              "current_location": "Red Cage CT",
                              "reason": "contract NG lot"})
    assert created.status_code == 201, created.text
    hold = created.json()
    hold_keys = {"id", "hold_tag_no", "client_event_id", "inspection_id",
                 "inspection_number", "ncr_id", "machine_id",
                 "material_batch_id", "source_type",
                 "machine_code", "machine_name", "area_id", "area_code",
                 "part_id", "part_number", "part_revision_id",
                 "revision_code", "batch_lot", "material_lot",
                 "supplier_lot", "internal_barcode", "external_barcode",
                 "bin_card_barcode", "qty_initial", "qty_remaining",
                 "qty_unit", "status", "is_open", "current_location",
                 "reason", "held_by", "held_by_name", "released_by",
                 "released_by_name", "released_at", "release_remarks",
                 "disposition", "age_hours", "aging_over_24h", "version",
                 "created_at", "updated_at", "duplicate"}
    assert_keys(hold, hold_keys, "containment create")
    assert_uuid(hold["id"], "containment.id")
    assert hold["hold_tag_no"].startswith("HLD-")
    assert_number(hold["qty_remaining"], "containment.qty_remaining")

    listing = assert_ok(client.get(
        f"/api/v1/containment?machine_id={machines[0]['id']}",
        headers=auth(tokens, "admin"))).json()
    assert_keys(listing, {"data", "total", "page", "page_size", "summary"},
                "containment list")
    assert_keys(listing["summary"],
                {"open_holds", "qty_held", "aging_over_24h",
                 "released_7d"}, "containment summary")

    detail = assert_ok(client.get(f"/api/v1/containment/{hold['id']}",
                                  headers=auth(tokens, "qe01"))).json()
    assert_keys(detail, (hold_keys - {"duplicate"}) | {"movements"},
                "containment detail")
    assert detail["movements"][0]["movement_type"] == "HOLD_IN"

    moved = assert_ok(client.post(
        f"/api/v1/containment/{hold['id']}/move",
        headers=auth(tokens, "inspector01"),
        json={"to_location": "Red Cage CT2", "client_event_id": f"evt-{uuid.uuid4().hex}", 
               "expected_version": hold["version"]})).json()
    assert_keys(moved, hold_keys, "containment move")
    assert moved["current_location"] == "Red Cage CT2"

    disposed = assert_ok(client.post(
        f"/api/v1/containment/{hold['id']}/dispose",
        headers=auth(tokens, "qe01"),
        json={"disposition": "SCRAP", "remarks": "contract scrap",
               "client_event_id": f"evt-{uuid.uuid4().hex}", "expected_version": moved["version"]})).json()
    assert_keys(disposed, hold_keys, "containment dispose")
    assert disposed["status"] == "SCRAPPED"

    tag = assert_ok(client.get(f"/api/v1/containment/{hold['id']}/tag-pdf",
                               headers=auth(tokens, "admin")))
    assert tag.headers["content-type"].startswith("application/pdf")
    assert tag.content.startswith(b"%PDF")


# ============================================================ Phase 3 NCR/8D/CAPA
@contract_case("POST", "/api/v1/ncr")
@contract_case("GET", "/api/v1/ncr")
@contract_case("GET", "/api/v1/ncr/my-actions")
@contract_case("GET", "/api/v1/ncr/assignees")
@contract_case("GET", "/api/v1/ncr/{record_id}")
@contract_case("PATCH", "/api/v1/ncr/{record_id}/stage")
@contract_case("PATCH", "/api/v1/ncr/{record_id}/severity")
@contract_case("PUT", "/api/v1/ncr/{record_id}/five-whys")
@contract_case("POST", "/api/v1/ncr/{record_id}/actions")
@contract_case("POST", "/api/v1/ncr/actions/{action_id}/complete")
@contract_case("POST", "/api/v1/ncr/actions/{action_id}/verify")
@contract_case("GET", "/api/v1/ncr/actions/{action_id}/evidence")
@contract_case("POST", "/api/v1/ncr/{record_id}/effectiveness")
@contract_case("POST", "/api/v1/ncr/{record_id}/close")
def test_ncr_shape(client, tokens):
    machines = assert_ok(client.get(
        "/api/v1/machines?page_size=1&is_active=true",
        headers=auth(tokens, "qe01"))).json()["data"]
    parts = assert_ok(client.get(
        "/api/v1/parts?page_size=1",
        headers=auth(tokens, "qe01"))).json()["data"]
    assert machines and parts
    revision_id = (parts[0].get("revisions") or [{}])[0].get("id")
    created = client.post("/api/v1/ncr", headers=auth(tokens, "qe01"),
                          json={
                              "client_event_id": f"ct-{uuid.uuid4().hex}",
                              "machine_id": machines[0]["id"],
                              "part_id": parts[0]["id"],
                              "part_revision_id": revision_id,
                              "severity": "MINOR",
                              "problem_statement": "contract minor NG"})
    assert created.status_code == 201, created.text
    ncr = created.json()
    ncr_keys = {"id", "ncr_number", "client_event_id", "source_type",
                "inspection_id", "inspection_number", "quarantine_id",
                "hold_tag_no", "alert_id", "machine_id", "machine_code",
                "machine_name", "area_id", "area_code", "part_id",
                "part_number", "part_revision_id", "revision_code",
                "severity", "requires_full_8d", "status", "is_open",
                "current_stage", "stage_label", "problem_statement",
                "containment_summary", "preventive_summary",
                "team_user_ids", "owner_id", "owner_name", "created_by",
                "creator_name", "due_date", "is_overdue",
                "effectiveness_status", "effectiveness_note",
                "effectiveness_checked_by",
                "effectiveness_checked_by_name",
                "effectiveness_checked_at", "effectiveness_due_date",
                "closed_by", "closed_by_name", "closed_at",
                "closure_note", "version", "created_at", "updated_at",
                "ncr_kind", "is_scar", "scar_discipline", "supplier_id",
                "supplier_code", "supplier_name", "material_batch_id",
                "internal_lot_code", "supplier_batch_no",
                "iqc_inspection_id", "defect_category",
                "supplier_response_due_at", "supplier_response_summary",
                "supplier_response_received_at",
                "supplier_response_logged_by",
                "supplier_response_overdue",
                "effectiveness_clean_lots_required",
                "effectiveness_clean_lots_count",
                "effectiveness_started_at", "reopened_count"}
    detail_keys = ncr_keys | {"five_whys", "actions", "close_blockers",
                              "can_close"}
    assert_keys(ncr, detail_keys | {"duplicate"}, "ncr create")
    assert_uuid(ncr["id"], "ncr.id")
    assert ncr["ncr_number"].startswith("NCR-")
    assert ncr["requires_full_8d"] is False

    listing = assert_ok(client.get(
        f"/api/v1/ncr?machine_id={machines[0]['id']}",
        headers=auth(tokens, "admin"))).json()
    assert_keys(listing, {"data", "total", "page", "page_size",
                          "summary"}, "ncr list")
    assert_keys(listing["summary"],
                {"open_ncrs", "open_major_critical", "open_minor",
                 "overdue_capas", "avg_closure_days",
                 "repeat_root_causes"}, "ncr summary")

    detail = assert_ok(client.get(f"/api/v1/ncr/{ncr['id']}",
                                  headers=auth(tokens, "qe01"))).json()
    assert_keys(detail, detail_keys, "ncr detail")

    staged = assert_ok(client.patch(
        f"/api/v1/ncr/{ncr['id']}/stage", headers=auth(tokens, "qe01"),
        json={"stage": "D2"})).json()
    assert_keys(staged, detail_keys, "ncr stage")

    escalated = assert_ok(client.patch(
        f"/api/v1/ncr/{ncr['id']}/severity",
        headers=auth(tokens, "qe01"),
        json={"severity": "MAJOR", "reason": "contract"})).json()
    assert_keys(escalated, detail_keys, "ncr severity")
    assert escalated["requires_full_8d"] is True
    assert escalated["current_stage"] == "D1"  # escalation resets

    whys = assert_ok(client.put(
        f"/api/v1/ncr/{ncr['id']}/five-whys",
        headers=auth(tokens, "qe01"), json={"five_whys": [
            {"level": i, "answer": f"cause {i}",
             "is_root_cause": i == 3}
            for i in (1, 2, 3)]})).json()
    assert_keys(whys, detail_keys, "ncr five-whys")
    assert len(whys["five_whys"]) == 3

    inspector_id = tokens["inspector01"]["user"]["id"]
    action = client.post(f"/api/v1/ncr/{ncr['id']}/actions",
                         headers=auth(tokens, "qe01"), json={
                             "action_type": "CORRECTIVE",
                             "description": "contract corrective",
                             "owner_id": inspector_id})
    assert action.status_code == 201, action.text
    action = action.json()
    action_keys = {"id", "ncr_id", "ncr_number", "action_type",
                   "description", "owner_id", "owner_name", "due_date",
                   "status", "is_overdue", "completion_note",
                   "evidence_photo_key", "evidence_content_type",
                   "evidence_sha256", "evidence_size_bytes",
                   "completed_by", "completed_at", "verified_by",
                   "verified_by_name", "verified_at",
                   "verification_note", "version", "created_at",
                   "updated_at"}
    assert_keys(action, action_keys, "capa action create")

    assignees = assert_ok(client.get(
        "/api/v1/ncr/assignees", headers=auth(tokens, "qe01"))).json()
    assert_keys(assignees, {"data", "total"}, "ncr assignees")
    # Only ncr:update_own holders are assignable (no Admin/Store).
    assert assignees["total"] >= 3
    assert all("ADMINISTRATOR" not in a["roles"]
               and "STORE_RECEIVER" not in a["roles"]
               for a in assignees["data"])
    assert_keys(assignees["data"][0],
                {"id", "full_name", "username", "roles"},
                "ncr assignee")

    mine = assert_ok(client.get(
        "/api/v1/ncr/my-actions",
        headers=auth(tokens, "inspector01"))).json()
    assert_keys(mine, {"data", "total"}, "ncr my-actions")
    assert any(a["id"] == action["id"] for a in mine["data"])

    # CORRECTIVE proof requires note + photo.
    done = assert_ok(client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "inspector01"),
        files={"file": ("proof.png", io.BytesIO(PNG_1PX),
                        "image/png")},
        data={"completion_note": "done"})).json()
    assert_keys(done, action_keys | {"duplicate"}, "capa complete")

    verified = assert_ok(client.post(
        f"/api/v1/ncr/actions/{action['id']}/verify",
        headers=auth(tokens, "qm01"),
        json={"outcome": "VERIFIED"})).json()
    assert_keys(verified, action_keys, "capa verify")

    evidence = assert_ok(client.get(
        f"/api/v1/ncr/actions/{action['id']}/evidence",
        headers=auth(tokens, "admin")))
    assert evidence.headers["content-type"].startswith("image/png")
    assert client.get(
        f"/api/v1/ncr/actions/{action['id']}/evidence"
    ).status_code == 401

    # Walk D2 -> D7 (escalation reset to D1); effectiveness PASS
    # is only allowed at/after D6 with verified corrective.
    for target, extra in (("D2", {}), ("D3", {}),
                          ("D4", {"containment_summary": "held"}),
                          ("D5", {}), ("D6", {}), ("D7", {})):
        staged = assert_ok(client.patch(
            f"/api/v1/ncr/{ncr['id']}/stage",
            headers=auth(tokens, "qe01"),
            json={"stage": target, **extra})).json()
    eff = assert_ok(client.post(
        f"/api/v1/ncr/{ncr['id']}/effectiveness",
        headers=auth(tokens, "qm01"),
        json={"result": "PASS", "note": "contract pass"})).json()
    assert_keys(eff, detail_keys, "ncr effectiveness")

    for target, extra in (
            ("D8", {"preventive_summary": "CP updated"}),):
        staged = assert_ok(client.patch(
            f"/api/v1/ncr/{ncr['id']}/stage",
            headers=auth(tokens, "qe01"),
            json={"stage": target, **extra})).json()
    assert staged["current_stage"] == "D8"
    assert staged["can_close"] is True

    closed = assert_ok(client.post(
        f"/api/v1/ncr/{ncr['id']}/close", headers=auth(tokens, "qm01"),
        json={"closure_note": "contract closed"})).json()
    assert_keys(closed, detail_keys, "ncr close")
    assert closed["status"] == "CLOSED"


# ============================================================ Phase 4 patrol + changeover
@contract_case("GET", "/api/v1/patrol/board")
@contract_case("GET", "/api/v1/patrol/my-due")
@contract_case("GET", "/api/v1/patrol/config")
@contract_case("PUT", "/api/v1/patrol/config")
@contract_case("PUT", "/api/v1/patrol/machines/{machine_id}/running-status")
@contract_case("POST", "/api/v1/patrol/{slot_id}/start")
@contract_case("POST", "/api/v1/patrol/{slot_id}/skip")
def test_patrol_shape(client, tokens):
    from tests.conftest import PNG_1PX  # noqa: F401  (parity import)
    machines = assert_ok(client.get(
        "/api/v1/machines?page_size=1&is_active=true",
        headers=auth(tokens, "qe01"))).json()["data"]
    parts = assert_ok(client.get(
        "/api/v1/parts?page_size=1",
        headers=auth(tokens, "qe01"))).json()["data"]
    assert machines and parts
    revision_id = (parts[0].get("revisions") or [{}])[0].get("id")

    config = assert_ok(client.get(
        "/api/v1/patrol/config",
        headers=auth(tokens, "inspector01"))).json()
    assert_keys(config, {"version", "is_demo", "interval_minutes",
                         "grace_minutes", "reminder_before_minutes",
                         "shifts", "enabled_area_ids",
                         "excluded_machine_ids", "note", "disclaimer"},
                "patrol config")
    updated = assert_ok(client.put(
        "/api/v1/patrol/config", headers=auth(tokens, "qm01"),
        json={"interval_minutes": config["interval_minutes"],
              "grace_minutes": config["grace_minutes"],
              "reminder_before_minutes":
                  config["reminder_before_minutes"]})).json()
    assert_keys(updated, set(config.keys()), "PUT patrol config")

    running = assert_ok(client.put(
        f"/api/v1/patrol/machines/{machines[0]['id']}/running-status",
        headers=auth(tokens, "inspector01"),
        json={"status": "RUNNING"})).json()
    assert_keys(running, {"machine_id", "machine_code", "status",
                          "running_since", "cancelled_slots",
                          "version"},
                "running status")
    assert running["status"] == "RUNNING"
    assert isinstance(running["cancelled_slots"], int)
    assert running["cancelled_slots"] >= 0

    board = assert_ok(client.get(
        "/api/v1/patrol/board",
        headers=auth(tokens, "admin"))).json()
    assert_keys(board, {"config", "active_shift", "columns",
                        "machines", "summary", "due_count",
                        "missed_count", "compliance_rate",
                        "scope_start", "scope_end",
                        "disclaimer", "generated_at", "truncated",
                        "slots_total", "slots_returned"}, "patrol board")
    assert board["scope_start"] < board["scope_end"]
    row = next(m for m in board["machines"]
               if m["machine_id"] == machines[0]["id"])
    assert row["running_status"] == "RUNNING"
    slot_keys = {"id", "machine_id", "machine_code", "machine_name",
                 "area_id", "area_code", "shift_name", "window_start",
                 "window_end", "grace_end", "window_label_ist",
                 "status", "inspection_id", "started_by", "started_at",
                 "completed_at", "skip_reason", "skipped_by",
                 "running_status", "config_version", "version",
                 "created_at", "updated_at"}
    due = [s for s in row["slots"] if s["status"] == "DUE"]
    assert due, row
    assert_keys(due[0], slot_keys, "patrol slot")

    mine = assert_ok(client.get(
        "/api/v1/patrol/my-due",
        headers=auth(tokens, "inspector01"))).json()
    assert_keys(mine, {"items", "due_count", "missed_count",
                       "upcoming_count", "total_count", "limit",
                       "truncated", "scope_start", "scope_end",
                       "active_shift", "config",
                       "disclaimer"}, "patrol my-due")
    assert mine["due_count"] >= 1
    assert mine["total_count"] >= len(mine["items"])
    assert mine["scope_start"] == board["scope_start"]
    assert mine["scope_end"] == board["scope_end"]

    started = client.post(
        f"/api/v1/patrol/{due[0]['id']}/start",
        headers=auth(tokens, "inspector01"),
        json={"part_revision_id": revision_id})
    assert started.status_code in (200, 201), started.text
    started = started.json()
    assert_keys(started, slot_keys | {"duplicate"}, "patrol start")
    assert started["status"] == "IN_PROGRESS"
    assert_uuid(started["inspection_id"], "patrol.inspection_id")

    upcoming = [s for s in row["slots"] if s["status"] == "UPCOMING"]
    if upcoming:
        skipped = assert_ok(client.post(
            f"/api/v1/patrol/{upcoming[0]['id']}/skip",
            headers=auth(tokens, "qe01"),
            json={"reason": "contract skip"})).json()
        assert_keys(skipped, slot_keys, "patrol skip")
        assert skipped["status"] == "SKIPPED"
    else:
        # No upcoming window left in this shift: skipping the
        # in-progress slot is a contract-shaped 409.
        denied = client.post(
            f"/api/v1/patrol/{due[0]['id']}/skip",
            headers=auth(tokens, "qe01"),
            json={"reason": "contract skip"})
        assert denied.status_code == 409, denied.text


@contract_case("POST", "/api/v1/changeovers")
@contract_case("GET", "/api/v1/changeovers")
@contract_case("GET", "/api/v1/changeovers/{record_id}")
@contract_case("POST", "/api/v1/changeovers/{record_id}/verify-barcode")
@contract_case("PATCH", "/api/v1/changeovers/{record_id}/checks")
@contract_case("POST", "/api/v1/changeovers/{record_id}/photos")
@contract_case("POST", "/api/v1/changeovers/{record_id}/clear")
@contract_case("POST", "/api/v1/changeovers/{record_id}/block")
@contract_case("POST", "/api/v1/changeovers/{record_id}/unblock")
@contract_case("POST", "/api/v1/changeovers/{record_id}/cancel")
def test_changeover_shape(client, tokens):
    from tests.conftest import PNG_1PX
    machines = assert_ok(client.get(
        "/api/v1/machines?page_size=2&is_active=true",
        headers=auth(tokens, "qe01"))).json()["data"]
    parts = assert_ok(client.get(
        "/api/v1/parts?page_size=5",
        headers=auth(tokens, "qe01"))).json()["data"]
    usable = [p for p in parts if p.get("revisions")]
    assert machines and len(usable) >= 2
    from_part, to_part = usable[0], usable[1]
    created = client.post("/api/v1/changeovers",
                          headers=auth(tokens, "inspector01"), json={
                              "client_event_id":
                                  f"ct-{uuid.uuid4().hex}",
                              "machine_id": machines[0]["id"],
                              "from_part_id": from_part["id"],
                              "from_part_rev_id":
                                  from_part["revisions"][0]["id"],
                              "to_part_id": to_part["id"],
                              "to_part_rev_id":
                                  to_part["revisions"][0]["id"]})
    assert created.status_code == 201, created.text
    record = created.json()
    record_keys = {"id", "clearance_number", "machine_id",
                   "machine_code", "machine_name", "area_id",
                   "area_code", "from_part_id", "from_part_number",
                   "from_revision_code", "to_part_id",
                   "to_part_number", "to_part_rev_id",
                   "to_revision_code", "change_event_id",
                   "fpa_requirement_id", "linked_fpa_id", "status",
                   "is_open", "checks", "check_labels",
                   "missing_checks", "checks_remarks",
                   "scanned_new_barcode", "barcode_match_ok",
                   "requested_by", "verified_by", "verified_at",
                   "block_reason", "clear_blockers", "can_clear",
                   "photos", "version", "created_at", "updated_at"}
    assert_keys(record, record_keys | {"duplicate"},
                "changeover create")
    assert record["clearance_number"].startswith("CO-")

    listing = assert_ok(client.get(
        "/api/v1/changeovers", headers=auth(tokens, "admin"))).json()
    assert_keys(listing, {"data", "total", "page", "page_size",
                          "summary"}, "changeover list")
    assert_keys(listing["summary"], {"open", "blocked"},
                "changeover summary")

    detail = assert_ok(client.get(
        f"/api/v1/changeovers/{record['id']}",
        headers=auth(tokens, "qe01"))).json()
    assert_keys(detail, record_keys, "changeover detail")

    barcode = (f"{to_part['part_number']}|"
               f"{to_part['revisions'][0]['revision_code']}")
    verified = assert_ok(client.post(
        f"/api/v1/changeovers/{record['id']}/verify-barcode",
        headers=auth(tokens, "inspector01"),
        json={"barcode": barcode})).json()
    assert_keys(verified, record_keys, "changeover verify-barcode")
    assert verified["barcode_match_ok"] is True

    checked = assert_ok(client.patch(
        f"/api/v1/changeovers/{record['id']}/checks",
        headers=auth(tokens, "inspector01"), json={
            "old_stock_removed": True, "bins_labels_purged": True,
            "mould_tool_verified": True, "material_verified": True,
            "poka_yoke_checked": True})).json()
    assert_keys(checked, record_keys, "changeover checks")
    assert checked["status"] == "SETUP_VERIFIED"

    for kind, colour in (("EMPTY_LINE", (201, 17, 99)),
                         ("NEW_LABEL", (17, 201, 99))):
        # Distinct bytes per kind: identical proof photos are
        # sha-deduped and cannot prove both checks.
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (2, 2), colour).save(buf, format="PNG")
        photo = client.post(
            f"/api/v1/changeovers/{record['id']}/photos",
            headers=auth(tokens, "inspector01"),
            data={"photo_kind": kind},
            files={"file": (f"{kind.lower()}.png",
                            io.BytesIO(buf.getvalue()), "image/png")})
        assert photo.status_code == 201, photo.text
        assert_keys(photo.json(), record_keys, "changeover photo")

    cleared = assert_ok(client.post(
        f"/api/v1/changeovers/{record['id']}/clear",
        headers=auth(tokens, "qe01"), json={})).json()
    assert_keys(cleared, record_keys, "changeover clear")
    assert cleared["status"] == "CLEARED"
    assert cleared["fpa_requirement_id"]

    # Block / unblock / cancel shapes on a second clearance.
    second = client.post("/api/v1/changeovers",
                         headers=auth(tokens, "inspector01"), json={
                             "client_event_id":
                                 f"ct-{uuid.uuid4().hex}",
                             "machine_id": machines[-1]["id"],
                             "from_part_id": from_part["id"],
                             "from_part_rev_id":
                                 from_part["revisions"][0]["id"],
                             "to_part_id": to_part["id"],
                             "to_part_rev_id":
                                 to_part["revisions"][0]["id"]})
    assert second.status_code == 201, second.text
    second = second.json()
    blocked = assert_ok(client.post(
        f"/api/v1/changeovers/{second['id']}/block",
        headers=auth(tokens, "qe01"),
        json={"reason": "contract block"})).json()
    assert_keys(blocked, record_keys, "changeover block")
    assert blocked["status"] == "BLOCKED"
    unblocked = assert_ok(client.post(
        f"/api/v1/changeovers/{second['id']}/unblock",
        headers=auth(tokens, "qm01"), json={})).json()
    assert_keys(unblocked, record_keys, "changeover unblock")
    cancelled = assert_ok(client.post(
        f"/api/v1/changeovers/{second['id']}/cancel",
        headers=auth(tokens, "inspector01"),
        json={"reason": "contract cancel"})).json()
    assert_keys(cancelled, record_keys, "changeover cancel")
    assert cancelled["status"] == "CANCELLED"


# ============================================================ SQM Phase 1
@contract_case("GET", "/api/v1/sqm/suppliers")
@contract_case("POST", "/api/v1/sqm/suppliers")
@contract_case("GET", "/api/v1/sqm/suppliers/{supplier_id}")
@contract_case("PATCH", "/api/v1/sqm/suppliers/{supplier_id}")
@contract_case("DELETE", "/api/v1/sqm/suppliers/{supplier_id}")
@contract_case("POST", "/api/v1/sqm/suppliers/{supplier_id}/status")
@contract_case("GET", "/api/v1/sqm/suppliers/{supplier_id}/materials")
@contract_case("POST", "/api/v1/sqm/suppliers/{supplier_id}/materials")
@contract_case("DELETE",
               "/api/v1/sqm/suppliers/{supplier_id}/materials/{material_id}")
@contract_case("POST", "/api/v1/sqm/suppliers/{supplier_id}/restore")
@contract_case(
    "POST",
    "/api/v1/sqm/suppliers/{supplier_id}/materials/{material_id}/restore")
@contract_case("GET", "/api/v1/sqm/materials/{part_id}/suppliers")
@contract_case("POST", "/api/v1/sqm/grn")
@contract_case("GET", "/api/v1/sqm/grn")
@contract_case("GET", "/api/v1/sqm/grn/{grn_id}")
@contract_case("POST", "/api/v1/sqm/grn/{grn_id}/coa")
@contract_case("GET", "/api/v1/sqm/grn/{grn_id}/coa")
@contract_case("GET", "/api/v1/sqm/batches")
@contract_case("GET", "/api/v1/sqm/batches/{batch_id}")
@contract_case("GET", "/api/v1/sqm/batches/{batch_id}/label-pdf")
def test_sqm_shape(client, tokens):
    from tests.conftest import PNG_1PX, login
    store = login(client, "store01")
    store_h = {"Authorization": f"Bearer {store['access_token']}"}
    supplier_keys = {
        "id", "supplier_code", "legal_name", "contact_person", "email",
        "phone", "address", "gst_or_tax_id", "approval_status",
        "quality_tier", "cached_score", "score_label",
        "external_portal_enabled", "approved_by", "approved_at",
        "status_remarks", "materials_count", "open_lots", "last_grn_at",
        "version", "deleted_at", "created_at", "updated_at"}
    supplier = assert_ok(client.post(
        "/api/v1/sqm/suppliers", headers=auth(tokens, "qe01"),
        json={"legal_name": "Contract Vendor"}), 201).json()
    assert_keys(supplier, supplier_keys, "supplier create")
    assert supplier["approval_status"] == "PROBATION"
    assert supplier["cached_score"] is None

    listed = assert_ok(client.get(
        "/api/v1/sqm/suppliers", headers=auth(tokens, "admin"))).json()
    assert_keys(listed, {"data", "total", "page", "page_size"},
                "supplier list")
    assert any(s["id"] == supplier["id"] for s in listed["data"])

    patched = assert_ok(client.patch(
        f"/api/v1/sqm/suppliers/{supplier['id']}",
        headers=auth(tokens, "qe01"),
        json={"version": supplier["version"],
              "phone": "+91-9000000001"})).json()
    assert_keys(patched, supplier_keys, "supplier patch")

    approved = assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/status",
        headers=auth(tokens, "qm01"),
        json={"approval_status": "APPROVED",
              "remarks": "contract approval",
              "version": patched["version"]})).json()
    assert_keys(approved, supplier_keys, "supplier status")
    assert approved["approval_status"] == "APPROVED"

    parts = assert_ok(client.get(
        "/api/v1/parts?page_size=1",
        headers=auth(tokens, "qe01"))).json()["data"]
    assert parts
    material_keys = {
        "id", "supplier_id", "supplier_code", "supplier_name",
        "supplier_status", "part_id", "part_number", "part_name",
        "part_revision_id", "revision_code", "material_category",
        "supplier_part_code", "inspection_mode", "iqc_template_id",
        "is_primary", "approval_status", "valid_until", "expired",
        "version", "created_at", "updated_at"}
    material = assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qm01"),
        json={"part_id": parts[0]["id"],
              "material_category": "RAW_MATERIAL",
              "approval_status": "APPROVED"}), 201).json()
    assert_keys(material, material_keys, "ASL create")

    materials = assert_ok(client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "inspector01"))).json()
    assert_keys(materials, {"data", "total"}, "ASL list")
    assert materials["total"] == 1

    lookup = assert_ok(client.get(
        f"/api/v1/sqm/materials/{parts[0]['id']}/suppliers",
        headers=store_h)).json()
    assert_keys(lookup, {"data", "total"}, "part suppliers lookup")
    assert lookup["data"][0]["supplier_id"] == supplier["id"]

    detail = assert_ok(client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}",
        headers=auth(tokens, "qe01"))).json()
    assert_keys(detail, supplier_keys | {
        "materials", "recent_lots", "scorecard", "scorecard_label",
        "open_scars"}, "supplier detail")
    # SQM-3: QE holds sqm:reports, so detail carries the real scorecard.
    # This supplier has zero decided lots yet — honest No Data, never fake.
    assert detail["scorecard"]["supplier_id"] == supplier["id"]
    assert detail["scorecard"]["decided_lots"] == 0
    assert detail["scorecard"]["composite_score"] is None
    assert detail["scorecard"]["score_label"] == "No Data"
    assert detail["scorecard"]["tier"] == "UNRATED"
    assert detail["scorecard_label"] == "No Data"
    assert detail["open_scars"] == 0

    grn = assert_ok(client.post(
        "/api/v1/sqm/grn", headers=store_h, json={
            "client_event_id": f"ct-{uuid.uuid4().hex}",
            "supplier_id": supplier["id"],
            "lines": [{"part_id": parts[0]["id"],
                       "material_category": "RAW_MATERIAL",
                       "supplier_batch_no": "CT-BATCH-1",
                       "qty_received": 10, "unit": "KG"}]}), 201).json()
    grn_keys = {
        "id", "grn_number", "client_event_id", "supplier_id",
        "supplier_code", "supplier_name", "received_by", "received_at",
        "invoice_no", "po_no", "status", "remarks", "waiver_reason",
        "waiver_by", "waiver_at", "coa", "version", "created_at",
        "updated_at", "batches", "duplicate"}
    assert_keys(grn, grn_keys, "GRN create")
    batch = grn["batches"][0]
    batch_keys = {
        "id", "internal_lot_code", "grn_id", "grn_number",
        "supplier_id", "supplier_code", "supplier_name", "supplier_status",
        "supplier_material_id", "part_id", "part_number", "part_name",
        "part_revision_id", "revision_code", "material_category",
        "supplier_batch_no", "qty_received", "qty_available",
        "qty_quarantined", "qty_consumed", "qty_returned", "unit",
        "mfg_date", "expiry_date", "storage_bin", "iqc_status",
        "inspection_mode", "expired", "coa_present",
        "received_by", "version", "created_at", "updated_at"}
    assert_keys(batch, batch_keys, "GRN batch")
    assert batch["iqc_status"] == "PENDING_IQC"

    grns = assert_ok(client.get(
        "/api/v1/sqm/grn", headers=auth(tokens, "inspector01"))).json()
    assert_keys(grns, {"data", "total", "page", "page_size"}, "GRN list")
    one = assert_ok(client.get(
        f"/api/v1/sqm/grn/{grn['id']}",
        headers=auth(tokens, "qe01"))).json()
    assert_keys(one, grn_keys - {"duplicate"}, "GRN detail")

    coa = assert_ok(client.post(
        f"/api/v1/sqm/grn/{grn['id']}/coa", headers=store_h,
        files={"file": ("coa.png", PNG_1PX, "image/png")})).json()
    assert coa["coa"]["content_type"] == "image/png"
    download = assert_ok(client.get(
        f"/api/v1/sqm/grn/{grn['id']}/coa",
        headers=auth(tokens, "inspector01")))
    assert download.content == PNG_1PX

    batches = assert_ok(client.get(
        "/api/v1/sqm/batches", headers=store_h)).json()
    assert_keys(batches, {"data", "total", "page", "page_size"},
                "batch list")
    single = assert_ok(client.get(
        f"/api/v1/sqm/batches/{batch['id']}",
        headers=auth(tokens, "admin"))).json()
    assert_keys(single, batch_keys, "batch detail")

    label = assert_ok(client.get(
        f"/api/v1/sqm/batches/{batch['id']}/label-pdf",
        headers=store_h))
    assert label.content.startswith(b"%PDF")
    assert batch["internal_lot_code"].encode() in label.content

    suspended = assert_ok(client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/"
        f"{material['id']}", headers=auth(tokens, "qe01"))).json()
    assert_keys(suspended, material_keys, "ASL suspend")
    assert suspended["approval_status"] == "SUSPENDED"

    restored_material = assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials/"
        f"{material['id']}/restore", headers=auth(tokens, "qm01"),
        json={"approval_status": "APPROVED"})).json()
    assert_keys(restored_material, material_keys, "ASL restore")
    assert restored_material["approval_status"] == "APPROVED"

    deleted = assert_ok(client.delete(
        f"/api/v1/sqm/suppliers/{supplier['id']}",
        headers=auth(tokens, "qm01"))).json()
    assert_keys(deleted, supplier_keys, "supplier soft delete")
    assert deleted["deleted_at"] is not None

    restored = assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/restore",
        headers=auth(tokens, "qm01"))).json()
    assert_keys(restored, supplier_keys, "supplier restore")
    assert restored["deleted_at"] is None


# ============================================================ SQM Phase 2
@contract_case("POST", "/api/v1/sqm/iqc")
@contract_case("GET", "/api/v1/sqm/iqc")
@contract_case("GET", "/api/v1/sqm/iqc/{iqc_id}")
@contract_case("PUT", "/api/v1/sqm/iqc/{iqc_id}/results")
@contract_case("POST", "/api/v1/sqm/iqc/{iqc_id}/photos")
@contract_case("GET", "/api/v1/sqm/iqc/{iqc_id}/photos/{photo_id}")
@contract_case("POST", "/api/v1/sqm/iqc/{iqc_id}/submit")
@contract_case("POST", "/api/v1/sqm/batches/{batch_id}/release")
def test_sqm_iqc_shape(client, tokens):
    from tests.conftest import PNG_1PX, login
    store = login(client, "store01")
    store_h = {"Authorization": f"Bearer {store['access_token']}"}
    supplier = assert_ok(client.post(
        "/api/v1/sqm/suppliers", headers=auth(tokens, "qe01"),
        json={"legal_name": "Contract IQC Vendor"}), 201).json()
    assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/status",
        headers=auth(tokens, "qm01"),
        json={"approval_status": "APPROVED", "remarks": "ok",
              "version": supplier["version"]}))
    part = assert_ok(client.post(
        "/api/v1/parts", headers=auth(tokens, "admin"),
        json={"part_number": f"CT-IQC-{uuid.uuid4().hex[:8]}",
              "name": "Contract IQC part"}), 201).json()
    assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qm01"),
        json={"part_id": part["id"],
              "material_category": "RAW_MATERIAL",
              "inspection_mode": "NORMAL",
              "approval_status": "APPROVED"}), 201)
    grn = assert_ok(client.post(
        "/api/v1/sqm/grn", headers=store_h, json={
            "client_event_id": f"ct-{uuid.uuid4().hex}",
            "supplier_id": supplier["id"],
            "lines": [{"part_id": part["id"],
                       "material_category": "RAW_MATERIAL",
                       "supplier_batch_no": "CT-IQC-BATCH",
                       "qty_received": 50, "unit": "KG"}]}), 201).json()
    batch = grn["batches"][0]
    iqc_keys = {
        "id", "iqc_number", "client_event_id", "batch_id",
        "internal_lot_code", "supplier_batch_no", "grn_id",
        "grn_number", "coa_present", "supplier_id", "supplier_code",
        "supplier_name", "part_id", "part_number", "part_name",
        "inspector_id", "inspector_name", "received_by",
        "inspection_mode", "sample_qty", "inspected_qty",
        "rejected_qty", "unit", "verdict", "decision_reasons",
        "decided_by", "decided_at", "quarantine_id", "scar_id",
        "draft_scar_prompt", "remarks", "batch_iqc_status",
        "version", "created_at", "updated_at", "results", "photos",
        "batch"}
    iqc = assert_ok(client.post(
        "/api/v1/sqm/iqc", headers=auth(tokens, "inspector01"),
        json={"batch_id": batch["id"], "sample_qty": 5}), 201).json()
    assert_keys(iqc, iqc_keys | {"duplicate"}, "IQC create")
    assert iqc["verdict"] == "DRAFT"
    assert iqc["iqc_number"].startswith("IQC-")

    listed = assert_ok(client.get(
        "/api/v1/sqm/iqc?verdict=DRAFT&page_size=200",
        headers=auth(tokens, "admin"))).json()
    assert_keys(listed, {"data", "total", "page", "page_size"},
                "IQC list")
    assert any(i["id"] == iqc["id"] for i in listed["data"])
    assert_keys(listed["data"][0],
                iqc_keys - {"results", "photos", "batch"}, "IQC row")

    updated = assert_ok(client.put(
        f"/api/v1/sqm/iqc/{iqc['id']}/results",
        headers=auth(tokens, "inspector01"),
        json={"results": [{"check_label": "Visual",
                           "is_mandatory": True, "verdict": "OK"}],
              "sample_qty": 5, "inspected_qty": 5,
              "rejected_qty": 0})).json()
    assert_keys(updated, iqc_keys, "IQC results")
    assert_keys(updated["results"][0], {
        "id", "check_label", "is_mandatory", "spec_min", "spec_max",
        "unit", "measured_value", "verdict", "remark", "sort_order"},
        "IQC result row")

    photo = assert_ok(client.post(
        f"/api/v1/sqm/iqc/{iqc['id']}/photos",
        headers=auth(tokens, "inspector01"),
        data={"kind": "PACKAGING"},
        files={"file": ("pack.png", PNG_1PX, "image/png")}), 201).json()
    assert_keys(photo, {"id", "kind", "file_name", "content_type",
                        "size_bytes", "sha256", "uploaded_by",
                        "created_at"}, "IQC photo")
    download = assert_ok(client.get(
        f"/api/v1/sqm/iqc/{iqc['id']}/photos/{photo['id']}",
        headers=auth(tokens, "qe01")))
    assert download.content == PNG_1PX

    submitted = assert_ok(client.post(
        f"/api/v1/sqm/iqc/{iqc['id']}/submit",
        headers=auth(tokens, "inspector01"), json={})).json()
    assert_keys(submitted, iqc_keys | {"duplicate"}, "IQC submit")
    assert submitted["verdict"] == "ACCEPTED"
    assert submitted["decided_at"] is not None

    detail = assert_ok(client.get(
        f"/api/v1/sqm/iqc/{iqc['id']}",
        headers=auth(tokens, "admin"))).json()
    assert_keys(detail, iqc_keys, "IQC detail")

    released = assert_ok(client.post(
        f"/api/v1/sqm/batches/{batch['id']}/release",
        headers=auth(tokens, "qe01"), json={})).json()
    assert released["iqc_status"] == "RELEASED"
    assert released["qty_available"] == 50
    assert released["qty_quarantined"] == 0


# ============================================================ SQM Phase 3
@contract_case("GET", "/api/v1/sqm/suppliers/reports")
@contract_case("GET", "/api/v1/sqm/scorecard-config")
@contract_case("POST", "/api/v1/sqm/scorecard-config")
@contract_case("GET", "/api/v1/sqm/suppliers/{supplier_id}/scorecard")
@contract_case("POST",
               "/api/v1/sqm/suppliers/{supplier_id}/scorecard/recompute")
@contract_case("GET", "/api/v1/sqm/suppliers/{supplier_id}/report-pdf")
@contract_case("POST", "/api/v1/sqm/scars")
@contract_case("GET", "/api/v1/sqm/scars")
@contract_case("POST", "/api/v1/sqm/scars/overdue-sweep")
@contract_case("GET", "/api/v1/sqm/scars/{scar_id}")
@contract_case("POST", "/api/v1/sqm/scars/{scar_id}/supplier-response")
@contract_case("POST",
               "/api/v1/sqm/scars/{scar_id}/effectiveness/monitoring")
@contract_case("POST", "/api/v1/sqm/scars/{scar_id}/close")
@contract_case("GET", "/api/v1/sqm/scars/{scar_id}/pdf")
@contract_case("GET", "/api/v1/sqm/reports")
@contract_case("GET", "/api/v1/sqm/reports/{code}")
@contract_case("GET", "/api/v1/sqm/reports/{code}/export")
@contract_case("GET", "/api/v1/sqm/traceability")
@contract_case("GET", "/api/v1/sqm/dashboard-summary")
def test_sqm_phase3_shape(client, tokens):
    from tests.conftest import login
    store = login(client, "store01")
    store_h = {"Authorization": f"Bearer {store['access_token']}"}
    supplier = assert_ok(client.post(
        "/api/v1/sqm/suppliers", headers=auth(tokens, "qe01"),
        json={"legal_name": "Contract SCAR Vendor"}), 201).json()
    assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/status",
        headers=auth(tokens, "qm01"),
        json={"approval_status": "APPROVED", "remarks": "ok",
              "version": supplier["version"]}))
    part = assert_ok(client.post(
        "/api/v1/parts", headers=auth(tokens, "admin"),
        json={"part_number": f"CT-SCAR-{uuid.uuid4().hex[:8]}",
              "name": "Contract SCAR part"}), 201).json()
    assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}/materials",
        headers=auth(tokens, "qm01"),
        json={"part_id": part["id"],
              "material_category": "RAW_MATERIAL",
              "inspection_mode": "NORMAL",
              "approval_status": "APPROVED"}), 201)

    def lot_and_iqc(batch_no, verdict_ok):
        grn = assert_ok(client.post(
            "/api/v1/sqm/grn", headers=store_h, json={
                "client_event_id": f"ct-{uuid.uuid4().hex}",
                "supplier_id": supplier["id"],
                "lines": [{"part_id": part["id"],
                           "material_category": "RAW_MATERIAL",
                           "supplier_batch_no": batch_no,
                           "qty_received": 100, "unit": "NOS"}]}),
            201).json()
        batch = grn["batches"][0]
        iqc = assert_ok(client.post(
            "/api/v1/sqm/iqc", headers=auth(tokens, "inspector01"),
            json={"batch_id": batch["id"], "sample_qty": 10}),
            201).json()
        assert_ok(client.put(
            f"/api/v1/sqm/iqc/{iqc['id']}/results",
            headers=auth(tokens, "inspector01"), json={
                "results": [{"check_label": "Width",
                             "is_mandatory": True,
                             "verdict": "OK" if verdict_ok else "NG"}],
                "sample_qty": 10, "inspected_qty": 10,
                "rejected_qty": 0 if verdict_ok else 2}))
        submitted = assert_ok(client.post(
            f"/api/v1/sqm/iqc/{iqc['id']}/submit",
            headers=auth(tokens, "inspector01"), json={})).json()
        return batch, submitted

    batch, rejected = lot_and_iqc("CT-SCAR-BAD", False)
    assert rejected["verdict"] == "REJECTED"
    assert rejected["draft_scar_prompt"] is True

    scar = assert_ok(client.post(
        "/api/v1/sqm/scars", headers=auth(tokens, "qe01"), json={
            "iqc_id": rejected["id"],
            "client_event_id": f"ct-scar-{uuid.uuid4().hex}"}),
        201).json()
    assert scar["ncr_kind"] == "SUPPLIER_SCAR"
    assert scar["ncr_number"].startswith("SCAR-")
    assert scar["machine_id"] is None
    assert scar["supplier_id"] == supplier["id"]
    assert scar["effectiveness_clean_lots_required"] == 3

    listed = assert_ok(client.get(
        "/api/v1/sqm/scars", headers=auth(tokens, "admin"))).json()
    assert_keys(listed, {"data", "total", "page", "page_size",
                         "summary"}, "SCAR list")
    assert any(r["id"] == scar["id"] for r in listed["data"])
    detail = assert_ok(client.get(
        f"/api/v1/sqm/scars/{scar['id']}",
        headers=auth(tokens, "qe01"))).json()
    assert detail["close_blockers"]

    sweep = assert_ok(client.post(
        "/api/v1/sqm/scars/overdue-sweep",
        headers=auth(tokens, "qe01"), json={})).json()
    assert_keys(sweep, {"overdue_scars", "enqueued", "dispatched"},
                "overdue sweep")

    responded = assert_ok(client.post(
        f"/api/v1/sqm/scars/{scar['id']}/supplier-response",
        headers=auth(tokens, "qe01"), json={
            "supplier_response_summary":
                "Supplier: die wear; die replaced."})).json()
    assert responded["supplier_response_received_at"] is not None

    # Verified correction (owner QE, verifier QM: four-eyes), then
    # monitoring starts; 3 clean lots verify effectiveness.
    action = assert_ok(client.post(
        f"/api/v1/ncr/{scar['id']}/actions",
        headers=auth(tokens, "qe01"), json={
            "action_type": "CORRECTION",
            "description": "Replace worn die"}), 201).json()
    assert_ok(client.post(
        f"/api/v1/ncr/actions/{action['id']}/complete",
        headers=auth(tokens, "qe01"),
        json={"completion_note": "done"}))
    assert_ok(client.post(
        f"/api/v1/ncr/actions/{action['id']}/verify",
        headers=auth(tokens, "qm01"), json={"outcome": "VERIFIED"}))
    monitoring = assert_ok(client.post(
        f"/api/v1/sqm/scars/{scar['id']}/effectiveness/monitoring",
        headers=auth(tokens, "qe01"), json={})).json()
    assert monitoring["effectiveness_status"] == "MONITORING"
    for i in range(3):
        lot_and_iqc(f"CT-SCAR-CLEAN-{i}", True)
    detail = assert_ok(client.get(
        f"/api/v1/sqm/scars/{scar['id']}",
        headers=auth(tokens, "qm01"))).json()
    assert detail["effectiveness_clean_lots_count"] == 3
    assert detail["effectiveness_status"] == "PASS"
    closed = assert_ok(client.post(
        f"/api/v1/sqm/scars/{scar['id']}/close",
        headers=auth(tokens, "qm01"),
        json={"closure_note": "effective"})).json()
    assert closed["status"] == "CLOSED"

    pdf = assert_ok(client.get(
        f"/api/v1/sqm/scars/{scar['id']}/pdf",
        headers=auth(tokens, "qe01")))
    assert pdf.content.startswith(b"%PDF")

    card = assert_ok(client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/scorecard",
        headers=auth(tokens, "qe01"))).json()
    assert card["decided_lots"] == 4
    assert card["composite_score"] is None  # below min 5: No Data
    assert card["score_label"] == "No Data"
    recomputed = assert_ok(client.post(
        f"/api/v1/sqm/suppliers/{supplier['id']}"
        "/scorecard/recompute",
        headers=auth(tokens, "qe01"), json={})).json()
    assert recomputed["supplier_id"] == supplier["id"]
    summary = assert_ok(client.get(
        "/api/v1/sqm/suppliers/reports",
        headers=auth(tokens, "admin"))).json()
    assert_keys(summary, {"data", "total", "tier_distribution",
                          "config"}, "scorecard summary")
    supplier_pdf = assert_ok(client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/report-pdf",
        headers=auth(tokens, "admin")))
    assert supplier_pdf.content.startswith(b"%PDF")

    config = assert_ok(client.get(
        "/api/v1/sqm/scorecard-config",
        headers=auth(tokens, "qe01"))).json()
    assert config["active"]["is_demo"] in (True, False)
    created = assert_ok(client.post(
        "/api/v1/sqm/scorecard-config",
        headers=auth(tokens, "qm01"), json={
            "acceptance_weight": 60, "scar_timeliness_weight": 25,
            "repeat_penalty_weight": 15}), 201).json()
    assert created["version_no"] > config["active"]["version_no"]

    catalog = assert_ok(client.get(
        "/api/v1/sqm/reports",
        headers=auth(tokens, "qe01"))).json()
    assert [r["code"] for r in catalog["data"]] == [
        "S1", "S2", "S3", "S4"]
    for code in ("S1", "S2", "S3", "S4"):
        report = assert_ok(client.get(
            f"/api/v1/sqm/reports/{code}",
            headers=auth(tokens, "qe01"))).json()
        assert_keys(report, {"code", "title", "generated_at",
                             "config_version", "config_is_demo",
                             "disclaimer", "filters", "columns",
                             "rows", "summary"}, f"report {code}")
        assert isinstance(report["filters"], dict)
        csv_resp = assert_ok(client.get(
            f"/api/v1/sqm/reports/{code}/export?format=csv",
            headers=auth(tokens, "admin")))
        assert "text/csv" in csv_resp.headers["content-type"]
        pdf_resp = assert_ok(client.get(
            f"/api/v1/sqm/reports/{code}/export?format=pdf",
            headers=auth(tokens, "admin")))
        assert pdf_resp.content.startswith(b"%PDF")

    tree = assert_ok(client.get(
        "/api/v1/sqm/traceability?batch_no=CT-SCAR-BAD",
        headers=auth(tokens, "qe01"))).json()
    assert tree["matches"] == 1
    assert tree["trees"][0]["supplier"]["id"] == supplier["id"]
    assert tree["trees"][0]["scars"]
    dash = assert_ok(client.get(
        "/api/v1/sqm/dashboard-summary",
        headers=auth(tokens, "qe01"))).json()
    assert "iqc_pending_count" in dash
    assert "open_scars" in dash


# ============================================================ AI Copilot
@pytest.fixture()
def _ai_mock_on():
    """AI_ENABLED + mock Ollama for contract shapes; restored after."""
    from app.config import get_settings
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in
             ("ai_enabled", "ai_mock", "ai_rate_limit_per_minute")}
    settings.ai_enabled = True
    settings.ai_mock = True
    settings.ai_rate_limit_per_minute = 100
    yield settings
    for key, value in saved.items():
        setattr(settings, key, value)


def _ai_seed_doc_and_ncr(kind="INTERNAL_NCR", **kw):
    import hashlib

    from app import models
    from app.ai.models import (ROLE_SCOPE_BY_SOURCE, AiChunk,
                               AiDocument, role_scope_str)
    from app.ai.ollama_client import MockOllamaClient
    from app.database import SessionLocal
    from app.ncr_models import NcrRecord
    text = ("Sink mark checkpoint: compare cavity matte gloss with "
            "golden sample, verify cushion setting cooling time "
            "holding pressure, quarantine lot escalate Quality "
            "Engineer.")
    db = SessionLocal()
    try:
        doc = AiDocument(
            source_type="TEMPLATE", source_id=str(uuid.uuid4()),
            title="Contract SOP", rev_code="Rev C",
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            role_scope=role_scope_str(ROLE_SCOPE_BY_SOURCE["TEMPLATE"]),
            internal_route="/templates", is_current=True)
        db.add(doc)
        db.flush()
        db.add(AiChunk(document_id=doc.id, chunk_idx=0, text=text,
                       section_ref="CP-04",
                       token_count=len(text.split()),
                       embed_model="bge-m3 (mock)",
                       embedding=MockOllamaClient().embed([text])[0]))
        part = db.query(models.Part).first()
        qe = db.query(models.User).filter_by(username="qe01").first()
        rec = NcrRecord(
            ncr_number=f"NCR-CT-{uuid.uuid4().hex[:8]}",
            client_event_id=uuid.uuid4().hex, part_id=part.id,
            severity="MAJOR", status="OPEN", current_stage="D4",
            problem_statement="sink mark cavity holding pressure "
                              "cooling time cushion setting",
            owner_id=qe.id, created_by=qe.id, ncr_kind=kind, **kw)
        db.add(rec)
        db.commit()
        return rec.id
    finally:
        db.close()


@contract_case("GET", "/api/v1/ai/health")
@contract_case("POST", "/api/v1/ai/chat")
@contract_case("POST", "/api/v1/ai/feedback")
def test_ai_health_chat_feedback_contract(client, tokens, _ai_mock_on):
    import json as _json
    health = assert_ok(client.get(
        "/api/v1/ai/health", headers=auth(tokens, "qe01"))).json()
    assert health["enabled"] is True
    assert health["ollama"] in ("healthy", "unavailable", "disabled")
    assert isinstance(health["chat_model"], str)
    assert health["draft_only"] is True

    _ai_seed_doc_and_ncr()
    r = client.post("/api/v1/ai/chat", headers=auth(tokens, "qe01"),
                    json={"message": "sink mark cushion setting "
                                     "cooling time holding pressure"})
    assert r.status_code == 200, r.text
    assert "text/event-stream" in r.headers["content-type"]
    done = None
    for block in r.text.split("\n\n"):
        if block.startswith("event: done"):
            done = _json.loads(block.split("data: ", 1)[1])
    assert done is not None
    assert isinstance(done["answer"], str) and done["answer"]
    assert isinstance(done["citations"], list)
    assert isinstance(done["refused"], bool)
    assert done["draft_only"] is True
    uuid.UUID(done["interaction_id"])

    fb = assert_ok(client.post(
        "/api/v1/ai/feedback", headers=auth(tokens, "qe01"),
        json={"interaction_id": done["interaction_id"],
              "feedback": "UP"})).json()
    assert fb == {"interaction_id": done["interaction_id"],
                  "feedback": "UP", "feedback_ticket_id": None}


@contract_case("POST", "/api/v1/ai/draft/ncr-5why")
@contract_case("POST", "/api/v1/ai/draft/shift-brief")
@contract_case("POST", "/api/v1/ai/draft/scar-triage")
def test_ai_draft_contract(client, tokens, _ai_mock_on):
    ncr_id = _ai_seed_doc_and_ncr()
    body = assert_ok(client.post(
        "/api/v1/ai/draft/ncr-5why", headers=auth(tokens, "qe01"),
        json={"ncr_id": str(ncr_id)})).json()
    assert body["draft_only"] is True and body["saved"] is False
    assert len(body["five_whys"]) == 5
    assert body["evidence_status"] in ("GROUNDED",
                                       "INSUFFICIENT_EVIDENCE")

    brief = assert_ok(client.post(
        "/api/v1/ai/draft/shift-brief", headers=auth(tokens, "qe01"),
        json={"hours": 12, "shift_label": "A"})).json()
    assert brief["draft_only"] is True and brief["saved"] is False
    assert isinstance(brief["brief"], str)
    assert all(isinstance(v, int) for v in brief["stats"].values())

    scar_id = _ai_seed_doc_and_ncr(
        kind="SUPPLIER_SCAR",
        supplier_response_summary="corrective action planned")
    scar = assert_ok(client.post(
        "/api/v1/ai/draft/scar-triage", headers=auth(tokens, "qm01"),
        json={"scar_id": str(scar_id)})).json()
    assert scar["draft_only"] is True and scar["saved"] is False
    assert isinstance(scar["missing_items"], list)
    assert isinstance(scar["summary"], str)


@contract_case("GET", "/api/v1/ai/admin/status")
@contract_case("POST", "/api/v1/ai/admin/reindex")
def test_ai_admin_contract(client, tokens, _ai_mock_on):
    status = assert_ok(client.get(
        "/api/v1/ai/admin/status", headers=auth(tokens, "qm01"))).json()
    assert status["enabled"] is True
    for key in ("indexed_documents_current", "chunks",
                "outbox_pending", "outbox_failed", "interactions"):
        assert isinstance(status[key], int), key
    assert status["refusal_rate"] is None or isinstance(
        status["refusal_rate"], float)
    assert status["draft_only"] is True

    queued = assert_ok(client.post(
        "/api/v1/ai/admin/reindex", headers=auth(tokens, "qm01"))).json()
    assert isinstance(queued["queued"], int)
    assert queued["draft_only"] is True


def _contract_pdf(text=""):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    if text:
        pdf.drawString(40, 800, text)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


@contract_case("POST", "/api/v1/ai/sop-vault/upload")
@contract_case("POST", "/api/v1/ai/sop-vault/{version_id}/resolve-ocr")
@contract_case("POST", "/api/v1/ai/sop-vault/{version_id}/approve")
@contract_case("GET", "/api/v1/ai/sop-vault")
@contract_case("GET", "/api/v1/ai/sop-vault/{version_id}/download")
@contract_case("POST", "/api/v1/ai/sop-vault/{version_id}/retire")
def test_ai_sop_vault_contract(client, tokens, _ai_mock_on):
    qe, qm = auth(tokens, "qe01"), auth(tokens, "qm01")
    code = f"SOP-CT-{uuid.uuid4().hex[:8]}"
    # Valid blank (scanned) PDF -> OCR_CHECK, never auto-indexed.
    up = assert_ok(client.post(
        "/api/v1/ai/sop-vault/upload", headers=qe,
        files={"file": ("sop.pdf", io.BytesIO(_contract_pdf()),
                        "application/pdf")},
        data={"doc_code": code, "title": "Contract SOP",
              "rev_code": "A"})).json()
    assert_keys(up, {"document_id", "doc_code", "version_id",
                     "rev_code", "status", "sha256", "page_count",
                     "parser", "draft_only"}, "sop upload")
    assert up["doc_code"] == code and up["status"] == "OCR_CHECK"
    assert up["draft_only"] is True
    version_id = up["version_id"]
    uuid.UUID(version_id)

    resolved = assert_ok(client.post(
        f"/api/v1/ai/sop-vault/{version_id}/resolve-ocr", headers=qm,
        json={"extracted_text": "Torque check procedure for "
                                "moulding machine setup approval."})
    ).json()
    assert resolved["status"] == "PENDING"
    assert resolved["version_id"] == version_id
    assert resolved["draft_only"] is True

    approved = assert_ok(client.post(
        f"/api/v1/ai/sop-vault/{version_id}/approve",
        headers=qm)).json()
    assert approved["status"] == "APPROVED"
    assert approved["indexing"] == "QUEUED"
    uuid.UUID(approved["approved_by"])

    listing = assert_ok(client.get(
        "/api/v1/ai/sop-vault", headers=qe)).json()
    assert isinstance(listing["documents"], list)
    assert code in {d["doc_code"] for d in listing["documents"]}
    assert listing["draft_only"] is True

    download = assert_ok(client.get(
        f"/api/v1/ai/sop-vault/{version_id}/download", headers=qe))
    assert download.headers["content-type"].startswith(
        "application/pdf")
    assert download.content.startswith(b"%PDF-")

    retired = assert_ok(client.post(
        f"/api/v1/ai/sop-vault/{version_id}/retire",
        headers=qm)).json()
    assert retired == {"document_id": up["document_id"],
                       "version_id": version_id,
                       "status": "ARCHIVED", "draft_only": True}


@contract_case("POST", "/api/v1/ai/similar-defects")
@contract_case("POST", "/api/v1/ai/dossier")
def test_ai_radar_dossier_contract(client, tokens, _ai_mock_on):
    qe = auth(tokens, "qe01")
    _ai_seed_doc_and_ncr()
    radar = assert_ok(client.post(
        "/api/v1/ai/similar-defects", headers=qe,
        json={"query": "sink mark rib boss cooling pressure lot",
              "window_days": 90})).json()
    assert_keys(radar, {"hints", "hint_only", "draft_only"}, "radar")
    assert isinstance(radar["hints"], list)
    assert radar["hint_only"] is True and radar["draft_only"] is True

    machine = client.get("/api/v1/machines?page_size=1",
                         headers=qe).json()["data"][0]
    dossier = assert_ok(client.post(
        "/api/v1/ai/dossier", headers=qe,
        json={"machine_id": machine["id"], "window_days": 90})).json()
    assert_keys(dossier, {"machine_id", "machine_code", "stats",
                          "summary", "summary_source", "data_status",
                          "source_links", "interaction_id",
                          "draft_only"}, "dossier")
    assert dossier["machine_id"] == machine["id"]
    assert isinstance(dossier["stats"], dict)
    assert dossier["data_status"] in ("OK", "NO_DATA")
    assert dossier["draft_only"] is True
    uuid.UUID(dossier["interaction_id"])
    # CSV variant of the same route is a file download, not JSON.
    csv_resp = assert_ok(client.post(
        "/api/v1/ai/dossier", headers=qe,
        json={"machine_id": machine["id"], "format": "csv"}))
    assert csv_resp.headers["content-type"].startswith("text/csv")


@contract_case("POST", "/api/v1/ai/admin/warmup")
@contract_case("GET", "/api/v1/ai/admin/feedback-queue")
@contract_case("POST", "/api/v1/ai/admin/feedback/{ticket_id}/resolve")
@contract_case("POST", "/api/v1/ai/admin/dlq/retry")
def test_ai_admin_v2_contract(client, tokens, _ai_mock_on):
    import json as _json
    qe, qm = auth(tokens, "qe01"), auth(tokens, "qm01")

    warm = assert_ok(client.post(
        "/api/v1/ai/admin/warmup", headers=qm)).json()
    assert_keys(warm, {"warmed", "chat_model", "embed_model",
                       "draft_only"}, "warmup")
    assert isinstance(warm["warmed"], bool)
    assert isinstance(warm["chat_model"], str)
    assert isinstance(warm["embed_model"], str)
    assert warm["draft_only"] is True

    # DOWN feedback with a reason code opens a triage ticket.
    chat = client.post("/api/v1/ai/chat", headers=qe, json={
        "message": "unanswerable zzqqxx question about nothing indexed"})
    assert chat.status_code == 200, chat.text
    done = None
    for block in chat.text.split("\n\n"):
        if block.startswith("event: done"):
            done = _json.loads(block.split("data: ", 1)[1])
    assert done is not None
    fb = assert_ok(client.post(
        "/api/v1/ai/feedback", headers=qe, json={
            "interaction_id": done["interaction_id"],
            "feedback": "DOWN", "reason_code": "MISSING_SOP"})).json()
    ticket_id = fb["feedback_ticket_id"]
    assert ticket_id
    uuid.UUID(ticket_id)

    queue = assert_ok(client.get(
        "/api/v1/ai/admin/feedback-queue", headers=qm)).json()
    assert_keys(queue, {"tickets", "total", "limit", "offset",
                        "has_more", "draft_only"}, "feedback queue")
    assert ticket_id in {t["id"] for t in queue["tickets"]}
    assert isinstance(queue["total"], int)
    assert queue["draft_only"] is True

    resolved = assert_ok(client.post(
        f"/api/v1/ai/admin/feedback/{ticket_id}/resolve",
        headers=qm)).json()
    assert resolved["id"] == ticket_id
    assert resolved["status"] == "RESOLVED"
    uuid.UUID(resolved["resolved_by"])
    assert resolved["draft_only"] is True

    retry = assert_ok(client.post(
        "/api/v1/ai/admin/dlq/retry", headers=qm,
        json={"limit": 50})).json()
    assert_keys(retry, {"requeued", "draft_only"}, "dlq retry")
    assert isinstance(retry["requeued"], int)
    assert retry["draft_only"] is True
