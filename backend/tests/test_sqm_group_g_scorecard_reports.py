"""GROUP G: scorecard / reports S1-S4 / genealogy regressions.

Repeat-score scope (part/category/period end), category
pass-through in list, tier distribution before tier filter but
after supplier filter, decided_at period consistency, expired
lot consistency, NaN/bool config weights, cached tier refresh
on IQC decide, demo disclaimer only for demo configs, genealogy
LIKE escaping + truncation flag/total, report filters apply or
422, S2 decided month, S3 decided-only + label normalization,
S4 GET with no sweep side effect, PDF wrapping/unicode fallback.
Synthetic data only; conftest uses a temp DB.
"""
import base64
import re
import uuid
import zlib
from datetime import date, datetime, timedelta, timezone

import pytest

from tests.conftest import auth, login
from tests.test_sqm_phase1 import add_asl, approve_supplier, \
    make_part, make_supplier
from tests.test_sqm_phase3_scorecard_scar import issue_scar, \
    setup_supplier


@pytest.fixture(scope="module")
def store(client, tokens):
    return login(client, "store01")


def sh(store):
    return {"Authorization": f"Bearer {store['access_token']}"}


def decide(client, tokens, store, supplier, part, batch_no, *,
           ok=True, category="RAW_MATERIAL", label="Width",
           mandatory=True):
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json={
        "client_event_id": f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"],
        "lines": [{"part_id": part["id"],
                   "material_category": category,
                   "supplier_batch_no": batch_no,
                   "qty_received": 100, "unit": "NOS"}]})
    assert r.status_code == 201, r.text
    batch = r.json()["batches"][0]
    r = client.post("/api/v1/sqm/iqc",
                    headers=auth(tokens, "inspector01"),
                    json={"batch_id": batch["id"], "sample_qty": 10})
    assert r.status_code == 201, r.text
    iqc = r.json()
    results = [{"check_label": label, "is_mandatory": mandatory,
                "verdict": "OK" if ok else "NG"}]
    if not mandatory:
        # A mandatory OK line alongside: non-mandatory NG holds.
        results.append({"check_label": "Packing",
                        "is_mandatory": True, "verdict": "OK"})
    r = client.put(f"/api/v1/sqm/iqc/{iqc['id']}/results",
                   headers=auth(tokens, "inspector01"), json={
                       "results": results,
                       "sample_qty": 10, "inspected_qty": 10,
                       "rejected_qty": 0 if (ok or not mandatory) else 2})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/sqm/iqc/{iqc['id']}/submit",
                    headers=auth(tokens, "inspector01"), json={})
    assert r.status_code == 200, r.text
    return batch, r.json()


def card(client, tokens, supplier, **params):
    r = client.get(
        f"/api/v1/sqm/suppliers/{supplier['id']}/scorecard",
        headers=auth(tokens, "qe01"), params=params)
    assert r.status_code == 200, r.text
    return r.json()


def set_dates(batch_id, *, decided=None, created=None, expiry=None,
              status=None):
    from app import sqm_models as sm
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        batch = db.get(sm.MaterialBatch, uuid.UUID(batch_id))
        if created:
            batch.created_at = created
        if expiry:
            batch.expiry_date = expiry
        if status:
            batch.iqc_status = status
        if decided:
            for iqc in db.query(sm.IqcInspection).filter_by(
                    batch_id=batch.id).all():
                iqc.decided_at = decided
        db.commit()
    finally:
        db.close()


def utc(y, m, d):
    return datetime(y, m, d, 10, tzinfo=timezone.utc)


