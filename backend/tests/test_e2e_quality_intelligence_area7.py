"""E2E area 7/10 — Quality Intelligence gaps not covered by
test_quality_intelligence{,_e2e_gaps}.py: full alert lifecycle invalid
transitions + ack-history order, detection severity upgrade in place,
health insufficient->sufficient boundary, health/alert config validation
(NaN weights, overlapping/gapped/unknown bands), handover explicit-date
summary + deterministic PDF bytes, dashboard summary cache hit/expiry,
label-change invalidation and bounded cache size.

Synthetic data in the isolated per-module test DB only; each test uses
its own machine/checkpoint so shared module state cannot cross-talk.
Config-mutating tests restore the DEMO config in `finally`.
"""
import uuid
from datetime import datetime, timedelta, timezone

from tests.conftest import auth
from tests.test_quality_intelligence import (_db, alerts_for,
                                             make_inspection, run_detection,
                                             seed_ng)

QI = "/api/v1/intelligence"


def _user_id(username):
    from app import models
    db = _db()
    try:
        return str(db.query(models.User).filter_by(username=username).first().id)
    finally:
        db.close()


def _machine_id(client, tokens, code):
    r = client.get("/api/v1/machines?page_size=200", headers=auth(tokens, "qe01"))
    rows = r.json()["data"] if isinstance(r.json(), dict) else r.json()
    return next(m["id"] for m in rows if m["code"] == code)


def _act(client, tokens, alert_id, action, user="qe01", **body):
    return client.post(f"{QI}/alerts/{alert_id}/{action}",
                       headers=auth(tokens, user), json=body)


