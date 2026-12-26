# UAT Test Cases — Digital FPA Inspection System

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

## 1. Purpose and rules
User Acceptance Testing verifies the system against `docs/PRD.md` acceptance
criteria (AC-01…AC-16+) using the real mobile app, web portal and backend.
- Test on a **test/staging deployment with synthetic data only** — never
  production records. Demo users (`inspector01`, QE/QM/Admin demo accounts)
  exist only with `SEED_DEMO_USERS=1`.
- Record **Pass / Fail / Blocked** plus evidence (screenshot, reference number,
  report file) for every case. A Fail needs a defect note; retest after fix.
- Cases marked *(configured)* need QE to configure checkpoints/rules and QM to
  publish first (UAT-30). Before that, UNDER_REVIEW is the expected result.
- Checkpoint names/limits used in UAT must come from QE-approved test
  configuration — testers must not invent production limits.

**Environment:** App version ______ · Web URL ______ · API URL ______ ·
Build/commit ______ · Date ______ · Testers ______

## 2. Test cases

| ID | Scenario (role) | Steps | Expected result | Result |
|---|---|---|---|---|
| UAT-01 | Inspector login | Login with valid inspector credentials | Home with role-aware tabs (own data only); no review/dashboard/user menus | ☐ |
| UAT-02 | Wrong password + lockout | Enter wrong password 5 times | Each rejected with safe error; account locked 15 min; correct password also refused during lockout | ☐ |
| UAT-03 | First-login password change | Login as newly created user | Forced password change (min 8 chars); old password no longer works | ☐ |
| UAT-04 | Role visibility QE/QM/Admin | Login to web as each role in turn | QE: no users/audit/settings/publish. QM: +dashboard publish, machines/QR, audit, users read. Admin: all. Backend also rejects forbidden actions (403) | ☐ |
| UAT-05 | 41 machines master | Web → Machines, filter by each area | Moulding 29, Assembly–Online Inspection 7, Firewall Inspection 5; total 41; search works | ☐ |
| UAT-06 | Machine QR scan (valid) | Mobile → Scan Machine QR → scan a printed label | Correct machine code/name/area identified; inspection can start | ☐ |
| UAT-07 | QR scan invalid/revoked/inactive | Scan unknown QR; scan replaced (revoked) label; scan deactivated machine label | Each blocked with clear message; no inspection started | ☐ |
| UAT-08 | Manual machine selection | Areas → Moulding → search → select machine | Same inspection start as QR path | ☐ |
| UAT-09 | Part + batch entry | Select part/revision, enter batch/lot, save draft | Draft created; mandatory-field validation errors shown inline if omitted | ☐ |
| UAT-10 | Three barcodes happy path | Scan internal → external → bin-card in guided order | Each stored separately with method=scan + timestamp; verification screen shows all 3 | ☐ |
| UAT-11 | Manual barcode entry | Enter barcode manually without reason, then with reason | Without reason rejected; with reason accepted and flagged "manual" in detail/review | ☐ |
| UAT-12 | Duplicate barcode in inspection | Use same value for internal and external | Rejected as duplicate within inspection | ☐ |
| UAT-13 | Duplicate barcode across inspections | Reuse an internal barcode from a submitted inspection | DUPLICATE_WARNING shown; configured policy applied (default WARN) | ☐ |
| UAT-14 | Barcode lookup / traceability | Web search or R5 report by a barcode value | Correct inspection found with all 3 barcode values | ☐ |
| UAT-15 | Checkpoints OK/NG + progress | Complete enabled checkpoints, mix OK/NG | Progress counts correctly; instruction/criteria visible; back-navigation edits draft answers | ☐ |
| UAT-16 | NG without remark/photo | Mark NG, leave remark empty (and photo where required), try submit | Blocked in app and backend; missing list names the checkpoint | ☐ |
| UAT-17 | Placeholder behaviour | Production seed: open checklist. Demo seed (`SEED_DEMO_USERS=1`, non-production): submit a complete inspection | Production: CP-01…CP-20 placeholders disabled/hidden/not required, publish+approve on placeholders blocked. Demo: placeholders enabled, labelled DEMO/UNAPPROVED/[QE TO CONFIGURE]; result UNDER_REVIEW with reason, never auto-APPROVED | ☐ |
| UAT-18 | Surface grade A/B/C | Open grade screen, compare reference photos, select grade, capture photo | References + criteria shown; grade + reference version recorded; unconfigured policy → UNDER_REVIEW | ☐ |
| UAT-19 | Photo evidence | Capture barcode/checkpoint/grade photos; preview/retake in draft | Photos attached to correct slots; retake replaces in draft; QE sees thumbnails + full size | ☐ |
| UAT-20 | Invalid photo upload | Attempt to upload a non-image/oversized file via API/test build | Rejected/quarantined server-side; inspection unaffected | ☐ |
| UAT-21 | Incomplete submit | Submit without bin-card (then without grade) | Blocked; exact missing list shown; draft remains editable | ☐ |
| UAT-22 | Happy-path submit (unconfigured) | Complete all steps and submit | Reference `FPA-YYYY-NNNNNN` issued; status UNDER_REVIEW; QE notified; appears in review queue + inspector history | ☐ |
| UAT-23 | Double-tap / retry submit | Tap Submit repeatedly; retry after network drop | Exactly one inspection/reference created (idempotency) | ☐ |
| UAT-24 | Offline draft + sync | Airplane mode: create + complete draft, submit; go online | Draft queues as PENDING (never shown approved); auto-syncs once; final backend status shown; no duplicate | ☐ |
| UAT-25 | Offline conflict | Queue offline draft; meanwhile deactivate its machine (or publish new template); reconnect | Conflict surfaced for human resolution; nothing silently overwritten/merged | ☐ |
| UAT-26 | QE review approve | QE opens UNDER_REVIEW item, approves with comment | Status APPROVED; inspector notified; audit entry; original checkpoint results unchanged | ☐ |
| UAT-27 | QE confirm rejection | QE confirms rejection with comment | Status REJECTED; inspector notified; NG results still visible | ☐ |
| UAT-28 | Four-eyes | Submitter (with review rights) tries to approve own inspection | 403 blocked; another reviewer can decide | ☐ |
| UAT-29 | Revision flow | QE requests revision with comment; inspector edits and resubmits | New draft revision pre-filled; original record byte-identical; revision history shows both | ☐ |
| UAT-30 | Template configuration *(configured)* | QE edits checkpoint labels/criteria/rules in draft; QM publishes | New inspections use new version; old inspections still show old version; placeholders no longer drive behaviour | ☐ |
| UAT-31 | Auto-approve/reject *(configured)* | All-OK inspection; then NG inspection with ng_policy=REJECT; Grade outcomes per policy | APPROVED / REJECTED exactly per published rules with reasons recorded | ☐ |
| UAT-32 | Numeric checkpoint *(configured)* | Enter in-limit and out-of-limit measured values | In-limit PASS, out-of-limit NG per QE limits | ☐ |
| UAT-33 | Dashboard KPIs | QM opens dashboard after known test data | Today/approved/rejected/under-review counts, approval rate, NG Pareto, ageing reconcile with register search | ☐ |
| UAT-34 | Search & filters | Filter register by date, area, machine, part, batch, status, inspector, grade, barcode | Results match filters; inspector sees own records only | ☐ |
| UAT-35 | Reports R1–R10 | Generate each report in Excel and PDF with filters | Files download, figures reconcile to register, filters + generated-by/at shown, company name present | ☐ |
| UAT-36 | Formula-injection safety | Put `=2+2` style text in a remark; export Excel | Cell exported as inert text, not a formula | ☐ |
| UAT-37 | Admin user management | Admin creates inspector, assigns role, deactivates a user | New user logs in + forced password change; deactivated user cannot login/refresh; history preserved | ☐ |
| UAT-38 | Machine + QR administration | Admin/QM creates machine, downloads QR label PDF, replaces QR | Label prints with code/name/area; new QR validates; old QR rejected | ☐ |
| UAT-39 | Grade reference administration | QE uploads/replaces Grade A/B/C reference photo + criteria | Mobile grade screen shows updated references | ☐ |
| UAT-40 | Settings change | Admin changes a setting (e.g. lockout threshold); QM attempts edit | Change applies + audit-logged; QM read-only enforced | ☐ |
| UAT-41 | Notifications | Trigger submit, review decision, revision request, report ready | Correct role receives in-app notification with reference; unread count + mark-read work | ☐ |
| UAT-42 | Audit trail | QM opens Audit Logs after UAT-01…41 activity | Login, submit, review, publish, settings, report actions present with actor/time; no edit/delete option | ☐ |
| UAT-43 | Immutability | Attempt to edit/delete a submitted inspection as Admin (UI + API) | Refused for every role; correction only via revision | ☐ |
| UAT-44 | Session behaviour | Logout; reuse old token; let access token expire and continue | Logout revokes session; refresh rotation works; expired/reused refresh rejected | ☐ |
| UAT-45 | Close record | QE/QM closes an APPROVED and a REJECTED record | Status CLOSED; record read-only; still searchable/reportable | ☐ |

## 3. Defect log
| Defect ID | UAT case | Description | Severity | Fix build | Retest result |
|---|---|---|---|---|---|
| | | | | | |

## 4. Acceptance sign-off
Acceptance requires: all Must cases Pass (or formally waived below), no open
Critical/High defects, QE checkpoint/rule configuration approved by QM, and
production settings (company name, barcode patterns, retention) confirmed.

| Role | Name | Signature | Date | Decision (Accept / Accept with waivers / Reject) |
|---|---|---|---|---|
| Quality Engineer | | | | |
| Quality Manager | | | | |
| Administrator / IT | | | | |
| Plant / Operations representative | | | | |

**Waivers / known limitations accepted:** ______________________________________
(e.g. push notifications sandbox-only; Docker/Postgres
runtime verification pending — see `TRACEABILITY.md` gaps.)
