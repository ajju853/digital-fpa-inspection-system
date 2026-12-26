# Digital FPA Inspection Management System — High-Level Design (HLD)

| Field | Value |
|---|---|
| System | Digital First Piece Approval (FPA) Inspection Management System |
| Document | High-Level Design |
| Version | 1.0 |
| Status | Proposed — pending client confirmation of checkpoint definitions, grade rules, and retention policy |
| Audience | Engineering, QA, Quality leadership, IT/Operations |
| Companion | `docs/LLD.md` (module structure, DB schema, API contracts, state machine) |

> **Non-invention rule (binding):** This design deliberately does **not** invent
> checkpoint names, checkpoint limits/tolerances, or Grade A/B/C accept/reject
> rules. The 20 checkpoints exist as configurable, versioned placeholders
> (`CP-01` … `CP-20`) seeded inactive-by-default for content until Quality
> supplies real definitions. Grade decision rules are configuration, not code,
> and default to *manual Quality Engineer review* until Quality signs off rules.
> Any place this document says "configurable" means: stored in the database,
> editable by an Administrator/Quality Manager through the API, versioned, and
> snapshotted onto historical inspections so history never changes retroactively.

---

## 1. Purpose and Scope

### 1.1 Purpose

Replace paper-based First Piece Approval with a digital, traceable workflow:

1. An **Inspector** scans a machine's QR code on the shop floor (Android phone/tablet).
2. The system resolves the machine, its production area, and the currently
   published inspection template version applicable to that area/part.
3. The Inspector records results for the configurable checkpoints, scans/enters
   three barcodes (internal, external, bin-card), grades surface quality against
   Grade A/B/C reference photos, and attaches photo evidence.
4. The **backend** — never the client — calculates the inspection status.
5. Rejected / under-review inspections route to a **Quality Engineer (QE)**,
   with escalation visibility for the **Quality Manager (QM)**.
6. Everything is auditable, reportable (Excel/PDF, 10 report types), and
   retained for a 7-year target.

### 1.2 Fixed facts from requirements

| # | Fact |
|---|---|
| F1 | 41 machines, database-driven (not hardcoded): **Moulding 29, Assembly Online 7, Firewall 5** |
| F2 | Each machine has a unique QR code; QR payload contains **no sensitive data** |
| F3 | 20 configurable checkpoint placeholders; versioned; historical snapshot per inspection |
| F4 | 3 barcodes per inspection: internal, external, bin-card; full traceability |
| F5 | Surface Grade A / B / C reference photos; **no invented accept/reject rules** |
| F6 | Backend-calculated statuses: `DRAFT, PENDING, SUBMITTED, APPROVED, REJECTED, UNDER_REVIEW, CLOSED` |
| F7 | Roles: Inspector, Quality Engineer, Quality Manager, Administrator — backend-enforced |
| F8 | Photo evidence in secure file/object storage + DB metadata |
| F9 | Offline drafts + sync queue + idempotency + conflict detection |
| F10 | In-app notifications + push (sandbox in v1) |
| F11 | Excel/PDF reports — 10 report types |
| F12 | Audit logs; 7-year retention target |

### 1.3 Out of scope (v1)

- ERP/MES integration, production planning, machine PLC data.
- Automatic visual defect detection (AI grading) — grading is human, reference-assisted.
- iOS release (codebase is cross-platform; v1 ships Android-first).
- Multi-plant tenancy (schema is plant-ready via `production_areas`, but v1 is single plant).
- Real push provider credentials (sandbox adapter only; interface is production-shaped).

---

## 2. Technology Stack

| Layer | Technology | Rationale |
|---|---|---|
| Mobile | React Native + Expo + TypeScript, Android-first | Single codebase, camera/QR via Expo, OTA-capable, offline storage via SQLite (`expo-sqlite`) |
| Web dashboard | React + TypeScript (Vite) | QE/QM/Admin review, master data, reports; desktop-first |
| API | Python 3.12 + FastAPI + Pydantic v2 | Typed contracts, OpenAPI generation, async I/O, Ajju's backend strength |
| Database | PostgreSQL 16 | ACID, JSONB snapshots, partial indexes, materialized views, `pg_trgm` search |
| Local tests | SQLite (only for local/unit tests) | Schema must stay Postgres-compatible; no Postgres-only types in portable migrations without guards (see LLD §3.1) |
| Migrations | Alembic | Versioned, reviewable, reversible where feasible |
| ORM | SQLAlchemy 2.0 (async) | Explicit transactions, repository pattern |
| Workers | Celery (or ARQ) + Redis broker | Report generation, notification dispatch, image post-processing, retention jobs |
| Cache / broker | Redis 7 | Broker, rate-limit counters, short-TTL dashboard cache, idempotency fast-path |
| Object storage | S3-compatible (MinIO on-prem default; AWS S3 interchangeable) | Photo evidence + report files; presigned URLs; lifecycle rules |
| Reverse proxy | Nginx (or Caddy) | TLS termination, static web hosting, request size limits |
| Packaging | Docker + Docker Compose | Reproducible dev/staging/prod; single-host plant deployment viable |
| CI | GitHub Actions | Lint, typecheck, unit/integration tests, image build |
| Reports | openpyxl (Excel), WeasyPrint or ReportLab (PDF) | Generated server-side in workers, never in request path for large exports |

**Guiding principles**

1. **Backend is the source of truth** — status calculation, authorization,
   validation, and template resolution happen server-side. Clients render and
   collect; they never decide.
2. **Configuration over code** — machines, checkpoints, grades, rules, settings
   are data. Adding machine #42 or renaming a checkpoint is an admin action,
   not a release.
3. **History is immutable** — submitted inspections carry snapshots of the
   template/checkpoint/grade definitions they were judged against.
4. **Offline-first on the floor, online-authoritative in the office** — drafts
   work with zero connectivity; submission/sync reconciles against the server.
5. **Every state change is audited** — who, what, when, from where, before/after.
6. **Boring, operable technology** — one Compose host can run the plant;
   scale-out path is documented, not prematurely built.

---

## 3. System Architecture

### 3.1 Architecture diagram

```mermaid
flowchart TB
    subgraph Clients
        MOB["📱 Mobile App<br/>React Native + Expo + TS<br/>Android-first, offline drafts"]
        WEB["🖥️ Web Dashboard<br/>React + TS (Vite)<br/>QE / QM / Admin"]
    end

    subgraph Edge
        NGINX["Nginx Reverse Proxy<br/>TLS, static web, size limits"]
    end

    subgraph Application["Application Tier (Docker Compose)"]
        API["FastAPI API<br/>/api/v1 · JWT auth · RBAC<br/>status engine · validation"]
        WORKER["Celery Workers<br/>reports · notifications<br/>image processing · retention"]
        BEAT["Celery Beat<br/>scheduled jobs"]
    end

    subgraph Data["Data Tier"]
        PG[("PostgreSQL 16<br/>system of record")]
        REDIS[("Redis 7<br/>broker · cache · rate limit")]
        OBJ[("Object Storage<br/>MinIO / S3<br/>photos + report files")]
    end

    subgraph External["External (sandbox in v1)"]
        PUSH["Push Provider<br/>FCM/APNs via sandbox adapter"]
    end

    MOB -->|HTTPS REST + presigned upload| NGINX
    WEB -->|HTTPS REST| NGINX
    NGINX --> API
    NGINX -->|static build| WEB
    API --> PG
    API --> REDIS
    API -->|presign / metadata| OBJ
    API -->|enqueue| REDIS
    REDIS --> WORKER
    BEAT --> REDIS
    WORKER --> PG
    WORKER --> OBJ
    WORKER --> PUSH
    MOB -.->|direct chunked upload<br/>presigned multipart| OBJ
```

### 3.2 Components

#### 3.2.1 Mobile app (Inspector-first; QE review capable)

- QR scanning (machine identification), barcode scanning (3 barcode types).
- Inspection form generated dynamically from the published template version —
  checkpoint count, types, and required flags come from the API, never hardcoded.
- Grade reference photo viewer (A/B/C) with offline-cached reference images.
- Camera capture with client-side compression, local evidence queue.
- Offline draft store (SQLite) + sync queue with retry/backoff (see §6).
- In-app notification inbox; push registration (sandbox token flow).
- Role-aware navigation: Inspectors see capture flows; QE/QM additionally see
  review queues; Admin functions are web-primary (mobile shows read-only where useful).

