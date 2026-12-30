# E2E Final Verification Report — Slices A–H integrated on main 4a9a579

Date: 2026-12-30 · Base: main `4a9a579a07128cda2e489080ea65e0f73a58feaa`
(remote main verified at this SHA before push) · Integration tree:
isolated detached worktree at 4a9a579, all eight slices applied and
reconciled. No production DB/storage/secrets touched: the integration
tree contains no `backend/fpa.db`; the real
`backend/fpa.db` sha256 was
`901788b898b5aa7a806e41e362563f343ec72459561aa574351a18dec78eea9c`
before and after integration and test runs (re-verified at push time).

## What was integrated

| Slice | Scope | Integration |
|---|---|---|
| A | Backend core/admin/auth/FPA/review/release/patrol/changeover live E2E (~150 probes) | patch + new test file |
| B | SQM + containment/NCR/CAPA live API E2E | 4 source files + new test file copied from slice tree |
| C | Security regressions (LIKE-wildcard escaping, password-reset token single-use race, evidence sha256 integrity, storage-path containment) | patch (applied over B with offsets, clean) |
| D | Web + TV Playwright route matrix (25 routes × 5 roles × desktop/mobile + TV) | 2 E2E scripts only — no app-code change, no bug found |
| E | Mobile audit | patch, 17 mobile files |
| F | Performance/scale (200 machines / 1000 parts / 10,000 inspections) | patch incl. Alembic migration `a9b8c7d6e5f4` (down_revision `f0a1b2c3d4e5`, previous single head) |
| G | Alembic/integrity/FK/UAT-seed/CI | patch; `.github/workflows/ci.yml` included locally for tests but **excluded from the snapshot push** (workflow scope — see below) |
| H | Dashboard/QI/reports/gauges/golden/templates/grades/settings/bulk/QR/notifications/audit live E2E | diff vs base applied as patch + new test file |

### Overlap reconciliation (done by hand, not blind-merged)

- `routers_master.py` (A + C + H), `sqm_service.py` /
  `containment_service.py` / `ncr_service.py` (B + C),
  `routers_platform.py` (C + F + H), `routers_inspections.py` (C + F),
  `routers_golden.py` (C + H), `backend/alembic/env.py` (F + G):
  all hunks applied; offsets only, except:
- C and H both added sha256 integrity checks for golden-sample and
  reference-photo downloads. Kept one copy (C's
  `PHOTO_INTEGRITY_ERROR`, which C's tests pin); removed H's duplicate
  blocks, one of which fuzz-matching had misplaced into the upload
  handler (would have been a syntax error — caught by compile check
  before any test run).

## Bugs fixed by this integration (per slice, all with regression tests)

- **A (2):** rule_set policy values silently ignored (stored 200,
  fell back to REVIEW — QM believed a policy was in force that never
  applied) → 422 per-field; SELECT checkpoint with no options
  evaluated PASS → UNSET.
- **B (10):** manual containment hold by lot code did not block SQM
  batch release; ASL suspended after IQC accept did not block release;
  soft-deleted supplier did not block release; partial batch release
  double-issue on retry (now optional `client_event_id` replay);
  GRN future mfg_date + fractional PCS qty accepted; SCAR
  iqc/batch mismatch + past due date accepted; logged SCAR response
  overwritable/backdatable; repeat-defect counted by batch created_at
  instead of IQC decided_at; CAPA complete replay by non-owner;
  containment hold could link to a CLOSED NCR.
- **C:** LIKE wildcards in search (`q=%` dumped every hold/NCR);
  password-reset token not single-use under concurrent use;
  tampered evidence bytes served without sha256 check;
  object keys could resolve outside the storage root.
- **D (0):** no bug found; 261 matrix checks (183 pass / 78
  guard-blocked as expected / 0 fail) + 22 probes (20 pass / 2
  guard-blocked / 0 fail) on the base tree.
- **E (5):** IQC offline photos were plaintext cache URIs (OS purge →
  infinite retry, never submitted) → encrypted vault; multipart
  uploads had no 401-refresh/timeout → shared `apiMultipart`;
  silent list truncation (single-page fetches) → page-walk;
  notifications capped at 25 with understated unread count → cursor
  walk; hardcoded `ACTION` / `Updated … IST` i18n leaks → en/hi/mr keys.
- **F (perf, measured at scale):** missing/covering indexes
  (migration `a9b8c7d6e5f4`), dashboard fingerprint full scans,
  FPA-only aggregates joining all kinds, dashboard cold-cache
  stampede (single-flight lock), register search 5-table JOIN,
  page-mode offset walk, patrol slot-generation N+1 (~1600 queries
  at 200 machines → 2 preload queries), TV schema reflection per poll.
  Absolute ms were inflated by shared-CPU contention; query counts /
  EXPLAIN plans are the load-independent evidence (see slice F report).
- **G (5):** CI workflow missing on main (2 tests failed on pure
  baseline for exactly this); UAT seeder never upgraded an existing
  sandbox DB (app refused to boot after a pull); symlinked sandbox
  paths could defeat UAT isolation and write into the real DB;
  demo seed accepted the real `fpa.db` and fake-localhost hostnames;
  in-process Alembic disabled all app loggers.
- **H (11):** gauge PATCH `is_active: null` → 500; future
  calibration_date accepted; whitespace-only QI shift name stored
  blank; reports extreme date bound → 500; audit inverted date range
  silently empty 200; deleting already-deactivated reference photo →
  second 200 + duplicate audit; grade/golden content served without
  sha256 check (deduped with C, above); template create against
  soft-deleted part; unbounded QR `machine_ids` list; unbounded
  barcode-regex length; whitespace push-token/device_id accepted.

## Verification on the merged tree (this run, honest counts)

- Targeted slice regressions (A+B+C+F+H new tests + Alembic fresh
  integrity): **32 passed**.
- Backend full suite: **1815 passed, 0 failed** (821.67s; first merged run was 1811 passed / 4 failed — the 4 integration failures below were fixed and the full suite re-run green).
- Web: vitest **47 files / 446 tests passed**; `npm run build`
  (tsc + vite) **passed**.
- Mobile: `tsc --noEmit` **passed**; Jest **97 suites / 1020 tests
  passed** (baseline 96/1007; +13 slice-E tests).
- Live smoke on merged tree: temp-DB TestClient smoke: `/api/v1/health`, login + forced password change + relogin, dashboard summary, shop-floor TV (auth + public unauth), audit verify-chain, SQM suppliers, containment, NCR, machines — all 200.
- Slice D Playwright matrix was run by slice D on the base tree
  (web app code is unchanged by A–H; only the 2 scripts were added).
  It was **not** re-run end-to-end on the merged tree in this
  integration pass; web unit tests + production build were.
- Expo web export was verified by slice E on its tree, not re-run
  here; mobile tsc + full Jest were re-run on the merged tree.

### Integration failures found by the first full run and fixed

1. Release-gate state precedence: slice B's new `QUARANTINE_HOLD_OPEN`
   raw-material reason mapped the gate to `BLOCKED`, masking the
   `QUARANTINED` state (2 existing alias tests). Now
   `QUARANTINE_HOLD_OPEN` yields `QUARANTINED`, and B's
   `ASL_NOT_APPROVED` (previously unmapped — state could read `VALID`
   while `can_release` was false) yields `BLOCKED`.
2. QA contract-alignment parser did not recognise slice E's new
   `apiMultipart` call sites (POST-only); parser updated, so the
   frontend↔backend route check covers them again.
3. Existing SQM scorecard test created a born-overdue SCAR, which
   slice B now correctly rejects (422); test now creates a future-due
   SCAR and time-travels the due date via SQL (same pattern as its
   expiry time-travel), preserving the late-response assertions.

## CI workflow — excluded from push, action needed

`.github/workflows/ci.yml` (slice G) is present in the integration
tree and the 2 backend tests that assert it pass locally, but the
GitHub snapshot push cannot carry workflow files (no `workflow`
scope). It is therefore **not** in the pushed commit, and main still
has no CI running until Ajju adds the file manually
(GitHub → Actions → new workflow, or push with a workflow-scoped
token). Consequence, stated plainly: on the pushed tree those 2
CI-asserting tests will fail until ci.yml lands — same as baseline
main today (1778 passed / 2 failed on pure 4a9a579 for this reason).
The PostgreSQL/docker CI jobs are also unproven locally (no
docker/PG on this VM); first CI run is their proof. Pillow
CVE-2026-137940 waiver in CI still needed (lock pins pillow==13.0.0).

## Manual / pending — NOT verified by any of this

- **Physical Android/Redmi device UAT**: camera capture, torch,
  scanner reticle, freezeOnBlur remount, keyboard behaviour,
  airplane-mode/app-kill auto-sync, encrypted vault on real FS,
  LAN server URL. Nothing here proves these.
- **Production blockers unchanged**: real company inputs (checkpoint
  names/limits, Grade B/C rules/photos, machine names, gauge
  register, logo, ~7-year retention confirmation), isolated staging
  PostgreSQL/Docker + backup/restore drill, production SMTP and
  FCM/APNs credentials, company UAT sign-off. Verdict remains
  **UAT/Staging GO, Production NO-GO**.
- Open product decisions recorded by slices, not changed: direct
  QE/QM approve of NG-REJECTED inspection; two concurrent OPEN
  changeovers per machine; inspection on non-current part revision;
  NORMAL IQC inspected_qty << sample_qty semantics; GRN unit
  whitelist; NCR preventive_summary/due_date at creation;
  IQC_REJECT quarantine-release lot-state inconsistency; Admin
  four-eyes defeat via QM/QE creation with known temp password
  (needs dual control / activation links — main unfixed High);
  single-QM golden-sample deadlock; mobile Idempotency-Key;
  batch/lot required on submit; audit-chain tail truncation;
  offline QR validation; TV gzip / export job queue / patrol
  SYNC_SLOT_LIMIT at scale; 105 unindexed FK columns (observation).
- Hindi/Marathi wording remains illustrative pending Quality review.
- Mobile/web clients should start sending `client_event_id` on SQM
  batch release for offline-safe issue (slice B); callers that send
  none keep old behaviour.
- Expo web SPA deep links need host rewrite of unknown paths to
  `index.html` (deployment config, not app code).
