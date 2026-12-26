# Digital FPA Inspection Management System — Low-Level Design (LLD)

| Field | Value |
|---|---|
| System | Digital First Piece Approval (FPA) Inspection Management System |
| Document | Low-Level Design |
| Version | 1.0 |
| Companion | `docs/HLD.md` (architecture, deployment, security, performance budgets, phase plan) |
| Audience | Backend, mobile, web developers; QA |

> **Non-invention rule (binding):** Checkpoint names/limits and Grade A/B/C
> accept/reject rules are **not invented here**. Checkpoints are configurable
> placeholders `CP-01…CP-20`; limits, required flags, NG (not-good) rules, and
> grade rules are database configuration supplied by Quality. Defaults are
> conservative (manual review). Every "advance addition" beyond Ajju's stated
> requirements is marked with its source in §11 (Traceability).

---

## 1. Repository and Module Structure

Monorepo, three deployables + shared contract. No paid services; everything
runs on Docker Compose (HLD §10).

```text
digital-fpa-inspection-system/
├── README.md
├── docker-compose.yml              # dev
├── docker-compose.prod.yml         # prod overrides
├── .env.example                    # names only, dummy values
├── docs/
│   ├── HLD.md
│   ├── LLD.md
│   ├── PHASES.md                   # phase plan detail (summary in HLD)
│   └── adr/                        # architecture decision records
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/versions/           # migrations, expand→migrate→contract
│   ├── app/
│   │   ├── main.py                 # FastAPI app factory, middleware wiring
│   │   ├── core/
│   │   │   ├── config.py           # Pydantic Settings, fail-fast env validation
│   │   │   ├── security.py         # Argon2id, JWT issue/verify, refresh rotation
│   │   │   ├── permissions.py      # permission registry (single source of truth)
│   │   │   ├── errors.py           # AppError hierarchy + error codes (§5.5)
│   │   │   ├── pagination.py       # cursor/offset helpers
│   │   │   ├── logging.py          # structured JSON logging, correlation id
│   │   │   ├── rate_limit.py       # Redis token bucket dependency
│   │   │   └── idempotency.py      # Idempotency-Key middleware/dependency
│   │   ├── db/
│   │   │   ├── session.py          # async engine, pool config, get_db dependency
│   │   │   └── base.py             # DeclarativeBase, UUID/timestamp mixins
│   │   ├── models/                 # SQLAlchemy models, one file per aggregate
│   │   │   ├── user.py  role.py  production.py  machine.py  part.py
│   │   │   ├── template.py  checkpoint.py  inspection.py  photo.py
│   │   │   ├── grade.py  review.py  notification.py  audit.py
│   │   │   ├── report.py  sync.py  settings.py  token.py
│   │   ├── schemas/                # Pydantic v2 request/response DTOs (mirror models/)
│   │   ├── repositories/           # data access only; explicit eager loading
│   │   │   ├── base.py             # generic CRUD + optimistic-lock update
│   │   │   └── ...                 # one per aggregate
│   │   ├── services/               # business logic; transaction boundaries live here
│   │   │   ├── auth_service.py
│   │   │   ├── machine_service.py        # QR issue/revoke/validate
│   │   │   ├── template_service.py       # versioning, publish workflow
│   │   │   ├── inspection_service.py     # draft lifecycle, submit orchestration
│   │   │   ├── status_engine.py          # pure status calculation (§7)
│   │   │   ├── barcode_service.py        # validation + traceability (§8)
│   │   │   ├── photo_service.py          # upload sessions, finalize, quarantine
│   │   │   ├── review_service.py         # QE/QM review routing, close, revision request
│   │   │   ├── notification_service.py   # in-app rows + push enqueue
│   │   │   ├── report_service.py         # export intake; generation in workers
│   │   │   ├── sync_service.py           # offline reconciliation, conflicts
│   │   │   ├── audit_service.py          # append-only audit writer
│   │   │   └── settings_service.py       # typed application_settings access
│   │   ├── api/v1/
│   │   │   ├── router.py           # mounts all module routers under /api/v1
│   │   │   ├── deps.py             # current_user, require_permission, pagination deps
│   │   │   └── routes/             # thin: parse → authorize → service → DTO
│   │   │       ├── auth.py  users.py  machines.py  parts.py  templates.py
│   │   │       ├── checkpoints.py  grades.py  inspections.py  photos.py
│   │   │       ├── reviews.py  notifications.py  reports.py  dashboard.py
│   │   │       ├── audit.py  settings.py  sync.py  health.py
│   │   ├── workers/
│   │   │   ├── celery_app.py       # queues: reports, notify, images, maintenance
│   │   │   └── tasks/              # report_tasks, notification_tasks,
│   │   │                           # image_tasks, aggregate_tasks, retention_tasks
│   │   ├── storage/
│   │   │   ├── object_store.py     # S3/MinIO adapter (presign, multipart, head, delete)
│   │   │   └── push.py             # PushProvider interface + SandboxPushProvider
│   │   └── reports/                # R1–R10 query + Excel/PDF renderers (§9)
│   ├── seeds/                      # idempotent seeders: roles/permissions, areas,
│   │                               # 41 machines, CP-01..CP-20 placeholders, grades A/B/C
│   └── tests/
│       ├── unit/                   # status engine, barcode rules, permissions
│       ├── integration/            # API + Postgres (testcontainers/service)
│       └── contract/               # OpenAPI snapshot, route-permission coverage
├── mobile/
│   ├── app.json  eas.json          # Expo config (Android-first)
│   └── src/
│       ├── app/                    # navigation tree (React Navigation)
│       ├── screens/                # §2.2 screen inventory
│       ├── components/             # design-system primitives + FPA widgets
│       ├── features/               # auth, machines, inspection, review, sync, notifications
│       ├── api/                    # generated client from OpenAPI + interceptors
│       ├── store/                  # Zustand stores (§2.4)
│       ├── offline/                # SQLite schema, draft repo, sync queue engine
│       ├── services/               # camera, scanner, compression, secure storage
│       └── theme/                  # tokens: color, spacing, typography (light/dark)
├── web/
│   └── src/
│       ├── app/                    # router, layouts, auth guard
│       ├── pages/                  # §2.3 page inventory
│       ├── components/             # tables, filters, photo viewer, charts
│       ├── features/               # review, master-data, templates, reports, audit
│       ├── api/                    # generated client from OpenAPI
│       ├── store/                  # Zustand (UI/session) + TanStack Query (server state)
│       └── theme/
└── infra/
    ├── nginx/                      # reverse proxy, TLS, static web
    ├── backup/                     # pg_dump + restic scripts, restore runbook
    └── ci/                         # GitHub Actions workflows
```

### 1.1 Backend layering rules (enforced in review + import-linter in CI)

```text
routes  →  services  →  repositories  →  models
  │           │              │
 DTOs      domain rules   queries only
```

- **Routes** never touch the DB session directly; never contain business rules.
  They declare: path, method, required permission, request/response DTOs.
- **Services** own transactions (`async with session.begin()`), authorization
  object checks, status transitions, audit + notification writes in the same
  transaction as the change they describe.
- **Repositories** contain queries only — no commits, no business branching.
  Every list/detail method declares eager loading explicitly (`selectinload`);
  relationships use `lazy="raise"` so accidental lazy loads fail in dev/tests.
- **Models** contain persistence mapping + DB constraints only; no I/O.
- **status_engine.py is pure** (no DB, no clock, no I/O): inputs in, verdict +
  reason codes out. 100% unit-test coverage required.

### 1.2 Backend optimization design

| Technique | Where | Detail |
|---|---|---|
| Async end-to-end | FastAPI + SQLAlchemy async + asyncpg | No blocking calls in request path; CPU-heavy work (PDF/Excel, hashing large files) goes to workers |
| Pagination | All lists (§5.4) | Cursor for inspections/audit/notifications; offset for small master data; max page 100 |
| Caching (justified only) | Redis | Published template version (immutable, version-keyed, 5 min), dashboard aggregates (60 s), permission map (in-process 60 s). **Never** cache inspection status/detail |
| Background jobs | Celery queues | `reports` (heavy, low concurrency), `notify` (light, high), `images` (thumbnails/checksums), `maintenance` (aggregates, retention, cleanup). `acks_late`, idempotent tasks keyed by business id |
| Connection pooling | SQLAlchemy pool 10 + overflow 20/replica; worker pool 5; PgBouncer when replicas grow | `pool_pre_ping=True`, recycle 1800 s, statement timeouts per DB role (API 10 s, worker 120 s) |
| N+1 avoidance | Repositories + tests | `selectinload` declared per query; query-count assertions in integration tests; list DTOs never embed photos/checkpoints |
| Compression | Nginx gzip/brotli for JSON/static | Photo bytes never transit API in primary flow |
| Rate limiting | Redis token bucket | Login 10/min/IP; API 300/min/user; upload-session 60/min/user (all configurable) |

---

## 2. Frontend Design

### 2.1 Shared principles

- **Contract-first**: TypeScript API clients generated from FastAPI OpenAPI;
  CI fails if generated types drift from committed client.
- **Server state vs UI state separated**: TanStack Query owns server data
  (cache, refetch, invalidation); Zustand owns session/UI/ephemeral state.
  No server data duplicated into Zustand.
- **Role-aware UI, backend-enforced security**: menus/actions render per
  permission list from `/auth/me`; every action still authorized server-side.
- **Design tokens** shared conceptually across mobile/web (color, spacing,
  status colors: APPROVED green, REJECTED red, UNDER_REVIEW amber,
  DRAFT/PENDING grey/blue, CLOSED neutral) with dark-mode support on mobile.
