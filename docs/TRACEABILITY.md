# Requirement Traceability — Digital FPA Inspection System

## Current evidence — reconciled 2026-12-27 (FPA-QA-017)

> This section is the **single current evidence summary**. Everything
> below it in this document is dated 2026-12-26 (or earlier) and is
> **historical**: its counts (81 routes / 312 tests / 32 tables /
> 23 permissions / 28 screens) describe the code as it was then and
> must not be quoted as current. Counts below were taken personally
> from the working tree on 2026-12-27 (branch `feat/complete-system`,
> base commit `48cecf6`, including in-flight QA-fix workstreams then
> uncommitted — recount at release). No result below is claimed
> without the stated method; anything not re-run is labelled
> unverified.

| Item | Current count | How counted |
|---|---:|---|
| Backend API operations | **169** (140 OpenAPI paths, all under `/api/v1`) | `app.openapi()`: sum of get/post/put/patch/delete per path |
| Database tables | **59** | `len(Base.metadata.tables)` after importing `app.main` (all model modules registered) |
| Permissions / roles | **32 permissions, 4 roles** | `len(app.permissions.PERMISSIONS)`, `len(ROLES)` |
| Mobile route screens | **37** route files (39 `.tsx` under `mobile/app/` incl. 2 `_layout.tsx`) | `find mobile/app -name '*.tsx'` |
| Backend tests | **485 test functions in 35 files; 814 collected** (parametrization) | AST count of `test_*` functions; `pytest tests/ --collect-only -q` |
| Backend tests re-run for QA-016 | **36 passed** | `pytest tests/test_password_reset_push.py tests/test_auth_logout_revocation.py tests/test_security_attacks.py tests/test_gauges.py -q` (2026-12-27) |
| Full backend suite | **Unverified in this reconciliation** — not re-run end-to-end here; historical 312-passed claim below is dated 2026-12-26 | — |
| Mobile / web suites | **Unverified in this reconciliation** — historical 13/16-test claims below are dated 2026-12-26 and the suites have grown since (18 mobile test files, 15 web test files by filename count) | `ls mobile/__tests__`, `ls web/src/*.test.*` |
| Postgres/Docker performance | **Blocked/unverified** — no Docker/Postgres on this machine; see `docs/PERFORMANCE.md` staging procedure | — |
| Push notifications | **Sandbox only** — dispatch recorded, no real FCM/APNs delivery; see `docs/PUSH-AND-PASSWORD-RESET.md` | — |
| Password reset | Implemented end-to-end 2026-12-27 (FPA-QA-016); production email needs company SMTP config | `docs/PUSH-AND-PASSWORD-RESET.md` |

---

| Field | Detail |
|---|---|
| System | Digital First Piece Approval (FPA) Inspection System |
| Version | 1.0 (branch `feat/complete-system`, 2026-12-26) |
| Status vocabulary | **Implemented** = present in code · **Partial** = present with stated limits · **Planned** = not yet built |
| Source of truth | `docs/PRD.md`, `docs/UI-ROLE-MATRIX.md`, backend API. Where this manual and the app differ, the app/backend behaviour prevails and this manual must be corrected. |

> **Important — placeholder checkpoints:** The 20 seeded checkpoints are
> unapproved placeholders, never approved quality criteria. In **production**
> (`APP_ENV=production`) they are seeded **disabled and not required**
> (`CP-01` … `CP-20 — [QE TO CONFIGURE]`), startup never re-enables a
> placeholder template QE/admin disabled, a placeholder version cannot be
> published, and no inspection can be approved (auto or manual) on
> placeholder/no configured criteria. Only in **demo** mode (non-production
> with `SEED_DEMO_USERS=1`) are they enabled+required so the demo flow works,
> labelled `DEMO Checkpoint CP-NN [UNAPPROVED] [QE TO CONFIGURE]`. Decision
> rules (`ng_policy`, Grade A/B/C `grade_policy`) are likewise
> **unconfigured**: a submitted inspection routes to **UNDER_REVIEW** until
> the Quality Engineer configures real checkpoints/rules and the Quality
> Manager publishes them. This is correct behaviour, not a fault.

Mapping: PRD requirement group → implementation (backend module / mobile screen /
web page) → automated test evidence. Test counts in the table below are from the repo on
2026-12-26 (historical; current counts in the section above and `TEST-MATRIX.md`). "Gap" is stated honestly where coverage or
the feature itself is Partial/Planned.

## 1. Functional requirements (PRD §8, FR-001…FR-133)

