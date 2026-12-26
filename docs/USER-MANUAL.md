# User Manual — Digital FPA Inspection System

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

## 1. Who uses what

| Role | Primary device | Main work |
|---|---|---|
| Inspector | Mobile app (Android, Expo) | Run FPA inspections: machine QR → part → 3 barcodes → checkpoints → grade → photos → submit |
| Quality Engineer (QE) | Web portal (+ mobile review) | Review queue decisions, checkpoint configuration (draft), Grade A/B/C reference photos, reports |
| Quality Manager (QM) | Web portal | Dashboard/KPIs, publish template versions, machines/QR, audit logs, reports |
| Administrator | Web portal | Users/roles, settings, master data, audit (see `ADMIN-MANUAL.md`) |

Roles are assigned by the Administrator; there is no self-registration and no
role self-selection at login. The app shows only your role's screens, and the
backend independently enforces the same rules on every request.

## 2. Inspection statuses — what they mean

| Status | Meaning |
|---|---|
| `DRAFT` | Being prepared; editable by its owner; **not** submitted, **not** approved |
| `PENDING` | Queued on the phone for upload (offline); server has **not** received it; **not** approved |
| `SUBMITTED` | Received by server, status being finalised (transient) |
| `APPROVED` | Backend rules passed, or QE/QM approved in review |
| `REJECTED` | Backend rules rejected (e.g. NG with reject policy), or QE/QM confirmed rejection |
| `UNDER_REVIEW` | A human decision is required — unconfigured rules, NG with review policy, Grade outcome unconfigured, duplicate barcode under review policy, etc. |
| `CLOSED` | Approved/rejected record closed by QE/QM; read-only history |

The status is always calculated by the **backend** and shown verbatim in the
app. The phone never decides approval. Every submitted inspection gets a
reference number of the form `FPA-YYYY-NNNNNN` — quote it in all communication.

## 3. Inspector — mobile flow (step by step)

### 3.1 Login
1. Open the app → **Login**. Enter the username (e.g. employee ID) and password
   given by the Administrator.
2. On first login you may be forced to change the password (minimum 8 characters).
3. Five wrong attempts lock the account for 15 minutes (configurable). Wait, or
   ask the Administrator to reset. There is no email self-reset (**Partial**:
   "Forgot password" shows the admin-reset notice only).
4. Home shows today's inspections, pending drafts, sync status and unread
   notifications. An offline banner appears when there is no network.

### 3.2 Start an inspection — identify the machine
Either scan or select; both identify one of the 41 machines/stations
(Moulding 29 · Assembly–Online Inspection 7 · Firewall Inspection 5):
- **Scan Machine QR:** tap **Scan Machine QR**, allow camera permission, point at
  the machine label. A "Machine Identified" confirmation shows code, name and area.
  An unknown, revoked/replaced or inactive-machine QR is blocked with a clear error.
- **Manual selection:** Areas → pick area → search/select the machine.

### 3.3 Part information
Select the part number and revision from master data, enter batch/lot (and any
configured header fields). Mandatory fields are validated by the app **and** the
backend. Creating the inspection creates a `DRAFT` you can leave and resume.

### 3.4 Three barcodes (guided, in order)
Scan each label separately — values are never copied between types:
1. **Internal label**, 2. **External label**, 3. **Bin card**.
- Point the camera at the label; you get immediate decode feedback. Retry on
  failed decode before resorting to manual entry.
- **Manual entry** requires a reason (e.g. damaged label) and is permanently
  flagged "manual" on the record, review screen and reports.
- The same value used twice inside one inspection is rejected. A value already
  used on another inspection raises a **duplicate warning**; the configured
  policy (warn / review / block) is then applied by the backend.
- Until the company supplies barcode formats, format validation is
  "unconfigured" — a barcode is never silently shown as format-validated.
- Attach a photo of each label where the flow asks for barcode evidence.

### 3.5 Checkpoints (20, OK/NG)
- Checkpoints appear in configured sequence with a progress indicator (e.g. 8/20).
  Each screen shows the instruction and acceptance criterion — read them before deciding.
- Tap the large **OK** or **NG** button. **NG requires remarks**; a photo is
  required where that checkpoint is configured to demand one.
- Numeric checkpoints (if QE configured limits) take a measured value; the
  backend compares it with the configured limits.
