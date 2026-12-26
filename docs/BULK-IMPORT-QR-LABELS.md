# Bulk Import + QR Labels — Delivery Report (Phase 7) & Traceability Design (Phase 3)

| Field | Detail |
|---|---|
| Branch | `feat/complete-system` |
| Backend commit | `63d54e4` — feat(backend): bulk Excel import (machines/parts/checkpoints) + QR label PDFs; perf/concurrency fix `08b8f45` (batch preload/inserts, concurrent-duplicate 409, migration `b7c4d9a21f03`) |
| Web commit | `c44bfba` — feat(web): Bulk Import + QR Labels pages |
| Perf evidence | `docs/evidence/bulk-import-perf.md` (script: `backend/perf/bulk_import_perf.py`) |
| QR evidence | `docs/evidence/qr-labels-all-41.pdf` (all 41 seeded machines, committed in `63d54e4`) |
| Status vocabulary | **Implemented and tested** / **Implemented, not fully tested** / **Not implemented** / **Blocked** (§11) |

> Honesty note: test counts in §9 are *as reported* by the implementing agents
> for commits `63d54e4`/`c44bfba`; the performance numbers in §8 were measured
> for this report (Phase 6) on an isolated SQLite test DB via FastAPI
> TestClient. Neither is a production/Postgres measurement.

## 1. Audit findings that motivated this work

Before this feature, master data could only be created one record at a time:

1. **No bulk onboarding path.** The 41 machines (29 Moulding / 7 Assembly–Online /
   5 Firewall), parts and checkpoints had single-record create/update APIs and
   web forms only. Loading real company master data (still pending — seeded
   machine names are placeholders) would have meant hundreds of manual entries
   with no row-wise validation, no preview, and no audit trail of what was loaded.
2. **Import-only fields had no home.** `machine_type`, `location` (machines) and
   `product_category`, `customer_reference` (parts) have no column on
   `Machine`/`Part`. Overloading `description` text was rejected; extension
   tables were added instead (§3).
3. **No print-ready QR labels.** Machine QR codes existed (`MachineQrCode`,
   `FPA1:<uuid>:<checksum>` payload via `security.qr_payload`, single-label
   endpoint in `routers_master.py`) but there was no way to print labels for the
   whole fleet, select a subset, regenerate in bulk, or see who downloaded what.
4. **No import safety rails.** A naive upload endpoint would need: file-type/size
   limits, formula-cell rejection, duplicate/existing detection, idempotency
   against re-uploading the same file, and a preview-before-commit flow so an
   admin reviews exactly what will be written. All are implemented (§7).
5. **Checkpoint imports must not go live silently.** Checkpoint changes land in
   the latest DRAFT template version (created from the published version if
   none exists) and only take effect after the existing publish flow — the
   20-required-checkpoint publish gate is untouched.

## 2. Files created / modified

From `git show --stat 63d54e4` (backend, 9 files, +78,335 — most of it the
evidence PDF):

| File | Change |
|---|---|
| `backend/app/bulk_import.py` | +771 — templates, parsing, preview validation, commit, error report |
| `backend/app/routers_bulk.py` | +286 — 9 endpoints (§4) |
| `backend/app/qr_labels.py` | +225 — label listing, payload verification, A4 PDF rendering |
| `backend/app/bulk_import_models.py` | +110 — `ImportJob`, `QrLabelDownload`, `MachineDetails`, `PartDetails` |
| `backend/alembic/versions/7900043d10a1_bulk_import_qr_labels.py` | +116 — migration (§3) |
| `backend/tests/test_bulk_import_qr.py` | +628 — backend tests (§9) |
| `backend/app/main.py` | +4/−1 — router + model registration |
| `backend/alembic/env.py` | +1 — model registration for autogenerate |
| `docs/evidence/qr-labels-all-41.pdf` | evidence PDF, all 41 machines |

From `git show --stat c44bfba` (web, 11 files, +1,217/−4):

