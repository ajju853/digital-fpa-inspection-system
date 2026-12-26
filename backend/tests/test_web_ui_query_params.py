"""Web UI improvement pass: register server-side search/date-range and
audit-log actor names + filters."""
from tests.conftest import auth
from tests.test_api import _create_draft


def _inspections(client, tokens, **params):
    r = client.get("/api/v1/inspections", headers=auth(tokens, "qm01"),
                   params=params)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_register_search_matches_machine_code(client, tokens):
    insp = _create_draft(client, tokens)
    code = insp["machine"]["code"]
    found = _inspections(client, tokens, search=code, limit=100)
    assert found
    assert all(r["machine"]["code"] == code for r in found)


def test_register_search_matches_inspector_name(client, tokens):
    insp = _create_draft(client, tokens)
    name = insp["inspector"]["full_name"]
    found = _inspections(client, tokens, search=name, limit=100)
    assert found
    assert all(name.lower() in r["inspector"]["full_name"].lower()
               for r in found)


def test_register_search_no_match_and_literal_wildcards(client, tokens):
    assert _inspections(client, tokens, search="zzz-no-such-thing-zzz") == []
    # % must match literally, not as a wildcard returning everything.
    assert _inspections(client, tokens, search="%") == []


def test_register_date_range_filter(client, tokens):
    future = _inspections(client, tokens,
                           date_from="2999-01-01T00:00:00Z",
                           date_to="2999-12-31T00:00:00Z")
    assert future == []
    wide = _inspections(client, tokens,
                         date_from="2000-01-01T00:00:00Z",
                         date_to="2999-12-31T00:00:00Z", limit=5)
    # Drafts have no submitted_at, so only submitted rows can match.
    assert all(r["submitted_at"] for r in wide)


def test_audit_logs_carry_actor_name(client, tokens):
    r = client.get("/api/v1/audit-logs", headers=auth(tokens, "admin"),
                   params={"limit": 50})
    assert r.status_code == 200, r.text
    rows = r.json()["data"]
    assert rows
    named = [row for row in rows if row["actor_id"]]
    assert named
    assert all(row["actor_name"] for row in named)
    assert all("actor_username" in row for row in rows)


def test_audit_search_by_actor_name_and_filters(client, tokens):
    r = client.get("/api/v1/audit-logs", headers=auth(tokens, "admin"),
                   params={"limit": 50})
    named = [row for row in r.json()["data"] if row["actor_name"]]
    assert named
    name = named[0]["actor_name"]
    r = client.get("/api/v1/audit-logs", headers=auth(tokens, "admin"),
                   params={"search": name, "limit": 100})
    assert r.status_code == 200, r.text
    rows = r.json()["data"]
    assert rows
    assert all(name.lower() in (row["actor_name"] or "").lower()
               or name.lower() in row["action"].lower()
               or name.lower() in row["entity_type"].lower()
               for row in rows)

    r = client.get("/api/v1/audit-logs", headers=auth(tokens, "admin"),
                   params={"actor_id": named[0]["actor_id"], "limit": 100})
    assert r.status_code == 200, r.text
    assert all(row["actor_id"] == named[0]["actor_id"]
               for row in r.json()["data"])

    r = client.get("/api/v1/audit-logs", headers=auth(tokens, "admin"),
                   params={"date_from": "2999-01-01T00:00:00Z"})
    assert r.status_code == 200, r.text
    assert r.json()["data"] == []


# --- E2E agent 4/10 gap tests: offset bounds, literal _, status combo ---

