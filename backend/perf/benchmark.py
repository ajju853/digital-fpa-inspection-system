"""Measured performance benchmark — Digital FPA Inspection System.

Seeds the synthetic DEMO dataset (backend/seed/demo.py, fixed RNG seed
20261226) into an ISOLATED throwaway SQLite database, growing it through
each requested scale (default 5k -> 10k -> 25k -> 50k inspections), and at
every scale measures real HTTP response times through FastAPI's TestClient
(in-process ASGI, no network) for:

  dashboard summary / NG pareto / aging, inspection history list,
  machine-wise filter, status filter, part search, barcode search,
  report generation (R7 Excel + PDF, synchronous, capped at 5000 rows),
  plus a concurrent burst of N parallel dashboard calls.

At the final scale it also captures SQLite EXPLAIN QUERY PLAN output for
the SQL shapes behind those endpoints.

Safety:
  * The database URL is constructed internally and always points at a
    fresh file named perf-benchmark.db inside the benchmark workdir.
    Any ambient DATABASE_URL is IGNORED (never used, never printed).
  * Refuses to run if the workdir path looks production-related.
  * Synthetic DEMO data only; the workdir is deleted after the run
    unless --keep is passed. Nothing here touches production data,
    paid services, or the app's normal database file.

Repeatability: same --scales sequence + seed framework's fixed RNG seed
=> same dataset shape (counts/status mix). Inspection timestamps are
spread over the 365 days before the run moment, so rows are not
bit-identical across days. Numbers are machine-dependent; compare only
runs on the same machine/config.

Usage (from backend/):
  .venv/bin/python perf/benchmark.py \
      --scales 5000,10000,25000,50000 --iterations 30 \
      --out perf/results/benchmark-YYYYMMDD.json

Percentiles use linear interpolation between closest ranks
(numpy 'linear' method). Report generation uses fewer iterations
(--report-iterations, default 3) because each call builds a full
5000-row file; treat its p95 as indicative, min/p50/max as primary.
"""
import argparse
import gc
import json
import os
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
MARKER = ".fpa-perf-workdir"


# --------------------------------------------------------------------------
# stats helpers
# --------------------------------------------------------------------------
def percentile(sorted_vals, q):
    """Linear-interpolation percentile, q in [0, 100]."""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (q / 100.0) * (len(sorted_vals) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = rank - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def summarise(samples_ms):
    s = sorted(samples_ms)
    return {
        "n": len(s),
        "min_ms": round(s[0], 2),
        "p50_ms": round(percentile(s, 50), 2),
        "p95_ms": round(percentile(s, 95), 2),
        "max_ms": round(s[-1], 2),
        "mean_ms": round(statistics.fmean(s), 2),
    }


def environment_info():
    mem_total_mb = None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_total_mb = round(int(line.split()[1]) / 1024)
    except OSError:
        pass
    git = {}
    for key, cmd in (("commit", ["git", "rev-parse", "HEAD"]),
                     ("branch", ["git", "rev-parse", "--abbrev-ref", "HEAD"])):
        try:
            git[key] = subprocess.run(cmd, cwd=REPO_DIR, capture_output=True,
                                      text=True, timeout=10).stdout.strip()
        except Exception:
            git[key] = "unknown"
    import fastapi
    import sqlalchemy
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "ram_total_mb": mem_total_mb,
        "python": platform.python_version(),
        "fastapi": fastapi.__version__,
        "sqlalchemy": sqlalchemy.__version__,
        "sqlite": sqlite3.sqlite_version,
        "database": "SQLite file (isolated, default journal mode, no ANALYZE)",
        "transport": "FastAPI TestClient in-process ASGI (no network, no uvicorn)",
        "git": git,
    }


# --------------------------------------------------------------------------
# safety / workdir
# --------------------------------------------------------------------------
def prepare_workdir(workdir: Path, force_clean: bool) -> Path:
    lowered = str(workdir).lower()
    if "prod" in lowered:
        raise SystemExit(f"ABORT: workdir looks production-related: {workdir}")
    db_path = workdir / "perf-benchmark.db"
    if db_path.exists():
        if force_clean and (workdir / MARKER).exists():
            shutil.rmtree(workdir)
        else:
            raise SystemExit(
                f"ABORT: {db_path} already exists. Use a fresh --workdir, or "
                "--force-clean if it is a previous benchmark workdir.")
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / MARKER).write_text("isolated FPA perf benchmark workdir\n")
    return db_path


