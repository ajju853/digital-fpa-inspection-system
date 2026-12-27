"""E2E flow 1: Inspector happy path on the realistic synthetic DEMO
dataset (labelled DEMO, never company data).

Seed demo dataset -> Inspector login -> area -> machine QR validate ->
part -> 3 barcodes + barcode photos -> 20 checkpoints OK -> grade ->
submit -> verify status/notifications.

Regressions pinned here (both found by running this flow):
1. After the demo seed, a live inspector inspection resolved to the
   GLOBAL-FPA disabled [QE TO CONFIGURE] placeholders (unspecified
   tie-break between two global templates), so 20xOK + grade A could
   never reach APPROVED — always UNDER_REVIEW/RULES_NOT_CONFIGURED,
   unlike the seeded demo inspections. DEMO-FPA must win its tier
   outside production and never be eligible in production.
2. Re-running the base seed after seed.demo added a second
   is_current revision ("Rev A") to DEMO-PN-0001..0005 next to the
   demo seed's "A", breaking the one-current-revision invariant.
"""
import os
import uuid

from tests.conftest import attach_barcode_photos


def _login(client, username, password):
    r = client.post("/api/v1/auth/login",
                    json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def test_inspector_happy_path_on_demo_dataset(client):
    from app.database import SessionLocal
    from app.seed import seed as base_seed
    from seed.demo import DEMO_PASSWORD, generate

    # --- Seed realistic synthetic DEMO dataset (never company data) ---
    db = SessionLocal()
    try:
        summary = generate(db, target_inspections=60,
                           storage_dir=os.environ["STORAGE_DIR"])
        # Server-restart order that used to duplicate current revisions:
        # base seed (demo users on) running after the demo seed.
        base_seed(db)
    finally:
        db.close()
    assert summary["machines"] == 41
    assert summary["parts"] == 100
    assert summary["users"] == {"INSPECTOR": 20, "QUALITY_ENGINEER": 6,
                                "QUALITY_MANAGER": 3, "ADMINISTRATOR": 2}
    assert sum(summary["status_counts_created"].values()) == \
        summary["created"] >= 60

    # --- Inspector login (seeded DEMO inspector) ---
    body = _login(client, "demo.insp01", DEMO_PASSWORD)
    assert body["user"]["roles"] == ["INSPECTOR"]
    assert "(DEMO)" in body["user"]["full_name"]
    assert body["user"]["must_change_password"] is False
    h = {"Authorization": f"Bearer {body['access_token']}"}

    # --- Area selection: 29 Moulding / 7 Assembly / 5 Firewall ---
    areas = client.get("/api/v1/production-areas", headers=h)
    assert areas.status_code == 200, areas.text
    counts = {a["code"]: a["machine_count"] for a in areas.json()}
    assert counts == {"MOULDING": 29, "ASSEMBLY_ONLINE": 7, "FIREWALL": 5}
    moulding = next(a for a in areas.json() if a["code"] == "MOULDING")

    machines = client.get(
        f"/api/v1/machines?area_id={moulding['id']}&limit=100", headers=h)
    assert machines.status_code == 200, machines.text
    assert machines.json()["total"] == 29
    machine = next(m for m in machines.json()["data"] if m["code"] == "MLD-01")
    # SEC-FPA-021: inspectors no longer receive the QR payload in list
    # responses; the payload comes from the printed label (DB here).
    assert machine["qr_payload"] is None
    from app import models
    from app.security import qr_payload as _qr_payload
    db = SessionLocal()
    try:
        _qr = db.query(models.MachineQrCode).filter_by(
            machine_id=uuid.UUID(machine["id"]), status="ACTIVE").first()
        label_payload = _qr_payload(_qr.payload_token)
    finally:
        db.close()

    # --- Machine QR validate ---
    qr = client.post("/api/v1/machines/qr/validate", headers=h,
                     json={"qr_payload": label_payload})
    assert qr.status_code == 200, qr.text
    assert qr.json()["machine"]["code"] == "MLD-01"
    assert qr.json()["machine"]["area"]["code"] == "MOULDING"
    applicable_tv = qr.json()["applicable_template"]["template_version_id"]

    # --- Part selection: DEMO part, exactly one current revision ---
    parts = client.get("/api/v1/parts?q=DEMO-PN-0001", headers=h)
    assert parts.status_code == 200, parts.text
    part = next(p for p in parts.json()["data"]
                if p["part_number"] == "DEMO-PN-0001")
    assert "(DEMO)" in part["name"] or "DEMO" in part["name"]
    current = [r for r in part["revisions"] if r["is_current"]]
    assert len(current) == 1, part["revisions"]

    # --- Create draft: 20 enabled+required DEMO checkpoints ---
    insp = client.post("/api/v1/inspections", headers=h, json={
        "machine_id": machine["id"],
        "part_revision_id": current[0]["id"],
        "batch_lot": "DEMO-LOT-FLOW1"})
    assert insp.status_code == 201, insp.text
    insp = insp.json()
    assert insp["status"] == "DRAFT"
    assert insp["area_id"] == moulding["id"]
    # QR-validate preview and created draft use the same template, and
    # it is the DEMO template (regression 1), not disabled placeholders.
    assert insp["template_version_id"] == applicable_tv
    cps = insp["checkpoints"]
    assert len(cps) == 20
    assert all(c["is_enabled"] and c["is_required"] for c in cps), cps
    assert all("DEMO" in c["label"] and "UNAPPROVED" in c["label"]
               for c in cps), [c["label"] for c in cps]
    version = insp["version"]

    # --- 3 barcodes ---
    uniq = uuid.uuid4().hex[:8].upper()
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes", headers=h,
                   json={"barcodes": [
                       {"barcode_type": "INTERNAL",
                        "value": f"DEMO-FLOW1-INT-{uniq}"},
                       {"barcode_type": "EXTERNAL",
                        "value": f"DEMO-FLOW1-EXT-{uniq}"},
                       {"barcode_type": "BIN_CARD",
                        "value": f"DEMO-FLOW1-BIN-{uniq}"}],
                       "expected_version": version})
    assert r.status_code == 200, r.text
    assert len(r.json()["barcodes"]) == 3
    assert all(b["validation_status"] == "VALID"
               for b in r.json()["barcodes"])
    version = r.json()["version"]

    # --- Barcode photos (mandatory evidence, all READY) ---
    attach_barcode_photos(client, h, insp["id"])

    # --- 20 checkpoints OK ---
    r = client.put(f"/api/v1/inspections/{insp['id']}/checkpoints",
                   headers=h,
                   json={"results": [{"checkpoint_id": c["checkpoint_id"],
                                      "result_value": "OK"} for c in cps],
                         "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]

    # --- Surface grade A ---
    grades = client.get("/api/v1/surface-grades", headers=h)
    assert grades.status_code == 200, grades.text
    grade_a = next(g["id"] for g in grades.json() if g["code"] == "A")
    r = client.patch(f"/api/v1/inspections/{insp['id']}", headers=h,
                     json={"surface_grade_id": grade_a,
                           "expected_version": version})
    assert r.status_code == 200, r.text
    version = r.json()["version"]

    unread_before = client.get("/api/v1/notifications/unread-count",
                               headers=h).json()["unread_count"]

    # --- Submit: backend-calculated APPROVED on the DEMO rules ---
    submitted = client.post(
        f"/api/v1/inspections/{insp['id']}/submit",
        headers={**h, "Idempotency-Key": f"flow1-{uniq}"},
        json={"expected_version": version})
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "APPROVED", submitted.json()
    number = submitted.json()["inspection_number"]
    assert number.startswith("FPA-")

    # --- Verify persisted detail ---
    detail = client.get(f"/api/v1/inspections/{insp['id']}", headers=h)
    assert detail.status_code == 200, detail.text
    detail = detail.json()
    assert detail["status"] == "APPROVED"
    assert detail["inspection_number"] == number
    assert len(detail["checkpoints"]) == 20
    assert all(c["result_value"] == "OK" for c in detail["checkpoints"])
    assert len(detail["barcodes"]) == 3
    photos = {p["photo_type"]: p["upload_status"] for p in detail["photos"]}
    assert photos == {"BARCODE_INTERNAL": "READY",
                      "BARCODE_EXTERNAL": "READY",
                      "BARCODE_BIN_CARD": "READY"}

    # --- Notifications: inspector notified, unread +1, mark-read works;
    # an APPROVED submission does not page Quality Engineers ---
    notif = client.get("/api/v1/notifications?limit=100", headers=h)
    assert notif.status_code == 200, notif.text
    mine = [n for n in notif.json()["data"]
            if n["entity_id"] == insp["id"]
            and n["type"] == "INSPECTION_SUBMITTED"]
    assert len(mine) == 1, notif.json()["data"]
    assert number in mine[0]["title"]
    assert "APPROVED" in mine[0]["body"]
    unread_after = client.get("/api/v1/notifications/unread-count",
                              headers=h).json()["unread_count"]
    assert unread_after == unread_before + 1
    read = client.post(f"/api/v1/notifications/{mine[0]['id']}/read",
                       headers=h)
    assert read.status_code == 200, read.text
    assert client.get("/api/v1/notifications/unread-count",
                      headers=h).json()["unread_count"] == unread_before

    from seed.demo import DEMO_PASSWORD as _pw
    qe = _login(client, "demo.qe01", _pw)
    qe_h = {"Authorization": f"Bearer {qe['access_token']}"}
    qe_notif = client.get("/api/v1/notifications?limit=100", headers=qe_h)
    assert qe_notif.status_code == 200, qe_notif.text
    assert not any(n["entity_id"] == insp["id"]
                   for n in qe_notif.json()["data"])


def test_demo_template_never_resolves_in_production(client, monkeypatch):
    """Regression 1 (safety half): DEMO-FPA is ineligible in production
    even though it wins its tier in the demo environment."""
    from app import models
    from app.database import SessionLocal
    from app.serializers import resolve_template_version

    db = SessionLocal()
    try:
        machine = db.query(models.Machine).filter_by(code="MLD-01").first()
        tv = resolve_template_version(db, machine)
        assert tv is not None
        assert tv.template.code == "DEMO-FPA"
        monkeypatch.setenv("APP_ENV", "production")
        tv_prod = resolve_template_version(db, machine)
        assert tv_prod is None or tv_prod.template.code != "DEMO-FPA"
    finally:
        db.close()
