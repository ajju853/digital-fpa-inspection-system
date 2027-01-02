"""Ajju's 4 important checks — live HTTP evidence (temp DB via conftest).

1. Inspector B cannot access Inspector A's inspections (IDOR).
2. QE/QM cannot approve/review their own inspection (four-eyes).
3. Web + mobile enforce the same permissions (predicate parity is in
   web/src/permissions.test.ts + mobile/__tests__/roles-matrix.test.ts;
   here the backend grants those predicates consume are pinned).
4. Backend APIs enforce RBAC, not just UI hiding — incl. Reports &
   Quality Intelligence: Inspector No, QE/QM Yes, Admin view/yes.
"""
import uuid

from tests.conftest import auth, login
from tests.test_e2e_lifecycle import _draft, _review, _submitted

ADMIN, INSPECTOR, QE, QM = "admin", "inspector01", "qe01", "qm01"


def _inspector_b(client, tokens):
    username = f"inspector_b_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/users", headers=auth(tokens, ADMIN), json={
        "username": username, "full_name": "Inspector B 4Checks",
        "password": "TempPass@123", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    session = login(client, username, "TempPass@123")
    return {"Authorization": f"Bearer {session['access_token']}"}


def test_check1_inspector_b_cannot_touch_inspector_a_inspection(client, tokens):
    a = auth(tokens, INSPECTOR)
    b = _inspector_b(client, tokens)
    insp = _draft(client, tokens, "MLD-15", user=INSPECTOR)
    iid, version = insp["id"], insp["version"]

    probes = [
        ("GET", f"/api/v1/inspections/{iid}", None),
        ("PATCH", f"/api/v1/inspections/{iid}",
         {"expected_version": version, "batch_lot": "HACK"}),
        ("PUT", f"/api/v1/inspections/{iid}/checkpoints",
         {"expected_version": version, "results": []}),
        ("PUT", f"/api/v1/inspections/{iid}/barcodes",
         {"expected_version": version, "barcodes": []}),
        ("POST", f"/api/v1/inspections/{iid}/submit",
         {"expected_version": version}),
        ("POST", f"/api/v1/inspections/{iid}/photos",
         {"photo_type": "CHECKPOINT", "content_type": "image/png"}),
        ("DELETE", f"/api/v1/inspections/{iid}", None),
    ]
    for method, path, body in probes:
        r = client.request(method, path, headers=b, json=body)
        print(f"CHECK1 B {method} {path} -> {r.status_code}")
        assert r.status_code in (403, 404), (method, path, r.status_code, r.text)

    listed = client.get("/api/v1/inspections?limit=100", headers=b).json()["data"]
    assert all(row["id"] != iid for row in listed)
    print("CHECK1 B list does not contain A's inspection")

    after = client.get(f"/api/v1/inspections/{iid}", headers=a)
    assert after.status_code == 200 and after.json()["status"] == "DRAFT"
    assert after.json().get("batch_lot") != "HACK"
    print("CHECK1 A draft untouched, A still reads own -> 200")


def test_check2_four_eyes_qe_and_qm_own_inspection(client, tokens):
    # QE submits own NG record -> REJECTED; every decision by QE blocked.
    insp, body = _submitted(client, tokens, "MLD-16", user=QE,
                            ng_code="CP-09", ng_remark="qe own NG")
    assert body["status"] == "REJECTED"
    for action in ("APPROVE", "REJECT_CONFIRM", "REQUEST_REVISION",
                   "ESCALATE", "CLOSE"):
        r = _review(client, tokens, insp["id"], action, user=QE,
                    comment="own work")
        print(f"CHECK2 QE own {action} -> {r.status_code}")
        assert r.status_code == 403, (action, r.text)
        assert "Four-eyes" in r.json()["error"]["message"]
    # QM (not submitter) can decide.
    r = _review(client, tokens, insp["id"], "ESCALATE", user=QM,
                comment="QM taking this up")
    print(f"CHECK2 QM on QE record ESCALATE -> {r.status_code}")
    assert r.status_code == 200, r.text

    # QM submits own record -> QM blocked, QE can approve.
    insp2, _ = _submitted(client, tokens, "MLD-17", user=QM, grade="B")
    r = _review(client, tokens, insp2["id"], "APPROVE", user=QM,
                comment="I checked it myself")
    print(f"CHECK2 QM own APPROVE -> {r.status_code}")
    assert r.status_code == 403, r.text
    r = _review(client, tokens, insp2["id"], "APPROVE", user=QE,
                comment="independent QE review")
    print(f"CHECK2 QE on QM record APPROVE -> {r.status_code}")
    assert r.status_code == 200, r.text

    # Inspector + Admin can never review anyone's record.
    insp3, _ = _submitted(client, tokens, "MLD-18", grade="B")
    for user in (INSPECTOR, ADMIN):
        r = _review(client, tokens, insp3["id"], "APPROVE", user=user)
        print(f"CHECK2 {user} APPROVE inspector record -> {r.status_code}")
        assert r.status_code == 403, (user, r.text)


def test_check4_backend_rbac_reports_and_qi(client, tokens):
    # R2 (machine-wise) requires machine_id; supply a real one so the
    # probe measures RBAC, not the required-param 422.
    machine_id = client.get(
        "/api/v1/machines?page_size=1",
        headers=auth(tokens, QM)).json()["data"][0]["id"]
    # (label, method, path, body, {user: expected})
    probes = [
        ("Reports catalog", "GET", "/api/v1/reports/catalog", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("Reports exports list", "GET", "/api/v1/reports/exports", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("Reports generate", "POST", "/api/v1/reports/exports",
         {"report_code": "R2", "format": "EXCEL",
          "parameters": {"machine_id": machine_id}},
         {INSPECTOR: 403, QE: 201, QM: 201, ADMIN: 201}),
        ("QI dashboard", "GET", "/api/v1/intelligence/dashboard", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("QI alerts", "GET", "/api/v1/intelligence/alerts", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("QI defect-history", "GET", "/api/v1/intelligence/defect-history", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("QI machine-health", "GET", "/api/v1/intelligence/machine-health", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("QI handovers", "GET", "/api/v1/intelligence/handovers", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("QI shifts", "GET", "/api/v1/intelligence/shifts", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("QI alert-config read", "GET", "/api/v1/intelligence/alert-config", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        # Manage/configure: QE/QM act, Admin view-only, Inspector No.
        ("QI run-detection", "POST", "/api/v1/intelligence/alerts/run-detection",
         {}, {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 403}),
        ("QI alert-config write", "PUT", "/api/v1/intelligence/alert-config",
         {}, {INSPECTOR: 403, QE: 422, QM: 422, ADMIN: 403}),
        ("Review queue", "GET", "/api/v1/reviews/queue", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("Audit logs", "GET", "/api/v1/audit-logs", None,
         {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
        ("Users list", "GET", "/api/v1/users", None,
         {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
        ("Settings", "GET", "/api/v1/settings", None,
         {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ]
    failures = []
    for label, method, path, body, expected in probes:
        for user, want in expected.items():
            r = client.request(method, path, headers=auth(tokens, user),
                               json=body)
            print(f"CHECK4 {label}: {user} {method} {path} -> {r.status_code}")
            if r.status_code != want:
                failures.append(f"{label} {user}: got {r.status_code} want {want}")
        # Unauthenticated: 401 (backend gate, not UI hiding).
        r = client.request(method, path, json=body)
        print(f"CHECK4 {label}: unauthenticated -> {r.status_code}")
        if r.status_code != 401:
            failures.append(f"{label} unauth: got {r.status_code} want 401")
    assert not failures, "\n".join(failures)


def test_check3_backend_grants_web_mobile_predicates_consume(client, tokens):
    """Web permissions.ts and mobile roles.ts both key off /auth/me
    roles+permissions; pin that payload per role so parity holds."""
    expected_roles = {
        INSPECTOR: {"INSPECTOR"},
        QE: {"QUALITY_ENGINEER"},
        QM: {"QUALITY_MANAGER"},
        ADMIN: {"ADMINISTRATOR"},
    }
    for user, roles in expected_roles.items():
        me = client.get("/api/v1/auth/me", headers=auth(tokens, user))
        assert me.status_code == 200, me.text
        body = me.json()
        print(f"CHECK3 {user} roles={body['roles']} "
              f"perms={len(body['permissions'])}")
        assert set(body["roles"]) == roles
    insp_perms = set(client.get(
        "/api/v1/auth/me", headers=auth(tokens, INSPECTOR)).json()["permissions"])
    for denied in ("reports:read", "reports:generate", "quality_alerts:read",
                   "machine_health:read", "shift_handover:read",
                   "inspections:review", "review_queue:read", "audit:read",
                   "users:read", "settings:read"):
        assert denied not in insp_perms, denied
    print("CHECK3 inspector payload has no reports/QI/review/audit/users/settings")
    for user in (QE, QM):
        perms = set(client.get(
            "/api/v1/auth/me", headers=auth(tokens, user)).json()["permissions"])
        for granted in ("reports:read", "reports:generate",
                        "quality_alerts:read", "machine_health:read",
                        "shift_handover:read", "inspections:review"):
            assert granted in perms, (user, granted)
    print("CHECK3 QE/QM payloads carry reports+QI+review")
    admin_perms = set(client.get(
        "/api/v1/auth/me", headers=auth(tokens, ADMIN)).json()["permissions"])
    assert "inspections:review" not in admin_perms
    assert "inspections:create" not in admin_perms
    print("CHECK3 admin payload: no inspection create/review")
