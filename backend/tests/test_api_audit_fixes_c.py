"""API-audit fix slice C regressions.

1  Admin notifications own-by-default (?scope=all opt-in global read;
   read/read-all own-only for every role).
2  gauges.reminder_window_days configurable (int-or-null PATCH on the
   JSON-typed seed row; corrupt stored value -> 422, never 500).
3  Adjacent inverted date-only report range -> 422; same-day valid.
4  R4 part_number matches case-insensitively.
5  FAILED export error_message is generic (incl. legacy rows).
6  Export download: authenticated-without-permission 403, unauth 401,
   signed URL still works unauthenticated.
7  Dashboard nested by_status zero-filled for all 7 statuses.
8  Dashboard date-only params are IST calendar days; offset datetimes
   unchanged.
9  OpenAPI: shop-floor public documents no 401/403.
10 Login username case-insensitive.
11 POST /sync/sessions Idempotency-Key replay protection.
"""
import uuid
from datetime import datetime, timezone

from tests.conftest import auth

STATUSES = {"DRAFT", "PENDING", "SUBMITTED", "APPROVED", "REJECTED",
            "UNDER_REVIEW", "CLOSED"}
GENERIC_EXPORT_ERROR = "Report generation failed. Please retry."


def _db():
    from app.database import SessionLocal
    return SessionLocal()


def _user_id(db, username):
    from app import models
    return db.query(models.User).filter_by(username=username).one().id


def _add_notification(db, username, title):
    from app import models
    from app.services import utcnow
    note = models.Notification(user_id=_user_id(db, username),
                               type="TEST", title=title, body="b",
                               created_at=utcnow())
    db.add(note)
    db.commit()
    return str(note.id)


def _add_inspection(db, created_at, status="APPROVED"):
    """Insert one inspection on a seeded machine/part at an exact
    instant; returns (inspection_id, part_number)."""
    from app import models
    machine = db.query(models.Machine).order_by(models.Machine.code).first()
    revision = db.query(models.PartRevision).first()
    template_version = (db.query(models.InspectionTemplateVersion)
                        .filter_by(status="PUBLISHED").first())
    insp = models.Inspection(
        machine_id=machine.id, area_id=machine.area_id,
        part_revision_id=revision.id,
        template_version_id=template_version.id,
        inspector_id=_user_id(db, "inspector01"), status=status,
        submitted_at=created_at, created_at=created_at,
        inspection_number=f"C-{uuid.uuid4().hex[:10]}")
    db.add(insp)
    db.commit()
    return str(insp.id), revision.part.part_number


# --------------------------------------------------------------- fix 1
def test_admin_notifications_own_by_default_scope_all_opt_in(client, tokens):
    db = _db()
    try:
        admin_before = client.get(
            "/api/v1/notifications/unread-count",
            headers=auth(tokens, "admin")).json()["unread_count"]
        inspector_note = _add_notification(db, "inspector01", "c-inspector")
        admin_note = _add_notification(db, "admin", "c-admin")

        # Default list/count: admin sees only own, like every role.
        listed = client.get("/api/v1/notifications?limit=100",
                            headers=auth(tokens, "admin")).json()["data"]
        ids = {n["id"] for n in listed}
        assert admin_note in ids and inspector_note not in ids
        own_count = client.get(
            "/api/v1/notifications/unread-count",
            headers=auth(tokens, "admin")).json()["unread_count"]
        assert own_count == admin_before + 1  # inspector's note excluded

        # Explicit ?scope=all: global list + count for read_all holders.
        listed_all = client.get(
            "/api/v1/notifications?limit=100&scope=all",
            headers=auth(tokens, "admin")).json()["data"]
        assert inspector_note in {n["id"] for n in listed_all}
        all_count = client.get(
            "/api/v1/notifications/unread-count?scope=all",
            headers=auth(tokens, "admin")).json()["unread_count"]
        assert all_count > own_count

        # Non-holders cannot opt into global; bogus scope is a 422.
        assert client.get("/api/v1/notifications?scope=all",
                          headers=auth(tokens, "qe01")).status_code == 403
        assert client.get("/api/v1/notifications/unread-count?scope=all",
                          headers=auth(tokens, "inspector01")).status_code == 403
        assert client.get("/api/v1/notifications?scope=everyone",
                          headers=auth(tokens, "admin")).status_code == 422

        # Marking another user's notification read: 404 even for admin,
        # and the row stays unread.
        assert client.post(f"/api/v1/notifications/{inspector_note}/read",
                           headers=auth(tokens, "admin")).status_code == 404
        from app import models
        db.expire_all()
        assert db.query(models.Notification).filter_by(
            id=uuid.UUID(inspector_note)).one().is_read is False

        # read-all is own-only: admin's clears, inspector's survives.
        assert client.post("/api/v1/notifications/read-all",
                           headers=auth(tokens, "admin")).status_code == 200
        db.expire_all()
        assert db.query(models.Notification).filter_by(
            id=uuid.UUID(admin_note)).one().is_read is True
        assert db.query(models.Notification).filter_by(
            id=uuid.UUID(inspector_note)).one().is_read is False
    finally:
        db.close()


