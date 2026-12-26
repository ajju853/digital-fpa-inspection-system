# UI Role Matrix & Screen→API Map — Digital FPA Inspection System

Ajju instruction (2026-12-26): role-wise UI pakka karo — kaun se role ko kya
dikhega, kiska kya kaam rahega, har screen ke liye API mapping, aur premium UI
(reference image benchmark se kahin zyada premium; image aane par usi se compare
karke refine hoga). Backend RBAC is the source of truth — UI hiding is only UX,
every rule below is also enforced by API permissions (backend/app/permissions.py).

## 1. Design system (premium industrial)

- **Palette:** Deep ink navy `#0B1220` surfaces (dark) / `#F6F8FC` (light),
  primary indigo→violet gradient `#4F46E5 → #7C3AED`, accent cyan `#06B6D4`.
  Status: OK/Approved emerald `#10B981`, NG/Rejected rose `#F43F5E`,
  Under Review amber `#F59E0B`, Pending slate `#64748B`, Info sky `#0EA5E9`.
  Grade A emerald, B amber, C orange — reference only, never auto-decision.
- **Typography:** Inter (web) / system sans (mobile), tabular numerals for
  counts/barcodes; display 28–34 semibold, title 20, body 15–16, caption 12.
- **Shape & depth:** radius 16–20 cards, 12 controls; soft layered shadows;
  1px hairline borders `rgba(148,163,184,.18)`; glass header on scroll.
- **Controls:** OK/NG are extra-large segmented targets (min 56px height),
  colour + icon + label (never colour alone); primary CTA gradient pill;
  step progress ring + bar in inspection flow; skeleton loaders, not spinners,
  for lists; empty states with illustration glyph + one clear action.
- **Motion:** 180–240ms ease-out transitions, press scale 0.98, success
  check animation, list stagger fade; respect reduced-motion.
- **Accessibility:** WCAG AA contrast, min touch target 48dp, labels on every
  icon button, status always text+icon, Hindi/Hinglish labels toggle (TI).
- **Density:** production-floor first — minimal typing, camera-first,
  one primary action per screen, sticky bottom CTA in flows.

## 2. Role-wise UI (kisko kya dikhega, kiska kya kaam)