def cleanup_workdir(workdir: Path):
    if (workdir / MARKER).exists():
        shutil.rmtree(workdir, ignore_errors=True)


# --------------------------------------------------------------------------
# measurement
# --------------------------------------------------------------------------
def timed_call(fn):
    start = time.perf_counter()
    resp = fn()
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return resp, elapsed_ms


def measure_endpoint(client, spec, iterations, warmup):
    """spec: dict(name, method, path, params?, json?) -> stats + sanity."""
    def call():
        return client.request(spec["method"], spec["path"],
                              params=spec.get("params"), json=spec.get("json"),
                              headers=spec["headers"])
    for _ in range(warmup):
        resp = call()
        assert resp.status_code == spec.get("expect", 200), (
            f"{spec['name']} warmup -> {resp.status_code}: {resp.text[:300]}")
    samples, last = [], None
    for _ in range(iterations):
        last, ms = timed_call(call)
        assert last.status_code == spec.get("expect", 200), (
            f"{spec['name']} -> {last.status_code}: {last.text[:300]}")
        samples.append(ms)
    stats = summarise(samples)
    stats["response_bytes"] = len(last.content)
    if spec.get("sanity"):
        stats["sanity"] = spec["sanity"](last)
    return stats


def measure_concurrency(app, headers, workers):
    """workers parallel GET /dashboard/summary, one TestClient per thread,
    released together on a barrier."""
    from fastapi.testclient import TestClient
    barrier = threading.Barrier(workers)
    results = [None] * workers

    def worker(i):
        client = TestClient(app)
        barrier.wait(timeout=60)
        start = time.perf_counter()
        resp = client.get("/api/v1/dashboard/summary", headers=headers)
        results[i] = ((time.perf_counter() - start) * 1000.0, resp.status_code)

    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(worker, range(workers)))
    wall_s = time.perf_counter() - wall_start
    samples = [ms for ms, _ in results]
    errors = sum(1 for _, code in results if code != 200)
    stats = summarise(samples)
    stats.update({
        "workers": workers,
        "wall_seconds": round(wall_s, 3),
        "throughput_req_per_s": round(workers / wall_s, 2),
        "errors": errors,
    })
    return stats


