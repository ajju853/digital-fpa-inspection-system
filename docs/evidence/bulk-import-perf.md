# Bulk Import + QR Labels — Performance Evidence (Phase 6)

Measured 2026-12-26. Only numbers actually observed in this run are claimed.

## Method

- Script: `backend/perf/bulk_import_perf.py`
  (`cd backend && .venv/bin/python perf/bulk_import_perf.py`, prints JSON).
- Code under test: clean git worktree of commit `63d54e4` (bulk import + QR
  backend), so other agents' uncommitted changes in the shared tree were
  excluded.
- Isolated temporary SQLite DB + storage dir, env pattern copied from
  `backend/tests/conftest.py` (`SEED_DEMO_USERS=1`, demo admin login incl.
  forced password change). FastAPI `TestClient` (in-process, no network).
- Synthetic machine rows only, all valid (`create_only`, areas
  MOULDING/ASSEMBLY_ONLINE/FIREWALL), unique codes per size. Sizes ran
  sequentially in one DB, so later sizes ran against a machines table already
  grown by earlier sizes (41 seeded + 100 + 500 + 1,000 before the 5,000 run).
- QR PDF measured first, against the 41 seeded active machines, via
  `POST /api/v1/qr-labels/pdf` with explicit `machine_ids`.
- Memory: `resource.getrusage(RUSAGE_SELF).ru_maxrss` peak RSS (MiB).
- Caveat: single run on the shared dev VM while other agents were also
  running work; absolute times are indicative, not production figures.
  No Postgres, Docker, or network measurement was made.

## Results

Peak RSS: 141.6 MiB at start, 165.1 MiB after QR generation, unchanged
(165.1 MiB peak) through all imports and the concurrency test.

### Machine import preview + commit

| Rows | .xlsx bytes | Preview (s) | Commit (s) | Preview+commit (s) | Created |
|---:|---:|---:|---:|---:|---:|
| 100 | 8,265 | 0.627 | 1.375 | 2.002 | 100 |
| 500 | 20,600 | 1.083 | 17.923 | 19.007 | 500 |
| 1,000 | 35,908 | 13.889 | 18.205 | 32.094 | 1,000 |
| 5,000 | 158,499 | 164.305 | 262.373 | 426.678 | 5,000 |

All rows valid at every size (invalid/duplicate/existing = 0); commit summary
`created` equals row count each time. `.xlsx` generation time (excluded from
the measurements above): 0.183 / 0.415 / 1.788 / 3.010 s respectively.

Interpretation (observation, not proven root cause): scaling is clearly
super-linear and a 5,000-row import took ~7.1 minutes preview+commit in this
environment. Suspected contributors, from code reading only: commit does a
per-row `func.upper(Machine.code) = ?` lookup (no functional index, so a scan
per row against a growing table) plus a `flush()` per created machine, and
the run shared CPU with other agents. Preview loads all existing machines
into a dict once. Optimisation (batch lookups, bulk insert, async job) is
recommended before relying on 5,000-row imports in production; typical
41-machine / few-hundred-row master-data loads are seconds-scale here.

### QR label PDF, 41 machines

| Machines | Status | Time (s) | PDF bytes |
|---:|---:|---:|---:|
| 41 | 200 | 7.288 | 749,249 |

### Concurrent duplicate import submission

Same 50-row file, two threads (separate `TestClient`s, barrier-synchronised):
both previewed concurrently, then both committed concurrently.

| Thread | Preview | Preview (s) | Commit | Commit (s) | Result |
|---|---|---:|---|---:|---|
| 1 | 200 | 7.091 | 200 | 5.188 | created 50 |
| 2 | 200 | 6.814 | **500** | 5.485 | `IMPORT_FAILED`, rolled back |

Wall time for the pair: 15.092 s. The losing commit failed with
`UNIQUE constraint failed: machines.code` and was rolled back — **no
double-creation; data integrity held**. But the loser received HTTP 500
(`IMPORT_FAILED`, with the raw SQL error in the message) instead of the clean
409 the sequential path returns: the file-hash idempotency check is
check-then-act with no unique constraint on `(file_sha256, entity_type)`, so
two concurrent commits race past it. Fix options (not implemented here):
unique partial index on committed `(file_sha256, entity_type)`, or catch
`IntegrityError` at commit and map to 409.

Sequential control: re-previewing the same file after commit returned
**409 CONFLICT** — "This exact file was already imported and committed
(job e5bcf703-2709-4b37-ae4a-9484807fbd1f)" — as designed.

## Not measured

Parts/checkpoints import timing; `create_or_update` mode; Postgres;
real HTTP/network; browser upload; repeated runs / percentiles (single run);
memory beyond peak RSS of the test process.