#### 3.2.2 Web dashboard (QE / QM / Administrator)

- Review queues (REJECTED / UNDER_REVIEW), inspection detail with photos,
  checkpoint results, barcode traceability, revision history.
- Master data management: machines + QR label printing, parts/revisions,
  checkpoint templates + versioning/publish workflow, grade references,
  users/roles, application settings.
- Dashboards: FPA pass rate, rejection Pareto by checkpoint/area/machine,
  pending aging, inspector activity (aggregation strategy in §9.3).
- Report centre: request 10 report types, download generated Excel/PDF.
- Audit log viewer (QM/Admin, read-only).

#### 3.2.3 API service (FastAPI)

- Stateless; horizontally replicable behind Nginx.
- Owns: authentication, RBAC + object-level authorization, template resolution,
  status calculation engine, barcode validation, sync reconciliation,
  notification creation, audit writing, report request intake.
- OpenAPI schema is the contract; mobile/web types are generated from it.
- All routes versioned under `/api/v1` (see LLD §5).

#### 3.2.4 Workers (Celery + Beat)

| Job family | Examples | Trigger |
|---|---|---|
| Reports | Generate Excel/PDF for 10 report types, store in object storage, notify requester | API request |
| Notifications | Fan-out in-app rows already written by API; push dispatch via sandbox adapter with retry | API enqueue |
| Images | Thumbnail generation, EXIF strip verification, checksum verification, orphan cleanup | Photo finalize |
| Retention | Archive/purge per policy (7-year target), expired token/idempotency cleanup | Beat schedule |
| Aggregates | Refresh dashboard materialized views / summary tables | Beat (e.g. every 5 min) + on-demand |

Workers are idempotent: every task takes a stable business key (e.g.
`report_export_id`) and checks current state before acting, so redelivery is safe.

#### 3.2.5 Database (PostgreSQL)

System of record for everything except binary payloads. Key design points:
UUID primary keys, `timestamptz` everywhere (UTC storage, plant timezone
`Asia/Kolkata` presentation), soft-delete only where history demands it
(master data), hard immutability for submitted inspections/audit (enforced by
service layer + DB triggers/constraints where practical), JSONB for snapshots
with GIN indexes only where queried.

#### 3.2.6 Object storage (MinIO / S3)

- Buckets: `fpa-photos` (evidence + reference), `fpa-reports` (generated files),
  `fpa-quarantine` (failed validation uploads, short lifecycle).
- Private by default; access only via short-lived presigned URLs issued after
  API authorization checks. No public objects, ever.
- Server-side encryption at rest; versioning enabled on `fpa-photos`;
  lifecycle: reports expire per retention setting (default 90 days, regenerable),
  photos follow the 7-year policy (§12).

#### 3.2.7 Notification service (in-process module + worker dispatch)

- In-app notifications are DB rows (`notifications`) — the reliable channel.
- Push is an adapter interface (`PushProvider`) with a sandbox implementation
  that logs/records instead of calling FCM/APNs. Swapping in real FCM is a
  config + credentials change, not a redesign.
- Notification creation is transactional with the triggering event (same DB
  transaction writes inspection change + notification rows + audit row;
  push dispatch is enqueued after commit).

### 3.3 Data flow (primary paths)

**Path A — Online inspection**

```text
Inspector scans QR → Mobile → POST /machines/qr/validate → API resolves machine+area
→ GET applicable published template version (+ grade references, cached on device)
→ Inspector completes form, scans 3 barcodes, captures photos
→ Photos upload direct-to-storage via presigned multipart; API records metadata
→ POST /inspections/{id}/submit → API validates completeness + barcodes
→ Status engine calculates APPROVED / REJECTED / UNDER_REVIEW (configurable rules)
→ Notifications to QE (if rejected/under review) + audit rows, same transaction
→ QE reviews on web/mobile → CLOSED (or revision requested → new revision)
```

**Path B — Offline inspection**

```text
No connectivity → draft + photos stored locally (SQLite + app file store)
→ sync queue entry with client-generated UUID + idempotency key
→ connectivity returns → queue drains in order: create/update draft → upload photos
→ submit → server reconciles (idempotency + version check) → status calculated
→ device marks synced; conflicts surface to user with server copy preserved (§6.4)
```

**Path C — Reporting**

```text
QM requests report (web) → API creates report_exports row (PENDING) → enqueue
→ Worker queries (read replica-ready), renders Excel/PDF → object storage
→ row COMPLETED + notification → QM downloads via presigned URL (audited)
```

**Path D — Master data change**

```text
Admin edits checkpoint → creates new template version (DRAFT) → QM publishes
→ new inspections resolve new version; in-flight drafts keep their version;
  submitted history keeps its snapshot. Publish is audited; old version retired.
```

---

## 4. Domain Model Overview

Detailed schema is in LLD §4. Conceptually:

```mermaid
erDiagram
    PRODUCTION_AREA ||--o{ MACHINE : contains
    MACHINE ||--o{ MACHINE_QR_CODE : "identified by"
    PART ||--o{ PART_REVISION : has
    INSPECTION_TEMPLATE ||--o{ TEMPLATE_VERSION : versions
    TEMPLATE_VERSION ||--o{ CHECKPOINT_VERSION : contains
    CHECKPOINT ||--o{ CHECKPOINT_VERSION : versions
    MACHINE ||--o{ INSPECTION : "inspected on"
    PART_REVISION ||--o{ INSPECTION : "for part rev"
    TEMPLATE_VERSION ||--o{ INSPECTION : "judged by"
    INSPECTION ||--o{ INSPECTION_CHECKPOINT : "results + snapshot"
    INSPECTION ||--o{ INSPECTION_BARCODE : "3 barcodes"
    INSPECTION ||--o{ INSPECTION_PHOTO : evidence
    INSPECTION ||--o{ QUALITY_REVIEW : reviewed
    INSPECTION ||--o{ INSPECTION_REVISION : revised
    USER ||--o{ INSPECTION : creates
    USER ||--o{ NOTIFICATION : receives
```

**Key invariants**

1. An inspection references exactly one machine, one part revision, and one
   template version (the version resolved at draft creation).
2. Checkpoint results snapshot the checkpoint definition (code, label, type,
   limits-as-configured, required flag) at submission time.
3. A submitted inspection's results/photos/barcodes are immutable; corrections
   create an `inspection_revision` (new version of the record) linked to the original.
4. Status is only ever written by the status engine / review service — no API
   accepts a client-supplied status except explicit review actions, which are
   themselves validated transitions.
5. QR payload = opaque identifier only (e.g. `FPA1:<uuid>` + checksum). It
   encodes no machine name, area, part, or any sensitive data; resolution is
   server-side and authorized.

---

## 5. Roles and Authorization Model

| Capability | Inspector | Quality Engineer | Quality Manager | Administrator |
|---|:-:|:-:|:-:|:-:|
| Create/edit own drafts, submit | ✅ | ✅ | ✅ | ✅ |
| View own inspections | ✅ | ✅ | ✅ | ✅ |
| View all inspections (plant) | ❌ | ✅ | ✅ | ✅ |
| Review REJECTED/UNDER_REVIEW, close | ❌ | ✅ | ✅ | ❌* |
| Request revision / override with reason | ❌ | ✅ | ✅ | ❌* |
| Manage machines/QR, parts | ❌ | ❌ | ✅ | ✅ |
| Manage checkpoint templates (draft) | ❌ | ✅ | ✅ | ✅ |
| Publish template version | ❌ | ❌ | ✅ | ✅ |
| Manage grade references | ❌ | ✅ | ✅ | ✅ |
| Manage users/roles | ❌ | ❌ | ❌ | ✅ |
| Application settings | ❌ | ❌ | ✅ (quality) | ✅ |
| Reports (generate/download) | Own only | ✅ | ✅ | ✅ |
| Audit log view | ❌ | ❌ | ✅ | ✅ |

\* Administrator is a system role, not a quality authority: separation of duties
means Admin cannot approve/close quality decisions unless also granted a quality
role. Roles are additive (a user may hold QE + Admin); permissions are the union,
checked per-endpoint in the backend (LLD §5). The UI hiding a button is never
the enforcement mechanism.

**Object-level authorization** (in addition to role checks):

