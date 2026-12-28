"""E2E area 8/10: advanced features cross-feature journeys + edge cases.

Covers i18n en/hi/mr + voice remarks, gauge calibration expiry boundary
and identity, golden-sample overlay/approve identity, change-trigger
FPA fulfilment rules, shop-floor TV (41 machines) integrity, and the
repeat-defect warning staying non-blocking in a full journey.
Synthetic data in the isolated test DB only.
"""
import io
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import PNG_1PX, auth

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _suffix():
    return uuid.uuid4().hex[:8].upper()


def _machine_part(db, tag):
    from app import models
    suffix = uuid.uuid4().hex[:8]
    area = db.query(models.ProductionArea).filter_by(code="FIREWALL").first()
    machine = models.Machine(area_id=area.id, code=f"ADV-{tag}-{suffix}",
                             name=f"ADV test machine {tag}")
    db.add(machine)
    part = models.Part(part_number=f"ADV-PART-{tag}-{suffix}",
                       name="ADV synthetic test part")
    db.add(part)
    db.flush()
    revision = models.PartRevision(part_id=part.id, revision_code="A",
                                   is_current=True)
    db.add(revision)
    db.flush()
    return machine, part, revision


def _seed_inspection(db, machine, revision, *, status, submitted_at,
                     ng_codes=()):
    from app import models
    tv = (db.query(models.InspectionTemplateVersion)
          .filter_by(status="PUBLISHED").first())
    inspector = db.query(models.User).filter_by(
        username="inspector01").first()
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id, template_version_id=tv.id,
        inspector_id=inspector.id, status=status,
        submitted_at=submitted_at,
        inspection_number=f"ADV-{uuid.uuid4().hex[:10]}")
    db.add(insp)
    db.flush()
    for code in ng_codes:
        cp = db.query(models.Checkpoint).filter_by(code=code).first()
        db.add(models.InspectionCheckpoint(
            inspection_id=insp.id, checkpoint_id=cp.id, verdict="NG",
            result_value="NG", remark="synthetic repeat NG",
            snapshot={"is_enabled": True, "label": f"Checkpoint {code}"}))
    db.flush()
    return insp


def _post_change(client, tokens, machine_id, part_id=None, **overrides):
    body = {"client_event_id": f"adv-evt-{uuid.uuid4().hex}",
            "machine_id": str(machine_id), "change_types": ["MOULD"],
            "previous_mould": "MOULD-A", "new_mould": "MOULD-B",
            "reason": "planned mould change"}
    if part_id:
        body["part_id"] = str(part_id)
    body.update(overrides)
    return client.post("/api/v1/production-changes",
                       headers=auth(tokens, "inspector01"), json=body), body


def _make_gauge(client, tokens, *, code=None, serial=None, due_offset=180):
    from app.gauge_service import today_ist
    suffix = _suffix()
    today = today_ist()
    body = {
        "code": code or f"ADV-G-{suffix}", "name": f"Gauge {suffix}",
        "gauge_type": "Micrometer",
        "serial_number": serial or f"ADV-SN-{suffix}",
        "range_min": 0, "range_max": 25, "range_unit": "mm",
        "resolution": 0.001, "resolution_unit": "mm", "is_active": True,
        "certificate_number": f"ADV-CERT-{suffix}",
        "last_calibration_date": (today - timedelta(days=30)).isoformat(),
        "calibration_due_date": (today + timedelta(days=due_offset)).isoformat(),
        "calibrated_by": "Test Calibration Lab",
    }
    return client.post("/api/v1/gauges", headers=auth(tokens, "qm01"),
                       json=body)


