# QA / Integration Report — Digital FPA Inspection System

## Current evidence — reconciled 2026-12-27 (FPA-QA-017)

> This section is the **single current evidence summary**. Everything
> below it in this document is dated 2026-12-26 (or earlier) and is
> **historical**: its counts (81 routes / 312 tests / 32 tables /
> 23 permissions / 28 screens) describe the code as it was then and
> must not be quoted as current. Counts below were taken personally
> on 2026-12-27 (branch `feat/complete-system`, base commit
> `93bdad8`; file counts are from that committed tree via
> `git ls-tree`, so uncommitted in-flight workstreams are excluded —
> recount at release). No result below is claimed
> without the stated method; anything not re-run is labelled
> unverified.

| Item | Current count | How counted |
|---|---:|---|
| Backend API operations | **169** (140 OpenAPI paths, all under `/api/v1`) | `app.openapi()`: sum of get/post/put/patch/delete per path |
| Database tables | **59** | `len(Base.metadata.tables)` after importing `app.main` (all model modules registered) |
| Permissions / roles | **32 permissions, 4 roles** | `len(app.permissions.PERMISSIONS)`, `len(ROLES)` |
| Mobile route screens | **37** route files (39 `.tsx` under `mobile/app/` incl. 2 `_layout.tsx`) | `git ls-tree -r --name-only 93bdad8 mobile/app` |
| Machines / checkpoints (seed) | **41 machines (Moulding 29, Assembly Online 7, Firewall 5); 20 checkpoint placeholders** | `backend/app/seed.py`: `AREAS` counts 29+7+5; checkpoint loop `range(1, 21)` |
| Backend tests | **528 test functions in 39 files**; collected count **not re-verified** in this recount (collect-only timed out under concurrent load; the earlier 814-collected figure was for the smaller 485-function suite and is stale) | AST count of `test_*` functions in `backend/tests/test_*.py` |
| Backend tests re-run for QA-016 | **36 passed** | `pytest tests/test_password_reset_push.py tests/test_auth_logout_revocation.py tests/test_security_attacks.py tests/test_gauges.py -q` (2026-12-27) |
| Full backend suite | **Unverified in this reconciliation** — not re-run end-to-end here; historical 312-passed claim below is dated 2026-12-26 | — |
| Mobile / web suites | **Unverified in this reconciliation** — historical 13/16-test claims below are dated 2026-12-26 and the suites have grown since (23 mobile test files, 16 web test files at base commit) | `git ls-tree -r --name-only 93bdad8 mobile/__tests__ web/src` |
| Postgres/Docker performance | **Blocked/unverified** — no Docker/Postgres on this machine; see `docs/PERFORMANCE.md` staging procedure | — |
| Push notifications | **Sandbox only** — dispatch recorded, no real FCM/APNs delivery; see `docs/PUSH-AND-PASSWORD-RESET.md` | — |
| Password reset | Implemented end-to-end 2026-12-27 (FPA-QA-016); production email needs company SMTP config | `docs/PUSH-AND-PASSWORD-RESET.md` |

---

Date: 2026-12-26 · Branch: `feat/complete-system` · Workstream: QA/Integration
Scope of this workstream: new tests in `backend/tests/` + this report only.
No mobile/web/backend application code was modified; no commit/push (coordinator).

## Evidence (exact commands, real output, 2026-12-26) — historical, see current-evidence section above

Baseline before this workstream:

```
cd backend && .venv/bin/python -m pytest tests/ -q
→ 44 passed
```

New QA tests only:

```
cd backend && .venv/bin/python -m pytest tests/test_qa_scenarios.py tests/test_qa_contract_alignment.py -q
→ 30 passed, 10 xfailed
```

Full suite after this workstream:

```
cd backend && .venv/bin/python -m pytest tests/ -q
→ 74 passed, 10 xfailed, 4 warnings
```

`xfailed` = known gaps pinned with `pytest.mark.xfail(strict=True)` and a
requirement reference. They are **not** passes. If a gap is fixed, the test
XPASSes (strict) and fails the suite until the marker is removed — by design.

New files:

