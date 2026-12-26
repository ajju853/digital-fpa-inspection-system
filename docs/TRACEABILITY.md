# Requirement Traceability — Digital FPA Inspection System

| Field | Detail |
|---|---|
| System | Digital First Piece Approval (FPA) Inspection System |
| Version | 1.0 (branch `feat/complete-system`, 2026-12-26) |
| Status vocabulary | **Implemented** = present in code · **Partial** = present with stated limits · **Planned** = not yet built |
| Source of truth | `docs/PRD.md`, `docs/UI-ROLE-MATRIX.md`, backend API. Where this manual and the app differ, the app/backend behaviour prevails and this manual must be corrected. |

> **Important — DEMO configuration:** As seeded, the 20 checkpoints are placeholders
> (`CP-01` … `CP-20 — [QE TO CONFIGURE]`, disabled) and the decision rules
> (`ng_policy`, Grade A/B/C `grade_policy`) are **unconfigured**. By design the
> system never guesses an approval: a submitted inspection routes to
> **UNDER_REVIEW** until the Quality Engineer configures real checkpoints/rules
> and the Quality Manager publishes them. This is correct behaviour, not a fault.

Mapping: PRD requirement group → implementation (backend module / mobile screen /
web page) → automated test evidence. Test counts are from the repo on
2026-12-26 (see `TEST-MATRIX.md`). "Gap" is stated honestly where coverage or
the feature itself is Partial/Planned.

## 1. Functional requirements (PRD §8, FR-001…FR-133)

| PRD group | Implementation | Test evidence | Status / gap |
|---|---|---|---|
| §8.1 Auth, users, authorisation (FR-001…008) | `routers_auth.py`, `security.py`, `permissions.py` (23 permissions, 4 roles); mobile `login.tsx`, web `Login.tsx`/`Users.tsx` | `test_auth_failures_and_rbac`, `test_refresh_rotation_and_reuse_detection`, `test_brute_force_lockout`, `test_privilege_escalation_blocked`, `test_own_scope_visibility`; web `permissions.test.ts` (4) | Implemented. FR-008 inactivity auto-logout: **Partial** (token expiry only). Forgot-password = admin reset only |
| §8.2 Areas, 41 machines, QR (FR-010…017) | `seed.py` (29/7/5, `MLD/ASM/FWL`), `routers_master.py` (`/machines`, `qr/validate`, `qr-codes`, revoke, `qr-label.pdf`); mobile `areas/machines/scan-qr.tsx`, web `Machines.tsx` | `test_health_and_seed_counts`, `test_qr_validate`, `test_qr_forgery_and_revoked` | Implemented with placeholder machine names until company master data loads |
| §8.3 Checkpoint config/versioning (FR-020…026) | `models.py` template versions + snapshots, `routers_master.py` (`/inspection-templates`, `/template-versions/*` publish/retire); web `Templates.tsx`, mobile `checklist.tsx`, `checkpoint/[id].tsx` | `test_template_configuration_enables_auto_decision`, `test_disabled_placeholder_checkpoints_excluded` | Implemented. CP-01…20 placeholders disabled by design; FR-026 per-area/part templates: data model allows, UI single-template (**Partial**) |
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
| Docker/CI (NFR-07/11) | `docker-compose.yml`, `.github/workflows/ci.yml`, Alembic migrations (32 tables) | Migration applies clean on SQLite | **Partial**: Docker/Postgres runtime not verified on dev machine; CI run evidence pending |
| Demo/synthetic data safety | Seed guards, demo-seed module | `test_demo_seed.py` (2): production-target refusal, small dataset generation | Implemented for seed path; full 5,000+ synthetic dataset validation **Partial** |
| Retention/backup (NFR-13…15) | `retention.years=7` setting, report retention | Settings seed | **Planned/Partial**: `docs/DEVOPS.md` runbook written; restore drill not yet executed |
| Accessibility/localisation (NFR-16…18) | Large OK/NG targets, text+icon+colour status | UI role matrix design rules | **Partial**: no formal WCAG audit; Hindi/Hinglish toggle Planned |
| Mobile device verification (NFR-03/06/19) | Expo app, 28-screen map in `UI-ROLE-MATRIX.md` | Jest unit tests (13) | **Partial**: no physical-device run, screenshots, or store build evidence yet |

## 3. Open company inputs blocking full acceptance
Checkpoint names/criteria/limits (QE), Grade B/C policy, barcode formats,
real machine names/IDs, part master data, company name for reports,
retention/legal confirmation, shift/tool/material header fields.
Until supplied, the affected behaviour correctly stays UNDER_REVIEW/unconfigured.