# ---------------- shop-floor TV: 41 machines, deleted excluded ---------
def test_tv_soft_deleted_machine_not_counted_or_shown(client, tokens):
    before = client.get("/api/v1/dashboard/shop-floor",
                        headers=auth(tokens, "qe01")).json()
    # Pristine seed at module start: 41 machines grouped 29/7/5.
    assert before["machine_total"] == 41
    assert {a["area_code"]: a["machine_total"]
            for a in before["areas"]} == {
                "MOULDING": 29, "ASSEMBLY_ONLINE": 7, "FIREWALL": 5}
    victim = before["areas"][0]["machines"][0]["machine_code"]

    db = _db()
    try:
        from app import models
        machine = db.query(models.Machine).filter_by(code=victim).first()
        machine.deleted_at = NOW()
        machine.is_active = False
        db.commit()
    finally:
        db.close()

    after = client.get("/api/v1/dashboard/shop-floor",
                       headers=auth(tokens, "qe01")).json()
    codes = [m["machine_code"] for a in after["areas"]
             for m in a["machines"]]
    assert victim not in codes
    assert after["machine_total"] == 40
    assert sum(a["machine_total"] for a in after["areas"]) == 40
    assert sum(after["machine_status_counts"].values()) == 40


def test_tv_expired_gauge_count_is_total_not_page_size(client, tokens):
    # 55 expired gauges: items stay capped for the TV, count must be the
    # true total or the board under-reports expired gauges.
    db = _db()
    try:
        from app.gauge_models import Gauge
        from app.gauge_service import today_ist
        for i in range(55):
            db.add(Gauge(code=f"ADV-EXP-{i:02d}-{_suffix()}",
                         name="Expired TV gauge", gauge_type="Micrometer",
                         is_active=True,
                         calibration_due_date=today_ist()
                         - timedelta(days=1 + i)))
        db.commit()
    finally:
        db.close()
    payload = client.get("/api/v1/dashboard/shop-floor",
                         headers=auth(tokens, "admin")).json()
    section = payload["expired_gauge_alerts"]
    assert section["available"] is True
    assert len(section["items"]) == 50
    assert section["count"] >= 55
    assert section["count"] > len(section["items"])


# ---------------- gauge expiry boundary + identity ----------------------
def test_gauge_due_today_valid_yesterday_expired_and_tv(client, tokens):
    due_today = _make_gauge(client, tokens, due_offset=0)
    assert due_today.status_code == 201, due_today.text
    assert due_today.json()["calibration_status"] == "VALID"
    assert due_today.json()["usable"] is True
    assert due_today.json()["days_until_due"] == 0

    expired = _make_gauge(client, tokens, due_offset=-1)
    assert expired.status_code == 201, expired.text
    assert expired.json()["calibration_status"] == "EXPIRED"
    assert expired.json()["usable"] is False

    # Lookup (scan path) agrees, case-insensitively.
    look = client.get(
        f"/api/v1/gauges/lookup?code={expired.json()['code'].lower()}",
        headers=auth(tokens, "inspector01"))
    assert look.status_code == 200
    assert look.json()["calibration_status"] == "EXPIRED"

    # Expired report + TV section agree on the boundary (TV items are
    # capped at 50, so membership of one gauge is checked via report).
    report = client.get("/api/v1/gauges/expired?page_size=200",
                        headers=auth(tokens, "qm01")).json()
    report_codes = {g["code"] for g in report["data"]}
    assert expired.json()["code"] in report_codes
    assert due_today.json()["code"] not in report_codes
    payload = client.get("/api/v1/dashboard/shop-floor",
                         headers=auth(tokens, "qe01")).json()
    tv_codes = {g["gauge_code"]
                for g in payload["expired_gauge_alerts"]["items"]}
    assert due_today.json()["code"] not in tv_codes
    assert payload["expired_gauge_alerts"]["count"] >= 1


def test_gauge_code_and_serial_unique_case_insensitively(client, tokens):
    suffix = _suffix()
    first = _make_gauge(client, tokens, code=f"ADV-DUP-{suffix}",
                        serial=f"ADV-SER-{suffix}")
    assert first.status_code == 201, first.text
    # Same code, different case: lookup is case-insensitive, so this
    # would make scan-lookup ambiguous — must be rejected.
    dup_code = _make_gauge(client, tokens, code=f"adv-dup-{suffix.lower()}")
    assert dup_code.status_code == 422, dup_code.text
    dup_serial = _make_gauge(client, tokens,
                             serial=f"adv-ser-{suffix.lower()}")
    assert dup_serial.status_code == 422, dup_serial.text


