# Security Threat Model & Controls — Digital FPA Inspection System

Ajju instruction: "security reason wise make sure check karna ki kahin se koi
bhi attack ho to hacker usko hack na kar paye, security wise application ko
strong banana." Honest framing: no system is unhackable; this document lists
assets, attackers, surfaces, controls and tested evidence, plus residual risk.

## Assets
Inspection records (quality evidence, 7-year retention), checkpoint results,
barcode traceability, photos, user credentials, machine QR identities,
reports/exports, audit history, dashboard aggregates.

## Attackers
External unauthenticated, malicious/compromised inspector account, curious
insider (other roles), stolen phone with offline drafts, network attacker
(factory Wi-Fi), supply-chain (dependencies).

## Surfaces & controls
| Surface | Threats | Controls (implemented) |
|---|---|---|
| Auth | brute force, credential stuffing, token theft/replay | Argon2id, lockout 5→15min, login rate limit, timing-equalized unknown-user path, 15-min JWT, refresh rotation + reuse family-revoke, logout revoke |
| API authZ | IDOR/BOLA, privilege escalation, mass assignment | Permission per route (registry), own-scope Inspector, 404 no existence leak, Pydantic whitelists, status never client-set, four-eyes review |
| Input | SQLi, XSS, formula injection | Parameterized SQLAlchemy, JSON + CSP `default-src 'none'`, React escaping (web), Excel cell prefixing |
| File/photo | malware upload, path traversal, oversized, unauthorized download, EXIF/GPS leakage | Type whitelist (JPEG/PNG/WebP; TIFF rejected before Pillow runs) + magic bytes + full decode + 10MB/64MP caps + quarantine, EXIF/GPS/XMP/text metadata stripped on ingest (SEC-FPA-014), server-generated object keys, authorized download only, nosniff |
| QR/barcode | forged QR, duplicate barcode fraud | Opaque UUID + checksum, revocable, duplicate warning policy, manual entry needs reason + audit |
| Offline sync | replay/duplicate submission, tampered client status | Client UUID + Idempotency-Key replay protection, backend recalculates status, version conflicts 409 |
| Reports | data exfiltration, formula injection | Permission-gated (Inspector own R6 only), owner-only download, audited |
| Audit | history tampering | Append-only + SHA-256 hash chain (prev_hash/entry_hash), QM/Admin read only |
| Transport/headers | clickjacking, sniffing, downgrade | nosniff, X-Frame-Options DENY, CSP, HSTS, Referrer/Permissions policy, CORS whitelist |
| Secrets | credential leak | Env-only secrets, .env.example placeholders, no secrets in repo |
| Errors | info leak | Standard envelope, no stack traces/SQL details |
| Dependencies | vulnerable packages | CI: pip-audit + npm audit; pinned minimum versions |

## Attack tests (backend/tests/test_security_attacks.py — all passing)
SQLi login/search, JWT tampering/forgery/alg-none, privilege escalation,
mass assignment, IDOR photo/report/notification, brute-force lockout,
QR forgery + revoked QR, upload abuse (oversized/executable/traversal),
formula injection, XSS payload inert, audit hash chain, error leak.
Full suite: 41 tests passed (2026-12-26).

## Client session revocation & offline encryption (2026-12-26 hardening)
- Logout (web + mobile) POSTs `{refresh_token}` to `/auth/logout` so the
  backend revokes the refresh-token family server-side, then always clears
  local state even if the call fails/offline. (Previously web sent `{}`
  → 422 swallowed, and mobile never called the server: sessions stayed
  alive server-side after "logout".)
- Mobile offline records (drafts, outbox, voice queue, cached user,
  reference cache) are encrypted at rest in AsyncStorage: AES-256-CTR +
  HMAC-SHA256 encrypt-then-MAC envelope `{v:2, iv, ct, mac}`, fresh random
  IV per record, separate enc/MAC subkeys derived from a random 32-byte
  master key stored ONLY in SecureStore (Keychain/Keystore,
  WHEN_UNLOCKED_THIS_DEVICE_ONLY). Legacy plaintext records migrate to
  encrypted on first read. Logout deletes the master key, crypto-shredding
  any leftover ciphertext. Non-sensitive plaintext by design: server URL,
  language, device id (stable install identifier, not a credential),
  checkpoint-label translations (shared reference data).
- Implementation is dependency-free pure TypeScript
  (`mobile/src/lib/crypto.ts`), pinned to FIPS-197 / SP 800-38A /
  SHA-256 / RFC 4231 vectors in `mobile/__tests__/offline-crypto.test.ts`.
  Pure-JS crypto is not cache-timing constant-time; threat model is a
  stolen/inspected device storage dump.
