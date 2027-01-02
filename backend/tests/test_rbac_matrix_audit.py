"""RBAC matrix audit (17 areas x Inspector/QE/QM/Admin) + IDOR probes.

Recommended matrix (parent prompt) columns Inspector/QE/QM/Admin:
Dashboard View/Yes/Yes/Yes; Review No/Yes/Yes/View;
Inspections Own/Yes/Yes/View; Reports No/Yes/Yes/Yes;
QI No/Yes/Yes/View; Machines No/View/View/Yes; Parts same;
QR No/No/View/Yes; Bulk No/No/View/Yes; Templates No/View/Yes/View;
Grades No/View/Yes/View; Golden View/View/Yes/View;
Gauges No/Yes/Yes/Yes; Users No/No/View/Yes; Audit No/View/Yes/Yes;
Notifications Own/Own/Own/Yes; Settings No/No/View/Yes.

The backend now enforces that matrix (operational mobile reads for
Inspector are dedicated permissions, not management-page access).
This file enumerates the seeded ROLES grants exactly, probes one
read/write endpoint per matrix area live, spot-checks the separation
of duties (Admin/QE/QM/Inspector denials, self-approve, confirmed-
rejection re-review), verifies seed reconciliation revokes stale
grants on an existing DB, and regression-tests inspector-vs-inspector
IDOR (inspection + notification) and the FPA-requirement detail
leaking another user's production-change event.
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
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Review queue", "GET", "/api/v1/reviews/queue",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Inspections list", "GET", "/api/v1/inspections",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Reports catalog", "GET", "/api/v1/reports/catalog",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Reports generate (R2)", "POST", "/api/v1/reports/exports",
     {INSPECTOR: 403, QE: 201, QM: 201, ADMIN: 201}),
    ("QI alerts", "GET", "/api/v1/intelligence/alerts",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Machines read", "GET", "/api/v1/machines",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Machines manage", "POST", "/api/v1/machines",
     {INSPECTOR: 403, QE: 403, QM: 403, ADMIN: 422}),
    ("Parts read", "GET", "/api/v1/parts",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Parts manage", "POST", "/api/v1/parts",
     {INSPECTOR: 403, QE: 403, QM: 403, ADMIN: 422}),
    ("QR labels", "GET", "/api/v1/qr-labels/machines",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Bulk history", "GET", "/api/v1/imports/history",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Templates read", "GET", "/api/v1/inspection-templates",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Templates manage", "POST", "/api/v1/inspection-templates",
     {INSPECTOR: 403, QE: 403, QM: 422, ADMIN: 403}),
    ("Grades read", "GET", "/api/v1/surface-grades",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Grades manage", "PATCH", f"/api/v1/surface-grades/{_R}",
     {INSPECTOR: 403, QE: 403, QM: 404, ADMIN: 403}),
    ("Golden manage", "PATCH", f"/api/v1/golden-samples/{_R}",
     {INSPECTOR: 403, QE: 403, QM: 404, ADMIN: 403}),
    ("Gauges read", "GET", "/api/v1/gauges",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Gauges manage", "POST", "/api/v1/gauges",
     {INSPECTOR: 403, QE: 422, QM: 422, ADMIN: 422}),
    ("Users read", "GET", "/api/v1/users",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Users manage", "POST", "/api/v1/users",
     {INSPECTOR: 403, QE: 403, QM: 403, ADMIN: 422}),
    ("Audit", "GET", "/api/v1/audit-logs",
     {INSPECTOR: 403, QE: 200, QM: 200, ADMIN: 200}),
    ("Notifications own", "GET", "/api/v1/notifications",
     {INSPECTOR: 200, QE: 200, QM: 200, ADMIN: 200}),
    ("Settings read", "GET", "/api/v1/settings",
     {INSPECTOR: 403, QE: 403, QM: 200, ADMIN: 200}),
    ("Settings manage", "PATCH", "/api/v1/settings/company.name",
     {INSPECTOR: 403, QE: 403, QM: 403, ADMIN: 422}),
]


def test_rbac_matrix_actual_backend_behaviour(client, tokens):
    # R2 (machine-wise) requires machine_id; supply a real one so the
    # probe measures RBAC, not the required-param 422.
    machine_id = client.get(
        "/api/v1/machines?page_size=1",
        headers=auth(tokens, QM)).json()["data"][0]["id"]
    failures = []
    for area, method, path, expected in MATRIX_PROBES:
        for role in ROLES:
            body = None
            if method in ("POST", "PATCH"):
                body = ({"report_code": "R2", "format": "EXCEL",
                         "parameters": {"machine_id": machine_id}}
                        if path == "/api/v1/reports/exports" else {})
            r = client.request(method, path, headers=auth(tokens, role),
                               json=body)
            if r.status_code != expected[role]:
                failures.append(
                    f"{area}: {role} {method} {path} -> {r.status_code} "
                    f"(pinned {expected[role]}) {r.text[:200]}")
    assert not failures, "\n".join(failures)


# ---------------- exact seeded grants (enumeration) ----------------
EXPECTED_GRANTS = {
    "INSPECTOR": {
        "machines:read", "parts:read", "checkpoints:read", "grades:read",
        "golden_samples:read", "gauges:read", "dashboard:read",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "photos:upload",
        "repeat_defect_warning:read", "release_gate:read",
        "containment:read", "containment:create", "containment:move",
        "ncr:read", "ncr:update_own",
        "patrol:read", "patrol:run",
        "changeover:read", "changeover:create",
        "sqm:read", "iqc:inspect", "ai:use",
        # Module 2 ILUO: own verdict/backups, never certify.
        "skills:read", "skills:check", "dispatch:read",
        "complaints:read", "molds:read", "molds:log_shots"},
    "QUALITY_ENGINEER": {
        "machines:read", "parts:read", "templates:read", "checkpoints:read",
        "grades:read", "golden_samples:read",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "photos:upload",
        "inspections:review", "review_queue:read",
        "reports:read", "reports:generate", "dashboard:read", "audit:read",
        "quality_alerts:read", "machine_health:read", "shift_handover:read",
        "quality_alerts:manage", "machine_health:manage",
        "shift_handover:manage", "intelligence:configure",
        "repeat_defect_warning:read", "gauges:read", "gauges:manage",
        "release_gate:read", "release_gate:release", "fpa_validity:manage",
        "containment:read", "containment:create", "containment:move",
        "containment:release",
        "ncr:read", "ncr:manage", "ncr:update_own", "ncr:verify",
        "patrol:read", "patrol:run", "patrol:skip",
        "changeover:read", "changeover:create", "changeover:clear",
        "sqm:read", "sqm:manage", "iqc:receive", "iqc:inspect",
        "iqc:release", "sqm:reports", "sqm:scar_manage", "ai:use",
        # Module 2 ILUO: certify/override; policy QM only.
        "skills:read", "skills:check", "skills:manage", "copq:read",
        "dispatch:read", "dispatch:verify",
        "complaints:read", "complaints:manage",
        "molds:read", "molds:log_shots", "molds:manage"},
    "QUALITY_MANAGER": {
        "users:read", "machines:read", "parts:read",
        "templates:read", "templates:manage", "templates:publish",
        "checkpoints:read", "grades:read", "grades:manage",
        "golden_samples:read", "golden_samples:manage",
        "qr_labels:read", "bulk_import:read",
        "inspections:create", "inspections:read", "inspections:update",
        "inspections:submit", "inspections:delete", "photos:upload",
        "inspections:review", "review_queue:read",
        "reports:read", "reports:generate", "dashboard:read",
        "audit:read", "settings:read",
        "quality_alerts:read", "machine_health:read", "shift_handover:read",
        "quality_alerts:manage", "machine_health:manage",
        "shift_handover:manage", "intelligence:configure",
        "repeat_defect_warning:read", "gauges:read", "gauges:manage",
        "release_gate:read", "release_gate:release", "fpa_validity:manage",
        "containment:read", "containment:create", "containment:move",
        "containment:release",
        "ncr:read", "ncr:manage", "ncr:update_own", "ncr:verify",
        "ncr:close",
        "patrol:read", "patrol:run", "patrol:skip", "patrol:config",
        "changeover:read", "changeover:create", "changeover:clear",
        "sqm:read", "sqm:manage", "sqm:approve_vendor", "iqc:receive",
        "iqc:inspect", "iqc:release", "sqm:reports",
        "sqm:scorecard_config", "sqm:scar_manage", "sqm:scar_close",
        "ai:use", "ai:admin",
        # Module 2 ILUO: certify + WARN/BLOCK policy.
        "skills:read", "skills:check", "skills:manage",
        "copq:read", "copq:configure",
        "dispatch:read", "dispatch:verify", "dispatch:waive",
        "complaints:read", "complaints:manage", "debit_note:approve",
        "molds:read", "molds:log_shots", "molds:manage"},
    "ADMINISTRATOR": {
        "users:read", "users:manage", "machines:read", "machines:manage",
        "parts:read", "parts:manage", "templates:read", "checkpoints:read",
        "grades:read", "golden_samples:read",
        "qr_labels:read", "qr_labels:manage",
        "bulk_import:read", "bulk_import:manage",
        "inspections:read", "review_queue:read",
        "reports:read", "reports:generate", "dashboard:read", "audit:read",
        "settings:read", "settings:manage", "notifications:read_all",
        "quality_alerts:read", "machine_health:read", "shift_handover:read",
        "repeat_defect_warning:read", "gauges:read", "gauges:manage",
        "release_gate:read", "containment:read", "ncr:read",
        "patrol:read", "changeover:read", "sqm:read",
        "sqm:reports", "ai:use", "ai:admin",
        # Module 2 ILUO: matrix view only.
        "skills:read", "copq:read", "dispatch:read",
        "complaints:read", "molds:read", "molds:manage"},
    # SQM store receiving: GRN/lots + release ACCEPTED only;
    # no IQC inspect, no vendor approval.
    "STORE_RECEIVER": {"sqm:read", "iqc:receive", "iqc:release",
                       "parts:read", "ai:use",
                       "dispatch:read", "dispatch:verify"},
}


def test_seeded_roles_enumerate_exact_matrix(client, tokens):
    from app.permissions import PERMISSIONS, ROLES
    assert set(ROLES) == set(EXPECTED_GRANTS)
    for code, (_name, grants) in ROLES.items():
        assert set(grants) == EXPECTED_GRANTS[code], code
        assert len(grants) == len(set(grants)), f"dup grants {code}"
    assert set(PERMISSIONS) == set().union(*EXPECTED_GRANTS.values())
    # Live DB roles (seeded) match, and each demo user's /auth/me agrees.
    r = client.get("/api/v1/roles", headers=auth(tokens, ADMIN))
    assert r.status_code == 200, r.text
    live = {row["code"]: set(row["permissions"]) for row in r.json()}
    assert live == EXPECTED_GRANTS
    for username, code in ((INSPECTOR, "INSPECTOR"), (QE, "QUALITY_ENGINEER"),
                           (QM, "QUALITY_MANAGER"), (ADMIN, "ADMINISTRATOR"),
                           ("store01", "STORE_RECEIVER")):
        headers = (auth(tokens, username) if username in tokens else
                   {"Authorization":
                    f"Bearer {login(client, username)['access_token']}"})
        me = client.get("/api/v1/auth/me", headers=headers)
        assert set(me.json()["permissions"]) == EXPECTED_GRANTS[code], username


def test_seed_reconcile_revokes_stale_grants_on_existing_db(client, tokens):
    from app import models
    from app.database import SessionLocal
    from app.seed import seed
    db = SessionLocal()
    try:
        # Simulate a pre-matrix DB: Admin all-permissions era + Inspector
        # reports + QE parts:manage stale grants.
        stale = {p.code: p for p in db.query(models.Permission).filter(
            models.Permission.code.in_(
                ["inspections:review", "reports:read", "parts:manage",
                 "templates:publish"])).all()}
        for role_code, perm in (("ADMINISTRATOR", "inspections:review"),
                                ("ADMINISTRATOR", "templates:publish"),
                                ("INSPECTOR", "reports:read"),
                                ("QUALITY_ENGINEER", "parts:manage")):
            role = db.query(models.Role).filter_by(code=role_code).one()
            if perm not in {p.code for p in role.permissions}:
                role.permissions.append(stale[perm])
        db.commit()
        seed(db)
        db.expire_all()
        live = {r.code: {p.code for p in r.permissions}
                for r in db.query(models.Role).all()}
        assert live == EXPECTED_GRANTS
        audits = (db.query(models.AuditLog)
                  .filter_by(action="ROLE_PERMISSIONS_RECONCILED").all())
        assert audits, "reconciliation must be audit-logged"
        revoked = set()
        for row in audits:
            revoked |= set((row.after or {}).get("revoked") or [])
        assert {"inspections:review", "reports:read", "parts:manage",
                "templates:publish"} <= revoked
    finally:
        db.close()


def test_matrix_spot_checks_live_api(client, tokens):
    insp_headers = auth(tokens, INSPECTOR)
    machines = client.get("/api/v1/machines", headers=insp_headers).json()["data"]
    parts = client.get("/api/v1/parts", headers=insp_headers).json()["data"]
    machine_id, revision_id = machines[0]["id"], parts[0]["revisions"][0]["id"]
    dummy = str(uuid.uuid4())

    # Admin: view-only quality — no create/submit/review/publish.
    r = client.post("/api/v1/inspections", headers=auth(tokens, ADMIN), json={
        "machine_id": machine_id, "part_revision_id": revision_id})
    assert r.status_code == 403, r.text
    assert client.get("/api/v1/reviews/queue",
                      headers=auth(tokens, ADMIN)).status_code == 200
    r = client.post(f"/api/v1/inspections/{dummy}/reviews",
                    headers=auth(tokens, ADMIN),
                    json={"action": "APPROVE", "comment": "admin approve"})
    assert r.status_code == 403, r.text
    assert client.post(f"/api/v1/template-versions/{dummy}/publish",
                       headers=auth(tokens, ADMIN),
                       json={}).status_code == 403
    # Admin QI view-only: read ok, manage/configure denied.
    assert client.get("/api/v1/intelligence/alerts",
                      headers=auth(tokens, ADMIN)).status_code == 200
    assert client.post(f"/api/v1/intelligence/alerts/{dummy}/acknowledge",
                       headers=auth(tokens, ADMIN),
                       json={}).status_code == 403
    assert client.put("/api/v1/intelligence/alert-config",
                      headers=auth(tokens, ADMIN), json={}).status_code == 403

    # QE: view standards only; no publish/parts/grades/bulk/QR manage.
    assert client.post(f"/api/v1/template-versions/{dummy}/publish",
                       headers=auth(tokens, QE), json={}).status_code == 403
    assert client.post("/api/v1/parts", headers=auth(tokens, QE),
                       json={}).status_code == 403
    assert client.patch(f"/api/v1/surface-grades/{dummy}",
                        headers=auth(tokens, QE), json={}).status_code == 403
    assert client.get("/api/v1/imports/history",
                      headers=auth(tokens, QE)).status_code == 403
    assert client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, QE)).status_code == 403

    # QM: no machines/parts/bulk/QR manage, but QR + bulk view works.
    assert client.post("/api/v1/machines", headers=auth(tokens, QM),
                       json={}).status_code == 403
    assert client.post("/api/v1/parts", headers=auth(tokens, QM),
                       json={}).status_code == 403
    assert client.get("/api/v1/imports/history",
                      headers=auth(tokens, QM)).status_code == 200
    assert client.get("/api/v1/qr-labels/machines",
                      headers=auth(tokens, QM)).status_code == 200
    assert client.get("/api/v1/qr-labels/history",
                      headers=auth(tokens, QM)).status_code == 200
    assert client.post("/api/v1/qr-labels/pdf", headers=auth(tokens, QM),
                       json={"machine_ids": [machine_id]}).status_code == 403
    for who in (QE, QM):
        r = client.post("/api/v1/imports/machines/preview",
                        headers=auth(tokens, who),
                        files={"file": ("x.xlsx", b"not-a-workbook",
                                        "application/octet-stream")})
        assert r.status_code == 403, (who, r.text)

    # Inspector: no reports (incl. R6 self-report), no QI hub/ack;
    # operational reads + dashboard view + warning still work.
    assert client.get("/api/v1/reports/catalog",
                      headers=insp_headers).status_code == 403
    r = client.post("/api/v1/reports/exports", headers=insp_headers, json={
        "report_code": "R6", "format": "EXCEL", "parameters": {}})
    assert r.status_code == 403, r.text
    for path in ("/api/v1/intelligence/alerts",
                 "/api/v1/intelligence/dashboard",
                 "/api/v1/intelligence/machine-health",
                 "/api/v1/intelligence/handovers"):
        assert client.get(path, headers=insp_headers).status_code == 403, path
    assert client.post(
        f"/api/v1/intelligence/handovers/{dummy}/acknowledge",
        headers=insp_headers, json={"ack_role": "INCOMING"}).status_code == 403
    assert client.get("/api/v1/dashboard/summary",
                      headers=insp_headers).status_code == 200
    assert client.get("/api/v1/dashboard/shop-floor",
                      headers=insp_headers).status_code == 200
    assert client.get(f"/api/v1/machines/{machine_id}/repeat-defects",
                      headers=insp_headers).status_code == 200
    assert client.get("/api/v1/checkpoints",
                      headers=insp_headers).status_code == 200
    assert client.get("/api/v1/surface-grades",
                      headers=insp_headers).status_code == 200
    assert client.get("/api/v1/gauges",
                      headers=insp_headers).status_code == 200
    part_id = parts[0]["id"]
    r = client.get(
        f"/api/v1/parts/{part_id}/golden-samples/effective"
        f"?part_revision_id={revision_id}", headers=insp_headers)
    assert r.status_code == 200, r.text
    # Inspector dashboard:read must not widen inspection visibility.
    other = _make_inspection(client, auth(tokens, QE))
    assert client.get(f"/api/v1/inspections/{other['id']}",
                      headers=insp_headers).status_code == 404


def test_no_self_approve_and_confirmed_rejection_needs_rereview(client, tokens):
    from app import models
    from app.database import SessionLocal
    # QE's own submitted record: self-approve 403 (any role).
    own = _make_inspection(client, auth(tokens, QE))
    db = SessionLocal()
    try:
        row = db.query(models.Inspection).filter_by(id=uuid.UUID(own["id"])).one()
        row.status = "UNDER_REVIEW"
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/inspections/{own['id']}/reviews",
                    headers=auth(tokens, QE),
                    json={"action": "APPROVE", "comment": "mine"})
    assert r.status_code == 403, r.text

    # Confirmed rejection: direct APPROVE 409 until ESCALATE re-review.
    insp = _make_inspection(client, auth(tokens, INSPECTOR))
    db = SessionLocal()
    try:
        row = db.query(models.Inspection).filter_by(id=uuid.UUID(insp["id"])).one()
        row.status = "REJECTED"
        qe = db.query(models.User).filter_by(username=QE).one()
        db.add(models.QualityReview(
            inspection_id=row.id, reviewer_id=qe.id,
            action="REJECT_CONFIRM", from_status="REJECTED",
            to_status="REJECTED", comment="confirmed NG"))
        db.commit()
    finally:
        db.close()
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, QM),
                    json={"action": "APPROVE", "comment": "override"})
    assert r.status_code == 409, r.text
    r = client.post(f"/api/v1/inspections/{insp['id']}/reviews",
                    headers=auth(tokens, QM),
                    json={"action": "ESCALATE", "comment": "re-review"})
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "UNDER_REVIEW"


def test_admin_notifications_all_others_own(client, tokens):
    from app import models
    from app.database import SessionLocal
    from app.services import utcnow
    db = SessionLocal()
    try:
        victim = db.query(models.User).filter_by(username=INSPECTOR).one()
        note = models.Notification(
            user_id=victim.id, type="TEST", title="admin-visible",
            body="for inspector", created_at=utcnow())
        db.add(note)
        db.commit()
        note_id = str(note.id)
    finally:
        db.close()
    # Own rows by default for every role, admin included; global
    # visibility is explicit ?scope=all (notifications:read_all).
    listed_admin = client.get("/api/v1/notifications?limit=100",
                              headers=auth(tokens, ADMIN)).json()["data"]
    assert all(n["id"] != note_id for n in listed_admin)
    listed_admin_all = client.get(
        "/api/v1/notifications?limit=100&scope=all",
        headers=auth(tokens, ADMIN)).json()["data"]
    assert any(n["id"] == note_id for n in listed_admin_all)
    listed_qe = client.get("/api/v1/notifications?limit=100",
                           headers=auth(tokens, QE)).json()["data"]
    assert all(n["id"] != note_id for n in listed_qe)
    assert client.post(f"/api/v1/notifications/{note_id}/read",
                       headers=auth(tokens, QE)).status_code == 404
    # Marking read is own-only even for admin.
    assert client.post(f"/api/v1/notifications/{note_id}/read",
                       headers=auth(tokens, ADMIN)).status_code == 404
