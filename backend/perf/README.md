# Performance benchmark

Measured evidence lives in `docs/PERFORMANCE.md`; this folder holds the
repeatable script that produced it.

```bash
cd backend
.venv/bin/python perf/benchmark.py \
    --scales 5000,10000,25000,50000 --iterations 30 \
    --out perf/results/benchmark-YYYYMMDD.json
```

What it does:

- Seeds the synthetic DEMO dataset (`seed/demo.py`, fixed RNG seed) into an
  **isolated throwaway SQLite DB** under `perf/.work/`, growing it
  cumulatively through each scale. Ambient `DATABASE_URL` is ignored;
  production-looking paths are refused; the workdir is deleted after a
  successful run (`--keep` to retain).
- At each scale, measures real response times via FastAPI `TestClient`
  (in-process ASGI, no network): dashboard summary / NG pareto / aging,
  inspection list, machine + status filters, part search, barcode lookup,
  R7 report generation (Excel + PDF, synchronous, 5000-row cap), and a
  burst of 20 parallel dashboard calls (one client per thread).
- Captures SQLite `EXPLAIN QUERY PLAN` for the hot query shapes at the
  final scale.
- Writes full results (environment, counts, per-endpoint p50/p95/max,
  concurrency, plans) as JSON to `--out`.

Caveats: SQLite + TestClient numbers are **not** production numbers
(PostgreSQL + uvicorn + network will differ). They are for regression
comparison on the same machine and for spotting scaling problems
(full scans, sort steps) early. See `docs/PERFORMANCE.md` for budgets,
findings, and limitations.