- Randomness (FPA-QA-001, fixed): key/IV generation requires a CSPRNG.
  Web/Node use global WebCrypto; native RN 0.76/Hermes has none, so
  `expo-crypto` (~14.0.2, SDK 52) is a pinned dependency and
  `mobile/src/lib/csprng.ts` registers its `getRandomBytes` (OS CSPRNG)
  at app entry (`app/_layout.tsx` imports it first; importing
  expo-crypto alone does not polyfill `globalThis.crypto`). With no
  source at all, encryption still fails closed (no Math.random key
  material, no plaintext fallback). Wiring is pinned by
  `mobile/__tests__/csprng.test.ts` (global crypto deleted to simulate
  native). REMAINING DEVICE STEP: verify on a physical Android device /
  dev build that an offline draft persists encrypted across app kill +
  relaunch and is wiped on logout.
- LIMITATION — web export: SecureStore is unavailable, so tokens and the
  encryption key fall back to tab-scoped sessionStorage. A same-origin
  XSS payload could read the key and decrypt localStorage ciphertext;
  web encryption only protects against a storage dump without the tab
  session. Native Keychain/Keystore storage has no such exposure.

## API rate limiting, report caps, audit-chain verification (audit findings 4+5)

Rate limiting (`backend/app/rate_limit.py`, in-memory sliding window,
enforced by middleware on every `/api/v1` route except
`GET /health`/`GET /ready` and CORS preflight):

| Bucket | Default | Env override |
|---|---|---|
| Global per user (verified JWT `sub`) | 2400 / 60 s | `RATE_LIMIT_GLOBAL_PER_USER` |
| Global per client IP | 6000 / 60 s | `RATE_LIMIT_GLOBAL_PER_IP` |
| `POST /reports/exports` per user / per IP | 60 / 120 per 60 s | `RATE_LIMIT_REPORT_EXPORTS_PER_USER` / `_PER_IP` |
| Bulk-import preview+commit per user / per IP | 60 / 120 per 60 s | `RATE_LIMIT_BULK_IMPORT_PER_USER` / `_PER_IP` |
| Window | 60 s | `RATE_LIMIT_WINDOW_SECONDS` |

Defaults are demo/UAT-safe (plant NAT / shared tablets); a limit
`<= 0` disables that bucket. Rejection is `429 RATE_LIMITED` in the
standard error envelope with a `Retry-After` header and
`details={bucket, limit, window_seconds, retry_after_seconds}`.
Login keeps its own stricter per IP+username limiter
(`LOGIN_RATE_LIMIT`; bounded-memory key sweep, FPA-QA-009). Client
IP is the TCP peer unless that peer is a configured trusted proxy
(env `TRUSTED_PROXIES`, comma-separated IPs/CIDRs — set it to the
nginx hop, e.g. the Docker network CIDR, so per-IP buckets key on
the real client instead of collapsing behind nginx). Only then are
`X-Forwarded-For`/`X-Real-IP` honoured (first untrusted hop);
forwarded headers from any other peer are ignored, so direct
clients cannot spoof their bucket. Do not also enable uvicorn
`--proxy-headers` with a wide `--forwarded-allow-ips` — it would
rewrite the peer before this check and defeat the trust boundary.
Production startup also refuses `CORS_ORIGINS=*` (credentialed
CORS requires explicit origins, FPA-QA-013).

LIMITATION: counters are per-process in-memory — they reset on
restart and are not shared across workers/replicas, so limits are
effectively per-process. Multi-instance production needs a shared
limiter (e.g. Redis); none is assumed for single-process demo/UAT.

Report generation caps (`POST /api/v1/reports/exports`), each a clear
`422` instead of the previous silent 5,000-row truncation:
`REPORT_MAX_ROWS` (default 5000, `REPORT_ROW_LIMIT_EXCEEDED`),
`REPORT_MAX_DATE_RANGE_DAYS` (default 366, `REPORT_DATE_RANGE_EXCEEDED`;
open-ended `date_from` is measured to now), `REPORT_MAX_SIZE_BYTES`
(default 25 MiB, `REPORT_SIZE_LIMIT_EXCEEDED`, checked before the file
or export row is persisted). `<= 0` disables a cap.

Audit-chain verification (`backend/app/audit_verify.py`, paginated)
recomputes every `entry_hash`, checks genesis (`GENESIS`), prev-hash
linkage and missing hashes, and reports the first broken row.
Appends are serialized (PostgreSQL advisory xact lock / SQLite
writer lock) with a unique index on `prev_hash`, so concurrent
writers cannot fork the chain (FPA-QA-008). New rows use hash v2,
which also covers `created_at`, `actor_role`, IP and correlation ID;
legacy v1 rows keep verifying under v1 (`hash_version` per row).
Access-token jtis are registered on issue and denylisted on
logout/password change/reset, so live access tokens die immediately
instead of at expiry (FPA-QA-005); logout authenticates by
refresh-token possession, so an expired access token cannot block
revocation (FPA-QA-004). Available as `GET /api/v1/audit-logs/verify-chain`
(permission `audit:read` — Quality Manager + Administrator) and as a
CLI for scheduled checks (exit 0 = intact, 1 = broken/unverifiable):