| File | Tests | Covers |
|---|---:|---|
| `backend/tests/test_qa_scenarios.py` | 32 (28 pass, 4 xfail) | Scenarios A–J, negative cases, dashboard=DB cross-check, Excel/PDF validation |
| `backend/tests/test_qa_contract_alignment.py` | 8 (2 pass, 6 xfail) | Mobile+web API-call extraction vs backend route table, known payload/shape mismatches |

## How scenarios are made deterministic (no invented quality rules)

A part-scoped QA template is created **through the real API** (QE creates,
QM publishes — the same flow Quality will use): CP-01 required + photo
required, CP-02 required, CP-03 optional, CP-04…CP-20 disabled placeholders.
Labels read "QA DEMO checkpoint CP-xx (test fixture)" — these are **not**
company checkpoint names or acceptance limits. The fixture rule set
(NG→REJECT, grade A PASS / B REVIEW / C REJECT) exists only to exercise every
status path in tests; it is **not** a production Grade B/C rule. Production
rules remain unconfigured until Quality configures them, and unconfigured
rules route to `UNDER_REVIEW`, never auto-approve (scenario A2 + existing
`test_status_engine.py`). Part-scoped precedence (part > global) keeps the
global template and other workstreams untouched.

## Scenario matrix A–J (mock-data scenarios, API level)

| # | Scenario | Expected (backend rule) | Result |
|---|---|---|---|
| A | All OK + grade A + evidence + 3 barcodes, configured rules | `APPROVED`, `ALL_RULES_PASSED`, verdicts PASS | ✅ Tested |
| A2 | All OK on global template | `APPROVED` only if published rules configured, else `UNDER_REVIEW` + `RULES_NOT_CONFIGURED` | ✅ Tested |
| B | Single NG (with remark) | `REJECTED` (fixture NG policy), `NG_CHECKPOINT CP-01`, in QE queue | ✅ Tested |
| C | Multiple NG (CP-01+CP-02) | `REJECTED`, both NG reasons listed | ✅ Tested |
| D | Missing required photo evidence | Submit 422 `INCOMPLETE_INSPECTION` / `photo:required`, stays DRAFT; after upload submit succeeds | ✅ Tested |
| E | Incomplete (nothing filled) | 422 listing checkpoint/barcode/grade/photo missing; optional CP-03 not listed | ✅ Tested |
| F | Optional checkpoint skipped | `APPROVED`, optional verdict `UNSET` | ✅ Tested |
| G | Review required (grade B, fixture B→REVIEW) | `UNDER_REVIEW` + `GRADE_OUTCOME`, in QE queue | ✅ Tested |
| H | Correction requested (`REQUEST_REVISION`) | Original preserved exactly (status, number, NG value/verdict, barcodes); new DRAFT revision +1 pre-filled; revision listed | ✅ Tested |
| I | Approved after review | `UNDER_REVIEW` → QE `APPROVE` → `APPROVED`, review recorded | ✅ Tested |
| J | Rejected after review | `UNDER_REVIEW` → QM `REJECT_CONFIRM` → `REJECTED` | ✅ Tested |

## Negative cases

| Case | Result |
|---|---|
| Unknown machine / unknown part revision on create | ✅ 422 |
| Inactive machine: create inspection, QR validate | ✅ 422 / 404 |
| Invalid QR: empty, malformed, bad checksum, unknown token (valid checksum) | ✅ 422 / 422 / 422 / 404 |
| Unauthorized role: inspector review/dashboard/users, no token | ✅ 403 / 401 |
| Self-review (four-eyes): QE reviews own submission | ✅ 403 |
| Duplicate submission: same Idempotency-Key replay; re-submit without key; key reuse with different payload | ✅ replay identical id/number/status/version; 409; 422 `IDEMPOTENCY_KEY_REUSE` |
| Missing barcode (2 of 3), invalid format (>128 chars → `INVALID_FORMAT` blocks submit), unknown barcode type, manual without reason | ✅ 422 with exact missing codes |
| Invalid image: wrong content type, fake magic bytes (quarantined), oversized >10 MB | ✅ 422, `QUARANTINED` |
| Expired access token / garbage token | ✅ 401 `TOKEN_EXPIRED` / 401 |
| Historical modification: PATCH/PUT checkpoints/PUT barcodes/DELETE/photo add/photo delete/re-approve on submitted record | ✅ all 409, record unchanged |
| Review on DRAFT; review without comment (APPROVE/REJECT_CONFIRM/REQUEST_REVISION); unknown review action | ✅ 409 / 422 / 422 |
| Unknown checkpoint id in results; unknown surface grade | ✅ 422 |
| NG without remarks | ❌ **Partial — gap QA-02** (xfail) |
| Administrator approving an inspection | ❌ **Partial — gap QA-01** (xfail) |
| Stale `expected_version` conflict | ❌ **Partial — gap QA-09** (xfail, backend 500) |