def test_offset_bounds_compare_as_instants_not_wall_clock(client, tokens):
    """Web register/audit send IST day bounds with +05:30. The bound must
    compare as the instant it denotes, not its wall-clock text: on
    SQLite an un-normalized aware datetime compares with the offset
    stripped, so 00:00+05:30 acted as midnight UTC and the register's
    "today" filter dropped every 00:00-05:29 IST submission (live repro
    2026-12-27 00:05 IST: submitted rows missing from today's range)."""
    from datetime import datetime, timedelta, timezone

    from tests.test_api import _complete_and_submit

    insp = _create_draft(client, tokens)
    r = _complete_and_submit(client, tokens, insp)
    assert r.status_code == 200, r.text
    submitted = datetime.fromisoformat(
        r.json()["submitted_at"].replace("Z", "+00:00"))
    ist = timezone(timedelta(hours=5, minutes=30))
    # Bound 1h before submission, expressed in IST wall-clock: the row
    # must be included (pre-fix the IST wall time compared > stored UTC).
    before_ist = (submitted.astimezone(ist) - timedelta(hours=1)).isoformat()
    found = _inspections(client, tokens, date_from=before_ist, limit=100)
    assert insp["id"] in [row["id"] for row in found]
    # Bound 1h before submission as date_to must exclude it.
    found = _inspections(client, tokens, date_to=before_ist, limit=100)
    assert insp["id"] not in [row["id"] for row in found]
    # Same instant in Z and +05:30 selects the same audit rows.
    def audit_ids(bound):
        resp = client.get("/api/v1/audit-logs",
                          headers=auth(tokens, "admin"),
                          params={"date_from": bound, "limit": 200})
        assert resp.status_code == 200, resp.text
        return [row["id"] for row in resp.json()["data"]]
    assert audit_ids(before_ist) == audit_ids(
        (submitted - timedelta(hours=1)).isoformat().replace("+00:00", "Z"))
    # Dashboard: +05:30 and Z spellings of one instant agree.
    def dash_total(bound):
        resp = client.get("/api/v1/dashboard/summary",
                          headers=auth(tokens, "qm01"),
                          params={"date_from": bound})
        assert resp.status_code == 200, resp.text
        return resp.json()["total"]
    assert dash_total(before_ist) == dash_total(
        (submitted - timedelta(hours=1)).isoformat().replace("+00:00", "Z")) >= 1


def test_register_search_literal_underscore_and_area(client, tokens):
    from tests.test_api import _machine, _setup_part

    part = _setup_part(client, tokens)
    machine = _machine(client, tokens, "MLD-01")
    r = client.post("/api/v1/inspections", headers=auth(tokens, "inspector01"),
                    json={"machine_id": machine["id"],
                          "part_revision_id": part["revisions"][0]["id"],
                          "batch_lot": "LOT_A_B"})
    assert r.status_code == 201, r.text
    # _ is literal: LOT_A_B matches, LOTXAXB (wildcard reading) does not.
    assert [row["batch_lot"] for row in
            _inspections(client, tokens, search="LOT_A_B")] == ["LOT_A_B"]
    assert _inspections(client, tokens, search="LOTXAXB") == []
    assert _inspections(client, tokens, search="_", limit=100)
    assert all("_" in (row["batch_lot"] or "") or
               "_" in (row["inspection_number"] or "")
               for row in _inspections(client, tokens, search="_", limit=100))


def test_register_status_combo_and_invalid_status(client, tokens):
    insp = _create_draft(client, tokens)
    combo = _inspections(client, tokens,
                         status="UNDER_REVIEW,PENDING,SUBMITTED", limit=100)
    assert insp["id"] not in [row["id"] for row in combo]  # draft excluded
    assert all(row["status"] in ("UNDER_REVIEW", "PENDING", "SUBMITTED")
               for row in combo)
    r = client.get("/api/v1/inspections", headers=auth(tokens, "qm01"),
                   params={"status": "APPROVED,BOGUS"})
    assert r.status_code == 422, r.text


def test_register_created_range_for_dashboard_kpi_window(client, tokens):
    """Dashboard KPIs count by created_at in the selected IST window;
    the KPI deep-link carries that window as created_from so the list
    reconciles with the KPI figure (previously the click dropped the
    range: 7-day KPI 6 opened a 7-row all-time list)."""
    insp = _create_draft(client, tokens)
    past = _inspections(client, tokens,
                        created_from="2000-01-01T00:00:00Z", limit=100)
    assert insp["id"] in [row["id"] for row in past]
    future = _inspections(client, tokens,
                          created_from="2999-01-01T00:00:00Z", limit=100)
    assert insp["id"] not in [row["id"] for row in future]
    # Drafts (no submitted_at) are included by created range, unlike the
    # submitted date-range filter.
    assert insp["status"] == "DRAFT"
    # Offset spelling of the same instant agrees with Z.
    from datetime import datetime, timedelta, timezone
    created = datetime.fromisoformat(
        insp["created_at"].replace("Z", "+00:00"))
    ist = timezone(timedelta(hours=5, minutes=30))
    bound_ist = (created.astimezone(ist) - timedelta(hours=1)).isoformat()
    bound_z = (created - timedelta(hours=1)).isoformat().replace(
        "+00:00", "Z")
    ids = lambda rows: [row["id"] for row in rows]
    assert ids(_inspections(client, tokens, created_from=bound_ist,
                            limit=100)) == ids(_inspections(
                                client, tokens, created_from=bound_z,
                                limit=100))
