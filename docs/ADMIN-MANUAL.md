# Administrator Manual — Digital FPA Inspection System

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

## 1. Administrator responsibilities and limits
The Administrator owns accounts, master data, system settings and operational
health. The Administrator **cannot** overwrite or delete a submitted inspection,
edit/delete audit logs, or bypass four-eyes review — these are enforced by the
backend for every role, including Administrator. Quality content (checkpoint
definitions, grade criteria, decision rules) is owned by QE (author) and QM
(publish); the Administrator facilitates but must not invent quality content.

## 2. Deployment reference (summary)
Full runbook: `docs/DEVOPS.md` (deployment, backup/restore, rollback).
Docker/Postgres runtime verification is still **Partial/Blocked** on the dev
machine — no production deploy has been performed from this repo yet.
1. Copy `.env.example` to `.env`; set strong `POSTGRES_PASSWORD` and `JWT_SECRET`
   (long random values, never committed to git, never shared in chat/email).
2. `docker compose up --build` — API on :8000, web portal on :5173, PostgreSQL
   internal only. Health: `GET /health`, readiness: `GET /ready`.
3. First start seeds: 3 areas, 41 machines (Moulding 29 `MLD-*`, Assembly–Online
   Inspection 7 `ASM-*`, Firewall Inspection 5 `FWL-*`) each with a QR code,
   20 checkpoint placeholders `CP-01…CP-20` (disabled+not required in
   production; enabled only in demo mode, labelled DEMO/UNAPPROVED), Grade
   A/B/C shells, roles/
   permissions and default settings. Seed is idempotent.
4. Demo users exist **only** when `SEED_DEMO_USERS=1` (local/test). In production
   keep it off; if demo users were ever created, deactivate them immediately and
   rotate `DEMO_USER_PASSWORD`. Synthetic/demo data must never enter production.
5. Put the API/web behind HTTPS (reverse proxy) before real use; mobile Settings
   server URL must be the HTTPS API base (plain HTTP is accepted only for local
   test servers).

## 3. Users and roles
Web portal → **Users** (Administrator only; QM has read-only view):
- **Create user:** username/employee ID, display name, initial password, exactly
  one role: Inspector / Quality Engineer / Quality Manager / Administrator.
  The user must change the password on first login. There is no public
  self-registration.
- **Assign/change role:** Users → roles. Changes take effect via backend
  permissions immediately for new requests; ask the user to re-login.
- **Deactivate:** blocks login and token refresh immediately while preserving
  all historical records and attribution. Use this for leavers/transfers —
  never delete users with history.
- **Force password reset:** set a temporary password without seeing the user's
  password; user changes it on next login. Forgotten-password handling is
  admin-reset only (**Partial**: no email reset flow).
- **Lockout:** 5 failed logins (default) lock the account 15 minutes
  (`auth.lockout_threshold`, `auth.lockout_minutes`). Investigate repeated
  lockouts before resetting — they may indicate credential guessing.
- Keep the number of Administrator accounts minimal (ideally two named people);
  review the user list monthly against HR records.

Permission summary (backend-enforced; full registry in `backend/app/permissions.py`):

| Capability | Inspector | QE | QM | Admin |
|---|:-:|:-:|:-:|:-:|
| Create/submit inspections, photos | ✓ | ✓ | ✓ | ✓ |
| Review (approve/reject/revision) | — | ✓ | ✓ | ✓* |
| Templates: draft/configure | — | ✓ | ✓ | ✓ |
| Templates: publish/retire | — | — | ✓ | ✓ |
| Grades/reference photos manage | — | ✓ | ✓ | ✓ |
| Machines/QR manage | — | — | ✓ | ✓ |
| Parts manage | — | ✓ | ✓ | ✓ |
| Dashboard | — | ✓ | ✓ | ✓ |
| Reports generate | own scope | ✓ | ✓ | ✓ |
| Audit logs read | — | — | ✓ | ✓ |
| Settings | — | — | read | ✓ |
| Users manage | — | — | read | ✓ |

\* Four-eyes (`review.four_eyes`, default on): nobody reviews their own submission.

## 4. Machines and QR codes (41 stations)
Web portal → **Machines** (QM/Admin manage; all roles read):
- Verify the seeded 41 machines against plant reality (29/7/5 by area); rename
  codes/names to the company's real machine IDs/names before go-live. Machine
  code is unique; duplicate codes are rejected.
- **Create/edit/activate/deactivate:** deactivated machines accept no new
  inspections but remain visible in history, search and reports. All changes
  are audit-logged with before/after values.
- **QR labels:** Machines → download the QR label PDF (machine code + name +
  area) and print/affix at the station. The QR payload is signed/opaque —
  a guessed or photocopied code for another machine is detected/rejected.
- **Replace QR** (label lost/damaged): issue a new QR code for the machine;
  the old payload is revoked automatically and will fail validation. Print and
  affix the new label, destroy the old one, and note the change for audit.
- After any label work, test-scan each replaced label with the mobile app.

## 5. Checkpoint configuration (with QE/QM — quality-owned)
1. QE opens **Templates**, creates/edits a **draft version**: for each of the 20
   checkpoints set label, instruction, acceptance criteria, result type
   (OK/NG, numeric with limits/unit, text/select where needed), remarks rule
   (optional / mandatory on NG / mandatory always), photo rule, sequence,
   required/enabled flags. **Only approved quality documents may supply names
   and limits — never invent them.**
2. QE sets the version `rule_set`: `ng_policy` (REVIEW/REJECT), Grade A/B/C
   `grade_policy` (PASS/REVIEW/REJECT per grade), barcode policy
   (invalid-format BLOCK/REVIEW, duplicate WARN/REVIEW/BLOCK), required-photo policy.
