"""Load-test fixes (agent D): batched gauge-usage clear, single
barcode duplicate probe, bounded free-text fields, barcode-lookup
detail cap, reference-data ETag/304, dashboard fingerprint without
the 200k-row checkpoint count()."""
import uuid
from contextlib import contextmanager

from sqlalchemy import event

from tests.conftest import auth
from tests.test_api import _create_draft


@contextmanager
def count_statements():
    """Collect SQL statements executed against the app engine."""
    from app.database import engine
    statements = []

    def listener(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", listener)


def _put_checkpoints(client, tokens, insp, results, version):
    return client.put(
        f"/api/v1/inspections/{insp['id']}/checkpoints",
        headers=auth(tokens, "inspector01"),
        json={"results": results, "expected_version": version})


# ---- 1. checkpoints PUT: batched gauge-usage clear -------------------

def test_checkpoints_put_clear_gauge_is_one_delete(client, tokens):
    from app import models
    from app.database import SessionLocal
    from app.gauge_models import Gauge, GaugeUsage

    insp = _create_draft(client, tokens, "MLD-03")
    db = SessionLocal()
    try:
        gauge = Gauge(code=f"LOAD-{uuid.uuid4().hex[:8]}", name="Load gauge",
                      gauge_type="VERNIER")
        db.add(gauge)
        db.flush()
        rows = (db.query(models.InspectionCheckpoint)
                .filter_by(inspection_id=uuid.UUID(insp["id"]))
                .limit(3).all())
        for row in rows:
            db.add(GaugeUsage(
                gauge_id=gauge.id, inspection_id=row.inspection_id,
                checkpoint_id=row.checkpoint_id,
                inspection_checkpoint_id=row.id, snapshot={}))
        db.commit()
        assert db.query(GaugeUsage).filter_by(
            inspection_id=uuid.UUID(insp["id"])).count() == 3
    finally:
        db.close()

    # Mobile re-sends gauge_id:null for all 20 checkpoints every save.
    results = [{"checkpoint_id": c["checkpoint_id"], "result_value": "OK",
                "gauge_id": None} for c in insp["checkpoints"]]
    assert len(results) == 20
    with count_statements() as statements:
        r = _put_checkpoints(client, tokens, insp, results, insp["version"])
    assert r.status_code == 200, r.text
    deletes = [s for s in statements
               if s.lstrip().upper().startswith("DELETE")
               and "gauge_usages" in s]
    assert len(deletes) == 1, deletes  # was: one DELETE per checkpoint

    db = SessionLocal()
    try:
        assert db.query(GaugeUsage).filter_by(
            inspection_id=uuid.UUID(insp["id"])).count() == 0
    finally:
        db.close()

    # Clearing again with nothing to clear issues no DELETE at all.
    with count_statements() as statements:
        r = _put_checkpoints(client, tokens, insp, results,
                             r.json()["version"])
    assert r.status_code == 200, r.text
    deletes = [s for s in statements
               if s.lstrip().upper().startswith("DELETE")
               and "gauge_usages" in s]
    assert deletes == [], deletes


# ---- 2. barcodes PUT: one duplicate probe, one chain walk ------------

def _put_barcodes_counted(client, tokens, insp, barcodes):
    with count_statements() as statements:
        r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                       headers=auth(tokens, "inspector01"),
                       json={"barcodes": barcodes,
                             "expected_version": insp["version"]})
    assert r.status_code == 200, r.text
    probes = [s for s in statements if "normalized_value IN" in s]
    chain_walks = [s for s in statements if "inspection_revisions" in s
                   and s.lstrip().upper().startswith("SELECT")]
    return r, probes, chain_walks


