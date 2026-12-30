"""Slice F scale probe: 200 machines / 1000 parts / 10000 inspections.
Isolated temp SQLite only. Usage: python perf/scale_slice_f.py [out.json]
"""
import json, os, statistics, sys, tempfile, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
tmp = tempfile.mkdtemp(prefix="fpa-sliceF-", dir=str(BACKEND.parent))
os.environ.update({
    "DATABASE_URL": f"sqlite:///{tmp}/scale.db",
    "STORAGE_DIR": f"{tmp}/storage",
    "APP_ENV": "development", "AUTO_CREATE_SCHEMA": "1",
    "SEED_DEMO_USERS": "1", "DEMO_USER_PASSWORD": "ChangeMe@123",
    "JWT_SECRET": "slice-f-probe-only",
    "RATE_LIMIT_GLOBAL_PER_USER": "100000", "RATE_LIMIT_GLOBAL_PER_IP": "100000",
    "RATE_LIMIT_REPORT_EXPORTS_PER_USER": "1000",
    "RATE_LIMIT_REPORT_EXPORTS_PER_IP": "1000",
})

from sqlalchemy import event, func, insert, text  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app import models  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402

Base.metadata.create_all(bind=engine)
db = SessionLocal(); seed(db); db.commit()

# --- scale seed (bulk core inserts) ---
areas = db.query(models.ProductionArea).all()
machines = db.query(models.Machine).all()
need_m = 200 - len(machines)
mrows = []
for i in range(need_m):
    a = areas[i % len(areas)]
    mrows.append(dict(id=uuid.uuid4(), area_id=a.id, code=f"SCALE-M-{i:03d}",
                      name=f"Scale Machine {i}", is_active=True, version=1,
                      created_at=datetime.now(timezone.utc),
                      updated_at=datetime.now(timezone.utc)))
db.execute(insert(models.Machine), mrows)
db.execute(insert(models.MachineQrCode),
           [dict(id=uuid.uuid4(), machine_id=r["id"], payload_token=uuid.uuid4(),
                 status="ACTIVE", issued_at=datetime.now(timezone.utc),
                 created_at=datetime.now(timezone.utc),
                 updated_at=datetime.now(timezone.utc)) for r in mrows])
prows, rrows = [], []
for i in range(1000):
    pid = uuid.uuid4()
    prows.append(dict(id=pid, part_number=f"SCALE-PN-{i:04d}",
                      name=f"Scale Part {i}", is_active=True, version=1,
                      created_at=datetime.now(timezone.utc),
                      updated_at=datetime.now(timezone.utc)))
    rrows.append(dict(id=uuid.uuid4(), part_id=pid, revision_code="A",
                      is_current=True, created_at=datetime.now(timezone.utc),
                      updated_at=datetime.now(timezone.utc)))
db.execute(insert(models.Part), prows)
db.execute(insert(models.PartRevision), rrows)
# extra inspectors
insp_role = db.query(models.Role).filter_by(code="INSPECTOR").one()
from app.security import hash_password  # noqa: E402
pw = hash_password("ChangeMe@123")
urows = [dict(id=uuid.uuid4(), username=f"scale.insp{i:02d}",
              full_name=f"Scale Inspector {i}", password_hash=pw,
              is_active=True, must_change_password=False, version=1,
              token_version=0, failed_login_count=0,
              created_at=datetime.now(timezone.utc),
              updated_at=datetime.now(timezone.utc)) for i in range(20)]
db.execute(insert(models.User), urows)
db.execute(insert(models.UserRole),
           [dict(user_id=u["id"], role_id=insp_role.id,
                 created_at=datetime.now(timezone.utc),
                 updated_at=datetime.now(timezone.utc)) for u in urows])
db.commit()

machines = db.query(models.Machine).all()
machine_area = {m.id: m.area_id for m in machines}
rev_ids = [r[0] for r in db.query(models.PartRevision.id).all()]
tv = db.query(models.InspectionTemplateVersion).filter_by(status="PUBLISHED").first()
cps = db.query(models.Checkpoint).all()
cpv = {c.checkpoint_id: c.id for c in
       db.query(models.CheckpointVersion).filter_by(template_version_id=tv.id).all()}
