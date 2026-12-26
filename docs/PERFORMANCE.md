# Performance — measured evidence & findings

> **Status:** Measured locally 2026-12-26 (SQLite + in-process TestClient).
> **PostgreSQL/Docker numbers: NOT measured** — Docker/Postgres were not
> available in this environment, so production-class performance is
> **Partial/Blocked** until re-run against PostgreSQL (see Limitations).
> Budgets referenced below are from `docs/API-CONTRACT-AND-PERFORMANCE.md` §5.
> Every number in this file comes from the run recorded in
> `backend/perf/results/benchmark-20261226.json` (raw log:
> `backend/perf/results/benchmark-20261226.log`). Nothing is estimated.

## How to reproduce

```bash
cd backend
.venv/bin/python perf/benchmark.py \
    --scales 5000,10000,25000,50000 --iterations 20 \
    --warmup 3 --report-iterations 2 --report-warmup 0 \
    --concurrency 20 --force-clean \
    --out perf/results/benchmark-20261226.json
```

Method (see `backend/perf/README.md` for details):

- Synthetic DEMO dataset from `backend/seed/demo.py` (fixed RNG seed
  20261226) seeded into an **isolated throwaway SQLite file**
  (`backend/perf/.work/perf-benchmark.db`, deleted after the run).
  Ambient `DATABASE_URL` is ignored by the script; no production data,
  no paid services. The DB was grown cumulatively 5k → 10k → 25k → 50k
  inspections (seed framework top-up), and endpoints were measured at
  each scale before growing further.
- Authenticated as synthetic demo user `demo.qm01` (QUALITY_MANAGER).
- Response times measured with FastAPI `TestClient` (in-process ASGI —
  no network, no uvicorn). 3 warmup + 20 measured iterations per
  endpoint; percentiles by linear interpolation. Report generation:
  2 measured iterations, no warmup (each generation is expensive —
  see Finding 1; treat report p95 as indicative, min/max as primary).
- Concurrency: 20 parallel `GET /dashboard/summary` calls, one
  TestClient per thread, released on a barrier.
- Report measured is **R7 (date-wise, no filters) = worst case**:
  all inspections, capped at 5000 rows by the endpoint, generated
  synchronously inside the request.

## Environment