## Dashboard = DB cross-check

`test_dashboard_figures_match_database` compares the dashboard API against
direct SQL counts on the same DB: `total`, `by_status` (each + sum),
`by_area` totals, `by_machine` sum, `by_inspector` sum, `ok_vs_ng` vs
checkpoint verdict counts, `approval_rate` recomputed, and NG Pareto vs
SQL NG-by-checkpoint (incl. cumulative share = 1.0). **All match.**
Note: `by_machine` is capped at 41 rows in the API; reconciliation is exact
only while ≤41 machines have inspections (true in test/demo data: 41
machines total). Date-range filtering is inconsistent — gap QA-03 (xfail).

## Excel / PDF report validation

| Check | Result |
|---|---|
| R1 Excel: headers, inspection number, status, machine, part number, grade, all 3 barcodes, NG checkpoint list, `row_count=1` | ✅ parsed with openpyxl, cell-level asserts |
| R1 PDF: `%PDF`, inspection number, status, machine, part, all 3 barcodes, CP-01/02/03, NG, photo count | ✅ text extracted from ASCII85+Flate streams |
| Formula injection: hostile part number `=2+5+cmd…`, barcodes `=HYPERLINK…`, `+2+2`, `@SUM…` | ✅ cells escaped with leading `'`, `data_type != 'f'` |
| R9 Excel "NG by checkpoint" sheet vs SQL counts | ✅ exact match |
| R5 barcode traceability finds the inspection | ✅ |

## Mobile + web API contract alignment

Static extraction of every `api()` / `apiBlob()` / `fetch()` call site in
`mobile/app`, `mobile/src`, `web/src` (excluding `*.test.*`), normalized and
matched against the backend route table (OpenAPI paths — see QA-10):

- **82 call sites** (mobile 37, web 45), **58 unique (method, path)** pairs,
  **81 backend routes (2026-12-26; 169 operations / 140 paths at 2026-12-27 count)**. **Every frontend call matches a backend route**
  (method + path). ✅
- Payload/response-shape mismatches below are pinned as xfail tests or
  listed as observations. Mobile/web code was not changed (out of scope).

## Gaps found (honest Partial list — fix owners: backend/mobile/web)