# ---------------- repeat-defect lifecycle ----------------
def test_full_lifecycle_invalid_transitions_and_ack_history(client, tokens):
    seed_ng("MLD-02", "CP-01", 3)
    run_detection(client, tokens)
    alert = alerts_for(client, tokens, "MLD-02", "CP-01", scope="MACHINE")[0]
    aid, version = alert["id"], alert["version"]
    assert alert["status"] == "OPEN" and alert["severity"] == "LOW"

    # Assign: unknown user rejected, real QE accepted, status unchanged.
    r = _act(client, tokens, aid, "assign",
             responsible_user_id=str(uuid.uuid4()))
    assert r.status_code == 422, r.text
    r = _act(client, tokens, aid, "assign",
             responsible_user_id=_user_id("qe01"), remarks="QE owns this")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "OPEN"
    assert r.json()["responsible_user_id"] == _user_id("qe01")
    assert r.json()["version"] == version + 1

    # Close is only legal from RESOLVED.
    r = _act(client, tokens, aid, "close", remarks="too early")
    assert r.status_code == 409, r.text

    r = _act(client, tokens, aid, "acknowledge", remarks="seen")
    assert r.status_code == 200 and r.json()["status"] == "ACKNOWLEDGED", r.text
    assert r.json()["acknowledged_by"] == _user_id("qe01")
    # Double-acknowledge is an invalid transition, not a silent no-op.
    r = _act(client, tokens, aid, "acknowledge")
    assert r.status_code == 409, r.text

    r = _act(client, tokens, aid, "escalate", remarks="line stopped")
    assert r.status_code == 200 and r.json()["status"] == "ESCALATED", r.text
    assert r.json()["escalated_at"]
    r = _act(client, tokens, aid, "escalate")
    assert r.status_code == 409, r.text  # already escalated

    # Acknowledge from ESCALATED, then escalate again.
    r = _act(client, tokens, aid, "acknowledge", user="qm01")
    assert r.status_code == 200 and r.json()["status"] == "ACKNOWLEDGED", r.text
    r = _act(client, tokens, aid, "escalate", user="qm01")
    assert r.status_code == 200 and r.json()["status"] == "ESCALATED", r.text

    # Resolve requires real remarks (whitespace does not count).
    r = _act(client, tokens, aid, "resolve", remarks="   ")
    assert r.status_code == 422, r.text
    r = _act(client, tokens, aid, "resolve", remarks="fixture replaced")
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED", r.text
    # Resolved alerts can no longer be assigned/escalated/acknowledged.
    for action, body in (("assign", {"responsible_user_id": _user_id("qm01")}),
                         ("escalate", {}), ("acknowledge", {})):
        r = _act(client, tokens, aid, action, **body)
        assert r.status_code == 409, (action, r.text)

    r = _act(client, tokens, aid, "close", user="qm01", remarks="verified closed")
    assert r.status_code == 200 and r.json()["status"] == "CLOSED", r.text
    assert r.json()["resolution_remarks"] == "fixture replaced"
    r = _act(client, tokens, aid, "close", remarks="again")
    assert r.status_code == 409, r.text

    # Every successful transition is in the ack history, in order, and
    # each one bumped the optimistic version exactly once.
    r = client.get(f"{QI}/alerts/{aid}", headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    actions = [a["action"] for a in r.json()["acknowledgements"]]
    assert actions == ["ASSIGN", "ACKNOWLEDGE", "ESCALATE", "ACKNOWLEDGE",
                       "ESCALATE", "RESOLVE", "CLOSE"], actions
    assert r.json()["version"] == version + len(actions)


def test_detection_upgrades_severity_in_place_without_duplicate(client, tokens):
    seed_ng("MLD-03", "CP-02", 3)
    run_detection(client, tokens)
    first = alerts_for(client, tokens, "MLD-03", "CP-02", scope="MACHINE")
    assert len(first) == 1 and first[0]["severity"] == "LOW"
    assert first[0]["repeat_count"] == 3

    seed_ng("MLD-03", "CP-02", 3)  # now 6 NG in window -> HIGH (>=6)
    result = run_detection(client, tokens)
    rows = alerts_for(client, tokens, "MLD-03", "CP-02", scope="MACHINE")
    assert len(rows) == 1, rows  # upgraded in place, no duplicate alert
    assert rows[0]["id"] == first[0]["id"]
    assert rows[0]["severity"] == "HIGH" and rows[0]["repeat_count"] == 6
    assert not [a for a in result["alerts_created"]
                if a["machine_code"] == "MLD-03"]

    # Re-running with no new NGs is a no-op: same version, nothing created.
    version = rows[0]["version"]
    result = run_detection(client, tokens)
    rows = alerts_for(client, tokens, "MLD-03", "CP-02", scope="MACHINE")
    assert len(rows) == 1 and rows[0]["version"] == version
    assert not [a for a in result["alerts_created"]
                if a["machine_code"] == "MLD-03"]


# ---------------- machine health ----------------
def _seed_clean(machine_code, count, when=None):
    from app import models
    db = _db()
    try:
        when = when or datetime.now(timezone.utc)
        for i in range(count):
            insp = make_inspection(db, machine_code, [],
                                   when - timedelta(minutes=i * 7),
                                   status="APPROVED")
            cp = db.query(models.Checkpoint).filter_by(code="CP-03").first()
            db.add(models.InspectionCheckpoint(
                inspection_id=insp.id, checkpoint_id=cp.id, verdict="PASS",
                result_value="OK", snapshot={"is_enabled": True}))
        db.commit()
    finally:
        db.close()


def test_health_insufficient_until_minimum_then_scored(client, tokens):
    cfg = client.get(f"{QI}/health-config", headers=auth(tokens, "qm01")).json()
    minimum = cfg["min_inspections"]
    machine_id = _machine_id(client, tokens, "MLD-04")

    _seed_clean("MLD-04", minimum - 1)
    r = client.get(f"{QI}/machine-health/{machine_id}?period_type=WEEKLY",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    # Clean but too little evidence: never classified healthy.
    assert r.json()["score"] is None
    assert r.json()["category"] == "INSUFFICIENT_DATA"
    assert r.json()["data_sufficiency"] == "INSUFFICIENT"

    _seed_clean("MLD-04", 1)  # exactly the minimum, all clean
    r = client.get(f"{QI}/machine-health/{machine_id}?period_type=WEEKLY",
                   headers=auth(tokens, "qe01"))
    assert r.status_code == 200, r.text
    assert r.json()["data_sufficiency"] == "SUFFICIENT"
    assert r.json()["score"] == 100.0
    assert r.json()["category"] == "EXCELLENT"


def test_health_config_rejects_nan_weights_and_bad_bands(client, tokens):
    cfg = client.get(f"{QI}/health-config", headers=auth(tokens, "qm01")).json()
    good = {"weights": cfg["weights"], "bands": cfg["bands"],
            "min_inspections": cfg["min_inspections"]}

    # NaN weight: NaN comparisons are all False, so a naive
    # 0<=w<=1 / sum==1 check waves it through and health scores become
    # NaN (invalid JSON, NULL-ish category). Must be 422.
    raw = ('{"weights":{"rejection_rate":NaN,"repeat_defect_frequency":0.3,'
           '"ng_checkpoint_severity":0.2,"unresolved_alerts":0.1},'
           f'"bands":{cfg["bands"]!r},"min_inspections":5}}').replace("'", '"')
    r = client.put(f"{QI}/health-config", content=raw,
                   headers={**auth(tokens, "qm01"),
                            "Content-Type": "application/json"})
    assert r.status_code == 422, r.text

    bad_band_sets = [
        # overlapping: 95 is both EXCELLENT and CRITICAL
        [{"min": 0, "max": 100, "category": "EXCELLENT"},
         {"min": 90, "max": 100, "category": "CRITICAL"}],
        # gap: scores below 90 have no band
        [{"min": 90, "max": 100, "category": "EXCELLENT"}],
        # unknown category the UI cannot render
        [{"min": 0, "max": 100, "category": "HEALTHY"}],
        # non-string category
        [{"min": 0, "max": 100, "category": 123}],
        # boolean bound is not a number
        [{"min": True, "max": 100, "category": "GOOD"},
         {"min": 0, "max": 0.999, "category": "CRITICAL"}],
    ]
    for bands in bad_band_sets:
        r = client.put(f"{QI}/health-config", headers=auth(tokens, "qm01"),
                       json={**good, "bands": bands})
        assert r.status_code == 422, (bands, r.text)

    # None of the rejected writes created a config version.
    after = client.get(f"{QI}/health-config",
                       headers=auth(tokens, "qm01")).json()
    assert after["version"] == cfg["version"]

    # A valid contiguous custom band set is still accepted, then the
    # original DEMO config is restored for later tests in this module.
    custom = [{"min": 0, "max": 59.999, "category": "CRITICAL"},
              {"min": 60, "max": 74.999, "category": "POOR"},
              {"min": 75, "max": 89.999, "category": "NEEDS_ATTENTION"},
              {"min": 90, "max": 99.999, "category": "GOOD"},
              {"min": 100, "max": 100, "category": "EXCELLENT"}]
    try:
        r = client.put(f"{QI}/health-config", headers=auth(tokens, "qm01"),
                       json={**good, "bands": custom, "note": "area7 bands"})
        assert r.status_code == 200, r.text
        assert r.json()["version"] == cfg["version"] + 1
        assert r.json()["is_demo"] is False
    finally:
        r = client.put(f"{QI}/health-config", headers=auth(tokens, "qm01"),
                       json={**good, "note": "restored by area7 test"})
        assert r.status_code == 200, r.text


def test_alert_config_rejects_nan_surge_multiplier(client, tokens):
    cfg = client.get(f"{QI}/alert-config", headers=auth(tokens, "qm01")).json()
    raw = ('{"min_repeat_count":3,"window_hours":8,'
           '"severity_thresholds":{"LOW":3,"MEDIUM":4,"HIGH":6,"CRITICAL":9},'
           '"escalation_hours":4,"surge_multiplier":NaN,"surge_min_count":3,'
           '"area_detection_enabled":true,'
           '"responsible_role":"QUALITY_ENGINEER"}')
    r = client.put(f"{QI}/alert-config", content=raw,
                   headers={**auth(tokens, "qm01"),
                            "Content-Type": "application/json"})
    assert r.status_code == 422, r.text
    after = client.get(f"{QI}/alert-config", headers=auth(tokens, "qm01")).json()
    assert after["version"] == cfg["version"]


# ---------------- shift handover ----------------
def test_handover_explicit_date_summary_ack_and_deterministic_pdf(client, tokens):
    areas = client.get("/api/v1/production-areas",
                       headers=auth(tokens, "qm01")).json()
    moulding = next(a for a in areas if a["code"] == "MOULDING")
    r = client.post(f"{QI}/shifts", headers=auth(tokens, "qm01"), json={
        "area_id": moulding["id"], "name": "Area7 Shift",
        "start_time": "06:00", "end_time": "14:00",
        "timezone": "Asia/Kolkata"})
    assert r.status_code == 201, r.text
    shift = r.json()
    assert shift["is_demo"] is False

    # Renaming another shift onto this name conflicts (409), never 500,
    # and leaves both shifts unchanged.
    r = client.post(f"{QI}/shifts", headers=auth(tokens, "qm01"), json={
        "area_id": moulding["id"], "name": "Area7 Shift B",
        "start_time": "14:00", "end_time": "22:00",
        "timezone": "Asia/Kolkata"})
    assert r.status_code == 201, r.text
    other = r.json()
    r = client.patch(f"{QI}/shifts/{other['id']}", headers=auth(tokens, "qm01"),
                     json={"name": "Area7 Shift"})
    assert r.status_code == 409, r.text
    names = {s["name"] for s in client.get(
        f"{QI}/shifts?area_id={moulding['id']}",
        headers=auth(tokens, "qm01")).json()}
    assert {"Area7 Shift", "Area7 Shift B"} <= names

    # 2026-12-20 06:00-14:00 IST == 00:30-08:30 UTC. Seed inside it.
    inside = datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc)
    db = _db()
    try:
        make_inspection(db, "MLD-05", [], inside, status="APPROVED")
        make_inspection(db, "MLD-05", ["CP-05"],
                        inside + timedelta(hours=1), status="UNDER_REVIEW")
        db.commit()
    finally:
        db.close()

    body = {"shift_id": shift["id"], "shift_date": "2026-12-20"}
    r = client.post(f"{QI}/handovers/generate", headers=auth(tokens, "qe01"),
                    json=body)
    assert r.status_code == 200, r.text
    handover = r.json()
    assert handover["created"] is True and handover["status"] == "GENERATED"
    summary = handover["summary"]
    assert summary["total_inspections"] == 2, summary
    assert summary["approved"] == 1 and summary["under_review"] == 1
    assert summary["ng_checkpoint_summary"] == [
        {"checkpoint_code": "CP-05", "ng_count": 1}]

    # Idempotent regeneration: same record, created=False, same summary.
    r = client.post(f"{QI}/handovers/generate", headers=auth(tokens, "qe01"),
                    json=body)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == handover["id"] and r.json()["created"] is False
    assert r.json()["summary"] == summary

    hid = handover["id"]
    pdf_before = client.get(f"{QI}/handovers/{hid}/pdf",
                            headers=auth(tokens, "qe01"))
    assert pdf_before.status_code == 200
    assert pdf_before.headers["content-type"].startswith("application/pdf")
    assert f"shift-handover-{hid}.pdf" in \
        pdf_before.headers.get("content-disposition", "")
    assert pdf_before.content.startswith(b"%PDF")

    r = client.post(f"{QI}/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qe01"),
                    json={"ack_role": "OUTGOING", "remarks": "reviewed"})
    assert r.status_code == 200 and r.json()["status"] == "OUTGOING_REVIEWED"
    r = client.post(f"{QI}/handovers/{hid}/acknowledge",
                    headers=auth(tokens, "qm01"),
                    json={"ack_role": "INCOMING", "remarks": "received"})
    assert r.status_code == 200 and r.json()["status"] == "COMPLETED"

    # Same record -> byte-identical PDF on repeat export (idempotent),
    # and different from the pre-ack export (status/acks are in it).
    pdf1 = client.get(f"{QI}/handovers/{hid}/pdf", headers=auth(tokens, "qe01"))
    pdf2 = client.get(f"{QI}/handovers/{hid}/pdf", headers=auth(tokens, "qm01"))
    assert pdf1.status_code == pdf2.status_code == 200
    assert pdf1.content == pdf2.content
    assert pdf1.content != pdf_before.content