- Accessibility: min touch target 48 dp (gloved-hand friendly on floor),
  status never conveyed by color alone (icon + label), large-type support.

### 2.2 Mobile screens and navigation (Android-first)

```text
RootNavigator
├── AuthStack (unauthenticated)
│   ├── Login
│   └── ForceChangePassword
└── AppTabs (authenticated, role-filtered)
    ├── HomeTab
    │   ├── Home (today's inspections, pending sync badge, quick actions)
    │   ├── ScanMachineQR (camera scanner + manual code fallback)
    │   ├── MachineConfirm (machine, area, last FPA summary → Start)
    │   └── InspectionForm (dynamic checkpoints, barcodes, grade, photos)
    │       ├── CheckpointSection (grouped, progress, NG highlighting)
    │       ├── BarcodeCapture ×3 (scan or type, format feedback)
    │       ├── GradeSelect (A/B/C reference photos, compare view)
    │       ├── PhotoCapture (guided capture, retake, thumbnails)
    │       └── ReviewAndSubmit (completeness checklist → Submit/Queue)
    ├── DraftsTab
    │   ├── DraftList (local + server drafts, sync state per item)
    │   └── ConflictResolve (keep mine / use server copy)
    ├── ReviewTab (QE/QM only)
    │   ├── ReviewQueue (REJECTED / UNDER_REVIEW, aging)
    │   └── ReviewDetail (results, photos, barcodes → decision)
    ├── NotificationsTab (in-app inbox)
    └── MoreTab
        ├── MyInspections (history, filters)
        ├── SyncStatus (queue depth, last error, retry now)
        ├── MachineRegistry (cached 41 machines, search)
        └── Profile / Settings / Logout
```

Navigation rules: inspection form is a modal stack (back = save draft prompt,
never lose data); deep links from notifications open ReviewDetail /
InspectionDetail; tab badges = pending sync count + unread notifications +
review queue count (QE/QM).

### 2.3 Web pages (QE / QM / Administrator)

```text
/login
/dashboard                 KPI cards, pass-rate trend, NG Pareto, aging queues
/inspections               filterable register (area/machine/part/status/date/inspector)
/inspections/:id           detail: checkpoints, barcodes, photos, reviews, revisions, audit
/review                    review queue (REJECTED/UNDER_REVIEW), bulk assign view
/machines                  41 machines CRUD, QR issue/revoke, print labels (PDF sheet)
/parts                     parts + revisions
/templates                 template list → version editor (20 checkpoints, publish flow)
/grades                    Grade A/B/C + reference photo management
/users                     users, roles (Admin)
/reports                   R1–R10 request + download history
/audit                     audit log viewer (QM/Admin, read-only)
/settings                  application settings (typed, grouped)
```

### 2.4 State management

| State kind | Mobile | Web | Examples |
|---|---|---|---|
| Server state | TanStack Query + persisted cache for reference data | TanStack Query | machines, template, inspections, dashboard |
| Session | Zustand + SecureStore (tokens) | Zustand (memory) + HttpOnly refresh cookie | user, permissions |
| Form/draft state | Zustand + SQLite autosave (source of truth offline) | React Hook Form + Zod | inspection form |
| Sync state | Zustand fed by sync engine events | n/a | queue depth, per-draft status |
| UI state | Zustand / local | Zustand / local | filters, modals, theme |

Zod schemas on web/mobile mirror API DTO constraints for instant feedback;
server validation remains authoritative.

### 2.5 Mobile offline architecture

```text
┌─ UI (screens) ──────────────┐
│  reads/writes via repos     │
├─ DraftRepository ───────────┤  SQLite: drafts, checkpoint_results,
│  ReferenceCache             │  barcodes, photos(meta), sync_queue,
│  (machines/template/grades) │  reference_cache, conflicts
├─ PhotoFileStore ────────────┤  app sandbox files, compressed + original
├─ SyncEngine ────────────────┤  ordered queue drain, backoff, idempotency
│  └─ ApiClient (generated)   │  keys, conflict capture, event emitter
└─────────────────────────────┘
```

- **Autosave**: every field change debounce-writes (300 ms) to SQLite; killing
  the app loses nothing beyond the last keystroke.
- **SyncEngine**: NetInfo listener + manual trigger; bounded parallelism (3
  inspections, ordered within an inspection); exponential backoff + jitter;
  4xx validation errors park the item as `FAILED` with server message shown;
  409 parks as `CONFLICT` (§6.4 HLD). Engine state persisted — restart-safe.
- **Reference cache refresh**: on login + each successful sync, fetch
  `GET /sync/reference-data?since=<version>` (machines, published templates,
  grade refs, settings subset); atomic swap; stale warning > 24 h (configurable).
- **Photo pipeline**: capture → compress (≤1920 px, q80) → hash (SHA-256) →
  local row `QUEUED` → upload session → multipart/single PUT → finalize →
  `READY`; original deleted locally only after server `READY` ack.

### 2.6 Frontend optimization

| Area | Technique |
|---|---|
| Rendering | Memoized list rows, stable keys (client UUIDs), avoid inline closures in hot lists; form sections virtualized/collapsible so 20 checkpoints + photos never mount at once |
| List virtualization | FlashList (mobile) / TanStack Virtual (web tables) for inspections, audit, notifications; thumbnail-only images in lists |
| Image handling | Client compression before upload; `expo-image` disk cache for reference photos; progressive loading (thumb → full); presigned URL expiry handled by refetch-on-403 |
| Bundle size | Route-level code splitting (web), Hermes + R8/ProGuard (Android), tree-shaking, no moment/lodash-full; CI bundle budget: web initial ≤ 300 KB gzip, mobile AAB monitored with size report per release |
| Network | TanStack Query stale-times per data class (reference 5 min, queues 15 s, detail 0); request deduplication; gzip; ETag/`If-None-Match` on reference-data |
| Perceived performance | Skeleton screens, optimistic draft save indicator, submit button states (queued/syncing/submitted) never blocking UI |

---

## 3. Database Design — Conventions

### 3.1 Conventions

- PostgreSQL 16 is the production database. SQLite is used **only** for local
  unit tests; schema stays Postgres-compatible: portable types in models
  (`Uuid`, `JSON` with Postgres `JSONB` variant, `String`, `Numeric`,
  `DateTime(timezone=True)`), Postgres-only features (partial indexes,
  materialized views, `pg_trgm`) created in migrations guarded by dialect
  checks so SQLite test runs still pass.
- PKs: `UUID` (app-generated UUIDv4; client-generated for offline aggregates).
- Timestamps: `created_at`, `updated_at` `timestamptz`, UTC, server-set;
  `client_created_at` where offline origin matters.
- Optimistic locking: `version INTEGER NOT NULL DEFAULT 1` on mutable aggregates.
- Soft delete: `deleted_at` on master data only (machines, parts, users via
  `is_active`); inspections/audit never soft-deleted (retention job only).
- Money/measurements: `Numeric` (never float) for checkpoint numeric values.
- Enums: Postgres `ENUM` via SQLAlchemy `Enum(..., native_enum=True)` for
  closed sets (status, barcode type, photo state); role/permission are tables
  (configurable), checkpoint result type is enum, grade code is table-driven.
- FK delete behaviour: `RESTRICT` by default (history protection);
  `CASCADE` only for pure children with no independent history
  (e.g. `role_permissions`, draft checkpoint rows of a deleted draft).
- Naming: snake_case tables (plural), `fk_<table>_<col>`, `uq_<table>_<cols>`,
  `ix_<table>_<cols>`, `ck_<table>_<rule>`.

### 3.2 Indexing strategy (EXPLAIN-driven)

Indexes exist **only** to serve named query patterns (§4 "Indexes" per table,
§10.1 pattern catalogue). Process for every new index: (1) write the query,
(2) `EXPLAIN (ANALYZE, BUFFERS)` on seeded realistic data (≥100k inspections),
(3) add index only if seq scan / sort dominates, (4) re-explain, record
before/after in the migration PR. Composite indexes order columns
equality-first, range/sort last. Partial indexes for hot subsets
(open review queue, pending uploads, unread notifications). Covering indexes
(`INCLUDE`) for dashboard/register list queries to enable index-only scans.
Unused-index review quarterly via `pg_stat_user_indexes`.

### 3.3 Aggregation strategy

- `mv_daily_fpa_stats(date, area_id, machine_id, status, inspection_count)` and
  `mv_checkpoint_failures(date, area_id, checkpoint_code, result, result_count)`
  materialized views, refreshed `CONCURRENTLY` by worker every 5 min + nightly
  full; unique index on each MV enables concurrent refresh.