### Inspector (mobile primary; web read-only own data)
- **Dikhega:** Home (today's inspections, pending drafts, sync status),
  Scan Machine QR, Areas → Machines, New Inspection flow (part → 3 barcodes →
  20 checkpoints OK/NG → grade A/B/C references → photos → summary → submit),
  My Inspections (own only), Inspection Detail (own), Notifications,
  Offline Drafts + sync queue, Profile, Settings.
- **Kaam:** draft banana, barcode/photo evidence, submit, correction revision
  par kaam, apni history dekhna.
- **Nahi dikhega:** review queue, dashboard analytics, user management,
  template/checkpoint configuration, audit logs, dusre inspector ka data,
  settings. Apni rejected inspection khud approve nahi kar sakta (four-eyes).

### Quality Engineer (web primary + mobile review)
- **Dikhega:** Review Queue (REJECTED + UNDER_REVIEW, aging), Inspection
  Detail full (checkpoints, barcodes, photos, audit), NG Pareto, Dashboard
  (read), Machines/Parts (read+parts manage), Templates (draft banana,
  checkpoints configure karna — publish nahi), Grades + reference photos,
  Reports R1–R10 generate/download, Notifications.
- **Kaam:** review approve/reject-confirm/revision-request (comment mandatory),
  checkpoint definitions configure karna, reference photos upload.
- **Nahi dikhega:** user management, template publish, audit logs, system
  settings, machine master edit.

### Quality Manager (web primary)
- **Dikhega:** sab QE screens + Executive Dashboard (approval rate, area/
  machine/inspector performance, trends, aging), Machine management + QR
  issue/replace/label print, Template publish/retire, Audit Logs, Settings
  (read; quality keys), Users (read), Reports.
- **Kaam:** monitoring, escalation approve, template publish, machine/QR
  master, quality policy decisions.
- **Nahi dikhega:** user create/role assign, system settings edit (Admin).

### Administrator (web)
- **Dikhega:** sab kuch + User Management (create, roles, deactivate),
  Settings (edit), Audit Logs, all master data.
- **Kaam:** users/roles, areas/machines/QR, checkpoints, policies,
  notifications config, audit review.
- **Note:** Admin bhi submitted inspection overwrite/delete nahi kar sakta;
  audit history bypass nahi hoti.

## 3. Mobile screens (28) → API map

| # | Screen | Roles | API | States |
|---|---|---|---|---|
| 1 | Splash | all | — (token check local) | loading |
| 2 | Login | all | POST /auth/login | error/lockout msg, loading |
| 3 | Forgot password | all | (admin-reset notice; no email service) | info state |
| 4 | Profile | all | GET /auth/me | skeleton |
| 5 | Home dashboard | I (+QE/QM summary) | GET /inspections?limit, /notifications/unread-count, /sync/reference-data | skeleton, empty, offline banner |
| 6 | Area selection | I,QE,QM | GET /production-areas (cached) | offline cache |
| 7 | Machine selection | I,QE,QM | GET /machines?area_id | search, empty |
| 8 | Machine QR scanner | I,QE,QM | POST /machines/qr/validate | camera permission, invalid QR error |
| 9 | Part information | I,QE,QM | GET /parts, POST /inspections | validation |
| 10–12 | Barcode scanners ×3 | I,QE,QM | PUT /inspections/{id}/barcodes | duplicate warning, manual+reason |
| 13 | Barcode verification | I,QE,QM | (local + PUT barcodes) | all-3 checklist |
| 14 | Inspection checklist | I,QE,QM | PUT /inspections/{id}/checkpoints | progress, disabled placeholders hidden |
| 15 | Checkpoint detail | I,QE,QM | PUT checkpoints, POST photos | reference image, remark |
| 16 | Surface reference gallery | all | GET /surface-grades | A/B/C tabs, empty (no photos yet) |
| 17 | Camera capture | I,QE,QM | POST /inspections/{id}/photos + /photos/{id}/upload | progress, retake |
| 18 | Image preview | all | GET /photos/{id}/content | zoom |
| 19 | Inspection summary | I,QE,QM | GET /inspections/{id} | missing items list |
| 20 | Submit confirmation | I,QE,QM | POST /inspections/{id}/submit (Idempotency-Key) | 422 missing, offline queue |
| 21 | Inspection success | I,QE,QM | (submit response) | APPROVED/UNDER_REVIEW result |
| 22 | Inspection rejection | I,QE,QM | (submit response) | REJECTED + NG list |
| 23 | Inspection history | all (own-scope I) | GET /inspections (cursor) | filters, empty |
| 24 | Inspection detail | all (object check) | GET /inspections/{id} | photos, reviews, revisions |
| 25 | Pending inspections | I drafts / QE queue | GET /inspections?status=DRAFT / GET /reviews/queue | aging badges |
| 26 | Notifications | all | GET /notifications, POST read/read-all | unread badge |
| 27 | Offline drafts | I,QE,QM | local outbox + POST /sync/sessions | queued/failed/conflict states |
| 28 | Settings | all | local + POST /auth/change-password | server URL, language, theme |

## 4. Web pages → API map

| Page | Roles | API |
|---|---|---|
| Login | all | POST /auth/login, /auth/refresh |
| Dashboard | QE,QM,A | GET /dashboard/summary, /dashboard/ng-pareto, /dashboard/aging |
| Review Queue | QE,QM | GET /reviews/queue, POST /inspections/{id}/reviews |
| Inspections register | QE,QM,A (+I own) | GET /inspections (filters), GET /inspections/{id} |
| Inspection detail | QE,QM,A | GET detail, photos content, revisions |
| Machines | all read; QM,A manage | GET/POST/PATCH/DELETE /machines, QR issue/revoke/label.pdf |
| Parts | all read; QM,A manage | GET/POST/PATCH /parts, revisions |
| Templates & Checkpoints | QE,QM,A (publish QM,A) | /inspection-templates, /template-versions/* |
| Surface Grades | read all; manage QE,QM,A | /surface-grades, reference-photos upload |
| Reports | QE,QM,A (I: own R6) | /reports/catalog, /reports/exports, download |
| Users | A (QM read) | /users CRUD, /roles, /permissions |
| Audit Logs | QM,A | GET /audit-logs |
| Settings | QM read, A edit | GET/PATCH /settings |
| Notifications | all | /notifications |

## 5. Non-negotiables
- Koi dead button / placeholder screen nahi: har control real API ya real
  local function se juda ho.
- Offline inspection kabhi "server approved" nahi dikhegi — status sirf
  backend response se.
- Checkpoint placeholders production me disabled+not required — inspector ko
  required nahi dikhenge; demo mode me enabled lekin "DEMO [UNAPPROVED]
  [QE TO CONFIGURE]" label ke saath; QE configuration screen par
  "[QE TO CONFIGURE]" saaf dikhega.
- Har list: loading skeleton + empty + error+retry; har form: inline
  validation; har mutation: success/error toast.

## 6. Reference image benchmark (Ajju, 2026-12-26)
Saved at docs/evidence/reference-ui-benchmark.png. Ajju: "isse hazaar guna
achha chahiye" + "aise makkhan ki tarah app chale".
- Image shows: shield-check logo, blue gradient login with factory hero,
  Select Role cards (Inspector/QE/QM/Admin), Home "Hello" + Today's
  Inspections progress ring + Scan Machine QR CTA + Production Areas tiles
  (Moulding 29 / Assembly 7 / Firewall 5), QR scanner with green corners +
  "Machine Identified" sheet, Checkpoint screen 8/20 progress + Grade A/B/C
  reference thumbs + big OK (green) / NG (pink) + remarks + Capture Photo +
  Previous/Next, Submitted success with big green check + reference no +
  status pill; Web: sidebar portal, Quality Dashboard KPI cards + trend
  chart + machine-wise donut + recent activity, Inspection Details with
  tabs (Checkpoints/Barcodes/Photos/History), Admin Panel KPI + machine
  performance bars + recent alerts.
- Benchmark only: real UI must exceed it in polish (depth, typography,
  spacing, micro-interactions, chart quality). Demo numbers/names in image
  are NOT data; checkpoint names in image are NOT to be copied (CP
  placeholders until QE configures). Role selection in image = role-aware
  home after login (backend assigns roles; no self-select privilege).
- "Makkhan" performance: 60fps scroll/animations, virtualized lists,
  optimistic UI where safe, skeletons, image compression+caching, small
  bundle, fast startup, offline-first; measured evidence required
  (API p95 in docs/evidence/PERFORMANCE.md; bundle/startup numbers in
  mobile/web reports), screenshots at milestone for Ajju to compare.
