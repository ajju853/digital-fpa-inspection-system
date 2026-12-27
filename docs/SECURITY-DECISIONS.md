# Security design decisions needing company confirmation (SEC-FPA-036)

These items cannot be closed by code alone. Each states the current
implemented behaviour, the residual risk, and the decision the company
(Quality Manager + IT/Admin owner) must make. Until a decision is
recorded here with a date and approver, the current behaviour stands.

## 1. Administrator dual control (SEC-FPA-006)
- Current: Administrator cannot review inspections, cannot change own
  roles/deactivate self, and can no longer disable `review.four_eyes`
  alone (403 + audited attempt). Creating or granting
  ADMINISTRATOR / QUALITY_MANAGER / QUALITY_ENGINEER is audited
  (`PRIVILEGED_ROLE_GRANTED`) and alerted by in-app notification to all
  Quality Managers and other Administrators; new accounts start with
  `must_change_password=True`.
- Residual risk: an Administrator can still mint a Quality Manager
  account with a known temporary password and use it before the real
  person does. Alerts make this visible, not impossible.
- Decision needed: implement a true dual-control workflow (second
  approver activates privileged accounts / approves four-eyes or
  lockout weakening), or accept alert-only control with a named person
  reviewing `PRIVILEGED_ROLE_GRANTED` audit entries daily. Also decide
  who may ever disable four-eyes, if anyone.

## 2. Password policy rollout (SEC-FPA-005)
- Current: new passwords minimum 12 characters; user-chosen passwords
  (change/reset) also reject a common-password denylist and the
  username. Admin-set temporary passwords must be 12+ but may be a
  denylisted demo value because first login forces a change. In
  production, a successful login with a pre-policy password flags
  `must_change_password`. Demo seed password (`ChangeMe@123`, 12 chars,
  must-change) is unchanged so demo/UAT keep working; demo users are
  refused in production.
- Decision needed: confirm 12 is acceptable on shared shop-floor
  tablets (vs. PIN/badge login), and whether existing UAT accounts
  should be force-reset at go-live rather than on next login.

## 3. Signed download URLs (SEC-FPA-026)
- Current: `download-url` endpoints return an HMAC-signed URL valid
  900 seconds for exactly one photo/export; the plain authenticated
  path also still works. Anyone holding the signed URL can fetch that
  one file until expiry (bearer capability, like S3 presigned URLs).
- Decision needed: accept bearer-URL sharing risk (URLs can leak via
  logs/screenshots), or require authenticated download only and remove
  the signed-URL feature. Ensure reverse-proxy access logs do not
  retain query strings if accepted.

## 4. QR payload visibility (SEC-FPA-021)
- Current: only `machines:manage` holders receive `qr_payload`/`qr_id`
  in machine and reference-data responses. Inspectors/QE/QM read roles
  get `null`. Mobile offline does not use the payload from lists (scan
  sends the physical label payload to `/machines/qr/validate`; cached
  reference data keys machines by id/code), so no offline break.
- Decision needed: confirm printed labels remain the only distribution
  channel; if a supervisor role needs payload reprint without full
  `machines:manage`, define that narrower permission.

## 5. API docs in production (SEC-FPA-024) and CORS (SEC-FPA-032)
- Current: `/docs`, `/redoc`, `/openapi.json` are disabled when
  `APP_ENV=production|prod` (kept for demo/UAT). CORS origins are an
  explicit allow-list; `*` refuses startup in every environment;
  methods/headers are pinned.
- Decision needed: list the exact production web-portal origin(s) for
  `CORS_ORIGINS`, and confirm nobody needs public API docs in prod
  (integrators get the schema file out-of-band instead).

## 6. Audit of prohibited attempts (SEC-FPA-018)
- Current: permission-denied (403), locked/unknown login, wrong
  current-password, self role-change/deactivation, and four-eyes
  disable attempts are written to the hash-chained audit log.
  Unauthenticated requests (no/invalid token) are not audited per
  request (volume/abuse would flood the chain); they are rate-limited.
- Decision needed: retention/review cadence for `PERMISSION_DENIED`
  and `AUTH_LOGIN_*` entries, and whether unauthenticated probing
  should be shipped to a SIEM/log aggregator instead.

## 7. Reference-photo deletion (SEC-FPA-028)
- Current: deleting a grade reference photo deactivates the row and
  removes the stored bytes unless another active photo shares the same
  content-addressed object. `object_key` is no longer exposed in API
  responses (`download_url` instead).
- Decision needed: confirm hard byte deletion is compatible with the
  ~7-year retention target, or whether deactivated references must be
  archived (bytes retained, access revoked) for audit reconstruction.
  The same question applies to inspection evidence photos generally.

## 8. Request-size caps (SEC-FPA-025)
- Current: request bodies over `MAX_REQUEST_BODY_BYTES` (default
  12 MiB) get 413 before routing; auth/QR/list inputs are length- and
  count-capped in schemas.
- Decision needed: confirm 12 MiB covers the largest legitimate photo
  upload from plant devices; raise via env (not code) if camera
  originals exceed the 10 MiB photo cap.