| File | Change |
|---|---|
| `web/src/pages/BulkImport.tsx` | +352 — Bulk Import screen (§5) |
| `web/src/pages/QrLabels.tsx` | +277 — QR Labels screen (§5) |
| `web/src/bulkImport.ts` / `bulkImport.test.ts` | +176 / +138 — import logic + tests |
| `web/src/qrLabels.ts` / `qrLabels.test.ts` | +132 / +106 — QR logic + tests |
| `web/src/App.tsx` | +7/−1 — routes `/bulk-import`, `/qr-labels` (lazy, guarded) |
| `web/src/permissions.ts` | +13 — `canBulkImport`, `canQrLabels`, nav entries |
| `web/src/api.ts` | +4/−3 — `apiBlob` extended for POST-generated PDFs |
| `web/src/styles.css`, `web/src/ui.tsx` | +11 / +1 — styling/icon |

This report adds: `backend/perf/bulk_import_perf.py`,
`docs/evidence/bulk-import-perf.md`, and this file. No other agent's files were
touched; nothing was pushed.

## 3. Database migration

**`7900043d10a1`** (`bulk_import_qr_labels`), revises `85e88a1a1c71`. Creates:

- `import_jobs` — preview/commit audit trail: entity type, file name + SHA-256,
  uploader, status (`PREVIEWED`/`COMMITTED`/`FAILED`), mode
  (`create_only`/`create_or_update`), counts + row errors (JSON), and
  `parsed_rows` (JSON) so commit applies exactly what was previewed and never
  re-reads the uploaded file. Indexes on `(uploaded_by, created_at)` and
  `(file_sha256, entity_type)`; check constraints on entity/status/mode.
- `qr_label_downloads` — PDF generation history: generator, machine id list
  (JSON), count, `regenerated` flag, timestamp.
- `machine_details` — 1:1 extension (`machine_id` unique, FK cascade):
  `machine_type`, `location`.
- `part_details` — 1:1 extension (`part_id` unique, FK cascade):
  `product_category`, `customer_reference`.

> ⚠️ **Head merge needed before deploy.** `cc30141910fa` (dashboard
> covering indexes) also revises `85e88a1a1c71`; merge revision
> `e5f6a7b8c9d0` (commit `a8bb962`) merged six feature heads including
> `7900043d10a1`, but it does **not** include the perf-fix migration
> `b7c4d9a21f03` below, so Alembic currently reports two heads
> (`b7c4d9a21f03`, `e5f6a7b8c9d0` — verified with `alembic heads`).
> One more trivial merge revision is required before
> `alembic upgrade head`; the migrations touch disjoint objects.

**`b7c4d9a21f03`** (`import_jobs_committed_unique`, fix commit
`08b8f45`), revises `7900043d10a1`. Adds the partial unique index
`uq_import_jobs_committed_file` on
`(uploaded_by, entity_type, file_sha256) WHERE status='COMMITTED'` —
the atomic guard that makes a concurrent duplicate commit fail with
`IntegrityError` (mapped to 409 `IMPORT_DUPLICATE`) instead of
double-applying or returning 500. The same index is declared on the
`ImportJob` model for `create_all` (SQLite + Postgres partial
indexes). Upgrade/downgrade verified against a scratch SQLite DB.

## 4. Endpoints (all under `/api/v1`, auth required)

| Method & path | Permission | Purpose |
|---|---|---|
| `GET /imports/templates/{entity}` | per-entity (below) | Download `.xlsx` template (`fpa-{entity}-import-template.xlsx`) |
| `POST /imports/{entity}/preview` | per-entity | Upload `.xlsx` + `mode`; validates, stores parsed rows, returns job with counts + per-row status/errors. Writes **no** master data |
| `POST /imports/{entity}/commit` | per-entity | Apply a previewed job (`{job_id}`) in one transaction; returns summary |
| `GET /imports/history` | any import permission (entity filter narrows) | Import job history |
| `GET /imports/{job_id}/errors.xlsx` | per-entity + job owner | Download row-error report |
| `GET /qr-labels/machines` | `machines:manage` | Active machines with area, QR status, payload preview |
| `POST /qr-labels/pdf` | `machines:manage` | Label PDF for selected ids (or all active); `include_inactive`, `regenerate` flags |
| `GET /qr-labels/machines/{machine_id}/label.pdf` | `machines:manage` | Single-machine label PDF |
| `GET /qr-labels/history` | `machines:manage` | Label download history (limit 1–200, default 50) |

Per-entity import permissions: machines → `machines:manage`,
parts → `parts:manage`, checkpoints → `templates:manage`. Unknown entity →
404; missing permission → 403; unauthenticated → 401. In seeded roles that
means: Administrator + Quality Manager can import machines and print QR
labels; Quality Engineer can import parts/checkpoints but not machines.