def test_barcodes_put_duplicate_probe_count_is_constant(client, tokens):
    suffix = uuid.uuid4().hex[:8]
    one = _create_draft(client, tokens, "MLD-04")
    _, probes1, chain1 = _put_barcodes_counted(
        client, tokens, one,
        [{"barcode_type": "INTERNAL", "value": f"LOAD1-INT-{suffix}"}])
    three = _create_draft(client, tokens, "MLD-05")
    r, probes3, chain3 = _put_barcodes_counted(
        client, tokens, three,
        [{"barcode_type": "INTERNAL", "value": f"LOAD3-INT-{suffix}"},
         {"barcode_type": "EXTERNAL", "value": f"LOAD3-EXT-{suffix}"},
         {"barcode_type": "BIN_CARD", "value": f"LOAD3-BIN-{suffix}"}])
    assert len(probes1) == len(probes3) == 1, (probes1, probes3)
    assert len(chain1) == len(chain3) == 1, (chain1, chain3)
    assert {b["validation_status"] for b in r.json()["barcodes"]} == {"VALID"}

    # Duplicate semantics preserved: same value on an unrelated
    # inspection still warns.
    other = _create_draft(client, tokens, "MLD-06")
    r = client.put(f"/api/v1/inspections/{other['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [{"barcode_type": "INTERNAL",
                                       "value": f"LOAD3-INT-{suffix}"}],
                         "expected_version": other["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["barcodes"][0]["validation_status"] == \
        "DUPLICATE_WARNING"


# ---- 3. bounded free-text fields --------------------------------------

def test_unbounded_text_fields_now_422(client, tokens):
    insp = _create_draft(client, tokens, "MLD-07")
    cp = insp["checkpoints"][0]["checkpoint_id"]
    version = insp["version"]

    r = _put_checkpoints(client, tokens, insp,
                         [{"checkpoint_id": cp, "result_value": "NG",
                           "remark": "x" * 2001}], version)
    assert r.status_code == 422, r.text
    r = _put_checkpoints(client, tokens, insp,
                         [{"checkpoint_id": cp,
                           "result_value": "x" * 256}], version)
    assert r.status_code == 422, r.text
    # At the bound is accepted.
    r = _put_checkpoints(client, tokens, insp,
                         [{"checkpoint_id": cp, "result_value": "NG",
                           "remark": "x" * 2000}], version)
    assert r.status_code == 200, r.text
    version = r.json()["version"]

    r = client.patch(f"/api/v1/inspections/{insp['id']}",
                     headers=auth(tokens, "inspector01"),
                     json={"grade_note": "x" * 2001,
                           "expected_version": version})
    assert r.status_code == 422, r.text

    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [{
                       "barcode_type": "INTERNAL",
                       "value": f"LOAD-TXT-{uuid.uuid4().hex[:8]}",
                       "scan_source": "MANUAL",
                       "manual_reason": "x" * 501}],
                       "expected_version": version})
    assert r.status_code == 422, r.text


# ---- 4. barcode-lookup detail cap + summary opt-out -------------------

def test_barcode_lookup_detail_page_capped_summary_full(client, tokens):
    from app import models
    from app.database import SessionLocal

    insp = _create_draft(client, tokens, "MLD-08")
    suffix = uuid.uuid4().hex[:8]
    value = f"LOAD-DUP-{suffix}"
    r = client.put(f"/api/v1/inspections/{insp['id']}/barcodes",
                   headers=auth(tokens, "inspector01"),
                   json={"barcodes": [{"barcode_type": "INTERNAL",
                                       "value": value}],
                         "expected_version": insp["version"]})
    assert r.status_code == 200, r.text

    # Clone 24 more inspections carrying the same barcode (25 total).
    db = SessionLocal()
    try:
        source = db.query(models.Inspection).filter_by(
            id=uuid.UUID(insp["id"])).one()
        fields = {c.name: getattr(source, c.name)
                  for c in models.Inspection.__table__.columns}
        for n in range(24):
            clone = dict(fields)
            clone["id"] = uuid.uuid4()
            clone["inspection_number"] = f"LOAD-{suffix}-{n}"
            db.add(models.Inspection(**clone))
            db.add(models.InspectionBarcode(
                inspection_id=clone["id"], barcode_type="INTERNAL",
                value=value, normalized_value=value.upper(),
                validation_status="DUPLICATE_WARNING"))
        db.commit()
    finally:
        db.close()

    headers = auth(tokens, "qe01")
    detail = client.post(
        f"/api/v1/inspections/barcode-lookup?value={value}&limit=100",
        headers=headers)
    assert detail.status_code == 200, detail.text
    page = detail.json()
    assert len(page["data"]) == 20  # detail cap, not 25/100
    assert page["has_more"] is True and page["next_cursor"]
    assert all(len(row["barcodes"]) >= 1 for row in page["data"])

    rest = client.post(
        f"/api/v1/inspections/barcode-lookup?value={value}&limit=100"
        f"&cursor={page['next_cursor']}", headers=headers)
    assert rest.status_code == 200, rest.text
    assert len(rest.json()["data"]) == 5
    assert rest.json()["has_more"] is False

    summary = client.post(
        f"/api/v1/inspections/barcode-lookup?value={value}&limit=100"
        "&detail=false", headers=headers)
    assert summary.status_code == 200, summary.text
    rows = summary.json()["data"]
    assert len(rows) == 25
    assert all(row["checkpoints"] == [] and row["barcodes"] == []
               for row in rows)
    # Per-row: summary rows omit detail collections, so each summary
    # row is smaller than each detail row (totals differ: 25 vs 20 rows,
    # and branch-added summary fields make a raw total compare brittle).
    assert len(summary.content) / len(rows) < len(detail.content) / len(page["data"])

    # RBAC unchanged: inspector has no review_queue:read.
    denied = client.post(
        f"/api/v1/inspections/barcode-lookup?value={value}",
        headers=auth(tokens, "inspector01"))
    assert denied.status_code == 403, denied.text


