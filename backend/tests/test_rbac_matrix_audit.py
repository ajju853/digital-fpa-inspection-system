"""RBAC matrix audit (17 areas x Inspector/QE/QM/Admin) + IDOR probes.

Recommended matrix (parent prompt) columns Inspector/QE/QM/Admin:
Dashboard View/Yes/Yes/Yes; Review No/Yes/Yes/View;
Inspections Own/Yes/Yes/View; Reports No/Yes/Yes/Yes;
QI No/Yes/Yes/View; Machines No/View/View/Yes; Parts same;
QR No/No/View/Yes; Bulk No/No/View/Yes; Templates No/View/Yes/View;
Grades No/View/Yes/View; Golden View/View/Yes/View;
Gauges No/Yes/Yes/Yes; Users No/No/View/Yes; Audit No/View/Yes/Yes;
Notifications Own/Own/Own/Yes; Settings No/No/View/Yes.

This file pins the *actual* backend behaviour verified against a temp DB
so drift is loud, and regression-tests the clear bugs fixed in this audit:
inspector-vs-inspector IDOR (inspection + notification) and the
FPA-requirement detail leaking another user's production-change event.
Deviations from the recommended matrix that are documented product
decisions (PRD/UI-ROLE-MATRIX) are pinned as-is and reported, not
silently changed here.
"""
import uuid

from tests.conftest import auth, login

ADMIN, INSPECTOR, QE, QM = "admin", "inspector01", "qe01", "qm01"
ROLES = (INSPECTOR, QE, QM, ADMIN)


