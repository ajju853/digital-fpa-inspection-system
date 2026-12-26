# Test Matrix — Digital FPA Inspection System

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

Counts below were taken from the repository on 2026-12-26 by counting test
functions/cases in each file. "Covered" means automated tests exist and were
reported passing in the phase evidence; re-run before release and update this
file with the exact command output (never claim PASS without a run).

## 1. Test inventory (actual counts)

| Suite | File | Tests | Command |
|---|---|---:|---|
| Backend unit — status engine | `backend/tests/test_status_engine.py` | 10 | `cd backend && .venv/bin/python -m pytest tests/ -q` |
| Backend API/integration | `backend/tests/test_api.py` | 13 | ″ |
| Backend API contract | `backend/tests/test_contract.py` | 6 | ″ |
| Backend security attacks | `backend/tests/test_security_attacks.py` | 12 | ″ |
| Backend full E2E journey | `backend/tests/test_e2e_workflow.py` | 1 | ″ |
| Backend demo-seed safety | `backend/tests/test_demo_seed.py` | 2 | ″ |
| **Backend total** | | **44** | |
| Web unit | `web/src/api.test.ts` (7), `permissions.test.ts` (4), `ui.test.ts` (5) | 16 | `cd web && npm test` (Vitest) |
| Mobile unit | `mobile/__tests__/outbox.test.ts` (5), `validate-completeness.test.ts` (6), `flow-mock.test.ts` (2) | 13 | `cd mobile && npm test` (Jest) |
| **Grand total automated** | | **73** | |

Note: the earlier stub recorded "42 passed" before `test_demo_seed.py` (2) was
added; 44 is the current backend count and must be re-verified by a fresh run.

## 2. Module × test-type matrix
Legend: ● covered · ◐ partial · ○ gap (no automated test)

| Module | Unit | Integration/API | Contract | RBAC/negative | Security | E2E | UI/component |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Auth, tokens, lockout | ◐ | ● | ● | ● | ● | ● | ◐ web api 401-refresh |
| Users/roles/permissions | ○ | ● | ● registry=seed | ● priv-esc, own-scope | ● | ◐ | ● web permissions (4) |
| Areas/machines/QR | ○ | ● seed 41, QR validate | ● | ◐ | ● QR forgery/revoked | ● | ○ |
| Templates/checkpoints config | ● placeholder exclusion | ● configure→auto-decision | ● | ◐ publish rights | ◐ mass assignment | ● | ○ |
| Status engine (rules) | ● 10 tests | ● lifecycle | — | ● unconfigured never approves | — | ● | ● mobile completeness (6) |
| Barcodes (3 types) | ● warn/review/invalid | ● duplicate, lookup, manual rules | ● | ● | ◐ | ● | ● mobile barcode rules |
| Photos/evidence | ○ | ● upload + magic bytes | ● | ● IDOR | ● upload abuse | ● | ○ |
| Review/revision/close | ○ | ● revision preserves original | ● | ● four-eyes path | ◐ | ● | ○ |
| Offline outbox/sync | ● mobile outbox (5) | ● sync endpoints | ● | ◐ conflict | ○ | ◐ flow-mock (2) | ○ device |
| Dashboard/Pareto/aging | ○ | ● | ● | ◐ | ○ | ● | ◐ web ui helpers (5) |
| Reports R1–R10 | ● formula guard | ● generate/download | ● | ● IDOR | ● formula injection | ● PDF+Excel | ○ |
| Notifications | ○ | ● dedupe assertions | ● | ● IDOR | ○ | ◐ | ○ |
| Audit log | ○ | ● assertions | ● | ◐ | ● hash chain | ● | ○ |
| Settings | ○ | ◐ via seed/API tests | ● | ◐ | ○ | ○ | ○ |
| Web portal pages | ● api/permissions/ui (16) | ○ | — | ● role visibility logic | ◐ tokens memory-only | ○ browser E2E | ○ component render |
| Mobile screens (28) | ● logic (13) | ○ | — | ◐ | ◐ server-URL rules | ◐ mocked flow | ○ device/screenshot |
| DB migrations | — | ◐ Alembic on SQLite (32 tables) | — | — | — | — | — |
| Performance | — | ◐ p95 @5k SQLite (`docs/evidence/PERFORMANCE.md`) | — | — | — | — | — |