def test_repeat_scope_period_end_and_decided_at(
        client, tokens, store):
    supplier, part_a = setup_supplier(client, tokens, "GG1")
    part_b = make_part(client, tokens, "GG1B")
    r = add_asl(client, tokens, supplier, part_b,
                category="PACKAGING", approval_status="APPROVED",
                inspection_mode="NORMAL")
    assert r.status_code == 201, r.text
    # All received in December, decided in January/February:
    # period membership must follow decided_at, not created_at.
    b1, _ = decide(client, tokens, store, supplier, part_a,
                   "GG1-A-NG-1", ok=False)
    b2, _ = decide(client, tokens, store, supplier, part_b,
                   "GG1-B-NG", ok=False, category="PACKAGING")
    b3, _ = decide(client, tokens, store, supplier, part_a,
                   "GG1-A-NG-2", ok=False)
    set_dates(b1["id"], decided=utc(2026, 1, 10),
              created=utc(2025, 12, 20))
    set_dates(b2["id"], decided=utc(2026, 1, 12),
              created=utc(2025, 12, 20))
    set_dates(b3["id"], decided=utc(2026, 2, 10),
              created=utc(2025, 12, 20))
    jan = {"date_from": "2026-01-01", "date_to": "2026-01-31"}
    # December (created month): nothing decided there.
    dec = card(client, tokens, supplier, date_from="2025-12-01",
               date_to="2025-12-31")
    assert dec["decided_lots"] == 0
    # January, part A only: the February reject is after period
    # end and the packaging reject is out of scope.
    a = card(client, tokens, supplier, part_id=part_a["id"], **jan)
    assert a["decided_lots"] == 1 and a["rejected_lots"] == 1
    assert a["recent_rejected_lots"] == 1
    # Category scopes the repeat score the same way.
    raw = card(client, tokens, supplier,
               category="RAW_MATERIAL", **jan)
    assert raw["recent_rejected_lots"] == 1
    pack = card(client, tokens, supplier, category="PACKAGING",
                **jan)
    assert pack["decided_lots"] == 1
    assert pack["recent_rejected_lots"] == 1
    # Unscoped January: both January rejects, not February's.
    both = card(client, tokens, supplier, **jan)
    assert both["decided_lots"] == 2
    assert both["recent_rejected_lots"] == 2
    # S2 buckets by decided month (2026-01), not created month.
    r = client.get("/api/v1/sqm/reports/S2",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"],
                           "date_from": "2025-12-01",
                           "date_to": "2026-01-31"})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert [(row["month"], row["rejected_lots"]) for row in rows] \
        == [("2026-01", 2)]


