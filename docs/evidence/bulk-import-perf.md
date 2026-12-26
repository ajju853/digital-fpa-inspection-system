# Bulk Import + QR Labels — Performance Evidence (Phase 6 + perf fix)

Measured 2026-12-26. Only numbers actually observed in these runs are
claimed. Three runs of the same script are reported: the original
Phase 6 run, a same-session re-run of the unfixed code, and the run
after the batching fix.

## Method

- Script: `backend/perf/bulk_import_perf.py`
  (`cd backend && .venv/bin/python perf/bulk_import_perf.py`, prints JSON).
- Original run: clean git worktree of commit `63d54e4` (bulk import + QR
  backend).
- Before re-run (this fix session): clean worktree of `ef612e9`
  (bulk code identical to `63d54e4`), run immediately before the fix.
- After run: clean worktree of `08b8f45` (the fix commit), so other
  agents' uncommitted changes in the shared tree were excluded in all
  three runs. The shared-tree venv python was used for the worktrees.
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
- Caveat: single runs on the shared dev VM (1.5 CPU) while other agents
  were also running work — load average was in double digits during
  parts of all three runs; absolute times are indicative, not
  production figures. No Postgres, Docker, or network measurement was
  made. That the after-run 5,000-row total is ~21x faster than the
  same-session before-run despite comparable contention is the signal;
  the exact seconds will differ on an idle machine.

## What the fix changed (`08b8f45`)

- Preview: existing machines/parts/checkpoints, areas and checkpoint
  sequence owners are preloaded **once**, column-only, restricted to
  the codes in the file (`func.upper(code) IN (...)`), instead of
  loading every master-data ORM entity into the session. `.xlsx`
  parsing is a single `iter_rows` pass. The committed-duplicate check
  selects only the job id (not the `parsed_rows` JSON), and
  `db.refresh(job)` (which re-read that JSON) is gone.
- Commit: existing records, machine/part details and part revisions
  are preloaded into dicts with a constant number of queries; new
  machines/parts/checkpoints (+ QR codes, revisions, details) are
  collected and inserted with `add_all` + **one** flush, using
  explicit UUIDs so dependents need no intermediate flush. The old
  code did a per-row `func.upper(code) = ?` table scan, a per-row
  details query and a per-row `flush()` — and each flush dirty-checks
  every object already in the session, so commit was O(rows²).
- Import history is column-only (it never returned `parsed_rows`,
  but used to load up to 200 full jobs including that JSON).
- Concurrency: partial unique index
  `uq_import_jobs_committed_file` on
  `(uploaded_by, entity_type, file_sha256) WHERE status='COMMITTED'`
  (migration `b7c4d9a21f03`, revises `7900043d10a1`), and
  `commit_import` maps `IntegrityError` (and SQLite lock-timeout
  `OperationalError` when the duplicate landed) to a clean
  **409 `IMPORT_DUPLICATE`** after rollback, with no raw SQL in the
  message and the job left `PREVIEWED` as on the sequential path.

## Results

### Machine import preview + commit

After (`08b8f45`):

| Rows | .xlsx bytes | Preview (s) | Commit (s) | Preview+commit (s) | Created |
|---:|---:|---:|---:|---:|---:|
| 100 | 8,267 | 0.306 | 0.703 | 1.009 | 100 |
| 500 | 20,601 | 0.897 | 1.513 | 2.410 | 500 |
| 1,000 | 35,909 | 1.416 | 1.429 | 2.844 | 1,000 |
| 5,000 | 158,500 | 4.996 | 7.513 | 12.508 | 5,000 |

Before, same session, unfixed (`ef612e9` worktree):

| Rows | Preview (s) | Commit (s) | Preview+commit (s) | Created |
|---:|---:|---:|---:|---:|
| 100 | 0.900 | 2.595 | 3.495 | 100 |
| 500 | 1.508 | 12.385 | 13.893 | 500 |
| 1,000 | 3.121 | 16.888 | 20.009 | 1,000 |
| 5,000 | 134.483 | 126.692 | 261.175 | 5,000 |

Before, original Phase 6 run (`63d54e4` worktree):

| Rows | Preview (s) | Commit (s) | Preview+commit (s) | Created |
|---:|---:|---:|---:|---:|
| 100 | 0.627 | 1.375 | 2.002 | 100 |
| 500 | 1.083 | 17.923 | 19.007 | 500 |
| 1,000 | 13.889 | 18.205 | 32.094 | 1,000 |
| 5,000 | 164.305 | 262.373 | 426.678 | 5,000 |

All rows valid at every size in every run (invalid/duplicate/existing
= 0); commit summary `created` equals row count each time. `.xlsx`
generation time (excluded): after-run 0.092 / 0.610 / 0.666 / 1.409 s.

5,000-row preview+commit: **426.678 s → 261.175 s → 12.508 s**
(original → same-session before → after), i.e. ~21x faster than the
same-session before-run and well under the 60 s target even under
heavy shared-VM contention. Scaling after the fix is roughly linear
in rows. Peak RSS after-run: 143.4 MiB at start, 174.4 MiB after QR
generation, 185.5 MiB final (before re-run: 143.1 → 165.8 MiB).

### QR label PDF, 41 machines

| Run | Status | Time (s) | PDF bytes |
|---|---:|---:|---:|
| Original | 200 | 7.288 | 749,249 |
| Before re-run | 200 | 8.493 | 747,724 |
| After | 200 | 7.485 | 744,604 |

QR generation was not changed by this fix; the spread is VM contention.

### Concurrent duplicate import submission

Same 50-row file, two threads (separate `TestClient`s, barrier-synchronised):
both previewed concurrently, then both committed concurrently.

After (`08b8f45`): wall time 1.187 s.

| Thread | Preview | Preview (s) | Commit | Commit (s) | Result |
|---|---|---:|---|---:|---|
| 1 | 200 | 0.401 | **409** | 0.190 | `IMPORT_DUPLICATE`, rolled back |
| 2 | 200 | 0.414 | 200 | 0.123 | created 50 |

The loser now receives the clean **409 `IMPORT_DUPLICATE`**
("This exact file was already imported and committed (job …)"), with
no raw SQL leaked and no double-creation.

Before (both unfixed runs): one commit succeeded (created 50), the
other returned **500 `IMPORT_FAILED`** with
`UNIQUE constraint failed: machines.code` and the full SQL statement
in the message, rolled back — integrity held, but the loser got a
500 instead of a 409 because the file-hash idempotency check is
check-then-act with (then) no unique constraint on committed jobs.
Wall time: 15.092 s original, 5.424 s before re-run.

Sequential control (all runs): re-previewing the same file after
commit returned **409 CONFLICT** — "This exact file was already
imported and committed (job …)" — as designed.

Regression tests for this behaviour:
`test_concurrent_duplicate_commit_one_wins_other_409`,
`test_duplicate_commit_integrity_error_maps_to_409` (deterministic
race-window fault injection + direct partial-index check) and
`test_large_machine_import_1000_rows` in
`backend/tests/test_bulk_import_qr.py` (27 passed; `test_api` 13
passed; `test_contract` 5 passed + 1 pre-existing failure in the
gauges certificate route, unrelated to bulk import).

## Not measured

Parts/checkpoints import timing (same batching applied, not separately
measured); `create_or_update` mode timing; Postgres; real HTTP/network;
browser upload; repeated runs / percentiles (single run each); memory
beyond peak RSS of the test process.
