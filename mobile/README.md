# Digital FPA Inspection — Mobile (Expo + React Native + TypeScript + Expo Router)

Premium industrial UI per `docs/UI-ROLE-MATRIX.md` (deep ink navy, indigo→violet
gradient, cyan accent, emerald OK / rose NG, 72px OK-NG targets, progress ring,
skeletons, virtualized FlatLists). All 28 matrix screens implemented, role-aware
tabs (Inspector: Pending drafts; QE/QM/Admin: Review queue with comment-mandatory
approve / request-revision / confirm-rejection). Role is assigned by backend —
no self-select privilege screen.

## Run
```bash
npm install
npm start            # Expo Go / dev client; set server URL in app Settings
npm run typecheck    # tsc --noEmit
npm test             # Jest unit + mock-API flow tests
npm run export:web   # web bundle (size evidence)
```
Default API base: `http://localhost:8000/api/v1` (override `EXPO_PUBLIC_API_URL`
or in-app Settings; Android emulator use `http://10.0.2.2:8000/api/v1`).
Demo users (backend seed): admin / inspector01 / qe01 / qm01 · `ChangeMe@123`.

## Offline-first
Drafts auto-save locally (AsyncStorage, minimum fields, no secrets). Submit while
offline → outbox queue with the draft's Idempotency-Key, exponential backoff,
409 → conflict (manual retry), FIFO drain via Offline Drafts screen +
`POST /sync/sessions`. Offline/queued is always shown "PENDING SYNC — NOT
APPROVED"; status comes only from server response. Photos compress to
1600px/JPEG 0.72 before upload.

## Security (Ajju instruction 2026-12-26)
- Tokens ONLY in SecureStore (Keychain/Keystore, `WHEN_UNLOCKED_THIS_DEVICE_ONLY`);
  never AsyncStorage. Web fallback: tab-scoped `sessionStorage`.
- No secrets/API keys hardcoded; server URL is config. HTTPS enforced for
  non-local servers (`validateServerUrl`); credential-bearing URLs rejected.
- TLS: relies on OS trust store + server TLS (backend CSP/HSTS). Certificate
  pinning is NOT implemented — future ADR if plant requires it (needs cert
  rotation process first).
- QR/barcode/batch inputs validated client-side (length/charset) and always
  re-validated server-side; manual barcode entry requires a reason.
- Error messages sanitized (`safeErrorMessage`) — no stack/SQL/internal detail.
- Logout wipes tokens + drafts + outbox + caches (shared-device policy).
- Refresh-on-401 is single-flight; Idempotency-Key on create/submit.

## ADR-style notes for coordinator (docs sync)
1. Barcode types assumed `PART_LABEL` / `BATCH_LABEL` / `BOX_LABEL` — confirm
   against backend enum; change only `src/lib/barcodes.ts` if different.
2. Review actions assumed `APPROVE` / `REQUEST_REVISION` / `CONFIRM_REJECTION`.
3. Photo upload: `POST /inspections/{id}/photos` then multipart field `file`
   to `/photos/{id}/upload`; detail photos read via `url` or
   `/photos/{id}/content`.
4. Hindi/Hinglish toggle persists preference; full label localization is
   Partial (key safety actions remain English) — needs translation review.
5. Expo SDK 52 / RN 0.76 pinned for stability; `query-string` + `expo-asset`
   added as required peers for web export.

## Verification evidence (2026-12-26)
- `npx tsc --noEmit` → exit 0.
- `npx jest --runInBand` → 3 suites, 13/13 tests pass (outbox 5,
  validate+completeness 6, mock-API flow 2).
- `npx expo export --platform web` → success; web JS bundle 1.39 MB,
  dist total 1.5 MB.
- Screenshots: **Blocked** — no headless browser/emulator on this VM;
  `screenshots/` intentionally empty rather than faked. Capture on device:
  login, home, QR, checkpoint, success vs reference benchmark.
- Live backend E2E: **Partial/Blocked** — FPA backend was not running on
  :8000 during build (another service occupied it); flow verified against
  mock API per contract. Re-run against real backend before release.