- Live widgets (today's queue, aging) hit raw tables via partial indexes —
  small, current, no MV staleness.
- If MV refresh ever exceeds budget at 7-year scale: move to incremental
  summary tables maintained by worker upserts (design-compatible; API unchanged).

### 3.4 Archival / retention design (7 years)

- Hot tables hold all 7 years at expected volume (≤ ~1M inspections) — no
  partitioning needed v1; **partition-ready**: `inspections`, `audit_logs`,
  `notifications` designed so monthly range partitioning on `created_at` can
  be introduced by migration without API change if volume demands.
- Retention worker (monthly): identify records past `RETENTION_YEARS` (default
  7) with no legal hold → dry-run report → QM approval flag in settings →
  archive export (JSON + photo manifest to object storage, object-lock) →
  delete rows + objects → audit the purge itself (audit rows for purge events
  retained beyond purge). Nothing auto-deletes without the approval flag.
- Photos: lifecycle tiering (hot year 1 → colder tier) at storage layer;
  DB metadata always retained while record retained.
- Backups per HLD §12 (nightly dump, off-host, quarterly restore rehearsal).

---

## 4. Database Schema (table by table)

Legend: **PK** primary key, **FK** foreign key, **UQ** unique, **IX** index.
Only key columns listed; every table also has `created_at`/`updated_at` unless noted.

### 4.1 Identity and access

**users** — plant accounts, no self-registration.
`id UUID PK` · `username CITEXT/String(64) UQ` · `employee_id String(32) UQ NULL`
· `full_name String(128)` · `email String(255) UQ NULL` · `password_hash String`
(Argon2id) · `is_active Bool default true` · `must_change_password Bool`
· `failed_login_count Int` · `locked_until timestamptz NULL` · `last_login_at NULL`
· `version Int`
IX: `uq_users_username`, `uq_users_employee_id`. Pattern: login lookup, admin list.

**roles** — `id UUID PK` · `code String(32) UQ` (`INSPECTOR`, `QUALITY_ENGINEER`,
`QUALITY_MANAGER`, `ADMINISTRATOR`) · `name String(64)` · `description Text`
· `is_system Bool` (seeded roles undeletable).

**permissions** — `id UUID PK` · `code String(64) UQ` (e.g. `inspections:create`,
`inspections:review`, `templates:publish`, `users:manage`, `audit:read`)
· `description Text`. Seeded from `core/permissions.py` registry; CI checks
registry ↔ seed ↔ route declarations all match.

**role_permissions** — `role_id FK roles`, `permission_id FK permissions`,
PK `(role_id, permission_id)`, both `ON DELETE CASCADE`.

**user_roles** — `user_id FK users`, `role_id FK roles`, PK `(user_id, role_id)`,
`assigned_by FK users NULL`, `assigned_at`. IX: `(user_id)`, `(role_id)`.

**refresh_tokens** — rotation families.
`id UUID PK` · `user_id FK users` · `family_id UUID` · `token_hash String(64) UQ`
(SHA-256 of opaque token; raw token never stored) · `expires_at` · `rotated_at NULL`
· `revoked_at NULL` · `replaced_by_id FK refresh_tokens NULL` · `device_info String NULL`
· `ip_address INET/String NULL`.
IX: `uq_refresh_tokens_token_hash`, `(user_id, family_id)`, partial
`(expires_at) WHERE revoked_at IS NULL` for cleanup.
Reuse of a rotated token ⇒ revoke entire `family_id`, audit `AUTH_TOKEN_REUSE`.

**idempotency_keys** — `id UUID PK` · `key String(128)` · `user_id FK users`
· `endpoint String(255)` · `request_hash String(64)` (SHA-256 of canonical body)
· `response_status Int` · `response_body JSONB` · `resource_id UUID NULL`
· `expires_at`.
UQ `(user_id, key)`. IX `(expires_at)` for purge. Replay same key+hash ⇒ stored
response; same key, different hash ⇒ `422`.

### 4.2 Production master data

**production_areas** — `id UUID PK` · `code String(32) UQ` (`MOULDING`,
`ASSEMBLY_ONLINE`, `FIREWALL` seeded) · `name String(128)` · `is_active Bool`
· `sort_order Int`.

**machines** — 41 seeded, DB-driven thereafter.
`id UUID PK` · `area_id FK production_areas` · `code String(32) UQ`
(plant machine code, supplied by plant) · `name String(128)` · `description Text NULL`
· `is_active Bool` · `deleted_at NULL` · `version Int`.
IX: `(area_id, is_active)`, `uq_machines_code`. Patterns: registry sync,
area machine list, dashboard grouping.

**machine_qr_codes** — revocable QR identities per machine (history kept).
`id UUID PK` · `machine_id FK machines` · `payload_token UUID UQ`
(QR encodes `FPA1:<payload_token>:<checksum>` — opaque, no sensitive data)
· `status Enum(ACTIVE, REVOKED, REPLACED)` · `issued_by FK users` · `issued_at`
· `revoked_at NULL` · `revoke_reason Text NULL`.
Constraint: partial UQ `(machine_id) WHERE status='ACTIVE'` — exactly one active
QR per machine. IX: `uq_machine_qr_codes_payload_token` (scan lookup path).

**parts** — `id UUID PK` · `part_number String(64) UQ` · `name String(255)`
· `description Text NULL` · `is_active Bool` · `deleted_at NULL` · `version Int`.

**part_revisions** — `id UUID PK` · `part_id FK parts` · `revision_code String(32)`
· `is_current Bool` · `effective_from date NULL` · `notes Text NULL`.
UQ `(part_id, revision_code)`; partial UQ `(part_id) WHERE is_current`.
IX `(part_id, is_current)`.

### 4.3 Inspection templates and checkpoints

**inspection_templates** — logical template (e.g. per area/part family).
`id UUID PK` · `code String(64) UQ` · `name String(255)` · `description Text NULL`
· `area_id FK production_areas NULL` (null = all areas) · `part_id FK parts NULL`
(null = all parts) · `is_active Bool` · `version Int`.
Resolution precedence (most specific wins): part+area > part > area > global;
exactly one published version per template (§4.3 versions). Ambiguity is a
publish-time validation error, never a runtime guess.

**inspection_template_versions** — immutable once published.
`id UUID PK` · `template_id FK inspection_templates` · `version_number Int`
· `status Enum(DRAFT, PUBLISHED, RETIRED)` · `rule_set JSONB`
(status/NG/grade rules as configured by Quality; schema in §7.3; default =
manual-review) · `rule_set_version Int` · `published_by FK users NULL`
· `published_at NULL` · `change_note Text NULL`.
UQ `(template_id, version_number)`; partial UQ `(template_id) WHERE status='PUBLISHED'`.
IX `(template_id, status)`.

**checkpoints** — stable identity of the 20 placeholders.
`id UUID PK` · `code String(16) UQ` (`CP-01`…`CP-20` seeded) · `is_active Bool`.
No name/limit here — those are versioned content below, supplied by Quality.

**checkpoint_versions** — versioned definition within a template version.
`id UUID PK` · `checkpoint_id FK checkpoints` · `template_version_id FK inspection_template_versions`
· `label String(255)` (placeholder `Checkpoint CP-01` until Quality renames)
· `instruction Text NULL` · `result_type Enum(PASS_FAIL, NUMERIC, TEXT, SELECT, GRADE)`
· `is_required Bool default true` · `is_enabled Bool default false`
(placeholders ship disabled until configured — see §7.4) · `sort_order Int`
· `numeric_min Numeric(14,4) NULL` · `numeric_max Numeric(14,4) NULL`
· `unit String(32) NULL` · `select_options JSONB NULL` · `ng_values JSONB NULL`
(values that count as NG, as configured) · `photo_required Bool default false`
· `config JSONB` (forward-compatible extension, schema-validated).
UQ `(template_version_id, checkpoint_id)`; UQ `(template_version_id, sort_order)`
deferred. IX `(template_version_id, sort_order)` (form render path).
CK: `numeric_min <= numeric_max` when both present.

**checkpoint_area_mappings** — which checkpoints apply to which area when a
template spans areas. `id UUID PK` · `checkpoint_version_id FK checkpoint_versions`
· `area_id FK production_areas` · `is_applicable Bool default true`.
UQ `(checkpoint_version_id, area_id)`. Absence of mapping = applies to all
areas of the template (documented default; explicit mappings override).

### 4.4 Inspections (core aggregate)

**inspections**
`id UUID PK` (client-generated for offline) · `inspection_number String(32) UQ NULL`
(server-assigned human number on first sync/submit, e.g. `FPA-2026-000123`;
null while purely local draft) · `machine_id FK machines` · `area_id FK production_areas`
(denormalized from machine at creation — machine could move areas later; history
must not) · `part_revision_id FK part_revisions` · `template_version_id FK inspection_template_versions`
· `inspector_id FK users` · `status Enum(DRAFT, PENDING, SUBMITTED, APPROVED, REJECTED, UNDER_REVIEW, CLOSED)`
· `surface_grade_id FK surface_grades NULL` · `grade_note Text NULL`
· `status_reasons JSONB` (reason codes from status engine, §7) ·
`status_inputs_hash String(64) NULL` · `rule_set_version Int NULL`
· `submitted_at NULL` · `closed_at NULL` · `client_created_at NULL`
· `device_id String(128) NULL` · `legal_hold Bool default false`
· `version Int` (optimistic lock) · `revision_number Int default 1`.
IX (each justified in §10.1):
- `(status, submitted_at)` partial `WHERE status IN ('REJECTED','UNDER_REVIEW','PENDING')` — review queue + aging
- `(machine_id, submitted_at DESC)` — machine history / last FPA
- `(inspector_id, created_at DESC)` — my inspections
- `(area_id, status, submitted_at)` — area dashboard/register filters
- `(part_revision_id, submitted_at DESC)` — part history
- `uq_inspections_inspection_number`
CK: `submitted_at IS NOT NULL` when status beyond DRAFT/PENDING (enforced in
service + DB check where dialect allows).

**inspection_checkpoints** — result + **snapshot** per checkpoint.
`id UUID PK` (client-generated) · `inspection_id FK inspections` ·
`checkpoint_id FK checkpoints` · `checkpoint_version_id FK checkpoint_versions NULL`
· `snapshot JSONB` (label, type, limits, required, ng_values as judged — written
at submit; draft rows may hold live reference only) · `result_value Text NULL`
· `numeric_value Numeric(14,4) NULL` · `verdict Enum(PASS, NG, NA, UNSET) default UNSET`
(server-computed on submit; client may send provisional, server overwrites)
· `remark Text NULL`.
UQ `(inspection_id, checkpoint_id)`. IX `(inspection_id)`,
`(checkpoint_id, verdict)` (NG Pareto pattern, via MV at scale).

**inspection_barcodes** — exactly three types, traceability.
`id UUID PK` (client-generated) · `inspection_id FK inspections` ·
`barcode_type Enum(INTERNAL, EXTERNAL, BIN_CARD)` · `value String(128)` ·
`normalized_value String(128)` (trim/upper per §8) · `scan_source Enum(SCAN, MANUAL)`
· `validation_status Enum(VALID, INVALID_FORMAT, DUPLICATE_WARNING, UNCHECKED)`
· `validated_at NULL`.
UQ `(inspection_id, barcode_type)`. IX `(normalized_value)` — traceability
lookup (R8) + duplicate detection; `(barcode_type, normalized_value)`.
No global UQ on value: duplicates are *warned* per configurable policy (§8.3),
not hard-blocked by schema, because legitimate re-use rules are Quality's call.

**surface_grades** — `id UUID PK` · `code String(8) UQ` (`A`, `B`, `C` seeded)
· `label String(64)` · `description Text NULL` (Quality-supplied; seeded blank)
· `sort_order Int` · `is_active Bool`. No rule columns — grade rules live in
template `rule_set` JSONB (§7.3), versioned with the template.

**reference_photos** — Grade reference images (optionally per part/area).
`id UUID PK` · `surface_grade_id FK surface_grades` · `part_id FK parts NULL`
· `area_id FK production_areas NULL` · `object_key String(512)` ·
`thumbnail_key String(512) NULL` · `content_type String(64)` · `size_bytes BigInt`
· `sha256 String(64)` · `caption String(255) NULL` · `is_active Bool`
· `uploaded_by FK users`.
IX `(surface_grade_id, is_active)`, `(part_id)`, `(area_id)`.
Resolution: part-specific > area-specific > global grade reference.

**inspection_photos** — evidence metadata; bytes in object storage.
`id UUID PK` (client-generated) · `inspection_id FK inspections` ·
`checkpoint_id FK checkpoints NULL` (photo may evidence a checkpoint or the
inspection generally) · `object_key String(512) UQ` · `thumbnail_key NULL`
· `content_type String(64)` · `size_bytes BigInt` · `width Int NULL` · `height Int NULL`
· `sha256 String(64)` · `upload_status Enum(PENDING_UPLOAD, UPLOADING, READY, QUARANTINED, FAILED)`
· `upload_session_id String(255) NULL` (multipart id) · `caption String(255) NULL`
· `captured_at NULL` (client) · `finalized_at NULL` · `uploaded_by FK users`.
IX `(inspection_id, upload_status)`, partial `(created_at) WHERE upload_status='PENDING_UPLOAD'`
(orphan cleanup). CK `size_bytes > 0 AND size_bytes <= 10485760` (10 MB cap, configurable setting mirrors).

**quality_reviews** — QE/QM decisions.
`id UUID PK` · `inspection_id FK inspections` · `reviewer_id FK users` ·
`action Enum(APPROVE, REJECT_CONFIRM, REQUEST_REVISION, CLOSE, ESCALATE, COMMENT)`
· `from_status Enum(...)` · `to_status Enum(...)` · `reason_code String(64) NULL`
(configurable list) · `comment Text NULL` · `created_at`.
IX `(inspection_id, created_at)`, `(reviewer_id, created_at DESC)`.
Append-only (no update/delete API).

**inspection_revisions** — correction chain for submitted inspections.
`id UUID PK` · `inspection_id FK inspections` (original) ·
`superseding_inspection_id FK inspections NULL` (new record carrying corrected data)
· `revision_number Int` · `requested_by FK users` · `reason Text` ·
`status Enum(REQUESTED, IN_PROGRESS, COMPLETED, CANCELLED)` · `created_at`, `completed_at NULL`.
UQ `(inspection_id, revision_number)`. Original remains readable forever;
register shows latest revision with chain visible on detail.

### 4.5 Platform tables

**notifications** — in-app truth + push dispatch state.
`id UUID PK` · `user_id FK users` (recipient) · `type String(64)`
(e.g. `INSPECTION_REJECTED`, `REVIEW_REQUESTED`, `REPORT_READY`, `SYNC_CONFLICT`)
· `title String(255)` · `body Text` · `entity_type String(64) NULL` · `entity_id UUID NULL`
· `is_read Bool default false` · `read_at NULL` ·
`push_status Enum(NOT_REQUIRED, PENDING, SENT_SANDBOX, SENT, FAILED)` · `push_attempts Int`
· `created_at`.
IX partial `(user_id, created_at DESC) WHERE is_read=false` (inbox + badge),
`(user_id, created_at DESC)`, partial `(push_status) WHERE push_status='PENDING'` (dispatcher).

**audit_logs** — append-only.
`id UUID PK` · `actor_id FK users NULL` (null = system/worker) ·
`actor_role String(32) NULL` · `action String(64)` (catalog §9.2) ·
`entity_type String(64)` · `entity_id UUID NULL` · `before JSONB NULL` ·
`after JSONB NULL` (changed fields only; never secrets) · `ip_address String NULL`
· `device_id String NULL` · `correlation_id UUID NULL` · `created_at`.
IX `(entity_type, entity_id, created_at)`, `(actor_id, created_at DESC)`,
`(action, created_at DESC)`. API DB role: `INSERT, SELECT` only.

**report_exports** — `id UUID PK` · `report_code String(8)` (`R1`…`R10`) ·
`format Enum(EXCEL, PDF)` · `parameters JSONB` · `status Enum(PENDING, RUNNING, COMPLETED, FAILED, EXPIRED)`
· `object_key String(512) NULL` · `size_bytes BigInt NULL` · `row_count Int NULL`
· `error_message Text NULL` · `requested_by FK users` · `expires_at NULL`
· `downloaded_at NULL` · `download_count Int default 0`.
IX `(requested_by, created_at DESC)`, partial `(status) WHERE status IN ('PENDING','RUNNING')`
(worker reconciliation if enqueue lost).

**device_sync_records** — `id UUID PK` · `user_id FK users` · `device_id String(128)`
· `app_version String(32)` · `platform String(16)` · `started_at`, `finished_at NULL`
· `operations_applied Int` · `operations_failed Int` · `conflicts Int`
· `client_clock_skew_seconds Int NULL`.
IX `(user_id, started_at DESC)`, `(device_id, started_at DESC)`.

**application_settings** — typed key/value, QM/Admin editable, audited.
`key String(128) PK` · `value JSONB` · `value_type Enum(STRING, INT, BOOL, JSON)`
· `description Text` · `updated_by FK users NULL` · `updated_at`.
Seeded keys include: `retention.years=7`, `sync.reference_stale_hours=24`,
`photos.max_bytes`, `photos.allow_submit_with_pending=false`,
`review.four_eyes=true`, `barcode.patterns` (per type, default null = format
check off), `barcode.duplicate_policy=WARN`, `auth.lockout_threshold=5`,
`notifications.recipients` matrix overrides, `reports.retention_days=90`.

### 4.6 Relations summary

```mermaid
erDiagram
    users ||--o{ user_roles : ""
    roles ||--o{ user_roles : ""
    roles ||--o{ role_permissions : ""
    permissions ||--o{ role_permissions : ""
    users ||--o{ refresh_tokens : ""
    users ||--o{ idempotency_keys : ""
    production_areas ||--o{ machines : ""
    machines ||--o{ machine_qr_codes : ""
    parts ||--o{ part_revisions : ""
    inspection_templates ||--o{ inspection_template_versions : ""
    inspection_template_versions ||--o{ checkpoint_versions : ""
    checkpoints ||--o{ checkpoint_versions : ""
    checkpoint_versions ||--o{ checkpoint_area_mappings : ""
    production_areas ||--o{ checkpoint_area_mappings : ""
    machines ||--o{ inspections : ""
    part_revisions ||--o{ inspections : ""
    inspection_template_versions ||--o{ inspections : ""
    users ||--o{ inspections : "inspector"
    inspections ||--o{ inspection_checkpoints : ""
    inspections ||--o{ inspection_barcodes : ""
    inspections ||--o{ inspection_photos : ""
    surface_grades ||--o{ reference_photos : ""
    surface_grades ||--o{ inspections : "selected grade"
    inspections ||--o{ quality_reviews : ""
    inspections ||--o{ inspection_revisions : ""
    users ||--o{ notifications : ""
    users ||--o{ report_exports : ""
    users ||--o{ device_sync_records : ""
```

---

## 5. API Design

### 5.1 Conventions

- Base: `/api/v1`. Versioning: URI major version; additive changes within v1
  (new optional fields/endpoints); breaking change ⇒ `/api/v2` with v1
  deprecation window ≥ 1 mobile release cycle. `Deprecation`/`Sunset` headers
  when applicable.
- JSON only (except presigned storage transfer + report download redirect).
  `snake_case` fields. UUIDs as strings. Timestamps ISO-8601 UTC (`...Z`).
- Auth: `Authorization: Bearer <access JWT>` (mobile + web API calls);
  web refresh via HttpOnly cookie, mobile refresh via body (rotated both ways).
- Mutations from sync/offline clients **must** send `Idempotency-Key: <uuid>`;
  online web mutations **should**. `X-Request-Id` accepted/echoed (correlation).
- Optimistic locking: `expected_version` in body for aggregate updates;
  mismatch ⇒ `409 CONFLICT` with current representation in `error.details.current`.

### 5.2 Auth flows

Login → access (15 min) + refresh (7 d, rotating family). Refresh → new pair,
old refresh invalidated; reuse ⇒ family revoked + audit + `401 TOKEN_REUSE_DETECTED`.
Logout → family revoked. Disabled user → refresh denied, access denylisted (Redis).

### 5.3 Route table (method / path / permission)

Roles shorthand: I=Inspector, QE, QM, A=Administrator. Permission strings are
the enforcement unit; role mapping seeded per HLD §5 matrix.

**Auth & users**

| Method | Path | Permission | Roles |
|---|---|---|---|
| POST | `/auth/login` | public (rate-limited) | — |
| POST | `/auth/refresh` | refresh token | — |
| POST | `/auth/logout` | authenticated | all |
| GET | `/auth/me` | authenticated | all |
| POST | `/auth/change-password` | authenticated | all |
| GET/POST | `/users` | `users:read` / `users:manage` | A (QM read) |
| GET/PATCH | `/users/{id}` | `users:read` / `users:manage` | A |
| POST | `/users/{id}/roles` | `users:manage` | A |
| POST | `/users/{id}/deactivate` | `users:manage` | A |
| GET | `/roles`, `/permissions` | `users:read` | QM, A |

**Master data**

| Method | Path | Permission | Roles |
|---|---|---|---|
| GET | `/production-areas` | authenticated | all |
| GET/POST | `/machines` | `machines:read` / `machines:manage` | all / QM,A |
| GET/PATCH/DELETE | `/machines/{id}` | read / `machines:manage` | all / QM,A |
| POST | `/machines/{id}/qr-codes` (issue/replace) | `machines:manage` | QM,A |
| POST | `/machines/{id}/qr-codes/{qr_id}/revoke` | `machines:manage` | QM,A |
| POST | `/machines/qr/validate` | `inspections:create` | I,QE,QM |
| GET | `/machines/{id}/qr-label.pdf` | `machines:manage` | QM,A |
| GET/POST | `/parts`, `/parts/{id}/revisions` | `parts:read` / `parts:manage` | all / QM,A |
| PATCH | `/parts/{id}`, `/part-revisions/{id}` | `parts:manage` | QM,A |

**Templates, checkpoints, grades**

| Method | Path | Permission | Roles |
|---|---|---|---|
| GET/POST | `/inspection-templates` | `templates:read` / `templates:manage` | QE,QM,A |
| GET | `/inspection-templates/{id}/versions` | `templates:read` | QE,QM,A |
| POST | `/inspection-templates/{id}/versions` (new draft, clone) | `templates:manage` | QE,QM,A |
| GET/PATCH | `/template-versions/{id}` (draft only) | read / `templates:manage` | QE,QM,A |
| PUT | `/template-versions/{id}/checkpoints` (bulk upsert 20) | `templates:manage` | QE,QM,A |
| POST | `/template-versions/{id}/publish` | `templates:publish` | QM,A |
| POST | `/template-versions/{id}/retire` | `templates:publish` | QM,A |
| GET | `/checkpoints` | `templates:read` | QE,QM,A |
| GET/POST/PATCH | `/surface-grades`, `/surface-grades/{id}` | read all / `grades:manage` QE,QM,A | |
| GET/POST/DELETE | `/surface-grades/{id}/reference-photos` | read all / `grades:manage` | |

**Inspections**

| Method | Path | Permission | Roles |
|---|---|---|---|
| POST | `/inspections` (create draft; client UUID accepted) | `inspections:create` | I,QE,QM |
| GET | `/inspections` (filters §5.4) | `inspections:read` (own-scope for I) | all |
| GET | `/inspections/{id}` | `inspections:read` + object check | all |
| PATCH | `/inspections/{id}` (draft fields, expected_version) | `inspections:update` + owner | I,QE,QM |
| PUT | `/inspections/{id}/checkpoints` (bulk upsert results) | `inspections:update` + owner | I,QE,QM |
| PUT | `/inspections/{id}/barcodes` (upsert 3) | `inspections:update` + owner | I,QE,QM |
| POST | `/inspections/{id}/submit` | `inspections:submit` + owner | I,QE,QM |
| DELETE | `/inspections/{id}` (DRAFT only, owner) | `inspections:delete` | I,QE,QM |
| GET | `/inspections/{id}/revisions` | `inspections:read` | QE,QM,A (+owner) |
| POST | `/inspections/barcode-lookup?value=` | `inspections:read` | QE,QM,A |

**Photos**

| Method | Path | Permission | Roles |
|---|---|---|---|
| POST | `/inspections/{id}/photos` (create upload session) | `photos:upload` + owner | I,QE,QM |
| POST | `/photos/{id}/finalize` | `photos:upload` + owner | I,QE,QM |
| GET | `/photos/{id}/download-url` | `inspections:read` + object check | all |
| DELETE | `/photos/{id}` (draft inspections only) | `photos:upload` + owner | I,QE,QM |

**Reviews**

| Method | Path | Permission | Roles |
|---|---|---|---|
| GET | `/reviews/queue` | `inspections:review` | QE,QM |
| POST | `/inspections/{id}/reviews` (action + reason + comment) | `inspections:review` | QE,QM |
| POST | `/inspections/{id}/close` | `inspections:review` | QE,QM |

**Notifications, reports, dashboard, audit, settings, sync, health**

| Method | Path | Permission | Roles |
|---|---|---|---|
| GET | `/notifications`, `/notifications/unread-count` | authenticated (own) | all |
| POST | `/notifications/{id}/read`, `/notifications/read-all` | authenticated (own) | all |
| POST | `/devices/push-token` (sandbox registration) | authenticated | all |
| GET | `/reports/catalog` (R1–R10 + params schema) | `reports:read` | QE,QM,A |
| POST | `/reports/exports` | `reports:generate` | QE,QM,A (I: own-activity R6 only) |
| GET | `/reports/exports`, `/reports/exports/{id}` | `reports:read` (own) | all |
| GET | `/reports/exports/{id}/download-url` | owner + `reports:read` | all |
| GET | `/dashboard/summary`, `/dashboard/ng-pareto`, `/dashboard/aging` | `dashboard:read` | QE,QM,A |
| GET | `/audit-logs` | `audit:read` | QM,A |
| GET/PATCH | `/settings`, `/settings/{key}` | `settings:read` QM,A / `settings:manage` A (+QM quality keys) | |
| GET | `/sync/reference-data?since=` | authenticated | all |
| POST | `/sync/sessions` (report sync outcome) | authenticated | all |
| GET | `/health`, `/ready` | public (no sensitive detail) | — |

### 5.4 Pagination / filter / sort conventions

- Cursor lists (`/inspections`, `/audit-logs`, `/notifications`, `/reviews/queue`):
  `?cursor=<opaque>&limit=25` (max 100) → `{ "data": [...], "next_cursor": "..."|null, "has_more": bool }`.
  Cursor = base64(`created_at,id`) keyset — stable under inserts, index-friendly.
- Offset lists (master data): `?page=1&page_size=25` → adds `total`.
- Filters: explicit whitelisted query params per endpoint, e.g.
  `/inspections?status=REJECTED&area_id=&machine_id=&part_revision_id=&inspector_id=&submitted_from=&submitted_to=&barcode=`.
  Unknown filter ⇒ `422`. Multi-value: comma-separated for enums.
- Sort: `?sort=-submitted_at` whitelist per endpoint; default `-created_at`;
  every sort column indexed or the sort is not offered.
- Search: `?q=` on machines/parts/users via `pg_trgm` GIN (Postgres) /
  `LIKE` fallback (SQLite tests).

### 5.5 Standard error format and codes

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable summary safe to show in UI",
    "details": { "fields": { "barcodes[1].value": ["Invalid format for EXTERNAL barcode"] } },
    "request_id": "9f1c2f6e-..."
  }
}
```

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `BAD_REQUEST` | Malformed request |
| 401 | `UNAUTHENTICATED` / `TOKEN_EXPIRED` / `TOKEN_REUSE_DETECTED` | Auth failures |
| 403 | `FORBIDDEN` | Authenticated, permission missing |
| 404 | `NOT_FOUND` | Missing **or** not visible to caller (no existence leak) |
| 409 | `CONFLICT` | Optimistic-lock / state conflict; `details.current` carries server copy |
| 409 | `INVALID_STATE_TRANSITION` | Action not allowed from current status |
| 422 | `VALIDATION_ERROR` | Field/business validation; `details.fields` map |
| 422 | `IDEMPOTENCY_KEY_REUSE` | Same key, different payload |
| 422 | `INCOMPLETE_INSPECTION` | Submit gate failures listed in `details.missing[]` |
| 429 | `RATE_LIMITED` | With `Retry-After` header |
| 500 | `INTERNAL_ERROR` | No internals leaked; `request_id` for support |
| 503 | `DEPENDENCY_UNAVAILABLE` | DB/storage/Redis down (readiness) |

### 5.6 Core flow contracts (examples)

**Login** `POST /api/v1/auth/login`

```json
// request
{ "username": "inspector01", "password": "••••••••••", "device_id": "android-abc123" }
// 200 response
{
  "access_token": "eyJhbGciOi…", "token_type": "bearer", "expires_in": 900,
  "refresh_token": "opaque-rotating-token",
  "user": { "id": "uuid", "username": "inspector01", "full_name": "…",
            "roles": ["INSPECTOR"], "permissions": ["inspections:create", "…"],
            "must_change_password": false }
}
```

**Machine QR validate** `POST /api/v1/machines/qr/validate`

```json
// request — payload exactly as scanned; contains no sensitive data
{ "qr_payload": "FPA1:3f9a…-uuid:8c2e" }
// 200 response
{
  "machine": { "id": "uuid", "code": "MC-…", "name": "…",
               "area": { "id": "uuid", "code": "MOULDING", "name": "Moulding" } },
  "applicable_template": { "template_id": "uuid", "template_version_id": "uuid",
                           "version_number": 3 },
  "last_inspection": { "inspection_number": "FPA-2026-000101",
                       "status": "APPROVED", "submitted_at": "2026-12-26T04:30:00Z" }
}
// 404 NOT_FOUND  → unknown/revoked QR (same response; reason only in audit)
// 422 VALIDATION_ERROR → malformed payload/checksum
```

**Create draft** `POST /api/v1/inspections` (header `Idempotency-Key: <uuid>`)

```json
// request (id = client-generated UUID for offline safety)
{ "id": "client-uuid", "machine_id": "uuid", "part_revision_id": "uuid",
  "client_created_at": "2026-12-26T05:00:00Z", "device_id": "android-abc123" }
