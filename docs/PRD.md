# Product Requirements Document (PRD)
## Digital First Piece Approval (FPA) Inspection Management System

| Field | Detail |
|---|---|
| Document status | Draft for review — not approved for production launch |
| Product | Digital FPA Inspection Management System |
| Owner / approver | Ajju (production launch, Phase 15, only with Ajju's explicit approval) |
| Intended users | Inspector, Quality Engineer (QE), Quality Manager (QM), Administrator |
| Platforms | Android-first mobile app; web dashboard; backend API |
| Stack | React Native + Expo + TypeScript (mobile), FastAPI + PostgreSQL + Alembic (backend), Docker, React + TypeScript (web dashboard) |
| Version | 0.1 — initial PRD |
| Date | 2026-12-26 |
| Data rule | No production data, no real customer/company secrets, and no credentials in this document, in seed data, or in the repository |

> **Placeholder warning — read first**
>
> This PRD deliberately does **not** invent plant-specific quality content.
> The following are placeholders until the company's Quality Engineer / Quality Manager provides and approves the real values:
>
> - The names, descriptions, methods, and acceptance limits of the 20 inspection checkpoints (shown as `CP-01` … `CP-20 — [QE TO CONFIGURE]`).
> - Accept / reject / review rules for surface Grades B and C.
> - Barcode symbologies, formats, length, check-digit, and validation rules for the internal, external, and bin-card barcodes.
> - Real machine/station names and IDs for the 41 machines/stations.
> - Company name, logo, plant name, and report letterhead.
> - Final record-retention period (7 years is a design target, subject to legal/customer confirmation).
>
> No placeholder may be treated as an approved quality requirement, and no inspection may be represented as a real production approval using placeholder configuration.

---

## Table of Contents

1. Problem and Background
2. Goals and Non-Goals
3. Scope and Non-Scope
4. Delivery Phases (0–15)
5. Personas, Roles, and Permission Matrix
6. User Journeys
7. System Context and Architecture Principles
8. Functional Requirements (FR-xxx)
9. Business Rules (BR-xxx)
10. Inspection Status Rules and State Machine
11. Mobile App — 28 Screens and Industrial UX
12. Web Dashboard
13. Reports (10 Types)
14. Notifications
15. Non-Functional Requirements
16. Security and Privacy Requirements
17. Audit, Retention, and Data Governance
18. Assumptions
19. Open Questions for the Company
20. Success Metrics
21. Acceptance Criteria
22. Requirement Traceability Matrix (Skeleton)
23. Risks and Dependencies
24. Phase Plan — Scope, Entry/Exit Criteria, Evidence (Detail)
25. Frontend Design — Screens, Navigation, State, Offline
26. Backend Design — Modules and Layers
27. API Design — Contracts, Versioning, Errors
28. Database Schema Design (Summary — LLD Has Detail)
29. Functionality Map and Business-Logic Implementation
30. Optimization Strategy (Every Layer)
31. Team-Proposed Advanced Improvements (Beyond Ajju PRD)
32. Glossary
33. References and Research Notes

---

## 1. Problem and Background

### 1.1 What First Piece Approval is

First Piece Approval (FPA) is the quality gate at the start of a production run, after a machine setup, mould/tool change, material/batch change, shift start, or other defined trigger: the first piece (or first few pieces, per the plant's control plan) is inspected against the approved drawing, specification, control plan, and reference samples before regular/mass production is authorised to continue. Its purpose is to catch setup, tooling, material, labelling, and process errors on the first piece rather than after hundreds or thousands of defective pieces have been produced.

A defensible FPA record therefore answers, without reconstruction after the fact:

- Which machine/station, area, part number, description, revision, and batch?
- Which labels/barcodes were physically present (internal, external, bin card)?
- Which checkpoint version was used, and what was the result (OK/NG) at each checkpoint?
- What surface grade was observed, against which reference photos/criteria?
- What photo evidence supports the result?
- Who inspected it, when, by what method (scan vs. manual entry), and who reviewed it if it was rejected or required review?
- What was the final backend-calculated status, and what is the unique inspection reference?

### 1.2 Current-state pain (paper records)

The plant's FPA process is paper-based. Typical, manufacturing-realistic failure modes of paper FPA records that this system must eliminate or materially reduce include:

1. **Illegible, incomplete, or missing records** — blank checkpoints, missing remarks for NG results, missing signatures/timestamps, sheets lost, damaged, or filed late.
2. **No enforced sequence** — checkpoints skipped, barcodes not verified, surface grade not recorded, yet the sheet is signed off.
3. **Weak traceability** — barcode values copied by hand (transcription errors), no scan timestamp/method/photo, no link between internal label, external label, and bin card.
4. **Silent alteration risk** — values overwritten or corrected on paper with no audit trail of who changed what, when, or why; an NG can be crossed out and rewritten as OK.
5. **Slow retrieval in audits and customer complaints** — finding the FPA record for a part/batch/machine/date means searching physical files; cross-referencing machine, inspector, checkpoint failures, or grade trends is manual.
6. **No timely escalation** — rejected or borderline first pieces wait for a QE to physically see the sheet; production may continue, or may wait unnecessarily, without a visible review queue or ageing.
7. **No usable quality analytics** — checkpoint-wise NG Pareto, machine-wise first-pass rate, repeat failures, and inspector/area trends cannot be produced reliably from paper.
8. **Version confusion** — when checkpoint lists or grade criteria change, paper forms in circulation may be obsolete, and historical records do not show which version was actually used.
9. **Photo evidence detached from the record** — photos, if taken at all, live on personal phones with no metadata, retention, or link to the inspection.

### 1.3 Product vision

Replace paper FPA records with a single digital system of record: an Android-first mobile app inspectors use at the machine (including offline), a FastAPI/PostgreSQL backend that is the sole source of truth for status and rules, and a web dashboard for QE/QM review, master-data management, search, KPIs, and reports. Every submitted inspection is uniquely referenced, immutable, photo-evidenced, barcode-traceable, and auditable for the full retention period.

### 1.4 Design principles

- **Backend is the source of truth.** The mobile app and dashboard never decide final approval status; the backend calculates and stores it.
- **Never show offline as approved.** A draft or queued upload is visibly `DRAFT` / `PENDING` until the backend confirms a status.
- **No silent change.** NG never silently becomes OK; submitted records are immutable; corrections are auditable revisions; barcode values are never silently overwritten.
- **Configuration, not code, for quality content.** Checkpoints, grade references, machines, and validation rules are database-driven and versioned, configured by authorised quality roles.
- **Built for the shop floor.** Large touch targets, gloves-friendly flows, high contrast, minimal typing, scan-first entry, and full offline draft capability.
- **No paid services.** No paid SMS/WhatsApp, no paid third-party dependencies for core function; notifications are in-app plus a push adapter exercised in sandbox mode.
- **Evidence for every claim.** Status, tests, and readiness are reported honestly (Implemented / Tested / Verified / Partial / Blocked); a failed gate is never reported as PASS.

---

## 2. Goals and Non-Goals

### 2.1 Goals

| # | Goal | How success is recognised |
|---|---|---|
| G-01 | Digitise 100% of in-scope FPA inspections across the 41 machines/stations (Moulding 29, Assembly–Online Inspection 7, Firewall Inspection 5) | Paper FPA forms retired for in-scope areas after approved launch |
| G-02 | Enforce a complete, sequenced inspection: machine → part/batch → 3 barcodes → 20 checkpoints → surface grade → evidence → review → submit | Zero submitted inspections with missing mandatory steps (backend-enforced) |
| G-03 | Make every inspection traceable by unique reference, machine, part, batch, barcode values, inspector, checkpoint version, grade, photos, and timestamps | Any record retrievable by search in under 1 minute |
| G-04 | Guarantee integrity: immutable submissions, auditable revisions, no silent NG→OK, no silent barcode overwrite | Audit log reconstructs every change; tamper attempts rejected and logged |
| G-05 | Work reliably offline on the shop floor with safe sync | Drafts and queued submissions survive app restart/connectivity loss; zero duplicate inspections from retries |
| G-06 | Give QE/QM a real-time review queue for rejected / review-required inspections | Median review turnaround measured and visible; ageing alerts in-app |
| G-07 | Provide KPIs and 10 report types (Excel + PDF) for quality management and audits | Reports generated from live data, formula-injection safe |
| G-08 | Meet enterprise security expectations (RBAC, object-level authorisation, token hygiene, OWASP API/mobile) | Security test evidence per phase gate |
| G-09 | Retain auditable records toward a 7-year target (subject to legal/customer confirmation) | Retention, backup, and restore procedures documented and tested |

### 2.2 Non-Goals

- Not a full QMS/MES/ERP: no production planning, inventory, dispatch, SPC charting, calibration management, NCR/CAPA workflow, PPAP submission, or supplier quality in this scope (see §3.2).
- Not a machine-control system: the app never starts/stops machines or interlocks production equipment.
- Not an automatic visual-inspection/AI defect-detection system: photos are evidence; judgement remains with the inspector/QE.
- Not a customer-facing portal.
- No paid messaging (SMS/WhatsApp) and no paid services of any kind.
- No production launch, real production data, or real company configuration without Ajju's approval and company-provided inputs (§19).

---

## 3. Scope and Non-Scope

### 3.1 In scope

1. **Mobile app (Android-first, React Native + Expo + TypeScript)** — 28 screens (§11), industrial large-touch UI, QR machine selection, barcode scanning, checkpoint inspection, surface grading with reference photos, photo evidence with compression, offline drafts, pending-upload queue, auto-sync, conflict detection.
2. **Backend API (FastAPI + PostgreSQL, Alembic migrations, Docker)** — authentication, RBAC + object-level authorisation, master data, checkpoint versioning, barcode traceability, status calculation, idempotent submission, review workflow, audit logs, notifications, reports.
3. **Web dashboard (React + TypeScript)** — KPIs, machine/checkpoint/user management, review queues, search/filters, inspection detail, reports.
4. **Master data** — 41 machines/stations across 3 areas, each with unique ID + QR code + active/inactive state; 20 configurable checkpoints with versioning; Grade A/B/C reference photos/criteria.
5. **Three-barcode traceability** — internal, external, bin card; scan metadata; manual entry with reason; audited correction.
6. **Workflow and statuses** — DRAFT, PENDING, SUBMITTED, APPROVED, REJECTED, UNDER_REVIEW, CLOSED (§10).
7. **Reports** — 10 types, Excel + PDF, formula-injection safe (§13).
8. **Notifications** — in-app; push via adapter in sandbox mode; no paid SMS/WhatsApp.
9. **Security, audit, retention** — §15–§17.

### 3.2 Out of scope (non-scope)

| Area | Explicitly excluded | Note |
|---|---|---|
| Production systems | MES, ERP integration, machine/PLC integration, production counting | Future integration only if separately approved |
| Wider QMS | NCR/CAPA/8D, calibration, MSA, SPC, PPAP, audit management, document control | FPA record may be referenced by those processes manually |
| Automated judgement | AI/ML defect detection, automatic grade assignment from photos | Photos are evidence only |
| Customer/supplier access | External portals, customer sign-off in-app | — |
| Paid channels | SMS, WhatsApp, paid push, paid storage/analytics | Push adapter sandbox only |
| iOS release | iOS build/store release | Codebase is cross-platform; Android-first delivery and testing |
| Hardware procurement | Devices, printers, scanners, network upgrades | Company responsibility; app must work with device camera |
| Legal/quality content | Checkpoint definitions, grade rules, retention legal sign-off | Company/QE/QM/legal provide; system enforces what is configured |
| Production launch | Go-live with real data/users | Phase 15 only, with Ajju's explicit approval |

---

## 4. Delivery Phases (0–15)

Each phase ends with a quality gate: requirements traced, tests executed with real output, security checks relevant to the phase, and honest status (Implemented / Tested / Verified / Partial / Blocked). A phase is not "done" on the basis of code existing alone.

| Phase | Name | Indicative content | Exit gate (summary) |
|---|---|---|---|
| 0 | Discovery & PRD | This PRD, open questions (§19), architecture decisions | PRD reviewed; placeholders and open questions acknowledged |
| 1 | Foundation | Repo structure, Docker, FastAPI skeleton, PostgreSQL, Alembic, CI, lint/type checks, health endpoint | Clean build from scratch; migrations up/down verified |
| 2 | Identity & RBAC | Login, short-lived access tokens, refresh rotation/revocation, password hashing, rate limiting, 4 roles, object-level auth | Auth/RBAC test suite passes, incl. negative tests |
| 3 | Master data | Areas, 41 machines/stations + QR + active/inactive, users, part master (as configured) | Seed is placeholder-only; CRUD + authorisation tested |
| 4 | Checkpoint & grade configuration | 20 checkpoints, versioning, effective dates, Grade A/B/C references | Historical-version pinning proven by test |
| 5 | Inspection core API | Draft → submit, status calculation, idempotency, immutability, revisions | State-machine and idempotency tests pass |
| 6 | Barcode traceability | 3 barcode types, scan metadata, manual-entry reason, audited correction, validation hooks | No-silent-overwrite tests pass |
| 7 | Photo evidence | Upload validation, compression, secure storage, DB metadata (not binaries) | Malicious/oversized upload rejection tested |
| 8 | Mobile app — core flow | 28 screens, industrial UI, QR/barcode scan, checkpoints, grade, review/submit | End-to-end flow on Android device/emulator verified |
| 9 | Offline & sync | Offline drafts, pending queue, auto-sync, conflict detection, retry/backoff | Airplane-mode and duplicate-submit scenarios tested |
| 10 | Review workflow & notifications | QE review queue, decisions, in-app notifications, push adapter (sandbox) | Review turnaround and notification delivery (sandbox) tested |
| 11 | Web dashboard | KPIs, management screens, review queues, search/filters, detail views | Role-based dashboard access tested |
| 12 | Reports | 10 report types, Excel + PDF, formula-injection safety | Report figures reconciled against seeded data |
| 13 | Hardening | OWASP API/mobile review, audit-log completeness, performance, accessibility pass | Security findings triaged; no critical open |
| 14 | Pilot readiness | UAT with placeholder→real configuration (company-provided), training material, backup/restore drill, runbook | UAT sign-off recorded; restore drill evidenced |
| 15 | Production launch | Go-live with real users/data/configuration | **Only with Ajju's explicit approval**; never automatic |

---

## 5. Personas, Roles, and Permission Matrix

### 5.1 Personas

**P-01 — Inspector (shop floor).** Works at moulding/assembly/firewall stations, often gloved, under time pressure to release production. Needs: fast login, scan-first entry, large OK/NG targets, clear progress, offline reliability, unambiguous status ("submitted and approved" vs. "saved on this device only"). Pain: paper forms, re-typing barcode values, hunting for QE sign-off.

**P-02 — Quality Engineer (QE).** Owns checkpoint content and grade criteria; reviews rejected/review-required inspections; investigates repeat NGs. Needs: review queue with full evidence (photos, barcode trace, checkpoint version), configuration with versioning, Pareto/trend reports. Pain: late paper escalation, no checkpoint-level data.

**P-03 — Quality Manager (QM).** Accountable for quality performance and audits. Needs: KPIs by area/machine/part, review ageing, compliance/audit exports, confidence that records are immutable and retrievable for years. Pain: audit preparation from paper files.

**P-04 — Administrator.** Manages users, roles, machines, and system configuration; does not make quality decisions. Needs: safe user/machine administration, activation/deactivation without deleting history, audit visibility. Pain: shared logins and untracked master-data changes on paper.

### 5.2 Roles (exactly four public roles)

`INSPECTOR`, `QUALITY_ENGINEER`, `QUALITY_MANAGER`, `ADMINISTRATOR`. There is no public self-registration; accounts are created by an Administrator (or QM where configured). Role checks are enforced in the backend on every request, together with object-level authorisation (e.g., an inspector can access only their own drafts; a QE can review inspections in their authorised scope). Hiding a button in the UI is never the enforcement mechanism.

### 5.3 Permission matrix

Legend: **●** allowed · **○** allowed for own/assigned scope only · **—** not allowed. Backend enforces every cell.

| Capability | Inspector | QE | QM | Administrator |
|---|:---:|:---:|:---:|:---:|
| Log in / manage own profile & password | ● | ● | ● | ● |
| Create inspection draft | ● | ● | — | — |
| Edit own draft (pre-submit) | ○ | ○ | — | — |
| Submit inspection | ○ (own) | ○ (own) | — | — |
| View own inspection history | ○ | ○ | — | — |
| View all inspections (search/filters) | — | ● | ● | ○ (support, read-only, if granted) |
| Review REJECTED / UNDER_REVIEW (approve/reject/close with remarks) | — | ● | ● | — |
| Create auditable revision/correction request on submitted record | ○ (request) | ● | ● | — |
| Configure checkpoints (new version) | — | ● | ● (approve/activate) | — |
| Configure Grade A/B/C references & criteria | — | ● | ● (approve/activate) | — |
| Manage machines/stations & QR codes | — | ○ (view) | ● | ● |
| Manage users & roles | — | — | ○ (view) | ● |
| Activate/deactivate machine or user | — | — | ● (machine) | ● |
| View KPIs / dashboard | ○ (own summary) | ● | ● | ○ (system) |
| Generate/export reports | ○ (own history) | ● | ● | ○ (system/audit) |
| View audit logs | — | ○ (inspection-related) | ● | ● |
| Manage notification templates/settings | — | — | ● | ● |
| System configuration (retention, limits) | — | — | ○ (view) | ● |

Notes:
- Separation of duties: an Administrator cannot approve/reject inspections or edit quality configuration content; a QM/QE cannot grant themselves Administrator rights.
- Self-review: whether a QE may review an inspection they personally submitted is an open question (OQ-14, §19); default design is to **prevent** self-approval of one's own rejected/review-required inspection unless QM overrides with recorded reason.
- Deactivation never deletes history: deactivated users/machines retain their historical records.

---

## 6. User Journeys

### 6.1 J-01 — Happy-path FPA (Inspector, online)

1. Inspector logs in (short-lived access token; refresh rotation in background).
2. Selects area (Moulding / Assembly–Online Inspection / Firewall Inspection).
3. Selects machine from list **or** scans the machine QR code; app confirms machine ID/name/area and active status.
4. Enters/selects part number, description, revision, batch (scan or select where configured; minimal typing).
5. Scans the three barcodes in guided order — internal, external, bin card — each scan shows the captured value, validation result, and requires a barcode photo where configured. Manual entry is available only with a mandatory reason.
6. Works through the 20 checkpoints (exact configured version pinned to this inspection): each is OK or NG, with remarks and optional/required photos per checkpoint configuration. Progress is always visible (e.g., 13/20).
7. Selects surface grade A/B/C against reference photos/criteria; adds grade evidence photo(s) as configured.
8. Reviews the evidence gallery; retakes blurred photos before submit.
9. Reviews the full summary: machine, part/batch, barcodes, checkpoint results (NGs highlighted), grade, photos, and any warnings.
10. Submits. Backend validates, calculates status, assigns the unique inspection reference, and returns it. App displays reference + status exactly as returned by the backend (e.g., APPROVED), and the inspection appears in history.

### 6.2 J-02 — NG / rejected first piece with QE review

1. As J-01, but one or more checkpoints are NG (remarks mandatory; photo mandatory where configured), or the grade/barcode validation triggers review-required rules.
2. On submit, backend calculates REJECTED or UNDER_REVIEW (per configured rules, §10) — the app never upgrades this locally.
3. QE/QM receive in-app notification (push via sandbox adapter); the inspection enters the review queue with ageing.
4. QE opens the full record: checkpoint version used, NG remarks/photos, barcode trace (value, timestamp, inspector, method, photo, validation), grade evidence.
5. QE records a decision with mandatory remarks: uphold rejection, approve under recorded concession/review decision (only if company rules permit — OQ-05), request correction/re-inspection, or close. Every decision is audited; original NG results remain visible and unchanged.
6. Inspector is notified of the outcome; production disposition itself (hold/release/rework) follows plant procedure outside the app, referenced by the inspection reference.

### 6.3 J-03 — Offline inspection and sync

1. Inspector starts/continues an inspection with no connectivity. Draft is stored on-device, clearly labelled `DRAFT — saved on this device only, not approved`.
2. On submit while offline, the inspection enters the pending-upload queue as `PENDING — waiting to upload, not approved`, with photos queued.
3. When connectivity returns, auto-sync uploads in order with retry/backoff; submission carries an idempotency key so retries cannot create duplicates.
4. Backend response replaces local state: unique reference + calculated status. If the backend detects a conflict (e.g., checkpoint version superseded, machine deactivated, duplicate batch rule), the item is flagged `conflict — needs attention` with a plain-language explanation; nothing is silently merged or overwritten.
5. Inspector can view queue, retry manually, and see per-item sync state at all times.

### 6.4 J-04 — QE configures a new checkpoint version

1. QE opens checkpoint management on the dashboard, clones the current version, edits placeholder→real names/methods/limits (company-provided), sets effective-from date/time.
2. QM approves/activates the version (per permission matrix). The previous version is retired for new inspections but remains readable forever.
3. New inspections pin the new version; historical inspections continue to display the exact version they used. In-flight drafts started under the old version are handled per BR-09.

### 6.5 J-05 — QM audit retrieval and reporting

1. QM searches by inspection reference, part number, batch, machine, date range, status, inspector, or barcode value.
2. Opens the record: full traceability, photos, audit trail, revisions, review decisions.
3. Exports the relevant report (Excel/PDF) for the audit/customer; export is formula-injection safe and itself audit-logged.

### 6.6 J-06 — Administrator onboards a machine/user

1. Administrator creates/activates a machine (unique ID, area, QR code generated for printing) or a user (role assigned, temporary credential flow).
2. Deactivation (machine maintenance, employee exit) blocks new use but preserves all history; every change is audit-logged.

---

## 7. System Context and Architecture Principles

| Component | Technology | Responsibilities |
|---|---|---|
| Mobile app | React Native + Expo + TypeScript, Android-first | Guided inspection flow, QR/barcode scanning, camera evidence, offline drafts/queue, sync |
| Backend API | FastAPI (Python), PostgreSQL, Alembic migrations, Docker | Source of truth: auth, RBAC, validation, status calculation, idempotency, audit, reports, notifications |
| Web dashboard | React + TypeScript | KPIs, review queues, master-data and checkpoint/grade management, search, reports |
| Photo storage | Secure file/object storage (no paid service); metadata in PostgreSQL | Compressed evidence images; DB stores metadata/keys/hashes, **not** image binaries |
| Notifications | In-app + push adapter (sandbox) | Review alerts, outcomes, ageing; no SMS/WhatsApp |

Architecture rules:

- **API contract first.** Mobile and dashboard consume versioned API contracts; response shapes are validated by automated tests. Breaking changes require a new API version.
- **Database-driven master data.** Areas, machines (41), checkpoints (20, versioned), grade references, and validation rules are data, not hard-coded screens.
- **Migrations only via Alembic.** No manual production schema edits; every migration is reversible or has a documented rollback.
- **Idempotency everywhere it matters.** Submission and photo upload accept idempotency keys; retries are safe.
- **Time discipline.** Server timestamps (UTC stored, plant timezone displayed) are authoritative for submitted records; device timestamps are recorded separately for scan/offline events and never silently substituted.
- **No secrets in repo.** Configuration via environment; seed data is placeholder-only and clearly marked.

---

## 8. Functional Requirements (FR-xxx)

Requirements are grouped by module. "Shall" = mandatory for the phase in which the requirement is scheduled (§22). Priority: **M** = must, **S** = should, **C** = could (within approved scope only).

### 8.1 Authentication, Users, and Authorisation

| ID | Requirement | Priority |
|---|---|---|
| FR-001 | The system shall authenticate users with username/employee ID + password; passwords shall be stored only as strong hashes (e.g., Argon2/bcrypt) and never logged or returned. | M |
| FR-002 | Access tokens shall be short-lived; refresh tokens shall rotate on use and be revocable (logout, password change, admin deactivation revokes sessions). | M |
| FR-003 | Login and sensitive endpoints shall be rate-limited with progressive lockout/backoff and audit-logged failures. | M |
| FR-004 | There shall be no public self-registration; Administrators create accounts and assign exactly one of the four roles. | M |
| FR-005 | Every API request shall enforce role-based access **and** object-level authorisation in the backend (e.g., own drafts only for inspectors). | M |
| FR-006 | Deactivating a user shall immediately block login/token refresh while preserving all historical records and attribution. | M |
| FR-007 | Users shall be able to change their own password; Administrators shall be able to force reset without seeing the password. | M |
| FR-008 | Sessions shall expire after a configurable inactivity period appropriate to shared shop-floor devices (value: OQ-15). | S |

### 8.2 Areas, Machines/Stations, and QR Codes

| ID | Requirement | Priority |
|---|---|---|
| FR-010 | The system shall maintain exactly the configured areas: Moulding, Assembly–Online Inspection, Firewall Inspection (extensible by Administrator/QM without code change). | M |
| FR-011 | The system shall maintain 41 machines/stations as database records — Moulding 29, Assembly–Online Inspection 7, Firewall Inspection 5 — with real names/IDs supplied by the company (placeholders until then). | M |
| FR-012 | Each machine/station shall have a unique, immutable ID, display name, area, and active/inactive status. | M |
| FR-013 | Each machine/station shall have a unique QR code encoding its ID (signed/opaque payload so a photocopied or guessed code cannot impersonate another machine without detection — design detail in Phase 3). | M |
| FR-014 | Inspectors shall select a machine by list (filtered by area, searchable) or by QR scan; scanning an inactive or unknown QR shall block inspection start with a clear message. | M |
| FR-015 | Inactive machines shall not accept new inspections but shall remain fully visible in history, search, and reports. | M |
| FR-016 | Machine create/edit/activate/deactivate shall be role-restricted (§5.3) and audit-logged with before/after values. | M |
| FR-017 | The dashboard shall provide printable QR labels (machine ID + name + area) for physical affixing at stations. | S |

### 8.3 Checkpoint Configuration and Versioning

| ID | Requirement | Priority |
|---|---|---|
| FR-020 | The system shall support 20 configurable inspection checkpoints per inspection template; seed content shall be placeholders `CP-01` … `CP-20 — [QE TO CONFIGURE]` with no invented names or limits. | M |
| FR-021 | Each checkpoint definition shall support, as configured by QE: sequence, name, description/instruction, inspection method, acceptance criterion/limit text, OK/NG result type, remarks requirement (optional/mandatory on NG/mandatory always), photo requirement (none/optional/mandatory on NG/mandatory always), and active flag. | M |
| FR-022 | Checkpoint sets shall be versioned with version number, author, approver, effective-from/to timestamps, and change reason; activating a new version shall retire the previous version for new inspections without altering history. | M |
| FR-023 | Every inspection shall pin and permanently display the exact checkpoint version (and per-checkpoint definition snapshot or immutable reference) used at submission. | M |
| FR-024 | Only QE (author) and QM (approve/activate) roles shall change checkpoint configuration; all changes shall be audit-logged. | M |
| FR-025 | The system shall prevent activation of a checkpoint version with missing mandatory configuration (e.g., unnamed checkpoint) unless explicitly marked placeholder/test configuration, which shall be visibly watermarked in UI and reports. | M |
| FR-026 | Checkpoint templates may vary by area/part family if the company requires it (OQ-03); the data model shall not hard-code a single global list in a way that prevents this. | S |

### 8.4 Surface Grade (A/B/C) Reference Configuration

| ID | Requirement | Priority |
|---|---|---|
| FR-030 | The system shall maintain Grade A, B, and C surface reference photos and criteria text, configured by QE and approved/activated by QM, with versioning equivalent to FR-022. | M |
| FR-031 | The mobile app shall display reference photos/criteria side-by-side with grade selection so the inspector compares the physical surface against the approved reference. | M |
| FR-032 | The system shall **not** encode any accept/reject/review rule for Grade B or C until the company provides it (OQ-04); until then, grade-to-status mapping shall be explicitly "unconfigured" and shall route to UNDER_REVIEW rather than guessing. | M |
| FR-033 | Every inspection shall record the selected grade, the reference version used, selector, timestamp, and grade evidence photo(s) as configured. | M |

### 8.5 Part, Batch, and Inspection Header

| ID | Requirement | Priority |
|---|---|---|
| FR-040 | Each inspection shall capture: area, machine/station, part number, part description, revision, batch/lot, inspector, and start timestamp; mandatory fields shall be backend-validated. | M |
| FR-041 | Part number/description/revision shall be selectable from configured master data where available, with controlled manual entry (reason required) where the company permits it (OQ-06). | M |
| FR-042 | The system shall warn (and, if configured, block) on a duplicate FPA for the same machine + part + batch within a configurable window, to prevent accidental double submission while allowing legitimate re-inspection after rejection (OQ-07). | M |
| FR-043 | Shift, mould/tool ID, material lot, and operator fields shall be supported as optional/configurable header fields pending company confirmation (OQ-08). | S |

### 8.6 Barcode Traceability (Internal, External, Bin Card)

| ID | Requirement | Priority |
|---|---|---|
| FR-050 | Each inspection shall capture three barcodes in guided order: (1) internal label, (2) external label, (3) bin card; each is a distinct, labelled step — values shall never be copied from one type to another by the system. | M |
| FR-051 | For each barcode the system shall store: raw value, barcode type, capture timestamp (device + server), inspector, capture method (scan/manual), symbology if detectable, validation result, and linked barcode photo. | M |
| FR-052 | Scanning shall use the device camera with on-screen guidance, torch support, and immediate decode feedback; failed decode shall offer retry before manual entry. | M |
| FR-053 | Manual entry shall require a mandatory reason (pick-list + free text, e.g., damaged label) and shall be visibly flagged as manual in the record, review screen, and reports. | M |
| FR-054 | Barcode format validation (symbology, length, prefix, check digit, part/batch cross-check) shall be configurable per barcode type; until the company supplies formats (OQ-09), validation shall be "format unconfigured" and shall not silently pass as validated. | M |
| FR-055 | A captured barcode value shall never be silently overwritten: correction before submit requires reason and retains the original value in the draft audit trail; correction after submit is only via auditable revision (FR-082). | M |
| FR-056 | The system shall detect and flag suspicious duplicates (e.g., identical internal barcode submitted for a different batch/machine) per configurable rules, routing to UNDER_REVIEW where configured. | S |
| FR-057 | Barcode photos shall be captured/stored as evidence linked to the specific barcode record (see §8.8). | M |

### 8.7 Checkpoint Execution

| ID | Requirement | Priority |
|---|---|---|
| FR-060 | The app shall present the 20 checkpoints in configured sequence with progress indication, one clear OK/NG decision per checkpoint, and the checkpoint instruction/criterion visible without leaving the screen. | M |
| FR-061 | NG results shall require remarks; photo requirements per checkpoint configuration (FR-021) shall be enforced before submission, in app and backend. | M |
| FR-062 | Inspectors shall be able to navigate back and change answers **within a draft**; every change is retained in the draft audit trail (original value, new value, timestamp). | M |
| FR-063 | The app shall prevent submission with unanswered checkpoints and shall list exactly which checkpoints are incomplete. | M |
| FR-064 | Measured-value entry (numeric reading vs. limits) shall be supported as a checkpoint type if QE configuration requires it (OQ-02); until then checkpoints are OK/NG + remarks + photos. | S |

### 8.8 Photo Evidence

| ID | Requirement | Priority |
|---|---|---|
| FR-070 | The system shall capture photos for: each barcode (FR-057), checkpoints (per configuration), surface grade, and general evidence; each photo is linked to exactly one inspection and one evidence slot. | M |
| FR-071 | Photos shall be compressed on-device (configurable max dimension/quality) before upload while retaining legibility of labels/defects; original capture metadata (timestamp, device, inspector, slot) shall be stored. | M |
| FR-072 | Photo binaries shall be stored in secure file/object storage; PostgreSQL shall store metadata only (storage key, hash, size, dimensions, MIME type, uploader, timestamps) — never image binaries as DB blobs. | M |
| FR-073 | Uploads shall be validated server-side: authenticated + authorised, MIME/extension allow-list, magic-byte check, size limit, image re-encode or sanitisation, and malware-scan hook where available without paid services. | M |
| FR-074 | Photo access shall require authentication and object-level authorisation; storage URLs shall be short-lived/signed or proxied through the API — never publicly guessable. | M |
| FR-075 | Inspectors shall be able to preview, retake, and delete photos **in draft only**; submitted photos are immutable (replacement only via revision with reason). | M |
| FR-076 | The review/dashboard views shall display photos with their slot label, capture time, and uploader, at thumbnail and full size. | M |

### 8.9 Submission, Status Calculation, Review, and Revisions

| ID | Requirement | Priority |
|---|---|---|
| FR-080 | On submit, the backend shall re-validate the complete inspection (machine active, header complete, 3 barcodes present, 20 checkpoints answered, remarks/photo rules, grade present, version validity) regardless of app-side checks. | M |
| FR-081 | The backend shall calculate and store the inspection status (§10) and assign a unique, human-readable inspection reference (format OQ-10); the app/dashboard shall display backend status verbatim. | M |
| FR-082 | Submitted inspections shall be immutable. Corrections shall create an auditable revision: original preserved, revised fields, reason, author, approver where required, and timestamps; the current view shall show revision history. | M |
| FR-083 | Submission shall be idempotent: a client-generated idempotency key per submission attempt-chain shall guarantee retries/double-taps/reconnects create exactly one inspection. | M |
| FR-084 | REJECTED and UNDER_REVIEW inspections shall enter the QE/QM review queue with reason codes, evidence, and ageing; reviewers shall record decision + mandatory remarks. | M |
| FR-085 | Review decisions shall never alter original checkpoint results; an NG remains NG in the record even if a subsequent review decision approves release under company rules. | M |
| FR-086 | Every status transition shall be audit-logged (actor, from→to, timestamp, reason, source: system/inspector/QE/QM). | M |
| FR-087 | Inspectors shall see their inspection history with reference, machine, part/batch, status, and review outcome; QE/QM shall search across all inspections (§12). | M |

### 8.10 Offline, Sync, and Conflict Handling

| ID | Requirement | Priority |
|---|---|---|
| FR-090 | The app shall support full offline draft creation/editing (machine/part/checkpoint/grade reference data cached from last sync, with cache age displayed). | M |
| FR-091 | Offline submissions shall enter a pending-upload queue (PENDING) with photos; the UI shall state plainly that pending is **not** approved and not yet received by the server. | M |
| FR-092 | Auto-sync shall upload queued items in order when connectivity returns, with retry, exponential backoff, and per-item state (queued/uploading/failed/conflict/done). | M |
| FR-093 | Drafts and queue shall survive app restart, device reboot, and app update; local storage shall be encrypted at rest where platform supports it. | M |
| FR-094 | Sync conflicts (superseded checkpoint version, deactivated machine/user, duplicate rule, server-side revision) shall be detected and surfaced for human resolution — never auto-merged, never silently overwritten. | M |
| FR-095 | Master-data cache shall refresh on login/connectivity and display staleness; inspections started on stale configuration shall follow BR-09. | M |

### 8.11 Dashboard, Search, and KPIs

| ID | Requirement | Priority |
|---|---|---|
| FR-100 | The web dashboard shall show KPIs: inspections today/shift, approved/rejected/under-review counts, first-pass approval rate, review queue size and ageing, pending-sync exceptions — filterable by area/machine/date. | M |
| FR-101 | The dashboard shall provide machine, checkpoint-version, grade-reference, and user management per the permission matrix. | M |
| FR-102 | Search/filters shall cover: inspection reference, date range, area, machine, part number, batch, status, inspector, reviewer, grade, checkpoint NG, and barcode value (any of the three types). | M |
| FR-103 | Inspection detail shall show the complete record: header, barcode trace, checkpoint results with version, grade + reference version, photos, status history, revisions, audit trail. | M |
| FR-104 | Dashboard access shall enforce the same backend RBAC/object-level rules as mobile; no dashboard-only back doors. | M |

### 8.12 Reports

| ID | Requirement | Priority |
|---|---|---|
| FR-110 | The system shall generate the 10 report types in §13 in Excel (.xlsx) and PDF, from live backend data with stated filters and generation timestamp. | M |
| FR-111 | Excel exports shall be formula-injection safe: cell values beginning with `=`, `+`, `-`, `@`, tab, or carriage return shall be escaped/neutralised; no exported cell shall execute as a formula. | M |
| FR-112 | Reports shall respect the requester's authorisation scope and shall be audit-logged (who, what, filters, when). | M |
| FR-113 | Large reports shall be generated asynchronously or paginated/streamed so the API remains responsive; download links shall be authenticated and short-lived. | S |

### 8.13 Notifications

| ID | Requirement | Priority |
|---|---|---|
| FR-120 | In-app notifications shall be generated for: review-required/rejected (to QE/QM), review decision (to inspector), ageing review items, sync conflicts (to inspector), and configuration activation (to affected roles). | M |
| FR-121 | Push notifications shall be implemented behind an adapter interface exercised in sandbox mode only; no paid SMS/WhatsApp/push service shall be used. | M |
| FR-122 | Notifications shall contain the inspection reference and status, never sensitive data beyond operational need, and shall deep-link to the authorised record. | M |
| FR-123 | Users shall see unread counts and mark notifications read; notification delivery/read state shall be stored server-side. | S |

### 8.14 Audit and Administration

| ID | Requirement | Priority |
|---|---|---|
| FR-130 | The system shall maintain an append-only audit log: actor, role, action, entity, before/after (or field-level diff), reason where required, timestamp, IP/device where available. | M |
| FR-131 | Audit logs shall not be editable or deletable through any application role, including Administrator. | M |
| FR-132 | Administrators shall manage system settings (session timeout, upload limits, retention target display) with audit logging; quality-content settings remain QE/QM-owned. | M |
| FR-133 | The system shall expose health/readiness endpoints and structured logs (no secrets/PII in logs) for operations. | M |

---

## 9. Business Rules (BR-xxx)

| ID | Rule |
|---|---|
| BR-01 | **Backend decides status.** Final status is calculated only by the backend from submitted data + active configuration. Client-computed status is display-only and never persisted as truth. |
| BR-02 | **NG cannot silently become OK.** After submission, checkpoint results are immutable. Review decisions, revisions, and re-inspections are separate, attributed records; the original NG remains visible forever. |
| BR-03 | **Submitted = immutable.** No role — including Administrator and QM — can edit a submitted inspection in place. Corrections are revisions (FR-082) preserving the original. |
| BR-04 | **Completeness gate.** An inspection cannot be submitted without: active machine, complete header, all 3 barcodes (scan or manual-with-reason), all 20 checkpoints answered with required remarks/photos, and a surface grade. Backend enforces even if the app is bypassed. |
| BR-05 | **Barcode integrity.** Each barcode value, method, timestamp, inspector, photo, and validation result is preserved. Manual entry requires reason and is flagged. Overwrite without trace is prohibited at every stage. |
| BR-06 | **Unconfigured ≠ passed.** Where validation or grade rules are unconfigured (placeholder phase), the system shall say so and route to UNDER_REVIEW; it shall never default to APPROVED on missing rules. |
| BR-07 | **Version pinning.** An inspection is judged and displayed against the checkpoint/grade-reference versions pinned at submission, even after newer versions activate. |
| BR-08 | **Idempotent submission.** One idempotency key ⇒ at most one inspection. Duplicate submissions return the original reference/status. |
| BR-09 | **Stale-configuration drafts.** A draft started under a since-retired checkpoint version may be submitted only if the version was effective at draft start and within a configurable grace window; otherwise the inspector must restart/refresh the draft with a clear explanation. (Grace window: OQ-11.) |
| BR-10 | **Offline honesty.** DRAFT and PENDING items shall never be labelled, coloured, counted, or reported as approved/submitted. KPIs and reports count only backend-confirmed inspections. |
| BR-11 | **Review requirement.** Any NG checkpoint, failed barcode validation, manual-entry flag (if configured), Grade B/C (until rules configured, FR-032), or duplicate suspicion (if configured) forces REJECTED or UNDER_REVIEW per §10 — never straight APPROVED. |
| BR-12 | **Separation of duties.** Administrators do not make quality decisions; quality roles do not administer accounts; self-approval of one's own review-required inspection is prevented by default (OQ-14). |
| BR-13 | **Deactivation preserves history.** Inactive machines/users/checkpoint versions remain readable in historical records, search, and reports. Nothing quality-relevant is hard-deleted through the application. |
| BR-14 | **Unique reference.** Every submitted inspection receives exactly one unique reference at first successful backend acceptance; references are never reused, including for rejected/closed inspections. |
| BR-15 | **Photo evidence integrity.** Submitted photos cannot be replaced/deleted in place; hashes are stored so alteration is detectable; access is authorised and logged for sensitive exports. |
| BR-16 | **Time authority.** Server time governs submitted/status timestamps; device capture times are retained as evidence and discrepancies beyond a threshold are flagged, not hidden. |
| BR-17 | **No paid channels, no secrets, no production data** in development/test environments; seed data is placeholder-only and visibly marked. |

---

## 10. Inspection Status Rules and State Machine

### 10.1 Statuses

| Status | Meaning | Set by | Visible as |
|---|---|---|---|
| `DRAFT` | Being prepared; on device and/or server draft; not submitted | Inspector (create/edit) | "Draft — not submitted, not approved" |
| `PENDING` | Submitted by inspector but not yet accepted by backend (offline queue / uploading / awaiting validation) | App queue → backend acknowledgement | "Pending upload — not approved" |
| `SUBMITTED` | Accepted by backend; status calculation/review routing in progress (transient) or awaiting configured routing | Backend | "Submitted — reference …" |
| `APPROVED` | Backend-calculated approval: all checkpoints OK, grade rule satisfied, barcodes valid, no review trigger | Backend (or QE/QM review decision recorded as such) | "Approved" + reference |
| `REJECTED` | Backend-calculated rejection (e.g., NG under configured reject rules) or QE/QM upheld rejection | Backend / QE / QM | "Rejected — QE review required/complete" |
| `UNDER_REVIEW` | Requires QE/QM decision (grade rule unconfigured/B/C, barcode issue, manual entry, duplicate suspicion, borderline rule) | Backend / QE / QM | "Under review" + ageing |
| `CLOSED` | Terminal: review completed, re-inspection superseded, or administratively closed with reason by QE/QM | QE / QM | "Closed" + reason |

### 10.2 Allowed transitions

| From | To | Trigger | Actor |
|---|---|---|---|
| — | DRAFT | Start inspection | Inspector/QE |
| DRAFT | DRAFT | Edit, add photos, correct barcode with reason | Owner |
| DRAFT | PENDING | Submit while offline / upload in progress | App |
| DRAFT | SUBMITTED | Submit online, backend accepts | Backend |
| PENDING | SUBMITTED | Sync succeeds, backend accepts (idempotent) | Backend |
| PENDING | DRAFT | Sync conflict requiring inspector correction (with explanation) | Backend + Inspector |
| SUBMITTED | APPROVED | All rules pass | Backend |
| SUBMITTED | REJECTED | Reject rule met (configured) | Backend |
| SUBMITTED | UNDER_REVIEW | Review trigger met / rule unconfigured | Backend |
| REJECTED | UNDER_REVIEW | QE/QM takes up review (if not already) | QE/QM |
| UNDER_REVIEW | APPROVED | Review decision approves (only where company rules permit; original results unchanged) | QE/QM |
| UNDER_REVIEW | REJECTED | Review decision upholds rejection | QE/QM |
| APPROVED / REJECTED / UNDER_REVIEW | CLOSED | Review complete, superseded by re-inspection, or closed with reason | QE/QM |
| Any submitted state | (same state + revision) | Auditable correction revision | QE/QM (inspector may request) |

Prohibited transitions (backend must reject + audit-log attempts): DRAFT/PENDING → APPROVED directly; REJECTED → APPROVED without recorded review decision; CLOSED → any state (reopen only via new linked inspection/revision process if company requires — OQ-12); any transition by an unauthorised role; any in-place edit of submitted data.

### 10.3 Status calculation inputs (backend, in order)

1. Completeness/validity gate (BR-04) — fail ⇒ submission refused with field-level errors (not a status).
2. Checkpoint results: any NG ⇒ REJECTED or UNDER_REVIEW per configured checkpoint severity (default until configured: UNDER_REVIEW with NG reason; never APPROVED).
3. Surface grade vs. configured grade rules: unconfigured/B/C ⇒ UNDER_REVIEW (FR-032).
4. Barcode validation: failed/unconfigured/manual (if configured) ⇒ UNDER_REVIEW (or REJECTED if company so configures).
5. Duplicate/suspicion rules ⇒ UNDER_REVIEW where configured.
6. Otherwise ⇒ APPROVED.

Exact reject-vs-review mapping is company configuration (OQ-05); the invariant that no trigger can yield APPROVED is not configurable.

---

## 11. Mobile App — 28 Screens and Industrial UX

### 11.1 The 28 screens

| # | Screen | Purpose |
|---|---|---|
| S01 | Splash | Branding placeholder, version, environment indicator (test vs. production) |
| S02 | Login | Employee ID + password, rate-limit messaging, show/hide password |
| S03 | Home / Dashboard (inspector) | Start inspection, my drafts, pending uploads, recent history, notifications badge |
| S04 | Area Selection | Moulding / Assembly–Online Inspection / Firewall Inspection (large cards with machine counts) |
| S05 | Machine Selection | Searchable list of active machines in area (29/7/5), inactive shown disabled with reason |
| S06 | Machine QR Scan | Camera scan with guidance; invalid/inactive QR handling |
| S07 | Machine Confirmation | Machine ID/name/area confirmation before proceeding |
| S08 | Part & Batch Details | Part number, description, revision, batch (+ configurable header fields) |
| S09 | Barcode — Internal Label | Scan/manual-with-reason, value + validation display, barcode photo |
| S10 | Barcode — External Label | As S09, external label |
| S11 | Barcode — Bin Card | As S09, bin card |
| S12 | Checkpoint List | 20 checkpoints, progress, OK/NG state per item, jump to incomplete |
| S13 | Checkpoint Detail | Instruction/criterion, OK/NG large targets, remarks, photo capture |
| S14 | Surface Grade Selection | Grade A/B/C selection with evidence photo |
| S15 | Grade Reference Viewer | Full-screen reference photos/criteria per grade (version shown) |
| S16 | Evidence Gallery | All photos by slot, preview/retake/delete (draft only), missing-evidence warnings |
| S17 | Review Summary | Complete pre-submit summary, NG/manual/unconfigured flags highlighted, edit shortcuts |
| S18 | Submission Result | Backend reference + status verbatim, or PENDING explanation if offline |
| S19 | My Inspections (History) | Own inspections, status filter, search by reference/part/batch |
| S20 | Inspection Detail | Full read-only record, status history, review outcome, revision history |
| S21 | Drafts | Saved drafts with age, machine/part, resume/delete (delete audited locally; server drafts per policy) |
| S22 | Pending Upload Queue | Per-item sync state, retry, conflict explanation and resolution entry |
| S23 | Sync & Conflict Resolution | Conflict detail, choices permitted by BR-09/FR-094, no silent overwrite |
| S24 | Notifications | In-app inbox, unread state, deep links |
| S25 | Review Queue (QE/QM mobile) | Rejected/under-review list with ageing (full review primarily on dashboard) |
| S26 | Review Detail & Decision (QE/QM mobile) | Evidence review, decision + mandatory remarks |
| S27 | Profile | Own details, role, change password, logout (revokes refresh token) |
| S28 | Settings & Help | Language/display options, cache/sync status, app version, help/support info, environment indicator |

### 11.2 Industrial UX requirements

- **Large touch targets** (minimum ~56dp primary actions), glove-friendly spacing, no precision gestures required for core flow.
- **High contrast**, readable in bright shop-floor lighting; status conveyed by text + icon + colour (never colour alone).
- **Scan-first, type-last:** QR/barcode scanning and pick-lists preferred; free text only where unavoidable (remarks, manual-entry reason).
- **One decision per screen** in the guided flow; persistent progress (step x of y, checkpoints n/20); back navigation without data loss.
- **Unambiguous status language:** DRAFT/PENDING explicitly "not approved"; APPROVED shown only from backend response with reference.
- **Error prevention:** confirm machine identity after QR scan; warn on duplicate batch; highlight NG/manual/unconfigured items at review.
- **Resilience:** autosave draft on every step; survive incoming call/app switch/restart; camera permission denial handled with manual-entry-with-reason path and clear guidance.
- **Accessibility:** scalable fonts, screen-reader labels on primary controls, sufficient contrast ratios (§15.5); language localisation framework ready (languages: OQ-16).

---

## 12. Web Dashboard

- **KPI home:** today's inspections, approval/rejection/under-review counts and rates, first-pass approval rate by area/machine, review queue + ageing buckets, top NG checkpoints, grade distribution, manual-entry rate, pending-sync exceptions. Date/area/machine filters; figures reconcile to inspection search (same backend queries).
- **Review queues:** REJECTED and UNDER_REVIEW worklists sorted by ageing, with filters (area, machine, part, reason), bulk assignment if required, and full evidence detail for decision-making.
- **Inspection search & detail:** FR-102/FR-103; export single-record PDF (audit-ready) with photos, traceability, status/revision/audit history.
- **Machine management:** 41 machines/stations, area filter, activate/deactivate, QR label printing (FR-017).
- **Checkpoint management:** version list, draft/clone/edit, compare versions, approve/activate, effective dates, placeholder watermarking.
- **Grade reference management:** A/B/C photos/criteria, versioning, activation.
- **User management:** create/deactivate, role assignment, force password reset, last-login/session revocation.
- **Reports centre:** 10 report types (§13), filter selection, Excel/PDF generation, download history.
- **Audit viewer:** searchable audit log (QM/Administrator; QE scoped), export.
- **Settings:** notification configuration, system limits, retention target display (read-only for QM).

---

## 13. Reports (10 Types)

All reports: Excel + PDF, filter header (date range, area, machine, part as applicable), generated-by/at, placeholder watermark when test configuration is included, formula-injection safe (FR-111), authorisation-scoped and audit-logged (FR-112).

| # | Report | Contents / primary filters |
|---|---|---|
| R-01 | Daily FPA Summary | Inspections per day/shift by area: total, approved, rejected, under review, closed, first-pass rate |
| R-02 | Machine-wise FPA Performance | Per machine/station (41): volume, approval rate, NG count, review ageing, last inspection |
| R-03 | Area-wise Quality Summary | Moulding vs. Assembly–Online Inspection vs. Firewall Inspection comparison and trend |
| R-04 | Checkpoint NG Pareto | NG count/rate by checkpoint (with version), ranked, % and cumulative % — placeholder names until configured |
| R-05 | Inspector Activity & Quality | Inspections per inspector, approval/rejection rates, manual-entry rate, average completion time (fair-use: process improvement, not punitive ranking without QM policy) |
| R-06 | Rejection & Review Ageing | Open REJECTED/UNDER_REVIEW items, age buckets, reviewer, reason codes, turnaround time |
| R-07 | Barcode Traceability Report | Search/export by internal/external/bin-card value: linked inspection, machine, part/batch, method, validation, corrections |
| R-08 | Surface Grade Distribution | Grade A/B/C counts/rates by area/machine/part/date, with reference version |
| R-09 | Part / Batch Inspection History | Complete FPA history for a part number and/or batch, including revisions and review decisions |
| R-10 | Audit & Compliance Export | Status transitions, revisions, configuration changes, exports, and audit events for a period — audit/customer evidence pack |

---

## 14. Notifications

- **Channels:** in-app (authoritative) + push adapter in sandbox mode. No SMS, no WhatsApp, no paid service.
- **Events:** FR-120. Each notification carries inspection reference, status, area/machine, and deep link; no unnecessary personal data.
- **Ageing reminders:** configurable thresholds for UNDER_REVIEW/REJECTED items (e.g., escalate QE → QM); thresholds are company configuration (OQ-13).
- **Failure honesty:** sandbox push delivery is never reported as real device delivery; in-app inbox is the record of notification.

---

## 15. Non-Functional Requirements

### 15.1 Performance

| ID | Requirement |
|---|---|
| NFR-01 | Core API reads (machine list, checkpoint template, inspection detail) p95 < 500 ms under expected plant load on reference deployment; submission p95 < 2 s excluding photo upload. |
| NFR-02 | Dashboard KPI/search pages load p95 < 2 s for 12 months of data with pagination; no unbounded result sets. |
| NFR-03 | Mobile guided flow remains responsive on mid-range Android devices (target device profile OQ-17); checkpoint navigation < 300 ms perceived. |
| NFR-04 | Photo compression targets legible evidence at a size that syncs over plant Wi-Fi/mobile data without blocking inspection flow (exact limits configurable). |
| NFR-05 | Reports for a 12-month range complete within 60 s or run asynchronously with progress/completion notification. |

### 15.2 Availability, Offline, and Reliability

| ID | Requirement |
|---|---|
| NFR-06 | Offline draft + queue functionality (FR-090–FR-095) with zero data loss on restart/reboot/update; tested in airplane mode. |
| NFR-07 | Backend deployment via Docker with health checks, automated DB backups, and a tested restore procedure (drill in Phase 14). |
| NFR-08 | Idempotency and transactional integrity: partial submissions never create half-inspections; photo metadata and inspection state stay consistent. |
| NFR-09 | Graceful degradation: dashboard/report failures never block mobile submission; notification failures never block status transitions. |

### 15.3 Scalability and Maintainability

| ID | Requirement |
|---|---|
| NFR-10 | Data model supports growth beyond 41 machines / 20 checkpoints / 3 areas by configuration, without schema redesign. |
| NFR-11 | Alembic migrations for all schema change; API versioning; automated tests (unit, API contract, integration, mobile flow) run in CI per phase gate. |
| NFR-12 | Structured logging, error tracking hooks (no paid service required), and runbook for common operations. |

### 15.4 Retention and Archival

| ID | Requirement |
|---|---|
| NFR-13 | Design target: retain inspections, photos, revisions, and audit logs for **7 years**, subject to legal/customer confirmation (OQ-18). Retention shall be configurable and shall not silently delete before the confirmed period. |
| NFR-14 | Archival/export path for records approaching retention limits, with integrity hashes verifiable after archive/restore. |
| NFR-15 | Backup retention and restore testing aligned to the confirmed record-retention policy. |

### 15.5 Accessibility and Usability

| ID | Requirement |
|---|---|
| NFR-16 | WCAG 2.1 AA-aligned contrast and target sizes for dashboard; mobile large-touch and scalable-text requirements (§11.2). |
| NFR-17 | Status and errors communicated in plain language with text + icon + colour; no colour-only meaning. |
| NFR-18 | Localisation-ready strings; final language set per OQ-16. |

### 15.6 Compatibility

| ID | Requirement |
|---|---|
| NFR-19 | Android-first: current and previous two major Android versions on company devices (confirm OQ-17); dashboard on current Chrome/Edge. |
| NFR-20 | Camera-based QR/barcode scanning without dedicated scanner hardware; external scanner support only if company requires (OQ-09). |

---

## 16. Security and Privacy Requirements

Aligned to OWASP API Security Top 10 and OWASP MASVS (mobile), verified per phase gate (Phase 13 hardening):

1. **Authentication:** hashed passwords (Argon2/bcrypt), short-lived access tokens, refresh-token rotation with reuse detection and revocation, rate limiting/lockout, secure token storage on device (platform keystore/keychain via Expo SecureStore or equivalent).
2. **Authorisation:** backend RBAC + object-level checks on every endpoint (FR-005); deny-by-default; negative tests for horizontal/vertical privilege escalation.
3. **Transport:** TLS everywhere outside local development; HSTS on dashboard/API; certificate validation never disabled in release builds.
4. **Input validation:** strict server-side validation and allow-lists; parameterised queries (ORM); output encoding; Excel formula-injection neutralisation (FR-111); PDF generation from escaped data.
5. **Upload security:** FR-073/FR-074 — type/magic-byte checks, size limits, re-encode/sanitise, authorised short-lived access, no executable content, storage outside web root.
6. **Abuse controls:** rate limiting on auth/submission/report endpoints; idempotency keys; audit-logged security events (failed logins, authorisation denials, export activity).
7. **Secrets:** environment-based configuration; no secrets, production data, or real credentials in repo, seed data, logs, or this PRD; placeholder data visibly marked.
8. **Mobile hardening:** encrypted local storage for drafts/tokens where supported, no sensitive data in logs/screenshots-by-default where configurable, root/jailbreak signals treated as risk input (not sole blocker) if company policy requires.
9. **Privacy:** collect only operationally necessary personal data (name/ID, role, inspection attribution); inspector-performance reporting governed by QM policy (R-05); no location tracking unless company explicitly requires and approves it (default: off; photo EXIF location stripped on upload).
10. **Dependency hygiene:** pinned dependencies, vulnerability scanning in CI, timely updates; no paid security service required.

---

## 17. Audit, Retention, and Data Governance

- **Audit log** (FR-130/FR-131): append-only; covers authentication events, master-data and configuration changes (before/after), inspection creation/submission/status transitions, barcode corrections, revisions, review decisions, photo replacement via revision, report generation/export, user/role changes, and settings changes.
- **Retention:** 7-year design target for inspections, photos, revisions, and audit logs, **subject to legal/customer confirmation** (OQ-18) — automotive/quality record expectations (e.g., ISO 9001 / IATF 16949-style retention tied to part life + customer-specific requirements) may require longer; the system must support the confirmed period without redesign.
- **Legal hold:** capability to flag records/batches exempt from any future archival/deletion process.
- **Data ownership:** company owns quality data; export (R-10, FR-112) available to authorised QM/Administrator without vendor lock-in; database and photo storage backup/restore documented.
- **Environments:** development/test use placeholder data only; production data never copied to lower environments without Ajju/company approval and anonymisation.

---

## 18. Assumptions

| # | Assumption | If wrong |
|---|---|---|
| A-01 | 41 machines/stations split Moulding 29 / Assembly–Online Inspection 7 / Firewall Inspection 5 is the initial master-data scope. | Machine seed/counts and dashboard groupings change; data model already supports it. |
| A-02 | 20 checkpoints apply per inspection (single template initially). | FR-026 template variation becomes mandatory; confirm via OQ-03. |
| A-03 | Three barcodes (internal, external, bin card) exist on every in-scope first piece. | Barcode steps become conditional per area/part (OQ-09). |
| A-04 | Inspectors have Android devices with cameras; plant connectivity is intermittent (hence offline-first drafts). | Device/connectivity plan revisited (OQ-17). |
| A-05 | QE owns checkpoint/grade content; QM approves activation; Administrator owns accounts/machines. | Permission matrix (§5.3) revised before Phase 2 completes. |
| A-06 | No paid services are available; push is sandbox-adapter only; no SMS/WhatsApp. | Notification design revisited only with explicit budget approval. |
| A-07 | 7-year retention is the planning target pending legal/customer confirmation. | Retention/backup/archive sizing changes (OQ-18). |
| A-08 | FPA triggers (shift start, setup/mould change, batch change, etc.) follow existing plant procedure; the app records the inspection, not the trigger policy. | Trigger field/workflow added if company requires (OQ-08). |
| A-09 | Company will supply real checkpoint content, grade rules/references, barcode formats, machine names/IDs, and logo before pilot (Phase 14). | Pilot remains on placeholder configuration and cannot be a production approval system. |

---

## 19. Open Questions for the Company

Answers are required from QE/QM/company (via Ajju) before the phase noted. Until answered, the safe defaults in this PRD apply (placeholder / UNDER_REVIEW / not approved).

| ID | Question | Needed before |
|---|---|---|
| OQ-01 | What are the real names, instructions, methods, and acceptance limits/criteria for each of the 20 checkpoints? | Phase 4 config / Phase 14 pilot |
| OQ-02 | Are any checkpoints measured-value (numeric + limits) rather than OK/NG? Which units/gauges? | Phase 4 |
| OQ-03 | Do checkpoint sets differ by area (Moulding/Assembly/Firewall), part family, or customer? | Phase 4 |
| OQ-04 | What are the Grade A/B/C reference photos, criteria, and accept/reject/review rules for B and C specifically? | Phase 4 / pilot |
| OQ-05 | Which findings cause REJECTED vs. UNDER_REVIEW? May QE/QM approve release despite NG/Grade B/C (concession), and under what authority/record? | Phase 5 |
| OQ-06 | Is there a part master (part number/description/revision) to load, or controlled manual entry? Who maintains it? | Phase 3 |
| OQ-07 | Duplicate-FPA rule: same machine+part+batch — warn, block, or allow re-inspection after rejection only? Time window? | Phase 5 |
| OQ-08 | Required header fields beyond part/batch: shift, mould/tool ID, material lot, operator, FPA trigger reason? | Phase 5 / Phase 8 |
| OQ-09 | Barcode details per type (internal/external/bin card): symbology, format/length/prefix/check digit, what the value encodes, cross-checks between the three, photo mandatory? | Phase 6 |
| OQ-10 | Inspection reference format (prefix, date/area/machine encoding, sequence)? Company/plant code? | Phase 5 |
| OQ-11 | Grace window for submitting drafts started under a retired checkpoint version? | Phase 9 |
| OQ-12 | Can CLOSED inspections be reopened, or is a new linked inspection always required? | Phase 10 |
| OQ-13 | Review ageing/escalation thresholds (QE → QM) and notification recipients per area/shift? | Phase 10 |
| OQ-14 | May a QE review their own submitted inspection? QM override rules? | Phase 2/10 |
| OQ-15 | Shared-device policy: session timeout, PIN/fast user switching, one inspector per device? | Phase 2/8 |
| OQ-16 | UI languages required (e.g., English/Hindi/other) for mobile and dashboard? | Phase 8/11 |
| OQ-17 | Target Android devices/models, OS versions, camera quality, plant Wi-Fi coverage, device ownership (company vs. personal)? | Phase 8 |
| OQ-18 | Confirm record-retention period (7-year target?) against legal, customer-specific, and QMS (ISO 9001/IATF 16949 if applicable) requirements; archival expectations? | Phase 13/14 |
| OQ-19 | Real machine/station names and IDs for all 41 stations; QR label size/placement; company name/logo/letterhead for app, dashboard, reports? | Phase 3 / Phase 14 |
| OQ-20 | Report formats/sign-off blocks required by customers/auditors; any mandated FPA form layout the PDF must mirror? | Phase 12 |

---

## 20. Success Metrics

Measured from backend data only (BR-10); baselines established during pilot (Phase 14) against paper process where feasible.

| Metric | Definition | Target direction |
|---|---|---|
| FPA digitisation rate | Digital FPA inspections ÷ total FPA events in scope | → 100% after approved launch |
| First-pass approval rate | APPROVED without review ÷ submitted, by area/machine/part | Trend + Pareto-driven improvement (no arbitrary target before baseline) |
| Checkpoint NG Pareto | NG rate by checkpoint (R-04) | Repeat top NGs have corrective action |
| Review turnaround | Median/p90 time SUBMITTED/UNDER_REVIEW → decision | Within company threshold (OQ-13) |
| Record completeness | Submitted inspections missing mandatory evidence | 0 (backend-enforced) |
| Manual barcode entry rate | Manual ÷ total barcode captures, by type/reason | Downward; spikes investigated (label quality) |
| Sync reliability | Queued items synced without conflict/loss; duplicate inspections created | ≥ 99.9% sync success; 0 duplicates |
| Retrieval time | Time to produce a complete record for audit/complaint | < 1 minute via search |
| System integrity | Silent alterations, unauthorised transitions, audit gaps | 0 |
| Inspector cycle time | Draft start → submit (excluding review wait) | ≤ paper process; measured, not assumed |

---

## 21. Acceptance Criteria

The system is acceptable for pilot (Phase 14) only when all applicable criteria are evidenced by executed tests/demonstrations — not by assertion. Production launch additionally requires Phase 15 approval by Ajju.

### 21.1 Functional acceptance

- [ ] AC-01: An inspector can complete J-01 end-to-end on Android: login → area → machine (list and QR) → part/batch → 3 barcodes → 20 checkpoints → grade → evidence → summary → submit → backend reference + status in history.
- [ ] AC-02: All 41 machines/stations exist as DB records (29/7/5) with unique IDs, QR codes, and active/inactive behaviour (FR-011–FR-015); placeholder naming is visibly marked until company data loads.
- [ ] AC-03: 20 checkpoints are configurable and versioned; a new version can be authored/approved/activated, and historical inspections still show the exact version used (FR-020–FR-025).
- [ ] AC-04: Grade A/B/C references display in-app; with B/C rules unconfigured, submission routes to UNDER_REVIEW, never APPROVED (FR-030–FR-033).
- [ ] AC-05: Each barcode capture stores value, timestamp, inspector, method, photo, and validation; manual entry requires reason; no silent overwrite is possible via UI or API (FR-050–FR-057).
- [ ] AC-06: NG without remarks (and without photo where configured) cannot be submitted — app and backend both block (FR-061, BR-04).
- [ ] AC-07: Backend calculates status per §10.3; prohibited transitions are rejected and audit-logged; NG remains visible after any review decision (FR-080–FR-086, BR-02).
- [ ] AC-08: Double-tap, retry, and offline-reconnect resubmission create exactly one inspection (FR-083, BR-08).
- [ ] AC-09: Submitted records cannot be edited in place by any role; corrections appear as revisions with original preserved (FR-082, BR-03).
- [ ] AC-10: Offline draft → PENDING queue → auto-sync works in airplane-mode testing; DRAFT/PENDING are never displayed or counted as approved; conflicts surface for resolution (FR-090–FR-095, BR-10).
- [ ] AC-11: QE/QM review queue, decision with mandatory remarks, and inspector notification work end-to-end (FR-084, FR-120).
- [ ] AC-12: Dashboard KPIs reconcile to search results; machine/checkpoint/user management respects the permission matrix (FR-100–FR-104).
- [ ] AC-13: All 10 reports generate in Excel + PDF; figures reconcile to seeded/known data; formula-injection payloads in remarks/barcodes export inertly (FR-110–FR-112).
- [ ] AC-14: In-app notifications fire for FR-120 events; push adapter operates in sandbox only; no SMS/WhatsApp/paid service is invoked.

### 21.2 Security, audit, and NFR acceptance

- [ ] AC-15: RBAC + object-level authorisation negative tests pass (inspector cannot see others' drafts, Administrator cannot approve, unauthenticated access denied) (FR-005).
- [ ] AC-16: Token expiry, refresh rotation/reuse detection, revocation on logout/deactivation, and login rate limiting are demonstrated (FR-002/FR-003/FR-006).
- [ ] AC-17: Malicious uploads (wrong type, oversized, disguised executable, path traversal) are rejected; photo access without authorisation is denied; DB contains metadata, not binaries (FR-072–FR-074).
- [ ] AC-18: Audit log captures §17 events, is append-only via the application, and reconstructs a full inspection lifecycle (FR-130/FR-131).
- [ ] AC-19: Performance targets (NFR-01–NFR-05) measured on reference deployment/device with recorded results.
- [ ] AC-20: Backup taken and restore drilled successfully; retention configuration matches the confirmed policy or the 7-year target is explicitly flagged unconfirmed (NFR-07/NFR-13).
- [ ] AC-21: Mobile 28 screens (§11.1) present and navigable; large-touch/contrast/status-language checks pass (§11.2).
- [ ] AC-22: No secrets, production data, or real company configuration in repo/seed/logs; placeholder content watermarked (BR-17).

---

## 22. Requirement Traceability Matrix (Skeleton)

Skeleton mapping requirement groups → delivery phase → primary test type. To be expanded to one row per FR/BR/NFR with test case IDs and evidence links as phases execute; a requirement is "Verified" only when its linked tests have run and passed.

| Requirement(s) | Module | Phase | Test type(s) |
|---|---|---|---|
| FR-001–FR-008 | Auth, users, RBAC | 2 | Unit, API integration, security (negative auth) |
| FR-010–FR-017 | Areas, machines, QR | 3 | API integration, dashboard E2E, QR scan device test |
| FR-020–FR-026 | Checkpoint config/versioning | 4 | API integration, version-pinning regression |
| FR-030–FR-033 | Grade references | 4 | API integration, mobile UI test |
| FR-040–FR-043 | Part/batch header | 5 (master: 3) | API integration, validation tests |
| FR-050–FR-057 | Barcode traceability | 6 | API integration, device scan test, audit-trail test |
| FR-060–FR-064 | Checkpoint execution | 8 (API: 5) | Mobile E2E, validation tests |
| FR-070–FR-076 | Photo evidence | 7 | Upload security tests, storage/metadata verification |
| FR-080–FR-087 | Submission/status/review/revisions | 5, 10 | State-machine tests, idempotency tests, API contract |
| FR-090–FR-095 | Offline/sync/conflicts | 9 | Airplane-mode E2E, restart/recovery, duplicate-submit |
| FR-100–FR-104 | Dashboard/search/KPIs | 11 | Dashboard E2E, KPI reconciliation |
| FR-110–FR-113 | Reports | 12 | Report reconciliation, formula-injection tests |
| FR-120–FR-123 | Notifications | 10 | Integration (in-app), sandbox push adapter test |
| FR-130–FR-133 | Audit/administration | 2–13 (continuous) | Audit-completeness tests, log review |
| BR-01–BR-17 | Business rules | 5–13 (per rule) | Rule-specific unit/API tests, negative tests |
| NFR-01–NFR-05 | Performance | 13 | Load/performance measurement |
| NFR-06–NFR-09 | Offline/reliability | 9, 13, 14 | Recovery, backup/restore drill |
| NFR-13–NFR-15 | Retention/archival | 13, 14 | Config verification, archive/restore test |
| NFR-16–NFR-20 | Accessibility/compatibility | 8, 11, 13 | Accessibility checklist, device matrix test |
| §16 (security) | OWASP API/mobile | 13 (continuous) | Security test suite, dependency scan, manual review |
| AC-01–AC-22 | Acceptance | 14 | UAT script execution with evidence |
| Phase 15 gate | Production launch | 15 | Ajju explicit approval record |

---

## 23. Risks and Dependencies

| Risk / dependency | Impact | Mitigation in this PRD |
|---|---|---|
| Company quality content (checkpoints, grade rules, barcode formats) delayed | Pilot cannot represent real approval | Placeholder discipline (BR-06, FR-025/FR-032); open questions tracked (§19) |
| Poor plant connectivity / device camera quality | Scan failures, sync backlog | Offline-first design, manual-entry-with-reason, compression, device confirmation (OQ-17) |
| Inspectors bypass or share logins | Attribution/audit failure | Fast login, session policy (OQ-15), audit visibility, QM process ownership |
| Scope creep into full QMS/MES | Delay, diluted FPA quality | Explicit non-scope (§3.2); changes require approval |
| Retention requirement exceeds 7 years (customer/QMS) | Compliance gap | Configurable retention, early legal confirmation (OQ-18) |
| Photo storage growth over retention period | Cost/capacity (no paid services) | Compression, capacity planning in Phase 13/14, archival path (NFR-14) |
| Production launch pressure before configuration/UAT | False approvals on placeholder rules | Phase 15 gate: Ajju approval only; placeholder watermarking |

---

## 24. Phase Plan — Scope, Entry/Exit Criteria, Evidence (Detail)

> Source: Ajju requirement (phased build, Phases 0–14, Phase 15 launch only with Ajju approval). This section expands §4; §4 remains the summary. No phase starts on invented quality content, and no phase is marked complete without the evidence listed. Status vocabulary: Implemented / Tested / Verified / Partial / Blocked — never PASS on a failed gate.

| Phase | Scope (in / out) | Entry criteria | Exit criteria | Evidence required |
|---|---|---|---|---|
| 0 Discovery & PRD | In: PRD, open questions, architecture decisions. Out: code | Ajju brief received | PRD reviewed; placeholders/OQs acknowledged | This PRD; OQ list (§19) routed to company |
| 1 Foundation | In: repo, Docker, FastAPI skeleton, PostgreSQL, Alembic, CI. Out: features | Phase 0 exit | Clean build from scratch; migrations up/down | Build log, migration test output, health-endpoint check |
| 2 Identity & RBAC | In: login, tokens, refresh rotation/revocation, hashing, rate limit, 4 roles, object-level auth. Out: SSO | Phase 1 exit; OQ-14/15 defaults accepted | Auth + RBAC negative tests pass | Test report (incl. privilege-escalation attempts rejected) |
| 3 Master data | In: areas, 41 machines (29/7/5) + QR + active/inactive, users, part master hook. Out: real names/IDs until company supplies | Phase 2 exit | CRUD + authorisation + QR uniqueness tested | Seed report marked placeholder; API test output |
| 4 Checkpoint & grade config | In: 20 checkpoints, versioning, Grade A/B/C references. Out: real checkpoint/grade content | Phase 3 exit | Version pinning proven; placeholder watermark works | Version-pinning regression test |
| 5 Inspection core API | In: draft→submit, status calculation, idempotency, immutability, revisions. Out: mobile UI | Phase 4 exit; OQ-05/07/10 defaults accepted | State-machine + idempotency tests pass | Transition-matrix test report |
| 6 Barcode traceability | In: 3 barcodes, scan metadata, manual reason, audited correction, validation hooks. Out: real formats | Phase 5 exit | No-silent-overwrite tests pass | Audit-trail test output |
| 7 Photo evidence | In: upload validation, compression contract, secure storage, DB metadata. Out: AI analysis | Phase 5 exit | Malicious/oversized uploads rejected; DB has no binaries | Upload-security test report; schema check |
| 8 Mobile core flow | In: 28 screens, industrial UI, QR/barcode scan, checkpoints, grade, submit. Out: iOS release | Phases 5–7 APIs stable | J-01 end-to-end on Android verified | Device/emulator run record, screenshots |
| 9 Offline & sync | In: offline drafts, pending queue, auto-sync, conflicts. Out: peer-to-peer sync | Phase 8 exit | Airplane-mode, restart, duplicate-submit scenarios pass | Offline test script results |
| 10 Review & notifications | In: QE queue, decisions, in-app notifications, push adapter sandbox. Out: SMS/WhatsApp | Phase 5 exit | Review turnaround + sandbox notification tested | Queue/ageing test output |
| 11 Web dashboard | In: KPIs, management, review queues, search/filters. Out: customer portal | Phases 3–5, 10 APIs stable | Role-based dashboard access; KPI reconciliation | E2E test report; KPI vs search reconciliation |
| 12 Reports | In: 10 reports, Excel+PDF, formula-injection safety. Out: BI tool | Phase 11 exit | Figures reconcile to known data; injection payloads inert | Report reconciliation sheet; injection test |
| 13 Hardening | In: OWASP API/mobile, audit completeness, performance, accessibility. Out: paid security services | Phases 8–12 exit | No critical findings open; NFRs measured | Security findings register; performance results |
| 14 Pilot readiness | In: UAT, real config load (company-provided), training, backup/restore drill, runbook. Out: production launch | Company inputs (§19) received; Phase 13 exit | UAT sign-off; restore drill evidenced | UAT record; restore-drill log |
| 15 Production launch | In: go-live real users/data/config. Out: everything else | Phase 14 exit **+ Ajju explicit approval** | Launch checklist signed | Ajju approval record — never automatic |

**Phase discipline (all phases):** requirements traced (§22) before coding; API contract tests before client integration; security negative tests with every authorisation change; honest status reporting with commit hash, exact commands, and real test output as evidence.

---

## 25. Frontend Design — Screens, Navigation, State, Offline

> Source: Ajju requirement (React Native + Expo + TS, Android-first, 28 screens, industrial UI, offline). Team-improvement items inside this section are tagged inline.

### 25.1 Mobile (React Native + Expo + TypeScript)

- **Screens:** the 28 screens S01–S28 (§11.1). Guided inspection is a linear stack: Area → Machine (list/QR) → Confirm → Part/Batch → Barcode ×3 → Checkpoints → Grade → Evidence → Summary → Result. Home, History, Drafts, Pending Queue, Notifications, Profile/Settings are tab-level destinations; QE review screens (S25–S26) render only for QE/QM roles (backend still enforces).
- **Navigation:** typed navigation (route params typed end-to-end); deep links from notifications to inspection detail/review; back navigation never discards draft data; hardware-back on summary returns to editing, not exit; submission result is not back-navigable into an editable state.
- **State management:** server state (master data, history, notifications) via a query/cache layer with explicit staleness display; inspection-draft state in a dedicated store persisted to encrypted local storage on every step (autosave); auth state in secure storage; no business-rule decisions (status, validation pass/fail) computed as truth on client — client checks are UX hints only, backend re-validates (BR-01/BR-04).
- **Offline:** cached master data (areas, machines, checkpoint/grade versions) with cache-age banner; drafts + pending-upload queue persisted across restart/reboot/update (FR-093); sync engine with ordered upload, retry/backoff, per-item state, conflict surfacing (FR-092/FR-094); DRAFT/PENDING language always "not approved" (BR-10).
- **Forms & input:** scan-first, pick-lists over typing, large OK/NG targets (~56dp+), remarks required on NG enforced in UI and backend, camera permission-denial path to manual-entry-with-reason.
- **Design system:** shared tokens/components (status chips with text+icon+colour, progress header, evidence thumbnails), high contrast, scalable fonts, localisation-ready strings (OQ-16).

### 25.2 Web dashboard (React + TypeScript)

- **Screens:** KPI home, review queues, inspection search/detail, machine management + QR printing, checkpoint-version management, grade-reference management, user management, reports centre, audit viewer, settings (§12).
- **Navigation/state:** role-aware routing (route guards mirror, never replace, backend RBAC); URL-encoded filters so searches are shareable/bookmarkable; server-state caching with invalidation on mutation; tables paginated server-side.
- **Shared contract:** mobile and dashboard consume the same versioned API (§27) and shared TypeScript types generated/derived from the API schema to prevent contract drift. *[Team improvement — value: fewer integration bugs; phase: 1/8/11; risk: low, generation tooling must stay free/open-source.]*

---

## 26. Backend Design — Modules and Layers

> Source: Ajju requirement (FastAPI + PostgreSQL + Alembic + Docker, backend as source of truth).

### 26.1 Layers (dependencies point inward only)

1. **API layer** — FastAPI routers, request/response schemas (Pydantic), auth dependencies, rate limiting, error mapping (§27). No business logic in routers beyond delegation.
2. **Service/domain layer** — business rules (BR-01–BR-17), status calculation, review routing, revision logic, idempotency, notification triggers. Pure, unit-testable functions where possible.
3. **Repository/data layer** — SQLAlchemy models + queries, transactions, locking where needed (e.g., sequence/reference assignment, idempotency). No raw string-concatenated SQL.
4. **Infrastructure adapters** — photo storage, push-notification adapter (sandbox), report generators (Excel/PDF), clock/ID generation. Interfaces defined in domain; implementations swappable without touching rules.

### 26.2 Modules

| Module | Responsibility |
|---|---|
| `auth` | Login, hashing, access/refresh tokens, rotation/revocation, rate limiting, sessions |
| `users` | Accounts, roles, activation/deactivation, password reset |
| `master_data` | Areas, machines/stations + QR, part master |
| `configuration` | Checkpoint versions, grade references, validation-rule config, activation workflow |
| `inspections` | Drafts, submission, status calculation, reference assignment, history/search |
| `barcodes` | Three-barcode capture records, validation hooks, correction/revision linkage |
| `evidence` | Photo upload validation, metadata, signed/proxied access, hash integrity |
| `review` | Review queues, decisions, ageing/escalation |
| `revisions` | Auditable corrections preserving originals |
| `notifications` | In-app inbox, push adapter (sandbox), ageing reminders |
| `reports` | 10 report types, Excel/PDF, formula-injection safety, async generation |
| `audit` | Append-only audit log writer + scoped reader |
| `ops` | Health/readiness, structured logging, settings |

Cross-cutting: every mutating service call writes audit entries in the same transaction as the change; authorisation (role + object-level) is checked in the service layer, not only in routers, so no entry point can bypass it.

---

## 27. API Design — Contracts, Versioning, Errors

> Source: Ajju requirement (contract enforcement with automated response validation).

- **Style:** REST/JSON over HTTPS, resource-oriented: `/api/v1/auth/*`, `/api/v1/machines`, `/api/v1/checkpoint-versions`, `/api/v1/grade-references`, `/api/v1/inspections`, `/api/v1/inspections/{id}/submit`, `/api/v1/inspections/{id}/revisions`, `/api/v1/reviews`, `/api/v1/evidence`, `/api/v1/notifications`, `/api/v1/reports`, `/api/v1/audit-logs`, `/api/v1/users`, `/api/v1/health`.
- **Contracts:** OpenAPI schema is the contract; request/response schemas are explicit (no untyped dicts); automated contract tests validate response shapes in CI; clients use generated/derived types (§25.2). Unknown fields are rejected or ignored per documented policy, never silently persisted.
- **Versioning:** URI version (`/api/v1`); additive changes within v1; breaking changes require `/api/v2` with a deprecation window so older mobile builds keep working during rollout. Mobile sends app version header; backend can return a clear "upgrade required" error for unsafe old versions.
- **Idempotency:** `Idempotency-Key` header required on submission and evidence upload; replay returns original result (BR-08); key scoped to user + endpoint, retained long enough to cover offline retry windows.
- **Pagination/filtering/sorting:** cursor or page pagination with explicit max page size on every list; filter parameters allow-listed; sort fields allow-listed; totals only where cheap/justified.
- **Errors:** consistent envelope — machine-readable `code`, human-readable `message`, field-level `details[]`, `request_id` for support correlation. Status codes: 400 validation, 401 unauthenticated, 403 forbidden (authorisation), 404 not found/not visible, 409 conflict (duplicate, stale version, state transition), 422 business-rule violation, 429 rate-limited, 5xx server (no internal detail leaked). Error messages never reveal whether an object exists to a user who may not see it.
- **Concurrency:** optimistic concurrency (`version`/ETag) on configuration and draft updates; conflicts return 409 with current state summary — never last-write-wins silently.
- **Timestamps/IDs:** UTC ISO-8601 in API, plant timezone in UI; opaque UUIDs for internal IDs plus human inspection reference (OQ-10); machine QR payload is signed/opaque (FR-013).

---

## 28. Database Schema Design (Summary — LLD Has Detail)

> Source: Ajju requirement (PostgreSQL, Alembic, DB-driven master data, photo metadata not binaries). This is summary level; table/column detail, ERD, and migration plan belong in the LLD. No real company data in seed; placeholders marked.

### 28.1 Core tables (indicative)

| Table | Purpose / key relations |
|---|---|
| `users`, `roles` (or role enum + `user_roles`) | Accounts, hashed password, role, active flag, token revocation epoch |
| `refresh_tokens` | Hashed token, user FK, rotation family, expiry, revoked-at (reuse detection) |
| `areas` | Moulding / Assembly–Online Inspection / Firewall Inspection |
| `machines` | 41 stations: unique code, name, area FK, QR payload hash, active flag |
| `parts` | Part number/description/revision master (if company supplies, OQ-06) |
| `checkpoint_versions` | Version no., status (draft/active/retired), effective range, author/approver, change reason |
| `checkpoints` | 20 rows per version: sequence, name/instruction/criterion (placeholder until QE config), remarks/photo rules |
| `grade_reference_versions`, `grade_references` | A/B/C criteria text + reference-photo metadata FKs, versioned like checkpoints |
| `inspections` | Header: reference (unique), machine/area/part/batch, inspector FK, checkpoint-version FK, grade + grade-version FK, status, idempotency key (unique per user), timestamps |
| `inspection_checkpoint_results` | Per-checkpoint OK/NG, remarks, checkpoint FK (pinned version), answered-at |
| `barcode_captures` | Inspection FK, type (internal/external/bin_card), value, method, reason, validation result, captured-at (device/server), photo FK |
| `evidence_photos` | Metadata only: storage key, hash, size, MIME, dimensions, slot type, inspection FK, uploader, timestamps |
| `status_history` | Inspection FK, from→to, actor, reason, source, timestamp |
| `review_decisions` | Inspection FK, reviewer, decision, remarks, timestamp |
| `revisions`, `revision_changes` | Correction header (reason, author, approver) + field-level old/new values |
| `notifications` | Recipient, type, inspection FK, read state, created-at |
| `audit_logs` | Append-only: actor, action, entity, before/after JSONB diff, reason, IP/device, timestamp |
| `report_exports` | Requester, type, filters, file metadata, generated-at (audit of exports) |
| `system_settings` | Key/value config (timeouts, limits, retention target) with audit |

### 28.2 Relations, constraints, indexes (principles)

- **Integrity in DB, not only app:** FKs everywhere; `UNIQUE` on machine code, inspection reference, `(user_id, idempotency_key)`, checkpoint `(version_id, sequence)`, barcode `(inspection_id, type)` for the current capture; `CHECK` constraints on status/result/method enums; `NOT NULL` on mandatory header fields; status-transition legality enforced in service layer + tested, with DB checks as backstop where feasible.
- **Immutability support:** submitted inspection rows are never updated in place by application code paths; corrections insert `revisions`; audit/status-history tables are insert-only (revoke UPDATE/DELETE from app role where deployment permits).
- **Indexes (decision by query pattern + EXPLAIN, §30.3):** inspections by `(status, created_at)`, `(machine_id, created_at)`, `(part_number, batch)`, `(inspector_id, created_at)`, reference unique; barcode value lookup per type for traceability search; checkpoint results `(checkpoint_id, result)` for NG Pareto; notifications `(recipient_id, read_at, created_at)`; audit `(entity_type, entity_id, created_at)`. No speculative index without a query that needs it.
- **Types:** `timestamptz` (UTC) for all timestamps; enums or check-constrained text for statuses; JSONB only for audit diffs/flexible config, never as a substitute for relational core data; photo binaries never in DB (FR-072).
- **Migrations:** Alembic only, reversible or documented rollback, tested up/down in CI (Phase 1 gate); seed data idempotent and placeholder-marked.

---

## 29. Functionality Map and Business-Logic Implementation

### 29.1 Functionality map (what the system does, end to end)

Login/session → area/machine selection (list/QR) → part/batch header → 3-barcode capture → 20-checkpoint execution → surface grading vs references → photo evidence → review summary → idempotent submit → backend status calculation → QE review (rejected/review-required) → notifications → history/search → dashboard KPIs/management → 10 reports → audit/retention. Offline draft/queue/sync wraps the mobile half; RBAC + object-level auth wraps every API call. (Detail: FR-001–FR-133, §8; journeys §6.)

### 29.2 Status calculation (implementation logic)

Executed only in backend service layer, in one transaction with status-history + audit writes:

```text
submit(inspection, idempotency_key):
  if idempotency_key seen -> return original reference + status        # BR-08
  validate completeness (BR-04) -> field errors, no status change
  pin checkpoint_version + grade_reference_version                     # BR-07
  triggers = []
  if any checkpoint NG:            triggers += NG (severity from config)
  if grade in {B,C} and no rule:  triggers += GRADE_RULE_UNCONFIGURED # FR-032
  if grade rule says review/reject: triggers += GRADE
  if barcode validation failed/unconfigured/manual-flagged: triggers += BARCODE
  if duplicate/suspicion rule hit: triggers += DUPLICATE
  status = APPROVED      if triggers empty
           REJECTED      if any trigger configured as reject (OQ-05)
           UNDER_REVIEW  otherwise                                     # BR-06/BR-11
  assign unique reference (BR-14); write status_history + audit; notify per FR-120
```

Invariant (not configurable): any trigger ⇒ never APPROVED. Default until company configures severity: NG/grade/barcode triggers → UNDER_REVIEW (safe side), never silent approval.

### 29.3 NG rules, review routing, revisions, idempotency

- **NG rules:** NG requires remarks (+ photo per checkpoint config) before submit; NG result rows are immutable after submit; review can approve release only as a separate recorded decision where company rules permit (OQ-05) — the NG itself never flips (BR-02/FR-085).
- **Review routing:** REJECTED/UNDER_REVIEW → QE queue (area-scoped if configured), ageing tracked, escalation QE→QM at configured thresholds (OQ-13), self-review blocked by default (OQ-14), decision + mandatory remarks → APPROVED/REJECTED/CLOSED per §10.2.
- **Revisions:** correction = new revision record (field-level old/new, reason, author, approver where required); original + all revisions readable; current view shows latest with history; barcode corrections follow the same path after submit (FR-055/FR-082).
- **Idempotency:** client-generated key per submission chain; unique constraint `(user, key)`; retries/double-tap/reconnect return original outcome; evidence uploads similarly keyed per slot.
- **State machines:** inspection lifecycle (§10.2 transition table is normative; illegal transitions → 409 + audit), checkpoint/grade version lifecycle (`DRAFT → ACTIVE → RETIRED`, one active per template), sync-item lifecycle (`QUEUED → UPLOADING → DONE / FAILED(retry) / CONFLICT`), notification lifecycle (`UNREAD → READ`). Each machine has exactly one owning module (§26.2) and transition tests.

---

## 30. Optimization Strategy (Every Layer)

> Source: Ajju requirement (optimization at every layer). Rule: optimize from measurement (profiling, EXPLAIN, device testing), not speculation; no optimization may weaken integrity, authorisation, or audit.

### 30.1 Frontend (mobile + dashboard)

- **Rendering:** memoised list rows/components, stable keys, avoid re-rendering the 20-checkpoint list on single-answer change; dashboard charts render aggregated API data, never raw row dumps.
- **List virtualization:** virtualized lists for machine list, history, review queue, search results; server-side pagination behind them.
- **Image handling:** on-device resize/compress before upload (FR-071), thumbnail generation for gallery/dashboard, lazy-load full-size photos, cache thumbnails with size-bounded cache; guided capture overlay to reduce retakes (see §31).
- **Bundle/startup:** code-splitting/lazy routes on dashboard; mobile bundle analysis in CI, tree-shaking, no heavy dependency without justification (also serves no-paid-services constraint); splash→home path kept minimal, master-data sync in background.
- **Network:** request deduplication, cache with staleness labels, delta/conditional refresh of master data (version/ETag), compressed payloads.

### 30.2 Backend

- **Async:** FastAPI async endpoints + async DB access where it measurably helps; blocking work (report generation, image processing, PDF) offloaded to background jobs.
- **Pagination:** mandatory on all lists (§27); no endpoint returns unbounded history/audit data.
- **Caching (only where justified):** short-TTL cache for active checkpoint/grade configuration and machine list (invalidated on activation/change); never cache authorisation decisions or inspection status as truth.
- **Background jobs:** report generation, ageing/escalation sweeps, notification dispatch, archival candidates — idempotent, retryable, observable; job failure never blocks submission (NFR-09).
- **Payload discipline:** response schemas include only needed fields; photo bytes never travel through JSON APIs (signed/proxied access, FR-074).

### 30.3 SQL optimization

- **Query patterns first:** design queries per screen/report (KPI aggregates, Pareto, ageing, traceability lookup), then index to match (§28.2); avoid N+1 via eager loading/joins verified in tests.
- **EXPLAIN-based decisions:** every new index or heavy query ships with `EXPLAIN (ANALYZE)` evidence on realistic data volume in the phase record; sequential scans on large tables in hot paths are treated as defects.
- **Aggregation:** KPI/Pareto computed with indexed `GROUP BY` in DB, not by loading rows into app memory; materialised/summary tables only if measurement proves need, with refresh correctness tests.
- **Transactions:** short transactions; status calculation + audit + history in one transaction; no external calls (storage/push) inside DB transactions.

### 30.4 Database optimization, archival, retention

- **Indexing:** composite indexes ordered by selectivity/query pattern; partial indexes for open review queue (`status IN (REJECTED, UNDER_REVIEW)`) and unread notifications; periodic index-usage review, drop unused indexes via migration.
- **Growth management:** inspections/photos/audit are append-heavy; partition-by-time considered only when volume measurement justifies it (LLD decision), not by default.
- **Archival/retention:** retention target 7 years subject to legal confirmation (NFR-13/OQ-18); archival moves cold records/photos to cheaper storage with hashes + retrievability preserved; legal-hold flag exempts records; no silent deletion.
- **Operations:** automated backups + restore drills (Phase 14), connection pooling, slow-query logging reviewed per phase gate.

---

## 31. Team-Proposed Advanced Improvements (Beyond Ajju PRD)

> Traceability rule (Ajju instruction): every addition beyond the original PRD is marked **Source: Team improvement**; items already in Ajju's requirement are marked **Source: Ajju requirement** and listed here only where this section extends them. No team improvement invents quality rules, breaks core requirements, uses paid services, or deploys to production. Each item: value, phase, risk. Adoption beyond pilot scope requires Ajju approval.

| # | Improvement | Source | Value | Phase | Risk / guardrail |
|---|---|---|---|---|---|
| TI-01 | Smart defaults: remember inspector's last area/machine, prefill shift/date, suggest recent part numbers | Team improvement | Faster start, fewer taps at machine | 8 | Wrong-machine risk → machine confirmation screen (S07) stays mandatory |
| TI-02 | Duplicate-barcode warnings: same barcode value seen for different batch/machine → warn + route to review if configured | Team improvement (extends FR-056) | Catches label mix-ups early | 6 | False positives → warning/review only, never auto-reject without company rule |
| TI-03 | Machine health / quality trends: per-machine approval-rate trend, repeat-NG flags, "machine needs attention" list for QM | Team improvement | Preventive action before repeat rejections | 11–12 | Must not imply machine-condition diagnosis; label as FPA-outcome trend only |
| TI-04 | NG Pareto analytics: checkpoint Pareto with drill-down to inspections/photos, area/machine/part slicing (extends R-04) | Team improvement | Focuses corrective action on vital few checkpoints | 12 | Placeholder checkpoint names until QE config; watermark applies |
| TI-05 | Guided photo capture: overlay frame, label/defect framing hints, blur/darkness warning with retake prompt | Team improvement | Legible evidence first time, fewer review delays | 8 | On-device checks are hints only; never auto-accept/reject quality |
| TI-06 | Scan-quality feedback: torch auto-suggest, decode-confidence retry guidance before manual entry | Team improvement | Reduces manual-entry rate (traceability ↑) | 8 | Manual-with-reason path always remains available |
| TI-07 | Review-queue prioritisation: ageing + production-impact ordering, bulk assign, SLA countdown | Team improvement (extends FR-084) | QE clears oldest/most-blocking first | 10–11 | Ordering never hides items; full queue always visible |
| TI-08 | Checkpoint-version diff view: side-by-side compare before QM activation | Team improvement | Prevents accidental config changes | 4/11 | Read-only diff; activation still QM-gated |
| TI-09 | Offline master-data delta sync with version vectors + cache-age banner | Team improvement (extends FR-095) | Faster sync, clearer staleness | 9 | Stale-config rule BR-09 unchanged |
| TI-10 | Inspector completion-time & manual-entry insights for training (not punishment) | Team improvement (extends R-05) | Targeted training, label-quality fixes | 12 | QM policy governs use; no public ranking by default |
| TI-11 | Audit-ready single-record PDF pack (record + photos + history + revisions) for customer/audit | Team improvement (extends §12) | One-click evidence vs file hunting | 12 | Authorisation-scoped + export audit-logged (FR-112) |
| TI-12 | Anomaly flags: unusual manual-entry spike, grade-distribution shift, sudden NG spike by machine | Team improvement | Early warning between reviews | 13+ | Flags are prompts for human review; no automatic status change |
| TI-13 | QR label print sheet with machine name/area + reprint audit | Ajju requirement (FR-017), extended by team | Correct labels at stations, controlled reprints | 11 | Reprint does not change machine ID/QR payload |
| TI-14 | Generated API client/types from OpenAPI for mobile + dashboard | Team improvement | Contract drift caught at compile time | 1/8/11 | Free/open-source tooling only |
| TI-15 | In-app guided tour / first-run checklist for inspectors (localised) | Team improvement | Faster adoption, fewer support calls | 14 | Skippable; never blocks inspection flow |

**Explicitly not proposed:** AI defect detection/auto-grading, paid SMS/WhatsApp/push, machine interlock/control, customer portal, production deployment — all remain out of scope (§3.2) unless Ajju separately approves.

---

## 32. Glossary

| Term | Meaning |
|---|---|
| FPA | First Piece Approval — inspection/approval of the first piece(s) after setup/change before regular production proceeds |
| QE / QM | Quality Engineer / Quality Manager |
| OK / NG | Checkpoint result: acceptable / not good (nonconforming) |
| Checkpoint | One of 20 configured inspection points in the FPA template |
| Checkpoint version | Immutable, effective-dated set of checkpoint definitions; pinned to each inspection |
| Bin card | Physical card accompanying a bin/container, bearing a barcode linking contents to part/batch |
| Internal / external label | Plant-internal label and customer/external-facing label, each with its own barcode |
| Surface grade | A/B/C classification of part surface against approved reference photos/criteria |
| Idempotency key | Client-generated unique key ensuring a retried submission creates exactly one inspection |
| Revision | Auditable correction record preserving the original submitted inspection |
| RBAC | Role-based access control, enforced in the backend with object-level authorisation |

---

## 33. References and Research Notes

- FPA/FPI practice: first-piece inspection as the mandatory quality gate after setup/tool/mould change and before mass production, verifying the first piece against drawing/specification/control plan with documented sign-off; setup changes require re-verification. (General manufacturing quality practice; plant-specific triggers and criteria remain company-defined — OQ-01/OQ-08.)
- Traceability and retention expectations in automotive-style QMS (ISO 9001 / IATF 16949 concepts): product traceability at least by manufactured lot, controlled records, and retention tied to part active life plus customer-specific requirements — hence the 7-year figure in this PRD is a **target requiring confirmation**, not a compliance claim (OQ-18).
- OWASP API Security Top 10 and OWASP Mobile Application Security Verification Standard (MASVS) as the security baseline (§16).
- WCAG 2.1 AA as the accessibility baseline for dashboard and, adapted, for mobile (§15.5).

*End of PRD v0.1. Next step: review with Ajju; route §19 open questions to the company/QE/QM; no phase beyond planning proceeds on invented quality content, and Phase 15 production launch requires Ajju's explicit approval.*