| PRD group | Implementation | Test evidence | Status / gap |
|---|---|---|---|
| §8.1 Auth, users, authorisation (FR-001…008) | `routers_auth.py`, `security.py`, `permissions.py` (32 permissions, 4 roles — 2026-12-27 count; was 23); mobile `login.tsx`, web `Login.tsx`/`Users.tsx` | `test_auth_failures_and_rbac`, `test_refresh_rotation_and_reuse_detection`, `test_brute_force_lockout`, `test_privilege_escalation_blocked`, `test_own_scope_visibility`; web `permissions.test.ts` (4) | Implemented. FR-008 inactivity auto-logout: **Partial** (token expiry only). Forgot-password: implemented 2026-12-27 (FPA-QA-016 email token; production SMTP pending company config; push sandbox only, docs/PUSH-AND-PASSWORD-RESET.md).
| §8.2 Areas, 41 machines, QR (FR-010…017) | `seed.py` (29/7/5, `MLD/ASM/FWL`), `routers_master.py` (`/machines`, `qr/validate`, `qr-codes`, revoke, `qr-label.pdf`); mobile `areas/machines/scan-qr.tsx`, web `Machines.tsx` | `test_health_and_seed_counts`, `test_qr_validate`, `test_qr_forgery_and_revoked` | Implemented with placeholder machine names until company master data loads |
| §8.3 Checkpoint config/versioning (FR-020…026) | `models.py` template versions + snapshots, `routers_master.py` (`/inspection-templates`, `/template-versions/*` publish/retire); web `Templates.tsx`, mobile `checklist.tsx`, `checkpoint/[id].tsx` | `test_template_configuration_enables_auto_decision`, `test_disabled_placeholder_checkpoints_excluded` | Implemented. CP-01…20 placeholders disabled+not required in production seed, enabled only in demo seed labelled DEMO/UNAPPROVED/[QE TO CONFIGURE]; production publish/approve on placeholders blocked (`test_placeholder_checkpoints.py`, 8 tests); FR-026 per-area/part templates: data model allows, UI single-template (**Partial**) |
| §8.4 Grade A/B/C references (FR-030…033) | `routers_master.py` (`/surface-grades`, reference-photos); web `Grades.tsx`, mobile `grades.tsx`; `grade_policy` in `rule_set` | `test_grade_b_review_grade_c_reject`, lifecycle test | Implemented; B/C rules unconfigured → UNDER_REVIEW until QE/QM configure |
| §8.5 Part/batch/header (FR-040…043) | `routers_master.py` (`/parts`, revisions), `routers_inspections.py` create/patch; mobile `part-info.tsx`, web `Parts.tsx` | lifecycle + incomplete-submit tests; mobile `validate-completeness.test.ts` (6) | Implemented. FR-042 duplicate-FPA window warning, FR-043 extra header fields (shift/tool/material): **Partial/Planned** pending company confirmation |
| §8.6 Barcode traceability (FR-050…057) | `routers_inspections.py` (`PUT barcodes`, `barcode-lookup`), `services.py` validation; mobile `barcode/[step].tsx`, `barcode-verify.tsx` | `test_incomplete_submit_and_barcode_rules`, `test_duplicate_barcode_warning_and_lookup`, `test_invalid_barcode_blocks`, `test_duplicate_barcode_warn_vs_review` | Implemented. Format patterns unconfigured until company supplies them (OQ-09) |
| §8.7 Checkpoint execution (FR-060…064) | `PUT checkpoints`, status engine `services.calculate_status`; mobile checklist/detail screens | `test_status_engine.py` (10: NG policies, numeric limits, missing gate…), mobile completeness tests | Implemented incl. numeric type (FR-064) |
| §8.8 Photo evidence (FR-070…076) | `routers_inspections.py`/`routers_platform.py` photos create/upload/finalize/content/download-url, magic-byte + quarantine; mobile `camera.tsx`, `image-preview.tsx` | `test_photo_upload_flow_and_magic_bytes`, `test_upload_abuse`, `test_idor_photo_report_notification` | Implemented (local object-storage dir). Malware-scan hook / external object storage: **Planned**. On-device compression: **Partial** (image manipulator present, limits unverified on device) |
| §8.9 Submit/status/review/revision (FR-080…087) | `routers_inspections.py` submit (idempotency), reviews (APPROVE/REJECT_CONFIRM/REQUEST_REVISION/CLOSE/ESCALATE/COMMENT), revisions, close; web `ReviewQueue.tsx`, `InspectionDetail.tsx`; mobile `summary/submit/success/rejection.tsx` | `test_inspection_lifecycle_unconfigured_goes_to_review`, `test_idempotent_create_and_submit`, `test_revision_flow_preserves_original`, `test_e2e_workflow.py` | Implemented; statuses DRAFT/PENDING/SUBMITTED/APPROVED/REJECTED/UNDER_REVIEW/CLOSED |
| §8.10 Offline/sync/conflicts (FR-090…095) | Mobile outbox + `offline-drafts.tsx`, `(tabs)/pending.tsx`; `routers_platform.py` `/sync/sessions`, `/sync/reference-data` | `test_reports_dashboard_audit_sync` (sync part), mobile `outbox.test.ts` (5), `flow-mock.test.ts` (2) | Implemented in code/tests; real-device airplane-mode + reboot/update survival **not yet device-verified** (Partial evidence). Encrypted-at-rest: SecureStore for tokens; draft-store encryption **Partial** |
| §8.11 Dashboard/search/KPIs (FR-100…104) | `routers_platform.py` `/dashboard/summary|ng-pareto|aging`, inspections filters; web `Dashboard.tsx`, `Inspections.tsx` | `test_reports_dashboard_audit_sync`, performance evidence | Implemented. Pending-sync exceptions KPI: **Partial** |
| §8.12 Reports R1–R10 (FR-110…113) | `reports.py` (openpyxl/reportlab, formula-injection guard), `/reports/catalog|exports|download`; web `Reports.tsx` | `test_reports_dashboard_audit_sync`, `test_formula_injection_guard` | Implemented. FR-113 async generation for very large ranges: **Partial** (synchronous generation; 12-month timing unverified) |
| §8.13 Notifications (FR-120…123) | `services.notify/notify_role` dedupe keys, `/notifications*`, `/devices/push-token`; mobile `(tabs)/notifications.tsx`, web `Notifications.tsx` | lifecycle/review/report notification assertions | In-app Implemented. Push = sandbox adapter only (**Partial** by design; no paid service). Ageing/sync-conflict/config-activation events: **Partial** |
| §8.14 Audit/admin (FR-130…133) | Append-only hash-chained `audit_logs`, `/audit-logs`, `/settings`, `/health`, `/ready`; web `Audit.tsx`, `Settings.tsx` | `test_audit_hash_chain`, `test_security_headers`, contract tests | Implemented |