| Item | Value |
|---|---|
| Run start (UTC) | 2026-12-26T15:02:51.582581+00:00 |
| Total run wall time | 47m 48s (seed + measure, all 4 scales) |
| Git commit / branch | `fb084eef72f9` / `feat/complete-system` (working tree had other workstreams' uncommitted changes; backend app code as-is) |
| Machine | Linux-7.0.0-58-generic-x86_64-with-glibc2.39, 4 CPUs, 7998 MB RAM (shared VM) |
| Python / FastAPI / SQLAlchemy / SQLite | 3.12.3 / 0.168.5 / 2.1.10 / 3.45.1 |
| Database | SQLite file (isolated, default journal mode, no ANALYZE) |
| Transport | FastAPI TestClient in-process ASGI (no network, no uvicorn) |
| Docker / PostgreSQL | **Unavailable** in this environment (`docker`, `psql` not installed) — not measured |

The machine was **shared with other workstreams during the run**
(load average recorded per scale in the JSON). Absolute numbers are
therefore inflated/noisy versus a quiet machine; scaling trends and
query-plan findings are the reliable signal. Re-run on a quiet
machine (and PostgreSQL) before treating any budget verdict as final.

## Dataset per scale

| Inspections | Checkpoint rows | Barcodes | Photos | DB size | Seed top-up | Load avg (1/5/15m) after endpoints |
|---:|---:|---:|---:|---:|---:|---|
| 5,000 | 100,000 | 14,814 | 1,545 | 83.5 MB | +5,000 in 74.73s | 1.97/2.22/2.18 |
| 10,000 | 200,000 | 29,628 | 3,091 | 166.32 MB | +5,000 in 56.56s | 3.13/2.48/2.32 |
| 25,000 | 500,000 | 73,997 | 7,730 | 415.07 MB | +15,000 in 285.78s | 1.41/5.4/4.87 |
| 50,000 | 1,000,000 | 147,962 | 15,365 | 830.06 MB | +25,000 in 595.52s | 1.28/1.92/3.04 |

Fixed at every scale: 41 machines, 100 parts, 31 users (20 Inspectors / 6 QE / 3 QM / 2 Admins). Status mix at 50k: APPROVED 34,855 · REJECTED 6,612 · PENDING 4,016 · DRAFT 2,449 · UNDER_REVIEW 2,068. Machine filter used the busiest machine at each scale (MLD-01 at 5k, ASM-01 thereafter; 1,949 inspections at 50k). Part search: `GET /parts?q=DEMO-PN-00&page_size=50` (99 matches). Barcode lookup: exact existing DEMO barcode per scale (1 match).

## Measured response times (ms)

### 5,000 inspections

| Endpoint | n | p50 | p95 | max |
|---|---:|---:|---:|---:|
| GET /dashboard/summary | 20 | 122.7 | 172.7 | 199.6 |
| GET /dashboard/ng-pareto | 20 | 43.1 | 61.0 | 64.2 |
| GET /dashboard/aging | 20 | 14.8 | 18.7 | 28.1 |
| GET /inspections?limit=25 (history list) | 20 | 366.7 | 875.4 | 928.1 |
| GET /inspections?limit=25&machine_id=<busiest> | 20 | 333.9 | 439.9 | 634.6 |
| GET /inspections?limit=25&status=REJECTED | 20 | 325.2 | 405.9 | 488.2 |
| GET /parts?q=DEMO-PN-00 (part search) | 20 | 11.5 | 39.4 | 39.8 |
| POST /inspections/barcode-lookup (barcode search) | 20 | 15.4 | 17.9 | 19.4 |
| POST /reports/exports R7 EXCEL (5,000 rows, synchronous) | 2 | 75,645.5 | 76,091.2 | 76,140.7 |
| POST /reports/exports R7 PDF (5,000 rows, synchronous) | 2 | 68,692.2 | 79,175.8 | 80,340.6 |

### 10,000 inspections

| Endpoint | n | p50 | p95 | max |
|---|---:|---:|---:|---:|
| GET /dashboard/summary | 20 | 234.4 | 305.8 | 349.8 |
| GET /dashboard/ng-pareto | 20 | 74.8 | 140.3 | 165.9 |
| GET /dashboard/aging | 20 | 18.5 | 19.5 | 20.1 |
| GET /inspections?limit=25 (history list) | 20 | 308.4 | 472.8 | 498.2 |
| GET /inspections?limit=25&machine_id=<busiest> | 20 | 332.7 | 397.8 | 510.0 |
| GET /inspections?limit=25&status=REJECTED | 20 | 337.0 | 453.8 | 649.5 |
| GET /parts?q=DEMO-PN-00 (part search) | 20 | 10.9 | 51.5 | 103.6 |
| POST /inspections/barcode-lookup (barcode search) | 20 | 15.9 | 71.9 | 75.0 |
| POST /reports/exports R7 EXCEL (5,000 rows, synchronous) | 2 | 75,248.0 | 84,245.9 | 85,245.7 |
| POST /reports/exports R7 PDF (5,000 rows, synchronous) | 2 | 88,041.4 | 99,064.5 | 100,289.3 |

### 25,000 inspections

| Endpoint | n | p50 | p95 | max |
|---|---:|---:|---:|---:|
| GET /dashboard/summary | 20 | 739.7 | 3,128.7 | 3,392.0 |
| GET /dashboard/ng-pareto | 20 | 207.7 | 302.0 | 376.0 |
| GET /dashboard/aging | 20 | 58.5 | 107.6 | 115.4 |
| GET /inspections?limit=25 (history list) | 20 | 343.4 | 405.1 | 405.4 |
| GET /inspections?limit=25&machine_id=<busiest> | 20 | 348.6 | 437.4 | 447.0 |
| GET /inspections?limit=25&status=REJECTED | 20 | 433.9 | 1,115.6 | 1,303.7 |
| GET /parts?q=DEMO-PN-00 (part search) | 20 | 16.8 | 86.3 | 90.6 |
| POST /inspections/barcode-lookup (barcode search) | 20 | 73.4 | 88.2 | 98.0 |
| POST /reports/exports R7 EXCEL (5,000 rows, synchronous) | 2 | 157,153.7 | 218,628.7 | 225,459.2 |
| POST /reports/exports R7 PDF (5,000 rows, synchronous) | 2 | 138,088.4 | 165,234.9 | 168,251.1 |

### 50,000 inspections

| Endpoint | n | p50 | p95 | max |
|---|---:|---:|---:|---:|
| GET /dashboard/summary | 20 | 1,327.8 | 1,642.4 | 1,873.6 |
| GET /dashboard/ng-pareto | 20 | 323.5 | 443.3 | 570.5 |
| GET /dashboard/aging | 20 | 50.5 | 52.6 | 57.6 |
| GET /inspections?limit=25 (history list) | 20 | 348.8 | 424.1 | 432.2 |
| GET /inspections?limit=25&machine_id=<busiest> | 20 | 326.7 | 380.9 | 424.0 |
| GET /inspections?limit=25&status=REJECTED | 20 | 401.1 | 729.5 | 761.0 |
| GET /parts?q=DEMO-PN-00 (part search) | 20 | 10.7 | 18.9 | 131.5 |
| POST /inspections/barcode-lookup (barcode search) | 20 | 14.9 | 16.7 | 24.5 |
| POST /reports/exports R7 EXCEL (5,000 rows, synchronous) | 2 | 82,086.2 | 83,555.0 | 83,718.2 |
| POST /reports/exports R7 PDF (5,000 rows, synchronous) | 2 | 77,426.0 | 81,756.2 | 82,237.3 |

Sanity checks passed at every scale: dashboard `total` equals the scale, list returns 25 rows with `has_more=true`, barcode lookup returns exactly 1 inspection, reports complete with `row_count=5000`. Report file sizes ≈430–448 KB (Excel) / 233–260 KB (PDF). Full per-endpoint stats (min/mean/response bytes) are in the JSON.

## Concurrency — 20 parallel dashboard calls

| Inspections | Wall (20 parallel) | Per-request p50 | Per-request p95 | Max | Throughput | Errors | Sequential dashboard p50 (same scale) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 5,000 | 11.422s | 11,143.8ms | 11,403.8ms | 11,410.8ms | 1.75 req/s | 0 | 122.7ms |
| 10,000 | 15.701s | 14,164.9ms | 15,534.3ms | 15,685.4ms | 1.27 req/s | 0 | 234.4ms |
| 25,000 | 30.122s | 27,964.7ms | 30,076.2ms | 30,102.3ms | 0.66 req/s | 0 | 739.7ms |
| 50,000 | 31.339s | 27,337.4ms | 31,056.0ms | 31,326.8ms | 0.64 req/s | 0 | 1,327.8ms |

**Parallelism made it slower, not faster, on SQLite:** 20 simultaneous dashboard calls each took roughly the whole wall time (they effectively serialised), giving lower throughput than sequential calls, though with **zero errors** at every scale. This is consistent with SQLite file locking + in-process threadpool/GIL contention on a shared 4-CPU VM. It must not be read as production capacity — PostgreSQL with a real server process is expected to behave very differently, but that is **unverified** until measured.

## Budget comparison (API-CONTRACT-AND-PERFORMANCE.md §5)

| Endpoint class | Budget p95 (§5) | Measured p95 @5k | @10k | @25k | @50k | Verdict (SQLite, shared machine) |
|---|---:|---:|---:|---:|---:|---|
| Dashboard summary | 400ms | 172.7ms | 305.8ms | 3,128.7ms | 1,642.4ms | Within budget at 5k/10k; over at 25k/50k |
| Dashboard NG pareto | 400ms | 61.0ms | 140.3ms | 302.0ms | 443.3ms | Within budget to 25k; slightly over at 50k |
| Dashboard aging | 400ms | 18.7ms | 19.5ms | 107.6ms | 52.6ms | Within budget at all scales |
| Inspection list / machine / status filter | 200ms | 875.4ms | 472.8ms | 405.1ms | 424.1ms | **Over at every scale** (machine/status filters similar: p95 381–1,116ms) |
| Part search (master-data class) | 80ms | 39.4ms | 51.5ms | 86.3ms | 18.9ms | Within budget except contended 25k run |
| Barcode lookup (list class) | 200ms | 17.9ms | 71.9ms | 88.2ms | 16.7ms | Within budget at all scales |
| Report generation Excel (≤5k rows) | ≤15s | 75.6s p50 | 75.2s | 157.2s | 82.1s | **5–10× over budget at every scale** |
| Report generation PDF (≤5k rows) | ≤10s | 68.7s p50 | 88.0s | 138.1s | 77.4s | **7–14× over budget at every scale** |

Verdicts are **indicative, not release gates**: budgets assume a deployment-class machine with PostgreSQL; these numbers are SQLite on a shared VM (25k scale ran during heavy contention — load avg 5.4/4.87 over 5/15m — which inflates that column). The report and list findings are large enough (multiples of budget, with profiled root causes below) that contention does not explain them away.

## Findings

### Finding 1 — Report generation is ~an order of magnitude over budget (joinedload collection multiplication)

Measured R7 report generation (5,000 rows at every scale, because of the endpoint cap): Excel p50 75.6s / 75.2s / 157.2s / 82.1s and PDF p50 68.7s / 88.0s / 138.1s / 77.4s at 5k/10k/25k/50k inspections (25k inflated by machine contention). Budget: ≤15s Excel, ≤10s PDF.

Root cause (profiled at 1,000 inspections, isolated DB, 2026-12-26):
`_report_inspections` (`backend/app/routers_platform.py`) eager-loads
three collections with `joinedload` — `barcodes` (×3),
`checkpoint_results` (×20), `photos` (×~0.3) — in **one** SQL
statement. The join multiplies rows: 1,000 inspections → **59,380
joined rows**; the ORM then de-duplicates them into objects.
Measured split at 1,000 rows: query+ORM load **17.35s**, Excel file
build **0.85s**. It is not an N+1 (exactly 1 SQL statement) and not
the file writer; it is joined-eager-loading of collections.
Process RSS also ballooned to ~4GB during 5,000-row report
generation on this machine.

Recommended fix (coordinator decision; **not applied** — outside this
workstream's scope): use `selectinload` for the collections (one
extra query per collection, no row multiplication), or load only the
columns the report needs. Also consider making report generation
async (budget doc expects `POST /reports` → 202 + background job;
today it runs synchronously in-request, so a slow report blocks a
worker thread for its whole duration).

### Finding 2 — Inspection list loads collections it does not return

`GET /inspections` (and machine/status variants) `joinedload`s
`barcodes`, `checkpoint_results`, `photos`, but
`inspection_out(detail=False)` returns empty `checkpoints`/`barcodes`/
`photos` arrays — the joined rows (26-inspection page → **1,540
joined rows** at the profiled scale) are loaded and discarded.
Profiled split: query+load ~258ms, serialization ~1ms, 1 SQL
statement. Recommended fix: drop the collection `joinedload`s from
list/barcode-lookup queries (or `selectinload` only if the payload
starts including them).

### Finding 3 — Missing indexes visible in EXPLAIN QUERY PLAN (final scale)

Full plans are in the results JSON (`explain_query_plan_final_scale`).
Summary (SQLite planner, no `ANALYZE` run):

| Query shape | Plan | Implication |
|---|---|---|
| List order / recent / trend / R7 report (`ORDER BY created_at DESC`) | `SCAN inspections` + `USE TEMP B-TREE FOR ORDER BY` | No index on `inspections.created_at` — full scan + sort grows with table size |
| Machine filter (`machine_id=? ORDER BY created_at DESC`) | `SEARCH … ix_insp_machine_submitted` + temp B-tree sort | Filter indexed, ordering not |
| Status filter / aging / R8 | `SEARCH … ix_insp_status_submitted` + temp B-tree sort | Same |
| Dashboard verdict counts (`WHERE verdict='NG'`) | `SCAN inspection_checkpoints` | Existing index is `(checkpoint_id, verdict)` — verdict is not the leading column |
| NG pareto (`verdict='NG' GROUP BY checkpoint`) | `SCAN inspection_checkpoints` + temp B-trees | Same |
| Dashboard by-status | `SCAN inspections USING INDEX ix_insp_status_submitted` | Index-only scan; inherent aggregation cost |
| Dashboard by-machine / by-inspector / trend | `SCAN inspections` + temp B-tree group | Inherent aggregation; trend also lacks `created_at` index for its 30-day filter |
| Barcode lookup | `SEARCH … ix_barcode_normalized` | ✅ Indexed exact match |
| Part search (`ILIKE '%…%'`) | `SCAN parts` | 100 parts — trivial today; leading-wildcard ILIKE cannot use a B-tree (Postgres `pg_trgm` if parts catalogue grows) |

Index recommendations (**recommendations only — no schema change made**;
each needs an Alembic migration + coordinator approval, and
re-verification on PostgreSQL where the planner may choose differently):

1. `inspections (created_at DESC, id DESC)` — serves list order,
   cursor pagination, dashboard recent/trend, report ordering.
2. `inspections (machine_id, created_at DESC)` and
   `inspections (status, created_at DESC)` — serve filtered list
   ordering (may make the existing `*_submitted` composites partly
   redundant; review before adding all).
3. `inspection_checkpoints (verdict, checkpoint_id)` — serves
   dashboard OK/NG counts and NG pareto.

Note: index additions trade write speed/storage; at plant scale
(41 machines) the read win is likely worth it, but measure on
PostgreSQL before/after.

### Finding 4 — Dashboard aggregation cost grows with total history

Dashboard summary p50 grew 122.7ms → 234.4ms → 739.7ms → 1,327.8ms across 5k→50k inspections (25k inflated by contention); NG pareto p50 43.1ms → 323.5ms. Barcode lookup and part search stayed flat (indexed / small table), and list latency was roughly flat (dominated by the fixed 25-row joinedload cost, Finding 2), which confirms the dashboard growth is aggregation over total history, not per-request overhead.

`GET /dashboard/summary` runs ~10 aggregation queries over the full
`inspections` table plus two counts over all
`inspection_checkpoints` (1M rows at 50k inspections) on every call,
with no caching and no date bound by default. If PostgreSQL numbers
also approach the 400ms p95 budget at 50k+, options from the budget
doc §7: composite indexes (above), short-TTL cache invalidated on
write, or a materialised summary table — decision with PG evidence,
not guesswork.

## Limitations (honest)

- **SQLite ≠ PostgreSQL.** Locking (single-writer, reader/writer
  contention), planner, index behaviour, and concurrency results do
  not transfer to production PostgreSQL. Docker was unavailable in
  this environment (`docker`/`psql` not installed), so no PG numbers
  exist yet — this is the main open item.
- **TestClient ≠ real server.** No network, TLS, uvicorn worker
  model, or reverse proxy. Sync endpoints run in Starlette's
  threadpool in-process; concurrency numbers reflect that + SQLite
  file locking, not a deployed topology.
- **Shared, memory-tight machine** during the run (other workstreams
  active; load average in JSON). Absolute ms are inflated; do not
  quote them as deployment capacity.
- **Synthetic data shape**: 20 checkpoints/inspection, ~3 barcodes,
  ~31% with one small photo, statuses ≈72% APPROVED / 12% REJECTED /
  6% PENDING / 5% DRAFT / 5% UNDER_REVIEW. Real photo sizes and
  status mix will shift numbers.
- Report p95 is from n=2 (each generation is very slow — Finding 1).
- Login, photo upload, submit/approve writes, and sync endpoints
  were **not** measured in this run (out of the assigned scope);
  their §5 budgets remain unverified.
- Earlier evidence (`docs/evidence/PERFORMANCE.md`, Phase 11) reported
  much faster list times at 5k (p50 26.5ms) than measured here.
  Possible causes: different machine load, code changes since, or
  dataset differences. Not reconciled in this workstream —
  coordinator may want a quiet-machine re-run to settle it.

## Next steps (for coordinator)

1. Decide on Finding 1/2 eager-loading fix (`selectinload` / drop
   unused collection loads) — largest win, no schema change.
2. Decide on Finding 3 index migrations.
3. Re-run this benchmark against PostgreSQL (Docker) on a quiet
   machine; only then judge §5 budgets as pass/fail for release.
4. Consider async report generation (202 + job) per budget doc.

---

## Fixes applied + before/after re-measurement (2026-12-26, same day)

The coordinator-approved fixes for Findings 1–4 were applied (no async
report job — that remains a separate scope decision; no UI changes):

1. **Inspection list / barcode-lookup / review queue** (`detail=False`):
   dropped the discarded `barcodes` / `checkpoint_results` / `photos`
   (and unused `surface_grade`) `joinedload`s; only `machine`, `area`,
   `part_revision.part`, `inspector` are eager-loaded now
   (`_list_load_options`). Barcode filtering uses JOIN + `DISTINCT`
   (barcode index drives; DISTINCT collapses the same value under two
   barcode types on one inspection, which the old collection
   joinedloads had silently de-duplicated; an `EXISTS` variant was
   measured slower — SQLite scanned inspections in created order
   probing per row — and rejected).
2. **Report `_report_inspections`**: no collection `joinedload`.
   Many-to-one relations are `joinedload` + `load_only` of the columns
   the builders read. R1 (and any report returning exactly one
   inspection, whose PDF is the detail page) loads full
   checkpoint/barcode/photo collections via `selectinload` +
   `load_only`. Multi-row reports attach **column-only** NG checkpoint
   codes (verdict-index query; 1,144 NG rows of 100,000 checkpoint rows
   for a 5,000-row R7 at 50k scale) and barcode values instead of
   loading 100k checkpoint ORM objects. NG codes are sorted for
   determinism (collection order was previously unspecified). Report
   content is otherwise identical — existing Excel/PDF report tests
   pass unchanged.
3. **Indexes** (Alembic migration `34b8d2585b61`, declared in
   `app/models.py`, PostgreSQL + SQLite compatible):
   `inspections (created_at DESC, id DESC)`,
   `inspections (machine_id, created_at DESC)`,
   `inspections (status, created_at DESC)`,
   `inspection_checkpoints (verdict, checkpoint_id)`.
   Verified on SQLite: `upgrade head` → 4 indexes present,
   `downgrade -1` → 0, re-`upgrade head` → 4, and `alembic check`
   clean (an `include_object` hook in `alembic/env.py` excludes the
   three DESC indexes from autogenerate comparison because SQLite
   reflection drops DESC ordering and would otherwise propose
   remove+re-add forever). EXPLAIN at 50k confirms the new indexes are
   used for list order, machine/status filters, trend, recent, verdict
   counts and NG pareto (plans in the results JSON).
4. **Dashboard summary**: one grouped scan over inspections
   (`area_id, machine_id, inspector_id, status`) rolled up in Python
   replaces total + by-status + by-area (1+N) + by-machine +
   by-inspector queries (figures identical, incl. same-name inspector
   merging and zero-count areas/statuses; tie order in
   by-machine/by-inspector is now deterministic). OK/NG counts are one
   indexed `GROUP BY verdict` (inspections join only when a date range
   is given). NG pareto and R9 group by `checkpoint_id` on the verdict
   index and map codes afterwards. Recent/aging use `load_only`.
   SQL statements per call at 50k (incl. auth): list 2, dashboard
   summary 8, NG pareto 3, R7 report 12–13.

### Re-measurement method

```bash
cd backend
.venv/bin/python perf/benchmark.py \
    --scales 5000,50000 --iterations 20 \
    --warmup 3 --report-iterations 2 --report-warmup 0 \
    --concurrency 0 --force-clean --keep \
    --out perf/results/benchmark-20261226-perf-fixes.json
```

Same machine/method as the original run (SQLite + TestClient, shared
VM; load avg after endpoints 1.28/1.45/2.37 at 5k, 1.36/1.60/1.84 at
50k). Seed top-up: +5,000 in 50.8s, +45,000 in 927.8s; DB 89.6 MB at
5k, 891.1 MB at 50k (indexes included). **Concurrency was not
re-measured** (`--concurrency 0`) and 10k/25k scales were not re-run.
Sanity checks passed at both scales (dashboard total = scale, list 25
rows + `has_more`, barcode lookup 1 row, reports `row_count=5000`).

One refinement landed after this benchmark run: the column-only NG
codes/barcodes for multi-row reports (item 2 above; the benchmark run
still used `selectinload` collections for reports). Report figures
from the benchmark are therefore labelled as such, and the final code
was re-measured with a targeted TestClient timing on the same kept
50k benchmark DB (20 iterations, report 3 iterations + 1 warmup;
`backend/perf/results/targeted-50k-20261226-perf-fixes.json`).

### Before / after (p50 / p95, ms unless noted)

| Endpoint | Budget p95 | Before @5k | After @5k | Before @50k | After @50k |
|---|---:|---:|---:|---:|---:|
| GET /dashboard/summary | 400 | 122.7 / 172.7 | 53.8 / 123.4 | 1,327.8 / 1,642.4 | 395.1 / 495.2 |
| GET /dashboard/ng-pareto | 400 | 43.1 / 61.0 | 6.4 / 7.2 | 323.5 / 443.3 | 8.5 / 16.7 |
| GET /dashboard/aging | 400 | 14.8 / 18.7 | 12.0 / 12.5 | 50.5 / 52.6 | 52.7 / 81.3 |
| GET /inspections?limit=25 | 200 | 366.7 / 875.4 | 10.3 / 11.1 | 348.8 / 424.1 | 10.6 / 11.9 |
| GET /inspections machine filter | 200 | 333.9 / 439.9 | 11.2 / 16.5 | 326.7 / 380.9 | 10.5 / 12.3 |
| GET /inspections status filter | 200 | 325.2 / 405.9 | 11.4 / 12.2 | 401.1 / 729.5 | 10.9 / 14.8 |
| POST barcode-lookup | 200 | 15.4 / 17.9 | 7.5 / 9.3 | 14.9 / 16.7 | 7.6 / 8.5 |
| GET /parts search | 80 | 11.5 / 39.4 | 9.1 / 11.4 | 10.7 / 18.9 | 9.4 / 10.4 |
| POST R7 EXCEL (5,000 rows) | ≤15,000 | 75,646 / 76,091 | 7,842 / 8,227 † | 82,086 / 83,555 | 12,510 / 16,938 † → **2,005 / 2,058** ‡ |
| POST R7 PDF (5,000 rows) | ≤10,000 | 68,692 / 79,176 | 6,530 / 6,611 † | 77,426 / 81,756 | 6,854 / 6,915 † → **1,045 / 1,056** ‡ |

† Benchmark run, before the column-only NG/barcode refinement
(selectinload collections). ‡ Targeted timing of the final code on
the same 50k DB (n=3). The 5k report was not re-measured after the
refinement; it can only be faster than the † figure (same 5,000-row
report, strictly less data loaded). Report load/build split at 50k
(final code, direct call): load 0.67s, Excel build 1.11–1.18s, PDF
build 0.27–0.28s; peak RSS 123 MB in a fresh process (151 MB in the
targeted endpoint run) vs ~4 GB observed during the original
profiling.

### Verdict after fixes (SQLite, shared machine — indicative)

- **List / machine / status / barcode / pareto / aging / part search:
  within budget at 5k and 50k**, with large headroom (list ~35×
  faster p50 at 50k; pareto ~38×).
- **Report R7: within budget** at both scales even before the final
  refinement at 5k; final code at 50k is ~7.5× under the Excel budget
  and ~9.5× under the PDF budget (p50). Synchronous generation is no
  longer a multi-minute worker block, but async (202 + job) is still
  the budget doc's design and remains unbuilt.
- **Dashboard summary: much better, still over p95 budget at 50k on
  SQLite** (p50 395ms within 400ms, p95 495ms over). Measured
  remaining cost at 50k: grouped inspections scan ~213ms as planned
  by SQLite (index + table lookups; a forced table scan measured
  ~98ms — the planner has no `ANALYZE` stats), PASS/NG verdict count
  ~100ms (index-only scan of 833k PASS + 12k NG entries; inherent to
  counting all checkpoint history), trend ~13ms. PostgreSQL
  (parallel/hash aggregation, real stats) may land inside budget, but
  that is **unverified** — no PG numbers exist yet. If PG also misses,
  the remaining levers are a short-TTL cache or materialised summary
  (budget doc §7), not more query tweaks.
- Aging at 50k did not improve (52.7/81.3 vs 50.5/52.6 before; within
  budget either way). Its plan now uses `ix_insp_status_created` +
  temp B-tree sort over the three open statuses; noise on a shared
  machine likely explains the p95 difference.

### Verification

- Full backend suite: `cd backend && .venv/bin/python -m pytest
  tests/ -q` → **312 passed** (baseline 312), including
  dashboard-figures-match-DB and Excel/PDF report content tests.
- Migration upgrade/downgrade/upgrade cycle + `alembic check` on
  SQLite: pass (above). PostgreSQL migration not tested (no PG in
  this environment).
- Nothing committed/pushed as part of this workstream.

## Update 2026-12-26 evening — dashboard cache

Targeted re-measure after covering indexes
(`backend/perf/results/targeted-50k-20261226-perf-fixes.json`):
dashboard summary p95 **444.83ms @50k** SQLite (budget 400ms), measured on a
shared VM under load. Added a short-TTL (15s, env
`DASHBOARD_CACHE_TTL_SECONDS`) in-process cache for `/dashboard/summary`,
keyed by date range and invalidated by a data fingerprint (inspection +
checkpoint count and max `updated_at`), so repeat dashboard loads avoid the
full-history aggregation while any write that changes figures invalidates
immediately. Dashboard QA tests pass (`pytest tests/test_qa_scenarios.py -k
dashboard` → 2 passed). A clean-machine/PostgreSQL re-benchmark is still
required to certify p95 ≤ 400ms — Partial until then.


---

## FPA-QA-010 — PostgreSQL/Docker: BLOCKED here, exact staging procedure

**Status 2026-12-27: still unverified.** Docker/PostgreSQL are not
available on this machine, so no PostgreSQL number in this document
exists and none must be inferred from the SQLite figures above.
SQLite results are regression/scaling evidence only. The procedure
below is the exact run required on staging (or any Docker host) to
close FPA-QA-010; until its results table is filled from a real run,
performance sign-off stays **Partial/Blocked**.

### Staging benchmark procedure (run verbatim, record everything)

Prerequisites: Docker + Compose v2 on a quiet staging host (record
CPU/RAM/OS), repo at the release commit (record `git rev-parse HEAD`),
no other load on the host during measurement.

```bash
# 1. Configure staging secrets (never production data/credentials).
cp .env.example .env   # set POSTGRES_PASSWORD, JWT_SECRET (>=32 chars),
                       # APP_ENV=production, CORS_ORIGINS for staging
# 2. Build + start db (postgres:16.6-alpine) and api only.
docker compose build api
docker compose up -d db api
docker compose ps            # both healthy/running; record image digests:
docker compose images
# 3. Migrations run via the api startup schema guard; verify head:
docker compose exec api alembic current   # expect single head, no error
docker compose exec db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c '\dt' -c 'select version();'
```

Seed the synthetic dataset **into a throwaway staging database**
(demo seed refuses production-looking URLs and `APP_ENV=production`;
run it from a one-off container/host venv with `APP_ENV=development`
against a separate `fpa_perf` database, never the staging app DB):

```bash
docker compose exec db createdb -U "$POSTGRES_USER" fpa_perf
cd backend
DATABASE_URL="postgresql+psycopg://$POSTGRES_USER:$POSTGRES_PASSWORD@localhost:5432/fpa_perf" \
APP_ENV=development STORAGE_DIR=/tmp/fpa-perf-storage \
  .venv/bin/python -m seed.demo --inspections 50000 --confirm-demo
# (Publish db port 5432 only on the staging host / use a compose
#  override; do not expose Postgres publicly. Repeat with
#  --inspections 5000/10000/25000 top-ups if per-scale curves wanted,
#  measuring at each scale before growing, as the SQLite run did.)
docker compose exec db psql -U "$POSTGRES_USER" -d fpa_perf \
  -c 'ANALYZE;' \
  -c 'select count(*) from inspections;' \
  -c 'select count(*) from inspection_checkpoints;'
```

Point a benchmark api instance at `fpa_perf` (compose override
`DATABASE_URL`, `APP_ENV=development`, `SEED_DEMO_USERS=1` only for
this throwaway DB), wait for `GET /api/v1/health` + `/ready`, log in
as the synthetic demo QM user, then measure each endpoint with
3 warmup + 20 timed iterations over real HTTP (uvicorn + network,
unlike the in-process SQLite run), e.g. with a small Python/`httpx`
loop or `hey -n 20 -c 1` per endpoint; concurrency: 20 parallel
`GET /dashboard/summary`. Endpoints/budgets: dashboard summary,
NG pareto, aging (400ms p95), inspection list + machine/status
filters + barcode lookup (200ms), part search (80ms), R7 report
Excel (≤15s) / PDF (≤10s) at the 5,000-row cap — budgets from
`docs/API-CONTRACT-AND-PERFORMANCE.md` §5. Note: `perf/benchmark.py`
is SQLite-only (it ignores ambient `DATABASE_URL` by design), so it
cannot produce these numbers; do not point it at Postgres and claim
otherwise. Also capture plans:

```bash
docker compose exec db psql -U "$POSTGRES_USER" -d fpa_perf \
  -c 'EXPLAIN (ANALYZE, BUFFERS) SELECT ... -- dashboard/list hot queries'
```

Record in this file (new dated section, raw JSON/log committed under
`backend/perf/results/`): host spec, commit, image digests,
Postgres version + non-default settings (`shared_buffers`,
`work_mem`, `max_connections`), dataset counts, per-endpoint
n/p50/p95/max, concurrency wall/throughput/errors, budget verdicts,
and any index/cache change made as a result. Only then may the
dashboard p95 ≤400ms budget and FPA-QA-010 be marked verified.
Tear down afterwards: `docker compose down` and drop `fpa_perf`
(keep `pgdata` only if staging data must persist).


### Dashboard-cache re-measure attempt (2026-12-27, SQLite) — invalid, not quotable

Attempted on the kept benchmark DB (`backend/perf/.work/perf-benchmark.db`,
47,000 inspections / 940,000 checkpoint rows at attempt time — the DB
had been partly reused since the 50k run) by calling
`dashboard_summary()` directly, cache cleared, then warm repeats.
The shared VM was under extreme contention from parallel workstreams
(load average ≈ 8.8–9.2 on 1.5 shared CPUs; a full backend pytest
suite and web vitest were running concurrently): the cold call took
83.5s and warm cache-hit calls did not complete inside a 100s
timeout; the cache fingerprint query alone measured 481–1,044ms
warm (3,843ms first) under that load. **These numbers measure
contention, not the cache, and must not be quoted as dashboard
performance.** The cache mechanism (15s TTL, fingerprint invalidation)
is code-verified and covered by dashboard QA tests; certifying
p95 ≤ 400ms requires the quiet-host staging run above (Postgres) or
a quiet-machine SQLite re-run of `perf/benchmark.py`. FPA-QA-010
remains **Blocked/Partial** until then.