# ---------------- golden sample view identity / approve -----------------
def test_golden_view_label_case_variant_supersedes_not_duplicates(
        client, tokens):
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                       json={"part_number": f"ADV-GS-{_suffix()}",
                             "name": "Golden ADV Part",
                             "revision_code": "A"})
    assert part.status_code == 201, part.text
    part = part.json()
    revision_id = part["revisions"][0]["id"]

    def upload_approve(view):
        r = client.post(
            f"/api/v1/parts/{part['id']}/golden-samples",
            headers=auth(tokens, "qm01"),
            data={"part_revision_id": revision_id, "view_label": view},
            files={"file": ("master.png", io.BytesIO(PNG_1PX),
                            "image/png")})
        assert r.status_code == 201, r.text
        from tests.test_golden_samples import _qm2
        a = client.post(f"/api/v1/golden-samples/{r.json()['id']}/approve",
                        headers=_qm2(client, tokens), json={})
        assert a.status_code == 200, a.text
        return r.json(), a.json()

    first, first_approved = upload_approve("Front")
    assert first["revision_number"] == 1
    # Same view typed with different case/spacing is the SAME view:
    # next revision, and approving it supersedes the previous one.
    second, second_approved = upload_approve("  front ")
    assert second["revision_number"] == 2, second

    effective = client.get(
        f"/api/v1/parts/{part['id']}/golden-samples/effective"
        f"?part_revision_id={revision_id}",
        headers=auth(tokens, "inspector01"))
    assert effective.status_code == 200, effective.text
    rows = effective.json()["data"]
    assert len(rows) == 1, rows
    assert rows[0]["id"] == second_approved["id"]

    old = client.get(f"/api/v1/golden-samples/{first_approved['id']}",
                     headers=auth(tokens, "qe01"))
    assert old.json()["status"] == "SUPERSEDED"


# ---------------- change-trigger fulfilment rules -----------------------
def test_rejected_inspection_cannot_fulfil_requirement(client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "REJLINK")
        rejected = _seed_inspection(
            db, machine, rev, status="REJECTED",
            submitted_at=NOW() + timedelta(minutes=5))
        submitted = _seed_inspection(
            db, machine, rev, status="UNDER_REVIEW",
            submitted_at=NOW() + timedelta(minutes=6))
        db.commit()
        machine_id, part_id = machine.id, part.id
        rejected_id, submitted_id = rejected.id, submitted.id
    finally:
        db.close()
    r, _ = _post_change(client, tokens, machine_id, part_id)
    assert r.status_code == 201, r.text
    req_id = r.json()["requirement"]["id"]

    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/link-inspection",
                     headers=auth(tokens, "inspector01"),
                     json={"inspection_id": str(rejected_id)})
    assert rr.status_code == 422, rr.text
    detail = client.get(f"/api/v1/fpa-requirements/{req_id}",
                        headers=auth(tokens, "qe01"))
    assert detail.json()["status"] == "PENDING"

    rr = client.post(f"/api/v1/fpa-requirements/{req_id}/link-inspection",
                     headers=auth(tokens, "inspector01"),
                     json={"inspection_id": str(submitted_id)})
    assert rr.status_code == 200, rr.text
    assert rr.json()["status"] == "FULFILLED"
    assert rr.json()["linked_inspection_status"] == "UNDER_REVIEW"


def test_change_future_occurred_at_rejected(client, tokens):
    db = _db()
    try:
        machine, part, _rev = _machine_part(db, "FUTURE")
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    r, _ = _post_change(
        client, tokens, machine_id, part_id,
        occurred_at=(NOW() + timedelta(days=2)).isoformat())
    assert r.status_code == 422, r.text
    rows = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                      headers=auth(tokens, "qe01")).json()["data"]
    assert rows == []