- Inspector: only own drafts/inspections; cannot read others' even by guessing UUIDs (404, not 403, to avoid existence leaks — see §8.4).
- QE/QM: plant-wide read; review actions only on inspections in reviewable states.
- Photo/report downloads: presigned URL issued only after the same object check passes.

---

## 6. Offline Sync Design

Shop-floor connectivity is assumed unreliable. The design goal: **an Inspector
can complete a full inspection with zero connectivity and lose nothing.**

### 6.1 What works offline

| Capability | Offline behaviour |
|---|---|
| QR scan → machine resolve | Device caches machine registry (41 machines: QR payload hash → machine summary) refreshed on each successful sync/login; unknown QR offline → draft created against raw payload, resolved/validated at sync; if invalid, sync returns a clear error and draft is quarantined locally for supervisor handling, never silently dropped |
| Template + grade references | Cached published template version per area + reference thumbnails; cache stamped with version + fetched-at; stale-cache warning if > configurable age (default 24 h) but capture still allowed |
| Draft create/edit | Fully local (SQLite), autosave on every field change |
| Barcode scan/entry | Local format validation only; uniqueness/traceability checks at sync |
| Photo capture | Local file store, compressed copy + original retained until sync confirms |
| Submit | Becomes "queued submission"; status shown as `PENDING SYNC` locally — the device never displays a self-calculated APPROVED/REJECTED |
| Review actions (QE) | **Online-only** in v1 (review requires current server state); QE can view cached queues read-only offline |

### 6.2 Draft lifecycle

```mermaid
stateDiagram-v2
    [*] --> LocalDraft: create (offline or online)
    LocalDraft --> LocalDraft: autosave edits
    LocalDraft --> Queued: user taps Submit / Sync
    Queued --> Syncing: connectivity + queue drain
    Syncing --> SyncedDraft: server ack (draft)
    Syncing --> Submitted: server ack (submission + status)
    Syncing --> Conflict: version mismatch (409)
    Syncing --> Failed: validation/auth error
    Conflict --> LocalDraft: user keeps local (rebase) 
    Conflict --> SyncedDraft: user accepts server copy
    Failed --> LocalDraft: fix and re-queue
    SyncedDraft --> Queued: further edits / submit
    Submitted --> [*]: immutable on device (read-only cache)
```

Server-side, the same inspection moves `DRAFT → PENDING → SUBMITTED → …`
(LLD §6). `PENDING` specifically means "submission received, awaiting status
calculation/validation completion" — normally transient, but durable so a
crash mid-submit never loses the submission.

### 6.3 Sync queue and idempotency

- **Client-generated UUIDs** for inspections, checkpoint results, barcodes,
  photos — created on device, so retries never duplicate.
- **Idempotency-Key header** (UUID per logical operation) on every mutating
  sync request. Server stores `(key, user_id, request_hash, response)` in
  `idempotency_keys` (24 h+ retention, configurable). Replay with same key +
  same hash → original response returned. Same key + different hash → `422 IDEMPOTENCY_KEY_REUSE`.
- **Ordered queue**: operations for one inspection drain in creation order
  (create → checkpoints → barcodes → photos → submit). Different inspections
  may sync in parallel (bounded concurrency, default 3).
- **Retry policy**: exponential backoff with jitter (base 5 s, cap 5 min),
  infinite retry for network/5xx, stop-and-surface for 4xx validation errors.
  Queue persists across app restarts (SQLite).
- **Device sync records**: server logs each sync session (`device_sync_records`:
  device id, app version, operations applied/failed) for support diagnostics.
- **Clock discipline**: client timestamps are recorded as `client_created_at`
  but server `created_at` (UTC) is authoritative for ordering/audit; large
  clock skew (> 5 min) is flagged in the sync response.

### 6.4 Conflict policy

Conflicts are possible when a draft is edited on two devices, or edited on
device while a QE/admin acts server-side. Policy: **never silently overwrite.**

- Every mutable aggregate carries an integer `version` (optimistic locking).
  Updates send `If-Match: <version>` / `expected_version` in body.
- Mismatch → `409 CONFLICT` with the current server representation.
- Mobile presents a resolution screen: *Keep mine* (rebase: re-apply local
  field changes onto new server version, bump version, resubmit) or
  *Use server copy* (discard local edits, with explicit confirmation).
- Submitted inspections cannot conflict — they are immutable; a late-arriving
  duplicate submission is absorbed by idempotency.
- Field-level merge is **not** attempted in v1 (checkpoint results are
  safety-relevant; human resolution is correct).

### 6.5 Image upload strategy (resumable / chunked)

Photos are the largest payloads and the flakiest uploads. Strategy:

1. **Compress on device**: long edge ≤ 1920 px, JPEG quality ~80, target
   ≤ 500 KB per evidence photo (configurable). Original retained locally until
   server confirms; EXIF GPS stripped on device, orientation baked in.
2. **Register intent**: `POST /inspections/{id}/photos` with client UUID,
   SHA-256, size, content type → server creates `inspection_photos` row in
   `PENDING_UPLOAD` and returns presigned **multipart** upload session
   (part size 1 MB; single-part presigned PUT if < 1 MB after compression —
   the common case).
3. **Upload direct to object storage** (API not in data path). Parts are
   individually retryable; multipart session resumable across app restarts
   (session id persisted in local queue). Incomplete multipart uploads are
   lifecycle-aborted after 7 days.
4. **Finalize**: `POST /photos/{id}/finalize` → server verifies object exists,
   size + SHA-256 match (via storage checksum / streamed hash in worker for
   large files), content-type sniffing, then marks `READY`, enqueues thumbnail
   generation. Mismatch → `QUARANTINED`, client re-uploads.
5. **Submission gate**: an inspection can submit with photos still uploading
   only if policy setting allows (`allow_submit_with_pending_photos`, default
   **false** for required evidence; queue orders photo finalize before submit).

Fallback if the deployment forbids direct-to-storage (some plant networks):
API-proxied chunked upload endpoint with same session semantics — interface
identical to the client except upload URL host. Decision recorded at deploy time.

---

## 7. Status Calculation (summary)

Full algorithm + state machine in LLD §6–§7. Principles:

- Status is computed by a pure, unit-tested backend function:
  `calculate_status(inspection, template_version, rule_set) → status + reasons[]`.
- Inputs: checkpoint results vs. configured limits, required-checkpoint
  completeness, barcode validity, grade selection vs. configured grade rules,
  required photo presence.
- **Until Quality configures rules**, defaults are conservative:
  incomplete/invalid → stays `PENDING`/returned with errors; complete but
  rule-less → `UNDER_REVIEW` (human decides). The system never auto-approves
  on unconfigured rules.
- Every calculation stores its inputs hash + rule-set version + reason codes on
  the inspection, so any historical status can be explained and reproduced.

---

## 8. Security Design

### 8.1 Authentication

- Username/password (plant-managed accounts; no self-registration) →
  **JWT access token** (15 min, HS256 or RS256 per deployment; `sub`, roles,
  `jti`, `exp`) + **refresh token** (7 days, opaque, hashed at rest in
  `refresh_tokens`, **rotated on every use** with reuse detection: presenting
  an already-rotated token revokes the whole token family and audits the event).
- Passwords: Argon2id hashing; minimum policy configurable (default ≥ 10 chars);
  forced change on first login for admin-created accounts; lockout after
  configurable failed attempts (default 5 → 15 min) with audit.
- Mobile stores tokens in OS secure storage (Expo SecureStore / Keychain /
  Keystore), never AsyncStorage. Web: access token in memory, refresh via
  `HttpOnly; Secure; SameSite=Lax` cookie (CSRF token required for cookie-auth
  mutations) — or bearer refresh in memory if same-site cookie is impractical;
  decision pinned in LLD §5.2. **Default: cookie refresh for web, bearer for mobile, same rotation logic.**
- Logout revokes refresh family server-side; access tokens expire naturally
  (short TTL) — denylist in Redis for forced revocation (admin disable user).

### 8.2 Authorization

- RBAC via permission strings (e.g. `inspections:review`, `templates:publish`)
  mapped from roles in DB (`roles`, `permissions`, join table), checked by
  FastAPI dependencies on every route. Route table with required permissions: LLD §5.
