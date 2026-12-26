# Password reset & push notifications (FPA-QA-016)

Status as implemented 2026-12-27. Read the honesty notes: password
reset is complete in code but needs company SMTP to deliver mail in
production; push dispatch is a **sandbox recorder only** — no real
FCM/APNs delivery exists until the company steps below are done.

## Password reset — implemented

- `POST /api/v1/auth/forgot-password {email}` — always the identical
  generic 200 response (known / unknown / inactive email, mailer
  configured or not, send success or failure): no user enumeration.
  Rate limited per IP (`PASSWORD_RESET_RATE_LIMIT_PER_IP`, default
  10/hour) and per email hash (`PASSWORD_RESET_RATE_LIMIT_PER_EMAIL`,
  default 5/hour); 429 `RATE_LIMITED` beyond that. The global API
  rate-limit middleware also applies.
- Token: `secrets.token_urlsafe(32)`, stored only as SHA-256 hash in
  `password_reset_tokens`, single-use, expires after
  `PASSWORD_RESET_TOKEN_TTL_MINUTES` (default 30). A new request
  invalidates earlier unused tokens; a completed reset invalidates
  all others.
- `POST /api/v1/auth/reset-password {token, new_password}` — one
  generic 422 for unknown/used/expired token. On success: password
  changed (Argon2id), account unlocked, `must_change_password`
  cleared, **all refresh-token families revoked**, and all access
  tokens revoked immediately via the `token_version` counter minted
  into each JWT as `tv` and checked in `deps.get_current_user`
  (change-password bumps it too). Audited as
  `AUTH_PASSWORD_RESET_REQUESTED` / `AUTH_PASSWORD_RESET_COMPLETED`
  (token never in the audit payload).
- Mobile: `mobile/app/forgot-password.tsx` — email → token entry →
  new password, generic copy, admin-reset fallback note.

### Email delivery configuration (company/manual step)

No paid service is assumed; any SMTP server the company already runs
works. Set in the deployment environment / secret store:

| Env var | Meaning |
|---|---|
| `SMTP_HOST` | SMTP server hostname. **Required in production.** |
| `SMTP_PORT` | Default `587` (STARTTLS). Use `465` with `SMTP_USE_SSL=1`. |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | Auth, if the server requires it. |
| `SMTP_FROM` | Sender address, e.g. `fpa-noreply@company.example`. |
| `SMTP_USE_TLS` | Default `1` (STARTTLS). `0` only for a trusted local relay. |
| `SMTP_USE_SSL` | `1` for implicit TLS (port 465). |
| `SMTP_TIMEOUT_SECONDS` | Default `10`. |
| `PASSWORD_RESET_BASE_URL` | Optional link prefix, e.g. `https://fpa.company.example/reset?token=`. Without it the email carries the bare token for the mobile screen. |
| `PASSWORD_RESET_TOKEN_TTL_MINUTES` | Default `30`. |

Behaviour without `SMTP_HOST`:

- Development: console stub — the reset link is logged
  (`[dev console email stub] ...`) so the flow is testable locally.
  This is the only path that ever logs a token.
- Production (`APP_ENV=production`): **nothing is sent and the token
  is never logged**; an error is logged instead. The endpoint still
  returns the generic response. Until SMTP is configured, users
  without email delivery must use the admin-reset path (Quality
  Manager / Administrator resets from the web Admin panel). Users
  also need a correct `email` on their account — check master data.

Verify after configuring: request a reset for a test account, confirm
mail arrives, token works once, second use is rejected, old sessions
are signed out.

## Push notifications — sandbox only, NOT real delivery

Implemented:

- `POST /api/v1/devices/push-token {device_id, push_token, platform}`
  (authenticated) registers/updates the device (`push_devices`,
  unique per user+device, re-registration reactivates).
- `POST /api/v1/devices/push-token/unregister {device_id}`
  deactivates it (idempotent).
- Dispatch abstraction `backend/app/push_dispatch.py`: every in-app
  notification created via `services.notify()` (including gauge
  reminders) is dispatched to the user's active devices through a
  `PushSender`; each attempt is recorded in `push_dispatch_log` and
  `notifications.push_status`/`push_attempts` are set truthfully:
  `NOT_REQUIRED` (no active device), `SENT_SANDBOX` (sandbox
  recorded), `FAILED` (all attempts failed).
- Default sender is the **sandbox sender**: it logs and records that
  a dispatch *would* happen. **It delivers nothing to any phone.**
  `SENT_SANDBOX` must never be reported as delivered.
- `PUSH_PROVIDER=fcm|apns` is recognised but unimplemented: dispatch
  records `FAILED` with the reason instead of pretending.

### Exact production integration steps (company/manual)

1. **Firebase project (Android, and iOS via FCM or direct APNs):**
   create/choose the company Firebase project, register the Android
   app (package id from `mobile/app.json`) and iOS app (bundle id),
   download `google-services.json` / `GoogleService-Info.plist` into
   the mobile build (EAS secrets, not git if company policy forbids).
2. **APNs key (iOS):** Apple Developer → Keys → create an APNs Auth
   Key (.p8), note Key ID + Team ID; upload it to Firebase Cloud
   Messaging settings (if using FCM for iOS) or keep for direct APNs.
3. **Mobile token acquisition:** add `expo-notifications` (or
   `@react-native-firebase/messaging`) to the Expo app, request
   permission after login, obtain the native device token
   (FCM registration token / APNs token — note Expo push tokens are
   a different relay and would need the Expo push service instead),
   POST it to `/devices/push-token` with a stable `device_id`, refresh
   on token rotation, call `/devices/push-token/unregister` on
   logout. Handle foreground/background/tap deep-linking to the
   notification's entity.
4. **Backend sender:** implement `FcmPushSender(PushSender)` in
   `backend/app/push_dispatch.py` using FCM HTTP v1
   (`POST https://fcm.googleapis.com/v1/projects/{project}/messages:send`,
   OAuth2 from a Firebase service-account JSON supplied via secret
   store env, e.g. `FCM_SERVICE_ACCOUNT_JSON` / `FCM_PROJECT_ID`), or
   direct APNs HTTP/2 with the .p8 key (`APNS_KEY_ID`, `APNS_TEAM_ID`,
   `APNS_BUNDLE_ID`, `APNS_KEY_P8`). Map provider responses:
   success → `SENT`; `UNREGISTERED`/invalid token → deactivate the
   `push_devices` row + `FAILED`; transient errors → `FAILED` with
   detail (add retry/backoff queue if volume requires it — dispatch
   is currently synchronous inside the request transaction).
5. **Switch over:** set `PUSH_PROVIDER=fcm` (or `apns`) in the
   deployment env, deploy, register a real device, trigger a
   notification (e.g. gauge reminder), verify the phone receives it
   and `push_dispatch_log` shows `SENT` with provider `fcm`.
6. **Store/privacy:** notification permission strings, Play Data
   safety / App Privacy declarations for device tokens, and a token
   retention/deletion policy are company decisions.

Until step 5 is verified on a physical device, push remains
**Partial (sandbox)** in every status report.

## Tests

`backend/tests/test_password_reset_push.py` (8 tests): full reset
flow + session revocation + single-use, enumeration resistance,
expired/superseded tokens, rate limiting, email modes (console stub /
production no-log / SMTP via fake transport), push
register/update/unregister, sandbox dispatch recording +
no-device + unimplemented-provider failure, change-password access
revocation.