// 201 response — server resolves template version, assigns number on submit
{ "id": "client-uuid", "status": "DRAFT", "version": 1,
  "machine_id": "uuid", "area_id": "uuid", "part_revision_id": "uuid",
  "template_version_id": "uuid",
  "checkpoints": [ { "checkpoint_id": "uuid", "code": "CP-01", "label": "Checkpoint CP-01",
                     "result_type": "PASS_FAIL", "is_required": true, "is_enabled": false,
                     "sort_order": 1 } ],
  "created_at": "2026-12-26T05:00:01Z" }
```

**Submit** `POST /api/v1/inspections/{id}/submit`

```json
// request
{ "expected_version": 4 }
// 200 response — status calculated by backend only
{ "id": "uuid", "inspection_number": "FPA-2026-000123", "status": "UNDER_REVIEW",
  "status_reasons": [ { "code": "RULES_NOT_CONFIGURED",
                        "message": "No auto-decision rules configured; routed to Quality Engineer" } ],
  "submitted_at": "2026-12-26T05:05:00Z", "version": 5 }
// 422 INCOMPLETE_INSPECTION → details.missing: ["checkpoint:CP-03","barcode:BIN_CARD","photo:required"]
// 409 CONFLICT → details.current = server representation
```

**Review** `POST /api/v1/inspections/{id}/reviews`

```json
// request (QE/QM; four-eyes enforced if enabled)
{ "action": "APPROVE", "reason_code": "…", "comment": "…" }
// 200 → { "inspection_id": "uuid", "from_status": "UNDER_REVIEW",
//         "to_status": "APPROVED", "review_id": "uuid" }
// actions: APPROVE | REJECT_CONFIRM | REQUEST_REVISION | CLOSE | ESCALATE | COMMENT
// 409 INVALID_STATE_TRANSITION if not reviewable; 403 if reviewer == submitter (four-eyes)
```

---

## 6. Inspection Status State Machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT: create draft
    DRAFT --> DRAFT: edit (owner, version++)
    DRAFT --> PENDING: submit accepted, validation/calc running
    PENDING --> DRAFT: validation failed (errors returned, fixable)
    PENDING --> SUBMITTED: validation passed, calc complete*
    SUBMITTED --> APPROVED: engine: all rules pass
    SUBMITTED --> REJECTED: engine: NG rule hit
    SUBMITTED --> UNDER_REVIEW: engine: manual review required
    REJECTED --> UNDER_REVIEW: QE picks up / escalates
    UNDER_REVIEW --> APPROVED: QE/QM approve (reason required)
    UNDER_REVIEW --> REJECTED: QE/QM confirm rejection
    REJECTED --> CLOSED: QE/QM close (disposition recorded)
    APPROVED --> CLOSED: QE/QM close / auto-close policy
    REJECTED --> DRAFT: revision requested → NEW revision record**
    UNDER_REVIEW --> DRAFT: revision requested → NEW revision record**
    CLOSED --> [*]
```