- Object-level checks in the service layer (ownership, plant scope, state guards).
- Deny by default: a route without an explicit permission declaration fails CI
  (route-coverage test enumerates routes vs. permission registry).

### 8.3 Transport & API hardening

- TLS 1.2+ everywhere (Nginx); HSTS; HTTP→HTTPS redirect.
- **CORS**: explicit allowlist of web origins only (no `*` with credentials);
  mobile (non-browser) unaffected.
- **Rate limiting** (Redis token bucket, per user + per IP): login strict
  (e.g. 10/min/IP), general API generous (e.g. 300/min/user), upload-session
  creation moderate; `429` with `Retry-After`. Limits configurable via settings.
- Request size caps at Nginx + API (JSON body ≤ 1 MB; photos never transit API
  in primary flow). Timeouts on all outbound calls.
- Security headers: `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy`, CSP for web dashboard.
- Input validation: Pydantic schemas with strict types, length caps, enum
  checks; SQL only via SQLAlchemy parameterization; no string-built SQL.

### 8.4 Data protection

- QR payload: opaque UUID + version prefix + checksum; no PII, no machine
  metadata. Lost QR label leaks nothing; QR can be revoked/reissued
  (`machine_qr_codes.status`) without changing the machine.
- Photos/reports: private buckets, presigned URLs ≤ 15 min, issued post-authz,
  download events audited. EXIF stripped (worker re-encode for thumbnails;
  originals verified EXIF-free or stripped on ingest per setting).
- Upload validation: extension + magic-byte sniffing, size caps, image
  dimension caps (decompression-bomb guard), SHA-256 verification, quarantine
  bucket for failures, AV scan hook (ClamAV sidecar optional; interface present).
- Secrets: environment variables / Docker secrets only; never in repo, never in
  images; `.env.example` documents names with dummy values. DB/object-store
  credentials least-privilege per service (API vs worker vs backup).
- PII minimization: users have name/employee-id/role only; audit logs store
  actor id + action + entity, not payload dumps of sensitive fields.
- Existence-leak policy: unauthorized object access returns `404`.
- Audit logs are append-only (no update/delete API; DB role for API has
  `INSERT, SELECT` only on `audit_logs`).

### 8.5 Threat notes (abridged STRIDE)

| Threat | Mitigation |
|---|---|
| Stolen phone with drafts | Secure token storage, app PIN/biometric gate (configurable), remote session revoke, drafts contain no credentials |
| QR label copied to wrong machine | QR resolve shows machine name/area for visual confirm; submissions record machine + inspector + timestamp; anomaly report (same QR, impossible cadence) in report set |
| Inspector approves own work | Status engine + role separation; review requires QE/QM ≠ submitter (configurable four-eyes, default on) |
| Tampered client submits APPROVED | Server ignores client status; recalculates; contract tests |
| Replay of sync requests | Idempotency keys + request hash |
| Photo substitution after approval | Immutable submitted set + SHA-256 recorded at finalize + storage versioning |

---

## 9. Performance Design

### 9.1 Response-time budgets (server-side p95, plant LAN/WAN, excluding client network)

| API class | Examples | Budget (p95) | Notes |
|---|---|---|---|
| Auth | login, refresh | ≤ 300 ms | Argon2 cost tuned (~100 ms) |
| Point reads | machine QR validate, inspection detail | ≤ 150 ms | Indexed PK/unique lookups |
| List/search | inspections list, review queue | ≤ 300 ms | Paginated (default 25, max 100), indexed filters |
| Draft writes | create/update draft, checkpoint upsert | ≤ 250 ms | Single transaction, no N+1 |
| Submit + status calc | submit inspection | ≤ 500 ms | Pure computation + bounded writes |
| Dashboard aggregates | KPI cards, Pareto | ≤ 800 ms | Materialized/summary tables (§9.3) |
| Report request | create export | ≤ 200 ms | Async generation; download separate |
| Photo session/finalize | create upload, finalize | ≤ 300 ms | Bytes go direct to storage |
| Sync batch ack | per operation | ≤ 300 ms | Queue drains progressively |

Budgets are enforced by load-test smoke in CI (k6 or locust profile against
seeded dataset: 41 machines, 100k inspections) and alerting on p95 regression.

### 9.2 Pagination, filtering, sorting

- Cursor pagination for inspection/audit lists (stable under inserts);
  offset pagination acceptable for small master-data lists. Both specified in LLD §5.4.
- Filters map to indexed columns only; unindexed filter requests are rejected
  by design review, not silently table-scanned.
- `SELECT` column discipline: list endpoints return summary DTOs, never full
  aggregates with photos/checkpoints (detail endpoint for that).

### 9.3 Dashboard aggregation strategy

- **Do not** aggregate raw `inspections` on every dashboard hit at scale.
- Nightly + 5-min incremental **summary tables / materialized views**:
  `mv_daily_fpa_stats` (by date × area × machine × status),
  `mv_checkpoint_failures` (by date × checkpoint code × area) for Pareto,
  refreshed by worker (`REFRESH MATERIALIZED VIEW CONCURRENTLY`).
- "Today / live queue" widgets query indexed raw tables with tight predicates
  (partial indexes on open statuses) — small result sets, fast.
- Redis cache (TTL 60 s) in front of aggregate endpoints, keyed by
  filter hash + summary version; invalidated on refresh, not on every write.

### 9.4 Caching (only where justified)

| Cache | Where | TTL | Justification |
|---|---|---|---|
| Machine registry + template + grade refs | Mobile local store | Until next sync; stale-warn 24 h | Offline operation |
| Published template version | Redis + in-process | 5 min / version-keyed | Read on every draft create; immutable per version |
| Dashboard aggregates | Redis | 60 s | Expensive, staleness-tolerant |
| Permission map | In-process | 60 s, bust on role change | Checked per request |

