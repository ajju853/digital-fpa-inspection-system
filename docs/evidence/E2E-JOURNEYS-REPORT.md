# Full-App E2E Journey Testing — Report (2026-12-26)

Ajju instruction: *"1 agent ko puri app and web app testing ke liye de, real
data pe end to end ho jana chahiye."*

**Data:** realistic seeded **DEMO** dataset in an isolated SQLite DB
(`seed.demo --inspections 5000 --confirm-demo`): 5,000 inspections over
12 months, 41 machines (Moulding 29 / Assembly–Online 7 / Firewall 5),
20 Inspectors / 6 QE / 3 QM / 2 Admins (example.com), 100 parts.
Synthetic only — never production, never presented as company records.
Backend ran on :8011 against that DB; web portal (Vite preview) and mobile
app (Expo web export, 390×844) were driven against the same backend.

## Result

- **119/119 journey checks PASS** (`docs/evidence/e2e-journeys.py`, exit 0)
- **UAT-01…UAT-45: 45/45 PASS** (automatable execution of
  `docs/UAT-TEST-CASES.md`; company sign-off still pending — see FINAL-AUDIT)
- Dashboard total/by_status/by_area **exactly match SQL** on the seeded DB
  (5,033 total at check time incl. E2E-created records; summary call 0.15s)
- Reports **R1–R10 × Excel+PDF = 20/20** generate + download; R1 Excel
  cell-checked for the inspection number; Excel formula-injection probe
  (`=2+2` in an NG remark) exported as inert text, zero formula cells

## Journeys executed

1. **Inspector:** login → areas (29/7/5) → machine search → QR validate
   (payload correctly hidden from inspectors) → part/batch draft →
   3 barcodes (scan/manual-with-reason/duplicate-in-inspection/
   duplicate-across-inspections WARN/lookup traceability) →
   20 checkpoints (placeholder template: CP-01…20 `[QE TO CONFIGURE]`,
   disabled, never invented) → grade B → photo evidence upload +
   invalid-photo rejection → submit `FPA-2026-…` → **UNDER_REVIEW**
   (unconfigured rules never auto-approve) → idempotent double-submit →
   history. NG-without-remark and incomplete submits blocked with
   missing lists.
2. **Configured template (UAT-30/31/32):** QE created a clearly-labelled
   E2E TEST area template (20 enabled checkpoints incl. 1 numeric),
   QM published → all-OK + Grade A = **APPROVED**; NG with
   `ng_policy=REJECT` = **REJECTED**; numeric out-of-limit (99 vs 9–11)
   routed NG outcome. Old inspections keep their template version.
3. **QE:** review queue (seeded items) → approve UNDER_REVIEW →
   confirm rejection → **four-eyes** (submitter approve = 403) →
   revision request creates new draft, original preserved →
   close APPROVED and REJECTED records.
4. **QM:** dashboard = SQL (above), NG Pareto, aging, register filters
   (APPROVED count = SQL via cursor paging), inspector sees own records
   only (count + ownership verified), reports R1–R10.
5. **Admin:** create user → forced first-login password change → old
   password refused → lockout after 5 wrong passwords → deactivate
   (login refused) → machine create + QR label PDF + QR replace
   (old QR blocked, new validates, deactivated machine QR blocked) →
   settings change (QM read-only 403) → grade reference photo upload
   visible to inspector.
6. **Cross-cutting:** offline draft with client UUID syncs, retry creates
   no duplicate, sync conflict recorded/surfaced, reference-data fetch,
   notifications for review decisions + unread count + mark-read,
   audit trail contains create/submit/review actions, submitted
   inspection edit/delete refused even for Admin, refresh rotation +
   reuse rejection + logout revocation, wrong-role API access 403
   (dashboard/users/audit/settings/review-queue).

## Bugs found

| ID | Severity | Finding | Status |
|---|---|---|---|
| E2E-BUG-1 | Low | Area `machine_count` included **inactive** machines (Moulding showed 30 after a throwaway machine was deactivated) | **Fixed** in `backend/app/routers_master.py` (active-only count) + regression test `backend/tests/test_e2e_area_count.py` |
| E2E-BUG-2 | Medium | Mobile app (current Expo web export `mobile/dist`) login loops: login API returns 200, app silently returns to the login screen with cleared fields and no error — reproduced with inspector01 (must_change true and false) and demo.insp01. A `change-password.tsx` screen exists in source (uncommitted UI-agent work) but not in the export. Mobile journey screenshots beyond login could not be captured honestly, so blank/login duplicates were deleted rather than presented. | Documented for UI/mobile agent: rebuild export from current source and re-verify login → home |
| E2E-BUG-3 | Low | Web/mobile session token is in-memory only: full page reload drops the session back to login (observed while screenshotting). Acceptable for security, but poor UX on web refresh. | Documented |

No Critical/High defects found. All other initial failures during the run
were test-script issues (wrong request shapes), fixed in the script.

## Screenshots (seeded data, `e2e-` prefix)

Web (`web/screenshots/`): `e2e-01-login.png`, `e2e-02-dashboard.png`,
`e2e-03-review-queue.png`, `e2e-04-machines.png`,
`e2e-05-inspections.png`, `e2e-06-reports.png`, `e2e-07-audit.png`.
Mobile (`mobile/screenshots/`): `e2e-01-login.png` only — post-login
screens blocked by E2E-BUG-2 (login loop in current export); the earlier
16-screen set (`01-login.png`…`16-profile.png`) remains from the mobile
build agent. Web screenshots were visually verified (dashboard shows
seeded data: 395 inspections last 30 days, 87.5% approval).
Script: `docs/evidence/e2e-screenshots.mjs`.

## Reproduce

```bash
cd backend
DATABASE_URL=sqlite:////path/demo.db STORAGE_DIR=/path/storage \
  .venv/bin/python -m seed.demo --inspections 5000 --confirm-demo
DATABASE_URL=sqlite:////path/demo.db STORAGE_DIR=/path/storage \
  SEED_DEMO_USERS=1 DEMO_USER_PASSWORD='ChangeMe@123' \
  CORS_ORIGINS='http://127.0.0.1:8192,http://127.0.0.1:4191' \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8011
FPA_API=http://127.0.0.1:8011/api/v1 FPA_DB=/path/demo.db \
  .venv/bin/python ../docs/evidence/e2e-journeys.py   # 119/119, UAT 45/45
```

Note: `/tmp` on this machine is a 512MB tmpfs and filled during seeding
(`database or disk is full` at 3,500 inspections); the demo DB was moved to
`~/.cache/fpa-e2e/` and seeding resumed idempotently to 5,000.
