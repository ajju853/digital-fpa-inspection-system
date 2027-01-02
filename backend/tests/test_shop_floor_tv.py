"""Shop-floor TV feed: counts reconcile with DB, 29/7/5 grouping,
auth required, no personal/photo fields, NG + repeat-defect sections."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app import models
from app.gauge_service import today_ist
from app.database import SessionLocal
from app.intelligence import models as im
from tests.conftest import auth

URL = "/api/v1/dashboard/shop-floor"
PUBLIC_URL = "/api/v1/dashboard/shop-floor/public"
FORBIDDEN_KEYS = {"inspector", "inspector_id", "full_name", "username",
                  "email", "employee_id", "photo", "photos", "object_key",
                  "thumbnail_key", "remark", "barcode", "password",
                  "responsible_user_id", "acknowledged_by"}
# Public (no-login) variant additionally strips every identifier that
# could tie the board to a record/person/part, plus internal names.
PUBLIC_FORBIDDEN_KEYS = FORBIDDEN_KEYS | {
    "inspection_number", "inspection_id", "id", "gauge_name",
    "part_number", "part_id", "batch", "batch_lot", "lot", "lot_number",
    "reviewer", "reviewer_id", "created_by", "updated_by", "token",
    "secret", "audit", "remarks"}


def _walk_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


def _seed_inspection(db, machine_code, status, *, ng_checkpoint=None,
                     minutes_ago=0):
    machine = db.query(models.Machine).filter_by(code=machine_code).first()
    part = db.query(models.Part).filter_by(part_number="SF-TV-TEST").first()
    if not part:
        part = models.Part(part_number="SF-TV-TEST", name="Shop floor test part")
        db.add(part)
        db.flush()
        db.add(models.PartRevision(part_id=part.id, revision_code="A",
                                   is_current=True))
        db.flush()
    revision = db.query(models.PartRevision).filter_by(part_id=part.id).first()
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(status="PUBLISHED").first())
    inspector = db.query(models.User).filter_by(username="inspector01").first()
    now = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    insp = models.Inspection(
        inspection_number=f"SF-{uuid.uuid4().hex[:10].upper()}",
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id, template_version_id=tv.id,
        inspector_id=inspector.id, status=status,
        submitted_at=None if status == "DRAFT" else now,
        created_at=now, updated_at=now)
    db.add(insp)
    db.flush()
    if ng_checkpoint:
        cp = db.query(models.Checkpoint).filter_by(code=ng_checkpoint).first()
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cp.id, verdict="NG",
            result_value="NG", remark="must never appear on TV",
            created_at=now, updated_at=now))
    db.commit()
    return insp


def test_auth_required_and_all_roles_allowed(client, tokens):
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer junk"}
                      ).status_code == 401
    for name in ("admin", "inspector01", "qe01", "qm01"):
        r = client.get(URL, headers=auth(tokens, name))
        assert r.status_code == 200, (name, r.text)


def test_area_grouping_29_7_5_and_counts_reconcile(client, tokens):
    db = SessionLocal()
    try:
        # Seed a known latest status on one machine per area (+ draft).
        _seed_inspection(db, "MLD-01", "APPROVED", minutes_ago=5)
        _seed_inspection(db, "ASM-01", "REJECTED", ng_checkpoint="CP-03",
                         minutes_ago=4)
        _seed_inspection(db, "FWL-01", "UNDER_REVIEW", minutes_ago=3)
        _seed_inspection(db, "MLD-02", "DRAFT", minutes_ago=2)
        _seed_inspection(db, "MLD-03", "PENDING", minutes_ago=1)

        payload = client.get(URL, headers=auth(tokens, "qe01")).json()

        assert payload["machine_total"] == 41
        by_area = {a["area_code"]: a for a in payload["areas"]}
        assert by_area["MOULDING"]["machine_total"] == 29
        assert by_area["ASSEMBLY_ONLINE"]["machine_total"] == 7
        assert by_area["FIREWALL"]["machine_total"] == 5
        assert sum(a["machine_total"] for a in payload["areas"]) == 41

        # Machine counts sum to total, globally and per area.
        assert sum(payload["machine_status_counts"].values()) == 41
        for area in payload["areas"]:
            assert (sum(area["machine_status_counts"].values())
                    == area["machine_total"] == len(area["machines"]))
        for bucket in ("APPROVED", "REJECTED", "PENDING", "UNDER_REVIEW",
                       "UNDER_INSPECTION"):
            assert payload["machine_status_counts"][bucket] >= 1, bucket
            assert payload["machine_status_counts"][bucket] == sum(
                a["machine_status_counts"][bucket] for a in payload["areas"])

        # Seeded machines show their latest status.
        machines = {m["machine_code"]: m for a in payload["areas"]
                    for m in a["machines"]}
        assert machines["MLD-01"]["display_status"] == "APPROVED"
        assert machines["ASM-01"]["display_status"] == "REJECTED"
        assert machines["FWL-01"]["display_status"] == "UNDER_REVIEW"
        assert machines["MLD-02"]["display_status"] == "UNDER_INSPECTION"
        assert machines["MLD-03"]["display_status"] == "PENDING"
        assert "MLD-02" in {m["machine_code"] for m in
                            payload["machines_under_inspection"]}

        # Inspection counts reconcile with a direct DB count.
        direct = dict(db.query(models.Inspection.status, func.count())
                      .group_by(models.Inspection.status).all())
        for status in models.INSPECTION_STATUSES:
            assert payload["inspection_status_counts"][status] == \
                direct.get(status, 0)
        assert payload["inspection_total"] == sum(direct.values())
        assert payload["server_timestamp"]
    finally:
        db.close()


def test_recent_ng_and_no_personal_or_photo_fields(client, tokens):
    payload = client.get(URL, headers=auth(tokens, "qm01")).json()
    ng = [r for r in payload["recent_ng_checkpoints"]
          if r["machine_code"] == "ASM-01" and r["checkpoint_code"] == "CP-03"]
    assert ng, payload["recent_ng_checkpoints"]
    assert not (set(_walk_keys(payload)) & FORBIDDEN_KEYS)
    assert "must never appear on TV" not in str(payload)
    assert "Demo Inspector" not in str(payload)


def test_repeat_defect_section_from_open_alerts(client, tokens):
    db = SessionLocal()
    try:
        machine = db.query(models.Machine).filter_by(code="ASM-01").first()
        cp = db.query(models.Checkpoint).filter_by(code="CP-03").first()
        pattern = (db.query(im.DefectPattern)
                   .filter_by(pattern_key="sf-tv-test-pattern").first())
        if not pattern:
            pattern = im.DefectPattern(
                pattern_key="sf-tv-test-pattern", scope="MACHINE",
                machine_id=machine.id, area_id=machine.area_id,
                checkpoint_id=cp.id, status="ACTIVE", total_ng_count=3)
            db.add(pattern)
            db.flush()
            now = datetime.now(timezone.utc)
            db.add(im.RepeatDefectAlert(
                pattern_id=pattern.id, open_pattern_key="sf-tv-test-pattern",
                scope="MACHINE", machine_id=machine.id,
                area_id=machine.area_id, checkpoint_id=cp.id,
                status="OPEN", repeat_count=3, threshold_count=3,
                window_hours=24, window_start=now - timedelta(hours=24),
                window_end=now, config_version=1))
            db.commit()

        payload = client.get(URL, headers=auth(tokens, "qe01")).json()
        rows = [r for r in payload["repeat_defect_machines"]
                if r["machine_code"] == "ASM-01"]
        assert rows and rows[0]["open_alerts"] >= 1
        assert rows[0]["repeat_ng_count"] >= 3
        machines = {m["machine_code"]: m for a in payload["areas"]
                    for m in a["machines"]}
        assert machines["ASM-01"]["open_repeat_defect_alerts"] >= 1
    finally:
        db.close()


def test_gauge_and_change_sections(client, tokens):
    """Integrated with parallel gauge/change-trigger features when present;
    otherwise sections must degrade to available=False, never fabricate."""
    import pytest
    try:
        from app.fpa_trigger_models import FpaRequirement, ProductionChangeEvent
        from app.gauge_models import Gauge
    except Exception:
        payload = client.get(URL, headers=auth(tokens, "admin")).json()
        for key in ("expired_gauge_alerts", "pending_change_triggered_fpa"):
            assert payload[key]["available"] is False
            assert payload[key]["items"] == []
        pytest.skip("gauge/change-trigger modules absent")

    from datetime import date, timedelta as td
    db = SessionLocal()
    try:
        if not db.query(Gauge).filter_by(code="SF-TV-GAUGE-1").first():
            db.add(Gauge(code="SF-TV-GAUGE-1", name="TV test gauge",
                         gauge_type="VERNIER", is_active=True,
                         calibration_due_date=today_ist() - td(days=10)))
        machine = db.query(models.Machine).filter_by(code="MLD-01").first()
        inspector = db.query(models.User).filter_by(
            username="inspector01").first()
        event = (db.query(ProductionChangeEvent)
                 .filter_by(client_event_id="sf-tv-event-1").first())
        if not event:
            event = ProductionChangeEvent(
                client_event_id="sf-tv-event-1", machine_id=machine.id,
                area_id=machine.area_id, change_types=["MOULD_CHANGE"],
                changed_by=inspector.id,
                occurred_at=datetime.now(timezone.utc), fpa_required=True)
            db.add(event)
            db.flush()
            db.add(FpaRequirement(change_event_id=event.id,
                                  machine_id=machine.id,
                                  area_id=machine.area_id, status="PENDING",
                                  reasons=["MOULD_CHANGE"]))
        db.commit()
    finally:
        db.close()

    payload = client.get(URL, headers=auth(tokens, "admin")).json()
    gauges = payload["expired_gauge_alerts"]
    assert gauges["available"] is True
    mine = [g for g in gauges["items"] if g["gauge_code"] == "SF-TV-GAUGE-1"]
    assert mine and mine[0]["days_overdue"] == 10
    assert gauges["count"] == len(gauges["items"])
    pending = payload["pending_change_triggered_fpa"]
    assert pending["available"] is True
    assert any(i["machine_code"] == "MLD-01" and i["status"] == "PENDING"
               for i in pending["items"])
    assert pending["count"] == len(pending["items"])
    assert not (set(_walk_keys(payload)) & FORBIDDEN_KEYS)


def test_seed_heals_canonical_machine_wrong_area(client, tokens):
    """FWL-01 under Moulding (30/7/4) must heal back to Firewall on
    seed/startup so area counts return to canonical 29/7/5."""
    from app.seed import seed
    db = SessionLocal()
    try:
        moulding = db.query(models.ProductionArea).filter_by(
            code="MOULDING").first()
        fwl01 = db.query(models.Machine).filter_by(code="FWL-01").first()
        fwl01.area_id = moulding.id
        db.commit()
        seed(db)
        db.commit()
        db.refresh(fwl01)
        firewall = db.query(models.ProductionArea).filter_by(
            code="FIREWALL").first()
        assert fwl01.area_id == firewall.id
        payload = client.get(URL, headers=auth(tokens, "admin")).json()
        by_area = {a["area_code"]: a["machine_total"]
                   for a in payload["areas"]}
        assert by_area == {"MOULDING": 29, "ASSEMBLY_ONLINE": 7,
                           "FIREWALL": 5}
    finally:
        db.close()


def test_first_pass_is_dashboard_formula_not_decided_machines(client, tokens):
    """TV first-pass = approved without APPROVE review / submitted
    (dashboard formula), plant + per zone. Regression: UI derived it
    from latest-machine APPROVED/(APPROVED+REJECTED) — 50% on a DB
    whose true first-pass was 0/6."""
    def snapshot():
        payload = client.get(URL, headers=auth(tokens, "qm01")).json()
        return payload, {a["area_code"]: a["first_pass"]
                         for a in payload["areas"]}

    before, zones_before = snapshot()
    db = SessionLocal()
    try:
        auto = _seed_inspection(db, "MLD-05", "APPROVED", minutes_ago=1)
        reviewed = _seed_inspection(db, "ASM-05", "APPROVED", minutes_ago=1)
        qe = db.query(models.User).filter_by(username="qe01").first()
        db.add(models.QualityReview(
            inspection_id=reviewed.id, reviewer_id=qe.id, action="APPROVE",
            from_status="UNDER_REVIEW", to_status="APPROVED"))
        _seed_inspection(db, "FWL-05", "REJECTED", minutes_ago=1)
        _seed_inspection(db, "MLD-06", "DRAFT", minutes_ago=1)
        db.commit()
        assert auto.id != reviewed.id
    finally:
        db.close()
    after, zones_after = snapshot()
    # Plant: +3 submitted (draft excluded), +1 first-pass (review-
    # approved excluded).
    assert (after["first_pass"]["submitted_count"]
            - before["first_pass"]["submitted_count"]) == 3
    assert (after["first_pass"]["first_pass_approved"]
            - before["first_pass"]["first_pass_approved"]) == 1
    # Zones: Moulding +1/+1, Assembly +1 submitted/+0, Firewall +1/+0.
    for code, d_sub, d_fp in (("MOULDING", 1, 1),
                              ("ASSEMBLY_ONLINE", 1, 0),
                              ("FIREWALL", 1, 0)):
        assert (zones_after[code]["submitted_count"]
                - zones_before[code]["submitted_count"]) == d_sub, code
        assert (zones_after[code]["first_pass_approved"]
                - zones_before[code]["first_pass_approved"]) == d_fp, code
    # Rate arithmetic + zone sums reconcile with plant.
    fp = after["first_pass"]
    assert fp["first_pass_rate"] == round(
        fp["first_pass_approved"] / fp["submitted_count"], 4)
    assert sum(z["submitted_count"] for z in zones_after.values()) == \
        fp["submitted_count"]
    assert sum(z["first_pass_approved"] for z in zones_after.values()) == \
        fp["first_pass_approved"]


# ============================================================ public TV
# Ajju explicit: Factory TV wallboard bina login. Public variant must
# be provably PII/identifier-free while the authenticated feed and
# every other dashboard endpoint stay exactly as locked as before.

def test_public_tv_no_login_200_and_41_machines_29_7_5(client):
    r = client.get(PUBLIC_URL)  # no Authorization header at all
    assert r.status_code == 200, r.text
    assert "public" in r.headers.get("cache-control", "")
    payload = r.json()
    assert payload["machine_total"] == 41
    by_area = {a["area_code"]: a["machine_total"]
               for a in payload["areas"]}
    assert by_area == {"MOULDING": 29, "ASSEMBLY_ONLINE": 7,
                       "FIREWALL": 5}
    assert sum(payload["machine_status_counts"].values()) == 41
    for area in payload["areas"]:
        assert len(area["machines"]) == area["machine_total"]
        assert (sum(area["machine_status_counts"].values())
                == area["machine_total"])
        for m in area["machines"]:
            assert m["machine_code"] and m["display_status"]
    assert payload["server_timestamp"]
    assert payload["first_pass"]["submitted_count"] >= 0
    # A junk/expired token on a shared TV must not break the board:
    # the public route ignores Authorization entirely (never 401).
    r2 = client.get(PUBLIC_URL,
                    headers={"Authorization": "Bearer junk"})
    assert r2.status_code == 200, r2.text


def test_public_tv_no_pii_or_identifiers_recursively(client, tokens):
    db = SessionLocal()
    try:
        # Ensure identifier-bearing rows exist in every section the
        # public variant strips (latest, under-inspection, recent NG).
        _seed_inspection(db, "MLD-04", "DRAFT", minutes_ago=1)
        ng = _seed_inspection(db, "ASM-02", "REJECTED",
                              ng_checkpoint="CP-05", minutes_ago=1)
        ng_number = ng.inspection_number
    finally:
        db.close()

    payload = client.get(PUBLIC_URL).json()
    keys = set(_walk_keys(payload))
    assert not (keys & PUBLIC_FORBIDDEN_KEYS), keys & PUBLIC_FORBIDDEN_KEYS
    blob = str(payload)
    assert ng_number not in blob
    assert "must never appear on TV" not in blob
    for name in ("Demo Inspector", "inspector01", "qe01", "qm01",
                 "SF-TV-TEST"):  # people + part number never leak
        assert name not in blob, name
    # Internal table names stripped; shape kept for the web client.
    assert payload["expired_gauge_alerts"]["source_tables"] == []
    assert payload["pending_change_triggered_fpa"]["source_tables"] == []
    # Stripping is real: authenticated payload DOES carry the number.
    auth_payload = client.get(URL, headers=auth(tokens, "qe01")).json()
    assert "inspection_number" in set(_walk_keys(auth_payload))


def test_public_tv_does_not_unlock_other_dashboard_endpoints(client):
    for path in (URL, "/api/v1/dashboard/summary",
                 "/api/v1/dashboard/ng-pareto",
                 "/api/v1/dashboard/aging"):
        assert client.get(path).status_code == 401, path
        assert client.get(
            path, headers={"Authorization": "Bearer junk"}
        ).status_code == 401, path