def test_change_replay_with_different_payload_conflicts(client, tokens):
    db = _db()
    try:
        machine, part, _rev = _machine_part(db, "REPLAY")
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    r1, body = _post_change(client, tokens, machine_id, part_id)
    assert r1.status_code == 201, r1.text
    # Identical replay: idempotent original.
    r2 = client.post("/api/v1/production-changes",
                     headers=auth(tokens, "inspector01"), json=body)
    assert r2.status_code == 200 and r2.json()["duplicate"] is True
    # Same client_event_id, different change: must not silently return
    # the original as if the new change was recorded.
    changed = {**body, "new_mould": "MOULD-Z",
               "reason": "a different change entirely"}
    r3 = client.post("/api/v1/production-changes",
                     headers=auth(tokens, "inspector01"), json=changed)
    assert r3.status_code == 409, r3.text


def test_machine_wide_pending_suppresses_part_specific_duplicate(
        client, tokens):
    db = _db()
    try:
        machine, part, _rev = _machine_part(db, "WIDE")
        db.commit()
        machine_id, part_id = machine.id, part.id
    finally:
        db.close()
    r1, _ = _post_change(client, tokens, machine_id)  # machine-wide
    assert r1.status_code == 201, r1.text
    assert r1.json()["requirement"]["status"] == "PENDING"
    r2, _ = _post_change(client, tokens, machine_id, part_id,
                         change_types=["MATERIAL"], previous_mould=None,
                         new_mould=None, new_material="MAT-9",
                         reason="material change while machine FPA pending")
    assert r2.status_code == 201, r2.text
    assert r2.json()["requirement"] is None
    assert (r2.json()["evaluation"]["outcome"]
            == "PENDING_REQUIREMENT_ALREADY_OPEN")
    rows = client.get(f"/api/v1/fpa-requirements?machine_id={machine_id}",
                      headers=auth(tokens, "qe01")).json()["data"]
    assert len(rows) == 1