```cron
# Nightly audit-chain verification; alert on non-zero exit.
15 2 * * * cd /opt/digital-fpa/backend && /opt/digital-fpa/backend/.venv/bin/python -m app.audit_verify --json >> /var/log/fpa-audit-verify.log 2>&1 || echo "FPA audit chain BROKEN" | mail -s "FPA audit chain verification failed" quality@example.com
```

The chain proves rows were not altered/reordered/deleted after being
written; it does not stop an attacker with DB write access from
recomputing the whole chain — keep the INSERT/SELECT-only audit role
and off-host backups below.

## Web session restore after reload (DEF-008, decision 2026-12-27)

Problem: web tokens were memory-only, so F5/reload destroyed the session
and bounced the user to login, losing their place.

Options evaluated:
1. **httpOnly refresh cookie (preferred long-term)** — refresh token
   unreadable by JS, so XSS cannot exfiltrate it; needs backend auth
   changes (Set-Cookie on login/refresh/logout, CSRF defence for the
   cookie-authenticated refresh endpoint, CORS/credentials review) plus
   mobile parity decisions. Out of scope for the web/config fix; tracked
   as the follow-up that should replace option 2.
2. **Tab-scoped `sessionStorage` refresh token (implemented)** — access
   token stays memory-only; only the refresh token is stored, under
   `fpa.refresh_token.v1`. On reload `restoreSession()` rotates it
   immediately (backend marks the presented token rotated; replaying it
   triggers reuse detection and revokes the whole family), routing is
   held on a spinner until restore settles, a rejected token is cleared,
   and a network failure keeps it for the next reload instead of
   destroying a valid session. Logout, password change and session
   expiry clear it; closing the tab clears it (shared shop-floor PCs do
   not retain sessions). Never `localStorage`.
3. Keep memory-only — safest against token exfiltration, but the F5
   defect remains.

**Trade-off, explicit:** option 2 weakens XSS resistance versus
memory-only — a same-origin XSS payload can read `sessionStorage` and
exfiltrate the refresh token, then race the legitimate tab; reuse
detection revokes the family when the spent token is replayed, which
bounds but does not prevent misuse. This was accepted because React
escaping + no `dangerouslySetInnerHTML` + CSP make XSS unlikely, the
token is tab-scoped and short-lived in practice (rotated on every
reload/401, 7-day family cap), and the F5 data-loss/UX defect was real.
If the threat model changes, revert to option 3 or implement option 1;
do not move the token to `localStorage`. Duplicating a tab copies
`sessionStorage`, so two tabs can race one refresh token and trigger
family revocation (both must sign in again) — known, accepted.

## Dev CORS origins (DEF-007)

Outside production, default `CORS_ORIGINS` is
`http://localhost:5173, http://127.0.0.1:5173, http://localhost:8081,
http://127.0.0.1:8081, http://localhost:8082, http://127.0.0.1:8082`
(Vite + Expo web ports; both host spellings because CORS origins match
exactly). Production gets **no default**: unset `CORS_ORIGINS` there is
an empty allow-list and startup refuses to boot (fail-closed), as does
`*`. Windows note: `localhost` often resolves to IPv6 `::1` first while
uvicorn/Vite bind IPv4, causing slow or failed dev connections — prefer
`http://127.0.0.1:5173` (or `:8082`) in the browser and
`VITE_BACKEND_ORIGIN=http://127.0.0.1:8000` for the proxy target.

## Residual risks / deployment requirements
- expo-crypto CSPRNG is installed and wired (FPA-QA-001); before
  production native release, verify on a real device that offline
  drafts persist encrypted across app kill + relaunch and are wiped
  on logout.
- TLS: base compose is loopback-HTTP only; production uses an external
  TLS proxy (must set HSTS) or `docker-compose.tls.yml` (HSTS in
  `web/nginx-tls.conf`) — SEC-FPA-008, verify live on the target host.
- Postgres least privilege (SEC-FPA-007): migrator/app/backup roles,
  `audit_logs` INSERT/SELECT only for the app role; encrypted nightly
  backups + retention + restore-test (SEC-FPA-010). Live PG/TLS
  verification still required on the deployment host (no Docker on the
  authoring machine).
- Photo storage: private bucket/volume, lifecycle tiering; antivirus scan
  hook recommended before go-live.
- Push notifications sandbox only; real push needs provider + approval.
- Rate limiting (login + API, finding 4) is per-process in-memory;
  multi-instance deploy needs Redis/shared limiter.
- Demo users are refused in production; first admin via one-time
  `scripts/bootstrap_admin.py` (SEC-FPA-011); JWT_SECRET >= 32 random chars.
- Dependency audit in CI; review findings before release.