- You may go back and change answers **while it is a draft**; changes are kept
  in the draft audit trail.
- In production, placeholder checkpoints (`CP-01…CP-20 — [QE TO CONFIGURE]`)
  are disabled, hidden and never required until QE configures real
  names/limits; no inspection can be approved on them. In demo mode only,
  they are enabled and shown labelled `DEMO … [UNAPPROVED] [QE TO CONFIGURE]`
  so the demo flow works. If no checkpoint is enabled yet, the checklist
  says so — submit still routes to UNDER_REVIEW (see header note).

### 3.6 Surface grade A / B / C
Compare the physical surface with the Grade A/B/C reference photos and criteria
shown side-by-side in the app, then select the grade and capture the grade
evidence photo if asked. The grade colours are a reference aid only — the app
does **not** decide accept/reject from grade until Quality configures the
`grade_policy`; unconfigured grades route to UNDER_REVIEW.

### 3.7 Photos
Capture evidence in the slot the app asks for (barcode / checkpoint / grade /
general). Preview, retake or delete is allowed **in draft only**. Photos upload
to secure storage; a file that is not a real image is rejected/quarantined by
the server. Submitted photos cannot be replaced except through a revision.

### 3.8 Summary and submit
1. Open **Summary** — it lists exactly what is missing (barcode, unanswered
   checkpoint, NG remark/photo, grade). Fix every item; incomplete submission
   is blocked by the app and again by the backend (HTTP 422 with the missing list).
2. Tap **Submit** once. Double-taps/retries are safe: an idempotency key
   guarantees exactly one inspection is created.
3. The result screen shows the backend status and reference number:
   **Approved**, **Rejected** (with the NG checkpoint list), or **Under Review**
   (with reasons). Under Review is normal while rules are unconfigured.

### 3.9 Offline drafts and sync
- With no network you can still create/edit drafts from cached reference data
  (machines, parts, checkpoints, grades). The app shows cache age/staleness.
- Submitting offline puts the inspection in the **pending-upload queue**
  (`PENDING`) with its photos. **Pending is not approved and not received.**
- When connectivity returns, the queue uploads automatically in order with
  retry/backoff. Each item shows queued / uploading / failed / conflict / done
  in **Offline Drafts**. Drafts survive app restart.
- A **conflict** (e.g. template superseded, machine deactivated, duplicate rule)
  is shown for human resolution — it is never auto-merged or silently overwritten.
- After sync, the final status is whatever the backend returns; check History.

### 3.10 History, detail, notifications, profile
- **History:** your inspections only, with reference, machine, part/batch, status
  and review outcome. **Detail** shows barcodes, checkpoint results, grade,
  photos, reviews and revision history.
- If QE requests a **revision**, you get a notification and a new pre-filled
  draft revision; the original submitted record is never changed.
- **Notifications:** review decisions, correction requests, report-ready.
  Unread badge; tap to open the record; mark read / read-all.
- **Profile/Settings:** your details, change password, server URL (set by IT —
  HTTPS required except local test servers), language/theme where available.

## 4. Quality Engineer — web portal

1. **Login** to the web portal. Your landing view is the quality workspace;
   user management, template publish, audit logs and system settings are not
   available to QE (by design).
2. **Review Queue:** all `REJECTED` + `UNDER_REVIEW` inspections with ageing.
   Open one to see the full record: header, 3 barcodes (manual flags, duplicate
   warnings), checkpoint results with the exact template version used, grade +
   reference version, photos, status reasons, history.
3. **Decide** (comment is mandatory for decisions):
   - **Approve** — release despite review reasons (original NG results stay NG
     in the record; the decision is recorded separately).
   - **Confirm Rejection** — rejection stands.
   - **Request Revision** — inspector gets a new draft revision; original preserved.
   - **Comment / Escalate / Close** where applicable.
   Four-eyes rule (default on): you cannot review your own submitted inspection.
4. **Templates (draft):** configure checkpoint label, instruction, acceptance
   criteria, result type (OK/NG, numeric limits, etc.), remarks/photo
   requirements, sequence and enabled flag; set `rule_set` (`ng_policy`,
   Grade A/B/C `grade_policy`, barcode policy). You author drafts — only QM
   publishes. Never invent checkpoint names/limits: use only approved quality
   documents. Placeholder checkpoints stay disabled until configured.
