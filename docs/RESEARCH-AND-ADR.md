# Digital FPA Inspection Management System — Research & Architecture Decision Records

> **Status:** Proposed (pending Ajju approval) · **Date:** 2026-12-26
> **Scope:** React Native + Expo + TypeScript mobile (Android-first), FastAPI + PostgreSQL + Alembic backend, React + TypeScript web dashboard, Docker/Compose, Excel/PDF reports, in-app + push notifications.
> **Domain facts assumed:** 41 machines, 20 checkpoints, 3 barcodes per inspection, photo evidence, 4 roles, backend-calculated status, full audit trail, 7-year retention.
> **Version policy:** Versions below are only stated where a cited source verified them. Everywhere else: **verify at install** (`npx expo install <pkg>` for Expo-matched versions; pin exact versions in lockfiles / `pyproject.toml` at scaffold time). Do not copy version numbers from tutorials.

---

## 1. Executive summary of decisions

| # | Area | Decision |
|---|------|----------|
| ADR-001 | Barcode/QR scanning | `expo-camera` `CameraView` (primary); VisionCamera only if field trials fail |
| ADR-002 | QR/barcode generation | `react-native-qrcode-svg` (+ `react-native-svg`) on mobile/web; server-side labels via ReportLab/qrcode — verify at install |
| ADR-003 | Offline storage | `expo-sqlite` for drafts/outbox + MMKV for KV/cache + SecureStore for tokens; **not** WatermelonDB v1 |
| ADR-004 | State / data fetching | TanStack Query v5 (server state) + Zustand (local UI state) — verify at install |
| ADR-005 | Navigation | Expo Router (file-based) |
| ADR-006 | Secure storage | `expo-secure-store` (Keychain/Keystore) for refresh token only |
| ADR-007 | Image capture/compression/upload | `expo-camera`/`expo-image-picker` + `expo-image-manipulator`; multipart upload, resumable-by-retry outbox |
| ADR-008 | Push notifications | `expo-notifications` + Expo Push Service → FCM V1 (Android); in-app notifications are source of truth |
| ADR-009 | Backend auth | PyJWT + `pwdlib[argon2]` (Argon2id), short access JWT + rotating refresh token (hashed, DB-stored) |
| ADR-010 | ORM / migrations | SQLAlchemy 2.x async + Alembic + asyncpg/psycopg — verify at install |
| ADR-011 | Background jobs | Start: FastAPI `BackgroundTasks`/in-process scheduler for trivial work; ARQ + Redis when reports/push need durability (Celery if team prefers) |
| ADR-012 | PDF generation | WeasyPrint (HTML/CSS templates) primary; ReportLab fallback for label/barcode-precision layouts |
| ADR-013 | Excel generation | `openpyxl` (read/write, templates) primary; XlsxWriter only for large write-only exports |
| ADR-014 | Object storage | S3-compatible abstraction; local Docker volume in dev/single-server v1, MinIO when multi-instance/presigned URLs needed |
| ADR-015 | Web dashboard | Vite + React + TS + TanStack Query/Table + Recharts v3 (verify at install) |
| ADR-016 | Testing | pytest + httpx (backend/contract), Jest + React Native Testing Library (mobile), Vitest + Testing Library (web), Playwright (web E2E), Maestro/Detox deferred |
| ADR-017 | CI/CD | GitHub Actions + Docker Compose deploy; EAS Build for Android dev/prod builds |

---

## 2. FPA / QMS domain research summary