## 2. Non-functional / platform requirements

| Area | Implementation | Evidence | Status / gap |
|---|---|---|---|
| API contract checking (NFR-11) | `response_model` on routes, error envelope | `test_contract.py` (6): schema per route, OpenAPI coverage, auth on protected routes, permission registry = seed | Implemented |
| Performance (NFR-01/02) | Indexes, cursor pagination, SQL aggregation | `docs/evidence/PERFORMANCE.md`: p95 ≤ 48.4 ms @5,000 inspections (SQLite, TestClient) | Partial: Postgres/Docker numbers pending; 10k/25k/50k scale runs pending |
| Security (PRD §16) | RBAC + object checks, hashed passwords, rotating refresh, upload validation | `test_security_attacks.py` (12): SQLi, JWT tamper/forge/alg-none, priv-esc, mass assignment, IDOR, lockout, QR forgery, upload abuse, formula injection, XSS inert, audit chain, error leak; `docs/SECURITY-AUDIT.md` | Implemented at API level; external pen-test not done |
| Docker/CI (NFR-07/11) | `docker-compose.yml`, `.github/workflows/ci.yml`, Alembic migrations (59 tables at 2026-12-27 count; was 32) | Migration applies clean on SQLite | **Partial**: Docker/Postgres runtime not verified on dev machine; CI run evidence pending |
| Demo/synthetic data safety | Seed guards, demo-seed module | `test_demo_seed.py` (2): production-target refusal, small dataset generation | Implemented for seed path; full 5,000+ synthetic dataset validation **Partial** |
| Retention/backup (NFR-13…15) | `retention.years=7` setting, report retention | Settings seed | **Planned/Partial**: `docs/DEVOPS.md` runbook written; restore drill not yet executed |
| Accessibility/localisation (NFR-16…18) | Large OK/NG targets, text+icon+colour status | UI role matrix design rules | **Partial**: no formal WCAG audit; Hindi/Hinglish toggle Planned |
| Mobile device verification (NFR-03/06/19) | Expo app, screen map in `UI-ROLE-MATRIX.md` (37 route files at 2026-12-27 count; was 28 screens) | Jest unit tests (13) | **Partial**: no physical-device run, screenshots, or store build evidence yet |

## 3. Open company inputs blocking full acceptance
Checkpoint names/criteria/limits (QE), Grade B/C policy, barcode formats,
real machine names/IDs, part master data, company name for reports,
retention/legal confirmation, shift/tool/material header fields.
Until supplied, the affected behaviour correctly stays UNDER_REVIEW/unconfigured.