No caching of inspection detail/status (correctness > speed; it's already fast).

### 9.5 Images

- Evidence: ≤1920 px long edge, JPEG q80, target ≤500 KB; thumbnail 320 px.
- Reference photos: ≤1600 px + 320 px thumb; cached on device.
- Web lists load thumbnails only; full image on demand via presigned URL.
- Storage estimate: 100 inspections/day × 4 photos × 0.4 MB ≈ 160 MB/day
  ≈ 58 GB/year ≈ 410 GB / 7 years — size object storage + backups accordingly;
  lifecycle tiering to colder storage after year 1 is a deployment option.

### 9.6 Database performance

- **N+1 avoidance**: repository methods declare eager-loading (`selectinload`)
  explicitly; SQLAlchemy query-count assertions in integration tests for list
  and detail endpoints; `lazy="raise"` on relationships to fail loudly in dev.
- **Connection pooling**: SQLAlchemy async pool (size 10, overflow 20 per API
  replica, `pool_pre_ping`, recycle 30 min); PgBouncer (transaction mode) when
  replicas × pool approaches Postgres `max_connections`. Workers use a
  separate smaller pool.
- Indexes justified per query pattern in LLD §4 (no speculative indexes).
- Statement timeout (API role: 10 s; worker/report role: 120 s) to bound blast radius.

### 9.7 Mobile performance

- Form rendering from template JSON; virtualized lists; image capture pipeline
  off the UI thread; sync engine yields to user interaction; cold start target
  ≤ 2.5 s on mid-range Android; APK/AAB size budget monitored in CI.

---

## 10. Deployment Topology

### 10.1 Docker Compose services

```mermaid
flowchart LR
    subgraph Host["Single Host (plant server / VM) — scale-out ready"]
        NG["nginx<br/>:443 TLS, static web"]
        API1["api<br/>FastAPI/Uvicorn"]
        WRK["worker<br/>Celery"]
        BEAT["beat<br/>Celery Beat"]
        PG[("postgres:16<br/>volume: pgdata")]
        RD[("redis:7<br/>volume: redisdata")]
        MINIO[("minio<br/>volume: objdata")]
        BKP["backup<br/>pg_dump + restic/rclone"]
    end
    NG --> API1
    API1 --> PG
    API1 --> RD
    API1 --> MINIO
    WRK --> PG
    WRK --> RD
    WRK --> MINIO
    BEAT --> RD
    BKP --> PG
    BKP --> MINIO
```

| Service | Image basis | Replicas (v1) | Health check | Notes |
|---|---|---|---|---|
| `nginx` | nginx:alpine + web build | 1 | `GET /healthz` | TLS certs via mounted volume / ACME where internet-facing |
| `api` | python:3.12-slim, uvicorn | 1–2 | `GET /api/v1/health` (liveness) + `/ready` (DB/Redis/storage) | Stateless; scale by replicas |
| `worker` | same image as api, celery entrypoint | 1 (queues: reports, notify, images, default) | celery ping / heartbeat file | Scale per queue if needed |
| `beat` | same image | **exactly 1** | process check | Singleton; never scale |
| `postgres` | postgres:16 | 1 | `pg_isready` | Named volume; WAL archiving optional for PITR |
| `redis` | redis:7 | 1 | `PING` | AOF persistence; broker + cache (separate DB indexes) |
| `minio` | minio/minio | 1 | `/minio/health/live` | Replaceable by S3 via env only |
| `backup` | postgres client + restic | 1 (cron) | last-success metric/log | §12 |

Environments: `dev` (Compose with hot reload, seeded demo data), `staging`
(prod-like, sandbox push), `prod`. Same images promoted across environments;
only env config differs.

### 10.2 Configuration (environment)

All config via environment variables, validated at startup (Pydantic Settings,
fail-fast on missing/invalid). Groups: `APP_*` (env, timezone `Asia/Kolkata`,
log level), `DATABASE_URL`, `REDIS_URL`, `OBJECT_STORAGE_*` (endpoint, keys,
buckets), `JWT_*` (secret/key paths, TTLs), `CORS_ALLOWED_ORIGINS`,
`RATE_LIMIT_*`, `PUSH_PROVIDER=sandbox|fcm`, `RETENTION_*`, `BACKUP_*`.
No secrets in git; `.env.example` is the documented template; prod secrets via
Docker secrets or host env file with `0600` permissions.

### 10.3 CI/CD

```text
Push / PR → GitHub Actions:
  backend: ruff + mypy + pytest (unit + integration on Postgres service container)
           + Alembic migration check (upgrade head on empty DB, autogenerate-drift check)
  mobile:  tsc + eslint + jest (sync engine, form logic) + Expo prebuild sanity
  web:     tsc + eslint + vitest + vite build
  contract: OpenAPI snapshot diff → generated client types must match
  images:  build api/worker/web images, tag with git SHA, push to registry
Merge to main → deploy staging (compose pull + up, migrations job first)
Release tag → manual approval → deploy prod (migrations → api → worker → web)
              → smoke tests (health, login, QR validate, draft create)
              → rollback = previous image tag (migrations must be backward-compatible
                 one release: expand → migrate → contract pattern)
```

Migrations run as a one-off job before new API replicas serve traffic; never
auto-migrate concurrently from multiple replicas.

### 10.4 Health, readiness, graceful shutdown

- `/health` liveness (process up), `/ready` readiness (DB, Redis, storage
  reachable; migrations at head). Nginx/Compose use readiness for traffic.
- SIGTERM → stop accepting, drain in-flight (≤30 s), close pools. Workers
  finish current task or rely on idempotent redelivery (`acks_late`).

---

## 11. Scalability and Reliability

**Expected load (v1 plant):** ≤ 100 concurrent users, ≤ ~500 inspections/day,
≤ 50k API requests/day. Single host handles this with large headroom; design
avoids painting into corners:

| Dimension | v1 | Scale-out path |
|---|---|---|
| API | 1–2 replicas | Stateless → N replicas behind Nginx/LB |
| Workers | 1, multi-queue | Split queues (reports vs notify vs images), add replicas |
| DB | Single Postgres | Read replica for reports/dashboards; PgBouncer; partition `inspections`/`audit_logs` by month if > ~10M rows |
| Storage | MinIO single | MinIO distributed / S3; CDN for reference photos if multi-plant |
| Cache | Single Redis | Redis Sentinel/Cluster; cache is disposable by design |

**Reliability targets:** API availability 99.5% during production hours;
**zero data loss for submitted inspections** (transactional writes + backups);
draft loss bounded to device-local unsynced data (mitigated by autosave +
sync prompts). RPO ≤ 24 h via nightly backup (≤ 1 h with WAL archiving if
enabled), RTO ≤ 4 h on replacement host from backups + Compose.

**Failure behaviour:** Redis down → API degrades (rate-limit fail-open with
log, report/notification enqueue retries via outbox-style `report_exports` /
`notifications` rows already persisted — workers reconcile pending rows on
recovery, so enqueue loss ≠ work loss). Storage down → capture continues
offline-queued; submissions needing photo finalize wait. DB down → API
readiness fails, mobile queues everything; no partial writes (transactions).

---

## 12. Backup, Restore, Retention

| Asset | Backup | Frequency | Retention |
|---|---|---|---|
| PostgreSQL | `pg_dump` (custom format) + optional WAL archive | Nightly (+ continuous WAL if enabled) | Daily 14, weekly 8, monthly 12; yearly archive per 7-yr policy |
| Object storage | Bucket replication / `restic` snapshot of volume, or S3 versioning + cross-region replication | Nightly snapshot | Mirrors DB policy; photos 7 years |
| Config/secrets | Encrypted backup of env/secret store (separate from data backups) | On change | — |
| Audit logs | Part of DB backup + monthly export to WORM/object-lock storage | Monthly | **7 years** |

- Backups encrypted at rest, stored off-host (different failure domain),
  checksum-verified; **restore is rehearsed quarterly** into staging with a
  timed runbook — an untested backup is treated as no backup.
- **Retention (7-year target):** inspections, checkpoint results, barcodes,
  photos, reviews, revisions, audit logs retained ≥ 7 years from inspection
  date (configurable `RETENTION_YEARS`, default 7). Purge only via worker job
  with QM-approved policy, dry-run report first, legal-hold flag per inspection
  blocks purge. Report files: 90 days (regenerable). Refresh/idempotency
  tokens: days. Notifications: 1 year read / 2 years unread (configurable).
- Deletion of master data is soft-delete (history references survive);
  user deactivation, never hard delete, once they have activity.

---

## 13. Observability

- **Structured logs**: JSON lines (timestamp UTC, level, service, `request_id`
  / `correlation_id`, user id, route, status, duration ms, error code). No
  passwords/tokens/photo bytes in logs. Correlation id propagates
  API → worker tasks → notifications. Log aggregation: host files + rotation
  v1; Loki/ELK-ready format.
- **Metrics**: Prometheus exposition from API/workers (request rate/latency/
  errors by route, queue depth, task duration/failures, sync conflicts,
  status-calculation outcomes, upload failures). Grafana dashboards optional
  sidecar; alert rules: readiness down > 2 min, 5xx > 1% / 5 min, queue
  oldest-age > 10 min, backup missed, disk > 80%.
- **Tracing**: OpenTelemetry instrumentation hooks (FastAPI + SQLAlchemy),
  exporter off by default in v1, enable per environment.
- **Health endpoints** as §10.4; **audit trail** is a product feature (§8.4),
  distinct from operational logs.
- **Client diagnostics**: mobile sync screen (queue depth, last error, app
  version), server `device_sync_records`; crash reporting hook (Sentry-ready,
  DSN via env, off by default).

---

## 14. Reports (10 types)

Generated asynchronously (Excel + PDF from the same query layer), stored in
`fpa-reports`, download audited, parameters + requester recorded in
`report_exports`:

| # | Report | Primary user |
|---|---|---|
| R1 | Daily FPA Summary (by area/machine/status) | QM |
| R2 | Inspection Register (filterable line listing) | QE/QM |
| R3 | Rejection Analysis (Pareto by checkpoint/area/machine) | QM |
| R4 | Machine-wise FPA History | QE/QM |
| R5 | Part-wise FPA History (incl. revision) | QE/QM |
| R6 | Inspector Activity & Performance | QM |
| R7 | Pending / Aging (PENDING, UNDER_REVIEW queues) | QE/QM |
| R8 | Barcode Traceability (internal/external/bin-card lookup) | QE/QM |
| R9 | Surface Grade Distribution (A/B/C by area/part/period) | QM |
| R10 | Audit Trail Extract (by actor/entity/period) | QM/Admin |

Exact columns/filters per report are defined in LLD §9. Report queries run
against summary tables where possible; heavy exports use the worker DB role
with its longer statement timeout.

---

## 15. Key Decisions and Open Items

### 15.1 Decisions taken in this design

| # | Decision | Why |
|---|---|---|
| D1 | Backend-only status calculation; conservative defaults until rules configured | Prevents tampered-client approvals; never auto-approve on unknown rules |
| D2 | Template/checkpoint versioning + per-inspection snapshot | History must remain explainable after config changes |
| D3 | Opaque QR payload, server resolution, revocable QR codes | No sensitive data on labels; label loss is a non-event |
| D4 | Client UUIDs + idempotency keys + optimistic locking | Safe offline retries; conflicts surfaced, never silent |
| D5 | Direct-to-object-storage multipart photo upload | API stays light; resumable on flaky floor Wi-Fi |
| D6 | In-app notifications as DB truth; push as sandbox adapter | Reliability now, real FCM later without redesign |
| D7 | Admin ≠ quality approver (separation of duties) | Audit credibility |
| D8 | Materialized summaries for dashboards | Predictable p95 as history grows to 7 years |
| D9 | Single-host Compose v1, documented scale-out | Plant-operable, zero-budget-friendly, no premature k8s |
| D10 | SQLite only for local tests; Postgres-compatible schema | Fast local loop without prod surprises |

### 15.2 Open items requiring Quality/Client input (blockers for content, not for build)

1. Real names, types, limits, and required flags for `CP-01…CP-20`, and which
   checkpoints apply to which areas/parts.
2. Grade A/B/C decision rules (what grade outcomes approve/reject/review) and
   reference photo set per part/area.
3. Barcode formats/patterns for internal, external, bin-card (length, prefix,
   check digit) — validation is pattern-configurable until then.
4. Four-eyes rule confirmation (reviewer ≠ submitter), escalation SLAs for
   UNDER_REVIEW aging, notification recipient matrix sign-off.
5. Retention/legal-hold confirmation (7-year target assumed), backup off-site location.
6. Push provider decision for production (FCM project ownership).
7. Part master source (manual entry v1 vs future ERP import) and part-revision workflow owner.

Until items 1–3 land, the system ships with placeholders, pattern validation
disabled-but-configurable, and manual-review defaults — fully functional,
deliberately un-opinionated about quality rules it has not been given.

---

## 16. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Checkpoint/grade rules arrive late or change often | Rework | Config + versioning absorbs change; no code path depends on specific checkpoints |
| Shop-floor Wi-Fi dead zones | Sync delays | Offline-first design; queue visibility; supervisor sync dashboard |
| Device loss with unsynced drafts | Draft loss | Autosave, sync prompts, server draft mirroring when online, device management policy |
| Photo storage growth over 7 years | Cost/disk | Compression targets, lifecycle tiering, capacity alerting (§9.5 estimate) |
| Single-host failure | Downtime | Backups + rehearsed restore + Compose portability; scale-out path documented |
| Rule misconfiguration auto-approves | Quality escape | Publish requires QM; rule changes audited + versioned; conservative defaults; four-eyes |

---

## 17. Phase Plan (proper phases, entry/exit criteria, evidence)

Build order is core-first: each phase has a clear scope, entry criteria that
must hold before starting, exit criteria that must be demonstrably true before
the next phase starts, and named evidence. No phase is "done" on assertion —
evidence artifacts (test output, screenshots/recordings, seeded counts,
EXPLAIN plans, report files) are attached to the phase checkpoint.
Advance/team-improvement features (LLD §11) are phase-gated to P4/P5 and must
never block or dilute core phases. No paid services and no production
deployment in any phase without Ajju's explicit approval.

| Phase | Scope (in) | Explicitly out | Entry criteria | Exit criteria | Evidence |
|---|---|---|---|---|---|
| **P0 — Foundation** | Monorepo scaffold (backend/mobile/web/infra per LLD §1), Docker Compose dev stack, CI skeleton, env config, health endpoints, Alembic baseline, seed framework | Any business feature | HLD/LLD approved by Ajju | `docker compose up` brings up api/worker/postgres/redis/minio/nginx healthy; CI green on empty skeleton; migrations upgrade head on empty DB | Compose ps/health output, CI run link, migration log |
| **P1 — Identity & Master Data** | Users/roles/permissions (4 roles, backend-enforced), JWT + refresh rotation, production areas (3), machines (41 DB-driven), QR issue/revoke/validate + label print (A10), parts/revisions, settings, audit writer | Inspections, templates content | P0 exit; machine codes/names supplied or placeholders agreed | Authz matrix tests pass (role × endpoint); QR payload opaque + revoked QR rejected; seed counts verified: areas=3, machines=41 (29/7/5); refresh-reuse revokes family | Test report, seed count query output, QR label PDF sample, audit rows for master-data changes |
| **P2 — Templates & Grades** | Inspection templates + versions (draft/publish/retire), 20 checkpoint placeholders CP-01…CP-20 (disabled, configurable), checkpoint-area mappings, Grade A/B/C + reference photos, rule_set JSONB with manual-review defaults | Real checkpoint names/limits or grade rules (Quality-supplied later, config-only) | P1 exit | Publish flow enforces one published version/template; placeholder checkpoints render in form preview; editing published version impossible (new draft required); defaults never auto-approve (unit test) | Template publish demo recording, status-engine default-policy tests, version-history screenshots |
| **P3 — Core Inspection Flow (online)** | Draft create/edit, dynamic checkpoint form, 3 barcodes + validation/duplicate warning (A5), grade select with references, photo upload (presigned multipart, finalize/quarantine), submit + backend status engine + state machine, QE review routing, revisions, four-eyes (A13), in-app notifications + push sandbox, inspection register/detail (web+mobile) | Offline sync, reports, analytics | P2 exit | End-to-end: QR scan → draft → submit → UNDER_REVIEW (default) → QE approve/reject/revision → CLOSED; NG path verified with test-configured rules; submitted record immutable; idempotent submit replay safe; object-level authz 404 tests pass | E2E test report, screen recordings (mobile+web), status reason-code samples, audit trail extract for one full lifecycle |
| **P4 — Offline & Floor Hardening** | Mobile SQLite drafts + autosave, sync queue + idempotency + conflict resolution UI, reference-data delta sync + stale warning (A12), resumable photo upload across restarts, guided photo capture (A8), smart defaults (A4), review claim/SLA escalation (A9), sync health screens (A11) | Analytics, language pack | P3 exit | Full inspection completed in airplane mode → syncs correctly on reconnect; kill-app mid-upload resumes; two-device conflict surfaces resolution UI, no silent overwrite; queue survives restart | Airplane-mode test recording, conflict-resolution recording, sync session records, device test matrix |
| **P5 — Reports, Dashboard, Analytics** | R1–R10 Excel/PDF async generation, dashboard KPIs + NG Pareto (A7) on materialized views, machine health trends + repeat-NG alerts (A6), anomaly flags (A14), Hindi/Hinglish labels toggle (A15), audit viewer | AI detection, ERP, paid services | P4 exit; report column sign-off from QM (or defaults accepted) | All 10 reports generate in both formats from seeded realistic data; dashboard p95 ≤ 800 ms (HLD §9.1) with EXPLAIN evidence; report download audited + presigned expiry verified | Sample report files (10×2), k6/load output, EXPLAIN plans in `docs/perf/`, dashboard screenshots |
| **P6 — Hardening & Release Readiness** | Security pass (OWASP checklist, upload validation, rate limits, secrets review), performance pass vs budgets, backup + restore rehearsal, retention job dry-run, accessibility/glove-usability check, docs/runbooks, Android release build (internal track) | Production deployment, Play Store public release, real push credentials — each needs Ajju approval separately | P5 exit | Restore from backup into clean staging timed within RTO; security checklist signed; p95 budgets met; retention dry-run report correct; release build installs + smoke flow passes | Restore rehearsal log, security checklist, perf report, signed APK/AAB artifact + smoke recording |

**Phase rules**

1. A phase starts only when the previous phase's exit evidence is reviewed;
   scope creep goes to the next phase or LLD §11 backlog, never silently in.
2. Quality-supplied content (checkpoint definitions, grade rules, barcode
   patterns) can land in any phase as configuration — it never requires a
   code phase of its own, by design (P2).
3. Team improvements (A4–A15) are droppable without harming core: if time
   compresses, P4/P5 improvements defer, core exit criteria do not.
4. Honest status vocabulary per phase: Implemented / Tested / Verified /
   Partial / Blocked — a phase with failing exit criteria is Partial/Blocked,
   never reported complete.

---

## 18. Design Depth Summary (frontend / backend / API / database / business logic)

Full detail lives in the LLD; this section records the HLD-level commitments
so reviewers can verify coverage without opening the LLD.

### 18.1 Frontend design (LLD §2)

- **Screens/navigation**: mobile tab + modal-stack design (Home/Scan/Form,
  Drafts, Review for QE/QM, Notifications, More); web pages for dashboard,
  register, review, machines/QR labels, parts, templates, grades, users,
  reports, audit, settings. Deep links from notifications; role-filtered UI,
  backend-enforced security.
- **State management**: TanStack Query for server state, Zustand for
  session/UI, SQLite as offline draft source of truth, React Hook Form + Zod
  on web; generated TS clients from OpenAPI (contract-first, CI drift check).
- **Offline architecture**: autosaving SQLite drafts, ordered sync queue with
  idempotency keys + backoff + conflict parking, reference-data cache
  (machines/templates/grade refs) with stale warning, photo pipeline with
  local compression/hash and resumable upload.
- **Frontend optimization**: FlashList/virtualized tables, memoized rows,
  collapsible form sections (20 checkpoints never all mounted), thumbnail-first
  images with disk cache, route code-splitting, bundle budgets in CI
  (web initial ≤ 300 KB gzip), skeleton/optimistic states.

### 18.2 Backend design (LLD §1)

- **Modules/layers**: routes (thin, permission-declared) → services
  (transactions, object authz, state transitions, audit+notifications) →
  repositories (queries, explicit eager loading) → models; pure status engine
  isolated and fully unit-tested; workers for reports/notifications/images/
  aggregates/retention.
- **Backend optimization**: async FastAPI/SQLAlchemy throughout, cursor
  pagination, Redis caching only where justified (immutable template versions,
  60 s dashboard aggregates, permission map — never inspection status),
  queue-separated background jobs with idempotent tasks, tuned connection
  pools + statement timeouts, N+1 banned by `lazy="raise"` + query-count tests.

### 18.3 API design (LLD §5)

- Versioned `/api/v1`, additive evolution, OpenAPI as contract; route table
  with per-endpoint permissions for every module; JSON schema examples for
  login, QR validate, draft create, submit, review; single error envelope
  with stable codes (`VALIDATION_ERROR`, `CONFLICT`, `INVALID_STATE_TRANSITION`,
  `INCOMPLETE_INSPECTION`, `IDEMPOTENCY_KEY_REUSE`, `RATE_LIMITED`, …);
  cursor/offset pagination, whitelisted filters/sorts, optimistic locking via
  `expected_version`, `Idempotency-Key` on mutations.

### 18.4 Database design (LLD §3–§4, §10)

- Full table-by-table schema (users, roles, permissions, areas, machines,
  QR codes, parts/revisions, templates/versions, checkpoints/versions/area
  mappings, inspections, checkpoint results with snapshots, barcodes, photos,
  grades, reference photos, reviews, revisions, notifications, audit logs,
  report exports, device sync records, settings, refresh tokens, idempotency
  keys) with types, FKs, unique/partial constraints, and indexes each justified
  by a named query pattern.
- **SQL optimization**: EXPLAIN (ANALYZE, BUFFERS)-driven index decisions on
  seeded realistic volumes, query-pattern catalogue Q1–Q14, banned
  anti-patterns (offset pagination on big tables, functions on indexed
  columns, N+1, `SELECT *` lists).
- **Database optimization**: composite/partial/covering indexing strategy,
  materialized-view aggregation for dashboards/Pareto with concurrent refresh,
  partition-ready hot tables, and 7-year archival/retention design (legal
  hold, dry-run + QM-approved purge, object-lock archive export, photo
  lifecycle tiering).

### 18.5 Business logic (LLD §6–§9)

- **Status calculation**: pure backend engine over checkpoint verdicts, NG
  policy, grade policy, barcode policy — all Quality-configured in versioned
  `rule_set`; conservative manual-review defaults; reason codes + inputs hash
  stored for reproducibility. Pseudocode in LLD §7.3.
- **NG rules**: per-checkpoint verdict evaluation (pass/fail values, numeric
  limits, select NG values) exactly as configured; disabled/unconfigured
  checkpoints can never auto-approve.
- **Review routing**: REJECTED/UNDER_REVIEW → QE pool notification, aging SLA
  escalation to QM, four-eyes guard, reason-required overrides.
- **Revisions**: submitted records immutable; corrections are new linked
  revision records through the full cycle.
- **Idempotency**: client UUIDs + `Idempotency-Key` with stored-response
  replay + optimistic locking + conflict UI — safe offline retries, no silent
  overwrites.
- **State machines**: inspection lifecycle (DRAFT→PENDING→SUBMITTED→
  APPROVED/REJECTED/UNDER_REVIEW→CLOSED) with transition guards, plus mobile
  draft/sync lifecycle; sequence diagrams for QR→inspection, submit+calc,
  rejection→review, offline sync (LLD §6–§7).

### 18.6 Advance additions and traceability

Improvements beyond the stated requirements are welcome but labelled.
Full table with phases in LLD §11. Summary: **Ajju requirements** = core
system (41 machines/QR, 20 checkpoints, 3 barcodes, grades, statuses, roles,
offline, reports, audit, 7-year retention) + phase-wise build with evidence +
frontend/backend/API/DB optimization depth. **Team improvements** = smart
defaults, duplicate-barcode warnings, machine health trends, NG Pareto
analytics, guided photo capture, review claim/SLA, QR label printing, sync
health screens, delta reference sync, four-eyes guard, anomaly flags,
Hindi/Hinglish labels. None invent quality rules, none need paid services,
none deploy to production, and each is droppable without breaking core.

## 19. Reconciliation with Ajju's HLD specification (2026-12-26)

Gap-check against the complete HLD spec Ajju supplied. Already present before
this section: overall architecture + diagram (§3), domain model (§4), roles/
RBAC (§5), offline sync (§6), status calculation (§7), security design +
STRIDE (§8, plus docs/SECURITY.md threat model), performance (§9),
deployment Docker/CI-CD (§10), scalability/reliability (§11), backup/
retention 7y (§12), observability (§13), reports R1-R10 (§14), phases (§17),
frontend/backend/API/DB/business-logic depth (§18 + LLD). Added by this
section: 15-module responsibility map, DB logical groups, environment
separation, and the missing diagrams (mermaid). No conflicts found; where
implementation deviated, ADR-018..022 in docs/RESEARCH-AND-ADR.md decide.

### 19.1 Fifteen modules — responsibility → implementation
| # | Module | Implementation |
|---|---|---|
| 1 | Authentication | routers_auth.py: Argon2id, JWT 15m, refresh rotation/reuse-revoke, lockout |
| 2 | User Management | /users CRUD, roles assign, deactivate (Admin) |
| 3 | Machine Management (41) | /machines, seed 29/7/5, soft delete |
| 4 | QR Management | machine_qr_codes, opaque payload+checksum, replace/revoke/label PDF |
| 5 | Part Management | /parts + revisions, current-revision handling |
| 6 | Checkpoint Engine (20) | templates/versions/checkpoint_versions, placeholders QE-configurable |
| 7 | Barcode Engine (3) | inspection_barcodes, normalization, duplicate warning, manual+reason |
| 8 | Photo Management | inspection_photos + reference_photos, magic-byte, quarantine, authorized download |
| 9 | Inspection Engine | draft/submit, backend status engine (services.calculate_status) |
| 10 | Quality Review | reviews queue, four-eyes, revision flow, close |
| 11 | Dashboard | summary/Pareto/aging aggregates |
| 12 | Reporting | R1-R10 Excel (openpyxl) / PDF (reportlab), formula-injection guard |
| 13 | Notification | in-app + dedupe, push sandbox (no paid service) |
| 14 | Audit Engine | append-only + SHA-256 hash chain |
| 15 | Offline Sync | client UUID + Idempotency-Key, reference-data, sync sessions, mobile outbox |

### 19.2 Database logical groups
Identity (users/roles/permissions/user_roles/role_permissions/refresh_tokens),
Production (production_areas/machines/machine_qr_codes), Product
(parts/part_revisions), Configuration (inspection_templates/versions,
checkpoints/checkpoint_versions/area mappings, surface_grades,
reference_photos, application_settings), Inspection (inspections,
inspection_checkpoints snapshots), Traceability (inspection_barcodes),
Evidence (inspection_photos), Quality (quality_reviews,
inspection_revisions), Operations (notifications, report_exports,
device_sync_records, push_devices, idempotency_keys), Governance
(audit_logs). Relationships: area→machines, machine→inspections,
inspection→checkpoint results / 3 barcodes / photos / revisions / reviews.
Full ERD: LLD §4.6.

### 19.3 Environments
dev (local SQLite, demo seed) → testing (CI, ephemeral DB) → staging/UAT
(Postgres, seeded test users, no production data) → production (Postgres,
private storage, TLS reverse proxy, backups). Production data never used in
dev/tests. Production launch only with Ajju's explicit approval (Phase 15).

### 19.4 Diagrams (mermaid)
System context:
```mermaid
flowchart LR
  I[Inspector] --> M[Mobile App]
  QE[Quality Engineer] --> W[Web Portal]
  QM[Quality Manager] --> W
  A[Administrator] --> W
  M --> API[FastAPI]
  W --> API
  API --> DB[(PostgreSQL)]
  API --> FS[(Private File Storage)]
  API --> BG[Background: notifications/reports/sync/backup]
```
Application components:
```mermaid
flowchart TB
  subgraph Mobile
    NAV[Navigation] --> SCR[Screens: auth/home/qr/barcode/checkpoints/camera/history]
    SCR --> OUT[Offline Outbox] --> SYNC[Sync Engine]
    SCR --> SEC[SecureStore tokens]
  end
  subgraph Backend
    R[Routers] --> S[Services: status engine, barcode, audit, notify]
    S --> ORM[SQLAlchemy models] --> PG[(PostgreSQL)]
    S --> ST[Storage]
  end
  Mobile -->|HTTPS REST /api/v1| R
```
Inspection sequence:
```mermaid
sequenceDiagram
  actor I as Inspector
  participant API
  participant ENG as Status Engine
  actor QE as Quality Engineer
  I->>API: login, scan machine QR (validate)
  I->>API: create draft (part), PUT 3 barcodes, checkpoints, grade, photos
  I->>API: submit + Idempotency-Key
  API->>ENG: calculate(results, barcodes, grade, rule_set)
  ENG-->>API: APPROVED / REJECTED / UNDER_REVIEW + reasons
  API-->>I: status + reference number
  API->>QE: notification if REJECTED/UNDER_REVIEW
  QE->>API: review approve/reject/revision
```
State machine:
```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> PENDING: submit gate
  PENDING --> SUBMITTED: validation ok
  SUBMITTED --> APPROVED: rules pass
  SUBMITTED --> REJECTED: NG rule
  SUBMITTED --> UNDER_REVIEW: manual/unconfigured
  REJECTED --> UNDER_REVIEW: QE pickup
  UNDER_REVIEW --> APPROVED: QE approve
  UNDER_REVIEW --> REJECTED: QE confirm
  APPROVED --> CLOSED
  REJECTED --> CLOSED
  REJECTED --> DRAFT: revision (new record, original preserved)
  UNDER_REVIEW --> DRAFT: revision (new record)
```
QR flow:
```mermaid
flowchart LR
  SCAN[Scan FPA1:uuid:checksum] --> VAL{Checksum + ACTIVE?}
  VAL -->|no| ERR[422/404 clear error]
  VAL -->|yes| MACH[Machine + area + template + last FPA] --> START[Start inspection]
```
Barcode flow:
```mermaid
flowchart LR
  B1[Internal] --> B2[External] --> B3[Bin Card] --> NORM[Normalize + format check]
  NORM --> DUP{Duplicate elsewhere?}
  DUP -->|yes| WARN[DUPLICATE_WARNING + policy]
  DUP -->|no| OK[VALID, traceability stored]
```
Photo upload flow:
```mermaid
sequenceDiagram
  participant App
  participant API
  participant FS as Storage
  App->>API: POST /inspections/{id}/photos (session)
  App->>API: POST /photos/{id}/upload (multipart)
  API->>API: type + magic bytes + size check
  API->>FS: store under server-generated key
  API-->>App: READY + sha256 (or QUARANTINED)
```
Offline sync flow:
```mermaid
flowchart LR
  DRAFT[Local draft + photos] --> OUTBOX[Outbox queue]
  OUTBOX -->|online| PUSH[Create/PUT/submit with Idempotency-Key]
  PUSH -->|409| CONFLICT[Conflict UI: reload/merge]
  PUSH -->|ok| SYNCED[Server status shown]
  OUTBOX -->|offline| WAIT[Queued badge, never shown approved]
```
Auth flow:
```mermaid
sequenceDiagram
  actor U as User
  participant API
  U->>API: login (Argon2id verify, lockout, rate limit)
  API-->>U: access JWT 15m + rotating refresh
  U->>API: refresh (old token rotated)
  Note over API: reuse of rotated token revokes family + audit
```
Notification flow:
```mermaid
flowchart LR
  EVT[Submit/Review/Report event] --> N[Notification row + dedupe_key]
  N --> INAPP[In-app inbox + unread badge]
  N --> PUSH[Push sandbox dispatch]
```
Reporting flow:
```mermaid
flowchart LR
  REQ[POST /reports/exports R1-R10] --> GEN[Query + Excel/PDF render]
  GEN --> STORE[Private storage + expiry]
  STORE --> DL[Owner-only download, audited]
```
Deployment / network-security:
```mermaid
flowchart TB
  AND[Android App] -->|HTTPS| RP[Reverse Proxy TLS]
  WEB[Web Portal] -->|HTTPS| RP
  RP --> API[FastAPI container]
  API --> PG[(PostgreSQL private network)]
  API --> OBJ[(Private object/file storage)]
  API --> WRK[Worker: notifications/reports/backup]
  WRK --> BKP[(Encrypted off-host backups)]
```
Backup/DR:
```mermaid
flowchart LR
  PG[(PostgreSQL)] -->|nightly pg_dump| BKP[Encrypted backup off-host]
  FS[(Photo storage)] -->|snapshot| BKP
  BKP -->|quarterly rehearsal| RESTORE[Restore to staging, verify counts]
```
Monitoring/logging:
```mermaid
flowchart LR
  API --> LOG[Structured logs + request_id]
  API --> HEALTH[/health /ready/]
  LOG --> ALERT[Alerts: 5xx, queue age, sync failures]
  HEALTH --> MON[Uptime monitoring]
```
API architecture: versioned `/api/v1`, module routers (auth, master,
inspections, platform), permission dependency per route, standard error
envelope, cursor/offset pagination, filtering whitelist, idempotency on
critical mutations, OpenAPI + contract meta-tests in CI (LLD §5).
Mobile architecture: feature screens + services/api + offline outbox +
SecureStore + TanStack Query/Zustand (LLD §2). Backend architecture:
routers → services (business rules) → models; schemas whitelists;
permissions registry (LLD §1). ERD: LLD §4.6.

### 19.5 Concepts checklist
Scalability (stateless API, indexes, aggregation), availability (health/
ready, graceful errors), reliability (no lost records: idempotency, outbox,
immutable submitted), consistency (transactions, optimistic locking),
concurrency (version checks, 409), data integrity (FK/unique/check
constraints), versioning (template/checkpoint snapshots, API v1),
observability (request_id, audit, health), disaster recovery (backups +
rehearsal), offline architecture (§6), auditability (hash chain), RBAC
(backend-enforced), retention 7 years, API versioning. Development order
followed: HLD → LLD+ERD → migrations → FastAPI → mobile/web → barcode/QR/
camera → offline sync → review/reports → security/QA (42 tests) →
production readiness (Docker/CI; launch gated on Ajju approval).

---

## Addendum (2026-12-26): Advanced Quality Intelligence

Repeat-defect detection & alerts, machine health score, and automated
shift handover were integrated into the existing platform (not a separate
app). Full HLD/LLD for these modules: `docs/QUALITY-INTELLIGENCE.md`.
All thresholds/weights/bands/shift timings are versioned configuration
with clearly-marked DEMO/proposed defaults — not official factory limits
or certified predictive maintenance.