\* `SUBMITTED` is a real persisted state (submission durably received) even
though the engine usually advances it within the same request; if the process
dies mid-calculation, a worker reconciler re-runs the engine for inspections
stuck in `PENDING`/`SUBMITTED` > 5 min. This is what makes submit crash-safe.

\** Revision never mutates the submitted original: a new inspection record
(`revision_number+1`, linked via `inspection_revisions`) starts in `DRAFT`
pre-filled from the original; the original keeps its status/history.

**Transition guards** (all enforced in `inspection_service`/`review_service`;
every transition writes audit + notifications transactionally):

| From → To | Actor | Guards |
|---|---|---|
| — → DRAFT | Inspector/QE/QM | machine active, part revision exists, template version published & applicable |
| DRAFT → PENDING | Owner | completeness gate (§7.2), barcodes present, required photos READY (unless policy allows pending), expected_version match |
| PENDING → DRAFT | System | validation errors collected; draft editable again; errors stored for UI |
| PENDING → SUBMITTED | System | snapshot written, inspection_number assigned, inputs hash stored |
| SUBMITTED → APPROVED/REJECTED/UNDER_REVIEW | Status engine | rule_set of the inspection's template version; reasons recorded |
| REJECTED → UNDER_REVIEW | QE/QM | reviewer ≠ submitter if four-eyes on |
| UNDER_REVIEW → APPROVED/REJECTED | QE/QM | reason_code + comment required for APPROVE override of NG |
| APPROVED/REJECTED → CLOSED | QE/QM (or auto-close job if configured) | disposition/reason recorded |
| REJECTED/UNDER_REVIEW → revision DRAFT | QE/QM requests; Inspector edits | reason required; original immutable |
| Any → (delete) | Owner | only from DRAFT; audited |