## 5. Web screens

- **Bulk Import** (`/bulk-import`, nav visible when the user holds any import
  permission): entity selector gated per entity, template download, drag-drop
  `.xlsx` upload, mode selector (`create_only` / `create_or_update`),
  validation summary cards, filterable preview table with row errors,
  confirm-before-commit, completion summary, error-report download, import
  history. Changing entity/mode/file invalidates the preview (no stale commit).
- **QR Labels** (`/qr-labels`, `machines:manage`): machine list with area/search
  filters, multi-select + select-all, QR status/payload preview (printable QR
  is rendered only in the backend PDF — no client QR library), single-label
  download, selected-machines PDF, "Generate All <active> Machine QR Labels",
  regenerate + include-inactive toggles, download history.

Mobile: no bulk-import/QR-label screens (admin web task by design).

## 6. Templates and QR PDF details

**Templates** (one data sheet + `Instructions` sheet, frozen header row, grey
DEMO example row that is rejected if uploaded):

| Entity | Columns (* = required) |
|---|---|
| machines | `machine_code`*, `machine_name`*, `production_area`* (existing area code or name), `machine_type`, `location`, `description`, `active_status` |
| parts | `part_number`*, `part_description`*, `revision` (default `A`; new revision becomes current), `product_category`, `customer_reference`, `active_status` |
| checkpoints | `checkpoint_code`*, `checkpoint_name`*, `description`, `inspection_category`, `sequence_number`* (unique in file and against checkpoints not in the file), `mandatory`, `photo_required`, `active_status` |

Rules enforced at preview: header names exact (duplicates rejected), required
fields, max lengths, code format, DEMO rows rejected, formula cells rejected,
area must exist, in-file duplicates flagged, existing records flagged
(skipped in `create_only`; updated in `create_or_update` — except a part's
existing name is **never** overwritten, and a checkpoint used in inspections
can never be deactivated by import). New machines get an active QR code
automatically. Boolean-ish fields accept ACTIVE/INACTIVE, YES/NO, TRUE/FALSE,
1/0. Limits: **5 MB** file, **5,000 rows**.

**QR PDF**: A4, 2 × 4 = 8 labels/page (41 machines → 6 pages), vector QR
(reportlab), each label shows machine name, code, area, the payload text and
"Scan to Open FPA Inspection". Payload reuses the existing
`FPA1:<uuid>:<checksum>` format — opaque token only, no machine/user data in
the QR. Every payload is verified (parses + resolves to an ACTIVE
`MachineQrCode` for that machine) before rendering; a mismatch fails the whole
request with `QR_VERIFICATION_FAILED` rather than printing a wrong label.
Regeneration marks the old QR `REPLACED` with reason + timestamp (old printed
labels stop validating). Inactive machines are excluded unless
`include_inactive=true` is explicit. Each generation records a
`qr_label_downloads` row + `QR_LABELS_GENERATED` audit entry.

## 7. Security checks

- **RBAC** on every endpoint (§4), enforced server-side; web guards are UX only.
- **File validation**: `.xlsx` extension, ZIP magic bytes (`PK\x03\x04`),
  5 MB cap (router reads at most limit+1 bytes), parse failure → 422,
  5,000-row cap, duplicate-header rejection.
- **Formula injection**: formula cells rejected at preview; error-report
  export prefixes dangerous cell text with `'` (spreadsheet formula-injection
  guard, same pattern as reports).
- **Idempotency**: SHA-256 of file content; re-previewing/committing an exact
  file already committed for that entity → 409. Committing an already
  committed job → 409. Concurrent duplicate commits are guarded
  atomically by the partial unique index
  `uq_import_jobs_committed_file` (migration `b7c4d9a21f03`); the loser
  gets 409 `IMPORT_DUPLICATE` after rollback, no raw SQL leaked (§8).
- **Preview/commit integrity**: commit applies the stored `parsed_rows` from
  preview in one transaction — the file is never re-read, invalid/duplicate/
  existing (create_only) rows are skipped, never silently merged.
- **Ownership**: error report / job access restricted to the uploader (plus
  entity permission).
- **Audit**: `IMPORT_PREVIEWED`, `IMPORT_COMMITTED`, `QR_LABELS_GENERATED`
  entries in the hash-chained audit log.