# ---------------- i18n en/hi/mr + voice journey -------------------------
def test_i18n_hi_mr_and_voice_remark_journey(client, tokens):
    langs = client.get("/api/v1/i18n/languages",
                       headers=auth(tokens, "inspector01"))
    assert langs.status_code == 200
    assert [row["code"] for row in langs.json()["languages"]] == \
        ["en", "hi", "mr"]
    assert langs.json()["default_language"] == "en"

    en = client.get("/api/v1/i18n/checkpoint-translations?language=en",
                    headers=auth(tokens, "inspector01")).json()
    cp = next(r for r in en["data"] if r["checkpoint_code"] == "CP-01")
    assert cp["english_label"]

    # QM manages hi + mr wording; QE/inspector cannot.
    for code, label in (("hi", "हिंदी जाँच बिंदु"),
                        ("mr", "मराठी तपासणी बिंदू")):
        put = client.put(
            f"/api/v1/i18n/checkpoint-translations/{cp['checkpoint_id']}"
            f"/{code}", headers=auth(tokens, "qm01"),
            json={"label": label, "is_reviewed": True})
        assert put.status_code == 200, put.text
        assert put.json()["label"] == label
        assert put.json()["english_label"] == cp["english_label"]
    forbidden = client.put(
        f"/api/v1/i18n/checkpoint-translations/{cp['checkpoint_id']}/hi",
        headers=auth(tokens, "inspector01"), json={"label": "x"})
    assert forbidden.status_code == 403
    # Unsupported language and canonical-en edits are rejected.
    assert client.get(
        "/api/v1/i18n/checkpoint-translations?language=fr",
        headers=auth(tokens, "inspector01")).status_code == 422
    assert client.put(
        f"/api/v1/i18n/checkpoint-translations/{cp['checkpoint_id']}/en",
        headers=auth(tokens, "qm01"),
        json={"label": "x"}).status_code == 422

    for code, label in (("hi", "हिंदी जाँच बिंदु"),
                        ("mr", "मराठी तपासणी बिंदू"),
                        ("HI", "हिंदी जाँच बिंदु")):
        got = client.get(
            f"/api/v1/i18n/checkpoint-translations?language={code}",
            headers=auth(tokens, "inspector01")).json()
        row = next(r for r in got["data"]
                   if r["checkpoint_code"] == "CP-01")
        assert row["label"] == label and row["has_translation"] is True

    # Voice remark in Marathi on a real draft, verbatim + idempotent.
    machines = client.get("/api/v1/machines?page_size=200",
                          headers=auth(tokens, "inspector01")).json()["data"]
    machine = next(m for m in machines if m["code"] == "MLD-02")
    part = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                       json={"part_number": f"ADV-VOICE-{_suffix()}",
                             "name": "Voice ADV Part",
                             "revision_code": "A"}).json()
    insp = client.post("/api/v1/inspections",
                       headers=auth(tokens, "inspector01"),
                       json={"machine_id": machine["id"],
                             "part_revision_id": part["revisions"][0]["id"],
                             "batch_lot": "ADV-LOT"})
    assert insp.status_code == 201, insp.text
    insp = insp.json()
    # Translation is display-only: snapshot label stays canonical.
    cp01 = next(c for c in insp["checkpoints"] if c["code"] == "CP-01")
    assert "मराठी" not in (cp01.get("label") or "")
    assert "हिंदी" not in (cp01.get("label") or "")

    transcript = "किनाऱ्यावर फ्लॅश दिसत आहे"
    body = {"checkpoint_id": cp01["checkpoint_id"],
            "transcript": transcript, "language_code": "mr",
            "source": "VOICE",
            "client_mutation_id": f"adv-voice-{uuid.uuid4().hex}"}
    created = client.post(f"/api/v1/inspections/{insp['id']}/voice-remarks",
                          headers=auth(tokens, "inspector01"), json=body)
    assert created.status_code == 201, created.text
    assert created.json()["transcript"] == transcript
    assert created.json()["language_code"] == "mr"
    assert created.json()["audio_stored"] is False
    replay = client.post(f"/api/v1/inspections/{insp['id']}/voice-remarks",
                         headers=auth(tokens, "inspector01"), json=body)
    assert replay.status_code == 200
    assert replay.json()["id"] == created.json()["id"]
    listed = client.get(f"/api/v1/inspections/{insp['id']}/voice-remarks",
                        headers=auth(tokens, "inspector01")).json()["data"]
    assert [r["transcript"] for r in listed] == [transcript]


# ---------------- repeat-defect warning non-blocking journey ------------
def test_repeat_defect_warning_then_inspection_still_creates(
        client, tokens):
    db = _db()
    try:
        machine, part, rev = _machine_part(db, "WARN")
        for i in range(2):
            _seed_inspection(
                db, machine, rev, status="REJECTED",
                submitted_at=NOW() - timedelta(hours=10 + i),
                ng_codes=["CP-15"])
        db.commit()
        machine_id, part_id, revision_id = machine.id, part.id, rev.id
    finally:
        db.close()

    warning = client.get(
        f"/api/v1/machines/{machine_id}/repeat-defects?part_id={part_id}",
        headers=auth(tokens, "inspector01"))
    assert warning.status_code == 200, warning.text
    body = warning.json()
    assert body["has_warning"] is True
    assert body["warning_only"] is True and body["blocking"] is False
    row = next(c for c in body["machine_part_history"]["checkpoints"]
               if c["checkpoint_code"] == "CP-15")
    assert row["ng_count"] == 2 and row["is_repeat"] is True

    # Warning never blocks: a new inspection on the same machine+part
    # is created as a clean DRAFT with no checkpoint pre-marked NG.
    created = client.post("/api/v1/inspections",
                          headers=auth(tokens, "inspector01"),
                          json={"machine_id": str(machine_id),
                                "part_revision_id": str(revision_id),
                                "batch_lot": "ADV-WARN-LOT"})
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "DRAFT"
    verdicts = {c.get("verdict") for c in created.json()["checkpoints"]}
    assert "NG" not in verdicts