No other transitions exist. API has no generic "set status" endpoint.

---

## 7. Business Logic Implementation Detail

### 7.1 Sequence: QR scan → inspection

```mermaid
sequenceDiagram
    actor I as Inspector (Mobile)
    participant API
    participant DB as PostgreSQL
    I->>API: POST /machines/qr/validate {qr_payload}
    API->>DB: lookup payload_token (unique index), check ACTIVE
    API-->>I: machine + area + applicable template version + last FPA
    I->>I: confirm machine visually, select part revision
    I->>API: POST /inspections {client uuid, machine, part_revision} + Idempotency-Key
    API->>DB: resolve template version, insert DRAFT + checkpoint rows
    API-->>I: draft + checkpoint definitions (cached for offline)
    loop capture (online or offline)
        I->>I: checkpoint results, 3 barcodes, grade, photos (autosave local)
        I->>API: PUT checkpoints / barcodes (when online, version-checked)
    end
```

### 7.2 Sequence: submit + status calculation

```mermaid
sequenceDiagram
    actor I as Inspector
    participant API
    participant ENG as Status Engine (pure)
    participant DB
    participant N as Notifications/Worker
    I->>API: POST /inspections/{id}/submit {expected_version} + Idempotency-Key
    API->>DB: BEGIN; lock inspection row; check owner/state/version
    API->>API: completeness gate (required checkpoints, barcodes, grade, photos)
    alt incomplete
        API-->>I: 422 INCOMPLETE_INSPECTION {missing[]}
    else complete
        API->>DB: status=PENDING; write snapshots; assign inspection_number
        API->>ENG: calculate(results, barcodes, grade, rule_set)
        ENG-->>API: verdict + reason codes
        API->>DB: status=SUBMITTED→verdict; verdicts per checkpoint; audit row
        API->>DB: notification rows (QE if REJECTED/UNDER_REVIEW); COMMIT
        API->>N: enqueue push (sandbox) after commit
        API-->>I: 200 {status, status_reasons}
    end
```

### 7.3 Status calculation algorithm

Rule set lives in `inspection_template_versions.rule_set` (JSONB), authored by
Quality via template editor, versioned and snapshotted by reference
(`rule_set_version` + inputs hash on the inspection). Schema:

```json
{
  "ng_policy": "REJECT | REVIEW | IGNORE",
  "grade_policy": { "A": "PASS|REVIEW|REJECT", "B": "…", "C": "…" },
  "barcode_policy": { "invalid_format": "BLOCK|REVIEW", "duplicate": "WARN|REVIEW|BLOCK" },
  "required_photo_policy": "BLOCK|REVIEW",
  "auto_close_approved": false
}
```

Seeded default (until Quality configures): `ng_policy=REVIEW`,
grade policy all `REVIEW`, barcode invalid `BLOCK`, duplicate `WARN`.
I.e. **nothing auto-approves or auto-rejects on unconfigured rules** — a
complete inspection goes `UNDER_REVIEW` for a human decision. This default is
a safety property, tested explicitly.