# --------------------------------------------------------------------------
# EXPLAIN QUERY PLAN (SQL mirrors the ORM query shapes; columns trimmed)
# --------------------------------------------------------------------------
def explain_plans(db_path, fixtures):
    machine_raw = fixtures["machine_id_raw"]
    area_raw = fixtures["area_id_raw"]
    barcode = fixtures["barcode_value"]
    queries = {
        "inspections_list_order_by_created": (
            "SELECT id, status, created_at FROM inspections "
            "ORDER BY created_at DESC, id DESC LIMIT 26", ()),
        "inspections_machine_filter": (
            "SELECT id, status, created_at FROM inspections "
            "WHERE machine_id = ? ORDER BY created_at DESC, id DESC LIMIT 26",
            (machine_raw,)),
        "inspections_status_filter": (
            "SELECT id, status, created_at FROM inspections "
            "WHERE status = 'REJECTED' ORDER BY created_at DESC, id DESC LIMIT 26", ()),
        # Current dashboard_summary shapes (routers_platform.py): one
        # grouped scan rolled up in Python + one verdict GROUP BY.
        "dashboard_grouped_dims": (
            "SELECT area_id, machine_id, inspector_id, status, count(*) "
            "FROM inspections "
            "GROUP BY area_id, machine_id, inspector_id, status", ()),
        "dashboard_trend_30d": (
            "SELECT date(created_at), status, count(*) FROM inspections "
            "WHERE created_at >= date('now', '-30 days') "
            "GROUP BY date(created_at), status", ()),
        "dashboard_verdict_group": (
            "SELECT verdict, count(*) FROM inspection_checkpoints "
            "WHERE verdict IN ('PASS', 'NG') GROUP BY verdict", ()),
        "dashboard_recent_10": (
            "SELECT id, status, created_at FROM inspections "
            "ORDER BY created_at DESC LIMIT 10", ()),
        "ng_pareto": (
            "SELECT checkpoints.code, count(inspection_checkpoints.id) "
            "FROM checkpoints JOIN inspection_checkpoints "
            "ON inspection_checkpoints.checkpoint_id = checkpoints.id "
            "WHERE inspection_checkpoints.verdict = 'NG' "
            "GROUP BY checkpoints.code "
            "ORDER BY count(inspection_checkpoints.id) DESC", ()),
        "aging": (
            "SELECT id, status, submitted_at FROM inspections "
            "WHERE status IN ('REJECTED', 'UNDER_REVIEW', 'PENDING') "
            "ORDER BY submitted_at ASC LIMIT 100", ()),
        "barcode_lookup": (
            "SELECT inspections.id FROM inspections "
            "JOIN inspection_barcodes "
            "ON inspection_barcodes.inspection_id = inspections.id "
            "WHERE inspection_barcodes.normalized_value = ? "
            "ORDER BY inspections.created_at DESC LIMIT 50", (barcode,)),
        "part_search_ilike": (
            "SELECT id, part_number, name FROM parts WHERE deleted_at IS NULL "
            "AND (part_number LIKE '%DEMO-PN-00%' OR name LIKE '%DEMO-PN-00%') "
            "ORDER BY part_number LIMIT 50", ()),
        "report_r7_all_capped_5000": (
            "SELECT id, status, created_at FROM inspections "
            "ORDER BY created_at DESC LIMIT 5000", ()),
        "report_r8_rejected_capped_5000": (
            "SELECT id, status, created_at FROM inspections "
            "WHERE status = 'REJECTED' ORDER BY created_at DESC LIMIT 5000", ()),
    }
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        plans = {}
        for name, (sql, params) in queries.items():
            rows = con.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
            plans[name] = {"sql": sql, "plan": [r[3] for r in rows]}
        indexes = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND tbl_name IN ('inspections','inspection_checkpoints',"
            "'inspection_barcodes','parts') ORDER BY tbl_name, name")]
    finally:
        con.close()
    return {"queries": plans, "indexes_on_hot_tables": indexes}


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scales", default="5000,10000,25000,50000",
                        help="comma-separated inspection targets, ascending; "
                             "the DB is grown cumulatively through them")
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--report-iterations", type=int, default=3)
    parser.add_argument("--report-warmup", type=int, default=1,
                        help="warmup report generations per format/scale; "
                             "0 when each generation is very expensive")
    parser.add_argument("--concurrency", type=int, default=20,
                        help="parallel dashboard calls per scale (0 = skip)")
    parser.add_argument("--workdir", default=str(BACKEND_DIR / "perf" / ".work"),
                        help="isolated dir for the throwaway DB + demo storage")
    parser.add_argument("--out", default=str(
        BACKEND_DIR / "perf" / "results" / "latest.json"))
    parser.add_argument("--fast-seed", action="store_true",
                        help="seed with throwaway-DB pragmas (synchronous=OFF, "
                             "journal_mode=MEMORY, 256MB page cache) on the SEED "
                             "connection only; defaults are verified/restored "
                             "and the seed engine disposed before measuring, so "
                             "measured endpoints run under default pragmas. "
                             "Dataset is identical (fixed RNG); only seed "
                             "durability differs, which is irrelevant for a "
                             "throwaway DB")
    parser.add_argument("--keep", action="store_true",
                        help="keep the workdir (DB + synthetic photos) after the run")
    parser.add_argument("--force-clean", action="store_true",
                        help="delete a previous benchmark workdir at --workdir first")
    args = parser.parse_args()

    scales = [int(s) for s in args.scales.split(",") if s.strip()]
    if scales != sorted(scales) or not scales or scales[0] <= 0:
        raise SystemExit("--scales must be ascending positive integers")
    if args.iterations < 1 or args.report_iterations < 1:
        raise SystemExit("--iterations and --report-iterations must be "
                         ">= 1 (0 crashed summarise() with IndexError)")
    workdir = Path(args.workdir).resolve()
    db_path = prepare_workdir(workdir, args.force_clean)
    storage_dir = workdir / "storage"
    storage_dir.mkdir(exist_ok=True)

    if os.getenv("DATABASE_URL"):
        print("NOTE: ambient DATABASE_URL is set; it is IGNORED. "
              "Benchmark uses its own isolated SQLite file.")
    # Environment must be set before importing the app (engine binds at import).
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["STORAGE_DIR"] = str(storage_dir)
    os.environ["JWT_SECRET"] = "perf-benchmark-only-not-a-real-secret"
    # Isolated throwaway DB: the schema guard refuses to boot without
    # Alembic stamps unless the dev-only auto-create hatch is on.
    # Without these the benchmark died at TestClient startup.
    os.environ["APP_ENV"] = "development"
    os.environ["AUTO_CREATE_SCHEMA"] = "1"
    os.environ.pop("SEED_DEMO_USERS", None)
    sys.path.insert(0, str(BACKEND_DIR))

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    from app.main import app
    from seed.demo import DEMO_PASSWORD, generate

    engine = create_engine(f"sqlite:///{db_path}",
                           connect_args={"check_same_thread": False})
    if args.fast_seed:
        from sqlalchemy import event

        @event.listens_for(engine, "connect")
        def _seed_pragmas(dbapi_connection, _record):
            cur = dbapi_connection.cursor()
            # Throwaway seed DB only (see --fast-seed). journal_mode=MEMORY
            # and synchronous/cache_size are per-connection; the app engine
            # used for measuring never sees them.
            cur.execute("PRAGMA synchronous=OFF")
            cur.execute("PRAGMA journal_mode=MEMORY")
            cur.execute("PRAGMA cache_size=-262144")
            cur.execute("PRAGMA temp_store=MEMORY")
            cur.close()
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine)

    result = {
        "environment": environment_info(),
        "config": {
            "scales": scales, "iterations": args.iterations,
            "warmup": args.warmup, "report_iterations": args.report_iterations,
            "report_warmup": args.report_warmup,
            "concurrency_workers": args.concurrency,
            "fast_seed": args.fast_seed,
            "seed": "backend/seed/demo.py generate(), fixed RNG seed 20261226, "
                    "cumulative top-up through scales",
            "auth_user": "demo.qm01 (QUALITY_MANAGER, synthetic demo user)",
        },
        "scales": [],
    }
    print(f"Workdir: {workdir}\nDB: {db_path}\nScales: {scales}")

    success = False
    try:
        with TestClient(app) as client:
            for target in scales:
                print(f"\n=== scale {target} inspections ===", flush=True)
                db = session_factory()
                seed_start = time.perf_counter()
                summary = generate(db, target_inspections=target,
                                   storage_dir=str(storage_dir))
                seed_s = time.perf_counter() - seed_start
                counts = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                          for t in ("inspections", "inspection_checkpoints",
                                    "inspection_barcodes", "inspection_photos",
                                    "machines", "parts", "users")}
                by_status = dict(db.execute(text(
                    "SELECT status, count(*) FROM inspections GROUP BY status")).all())
                busiest = db.execute(text(
                    "SELECT machine_id, count(*) c FROM inspections "
                    "GROUP BY machine_id ORDER BY c DESC LIMIT 1")).first()
                machine_code = db.execute(text(
                    "SELECT code FROM machines WHERE id = :id"),
                    {"id": busiest[0]}).scalar()
                area_raw = db.execute(text(
                    "SELECT area_id FROM inspections LIMIT 1")).scalar()
                barcode_value = db.execute(text(
                    "SELECT normalized_value FROM inspection_barcodes "
                    "ORDER BY id LIMIT 1 OFFSET :off"),
                    {"off": max(0, counts["inspection_barcodes"] // 2)}).scalar()
                db.close()
                # Drop the seed connection (and its page cache) so measuring
                # starts from default pragmas on the app engine only.
                engine.dispose()
                verify = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                try:
                    measure_pragmas = {
                        "journal_mode": verify.execute(
                            "PRAGMA journal_mode").fetchone()[0],
                        "synchronous": verify.execute(
                            "PRAGMA synchronous").fetchone()[0],
                        "cache_size": verify.execute(
                            "PRAGMA cache_size").fetchone()[0],
                    }
                finally:
                    verify.close()
                gc.collect()
                print(f"seed top-up: +{summary['created']} inspections in "
                      f"{seed_s:.1f}s; counts={counts}; by_status={by_status}; "
                      f"measure_pragmas={measure_pragmas}")

                login = client.post("/api/v1/auth/login", json={
                    "username": "demo.qm01", "password": DEMO_PASSWORD})
                assert login.status_code == 200, login.text[:300]
                headers = {"Authorization":
                           f"Bearer {login.json()['access_token']}"}
                machine_uuid = str(uuid.UUID(str(busiest[0])))

                specs = [
                    dict(name="dashboard_summary", method="GET",
                         path="/api/v1/dashboard/summary", headers=headers,
                         sanity=lambda r: {"total": r.json()["total"]}),
                    dict(name="dashboard_ng_pareto", method="GET",
                         path="/api/v1/dashboard/ng-pareto", headers=headers,
                         sanity=lambda r: {"checkpoints": len(r.json())}),
                    dict(name="dashboard_aging", method="GET",
                         path="/api/v1/dashboard/aging", headers=headers,
                         sanity=lambda r: {"rows": len(r.json())}),
                    dict(name="inspections_list_limit25", method="GET",
                         path="/api/v1/inspections",
                         params={"limit": 25}, headers=headers,
                         sanity=lambda r: {"rows": len(r.json()["data"]),
                                           "has_more": r.json()["has_more"]}),
                    dict(name="inspections_machine_filter", method="GET",
                         path="/api/v1/inspections",
                         params={"limit": 25, "machine_id": machine_uuid},
                         headers=headers,
                         sanity=lambda r: {"rows": len(r.json()["data"])}),
                    dict(name="inspections_status_filter", method="GET",
                         path="/api/v1/inspections",
                         params={"limit": 25, "status": "REJECTED"},
                         headers=headers,
                         sanity=lambda r: {"rows": len(r.json()["data"])}),
                    dict(name="part_search", method="GET", path="/api/v1/parts",
                         params={"q": "DEMO-PN-00", "page_size": 50},
                         headers=headers,
                         sanity=lambda r: {"total": r.json()["total"],
                                           "rows": len(r.json()["data"])}),
                    dict(name="barcode_lookup", method="POST",
                         path="/api/v1/inspections/barcode-lookup",
                         params={"value": barcode_value}, headers=headers,
                         sanity=lambda r: {"rows": len(r.json()["data"])}),
                ]
                endpoints = {}
                for spec in specs:
                    endpoints[spec["name"]] = measure_endpoint(
                        client, spec, args.iterations, args.warmup)
                    e = endpoints[spec["name"]]
                    print(f"  {spec['name']:<32} p50={e['p50_ms']:>8.2f}ms "
                          f"p95={e['p95_ms']:>8.2f}ms max={e['max_ms']:>8.2f}ms "
                          f"sanity={e.get('sanity')}")
                for fmt in ("EXCEL", "PDF"):
                    spec = dict(
                        name=f"report_r7_{fmt.lower()}", method="POST",
                        path="/api/v1/reports/exports", headers=headers,
                        expect=201,
                        json={"report_code": "R7", "format": fmt,
                              "parameters": {}},
                        sanity=lambda r: {"status": r.json()["status"],
                                          "row_count": r.json()["row_count"],
                                          "size_bytes": r.json()["size_bytes"]})
                    endpoints[spec["name"]] = measure_endpoint(
                        client, spec, args.report_iterations,
                        warmup=args.report_warmup)
                    e = endpoints[spec["name"]]
                    print(f"  {spec['name']:<32} p50={e['p50_ms']:>8.2f}ms "
                          f"max={e['max_ms']:>8.2f}ms sanity={e.get('sanity')}")
                    gc.collect()

                scale_result = {
                    "target_inspections": target,
                    "loadavg_1_5_15_after_endpoints": [
                        round(x, 2) for x in os.getloadavg()],
                    "seed_topup_created": summary["created"],
                    "seed_topup_seconds": round(seed_s, 2),
                    "measure_pragmas": measure_pragmas,
                    "counts": counts,
                    "inspections_by_status": by_status,
                    "db_size_mb": round(db_path.stat().st_size / 1e6, 2),
                    "fixtures": {
                        "busiest_machine_code": machine_code,
                        "busiest_machine_inspections": busiest[1],
                        "barcode_value_sample": barcode_value,
                    },
                    "endpoints": endpoints,
                }
                if args.concurrency > 0:
                    conc = measure_concurrency(app, headers, args.concurrency)
                    scale_result["concurrency_dashboard"] = conc
                    print(f"  concurrency x{args.concurrency} dashboard: "
                          f"wall={conc['wall_seconds']}s "
                          f"p50={conc['p50_ms']}ms p95={conc['p95_ms']}ms "
                          f"max={conc['max_ms']}ms "
                          f"throughput={conc['throughput_req_per_s']} req/s "
                          f"errors={conc['errors']}")
                result["scales"].append(scale_result)

                if target == scales[-1]:
                    fixtures = {
                        "machine_id_raw": busiest[0],
                        "area_id_raw": area_raw,
                        "barcode_value": barcode_value,
                    }
                    result["explain_query_plan_final_scale"] = explain_plans(
                        db_path, fixtures)
        success = True
    finally:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, indent=2, default=str))
        print(f"\nResults JSON: {out_path}")
        if args.keep or not success:
            print(f"Workdir kept at {workdir} "
                  f"({'--keep' if args.keep else 'run did not complete'})")
        else:
            cleanup_workdir(workdir)
            print(f"Workdir deleted: {workdir}")
    if not success:
        raise SystemExit("Benchmark did not complete; partial results written.")


if __name__ == "__main__":
    main()