- **QR payloads** contain no PII/machine data; verification before print (§6).
- Not done: malware scanning of uploads (consistent with photo uploads —
  planned), rate limiting specific to import endpoints.

## 8. Performance results (Phase 6, measured)

Full method + raw numbers: `docs/evidence/bulk-import-perf.md`
(script `backend/perf/bulk_import_perf.py`, clean worktrees of
`63d54e4` / `ef612e9` before and `08b8f45` after, isolated SQLite DB,
TestClient, single runs on the shared dev VM — indicative, not
production figures).

After the batching fix (`08b8f45`, clean-worktree run):

| Rows | Preview (s) | Commit (s) | Preview+commit (s) | Created |
|---:|---:|---:|---:|---:|
| 100 | 0.306 | 0.703 | 1.009 | 100 |
| 500 | 0.897 | 1.513 | 2.410 | 500 |
| 1,000 | 1.416 | 1.429 | 2.844 | 1,000 |
| 5,000 | 4.996 | 7.513 | **12.508** | 5,000 |

Before (original Phase 6 run; a same-session re-run of the unfixed
code measured 134.483 / 126.692 / 261.175 s at 5,000 rows):

| Rows | Preview (s) | Commit (s) | Preview+commit (s) | Created |
|---:|---:|---:|---:|---:|
| 100 | 0.627 | 1.375 | 2.002 | 100 |
| 500 | 1.083 | 17.923 | 19.007 | 500 |
| 1,000 | 13.889 | 18.205 | 32.094 | 1,000 |
| 5,000 | 164.305 | 262.373 | 426.678 | 5,000 |

- 5,000-row preview+commit went **426.678 s → 12.508 s** (~34x vs the
  original run, ~21x vs the same-session before re-run), well under
  the 60 s target despite heavy shared-VM contention during all runs.
  Root cause was per-row `func.upper(code)` table scans + per-row
  details queries + per-row `flush()` (each flush dirty-checks the
  whole growing session, so commit was O(rows²)); preview loaded
  every master-data ORM entity. Fix: preload existing
  codes/areas/parts/checkpoints/details/revisions into dicts once
  (column-only at preview), `add_all` + one flush at commit, single
  `iter_rows` xlsx pass, no `parsed_rows` re-read via refresh/history.
- QR PDF for the 41 seeded machines: **7.485 s** after (7.288 s
  original, 8.493 s before re-run), ~745 KB, HTTP 200. QR generation
  was not changed; the spread is VM contention.
- Peak RSS after-run: 143.4 MiB at start → 174.4 MiB after QR →
  185.5 MiB final (`resource.getrusage` peak).
- **Concurrent duplicate submission** (same 50-row file, 2 threads, both
  preview then both commit): after the fix one commit succeeded
  (created 50) and the other returned **HTTP 409 `IMPORT_DUPLICATE`**
  and rolled back — no double-creation, no raw SQL leaked, wall time
  1.187 s. Before the fix the loser returned **HTTP 500
  `IMPORT_FAILED`** (`UNIQUE constraint failed: machines.code`, full
  SQL in the message) in both unfixed runs. The guard is the partial
  unique index `uq_import_jobs_committed_file` on
  `(uploaded_by, entity_type, file_sha256) WHERE status='COMMITTED'`
  (migration `b7c4d9a21f03`) plus `IntegrityError` → 409 mapping in
  `commit_import`; the loser job stays `PREVIEWED`, as on the
  sequential duplicate path. Sequential re-preview of the committed
  file correctly returns 409 `CONFLICT` in all runs.


## 9. Test results (as reported by implementing agents)

- Backend: **27 passed** in `backend/tests/test_bulk_import_qr.py`
  after the perf fix (24 before + concurrent-duplicate 409,
  integrity-error-to-409/index, and 1,000-row correctness tests);
  `test_api` **13 passed**; `test_contract` 5 passed + 1 pre-existing
  failure (`GET /api/v1/gauges/.../certificate` declares no response
  schema, from the gauges commit — unrelated to bulk import, also
  fails on a clean worktree of `08b8f45`).
  Coverage includes template headers/DEMO rejection, per-entity permissions
  (inspector 403, QE parts-yes/machines-no, unknown entity 404, unauth 401),
  machine preview counts (valid/duplicate/invalid/existing), commit creating
  machine + details + active QR + audit entry, and QR label generation.