def test_list_category_passthrough_and_tier_distribution(
        client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GG2")
    r = add_asl(client, tokens, supplier, part,
                category="PACKAGING", approval_status="APPROVED",
                inspection_mode="NORMAL")
    assert r.status_code == 201, r.text
    for i in range(5):
        decide(client, tokens, store, supplier, part, f"GG2-OK-{i}")
    for i in range(3):
        decide(client, tokens, store, supplier, part, f"GG2-NG-{i}",
               ok=False, category="PACKAGING")
    # Unscoped: 3 rejects -> CRITICAL. RAW-scoped list card must
    # be computed on RAW lots only (5 accepted -> Tier A), not
    # merely list the supplier because it has a RAW ASL row.
    assert card(client, tokens, supplier)["tier"] == "CRITICAL"
    r = client.get("/api/v1/sqm/suppliers/reports",
                   headers=auth(tokens, "qe01"),
                   params={"category": "RAW_MATERIAL"})
    assert r.status_code == 200, r.text
    mine = [c for c in r.json()["data"]
            if c["supplier_id"] == supplier["id"]]
    assert mine and mine[0]["decided_lots"] == 5
    assert mine[0]["tier"] == "A"
    # Tier distribution: after supplier filter, before tier
    # filter. Filtering this CRITICAL supplier to tier=A returns
    # no rows but the distribution still counts the supplier.
    r = client.get("/api/v1/sqm/reports/S1",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"],
                           "tier": "A"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == []
    dist = body["summary"]["tier_distribution"]
    assert dist["CRITICAL"] == 1 and sum(dist.values()) == 1


def test_expired_lot_consistency(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GG3")
    batches = [decide(client, tokens, store, supplier, part,
                      f"GG3-OK-{i}")[0] for i in range(5)]
    # Accepted lot whose expiry has passed but whose status was
    # never flipped by a release attempt.
    set_dates(batches[0]["id"],
              expiry=date.today() - timedelta(days=1))
    before = card(client, tokens, supplier)
    assert before["accepted_lots"] == 4
    assert before["expired_lots"] == 1
    assert before["total_lots"] == (
        before["decided_lots"] + before["pending_lots"]
        + before["on_hold_lots"] + before["expired_lots"])
    # Flipping the stored status changes nothing.
    set_dates(batches[0]["id"], status="EXPIRED")
    after = card(client, tokens, supplier)
    assert after["accepted_lots"] == before["accepted_lots"]
    assert after["expired_lots"] == 1
    assert after["inspected_qty"] == before["inspected_qty"] == 40
    # S2 agrees: 4 decided accepted, expired lot absent.
    r = client.get("/api/v1/sqm/reports/S2",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"]})
    assert r.status_code == 200, r.text
    assert sum(row["decided_lots"] for row in r.json()["rows"]) == 4
    dash = client.get("/api/v1/sqm/dashboard-summary",
                      headers=auth(tokens, "qe01")).json()
    assert dash["expired_lots"] >= 1


def test_nan_bool_weights_rejected(client, tokens):
    from app.deps import ApiError
    from app.sqm_service import _num
    for bad in (True, False, float("nan"), float("inf"), "nan"):
        with pytest.raises(ApiError):
            _num({"acceptance_weight": bad}, "acceptance_weight",
                 60, lo=0, hi=100)
    for payload in ({"acceptance_weight": True},
                    {"min_lots": True},
                    {"is_demo": "yes"}):
        r = client.post("/api/v1/sqm/scorecard-config",
                        headers=auth(tokens, "qm01"), json=payload)
        assert r.status_code == 422, (payload, r.text)
    # Raw JSON NaN/Infinity literals (httpx json= refuses them).
    for raw in ('{"acceptance_weight": NaN}',
                '{"acceptance_weight": Infinity}',
                '{"acceptance_weight": "NaN"}'):
        r = client.post(
            "/api/v1/sqm/scorecard-config",
            headers={**auth(tokens, "qm01"),
                     "Content-Type": "application/json"},
            content=raw)
        assert r.status_code == 422, (raw, r.text)


def test_cached_tier_refresh_on_iqc_decide(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GG5")
    for i in range(3):
        decide(client, tokens, store, supplier, part, f"GG5-NG-{i}",
               ok=False)
    # No recompute call: the cache moved with the decisions.
    r = client.get("/api/v1/sqm/suppliers",
                   headers=auth(tokens, "inspector01"),
                   params={"tier": "CRITICAL"})
    assert r.status_code == 200, r.text
    mine = [s for s in r.json()["data"]
            if s["id"] == supplier["id"]]
    assert mine and mine[0]["quality_tier"] == "CRITICAL"


def test_s3_decided_only_label_normalize(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GG6")
    for i, label in enumerate(("Width", " width ", "WIDTH")):
        decide(client, tokens, store, supplier, part, f"GG6-NG-{i}",
               ok=False, label=label)
    # Non-mandatory NG -> ON_HOLD: not decided, never in pareto.
    _b, held = decide(client, tokens, store, supplier, part,
                      "GG6-HOLD", ok=False, label="Width",
                      mandatory=False)
    assert held["verdict"] == "ON_HOLD"
    r = client.get("/api/v1/sqm/reports/S3",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"]})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["ng_count"] == 3
    assert rows[0]["defect"].strip().lower() == "width"
    assert rows[0]["cumulative_pct"] == 100.0


def test_report_filters_apply_or_422(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GG7")
    _b, bad = decide(client, tokens, store, supplier, part,
                     "GG7-NG", ok=False)
    scar = issue_scar(client, tokens, bad).json()
    for code, params in (
            ("S1", {"severity": "MAJOR"}), ("S1", {"months": 6}),
            ("S2", {"tier": "A"}), ("S2", {"status": "OPEN"}),
            ("S3", {"severity": "MAJOR"}), ("S3", {"tier": "B"}),
            ("S4", {"tier": "A"}), ("S4", {"months": 3}),
            ("S4", {"status": "BOGUS"}),
            ("S2", {"category": "BOGUS"})):
        r = client.get(f"/api/v1/sqm/reports/{code}",
                       headers=auth(tokens, "qe01"), params=params)
        assert r.status_code == 422, (code, params, r.text)
    # Supported filters actually apply.
    r = client.get("/api/v1/sqm/reports/S4",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"],
                           "severity": "MINOR",
                           "part_id": part["id"],
                           "category": "RAW_MATERIAL"})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert [row["reference"] for row in rows] == [scar["ncr_number"]]
    r = client.get("/api/v1/sqm/reports/S4",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"],
                           "status": "HOLD"})
    assert r.status_code == 200, r.text
    assert r.json()["rows"]
    assert all(row["kind"] == "HOLD_LOT"
               for row in r.json()["rows"])
    r = client.get("/api/v1/sqm/reports/S1",
                   headers=auth(tokens, "qe01"),
                   params={"supplier_id": supplier["id"],
                           "status": "BLOCKED"})
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == []


def test_s4_get_no_sweep_side_effect(client, tokens, store):
    from app import ncr_models as nm
    from app import sqm_models as sm
    from app.database import SessionLocal
    supplier, part = setup_supplier(client, tokens, "GG8")
    _b, bad = decide(client, tokens, store, supplier, part,
                     "GG8-NG", ok=False)
    scar = issue_scar(client, tokens, bad).json()
    db = SessionLocal()
    try:
        record = db.get(nm.NcrRecord, uuid.UUID(scar["id"]))
        record.supplier_response_due_at = (
            datetime.now(timezone.utc) - timedelta(days=2))
        db.commit()
        before = db.query(sm.SqmNotificationOutbox).filter_by(
            ncr_id=uuid.UUID(scar["id"])).count()
    finally:
        db.close()
    assert before == 0
    for _ in range(2):
        r = client.get("/api/v1/sqm/reports/S4",
                       headers=auth(tokens, "qe01"),
                       params={"supplier_id": supplier["id"]})
        assert r.status_code == 200, r.text
        assert r.json()["summary"]["overdue_scars"] == 1
    db = SessionLocal()
    try:
        after = db.query(sm.SqmNotificationOutbox).filter_by(
            ncr_id=uuid.UUID(scar["id"])).count()
    finally:
        db.close()
    assert after == 0  # GET never enqueued/dispatched reminders
    r = client.post("/api/v1/sqm/scars/overdue-sweep",
                    headers=auth(tokens, "qe01"), json={})
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        assert db.query(sm.SqmNotificationOutbox).filter_by(
            ncr_id=uuid.UUID(scar["id"])).count() == 2
    finally:
        db.close()


def test_genealogy_escape_and_truncation(client, tokens, store):
    supplier, part = setup_supplier(client, tokens, "GG9")
    lines = [{"part_id": part["id"],
              "material_category": "RAW_MATERIAL",
              "supplier_batch_no": name, "qty_received": 10,
              "unit": "NOS"}
             for name in ("GG9%_LIT", "GG9X_LIT")]
    lines += [{"part_id": part["id"],
               "material_category": "RAW_MATERIAL",
               "supplier_batch_no": "GG9-TRUNC", "qty_received": 1,
               "unit": "NOS"} for _ in range(55)]
    r = client.post("/api/v1/sqm/grn", headers=sh(store), json={
        "client_event_id": f"grn-{uuid.uuid4()}",
        "supplier_id": supplier["id"], "lines": lines})
    assert r.status_code == 201, r.text
    # % and _ in the needle match literally: only the % lot.
    r = client.get("/api/v1/sqm/traceability",
                   headers=auth(tokens, "qe01"),
                   params={"batch_no": "9%_L"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and body["truncated"] is False
    assert body["trees"][0]["batch"]["supplier_batch_no"] \
        == "GG9%_LIT"
    # 55 exact matches: cap is explicit, never silent.
    r = client.get("/api/v1/sqm/traceability",
                   headers=auth(tokens, "qe01"),
                   params={"batch_no": "GG9-TRUNC"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 55
    assert body["matches"] == 50 and body["limit"] == 50
    assert body["truncated"] is True
    assert body["impact"]["total_lots"] == 55


def _pdf_text(pdf):
    text = b""
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf,
                             re.S):
        try:
            text += zlib.decompress(base64.a85decode(
                match.group(1).strip(), adobe=True)) + b"\n"
        except Exception:
            continue
    return text


def test_pdf_wrapping_and_unicode_fallback():
    from app.sqm_service import build_table_pdf
    pdf = build_table_pdf(
        "Supplier report " + "long title " * 20,
        ["field", "value"],
        [{"field": "Problem",
          "value": "lorem ipsum dolor sit amet " * 40 + "TAILWORD"},
         {"field": "Token", "value": "X" * 500 + "ENDTOKEN"},
         {"field": "Hindi", "value": "हिन्दी ₹500 ✓"}],
        disclaimer="Demo disclaimer " * 30)
    assert pdf.startswith(b"%PDF")
    text = _pdf_text(pdf)
    assert b"TAILWORD" in text       # wrapped, not truncated
    assert b"ENDTOKEN" in text       # long token hard-wrapped
    assert b"Rs." in text and b"OK" in text
    assert b"not available in" in text  # unicode fallback note


def test_demo_disclaimer_only_for_demo(client, tokens, store):
    supplier, _part = setup_supplier(client, tokens, "GG10")
    r = client.post("/api/v1/sqm/scorecard-config",
                    headers=auth(tokens, "qm01"),
                    json={"is_demo": False, "sop_ref": "SOP-GG-1"})
    assert r.status_code == 201, r.text
    try:
        assert "DEMO" not in r.json()["disclaimer"]
        assert "DEMO" not in card(
            client, tokens, supplier)["disclaimer"]
        report = client.get("/api/v1/sqm/reports/S1",
                            headers=auth(tokens, "qe01")).json()
        assert report["config_is_demo"] is False
        assert "DEMO" not in report["disclaimer"]
        pdf = client.get(
            f"/api/v1/sqm/suppliers/{supplier['id']}/report-pdf",
            headers=auth(tokens, "qe01"))
        assert b"DEMO defaults" not in _pdf_text(pdf.content)
    finally:
        # Restore a demo config for any later module state.
        r = client.post("/api/v1/sqm/scorecard-config",
                        headers=auth(tokens, "qm01"),
                        json={"is_demo": True})
        assert r.status_code == 201, r.text
        assert "DEMO" in r.json()["disclaimer"]