3. QM reviews and **publishes**; the previous version retires for new
   inspections. Every inspection permanently pins the version it used, so
   history is never rewritten.
4. Until real configuration is published, placeholder checkpoints stay disabled
   and submissions route to **UNDER_REVIEW** by design. Do not "fix" this by
   enabling placeholders or setting permissive rules without QE/QM sign-off.
5. Administrator role here: ensure QE/QM accounts exist, verify publish happened
   (audit log), and run a test inspection to confirm the expected status.

## 6. Surface Grade A/B/C reference photos
Web portal → **Surface Grades** (QE/QM/Admin manage):
- Maintain criteria text per grade and upload reference photos inspectors will
  compare against on mobile. Replace photos when Quality issues new references;
  deletions are audit-logged.
- Grade accept/reject behaviour comes only from `grade_policy` in the published
  template version (§5). With no policy, every grade routes to UNDER_REVIEW —
  the system must never assume Grade B/C is acceptable or rejectable.

## 7. Parts master data
Web portal → **Parts** (QE/QM/Admin): create part numbers with revisions;
duplicate part numbers/revision codes are rejected. Keep part/revision data
aligned with engineering releases; inspectors select from this list.

## 8. Settings and policies
Web portal → **Settings** (Admin edit, QM read; every change audit-logged):

| Key | Default | Meaning |
|---|---|---|
| `company.name` | (empty) | Company name printed on reports — set before go-live |
| `retention.years` | 7 | Record-retention target (legal/customer confirmation pending) |
| `review.four_eyes` | true | Reviewer must differ from submitter — keep on |
| `barcode.patterns` | all null | Per-type format patterns (INTERNAL/EXTERNAL/BIN_CARD); null = format unconfigured |
| `barcode.duplicate_policy` | WARN | WARN / REVIEW / BLOCK for duplicate barcode values |
| `photos.max_bytes` | 10 MB | Maximum photo upload size |
| `photos.allow_submit_with_pending` | false | Allow submit while required photos pending — keep off |
| `auth.lockout_threshold` / `auth.lockout_minutes` | 5 / 15 | Login lockout |
| `sync.reference_stale_hours` | 24 | Mobile reference-data staleness warning |
| `reports.retention_days` | 90 | Generated report file retention |

Change one setting at a time, note the reason, and verify behaviour with a test
inspection. Quality-affecting settings (barcode patterns/policy, four-eyes)
require QE/QM agreement.

## 9. Audit logs
Web portal → **Audit Logs** (QM/Admin read): append-only, hash-chained records
of logins/failures, user/role changes, machine/QR changes, template publish,
submissions, status transitions, reviews, revisions, settings changes and
report generation — actor, role, action, entity, before/after, timestamp.
No role (including Administrator) can edit or delete audit entries via the app.
Review weekly for: failed-login spikes, out-of-hours admin actions, QR
replacements, settings changes. Direct database edits are prohibited — they
break the audit chain and are detectable.

## 10. Reports administration
Reports R1–R10 (catalogue in `USER-MANUAL.md` §6) generate as Excel/PDF from
live data, are authorisation-scoped, formula-injection safe and audit-logged.
Ensure `company.name` is set so PDFs carry correct branding. Generated files
expire per `reports.retention_days`; the underlying inspection data does not.

## 11. Backup, retention and recovery (reference)
Authoritative procedure: `docs/DEVOPS.md`. Minimum operating standard:
- Nightly `pg_dump` of PostgreSQL **plus** snapshot of the photo/object-storage
  volume (database holds photo metadata only — both halves are required).
- Copy backups off-host (separate machine/cloud bucket, encrypted); keep
  credentials for backup storage separate from app credentials.
- Quarterly **restore rehearsal** on a non-production machine; a backup that
  has never been restored is not a backup. Record rehearsal date/result.
- Retention target 7 years for inspections, photos, revisions and audit logs,
  subject to company/legal confirmation. No purge before the confirmed period;
  any purge needs QM approval and an audit record.
- Never restore production data into a demo/test system containing demo users,
  and never seed demo/synthetic data into production (seed guards refuse
  production-like targets).

## 12. Security practices
- Strong unique passwords; Administrator accounts are named individuals, never shared.
- Secrets (`JWT_SECRET`, DB password) only in `.env`/secret store — never in git,
  screenshots, chat or tickets. Rotate on staff exit or suspected exposure;
  rotating `JWT_SECRET` invalidates existing tokens (users re-login).
- HTTPS everywhere in production; keep PostgreSQL and storage off the public network.
- Access tokens are short-lived; refresh tokens rotate and are revoked on
  logout/password change/deactivation. Deactivate leavers the same day.
- Photo uploads are magic-byte validated and quarantined if invalid; photo
  access is authenticated and object-authorised — never share storage URLs publicly.
- Apply OS/Docker/dependency updates monthly; watch CI (`.github/workflows/ci.yml`)
  and the security audit (`docs/SECURITY-AUDIT.md`) for regressions.
- Push notifications are sandbox-only; no paid SMS/WhatsApp/push service is
  configured. Do not add one without management approval.
- Suspected compromise: deactivate affected users, rotate secrets, preserve
  audit logs, inform QM/management before deleting anything.

## 13. Routine checklist
| Frequency | Task |
|---|---|
| Daily | Check `/health`; glance at review-queue ageing and failed syncs |
| Weekly | Audit-log review; confirm last night's backup succeeded |
| Monthly | User/role review vs HR; dependency/OS updates; machine/QR label condition walk |
| Quarterly | Restore rehearsal; settings & four-eyes verification; retention review |
| On change | QE config → QM publish → test inspection → audit verification |