```text
function calculate_status(inspection, checkpoint_results, barcodes, grade, rule_set):
    reasons = []
    # 1. Completeness (also gated pre-submit; re-checked here defensively)
    for cp in enabled required checkpoints:
        if result is UNSET: return PENDING-equivalent error INCOMPLETE(cp.code)
    if any of 3 barcode types missing: return INCOMPLETE(barcode type)
    if grade is null and grade required by template: return INCOMPLETE(grade)
    if required photos not READY and policy == BLOCK: return INCOMPLETE(photo)

    # 2. Per-checkpoint verdicts (NG determination — configured, not invented)
    ng_checkpoints = []
    for cp, result in results:
        verdict = evaluate(cp.snapshot, result)
        # PASS_FAIL: value in ng_values → NG; NUMERIC: outside [min,max] → NG
        # SELECT: value in ng_values → NG; TEXT/GRADE: NG only if configured
        # NA allowed only if cp config allows_na
        store verdict on inspection_checkpoints
        if verdict == NG: ng_checkpoints.append(cp.code)

    # 3. Barcode checks (§8)
    barcode_flags = validate_barcodes(barcodes)   # format, duplicate

    # 4. Decision — precedence: REJECT > REVIEW > APPROVE
    decision = APPROVE
    if ng_checkpoints:
        decision = apply(rule_set.ng_policy)       # REJECT or REVIEW
        reasons += [NG_CHECKPOINT(code) for code in ng_checkpoints]
    grade_outcome = rule_set.grade_policy[grade.code]   # PASS/REVIEW/REJECT
    decision = max_severity(decision, grade_outcome); reasons += [GRADE_OUTCOME]
    if barcode_flags.invalid and policy == BLOCK: return INCOMPLETE-equivalent error
    if barcode_flags.duplicate: decision = max_severity(decision, duplicate_policy)
    if any enabled checkpoint has no configured limits/rules:
        # cannot auto-approve what Quality has not defined
        decision = max_severity(decision, REVIEW); reasons += [RULES_NOT_CONFIGURED]
    return map(decision)  # APPROVE→APPROVED, REJECT→REJECTED, REVIEW→UNDER_REVIEW
```

Properties: pure function, deterministic, exhaustive unit tests (table-driven
over policies), reason codes stable for reporting. `status_inputs_hash` =
SHA-256 of canonical JSON of (results, barcodes, grade, rule_set_version) so
any historical verdict is reproducible.

### 7.4 Placeholder checkpoint behaviour

Seeded `CP-01…CP-20` ship `is_enabled=false`, label `Checkpoint CP-xx`, no
limits. Disabled checkpoints: not rendered as required, excluded from
completeness and NG logic. Quality enables/configures them in a template
draft → QM publishes → new inspections use them; history untouched. The system
is fully usable (barcode + grade + photo + manual review) before any
checkpoint content exists, and becomes stricter only as Quality configures it.

### 7.5 Sequence: rejection → QE review

```mermaid
sequenceDiagram
    participant ENG as Status Engine
    participant DB
    actor QE as Quality Engineer (Web/Mobile)
    actor QM as Quality Manager
    ENG->>DB: status=REJECTED + reasons; notifications to QE pool
    QE->>DB: GET /reviews/queue (partial-index backed, aging shown)
    QE->>DB: POST /inspections/{id}/reviews {action: ESCALATE|APPROVE|REJECT_CONFIRM|REQUEST_REVISION|CLOSE}
    Note over DB: guards: state, four-eyes, reason required for override
    DB->>DB: quality_reviews row + status transition + audit (one txn)
    alt REQUEST_REVISION
        DB->>DB: inspection_revisions row; new DRAFT revision for inspector
        DB-->>QE: revision created; inspector notified
    else CLOSE
        DB->>DB: status=CLOSED, closed_at; QM notified if escalated/aging breached
    end
```

**Review routing rules:** REJECTED/UNDER_REVIEW notify all active QE users
(pool model v1; assignment/claim is a Team-improvement candidate, §11).
Aging escalation: worker job flags UNDER_REVIEW older than configurable SLA
(default 24 h) → QM notification, once per breach. QM sees all queues +
dashboard aging (R7). Reviewer ≠ submitter when `review.four_eyes=true`
(default); QM can override four-eyes only with reason, audited.

### 7.6 Revisions

Submitted data is never edited. `REQUEST_REVISION` creates
`inspection_revisions` + a new inspection row (revision_number+1) pre-filled
(checkpoints/barcodes/grade copied as editable draft; photos referenced, new
photos may be added; original photo set untouched). New revision goes through
the full submit → engine → review cycle. Register/detail show chain;
reports count the latest revision per original unless parameter says otherwise
(documented per report, §9.1).

### 7.7 Sequence: offline sync

```mermaid
sequenceDiagram
    actor I as Inspector (Mobile, offline)
    participant Q as Local Sync Queue (SQLite)
    participant API
    participant DB
    I->>Q: complete inspection offline (draft + photos + submit intent)
    Note over Q: ops ordered per inspection, each with UUID + Idempotency-Key
    Q->>API: POST /inspections (create draft) [when connectivity returns]
    API->>DB: idempotency check → insert or replay stored response
    Q->>API: PUT checkpoints, PUT barcodes (expected_version)
    alt version mismatch
        API-->>Q: 409 CONFLICT {current}
        Q->>I: ConflictResolve screen (keep mine = rebase / use server)
    end
    Q->>API: POST photos (session) → direct multipart upload → finalize
    Q->>API: POST submit
    API-->>Q: calculated status + reasons
    Q->>API: POST /sync/sessions (outcome summary)
    Q->>I: mark synced; show server status (never a local guess)
```

**Idempotency detail:** key scoped `(user_id, key)`; stored response replayed
byte-identical; keys retained ≥ 7 days (setting) so week-offline devices still
dedupe; client UUID PKs make even key-less retries converge (insert-or-return-existing
for create with same client id + same owner).

---

## 8. Barcode Validation Rules

### 8.1 Types and capture

Three barcodes per inspection: `INTERNAL`, `EXTERNAL`, `BIN_CARD`. Captured by
camera scan (preferred) or manual entry (`scan_source` recorded; manual entry
rate is a data-quality metric in R6). All three required to submit (configurable
per template if Quality later relaxes a type).

### 8.2 Normalization and format validation

- Normalize: trim whitespace, strip scanner prefix/suffix control chars,
  uppercase (configurable per type), preserve original in `value`,
  normalized form in `normalized_value` (indexed).
- Format: per-type regex + length bounds from
  `application_settings.barcode.patterns`, e.g.
  `{"INTERNAL": {"regex": null, "min_length": 4, "max_length": 64}, …}`.
  **Seeded regex = null (no invented format)**; length sanity only. Quality
  supplies real patterns → enforced immediately, no release needed.
- Client does instant format feedback with cached patterns; server re-validates
  authoritatively at upsert and submit. Invalid format at submit ⇒ blocked
  (`422`) or routed to review, per `barcode_policy.invalid_format` (default BLOCK).

### 8.3 Duplicate detection (traceability guard)

On upsert/submit, server checks `normalized_value` history:
same value on another inspection (same type) ⇒ `DUPLICATE_WARNING` +
`details.duplicates[]` (inspection numbers/dates, permission-filtered).
Policy `barcode.duplicate_policy`: `WARN` (default: proceed, flag stored,
visible to QE), `REVIEW` (forces UNDER_REVIEW), `BLOCK` (submit rejected).
Cross-type collision (internal value equals a bin-card value) also flagged.
Lookup endpoint `POST /inspections/barcode-lookup` powers R8 traceability:
value → every inspection/machine/part/inspector that touched it.

---

## 9. Photo Upload Flow, Reports, Audit Catalog

### 9.1 Photo upload flow

```mermaid
sequenceDiagram
    actor I as Inspector
    participant API
    participant OBJ as Object Storage
    participant W as Worker
    I->>I: capture → compress ≤1920px q80 → SHA-256 → local QUEUED
    I->>API: POST /inspections/{id}/photos {client uuid, sha256, size, content_type}
    API->>API: authz (owner, draft), size/type caps, create row PENDING_UPLOAD
    API-->>I: {photo_id, upload: {mode: single|multipart, urls[], part_size}}
    I->>OBJ: PUT part(s) direct (resumable, per-part retry)
    I->>API: POST /photos/{id}/finalize
    API->>OBJ: HEAD object (size, etag/checksum)
    alt mismatch / bad magic bytes
        API->>OBJ: move to quarantine bucket; row=QUARANTINED
        API-->>I: 422 PHOTO_VALIDATION_FAILED (re-upload)
    else ok
        API->>DB: row=READY, finalized_at; audit PHOTO_UPLOADED
        API->>W: enqueue thumbnail + EXIF verify
        API-->>I: 200 READY
    end
```

Rules: JPEG/PNG/WebP only (magic-byte sniffed, extension ignored); ≤10 MB
(setting); dimension cap 8000 px/side (decompression guard); object key
`photos/{yyyy}/{mm}/{inspection_id}/{photo_id}.jpg` (no user data in key);
downloads only via ≤15-min presigned URL after object authz, audited;
orphan `PENDING_UPLOAD` > 7 days cleaned by worker; submitted inspections'
photo sets immutable (additions only via revision).

### 9.2 Reports R1–R10 (query/render contract)

Common: parameters validated against catalog schema; generation in worker;
Excel (openpyxl, styled headers, filters, frozen panes) + PDF (WeasyPrint
HTML template) from one query function; `report_exports` lifecycle
PENDING→RUNNING→COMPLETED/FAILED; requester notified; download presigned +
audited; expiry 90 days (regenerable).

| # | Report | Key parameters | Source |
|---|---|---|---|
| R1 | Daily FPA Summary | date range, area | `mv_daily_fpa_stats` |
| R2 | Inspection Register | date, area, machine, part, status, inspector | inspections (indexed filters) |
| R3 | Rejection / NG Pareto | date, area, machine | `mv_checkpoint_failures` |
| R4 | Machine-wise History | machine, date | `(machine_id, submitted_at)` index |
| R5 | Part-wise History | part/revision, date | `(part_revision_id, submitted_at)` |
| R6 | Inspector Activity | inspector/all, date | inspections + manual-barcode rate |
| R7 | Pending / Aging | status set, SLA hours | partial open-status index |
| R8 | Barcode Traceability | barcode value/type | `normalized_value` index |
| R9 | Surface Grade Distribution | date, area, part | inspections × grades aggregate |
| R10 | Audit Trail Extract | actor, entity, action, date | audit_logs indexes |