- Web: **73/73 vitest passed** (22 new: `bulkImport.test.ts`,
  `qrLabels.test.ts`), `tsc` + vite build clean.
- Evidence PDF for all 41 machines committed at
  `docs/evidence/qr-labels-all-41.pdf`.
- These counts are cited as reported, not re-run for this report (other
  agents' uncommitted work is present in the shared tree). The perf run in §8
  was executed against a clean checkout of `63d54e4`.

## 10. Limitations

- Synchronous preview/commit: a 5,000-row import runs inside the HTTP
  request and took 12.5 s preview+commit in the §8 after-fix
  environment (was ~7.1 min before the batching fix). No background
  job queue; a large import still holds a worker for its duration.
- `parsed_rows` stored as JSON on the job row — fine at 5,000 rows, not a
  design for 100k-row imports.
- Parts/checkpoints import performance not separately measured (machines only,
  §8); checkpoint commit additionally clones a draft template version.
- No `.csv`/`.xls` support, no column mapping UI — headers must match template.
- No undo/rollback of a committed import (audit trail + create_or_update
  re-import is the correction path; machines/parts can be deactivated).
- QR labels: fixed A4 2×4 layout only; no label-printer (ZPL/thermal) format,
  no per-label size options.
- Perf numbers are SQLite + TestClient on the dev VM — indicative, not
  production Postgres/network numbers.
- Real company master data (machine names, parts, checkpoint definitions) is
  still pending; imports of DEMO/placeholder data are rejected by design
  only for the template example row.

## 11. Classification

| Item | Classification |
|---|---|
| Machine/part/checkpoint templates + preview validation | Implemented and tested |
| Preview → commit flow, modes, skip rules, audit | Implemented and tested |
| File-hash idempotency (sequential re-upload → 409) | Implemented and tested |
| Concurrent duplicate submission | Implemented and tested — partial unique index `uq_import_jobs_committed_file` + `IntegrityError` → 409 `IMPORT_DUPLICATE`; threaded test, deterministic race-window test and perf-script run all show one 200 / one 409, rows created once (§8) |
| Error-report download | Implemented and tested |
| QR machine list, single/selected/all label PDF, regenerate, history | Implemented and tested |
| Web Bulk Import + QR Labels screens | Implemented and tested (unit + build; no browser E2E for these screens reported) |
| Performance at 100–5,000 rows, QR 41 | Implemented and tested (measured §8 before/after; 5,000 rows 426.678 s → 12.508 s preview+commit, SQLite/TestClient only) |
| Parts/checkpoints import at scale | Implemented, not fully tested (no perf measurement) |
| Postgres/production performance | Not implemented (not measured; no prod deploy) |
| Background/async import jobs | Not implemented |
| CSV import, column mapping, import undo | Not implemented |
| Thermal/ZPL label formats | Not implemented |
| Barcode traceability timeline (§13) | Not implemented (design only, Phase 3) |
| Deploying migrations `7900043d10a1` + `b7c4d9a21f03` | Blocked on head merge (`b7c4d9a21f03` vs merge revision `e5f6a7b8c9d0`, §3) and Ajju's deploy approval |

## 12. Deployment instructions

1. Merge the Alembic heads first: merge revision `e5f6a7b8c9d0` already
   merged six feature heads, but the perf-fix migration `b7c4d9a21f03`
   is a separate head. Run
   `alembic merge -m "merge import-jobs unique index" b7c4d9a21f03 e5f6a7b8c9d0`
   in `backend/`, review the (empty) merge revision, commit it.
   (Verify current heads with `alembic heads` first — other feature
   migrations may have landed since.)
2. Backend: the Docker image runs `alembic upgrade head` on start
   (`backend/Dockerfile`), then uvicorn. For a manual deploy:
   `cd backend && PYTHONPATH=. alembic upgrade head`, then restart the API.
   No new environment variables, no new dependencies (openpyxl/reportlab
   already used by reports).
3. Web: rebuild/redeploy the web bundle (`web/` build) so `/bulk-import` and
   `/qr-labels` routes ship.
4. Verify after deploy: log in as Administrator → Bulk Import → download the
   machines template; QR Labels → machine list loads with QR statuses;
   generate one single label and scan it with the mobile app (must resolve to
   that machine). Check `import_jobs`/`qr_label_downloads` tables exist.
5. Rollback: migration downgrade drops the four new tables (import history and
   machine/part detail fields are lost; machines/parts/QR codes themselves
   remain). Take a DB backup before upgrading, per `docs/DEVOPS.md`.

## 13. Admin usage steps

**Bulk import (machines example; parts/checkpoints analogous):**

1. Log in to the web portal as Administrator or Quality Manager
   (parts/checkpoints: Quality Engineer also allowed).
2. Open **Bulk Import**, choose the entity, click **Download template**.
3. Fill one row per record; delete the grey DEMO example row; paste values
   only (no formulas). For machines, `production_area` must match an existing
   area code/name (listed in the template's Instructions sheet).
4. Choose mode: `create_only` (existing codes skipped — safe default) or
   `create_or_update` (existing records updated; part names never overwritten;
   checkpoint changes go to a DRAFT template version you must publish).
5. Upload the `.xlsx` → review the preview: summary cards + per-row
   valid/invalid/duplicate/existing with reasons. Fix the file and re-upload
   if needed (nothing is written yet), or download the error report.
6. Confirm **Commit**. Review the completion summary (created/updated/skipped).
   The same exact file cannot be imported twice (409) — change the file if a
   re-import is genuinely needed.
7. Checkpoints only: go to Templates and publish the draft version to go live.

**QR labels:**

1. Open **QR Labels** (Administrator/Quality Manager).
2. Filter by area/search, select machines (or select-all), optionally enable
   *include inactive*.
3. **Download PDF** for the selection, a single label per machine, or
   **Generate All** for every active machine. Print A4, cut along label borders.
4. Use *regenerate* only when old labels must be invalidated (damaged/leaked):
   previously printed labels for those machines stop validating immediately.
5. Download history on the same screen shows who generated what, when.

## 14. Phase 3 — Barcode traceability timeline (future design only)

**Status: design only. Nothing in this section is implemented by this
delivery.** It describes the intended next step so the current schema choices
can be judged against it.

### 14.1 Goal

Search by any of the three barcode values captured on an inspection —
`INTERNAL`, `EXTERNAL`, `BIN_CARD` — and get one chronological timeline of
everything that happened to that physical item/bin: every inspection that
referenced the barcode (in any of the three roles), its status transitions,
checkpoint NGs, photos, quality reviews, revisions/superseding inspections,
and audit events — preserving relations and history, never collapsing
duplicates away.

### 14.2 What already exists (foundation, not the feature)

- `inspection_barcodes`: one row per (inspection, barcode_type) —
  `UniqueConstraint(inspection_id, barcode_type)` — with raw `value`,
  `normalized_value`, `scan_source` (SCAN/MANUAL), `manual_reason`,
  `scanned_by`, `scanned_at`, `validation_status`
  (VALID/INVALID_FORMAT/DUPLICATE_WARNING/UNCHECKED), `validated_at`.
  Indexes already exist: `ix_barcode_normalized (normalized_value)` and
  `ix_barcode_type_normalized (barcode_type, normalized_value)` — the exact
  access paths a barcode search needs.
- `POST /inspections/barcode-lookup?value=…` already returns inspections
  matching a normalized value across all types, newest-first, keyset-cursor
  paginated, full detail payload, gated on `inspections:review`. It is a
  *list of inspections*, not a timeline: no per-type filter, no event stream,
  no review/revision/audit interleaving.
- Relations to hang events on: `inspections` (machine/area/part_revision/
  template_version/inspector FKs, status, submitted/closed timestamps,
  `revision_number`, `version`), `inspection_checkpoints` (verdicts +
  snapshot), `inspection_photos` (incl. `BARCODE_*` evidence photos),
  `quality_reviews` (action, from/to status, reviewer, reason),
  `inspection_revisions` (superseding chain), and hash-chained `audit_logs`
  (`entity_type`/`entity_id`/`created_at` index, actor, before/after JSON).
- Duplicate barcode values across inspections are already a first-class
  concept (`DUPLICATE_WARNING`, barcode policy `duplicate: WARN`) — the
  timeline must show all of them, which the schema supports because barcodes
  are rows, not unique columns.

### 14.3 Proposed design

**Endpoint** (new, read-only):
`GET /api/v1/traceability/barcodes/{barcode_type}/{value}/timeline`
with `barcode_type ∈ {INTERNAL, EXTERNAL, BIN_CARD, ANY}`, plus optional
`from`/`to` time filters. `ANY` matches the value in any role (today's
lookup behaviour); a specific type narrows to that role and additionally
surfaces *related* barcodes: the other two values captured on the same
inspections, so an INTERNAL search can pivot to the linked EXTERNAL/BIN_CARD
values (relation preservation — the three values form a small graph through
shared inspections, and the response should expose those edges explicitly
rather than flattening them).

**Timeline construction** (server-side event union, chronological):
1. Resolve matching `inspection_barcodes` rows via
   `ix_barcode_type_normalized` (or `ix_barcode_normalized` for ANY) on
   `normalize_barcode(value)` — same normalization as capture/lookup.
2. Collect the distinct inspection ids; load inspections with machine, area,
   part revision, inspector (eager loads like barcode-lookup).
3. Emit typed events, each `{event_type, occurred_at, inspection_id, actor,
   summary, payload}`:
   `BARCODE_CAPTURED` (type, scan_source, manual_reason, validation_status),
   `INSPECTION_CREATED`, `INSPECTION_SUBMITTED`, `STATUS_CHANGED`
   (from quality_reviews from/to + audit), `CHECKPOINT_NG` (checkpoint code,
   verdict, remark), `PHOTO_ADDED` (type, upload_status),
   `REVIEW_ACTION` (approve/reject/revision/close/escalate/comment),
   `REVISION_REQUESTED` / `SUPERSEDED_BY` (revision chain both directions),
   `INSPECTION_CLOSED`. Audit-log rows for those inspections merge in as
   `AUDIT` events (hash-chain fields included for verifiability).
4. Sort by `(occurred_at, event_id)` ascending for a true timeline (lookup
   today is newest-first; timeline reading is oldest-first), with a stable
   tie-break so pagination is deterministic.

**Pagination**: keyset cursor on `(occurred_at, event_id)` reusing the
existing opaque-cursor helpers in `deps.py` (`encode_cursor`/`cursor_page`
pattern), `limit` 1–100 default 50. Because events are a union of several
tables, the cursor must be applied per-source with a merge, or events
materialized into a queryable view; the design choice to validate at
implementation time is a SQL `UNION ALL` over the source tables projecting
`(occurred_at, event_id, event_type, inspection_id)` with detail hydrated
only for the page. No OFFSET pagination (unstable under concurrent inserts,
already rejected elsewhere in this codebase).

**RBAC**: gate on `inspections:review` initially (same as barcode-lookup —
traceability is a quality-investigation tool), with row visibility following
the existing inspection visibility rules (`_get_visible` semantics: inspectors
see own-scope only if the permission is ever widened). Decide explicitly
before implementation whether Quality Engineer/Manager + Administrator is the
right audience or whether a dedicated `traceability:read` permission should
be added to the registry (preferred long-term; registry change needs seed +
contract-test updates). Every timeline access should itself be auditable
(`TRACEABILITY_VIEWED` audit entry with barcode type + hashed value, not the
raw value, to avoid leaking identifiers into logs).

**Preservation rules**: read-only — the timeline never mutates, merges or
deletes history; superseded inspections and replaced barcodes stay visible
with their status; `legal_hold` inspections are included and flagged;
retention (~7-year target, pending company/legal confirmation) applies to the
underlying rows, so the timeline is only as complete as retention allows and
must say so if a range predates retention.

**Schema support / gaps**: no new tables are strictly required — indexes,
FKs, timestamps and the audit chain already support the design. Optional
future additions if volume demands: a materialized `traceability_events`
table fed by the existing audit/service layer, and an index on
`audit_logs(entity_type, entity_id, created_at)` (already present as
`ix_audit_entity`). Known gap: barcode *value changes* on a draft inspection
overwrite the row (history only in audit before/after if captured there) —
if full value-change history is required, capture must append barcode rows
instead of updating; that is a capture-side change to scope separately.

**Web/mobile (future)**: a Traceability screen — type selector + value input
(or scan), related-barcode chips for pivoting, vertical timeline with event
icons, inspection links. Not designed in detail here.

**Explicitly not implemented**: the endpoint, event union, related-barcode
graph, `traceability:read` permission, `TRACEABILITY_VIEWED` auditing, and
any UI. Today's `barcode-lookup` remains the only barcode search.
