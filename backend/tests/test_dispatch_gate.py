"""Module 1: Dispatch & Label Verification Gate.

Fail-closed 3-way check (label vs picklist, release gate FPA/IQC,
quarantine holds), idempotent scans, QM four-eyes waiver, close
gate, RBAC (Inspector/Admin never verify, waiver QM only).
Synthetic data in the isolated test DB only.
"""
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from tests.conftest import auth, login
from tests.test_repeat_defect_warning_change_trigger import (
    _db, _machine_part, make_inspection)


@pytest.fixture(scope="module")
def store_headers(client, tokens):
    return {"Authorization":
            f"Bearer {login(client, 'store01')['access_token']}"}


def fresh(tag, lot="DSP-LOT-001", valid_hours=10):
    """Machine+part+rev with an APPROVED still-valid FPA for `lot`."""
    db = _db()
    try:
        machine, part, rev = _machine_part(db, tag)
        insp = make_inspection(
            db, machine, rev, status="APPROVED",
            submitted_at=datetime.now(timezone.utc)
            - timedelta(hours=1))
        insp.batch_lot = lot
        insp.valid_until = datetime.now(timezone.utc) + timedelta(
            hours=valid_hours)
        db.commit()
        return machine.id, part.id, rev.id, part.part_number
    finally:
        db.close()


def create_session(client, headers, part_id, rev_id, qty=100, **over):
    body = {"customer_name": "OEM Alpha", "dock_code": "DOCK-1",
            "expected_part_id": str(part_id),
            "expected_revision_id": str(rev_id),
            "expected_qty": qty}
    body.update(over)
    return client.post("/api/v1/dispatch/sessions", headers=headers,
                       json=body)


def scan(client, headers, session_id, lot, label, event=None):
    return client.post(
        f"/api/v1/dispatch/sessions/{session_id}/scan",
        headers=headers,
        json={"client_event_id": event or f"evt-{uuid.uuid4().hex}",
              "internal_lot_code": lot,
              "customer_label_raw": label})


def codes(resp):
    return [r["code"] for r in resp.json()["blocking_reasons"]]