# --------------------------------------------------------------- fix 2
def test_gauge_reminder_window_setting_configurable(client, tokens):
    admin, qm = auth(tokens, "admin"), auth(tokens, "qm01")
    url = "/api/v1/settings/gauges.reminder_window_days"
    # Seeded JSON-typed row accepts an int day count...
    r = client.patch(url, headers=admin, json={"value": 14})
    assert r.status_code == 200 and r.json()["value"] == 14, r.text
    # ...and the reminders consumer uses it without within_days.
    run = client.post("/api/v1/gauges/reminders/run", headers=qm, json={})
    assert run.status_code == 200, run.text
    # Null un-configures again.
    r = client.patch(url, headers=admin, json={"value": None})
    assert r.status_code == 200 and r.json()["value"] is None, r.text
    assert client.post("/api/v1/gauges/reminders/run",
                       headers=qm, json={}).status_code == 422
    # Invalid values rejected at PATCH.
    for bad in (-1, "14", True, 1.5, {"days": 14}, [14]):
        assert client.patch(url, headers=admin,
                            json={"value": bad}).status_code == 422, bad
    # Corrupt/legacy stored value: consumer 422s, never 500s.
    from app import models
    db = _db()
    try:
        row = db.query(models.ApplicationSetting).filter_by(
            key="gauges.reminder_window_days").one()
        row.value = {"bogus": 1}
        db.commit()
    finally:
        db.close()
    assert client.post("/api/v1/gauges/reminders/run",
                       headers=qm, json={}).status_code == 422
    # Restore unconfigured for other tests.
    assert client.patch(url, headers=admin,
                        json={"value": None}).status_code == 200


# ------------------------------------------------------------ fixes 3+4
def test_report_inverted_adjacent_dates_and_r4_case(client, tokens):
    db = _db()
    try:
        _insp_id, part_number = _add_inspection(
            db, datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc))
    finally:
        db.close()
    qm = auth(tokens, "qm01")

    def export(code, params):
        return client.post("/api/v1/reports/exports", headers=qm, json={
            "report_code": code, "format": "EXCEL", "parameters": params})

    # Adjacent inverted date-only range (was 201 row_count 0).
    r = export("R7", {"date_from": "2026-12-22", "date_to": "2026-12-21"})
    assert r.status_code == 422, r.text
    # Same-day range stays valid and includes the day's inspection.
    r = export("R7", {"date_from": "2026-12-22", "date_to": "2026-12-22"})
    assert r.status_code == 201 and r.json()["row_count"] >= 1, r.text
    # Instant from == to stays valid (inclusive bound).
    r = export("R7", {"date_from": "2026-12-22T10:00:00Z",
                      "date_to": "2026-12-22T10:00:00Z"})
    assert r.status_code == 201, r.text

    # R4 part_number case-insensitive both ways.
    for variant in (part_number.lower(), part_number.upper(),
                    part_number.swapcase()):
        r = export("R4", {"part_number": variant,
                          "date_from": "2026-12-22",
                          "date_to": "2026-12-22"})
        assert r.status_code == 201 and r.json()["row_count"] >= 1, \
            (variant, r.text)