## 3. What the key suites actually prove
- **Status engine (10):** unconfigured rules → UNDER_REVIEW (never approve),
  configured all-pass → APPROVED, NG reject/review policies, Grade B review /
  C reject, missing items block, disabled placeholders excluded, numeric
  limits, duplicate warn-vs-review, invalid barcode blocks.
- **API (13):** seed counts 41/20/grades, auth + RBAC failures, refresh
  rotation + reuse detection, QR validate, unconfigured lifecycle → review,
  incomplete submit + barcode rules, duplicate warning + lookup, idempotent
  create/submit, photo magic-byte flow, revision immutability, template
  configuration enabling auto-decision, reports/dashboard/audit/sync, own-scope.
- **Contract (6):** every route declares a response schema, OpenAPI covers all
  routes, protected routes require auth, error-envelope shape, permission
  registry matches seed, security headers present.
- **Security (12):** SQL injection, JWT tampering/forgery/alg-none, privilege
  escalation, mass assignment ignored, IDOR (photo/report/notification),
  brute-force lockout, QR forgery/revoked, upload abuse, formula injection,
  stored-XSS inert, audit hash chain, no stack-trace leakage.
- **E2E (1):** login → QR → part → 3 barcodes → checkpoints → grade + photo →
  submit → status → QE review → dashboard → PDF + Excel → history/audit.
- **Demo seed (2):** production-target safety refusal; small synthetic dataset
  generation/validation.
- **Web (16):** API client (query strings, memory-only tokens, bearer attach,
  401 single-refresh-retry, error envelope, network failure), role-permission
  visibility per role, UI helpers (percent, ageing, time-ago, initials, safe errors).
- **Mobile (13):** outbox dedupe/FIFO/backoff/409-conflict/drain-order,
  completeness validation (missing barcode, NG remark, QR bounds, server-URL
  rules), mocked happy-path and offline-queue-never-approved flows.

## 4. Gaps and required next tests (honest list)
| Gap | Risk | Planned evidence |
|---|---|---|
| No physical Android device run (camera QR/barcode, airplane mode, reboot, app update) | Offline/camera behaviour unverified where it matters most | Device test report + screenshots per 28-screen map |
| No browser E2E for web portal (Playwright/Cypress) | Page-level regressions (forms, publish flow) uncaught | Browser E2E for login, review, template publish, reports |
| Docker/Postgres runtime + Alembic on Postgres unverified | Production deployment surprises | `docker compose up` evidence + migration + smoke test |
| Performance only @5k on SQLite | Scale claims unproven | 5k/10k/25k/50k runs on Postgres, report timing @12 months |
| Backup/restore drill not done (`DEVOPS.md` written, unexecuted) | Data-loss recovery unproven | Restore rehearsal record |
| Push notifications sandbox only | No real device push | Adapter test with real provider only if approved (no paid service) |
| Accessibility/WCAG not audited; localisation not implemented | Usability/compliance risk | WCAG AA check; Hindi/Hinglish strings test |
| Settings, notifications ageing, dashboard filters: thin negative tests | Edge-case regressions | Targeted API tests per setting/event/filter |
| Load/concurrency (simultaneous submits, idempotency under race) | Duplicate/lost records under plant load | Concurrent-submit test |
| UAT (`UAT-TEST-CASES.md`, 45 cases) not yet executed/signed | Business acceptance pending | Signed UAT with defect log |

## 5. Release gate
Before any production release: fresh full runs of backend (44), web (16) and
mobile (13) suites with output attached to the release note; Docker/Postgres
smoke test; UAT sign-off; QE/QM checkpoint-rule configuration published;
demo users/data confirmed absent from production.