# ---------------- dashboard summary cache ----------------
def _summary(client, tokens, params=""):
    r = client.get(f"/api/v1/dashboard/summary{params}",
                   headers=auth(tokens, "qm01"))
    assert r.status_code == 200, r.text
    return r.json()


def test_dashboard_cache_hit_expiry_and_label_invalidation(client, tokens):
    from app.routers_platform import _DASHBOARD_CACHE
    seed_ng("MLD-06", "CP-06", 1)  # inspector01 appears in by_inspector
    _DASHBOARD_CACHE.clear()
    try:
        first = _summary(client, tokens)
        assert any(row["inspector"] == "Demo Inspector"
                   for row in first["by_inspector"]), first["by_inspector"]
        assert len(_DASHBOARD_CACHE) == 1

        # Hit: a tampered cached payload is served verbatim within TTL
        # (proves the second call really is a cache hit).
        key = next(iter(_DASHBOARD_CACHE))
        expiry, fingerprint, payload = _DASHBOARD_CACHE[key]
        _DASHBOARD_CACHE[key] = (expiry, fingerprint,
                                 {**payload, "total": 999999})
        assert _summary(client, tokens)["total"] == 999999

        # Expiry: past-TTL entry is recomputed, not served.
        _DASHBOARD_CACHE[key] = (0.0, fingerprint,
                                 {**payload, "total": 999999})
        assert _summary(client, tokens)["total"] == first["total"]

        # Label change: renaming the inspector must invalidate within
        # the TTL — the fingerprint covers more than inspection rows.
        inspector_id = _user_id("inspector01")
        r = client.patch(f"/api/v1/users/{inspector_id}",
                         headers=auth(tokens, "admin"),
                         json={"full_name": "Renamed Inspector Area7"})
        assert r.status_code == 200, r.text
        try:
            after = _summary(client, tokens)
            names = {row["inspector"] for row in after["by_inspector"]}
            assert "Renamed Inspector Area7" in names, names
            assert "Demo Inspector" not in names, names
        finally:
            r = client.patch(f"/api/v1/users/{inspector_id}",
                             headers=auth(tokens, "admin"),
                             json={"full_name": "Demo Inspector"})
            assert r.status_code == 200, r.text
    finally:
        _DASHBOARD_CACHE.clear()


def test_dashboard_cache_is_bounded(client, tokens, monkeypatch):
    """Distinct date ranges are caller-controlled cache keys; the cache
    must not grow without bound (memory DoS by an authenticated user)."""
    from app import routers_platform
    monkeypatch.setattr(routers_platform, "_DASHBOARD_CACHE_MAX", 3,
                        raising=False)
    routers_platform._DASHBOARD_CACHE.clear()
    try:
        for day in range(1, 8):
            _summary(client, tokens,
                     f"?date_from=2026-01-{day:02d}T00:00:00Z")
        assert len(routers_platform._DASHBOARD_CACHE) <= 3
        # The most recent range is still served correctly afterwards.
        latest = _summary(client, tokens, "?date_from=2026-01-07T00:00:00Z")
        assert latest["total"] >= 0 and "by_status" in latest
    finally:
        routers_platform._DASHBOARD_CACHE.clear()