# --------------------------------------------------------------- fix 5
def test_failed_export_error_message_generic(client, tokens, monkeypatch):
    from app import reports as reports_module
    secret = "psycopg2 /srv/secret/path SELECT * FROM users"

    def boom(*args, **kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(reports_module, "build_excel", boom)
    r = client.post("/api/v1/reports/exports", headers=auth(tokens, "qm01"),
                    json={"report_code": "R7", "format": "EXCEL",
                          "parameters": {"date_from": "2026-12-22",
                                         "date_to": "2026-12-22"}})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "FAILED"
    assert r.json()["error_message"] == GENERIC_EXPORT_ERROR
    assert secret not in r.text
    monkeypatch.undo()

    # Legacy FAILED row still holding raw exception text is sanitized
    # on list + detail reads.
    from app import models
    db = _db()
    try:
        legacy = models.ReportExport(
            report_code="R7", format="EXCEL", parameters={},
            status="FAILED", error_message=secret,
            requested_by=_user_id(db, "qm01"))
        db.add(legacy)
        db.commit()
        legacy_id = str(legacy.id)
    finally:
        db.close()
    qm = auth(tokens, "qm01")
    detail = client.get(f"/api/v1/reports/exports/{legacy_id}", headers=qm)
    assert detail.json()["error_message"] == GENERIC_EXPORT_ERROR
    assert secret not in detail.text
    listed = client.get("/api/v1/reports/exports", headers=qm)
    assert secret not in listed.text
    assert any(e["id"] == legacy_id
               and e["error_message"] == GENERIC_EXPORT_ERROR
               for e in listed.json())


# --------------------------------------------------------------- fix 6
def test_export_download_403_authenticated_401_unauth(client, tokens):
    qm = auth(tokens, "qm01")
    r = client.post("/api/v1/reports/exports", headers=qm, json={
        "report_code": "R7", "format": "EXCEL",
        "parameters": {"date_from": "2026-12-22", "date_to": "2026-12-22"}})
    assert r.status_code == 201 and r.json()["status"] == "COMPLETED", r.text
    export_id = r.json()["id"]
    download = f"/api/v1/reports/exports/{export_id}/download"
    # Authenticated Inspector (no reports:read): 403, not 401.
    assert client.get(download,
                      headers=auth(tokens, "inspector01")).status_code == 403
    # Unauthenticated without a signature: 401.
    assert client.get(download).status_code == 401
    # Signed URL still works unauthenticated.
    signed = client.get(f"/api/v1/reports/exports/{export_id}/download-url",
                        headers=qm)
    assert signed.status_code == 200, signed.text
    assert client.get(signed.json()["url"]).status_code == 200
    # Owner with permission: 200.
    assert client.get(download, headers=qm).status_code == 200


# ------------------------------------------------------------ fixes 7+8
def test_dashboard_date_only_ist_and_zero_filled_by_status(client, tokens):
    db = _db()
    try:
        # 2026-11-15T20:00Z is 2026-11-16 01:30 IST.
        _add_inspection(db, datetime(2026, 11, 15, 20, 0,
                                     tzinfo=timezone.utc))
    finally:
        db.close()
    qm = auth(tokens, "qm01")

    def summary(params):
        r = client.get("/api/v1/dashboard/summary", headers=qm, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    # Date-only params are IST calendar days (was midnight UTC, which
    # put this inspection on the 15th).
    ist_day = summary({"date_from": "2026-11-16", "date_to": "2026-11-16"})
    assert ist_day["total"] == 1
    assert summary({"date_from": "2026-11-15",
                    "date_to": "2026-11-15"})["total"] == 0
    # Trend window ends on the selected IST day, not the next one.
    assert [t["date"] for t in ist_day["trend"]] == ["2026-11-16"]
    # Datetime-with-offset inputs keep instant semantics.
    assert summary({"date_from": "2026-11-15T19:00:00Z",
                    "date_to": "2026-11-15T21:00:00Z"})["total"] == 1
    assert summary({"date_from": "2026-11-16T00:00:00+05:30",
                    "date_to": "2026-11-16T23:59:59+05:30"})["total"] == 1
    # Invalid date still a 422 validation envelope.
    assert client.get("/api/v1/dashboard/summary", headers=qm,
                      params={"date_from": "bogus"}).status_code == 422

    # Nested by_status zero-filled for all 7 statuses everywhere.
    assert set(ist_day["by_status"]) == STATUSES
    for area in ist_day["by_area"]:
        assert set(area["by_status"]) == STATUSES, area
    assert ist_day["by_machine"] and ist_day["by_inspector"]
    for entry in ist_day["by_machine"] + ist_day["by_inspector"]:
        assert set(entry["by_status"]) == STATUSES, entry
    for entry in ist_day["trend"]:
        assert set(entry["by_status"]) == STATUSES, entry
    assert sum(a["total"] for a in ist_day["by_area"]) == 1


# --------------------------------------------------------------- fix 9
def test_openapi_shop_floor_public_has_no_401_403(client):
    from app.main import app
    schema = app.openapi()
    responses = schema["paths"]["/api/v1/dashboard/shop-floor/public"]["get"]["responses"]
    assert "401" not in responses and "403" not in responses
    # And it really is unauthenticated.
    assert client.get("/api/v1/dashboard/shop-floor/public").status_code == 200


# -------------------------------------------------------------- fix 10
def test_login_username_case_insensitive(client, tokens):
    username = f"CaseUser{uuid.uuid4().hex[:6]}"
    r = client.post("/api/v1/users", headers=auth(tokens, "admin"), json={
        "username": username, "full_name": "Case User",
        "password": "TempPass@123", "roles": ["INSPECTOR"]})
    assert r.status_code == 201, r.text
    for variant in (username.lower(), username.upper(), username):
        login = client.post("/api/v1/auth/login", json={
            "username": variant, "password": "TempPass@123"})
        assert login.status_code == 200, (variant, login.text)
        assert login.json()["user"]["username"] == username
    # Wrong password / unknown user: same generic 401 as before.
    assert client.post("/api/v1/auth/login", json={
        "username": username.lower(),
        "password": "WrongPass@123"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={
        "username": "no-such-user-xyz",
        "password": "TempPass@123"}).status_code == 401


# -------------------------------------------------------------- fix 11
def test_sync_session_idempotency_key_replay(client, tokens):
    from app import models
    headers = auth(tokens, "inspector01")
    device_id = f"c-device-{uuid.uuid4().hex[:8]}"
    payload = {"device_id": device_id, "platform": "android",
               "operations_applied": 3, "operations_failed": 1,
               "conflicts": 0}
    key = f"c-sync-{uuid.uuid4().hex}"

    def count():
        db = _db()
        try:
            return (db.query(models.DeviceSyncRecord)
                    .filter_by(device_id=device_id).count())
        finally:
            db.close()

    first = client.post("/api/v1/sync/sessions", headers={
        **headers, "Idempotency-Key": key}, json=payload)
    assert first.status_code == 200, first.text
    replay = client.post("/api/v1/sync/sessions", headers={
        **headers, "Idempotency-Key": key}, json=payload)
    assert replay.status_code == 200 and replay.json() == first.json()
    assert count() == 1  # no double-counted second row

    # Same key, different payload: reuse conflict, still one row.
    changed = client.post("/api/v1/sync/sessions", headers={
        **headers, "Idempotency-Key": key},
        json={**payload, "operations_applied": 99})
    assert changed.status_code == 422
    assert count() == 1

    # A new key is a genuinely new session; no key records as before.
    assert client.post("/api/v1/sync/sessions", headers={
        **headers, "Idempotency-Key": f"{key}-2"},
        json=payload).status_code == 200
    assert client.post("/api/v1/sync/sessions", headers=headers,
                       json=payload).status_code == 200
    assert count() == 3
