"""SQM suppliers/ASL/GRN slice regressions (live-audit findings).

- Supplier detail open_lots must count every PENDING_IQC lot, not
  only the 50 recent_lots rows serialized alongside it.
- GRN received_at cannot be future-dated (a 2099 receipt would
  corrupt scorecard periods / FIFO / expiry); 24h clock-skew
  allowance matches the client-timestamp rule elsewhere.
- GRN received_at with an IST offset is normalized to UTC before
  storage, so an idempotent replay of the same payload replays
  (200 duplicate) instead of 409ing on its own timestamp, and the
  stored instant is the real one. Synthetic data, temp DB.
"""
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import auth, login
from tests.test_sqm_phase1 import (add_asl, approve_supplier, grn_body,
                                   make_part, make_supplier)


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def approved(client, tokens, suffix):
    part = make_part(client, tokens, suffix)
    supplier = approve_supplier(
        client, tokens, make_supplier(client, tokens,
                                      f"Slice Vendor {suffix}"))
    r = add_asl(client, tokens, supplier, part,
                approval_status="APPROVED")
    assert r.status_code == 201, r.text
    return supplier, part


def test_supplier_detail_open_lots_not_capped_at_recent_50(
        client, tokens, store):
    supplier, part = approved(client, tokens, "OL55")
    lines = [{"part_id": part["id"],
              "material_category": "RAW_MATERIAL",
              "supplier_batch_no": f"OL-{i}", "qty_received": 1}
             for i in range(55)]
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json={
        "client_event_id": f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"], "lines": lines})
    assert r.status_code == 201, r.text
    detail = client.get(f"/api/v1/sqm/suppliers/{supplier['id']}",
                        headers=auth(tokens, "qe01")).json()
    assert len(detail["recent_lots"]) == 50
    assert detail["open_lots"] == 55
    listing = client.get("/api/v1/sqm/suppliers",
                         headers=auth(tokens, "qe01"),
                         params={"search": "Slice Vendor OL55"}).json()
    assert listing["data"][0]["open_lots"] == 55


def test_grn_received_at_future_rejected(client, tokens, store):
    supplier, part = approved(client, tokens, "FUT1")
    future = (datetime.now(timezone.utc)
              + timedelta(days=2)).isoformat()
    r = client.post("/api/v1/sqm/grn", headers=sh(store),
                    json=grn_body(supplier, part,
                                  received_at=future))
    assert r.status_code == 422, r.text
    # Within the 24h device-clock-skew allowance it still receives.
    soon = (datetime.now(timezone.utc)
            + timedelta(hours=1)).isoformat()
    r = client.post("/api/v1/sqm/grn", headers=sh(store),
                    json=grn_body(supplier, part, received_at=soon))
    assert r.status_code == 201, r.text


def test_grn_received_at_ist_offset_replay_and_storage(
        client, tokens, store):
    supplier, part = approved(client, tokens, "IST1")
    ist_now = datetime.now(ZoneInfo("Asia/Kolkata")).replace(
        microsecond=0)
    body = grn_body(supplier, part,
                    received_at=ist_now.isoformat())
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json=body)
    assert r.status_code == 201, r.text
    stored = datetime.fromisoformat(r.json()["received_at"])
    if stored.tzinfo is None:
        stored = stored.replace(tzinfo=timezone.utc)
    expected = ist_now.astimezone(timezone.utc)
    assert abs((stored - expected).total_seconds()) < 2
    replay = client.post("/api/v1/sqm/grn", headers=sh(store),
                         json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["duplicate"] is True
    assert replay.json()["id"] == r.json()["id"]