### 9.3 Audit event catalog

Written transactionally with the change; `before`/`after` = changed fields only.

`AUTH_LOGIN_SUCCESS`, `AUTH_LOGIN_FAILED`, `AUTH_LOCKOUT`, `AUTH_TOKEN_REUSE`,
`AUTH_LOGOUT`, `USER_CREATED`, `USER_UPDATED`, `USER_DEACTIVATED`,
`ROLE_ASSIGNED`, `MACHINE_CREATED`, `MACHINE_UPDATED`, `QR_ISSUED`,
`QR_REVOKED`, `QR_VALIDATE_FAILED`, `PART_CREATED`, `PART_REVISION_CREATED`,
`TEMPLATE_VERSION_CREATED`, `TEMPLATE_PUBLISHED`, `TEMPLATE_RETIRED`,
`GRADE_REFERENCE_UPLOADED`, `INSPECTION_CREATED`, `INSPECTION_UPDATED`,
`INSPECTION_SUBMITTED`, `STATUS_CALCULATED`, `REVIEW_ACTION`,
`REVISION_REQUESTED`, `INSPECTION_CLOSED`, `PHOTO_UPLOADED`,
`PHOTO_QUARANTINED`, `PHOTO_DOWNLOADED`, `REPORT_REQUESTED`,
`REPORT_DOWNLOADED`, `SETTINGS_CHANGED`, `SYNC_CONFLICT`, `RETENTION_PURGE`.

---

## 10. SQL Optimization — Query Pattern Catalogue

Each pattern names its index and the EXPLAIN check that justifies it.
Verification method for all: seed 100k inspections / 2M checkpoint rows /
500k audit rows, `EXPLAIN (ANALYZE, BUFFERS)`, require index scan (not seq),
no sort node on paginated paths, p95 within HLD §9.1 budgets. Results recorded
in `docs/perf/` per release.

| # | Query pattern | Index used | Notes |
|---|---|---|---|
| Q1 | QR validate: `WHERE payload_token=? AND status='ACTIVE'` | `uq_machine_qr_codes_payload_token` | Single-row; hottest point lookup |
| Q2 | Review queue: `WHERE status IN ('REJECTED','UNDER_REVIEW') ORDER BY submitted_at` keyset | partial `(status, submitted_at)` | Partial keeps index tiny (open items only) |
| Q3 | My inspections: `WHERE inspector_id=? ORDER BY created_at DESC` keyset | `(inspector_id, created_at DESC)` | |
| Q4 | Machine last FPA / history | `(machine_id, submitted_at DESC)` | `LIMIT 1` for last-FPA |
| Q5 | Register filters area+status+date | `(area_id, status, submitted_at)` | Equality→range ordering |
| Q6 | Barcode lookup / duplicate check | `(normalized_value)`, `(barcode_type, normalized_value)` | R8 + §8.3 |
| Q7 | Inspection detail aggregate | PK + child FK indexes `(inspection_id)` ×3 | 4 bounded queries, `selectinload`, no N+1 |
| Q8 | NG Pareto | `mv_checkpoint_failures` | Never aggregates raw rows per request |
| Q9 | Dashboard KPIs | `mv_daily_fpa_stats` + Redis 60 s | |
| Q10 | Unread badge/inbox | partial `(user_id, created_at DESC) WHERE is_read=false` | |
| Q11 | Audit by entity / actor | `(entity_type, entity_id, created_at)`, `(actor_id, created_at DESC)` | R10 |
| Q12 | Idempotency replay | `uq (user_id, key)` | Point lookup per mutation |
| Q13 | Pending photo cleanup / report reconcile | partial status indexes | Worker scans stay cheap forever |
| Q14 | Template resolution | `(template_id, status)` + partial published UQ | Cached in Redis by version |

Anti-patterns banned in review: `SELECT *` in list paths, offset pagination on
inspections/audit, functions on indexed columns in `WHERE` (breaks index use;
normalize at write time instead — e.g. `normalized_value`), N+1 lazy loads
(`lazy="raise"` + query-count tests), unbounded `IN` lists from client input.

---

## 11. Advance Additions and Traceability

Imagination applied where it helps, **without** breaking core requirements,
inventing quality rules, or adding paid services/production deployment.
Every item is marked by source. Team improvements are designed-in but
phase-gated (HLD phase plan) so core ships first.

| # | Feature | Source | Phase | Notes |
|---|---|---|---|---|
| A1 | 41 machines, QR, 20 checkpoints, 3 barcodes, grades, statuses, roles, offline, reports, audit, 7-yr retention | **Ajju requirement** | Core phases | This document's backbone |
| A2 | Phase-wise build with entry/exit criteria + evidence | **Ajju requirement** (voice) | All | HLD §17 phase plan |
| A3 | Frontend/backend/API/DB optimization depth | **Ajju requirement** (voice) | All | §1.2, §2.6, §3.2, §10 |
| A4 | Smart defaults: last part revision per machine pre-selected, checkpoint NA memory per part, inspector's frequent machines on Home | Team improvement | P4 | Defaults only; always overridable; never pre-fills results/verdicts |
| A5 | Duplicate-barcode warnings with history preview | Team improvement | P3 | §8.3; policy configurable, default WARN |
| A6 | Machine health trends: FPA pass-rate sparkline per machine, repeat-NG checkpoint flag, "3 rejections in 7 days" alert to QM | Team improvement | P5 | Analytics on existing data; no new capture burden |
| A7 | NG Pareto analytics dashboard (checkpoint × area × machine, drill-down to inspections) | Team improvement | P5 | Builds on R3/MV; drill-down permission-checked |
| A8 | Guided photo capture: overlay frame, per-checkpoint photo prompts, blur/dark warning (on-device heuristic), retake flow | Team improvement | P4 | Heuristic warnings only; never auto-reject a photo |
| A9 | Review claim/assign (QE claims item, prevents double-review) + SLA aging escalation | Team improvement | P4 | Pool model ships first; claim is additive |
| A10 | QR label print sheet (PDF, 41 labels, reprint single) | Team improvement | P2 | Needed operationally to deploy QR at all |
| A11 | Sync health screen + supervisor view of device sync records | Team improvement | P4 | Supportability for floor rollout |
| A12 | Reference-data delta sync (`since=version`) + stale-cache warning | Team improvement | P4 | Bandwidth + correctness offline |
| A13 | Four-eyes review guard (reviewer ≠ submitter), configurable | Team improvement | P3 | Default on; QM override audited |
| A14 | Anomaly flags: same QR impossible cadence, manual-barcode rate outlier | Team improvement | P5 | Flags for human review; no auto-action |
| A15 | Hindi/Hinglish UI language pack toggle (labels only) | Team improvement | P5 | Floor usability; data values unchanged |

Explicitly **not** added: AI defect detection, ERP integration, paid push/SMS,
cloud deployment, invented checkpoint/grade rules — all require Ajju/Quality
decision first.

---

## 12. Testing Strategy (LLD-level)

| Layer | What | Gate |
|---|---|---|
| Unit | Status engine (table-driven policies), barcode normalization/validation, permission registry, pagination cursor codec | 100% status engine; ≥90% services |
| Integration | API flows on real Postgres: auth rotation/reuse, QR validate, draft→submit→review→close, revision chain, idempotent replay, 409 conflict, photo finalize/quarantine, report lifecycle | All core flows green |
| Contract | OpenAPI snapshot diff; every route declares permission; generated clients in sync | CI fail on drift |
| Mobile | Sync engine (queue order, backoff, conflict parking), draft autosave/restore, form generation from template fixture | Jest, offline simulated |
| Web | Review flow, template publish flow, filter/pagination behaviour | Vitest + Playwright smoke |
| Performance | k6 profile vs HLD §9.1 budgets on seeded 100k inspections; EXPLAIN catalogue §10 re-run | p95 budgets met |
| Security | Authz matrix test (role × endpoint), object-level 404 tests, upload validation cases, rate-limit test | No unauthorized 2xx |
| Migration | Upgrade head on empty DB; downgrade one step; seed idempotency (41 machines, CP-01..20) | CI |

SQLite is used only for fast local unit runs; integration/CI always Postgres,
so dialect-specific behaviour (partial indexes, JSONB, MVs) is genuinely tested.

---

## 13. Implementation Notes for Developers

1. Start from seeds: areas (3), machines (41 — codes/names to be supplied by
   plant; seed with clearly-marked placeholders `M-01…` per area until then),
   checkpoints `CP-01…CP-20` disabled, grades A/B/C, roles/permissions,
   settings defaults. Seeds are idempotent upserts, safe to re-run.
2. Build order follows HLD phase plan; do not build P4/P5 improvements before
   core exit criteria pass.
3. Any new endpoint: add permission to registry, route-table row here, authz
   matrix test case — in the same PR.
4. Any new index: query pattern + EXPLAIN before/after in PR (§3.2).
5. Any status/rule change: status-engine unit tests first; rule changes are
   data (template version), never code constants.
6. Never log tokens/passwords/photo bytes; never return client-supplied status;
   never hardcode machine/checkpoint/grade lists in clients.

---

## Addendum (2026-12-26): Advanced Quality Intelligence

New backend package `backend/app/intelligence/`, 11 tables (Alembic
`85e88a1a1c71`), 28 routes under `/api/v1/intelligence`, mobile + web
screens. Design, data model, RBAC, and test evidence:
`docs/QUALITY-INTELLIGENCE.md`.