| ID | Severity | Gap | Evidence |
|---|---|---|---|
| QA-11 | **Critical** | Mobile barcode step sends `scan_source: "CAMERA"`; backend DB enum is `SCAN`/`MANUAL` and the schema does not validate → **500 on every camera-scanned barcode**, and the invalid row is committed before the failure, poisoning later loads of that inspection | xfail `test_mobile_camera_scan_source_accepted` (cleanup included so the suite is not poisoned) |
| QA-02 | High | NG without remarks is accepted and submitted; PRD FR-061/AC-06/BR-04 require backend to block | xfail `test_negative_ng_without_remarks_blocked` |
| QA-09 | High | Stale `expected_version` → **500** (UUID/datetime in error details not JSON-serializable) instead of 409 `CONFLICT` with current state; offline-sync conflict handling depends on this | xfail `test_negative_version_conflict_returns_409` |
| QA-01 | Medium | Administrator can approve/reject inspections (all permissions granted); PRD separation of duties says admin cannot | xfail `test_negative_admin_cannot_approve_inspection` |
| QA-07 | Medium | Mobile camera creates checkpoint photos **without `checkpoint_id`**, so a `photo_required` checkpoint's evidence gate can never be satisfied from mobile (submit always 422 `photo:required`) | xfail `test_mobile_checkpoint_photo_sends_checkpoint_id` |
| QA-05 | Medium | Web Users page requests `GET /users?page_size=200`; backend caps at 100 → 422, page cannot load | xfail `test_web_users_page_size_accepted` |
| QA-06 | Medium | Mobile reads `machine_name`/`inspector_name`/`area_name` and renders `status_reasons` as `string[]`; backend returns nested `machine{}`/`inspector{}` and `status_reasons: [{code,message}]` → blank labels, `[object Object]`, render-crash risk on detail screen | xfail `test_mobile_inspection_shape_fields` |
| QA-04 | Low | Mobile `POST /sync/sessions` sends `{device, pending}`; backend requires `device_id` → 422, swallowed by mobile try/catch; sync sessions never recorded | xfail `test_mobile_sync_session_payload_accepted` |
| QA-08 | Low | Web Audit paginates with `?cursor=`; backend `/audit-logs` has no cursor param, always `next_cursor=null, has_more=false` → history beyond first page unreachable | xfail `test_audit_logs_cursor_pagination` |
| QA-03 | Low | Dashboard `date_from/date_to` filters only `total`/`by_status`; `by_area`, `by_machine`, `by_inspector`, `ok_vs_ng`, `trend`, `recent` ignore the range → filtered figures do not reconcile | xfail `test_dashboard_date_filter_applies_to_all_figures` |
| QA-10 | Low | Existing `test_contract.py` route enumeration via `app.routes` returns **zero** `/api/v1` routes on this FastAPI version (lazy router inclusion), so its schema/auth coverage tests pass vacuously. This workstream's alignment test uses OpenAPI paths instead and asserts ≥60 routes. Recommend fixing `test_contract.py` similarly (not modified here — existing file, coordinator's call) | verified manually: `len(app.routes)=8`, OpenAPI paths=68 |
| QA-12 | Low | Observations (no test): web InspectionDetail `APPROVE` has `needsComment:false` but backend requires a comment → 422 if left blank; mobile `GET /parts` without `page_size` silently caps at 50 parts; idempotency replay returns `submitted_at` with `+00:00` vs live `Z` format; statuses `PENDING`/`SUBMITTED` exist in the vocabulary but the API lifecycle jumps DRAFT→decision (only demo seed creates `PENDING`) | code reading |

## Module-wise status

| Module | Status | Evidence |
|---|---|---|
| Status engine / scenarios A–J | Tested | scenario tests above + existing `test_status_engine.py` |
| Inspection lifecycle, review, revision | Tested (Partial: QA-01, QA-02, QA-09) | scenario H/I/J + negatives |
| QR / machines | Tested | invalid-QR variants, inactive machine |
| Barcodes | Partial (QA-11 critical mobile payload) | missing/invalid/duplicate covered; CAMERA enum bug |
| Photos / evidence | Partial (QA-07 mobile checkpoint_id) | missing-evidence gate, magic bytes, oversize |
| Auth / RBAC | Tested (Partial: QA-01) | expired token, four-eyes, role negatives + existing attack tests |
| Dashboard | Tested (Partial: QA-03 date filter) | DB cross-check exact |
| Reports Excel/PDF | Tested | R1/R5/R9 content + formula injection |
| Mobile API contract | Partial (QA-04, QA-06, QA-07, QA-11) | 37 call sites, all routes exist |
| Web API contract | Partial (QA-05, QA-08, QA-12) | 45 call sites, all routes exist |
| Demo seed (5,000) | Tested by existing `test_demo_seed.py` (small dataset); full 5,000 run not re-executed in this workstream | — |
| Postgres runtime | Blocked (no Docker/psql on this machine; SQLite used) | checkpoint note |

## Not done / out of scope

- No fixes applied to backend/mobile/web code (scope: tests + this report).
  Each gap above has a strict-xfail test that will turn green-able the
  moment the fix lands; remove the marker in the same change.
- No production deployment, no paid services, no invented checkpoint
  names/limits, no invented Grade B/C production rules.
- Load/performance at 5k/10k/25k/50k and on-device mobile E2E were not
  re-run in this workstream.

## Resolution (QA-gaps fix workstream, 2026-12-26)

All 10 strict-xfail gaps above are fixed and their markers removed;
QA-10 (contract enumeration) and the small QA-12 items are also done.
Backend: `84 passed, 0 xfailed`. Web: 16 tests + build pass.
Mobile: `tsc --noEmit` clean, 13 tests pass. Details per gap are in the
coordinator handoff for this workstream. Remaining QA-12 observations
not addressed: `PENDING`/`SUBMITTED` vocabulary vs the DRAFT→decision
lifecycle (product decision, not a bug fix).