inspectors = [u["id"] for u in urows]
statuses = (["APPROVED"] * 55 + ["REJECTED"] * 10 + ["UNDER_REVIEW"] * 8 +
            ["SUBMITTED"] * 7 + ["PENDING"] * 5 + ["DRAFT"] * 5 + ["CLOSED"] * 10)
now = datetime.now(timezone.utc)
irows, cprows, bcrows = [], [], []
for i in range(10000):
    mid = machines[i % len(machines)].id
    created = now - timedelta(days=(i * 37) % 180, minutes=i % 1440)
    st = statuses[i % len(statuses)]
    iid = uuid.uuid4()
    irows.append(dict(
        id=iid, inspection_number=f"FPA-SCALE-{i:05d}", machine_id=mid,
        area_id=machine_area[mid], part_revision_id=rev_ids[i % len(rev_ids)],
        template_version_id=tv.id, inspector_id=inspectors[i % 20], status=st,
        batch_lot=f"LOT-{i % 500:03d}", status_reasons=[],
        submitted_at=None if st == "DRAFT" else created + timedelta(minutes=30),
        inspection_kind="FPA", legal_hold=False, version=1, revision_number=1,
        created_at=created, updated_at=created))
    for j, cp in enumerate(cps):
        verdict = "NG" if (i + j) % 17 == 0 else "PASS"
        if st == "DRAFT" and j > 9:
            verdict = "UNSET"
        cprows.append(dict(id=uuid.uuid4(), inspection_id=iid,
                           checkpoint_id=cp.id,
                           checkpoint_version_id=cpv.get(cp.id), snapshot={},
                           verdict=verdict, created_at=created,
                           updated_at=created))
    bcrows.append(dict(id=uuid.uuid4(), inspection_id=iid,
                       barcode_type="INTERNAL", value=f"BC-{i:06d}",
                       normalized_value=f"BC-{i:06d}", scan_source="SCAN",
                       validation_status="VALID", created_at=created,
                       updated_at=created))
for chunk_start in range(0, len(irows), 2000):
    db.execute(insert(models.Inspection), irows[chunk_start:chunk_start+2000])
for chunk_start in range(0, len(cprows), 20000):
    db.execute(insert(models.InspectionCheckpoint),
               cprows[chunk_start:chunk_start+20000])
db.execute(insert(models.InspectionBarcode), bcrows)
db.query(models.User).filter_by(username="qm01").update(
    {"must_change_password": False})
db.commit()
counts = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in
          ("machines", "parts", "part_revisions", "inspections",
           "inspection_checkpoints", "inspection_barcodes", "users")}
deep_cursor_row = db.execute(text(
    "SELECT created_at, id FROM inspections ORDER BY created_at DESC, id DESC "
    "LIMIT 1 OFFSET 9900")).first()
db.close()
print("counts", counts, "db_mb", round(Path(tmp, 'scale.db').stat().st_size/1e6, 2),
      flush=True)

# --- query counting ---
qcount = {"n": 0, "sql": []}
@event.listens_for(engine, "before_cursor_execute")
def _count(conn, cursor, statement, parameters, context, executemany):
    qcount["n"] += 1
    if len(qcount["sql"]) < 400:
        qcount["sql"].append(statement.split("\n")[0][:160])

def pct(vals, q):
    s = sorted(vals); k = (len(s)-1) * q/100
    lo = int(k); hi = min(lo+1, len(s)-1)
    return round(s[lo] + (s[hi]-s[lo])*(k-lo), 2)

def measure(client, name, fn, iters=10, warmup=1):
    for _ in range(warmup):
        r = fn(); assert r.status_code in (200, 201), (name, r.status_code, r.text[:300])
    samples, queries, last = [], [], None
    for _ in range(iters):
        qcount["n"] = 0; qcount["sql"] = []
        t0 = time.perf_counter(); last = fn()
        samples.append((time.perf_counter()-t0)*1000)
        queries.append(qcount["n"])
        assert last.status_code in (200, 201), (name, last.status_code, last.text[:300])
    out = dict(n=iters, p50_ms=pct(samples, 50), p95_ms=pct(samples, 95),
               max_ms=round(max(samples), 2), queries_per_req=queries[0],
               queries_unique=sorted(set(queries)),
               response_bytes=len(last.content))
    print(f"{name:<38} p50={out['p50_ms']:>8} p95={out['p95_ms']:>8} "
          f"max={out['max_ms']:>8} q={out['queries_per_req']} "
          f"bytes={out['response_bytes']}", flush=True)
    return out