# ---- 5. reference-data ETag / 304 -------------------------------------

def test_reference_data_etag_304_and_invalidation(client, tokens):
    headers = auth(tokens, "inspector01")
    first = client.get("/api/v1/sync/reference-data", headers=headers)
    assert first.status_code == 200, first.text
    etag = first.headers.get("etag")
    assert etag and etag.startswith('"')
    assert "private" in first.headers.get("cache-control", "")
    assert set(first.json()) == {"synced_at", "areas", "machines",
                                 "parts", "grades", "templates"}

    again = client.get("/api/v1/sync/reference-data",
                       headers={**headers, "If-None-Match": etag})
    assert again.status_code == 304, again.text
    assert again.content == b""
    assert again.headers.get("etag") == etag

    weak = client.get("/api/v1/sync/reference-data",
                      headers={**headers, "If-None-Match": f"W/{etag}"})
    assert weak.status_code == 304, weak.text

    # QR-visibility boundary: admin (qr_labels:manage) must not share
    # the inspector's validator.
    admin = client.get("/api/v1/sync/reference-data",
                       headers=auth(tokens, "admin"))
    assert admin.status_code == 200, admin.text
    assert admin.headers.get("etag") != etag

    # Master-data write moves the ETag; the stale validator gets 200.
    created = client.post("/api/v1/parts", headers=auth(tokens, "admin"),
                          json={"part_number":
                                f"LOAD-{uuid.uuid4().hex[:8]}",
                                "name": "Load Part", "revision_code": "A"})
    assert created.status_code == 201, created.text
    stale = client.get("/api/v1/sync/reference-data",
                       headers={**headers, "If-None-Match": etag})
    assert stale.status_code == 200, stale.text
    assert stale.headers.get("etag") != etag


# ---- 6. dashboard fingerprint: no checkpoint count, still invalidates -

def test_dashboard_cache_hit_has_no_checkpoint_count(client, tokens):
    headers = auth(tokens, "qm01")
    warm = client.get("/api/v1/dashboard/summary", headers=headers)
    assert warm.status_code == 200, warm.text
    with count_statements() as statements:
        hit = client.get("/api/v1/dashboard/summary", headers=headers)
    assert hit.status_code == 200, hit.text
    assert hit.json()["total"] == warm.json()["total"]
    checkpoint_counts = [s for s in statements
                         if "count(inspection_checkpoints" in s.lower()]
    assert checkpoint_counts == [], checkpoint_counts


def test_dashboard_cache_invalidates_on_write(client, tokens):
    headers = auth(tokens, "qm01")
    before = client.get("/api/v1/dashboard/summary", headers=headers)
    assert before.status_code == 200, before.text
    insp = _create_draft(client, tokens, "MLD-09")
    after = client.get("/api/v1/dashboard/summary", headers=headers)
    assert after.status_code == 200, after.text
    assert after.json()["total"] == before.json()["total"] + 1

    # A checkpoint edit alone (no inspection-count change) still moves
    # the fingerprint via max(inspection_checkpoints.updated_at).
    from app.database import SessionLocal
    from app.routers_platform import _dashboard_fingerprint
    db = SessionLocal()
    try:
        fp_before = _dashboard_fingerprint(db)
    finally:
        db.close()
    cp = insp["checkpoints"][0]["checkpoint_id"]
    r = _put_checkpoints(client, tokens, insp,
                         [{"checkpoint_id": cp, "result_value": "OK"}],
                         insp["version"])
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        assert _dashboard_fingerprint(db) != fp_before
    finally:
        db.close()