### 2.1 What "first piece approval" means in practice
First Piece Approval / First Article Inspection (FAI) is the documented verification that the **first production piece** (made with production tooling, materials, machine, operator and process settings) meets every specified requirement **before** the batch/run is released. It is repeated at defined triggers: new part, design/process/tool/machine/material/operator change, long production lapse, or after a failed FPA and corrective action. Aerospace formalises this as AS9102 (Forms 1–3: part accountability, material/special-process accountability, characteristic accountability); automotive frames it inside IATF 16949 / AIAG core tools (APQP, PPAP, FMEA, MSA, SPC, control plan). Our system is a shop-floor FPA (per machine/shift/batch), not a full AS9102/PPAP submission — but auditors will judge it by the same principles: completeness, traceability, sign-off, and retention. Sources: [Plastics Infinity — APQP/PPAP/FAI/IATF approach](https://www.plasticsinfinity.com/quality), [JUDA quality process (IATF/AS9102/traceability)](https://judacnc.com/quality-process/), [SSG — first article & PPAP glossary](https://ssgmfg.com/quality).

### 2.2 Traceability expectations (design implications)
- Every inspection must link, immutably: **machine (41) → part/product → batch/lot → material lot (where applicable) → operator → inspector → approver → timestamp(s) → checkpoint results (20) → the 3 scanned barcodes → photo evidence → disposition (approved / rejected / conditional)**.
- Barcodes are the traceability keys, not decoration: store raw scanned value + symbology + which of the 3 slots it filled + server-side validation result (expected vs scanned). Never trust scanned payloads blindly — validate format/ownership server-side.
- Corrections must be **append-only**: an approved record is never edited in place; corrections create a superseding revision with reason, author, and link to the original. This is what makes the audit trail credible.
- Retention: 7 years stated requirement. Records + photos + audit log must survive app/backend upgrades; plan archival/export (PDF + Excel + photo bundle) and backup/restore drills. Retention/deletion must be policy-driven (legal hold overrides), never ad-hoc deletes.

### 2.3 Audit expectations
- **Who / what / when / old→new value** for every state change, login, approval, rejection, override, master-data change (machines, checkpoints, users, roles), report export, and failed authorisation attempt.
- **Segregation of duties across the 4 roles** (e.g. Operator / Inspector / Supervisor-Approver / Admin — exact names to confirm): the person who performs FPA should not be the sole approver of their own FPA where the process requires independent approval; enforce in backend, not just UI hiding.
- **Backend-calculated status**: overall PASS/FAIL/conditional is computed server-side from checkpoint rules (critical checkpoints fail-closed), never accepted from the client. Client may preview, server decides.
- Calibration/gauge references, checkpoint specification limits and units should be versioned master data: an inspection must snapshot the checkpoint definition version it was judged against, so a later spec change doesn't rewrite history.
- Time integrity: server timestamps (UTC stored, IST displayed), device clock recorded but never trusted for ordering; offline submissions carry both `captured_at` (device) and `received_at` (server) and are flagged if skew is excessive.

### 2.4 Process rules to confirm with Ajju / plant QA before build
1. Exact 4 roles and approval matrix (who can approve, reject, override, re-inspect).
2. The 20 checkpoints: type (OK/NG, numeric with limits, text), criticality, photo mandatory per checkpoint or per inspection?
3. The 3 barcodes: what each identifies (machine / part / batch?) and expected format/symbology (QR vs Code128 etc.).
4. Re-inspection / rejection flow: does a FAIL block production, require supervisor disposition, allow conditional approval?
5. FPA triggers & validity: per shift, per batch, per machine setup change? Expiry?
6. Sign-off: PIN, password re-entry, or just authenticated approval tap? (Affects e-signature design.)

---

## 3. ADR records

Format: **Context → Options considered → Decision → Consequences.**

### ADR-001 — Barcode / QR scanning library
- **Context:** Android-first Expo app; must scan QR + Code128 (and likely Code39/EAN) for the 3 barcodes, in factory lighting, possibly on low/mid-range Android devices; same camera also captures photo evidence.
- **Options:**
  1. **`expo-camera`** — `CameraView` + `onBarcodeScanned` + `barcodeScannerSettings.barcodeTypes` (e.g. `['qr','code128','code39','ean13']`). The old `expo-barcode-scanner` is deprecated/removed; scanning is built into `expo-camera`. Works in Expo Go for dev, dev/prod build for release; torch, permission hook (`useCameraPermissions`) included. [ShipNative 2026 scanner guide](https://www.shipnative.dev/blog/react-native-qr-code-scanner), [NeoReader RN scanner guide](https://neoreader.com/guides/react-native-and-flutter-barcode-scanner), [Expo camera guide 2026](https://reactnativerelay.com/article/react-native-camera-image-picker-barcode-scanner-expo-guide)
  2. **`react-native-vision-camera`** (Margelo) — most capable open-source option, ML Kit on Android; v5 is a Nitro-Modules rewrite and barcode scanning moved to a separate package `react-native-vision-camera-barcode-scanner`; v4 no longer actively maintained. More native complexity, frame processors, ROI/multi-code. Reported real-world weaknesses on scratched/blurry 1D codes, glare, low light on some Android devices. [VisionCamera v5 release](https://github.com/margelo/react-native-vision-camera/releases/tag/v5.0.0), [Scanbot open-source scanner comparison](https://scanbot.io/blog/popular-open-source-react-native-barcode-scanners/), [VisionCamera v5 guide 2026](https://allreactnative.com/react-native-vision-camera/)
  3. **Commercial SDKs** (Scanbot/Dynamsoft etc.) — best decode rates, paid licensing; unjustified for v1 budget.
  4. `react-native-camera` / `react-native-qrcode-scanner` — archived/unmaintained. **Rejected.**
- **Decision:** `expo-camera` primary, behind a thin internal `Scanner` component interface so VisionCamera can replace it without touching screens. Debounce `onBarcodeScanned` (fires continuously), disable after successful scan, torch toggle, manual-entry fallback (audited) for damaged labels.
- **Consequences:** Simplest Expo-native path, one camera library for scan + photo. Risk: decode performance on poor labels/devices — mitigate with a **field-trial gate**: test on the actual plant devices + actual printed labels (all 3 barcode types, worst lighting) before locking. If failure rate is unacceptable, swap in VisionCamera v5 + barcode-scanner package (verify versions at install) behind the same interface.

### ADR-002 — QR / barcode generation
- **Context:** App/dashboard may need to display QR codes (e.g. inspection reference, machine label reprint); server may generate printable labels/reports with QR/Code128.
- **Options:** `react-native-qrcode-svg` (draws via `react-native-svg`; widely used for QR display in RN/Expo — [NeoReader guide](https://neoreader.com/guides/react-native-and-flutter-barcode-scanner)); server-side Python `qrcode`/`python-barcode` (verify at install); ReportLab's built-in `reportlab.graphics.barcode` (Code128/QR/EAN) for PDFs ([ReportLab vs WeasyPrint](https://www.pdf4.dev/blog/reportlab-vs-weasyprint)).
- **Decision:** Mobile/web display: `react-native-qrcode-svg` + `react-native-svg` (verify at install). Server labels/PDF: ReportLab barcode graphics or `qrcode`/`python-barcode` (verify at install). Generated codes encode **opaque IDs/URLs only**, never sensitive data.
- **Consequences:** No native module beyond SVG. Label print quality (quiet zones, size, error-correction level M/Q) must be print-tested with ADR-001 scanner.

### ADR-003 — Offline storage (drafts + sync)
- **Context:** Factory connectivity is unreliable. Inspectors must create/complete FPA drafts offline (20 checkpoints + photos), then sync. Data is relational (inspection → checkpoints → photos → outbox) and must never be silently lost.
- **Options:**
  1. **`expo-sqlite`** — full relational SQLite in Expo SDK, sync+async APIs, transactions, indexes; manual sync logic. [Storage comparison 2026](https://arbabnaseer.com/articles/react-native-local-storage-comparison/), [Offline storage guide 2026](https://dev.to/hugo_rus_630dd942fcf7cc62/the-complete-guide-to-offline-storage-in-react-native-2026-2bb8)
  2. **WatermelonDB** — reactive ORM on SQLite with sync protocol; powerful for tens of thousands of records/two-way sync, but adds model/decorator/sync-protocol complexity and its sync assumes a compatible backend protocol.
  3. **MMKV** (`react-native-mmkv`) — synchronous, very fast KV store (Tencent MMKV via JSI/Nitro), optional encryption; ideal for settings/cache, wrong shape for relational drafts. One Oct-2026 source listed `react-native-mmkv` 4.3.2 / AsyncStorage 3.1.1 — **verify at install**. [Storage comparison 2026](https://arbabnaseer.com/articles/react-native-local-storage-comparison/)
  4. **AsyncStorage** — async KV, unencrypted, size/perf limits; fine for small prefs, not drafts/photos metadata. Also the standard persister backend for TanStack Query cache.
  5. Realm/RxDB — Realm Atlas Device Sync ended Sep 2025; RxDB adds another paradigm. **Rejected for v1.**
- **Decision:** **Three-store split** (the common production pattern): `expo-sqlite` = drafts, checkpoint answers, photo metadata, **sync outbox** (idempotency key per mutation); MMKV = settings, master-data cache (machines/checkpoints), TanStack Query persister; SecureStore = tokens only (ADR-006). Photos stored as files (`expo-file-system`), referenced from SQLite — never base64 in DB. Sync = explicit outbox worker (push mutations in order, pull master data + assigned inspections), server is source of truth, conflicts resolved server-side with client-visible status (never silent overwrite of an approved record).
- **Consequences:** We own sync logic (must test airplane-mode, kill-app-mid-sync, duplicate-submit). Avoids WatermelonDB lock-in/complexity for a bounded dataset (41 machines, 20 checkpoints). MMKV is a native module → dev build required (already required for camera/push).

### ADR-004 — State management / data fetching
- **Context:** Server state (inspections, machines, notifications) with caching, offline pause/resume; small amount of local UI/session state.
- **Options:** TanStack Query v5; Redux Toolkit + RTK Query; SWR; plain fetch + Context.
- **Decision:** **TanStack Query v5** (`@tanstack/react-query`, verify at install) for all server state on mobile **and** web (shared mental model/hooks patterns). Wire `onlineManager` to NetInfo and `focusManager` to `AppState`; persist query cache (MMKV/AsyncStorage persister, `@tanstack/react-query-persist-client`) with deliberate `staleTime`/`gcTime`; mutations that must never be lost go through the SQLite outbox (ADR-003), not only paused mutations. **Zustand** (verify at install) for ephemeral client state (session, scanner state, form wizard) — small, no boilerplate. [TanStack Query RN caching/offline guide](https://bhuwas.com/blog/tanstack-query-react-native), [TanStack Query + MMKV offline-first](https://drcodes.com/index.php/posts/build-offline-first-react-native-apps-tanstack-query-mmkv)
- **Consequences:** One data-fetching idiom across mobile/web; cache persistence gives instant startup offline. Must exclude sensitive queries from persistence and set `maxAge` deliberately.

### ADR-005 — Navigation
- **Context:** New Expo app, Android-first, deep links useful (notification tap → inspection), auth-gated role-based sections.
- **Options:** Expo Router (file-based routes in `app/`, automatic deep links, typed routes, web URLs); React Navigation v7 (code-configured navigators, static API). Since Expo SDK 56, Expo Router no longer depends on React Navigation (forked internals; codemod provided) — verify SDK at install. [Expo Router vs React Navigation 2026](https://bhuwas.com/blog/expo-router-vs-react-navigation), [comparison 2026](https://applighter-blogs.hashnode.dev/expo-router-vs-react-navigation-2026)
- **Decision:** **Expo Router** — default for new Expo apps; file structure documents the app map; protected routes for auth/roles; notification deep links are just URLs.
- **Consequences:** Opinionated; very custom navigators are harder (not needed here). Avoid direct `@react-navigation/*` imports on SDK ≥56 (verify at install).

### ADR-006 — Secure token storage
- **Context:** Refresh token on device; factory devices may be shared. Access token short-lived.
- **Options:** `expo-secure-store` (iOS Keychain / Android Keystore wrapper, small values, OS-encrypted); MMKV encrypted; AsyncStorage (unencrypted — **rejected for tokens**); `react-native-keychain`.
- **Decision:** **`expo-secure-store`** for refresh token (+ device ID) only; access token in memory (Zustand), re-minted via refresh. On shared devices: explicit logout wipes SecureStore + MMKV user cache + SQLite drafts of that user (or locks them per-user — confirm shared-device policy). Optional biometric gate (`expo-local-authentication`, verify at install) only if plant wants it.
- **Consequences:** Small-value limit is fine. SecureStore is slower — read once at startup. Never store passwords on device.

### ADR-007 — Image capture / compression / upload
- **Context:** Photo evidence per inspection/checkpoint; factory photos are large; upload over weak Wi-Fi; evidence quality must remain auditable (readable labels/surfaces).
- **Options:** `expo-camera` capture + `expo-image-picker` (gallery fallback, if policy allows — camera-only is stronger evidence); `expo-image-manipulator` resize/compress (context API: `ImageManipulator.manipulate(uri).resize(...).renderAsync()` → `saveAsync({format, compress})`; older `manipulateAsync` deprecated); `react-native-compressor`/VisionCamera photo pipeline. [ImageManipulator docs mirror](https://expo.nodejs.cn/versions/v51.0.0/sdk/imagemanipulator/), [compressing images in Expo](https://dev.to/angojay/from-heavy-to-lightweight-compressing-images-in-expo-for-better-performance-50fa), [resize/crop guide 2026](https://soundscode.com/react-native/rn-image-manipulation)
- **Decision:** Capture with `expo-camera` (in-app only for evidence; gallery import disabled unless Ajju approves), compress with `expo-image-manipulator`: cap long edge ~1600–2048px, JPEG quality ~0.7–0.8, target ≤ ~500KB/photo (tune with real evidence readability test — do not over-compress defect evidence). Keep original hash (SHA-256) of the compressed file + capture metadata (timestamp, inspection ID, checkpoint ID) for evidence integrity. Upload via multipart through the outbox with per-photo retry/resume-by-retry, progress UI, Wi-Fi-preferred setting. Server validates type/size, strips/ignores EXIF location by policy, generates thumbnails server-side (Pillow, verify at install).
- **Consequences:** Predictable upload sizes; evidence integrity via hash + server receipt. Compression is lossy — readability gate with QA sign-off required.

### ADR-008 — Push notifications
- **Context:** Approvers/inspectors need alerts (FPA submitted, rejected, overdue). Android-first. In-app notification centre also required.
- **Options:** `expo-notifications` + Expo Push Service (server POSTs to Expo, Expo relays to FCM V1/APNs; free, no SLA, limits apply e.g. 600/s/project, 100/request — verify at install); direct FCM via `getDevicePushTokenAsync` + own FCM HTTP v1 calls; OneSignal etc. (extra vendor).
- **Decision:** **`expo-notifications` + Expo Push Service** for v1. Requires: development/production build (push does not work in Expo Go from SDK 53 on Android), Firebase project + `google-services.json`, FCM V1 service-account key uploaded via EAS credentials (secret — never in git), Android notification channel created before permission prompt (Android 13+), Expo push token stored server-side per user/device, receipts checked and dead tokens pruned. **In-app notifications (DB-backed) are the source of truth**; push is a best-effort nudge with deep link. Server sends via plain HTTPS from FastAPI (no Node SDK needed). [Expo push setup 2026](https://www.syncdev.com/blogs/expo-push-notifications), [Expo push caveats Dec 2026](https://www.sashido.io/en/blog/expo-push-notifications-setup-caveats-troubleshooting), [Expo push guide 2026](https://www.shipnative.dev/blog/push-notifications-expo-2026-setup-guide)
- **Consequences:** Firebase/EAS credential setup is on the critical path — do it in Phase 1, not at the end. If Expo relay/SLA becomes an issue, migrate send path to direct FCM without changing the client library.

### ADR-009 — Backend auth (JWT + password hashing)
- **Context:** 4 roles, mobile + web clients, audit-grade accountability, shared-device possibility.
- **Options:** JWT libs — **PyJWT** (maintained; FastAPI docs switched to it) vs `python-jose` (little maintenance — rejected) vs Authlib. Password hashing — **Argon2id via `pwdlib[argon2]`** (`PasswordHash.recommended()`, FastAPI's current tutorial approach) vs bcrypt vs passlib (unmaintained, breaks with newer bcrypt — rejected). One 2026 source verified FastAPI 0.143.0 / Pydantic 2.14.1 / pwdlib 0.3.1 / PyJWT 2.15.1 together — still **verify at install**. [FastAPI auth: hashing + JWT](https://skillbyexample.com/fastapi/auth-hashing-jwt/), [FastAPI JWT OAuth2 flow](https://technicaldev.vercel.app/blog/fastapi-jwt-authentication-with-oauth2-password-flow), [FastAPI auth 2026: pwdlib](https://www.pyblog.in/fastapi-authentication-jwt-oauth2-2026/)
- **Decision:** PyJWT HS256 (secret ≥32 bytes from env/secret manager, pinned `algorithms=["HS256"]` on decode), access token 15–30 min with `sub/exp/iat/jti/role` claims (no sensitive payload), **rotating refresh tokens**: opaque, hashed at rest in DB, reuse = revoke token family, logout/admin-disable revokes. Argon2id via pwdlib; dummy-hash verify for unknown users (timing), login rate-limit + lockout policy, password policy + admin reset flow. Authorisation = backend dependencies per role/permission on every endpoint (deny by default); web uses same API (refresh token in HttpOnly cookie or memory+rotation — decide at web scaffold, document in code).
- **Consequences:** Stateless access + revocable refresh gives audit control. Secret management and clock sync are operational requirements.

### ADR-010 — ORM / migrations
- **Context:** PostgreSQL, relational domain, 7-year records, audit tables, reporting aggregations.
- **Options:** SQLAlchemy 2.x (async) + Alembic (de-facto FastAPI pairing); SQLModel (thinner, less control); Tortoise/Django ORM (framework mismatch); raw SQL/asyncpg only.
- **Decision:** **SQLAlchemy 2.x async + Alembic** (verify at install), driver asyncpg (or psycopg3 — pick one, verify at install), Pydantic v2 schemas separate from ORM models, repository/service layer so status-calculation rules are unit-testable without HTTP. Alembic migrations reviewed like code; no auto-migrate in prod without backup + expand/contract pattern for breaking changes.
- **Consequences:** Mature, explicit, portable. Async pitfalls (lazy loading) avoided by explicit eager-loading rules — see API-CONTRACT-AND-PERFORMANCE.md N+1 checks.

### ADR-011 — Background jobs
- **Context:** PDF/Excel report generation, push dispatch, thumbnailing, retention/archival, overdue-FPA reminders. Volumes are plant-scale (small), but jobs must not be lost silently.
- **Options:** FastAPI `BackgroundTasks` (in-process, lost on restart); ARQ + Redis (async-native, lightweight); Celery + Redis (most features, sync-worker model, heavier); Dramatiq/Taskiq; cron + DB job table.
- **Decision:** **Phase 1:** DB-backed job table + in-process worker/`BackgroundTasks` only for non-critical work (thumbnails, push attempts with DB record). **When reports/reminders become user-facing SLAs:** ARQ + Redis (async-first fit with FastAPI; Celery acceptable if team already knows it). Every job: idempotency key, status visible in admin UI/API, retry with backoff, dead-letter state — never fire-and-forget for audit-relevant work. [ARQ vs Celery in async FastAPI (case study)](https://www.sumitchakraborty.dev/case-studies/talkops-voice-ai-platform)
- **Consequences:** Avoids Redis ops on day one; job-table design makes ARQ migration mechanical. Redis added to Compose only when ADR-011 phase 2 triggers.

### ADR-012 — PDF generation
- **Context:** FPA report PDF (inspection, 20 checkpoints, photos, signatures/approvals, QR reference), print-ready A4, branded.
- **Options:** **WeasyPrint** (HTML/CSS → PDF, Jinja2 templates, paged-media headers/footers/page numbers; needs Pango/cairo system libs in Docker); **ReportLab** (imperative canvas/Platypus, pure Python, precise coordinates, built-in barcodes/charts, steeper layout effort); headless Chromium (heavy). [ReportLab vs WeasyPrint 2026](https://www.pdf4.dev/blog/reportlab-vs-weasyprint), [awesome-python file formats](https://awesome-python.com/categories/file-format-processing/)
- **Decision:** **WeasyPrint + Jinja2 HTML templates** (same design language as web dashboard; fastest to iterate report layout), system deps pinned in backend Dockerfile. ReportLab reserved for barcode label sheets needing exact coordinates. PDFs generated server-side only, stored as evidence artifacts with hash + generation metadata; regeneration creates new version, never overwrites an issued report.
- **Consequences:** Docker image grows (Pango etc.); template/CSS print testing required. Verify versions at install.

### ADR-013 — Excel generation
- **Context:** FPA register / exports for QA & auditors; may need to fill an existing plant template.
- **Options:** **openpyxl** (read + write xlsx, styling, freeze panes, filters, conditional formatting; can edit templates); **XlsxWriter** (write-only, rich formatting/charts, cannot read/modify; fast for large generated files); pandas (convenience layer, extra weight). [awesome-python: openpyxl vs XlsxWriter](https://awesome-python.com/categories/file-format-processing/)
- **Decision:** **openpyxl** primary (template compatibility + read/write). XlsxWriter only if a >50k-row write-only export proves slow. Exports are generated server-side, permission-checked, audit-logged, with filters/sheet protection where appropriate; numbers as numbers/dates as dates (not text).
- **Consequences:** One Excel library to maintain. Verify version at install.

### ADR-014 — Object storage (photos, PDFs, exports)
- **Context:** Photo evidence + reports retained 7 years; Docker/Compose deployment, possibly single plant server; backups critical.
- **Options:** (a) Local Docker volume + filesystem paths in DB; (b) **MinIO** (S3-compatible, self-hosted, presigned URLs, bucket policies/versioning); (c) cloud S3 (data-residency/cost/connectivity questions for plant).
- **Decision:** **Storage abstraction from day one** (`put/get/delete/presign` interface, keys = `inspections/{id}/photos/{uuid}.jpg`). **v1 single-server:** local volume behind the abstraction (simplest backup = volume snapshot + DB dump, tested restore). **Trigger to MinIO:** multiple backend instances, presigned direct upload/download, or object versioning/lifecycle needed. DB stores metadata + SHA-256 + size; files never stored as DB blobs. [FastAPI + MinIO presigned pattern (example stack)](https://www.tnitech.co/en/job/202602_ai_engineer)
- **Consequences:** No code rewrite when moving to MinIO/S3. Backup/restore drill is a release gate either way; 7-year retention needs an archival tier decision before year-1 data ages.

### ADR-015 — Web dashboard stack & charts
- **Context:** Supervisor/QA/Admin dashboard: FPA register, filters, approvals, machine/checkpoint trends, Pareto of failures, exports. Internal tool, desktop-first, auth + roles.
- **Options:** Vite + React + TS SPA (simple, static hosting behind same reverse proxy); Next.js (SSR/SEO unnecessary for internal tool, more moving parts). Charts: **Recharts v3** (React-composable SVG, MIT, engine under shadcn/ui & Tremor charts; v3.10.1 Jul 2026 per source — verify at install); Apache ECharts (huge feature set, canvas, option-object API, heavier); Tremor (dashboard components on Recharts; npm package stale since Jan 2025 per source — copy-in components only); Chart.js/visx/Nivo.
- **Decision:** **Vite + React + TS**, TanStack Query (ADR-004) + **TanStack Table** for register grids (verify at install), **Recharts** for bar/line/pareto/donut (aggregate server-side; <2k points/series), Tailwind + shadcn/ui-style components (verify at install) for consistent UI. ECharts only if heatmap/machine-matrix views outgrow Recharts.
- **Consequences:** Fast builds, no SSR complexity; auth token handling must be deliberate (ADR-009). Sources: [shadcn chart components compared 2026](https://dev.to/malikabimanyu/best-shadcn-chart-components-and-collections-compared-honestly-jbb), [best React chart libraries 2026](https://devresourc.es/blog/best-react-chart-libraries)

### ADR-016 — Testing stacks
- **Context:** Audit-grade system; contract between mobile/web and backend must not drift (see companion doc).
- **Options/Decision:**
  - **Backend:** pytest + httpx (`AsyncClient`/TestClient) + pytest-asyncio; real PostgreSQL for integration (Testcontainers or Compose service — not SQLite substitute); factory fixtures; coverage gate on domain/status-calculation code.
  - **Mobile:** Jest + React Native Testing Library (component/hook tests, mocked camera/scanner); typecheck + lint in CI. Detox/Maestro E2E deferred until flows stabilise — manual device test script per release meanwhile.
  - **Web:** Vitest + Testing Library (unit/component) + **Playwright** (critical journeys: login, approve/reject, register filter, export).
  - **Contract:** pytest + httpx + Pydantic/JSON-Schema validation + OpenAPI snapshot; Schemathesis (OpenAPI fuzzing) as a scheduled/nightly job, not a per-PR blocker initially. [API testing tools 2026](https://www.peepsai.com/guides/api-testing-tools), [testing strategy reference](https://skills.lc/kdvlop/webdev-skills/kdvlop-webdev-skills-skills-testing-strategy-skill-md)
- **Consequences:** Each layer tested with its native idiom; E2E kept thin and critical-path only. Verify all versions at install.

### ADR-017 — CI/CD
- **Context:** GitHub repo, Docker/Compose deploy (plant server or small VPS), Android builds via Expo.
- **Decision:** **GitHub Actions**: PR gates = lint/typecheck (ruff+mypy / ESLint+tsc), backend tests + contract tests, mobile/web tests, Docker image build, OpenAPI snapshot diff. **EAS Build** for Android development/preview/production profiles (dev build required for camera/push/native modules); EAS Update only for JS-only fixes with rollback plan, never for native/config changes. Deploy = versioned Docker images + Compose, DB migration step with backup, health-check + smoke test, tagged releases. Secrets in GitHub/EAS secret stores only.
- **Consequences:** Reproducible builds; EAS free-tier limits/queue times to verify at setup; a local `eas build --local` fallback documented.

---

## 4. Cross-cutting rules (apply to every ADR)
1. **Backend is the authority**: status calculation, role checks, barcode validation, timestamps, audit.
2. **Idempotency everywhere mobile retries**: client-generated UUID per inspection/mutation/photo; server deduplicates.
3. **No silent data loss**: outbox + visible sync state + audit log; failed sync is a UI state, not a log line.
4. **Pin and lock**: lockfiles committed; `npx expo install` for SDK-matched packages; Dependabot/renovate-style updates reviewed, not auto-merged for native deps.
5. **Verify at install**: any version not cited above must be checked against the package registry/SDK compatibility at scaffold time and recorded in the repo README.

## 5. Sources
- Expo camera/scanning: https://www.shipnative.dev/blog/react-native-qr-code-scanner · https://neoreader.com/guides/react-native-and-flutter-barcode-scanner · https://reactnativerelay.com/article/react-native-camera-image-picker-barcode-scanner-expo-guide
- VisionCamera: https://github.com/margelo/react-native-vision-camera/releases/tag/v5.0.0 · https://scanbot.io/blog/popular-open-source-react-native-barcode-scanners/ · https://allreactnative.com/react-native-vision-camera/
- Navigation: https://bhuwas.com/blog/expo-router-vs-react-navigation · https://applighter-blogs.hashnode.dev/expo-router-vs-react-navigation-2026
- Data/offline: https://bhuwas.com/blog/tanstack-query-react-native · https://drcodes.com/index.php/posts/build-offline-first-react-native-apps-tanstack-query-mmkv · https://arbabnaseer.com/articles/react-native-local-storage-comparison/ · https://dev.to/hugo_rus_630dd942fcf7cc62/the-complete-guide-to-offline-storage-in-react-native-2026-2bb8
- Push: https://www.syncdev.com/blogs/expo-push-notifications · https://www.sashido.io/en/blog/expo-push-notifications-setup-caveats-troubleshooting · https://www.shipnative.dev/blog/push-notifications-expo-2026-setup-guide
- Auth: https://skillbyexample.com/fastapi/auth-hashing-jwt/ · https://technicaldev.vercel.app/blog/fastapi-jwt-authentication-with-oauth2-password-flow · https://www.pyblog.in/fastapi-authentication-jwt-oauth2-2026/
- Reports: https://www.pdf4.dev/blog/reportlab-vs-weasyprint · https://awesome-python.com/categories/file-format-processing/
- Web/charts: https://dev.to/malikabimanyu/best-shadcn-chart-components-and-collections-compared-honestly-jbb · https://devresourc.es/blog/best-react-chart-libraries
- Testing: https://www.peepsai.com/guides/api-testing-tools · https://skills.lc/kdvlop/webdev-skills/kdvlop-webdev-skills-skills-testing-strategy-skill-md
- Domain: https://www.plasticsinfinity.com/quality · https://judacnc.com/quality-process/ · https://ssgmfg.com/quality

## Implementation deviations from HLD/LLD (Ajju: design-code kabhi alag na chalein)
- **ADR-018 Sync SQLAlchemy instead of async:** LLD planned async; implemented
  sync sessions with FastAPI threadpool endpoints. Rationale: reliability and
  testability at plant scale (41 machines, measured p95 < 50ms at 5k records);
  API contracts unchanged. Revisit if concurrency measurements demand it.
- **ADR-019 Photo upload via API multipart instead of presigned object
  storage:** create-session + upload + finalize flow kept, bytes land in
  server storage dir (volume). Presigned S3 can replace transport later
  without API change (upload_url/download-url already abstracted).
- **ADR-020 Reports/notifications synchronous instead of worker queue:**
  generation is fast at current scale; report_exports/notifications tables
  already carry status/dedupe for a future worker. Push = sandbox dispatch.
- **ADR-021 PDF via reportlab instead of WeasyPrint:** fewer native deps,
  deterministic output; layout simpler than HTML/CSS — acceptable for R1-R10.
- **ADR-022 Audit hash chain added** (beyond LLD): tamper-evident audit.