def _create_inspector_b(client, tokens):
    username = f"inspector_b_{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/users", headers=auth(tokens, ADMIN), json={
        "username": username, "full_name": "Inspector B Audit",
        "password": "TempPass@123", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    session = login(client, username, "TempPass@123")
    return {"Authorization": f"Bearer {session['access_token']}"}


def _make_inspection(client, headers):
    machines = client.get("/api/v1/machines", headers=headers).json()
    machine = (machines["data"] if isinstance(machines, dict) else machines)[0]
    parts = client.get("/api/v1/parts", headers=headers).json()
    part = (parts["data"] if isinstance(parts, dict) else parts)[0]
    revision = part["revisions"][0]
    r = client.post("/api/v1/inspections", headers=headers, json={
        "machine_id": machine["id"], "part_revision_id": revision["id"]})
    assert r.status_code == 201, r.text
    return r.json()


def test_inspector_b_cannot_read_or_mutate_inspector_a_inspection(client, tokens):
    a = auth(tokens, INSPECTOR)
    b = _create_inspector_b(client, tokens)
    insp = _make_inspection(client, a)
    iid = insp["id"]

    # Read / list / revisions / voice / golden evidence: invisible (404).
    for path in (f"/api/v1/inspections/{iid}",
                 f"/api/v1/inspections/{iid}/revisions",
                 f"/api/v1/inspections/{iid}/voice-remarks",
                 f"/api/v1/inspections/{iid}/golden-comparison-evidence",
                 f"/api/v1/inspections/{iid}/previous-defects"):
        r = client.get(path, headers=b)
        assert r.status_code == 404, (path, r.status_code, r.text)
    listed = client.get("/api/v1/inspections", headers=b).json()["data"]
    assert all(row["id"] != iid for row in listed)
    # Even explicitly filtering by A's inspector_id yields nothing for B.
    a_id = tokens[INSPECTOR]["user"]["id"]
    listed = client.get(f"/api/v1/inspections?inspector_id={a_id}",
                        headers=b).json()["data"]
    assert all(row["id"] != iid for row in listed)

    # Mutations: 404 (not visible) or 403 (owner-only), never success.
    version = insp["version"]
    probes = [
        ("PATCH", f"/api/v1/inspections/{iid}",
         {"expected_version": version, "batch_lot": "HACK"}),
        ("PUT", f"/api/v1/inspections/{iid}/checkpoints",
         {"expected_version": version, "results": []}),
        ("PUT", f"/api/v1/inspections/{iid}/barcodes",
         {"expected_version": version, "barcodes": []}),
        ("POST", f"/api/v1/inspections/{iid}/submit",
         {"expected_version": version}),
        ("DELETE", f"/api/v1/inspections/{iid}", None),
        ("POST", f"/api/v1/inspections/{iid}/photos",
         {"photo_type": "CHECKPOINT", "content_type": "image/png"}),
    ]
    for method, path, body in probes:
        r = client.request(method, path, headers=b, json=body)
        assert r.status_code in (403, 404), (method, path, r.status_code, r.text)

    # A's draft is untouched.
    after = client.get(f"/api/v1/inspections/{iid}", headers=a)
    assert after.status_code == 200
    assert after.json()["status"] == "DRAFT"
    assert after.json().get("batch_lot") != "HACK"


def test_inspector_b_cannot_read_or_mark_inspector_a_notification(client, tokens):
    from app import models
    from app.database import SessionLocal
    from app.services import utcnow

    b = _create_inspector_b(client, tokens)
    db = SessionLocal()
    try:
        victim = db.query(models.User).filter_by(username=INSPECTOR).first()
        note = models.Notification(
            user_id=victim.id, type="TEST", title="private-a",
            body="secret-a", created_at=utcnow())
        db.add(note)
        db.commit()
        note_id = str(note.id)
    finally:
        db.close()

    r = client.post(f"/api/v1/notifications/{note_id}/read", headers=b)
    assert r.status_code == 404, r.text
    listed_b = client.get("/api/v1/notifications", headers=b).json()["data"]
    assert all(n["id"] != note_id for n in listed_b)
    # B's read-all must not touch A's notification.
    assert client.post("/api/v1/notifications/read-all",
                       headers=b).status_code == 200
    listed_a = client.get("/api/v1/notifications",
                          headers=auth(tokens, INSPECTOR)).json()["data"]
    mine = [n for n in listed_a if n["id"] == note_id]
    assert mine and mine[0]["is_read"] is False
    # Owner can mark it read.
    assert client.post(f"/api/v1/notifications/{note_id}/read",
                       headers=auth(tokens, INSPECTOR)).status_code == 200


def test_fpa_requirement_detail_does_not_leak_other_users_change_event(
        client, tokens):
    """Production-change detail is owner/reviewer-only (404 for another
    inspector); the requirement detail must not bypass that by embedding
    the full change event (operator/reason/notes)."""
    a = auth(tokens, INSPECTOR)
    b = _create_inspector_b(client, tokens)
    machines = client.get("/api/v1/machines", headers=a).json()
    machine = (machines["data"] if isinstance(machines, dict) else machines)[0]
    r = client.post("/api/v1/production-changes", headers=a, json={
        "client_event_id": f"audit-{uuid.uuid4()}",
        "machine_id": machine["id"],
        "change_types": ["MOULD"],
        "previous_mould": "OLD-SECRET", "new_mould": "NEW-SECRET",
        "operator_name": "Secret Operator", "reason": "secret reason"})
    assert r.status_code in (200, 201), r.text
    event = r.json()
    requirement = event.get("requirement")
    if not requirement:
        # Trigger rules may not raise a requirement for this change in the
        # seeded config; the direct change-detail IDOR rule still holds.
        detail_b = client.get(f"/api/v1/production-changes/{event['id']}",
                              headers=b)
        assert detail_b.status_code == 404, detail_b.text
        return
    # Direct change detail: B gets 404.
    assert client.get(f"/api/v1/production-changes/{event['id']}",
                      headers=b).status_code == 404
    # Requirement detail: work-queue fields visible, full event redacted.
    detail_b = client.get(f"/api/v1/fpa-requirements/{requirement['id']}",
                          headers=b)
    assert detail_b.status_code == 200, detail_b.text
    assert detail_b.json().get("change_event") is None, detail_b.text
    assert "Secret Operator" not in detail_b.text
    assert "OLD-SECRET" not in detail_b.text
    # Owner and reviewer still see the full event.
    for headers in (a, auth(tokens, QE)):
        detail = client.get(f"/api/v1/fpa-requirements/{requirement['id']}",
                            headers=headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()["change_event"]["operator_name"] == "Secret Operator"


# Representative read/write probe per matrix area. Write probes use empty
# bodies / random ids: permitted roles fail validation/not-found (422/404),
# denied roles get 403 from the permission gate.
_R = uuid.uuid4()
MATRIX_PROBES = [
    # area, method, path, {role: status}
    ("Dashboard", "GET", "/api/v1/dashboard/summary",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Review queue", "GET", "/api/v1/reviews/queue",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 403}),
    ("Inspections list", "GET", "/api/v1/inspections",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Reports catalog", "GET", "/api/v1/reports/catalog",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Reports generate (R2)", "POST", "/api/v1/reports/exports",
     {INSPECTOR: 403, QE: 201, QM: 201, ADMIN: 201}),
    ("QI alerts", "GET", "/api/v1/intelligence/alerts",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Machines read", "GET", "/api/v1/machines",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Machines manage", "POST", "/api/v1/machines",
     {INSPECTOR: 403, QE: 403, QM: 422, ADMIN: 422}),
    ("Parts read", "GET", "/api/v1/parts",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Parts manage", "POST", "/api/v1/parts",
     {INSPECTOR: 403, QE: 422, QM: 422, ADMIN: 422}),
    ("QR labels", "GET", "/api/v1/qr-labels/machines",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Bulk history", "GET", "/api/v1/imports/history",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Templates read", "GET", "/api/v1/inspection-templates",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Templates manage", "POST", "/api/v1/inspection-templates",
     {INSPECTOR: 403, QE: 422, QM: 422, ADMIN: 422}),
    ("Grades read", "GET", "/api/v1/surface-grades",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Grades manage", "PATCH", f"/api/v1/surface-grades/{_R}",
     {INSPECTOR: 403, QE: 404, QM: 404, ADMIN: 404}),
    ("Gauges read", "GET", "/api/v1/gauges",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Gauges manage", "POST", "/api/v1/gauges",
     {INSPECTOR: 403, QE: 403, QM: 422, ADMIN: 422}),
    ("Users read", "GET", "/api/v1/users",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Users manage", "POST", "/api/v1/users",
     {INSPECTOR: 403, QE: 403, QM: 403, ADMIN: 422}),
    ("Audit", "GET", "/api/v1/audit-logs",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Notifications own", "GET", "/api/v1/notifications",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Settings read", "GET", "/api/v1/settings",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Settings manage", "PATCH", "/api/v1/settings/company.name",
     {INSPECTOR: 403, QE: 403, QM: 403, ADMIN: 422}),
]


def test_rbac_matrix_actual_backend_behaviour(client, tokens):
    failures = []
    for area, method, path, expected in MATRIX_PROBES:
        for role in ROLES:
            body = None
            if method in ("POST", "PATCH"):
                body = ({"report_code": "R2", "format": "EXCEL",
                         "parameters": {}}
                        if path == "/api/v1/reports/exports" else {})
            r = client.request(method, path, headers=auth(tokens, role),
                               json=body)
            if r.status_code != expected[role]:
                failures.append(
                    f"{area}: {role} {method} {path} -> {r.status_code} "
                    f"(pinned {expected[role]}) {r.text[:200]}")
    assert not failures, "\n".join(failures)