def test_happy_path_ok_verified_close_and_pdf(client, tokens,
                                              store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPOK")
    r = create_session(client, store_headers, part_id, rev_id, qty=100)
    assert r.status_code == 201, r.text
    session = r.json()
    assert re.fullmatch(r"DSP-\d{4}-\d{4}", session["dispatch_no"])
    assert session["status"] == "OPEN"
    assert session["pills"] == {"fpa": None, "qty": None,
                                 "label": None, "hold": None}
    sid = session["id"]

    r = scan(client, store_headers, sid, "DSP-LOT-001",
             f"{part_no}|Rev A|60")
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "OK", r.text
    assert r.json()["blocking_reasons"] == []
    assert r.json()["session"]["status"] == "OPEN"
    assert r.json()["session"]["cleared_qty"] == 60
    assert r.json()["session"]["pills"] == {
        "fpa": True, "qty": True, "label": True, "hold": True}

    # Close while short is blocked.
    r = client.post(f"/api/v1/dispatch/sessions/{sid}/close",
                    headers=store_headers)
    assert r.status_code == 409, r.text

    r = scan(client, store_headers, sid, "DSP-LOT-001",
             f"PART={part_no};REV=A;QTY=40")
    assert r.json()["verdict"] == "OK", r.text
    assert r.json()["session"]["status"] == "VERIFIED"

    r = client.post(f"/api/v1/dispatch/sessions/{sid}/close",
                    headers=store_headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED"
    # Close replay is idempotent; scan after close is 409.
    r = client.post(f"/api/v1/dispatch/sessions/{sid}/close",
                    headers=store_headers)
    assert r.status_code == 200 and r.json()["duplicate"] is True
    r = scan(client, store_headers, sid, "DSP-LOT-001",
             f"{part_no}|A|1")
    assert r.status_code == 409, r.text

    pdf = client.get(f"/api/v1/dispatch/sessions/{sid}/pdf",
                     headers=auth(tokens, "admin"))
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")
    assert session["dispatch_no"].encode() in pdf.content


def test_rbac_inspector_admin_never_verify_qe_qm_store_can(
        client, tokens, store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPRBAC")
    for who in ("inspector01", "admin"):
        r = create_session(client, auth(tokens, who), part_id, rev_id)
        assert r.status_code == 403, (who, r.text)
    r = create_session(client, auth(tokens, "qe01"), part_id, rev_id)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    for who in ("inspector01", "admin"):
        r = scan(client, auth(tokens, who), sid, "DSP-LOT-001",
                 f"{part_no}|A|10")
        assert r.status_code == 403, (who, r.text)
        r = client.post(f"/api/v1/dispatch/sessions/{sid}/close",
                        headers=auth(tokens, who))
        assert r.status_code == 403, (who, r.text)
    # Admin view-only read works; inspector own/view sees nothing of
    # a session they did not create (404, no existence leak).
    r = client.get(f"/api/v1/dispatch/sessions/{sid}",
                   headers=auth(tokens, "admin"))
    assert r.status_code == 200, r.text
    r = client.get(f"/api/v1/dispatch/sessions/{sid}",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 404, r.text
    r = client.get("/api/v1/dispatch/sessions",
                   headers=auth(tokens, "inspector01"))
    assert r.status_code == 200
    assert all(s["id"] != sid for s in r.json()["data"])


def test_block_reasons_part_rev_qty_unparseable_no_fpa(
        client, tokens, store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPBLOCK")
    sid = create_session(client, store_headers, part_id, rev_id,
                         qty=50).json()["id"]
    r = scan(client, store_headers, sid, "DSP-LOT-001",
             "WRONG-PART|A|10")
    assert r.json()["verdict"] == "BLOCK"
    assert "PART_MISMATCH" in codes(r)
    r = scan(client, store_headers, sid, "DSP-LOT-001",
             f"{part_no}|B|10")
    assert "REV_MISMATCH" in codes(r)
    assert r.json()["session"]["status"] == "BLOCKED"
    assert r.json()["session"]["pills"]["label"] is False
    r = scan(client, store_headers, sid, "DSP-LOT-001",
             f"{part_no}|A|51")
    assert "QTY_EXCEEDS_EXPECTED" in codes(r)
    r = scan(client, store_headers, sid, "DSP-LOT-001", "garbage!!")
    assert "LABEL_UNPARSEABLE" in codes(r)
    # Unknown lot: no approved FPA for that batch -> fail-closed.
    r = scan(client, store_headers, sid, "DSP-LOT-UNKNOWN",
             f"{part_no}|A|10")
    assert r.json()["verdict"] == "BLOCK"
    assert "NO_APPROVED_FPA" in codes(r)
    # Blank lot code blocks even with a perfect label.
    r = scan(client, store_headers, sid, "", f"{part_no}|A|10")
    assert "LOT_CODE_MISSING" in codes(r)


def test_expired_fpa_blocks(client, store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPEXP", lot="DSP-LOT-EXP",
                                         valid_hours=-1)
    sid = create_session(client, store_headers, part_id, rev_id
                         ).json()["id"]
    r = scan(client, store_headers, sid, "DSP-LOT-EXP",
             f"{part_no}|A|10")
    assert r.json()["verdict"] == "BLOCK"
    assert "FPA_EXPIRED" in codes(r)
    assert r.json()["session"]["pills"]["fpa"] is False


def test_quarantine_hold_blocks_with_tag(client, tokens,
                                         store_headers):
    machine_id, part_id, rev_id, part_no = fresh("DSPQ")
    hold = client.post("/api/v1/containment",
                       headers=auth(tokens, "inspector01"), json={
                           "client_event_id": f"evt-{uuid.uuid4().hex}",
                           "machine_id": str(machine_id),
                           "part_id": str(part_id),
                           "part_revision_id": str(rev_id),
                           "batch_lot": "DSP-LOT-001",
                           "qty_initial": 40, "qty_unit": "PCS",
                           "current_location": "Red Cage B2",
                           "reason": "NG flash on first piece"})
    assert hold.status_code == 201, hold.text
    tag = hold.json()["hold_tag_no"]
    sid = create_session(client, store_headers, part_id, rev_id
                         ).json()["id"]
    r = scan(client, store_headers, sid, "DSP-LOT-001",
             f"{part_no}|A|10")
    assert r.json()["verdict"] == "BLOCK"
    assert "QUARANTINE_HOLD_OPEN" in codes(r)
    reason = next(x for x in r.json()["blocking_reasons"]
                  if x["code"] == "QUARANTINE_HOLD_OPEN")
    assert tag in reason["message"]
    assert reason["hold_tag_nos"] == [tag]
    assert r.json()["session"]["pills"]["hold"] is False


def test_idempotent_replay_and_event_mismatch(client, store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPIDEM")
    sid = create_session(client, store_headers, part_id, rev_id,
                         qty=100).json()["id"]
    event = f"evt-{uuid.uuid4().hex}"
    first = scan(client, store_headers, sid, "DSP-LOT-001",
                 f"{part_no}|A|30", event=event)
    assert first.json()["verdict"] == "OK"
    replay = scan(client, store_headers, sid, "DSP-LOT-001",
                  f"{part_no}|A|30", event=event)
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True
    assert replay.json()["id"] == first.json()["id"]
    assert replay.json()["session"]["cleared_qty"] == 30
    assert replay.json()["session"]["scan_count"] == 1
    # Same event id, different payload -> 409, never false success.
    clash = scan(client, store_headers, sid, "DSP-LOT-001",
                 f"{part_no}|A|31", event=event)
    assert clash.status_code == 409, clash.text


def test_waiver_qm_four_eyes_reason_expiry_and_close(
        client, tokens, store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPWAIVE")
    sid = create_session(client, auth(tokens, "qm01"), part_id,
                         rev_id, qty=10).json()["id"]
    # QM scans a wrong-rev box -> BLOCK.
    blocked = scan(client, auth(tokens, "qm01"), sid, "DSP-LOT-001",
                   f"{part_no}|B|10")
    assert blocked.json()["verdict"] == "BLOCK"
    scan_id = blocked.json()["id"]
    expiry = (datetime.now(timezone.utc)
              + timedelta(hours=4)).isoformat()
    # QE / Store / Admin cannot waive (QM only).
    for headers in (auth(tokens, "qe01"), store_headers,
                    auth(tokens, "admin")):
        r = client.post(f"/api/v1/dispatch/scans/{scan_id}/waive",
                        headers=headers,
                        json={"reason": "Customer approved rev B "
                                        "deviation in writing",
                              "expires_at": expiry})
        assert r.status_code == 403, r.text
    # Scanner QM cannot waive own scan (four-eyes).
    r = client.post(f"/api/v1/dispatch/scans/{scan_id}/waive",
                    headers=auth(tokens, "qm01"),
                    json={"reason": "Customer approved rev B "
                                    "deviation in writing",
                          "expires_at": expiry})
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "FOUR_EYES_VIOLATION"
    # Close with unresolved BLOCK is refused.
    r = client.post(f"/api/v1/dispatch/sessions/{sid}/close",
                    headers=auth(tokens, "qm01"))
    assert r.status_code == 409, r.text

    # A different scanner's BLOCK can be waived by QM; short reason
    # and past expiry are 422 first.
    blocked2 = scan(client, store_headers, sid, "DSP-LOT-001",
                    f"{part_no}|B|10")
    scan2 = blocked2.json()["id"]
    r = client.post(f"/api/v1/dispatch/scans/{scan2}/waive",
                    headers=auth(tokens, "qm01"),
                    json={"reason": "too short",
                          "expires_at": expiry})
    assert r.status_code == 422, r.text
    r = client.post(
        f"/api/v1/dispatch/scans/{scan2}/waive",
        headers=auth(tokens, "qm01"),
        json={"reason": "Customer approved rev B deviation in writing",
              "expires_at": (datetime.now(timezone.utc)
                             - timedelta(hours=1)).isoformat()})
    assert r.status_code == 422, r.text
    r = client.post(
        f"/api/v1/dispatch/scans/{scan2}/waive",
        headers=auth(tokens, "qm01"),
        json={"reason": "Customer approved rev B deviation in writing",
              "expires_at": expiry})
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "WAIVED"
    assert r.json()["waiver"]["reason"].startswith("Customer")
    # Double waiver -> 409.
    r = client.post(
        f"/api/v1/dispatch/scans/{scan2}/waive",
        headers=auth(tokens, "qm01"),
        json={"reason": "Customer approved rev B deviation in writing",
              "expires_at": expiry})
    assert r.status_code == 409, r.text


def test_waiver_db_check_four_eyes_and_reason_len(client, tokens,
                                                  store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPCHECK")
    sid = create_session(client, store_headers, part_id, rev_id
                         ).json()["id"]
    blocked = scan(client, store_headers, sid, "DSP-LOT-001",
                   f"{part_no}|B|10").json()
    db = _db()
    try:
        from app import dispatch_models as dm
        scan_row = db.get(dm.DispatchScan, uuid.UUID(blocked["id"]))
        db.add(dm.DispatchWaiver(
            scan_id=scan_row.id,
            reason="self waiver must fail at DB layer",
            approved_by=scan_row.scanned_by,
            scanned_by=scan_row.scanned_by,
            expires_at=datetime.now(timezone.utc)
            + timedelta(hours=2)))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_list_cursor_filters_and_summary(client, store_headers):
    _m, part_id, rev_id, _pn = fresh("DSPLIST")
    ids = []
    for i in range(3):
        r = create_session(client, store_headers, part_id, rev_id,
                           dock_code="DOCK-LIST",
                           customer_name=f"List Customer {i}")
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    page1 = client.get(
        "/api/v1/dispatch/sessions?dock_code=DOCK-LIST&limit=2",
        headers=store_headers).json()
    assert len(page1["data"]) == 2
    assert page1["next_cursor"]
    assert page1["summary"]["open"] >= 3
    page2 = client.get(
        "/api/v1/dispatch/sessions?dock_code=DOCK-LIST&limit=2"
        f"&cursor={page1['next_cursor']}",
        headers=store_headers).json()
    seen = {s["id"] for s in page1["data"] + page2["data"]}
    assert set(ids) <= seen
    assert not ({s["id"] for s in page1["data"]}
                & {s["id"] for s in page2["data"]})
    bad = client.get("/api/v1/dispatch/sessions?cursor=not-a-cursor",
                     headers=store_headers)
    assert bad.status_code == 422, bad.text
    bad = client.get("/api/v1/dispatch/sessions?status=NOPE",
                     headers=store_headers)
    assert bad.status_code == 422, bad.text


def test_label_parser_shapes():
    from app.dispatch_service import parse_customer_label
    assert parse_customer_label("PN-1|Rev B|500") == {
        "part_no": "PN-1", "rev": "B", "qty": 500}
    assert parse_customer_label("PART=pn-1;REV=b;QTY=500 PCS") == {
        "part_no": "PN-1", "rev": "B", "qty": 500}
    assert parse_customer_label(
        '{"part_no": "PN-1", "rev": "B", "qty": 500}') == {
        "part_no": "PN-1", "rev": "B", "qty": 500}
    assert parse_customer_label("nonsense") == {
        "part_no": None, "rev": None, "qty": None}
    assert parse_customer_label("") == {
        "part_no": None, "rev": None, "qty": None}
    assert parse_customer_label("PN-1|B|0")["qty"] is None
    assert parse_customer_label("PN-1|B|-5")["qty"] is None


def test_ai_extractor_allowlist_and_role_scope(client, store_headers):
    _m, part_id, rev_id, part_no = fresh("DSPAI")
    sid = create_session(client, store_headers, part_id, rev_id
                         ).json()["id"]
    blocked = scan(client, store_headers, sid, "DSP-LOT-001",
                   f"{part_no}|B|10").json()
    from app.ai.extractors import ENTITY_SOURCE_TYPE, EXTRACTORS
    from app.ai.models import ROLE_SCOPE_BY_SOURCE
    assert "dispatch_scan" in EXTRACTORS
    assert ENTITY_SOURCE_TYPE["dispatch_scan"] == "DISPATCH_SCAN"
    scope = ROLE_SCOPE_BY_SOURCE["DISPATCH_SCAN"]
    assert "STORE_RECEIVER" in scope
    assert "INSPECTOR" not in scope
    db = _db()
    try:
        doc = EXTRACTORS["dispatch_scan"](db, blocked["id"])
        assert doc is not None
        assert doc.source_type == "DISPATCH_SCAN"
        assert "REV_MISMATCH" in doc.text
        assert "INSPECTOR" not in doc.role_scope
        assert ",STORE_RECEIVER," in doc.role_scope
    finally:
        db.close()