results = {"loadavg_start": os.getloadavg(), "counts": counts, "endpoints": {}, "concurrency": {}}
with TestClient(app) as client:
    login = client.post("/api/v1/auth/login",
                        json={"username": "qm01", "password": "ChangeMe@123"})
    assert login.status_code == 200, login.text[:300]
    H = {"Authorization": f"Bearer {login.json()['access_token']}"}
    from app.deps import created_id_cursor
    # deep cursor: row at offset 9900 (id stored as hex in sqlite)
    raw_id = deep_cursor_row[1]
    deep_id = uuid.UUID(raw_id) if isinstance(raw_id, str) else uuid.UUID(bytes=raw_id)
    created = deep_cursor_row[0]
    if isinstance(created, str):
        created = datetime.fromisoformat(created)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    deep_cursor = created_id_cursor(created, deep_id)

    specs = [
        ("health_baseline", lambda: client.get("/api/v1/health")),
        ("machines_page1_50", lambda: client.get("/api/v1/machines", params={"page": 1, "page_size": 50}, headers=H)),
        ("machines_page4_50", lambda: client.get("/api/v1/machines", params={"page": 4, "page_size": 50}, headers=H)),
        ("machines_search", lambda: client.get("/api/v1/machines", params={"q": "SCALE-M-1", "page_size": 50}, headers=H)),
        ("parts_page1_50", lambda: client.get("/api/v1/parts", params={"page": 1, "page_size": 50}, headers=H)),
        ("parts_page20_50", lambda: client.get("/api/v1/parts", params={"page": 20, "page_size": 50}, headers=H)),
        ("parts_search", lambda: client.get("/api/v1/parts", params={"q": "SCALE-PN-09", "page_size": 50}, headers=H)),
        ("inspections_cursor_first25", lambda: client.get("/api/v1/inspections", params={"limit": 25}, headers=H)),
        ("inspections_cursor_deep25", lambda: client.get("/api/v1/inspections", params={"limit": 25, "cursor": deep_cursor}, headers=H)),
        ("inspections_page1_25", lambda: client.get("/api/v1/inspections", params={"page": 1, "page_size": 25}, headers=H)),
        ("inspections_page400_25", lambda: client.get("/api/v1/inspections", params={"page": 400, "page_size": 25}, headers=H)),
        ("inspections_status_rejected", lambda: client.get("/api/v1/inspections", params={"limit": 25, "status": "REJECTED"}, headers=H)),
        ("inspections_search_batch", lambda: client.get("/api/v1/inspections", params={"limit": 25, "search": "LOT-042"}, headers=H)),
        ("inspections_search_machine", lambda: client.get("/api/v1/inspections", params={"limit": 25, "search": "SCALE-M-042"}, headers=H)),
        ("barcode_lookup", lambda: client.post("/api/v1/inspections/barcode-lookup", params={"value": "BC-005000"}, headers=H)),
        ("dashboard_summary_warm", lambda: client.get("/api/v1/dashboard/summary", headers=H)),
        ("dashboard_ng_pareto", lambda: client.get("/api/v1/dashboard/ng-pareto", headers=H)),
        ("dashboard_aging", lambda: client.get("/api/v1/dashboard/aging", headers=H)),
        ("tv_public", lambda: client.get("/api/v1/dashboard/shop-floor/public")),
        ("tv_auth", lambda: client.get("/api/v1/dashboard/shop-floor", headers=H)),
        ("sync_reference_data", lambda: client.get("/api/v1/sync/reference-data", headers=H)),
        ("patrol_board", lambda: client.get("/api/v1/patrol/board", headers=H)),
        ("reviews_queue", lambda: client.get("/api/v1/reviews/queue", params={"limit": 25}, headers=H)),
    ]
    for name, fn in specs:
        results["endpoints"][name] = measure(client, name, fn)

    # dashboard cold (clear cache each time)
    from app.routers_platform import _DASHBOARD_CACHE
    def cold():
        _DASHBOARD_CACHE.clear()
        return client.get("/api/v1/dashboard/summary", headers=H)
    results["endpoints"]["dashboard_summary_cold"] = measure(
        client, "dashboard_summary_cold", cold, iters=10, warmup=1)

    # exports: R7 no params = 10000 rows > 5000 cap -> expect 422 fast;
    # date-bounded ~half; R8 rejected = 1000 rows.
    def export(code, fmt, params):
        return lambda: client.post("/api/v1/reports/exports", headers=H, json={
            "report_code": code, "format": fmt, "parameters": params})
    r = export("R7", "EXCEL", {})()
    print("export R7 unbounded status", r.status_code, r.text[:200], flush=True)
    results["export_r7_unbounded_status"] = r.status_code
    half_from = (now - timedelta(days=60)).date().isoformat()
    for name, fn in [
            ("export_r8_excel_1000rows", export("R8", "EXCEL", {})),
            ("export_r8_pdf_1000rows", export("R8", "PDF", {})),
            ("export_r7_excel_60d", export("R7", "EXCEL", {"date_from": half_from})),
            ("export_r7_pdf_60d", export("R7", "PDF", {"date_from": half_from}))]:
        results["endpoints"][name] = measure(client, name, fn, iters=3, warmup=1)

    # concurrency bursts
    def burst(name, make_req, workers):
        barrier = threading.Barrier(workers)
        out = [None] * workers
        def worker(i):
            c = TestClient(app)
            barrier.wait(timeout=60)
            t0 = time.perf_counter(); resp = make_req(c)
            out[i] = ((time.perf_counter()-t0)*1000, resp.status_code)
        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(worker, range(workers)))
        wall = time.perf_counter()-t0
        samples = [s for s, _ in out]
        res = dict(workers=workers, wall_s=round(wall, 3),
                   p50_ms=pct(samples, 50), p95_ms=pct(samples, 95),
                   max_ms=round(max(samples), 2),
                   errors=sum(1 for _, c in out if c not in (200, 201)),
                   codes=sorted(set(c for _, c in out)))
        print(f"burst {name:<30} wall={res['wall_s']}s p50={res['p50_ms']} "
              f"p95={res['p95_ms']} max={res['max_ms']} errors={res['errors']}",
              flush=True)
        results["concurrency"][name] = res

    _DASHBOARD_CACHE.clear()
    burst("dashboard_cold_x20", lambda c: c.get("/api/v1/dashboard/summary", headers=H), 20)
    burst("dashboard_warm_x20", lambda c: c.get("/api/v1/dashboard/summary", headers=H), 20)
    burst("tv_public_x20", lambda c: c.get("/api/v1/dashboard/shop-floor/public"), 20)
    burst("inspections_list_x20", lambda c: c.get("/api/v1/inspections", params={"limit": 25}, headers=H), 20)
    burst("sync_reference_x10", lambda c: c.get("/api/v1/sync/reference-data", headers=H), 10)
    burst("export_r8_excel_x5", lambda c: c.post("/api/v1/reports/exports", headers=H, json={"report_code": "R8", "format": "EXCEL", "parameters": {}}), 5)
    mixed = [lambda c: c.get("/api/v1/dashboard/summary", headers=H),
             lambda c: c.get("/api/v1/dashboard/shop-floor/public"),
             lambda c: c.get("/api/v1/inspections", params={"limit": 25}, headers=H),
             lambda c: c.get("/api/v1/machines", params={"page_size": 50}, headers=H)]
    burst("mixed_x20", lambda c: mixed[threading.get_ident() % 4](c), 20)

out = sys.argv[1] if len(sys.argv) > 1 else f"{tmp}/results.json"
Path(out).write_text(json.dumps(results, indent=2))
print("WROTE", out, "tmpdb", tmp)