5. **Surface Grades:** maintain Grade A/B/C criteria text and upload reference
   photos for inspectors to compare against.
6. **Parts:** maintain part numbers/revisions. **Machines/areas:** read-only for QE.
7. **Reports R1–R10:** generate Excel/PDF (see §6); you are notified when ready.
8. **Dashboard (read):** approval rate, NG Pareto, review ageing.

## 5. Quality Manager — web portal

Everything QE can do, plus:
- **Executive Dashboard:** inspections today, approved/rejected/under-review,
  first-pass approval rate, NG Pareto, review-queue ageing; filter by
  area/machine/date. Figures come from live backend data.
- **Publish/retire template versions:** publishing activates the QE draft for
  new inspections and retires the previous version; historical inspections keep
  showing the version they were submitted under. Do not publish a version with
  placeholder checkpoints still enabled as if it were real configuration.
- **Machines & QR:** create/edit/activate/deactivate machines, issue/replace QR
  codes, download printable QR label PDFs. Replacing a QR revokes the old label.
- **Audit Logs (read):** who did what, when — logins, submissions, reviews,
  configuration and report actions. Audit entries cannot be edited or deleted.
- **Users (read), Settings (read):** account creation and system settings remain
  Administrator tasks; quality policy values are agreed with QE/Admin.
- **Escalations:** approve escalated reviews; close completed records.

## 6. Reports (QE/QM/Admin; Inspector: own R6 scope)

| Code | Report | Typical parameters |
|---|---|---|
| R1 | Individual FPA Inspection Report | inspection |
| R2 | Machine-wise | machine, date range |
| R3 | Production Area | area, date range |
| R4 | Part Number-wise | part number, date range |
| R5 | Barcode-wise Traceability | barcode value |
| R6 | Inspector-wise | inspector, date range |
| R7 | Date-wise Inspection | date range |
| R8 | Rejection Report | date range |
| R9 | Checkpoint-wise NG | date range |
| R10 | Monthly Quality Summary | month |

Each report generates as Excel (.xlsx) and PDF from live data, shows its filters
and generation time, respects your authorisation scope, and is audit-logged.
Excel cells are formula-injection safe. Download links are authenticated.

## 7. Common errors and troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| "Invalid credentials" | Wrong username/password | Re-check; after 5 failures the account locks 15 min — wait or ask Admin |
| Locked account message | Too many failed logins | Wait for lockout to expire or contact Administrator |
| QR scan: unknown/revoked/inactive | Old/replaced label, photocopy, or deactivated machine | Use the current label on the machine; if still failing, inform QM/Admin — do not start on another machine's QR |
| Camera won't open / no decode | Permission denied, poor light, damaged label | Allow camera permission, clean lens/label, use torch; manual entry with reason as last resort |
| Duplicate barcode warning | Value already used on another inspection | Verify you scanned the correct label; if correct, proceed per policy and inform QE |
| Submit blocked with missing list | Barcode/checkpoint/remark/photo/grade incomplete | Fix each listed item in Summary, then resubmit |
| Status = UNDER_REVIEW every time | Checkpoints/rules not yet configured & published (DEMO state) | Expected; QE configures, QM publishes — then new inspections auto-decide |
| Draft stuck in Offline Drafts | No network, server unreachable, or conflict | Check connectivity/server URL; open the item for its state; resolve conflicts as prompted; never delete and re-enter without informing QE |
| Photo upload failed/quarantined | Not a real image, too large (>10 MB default), corrupt | Retake the photo in-app; do not upload files from other sources |
| "Forbidden" (403) | Your role cannot do that action (e.g. own-inspection review) | This is the permission system working; ask the correct role |
| Session expired | Token expiry/logout elsewhere | Log in again; drafts on the phone are preserved |

## 8. Rules everyone must follow
- Never share your password or log in as someone else — every action is
  attributed to your account in the audit log.
- A submitted inspection can never be edited or deleted by anyone, including
  Administrator. Corrections go through the revision flow only.
- An NG result stays NG in the record even if a review later approves release.
- Offline/pending work is never to be reported as approved.
- **Partial/Planned:** push notifications are sandbox-only (in-app notifications
  are Implemented); no SMS/WhatsApp. Hindi/Hinglish UI toggle and configurable
  inactivity auto-logout are **Planned/Partial** — do not rely on them yet.
