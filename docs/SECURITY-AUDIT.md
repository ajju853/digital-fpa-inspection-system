# Security Audit — Digital FPA Inspection System (2026-12-26)

Honest framing: **no system is unhackable.** This audit records what is
Implemented / Tested / Partial / Blocked, with evidence references and
residual risks. Status vocabulary: Implemented = code present (read-verified),
Tested = automated test exists in repo, Partial = control incomplete or
deployment-dependent, Blocked = could not verify in this environment.

## Verification limits of THIS audit run (read first)
- This run was **read-only code/config review**. A system execution-risk check
  on the first repo command prohibited running code, tests, git, or package
  managers inside the repo for this session. Therefore dependency audits
  (`pip-audit`, `npm audit`), secrets grep, pytest/jest/vitest, and Docker
  runtime verification were **not executed here** — status **Blocked** for
  fresh execution evidence. Commands to run are listed at the end; CI
  (`.github/workflows/ci.yml`) runs them on push/PR.
- Test evidence below cites test files present in the repo and results
  recorded earlier in `docs/SECURITY.md` (41 tests passed, 2026-12-26,
  recorded by the backend workstream — not re-run in this audit).

## OWASP API Security Top 10 (2023) mapping
| # | Risk | Status | Evidence |
|---|---|---|---|
| API1 | Broken Object Level Authorization (BOLA/IDOR) | Tested | Own-scope Inspector, 404 no existence leak; `test_security_attacks.py::test_idor_photo_report_notification`, `test_api.py::test_own_scope_visibility` (per SECURITY.md) |
| API2 | Broken Authentication | Tested | Argon2id (`backend/app/security.py`), 15-min JWT, refresh rotation + reuse family-revoke, lockout 5→15 min, login rate limit; `test_brute_force_lockout`, `test_token_tampering_and_forgery` (tamper/forged/alg-none → 401) |
| API3 | Broken Object Property Level Authorization (mass assignment / excess data) | Tested | Pydantic whitelists (`backend/app/schemas.py`), status never client-set; `test_mass_assignment_ignored` |
| API4 | Unrestricted Resource Consumption | Partial | Photo 10 MB cap + magic bytes (`test_upload_abuse`), login rate limit (`config.py` LOGIN_RATE_LIMIT). No global per-user/IP rate limit or pagination cap verified for all list/report endpoints; report generation cost unbounded — residual risk |
| API5 | Broken Function Level Authorization | Tested | Permission registry per route (`backend/app/permissions.py`); `test_privilege_escalation_blocked` (403s), contract meta-test every route requires auth except public list (per SECURITY.md) |
| API6 | Unrestricted Access to Sensitive Business Flows | Partial | Four-eyes review setting, idempotency keys on create/submit, duplicate-barcode policy. No anti-automation (CAPTCHA/device attestation) — acceptable for internal factory app, note for internet exposure |
| API7 | Server-Side Request Forgery | Implemented (by absence) | No user-supplied URL fetch feature found in reviewed code; mobile server-URL is client-side config validated by `mobile/src/lib/validate.ts` |
| API8 | Security Misconfiguration | Partial | Headers in `backend/app/main.py` (CSP `default-src 'none'`, nosniff, DENY frame, HSTS, Referrer/Permissions policy), CORS origin whitelist. Gaps: CORS `allow_methods/headers=["*"]` with credentials; dev JWT-secret fallback in `config.py` if env missing outside Compose; TLS termination is deployment-side (see DEVOPS.md) |
| API9 | Improper Inventory Management | Partial | Single versioned prefix `/api/v1`, contract tests (`test_contract.py`). No API gateway/inventory tooling; deprecated-version policy undocumented |
| API10 | Unsafe Consumption of APIs | Implemented (by absence) | Backend calls no third-party APIs; push notifications sandbox only |

Additional tested attacks (`backend/tests/test_security_attacks.py`, 12 tests):
SQLi login/search, JWT tamper/forge/alg-none, privilege escalation, mass
assignment, IDOR photo/report/notification, brute-force lockout, QR forgery +
revoked QR, upload abuse (oversized/executable/path-traversal filename),
Excel formula injection (`app/reports.py::_safe`), stored-XSS inert under JSON
+ CSP, audit hash chain fields, error responses without stack trace/SQL leak.

## OWASP MASVS (mobile) checklist summary
| Area | Status | Evidence / gap |
|---|---|---|
| MASVS-STORAGE | Implemented | Tokens only in SecureStore/Keychain-Keystore `WHEN_UNLOCKED_THIS_DEVICE_ONLY`; AsyncStorage = non-secret drafts/cache; logout wipe (`mobile/src/lib/storage.ts`). Gap: offline drafts in AsyncStorage are **not encrypted at rest** — stolen unlocked phone exposes draft data |
| MASVS-CRYPTO | Partial | No custom crypto; relies on platform keystore + TLS. No app-level DB encryption |
| MASVS-AUTH | Implemented | Short-lived access token, refresh rotation server-side, lockout; biometric unlock not implemented (Partial for shared devices) |
| MASVS-NETWORK | Partial | HTTPS enforced for production server URL (`validate.ts`, per api.ts comment); **no certificate pinning** (future ADR per code comment); dev default `http://localhost:8000` |
| MASVS-PLATFORM | Implemented | Camera/photos permission strings in `app.json`; no exported-component review possible without native build (Blocked) |
| MASVS-CODE | Partial | TypeScript, jest tests; no obfuscation/root-jailbreak detection; dependency audit in CI (non-blocking) |
| MASVS-RESILIENCE | Partial/Blocked | No anti-tamper/attestation; acceptable only if backend treats client as untrusted (it does: status recalculated server-side) |
| MASVS-PRIVACY | Implemented | Minimum fields in drafts, no analytics/tracker SDKs in `mobile/package.json` |

Web client: tokens in memory only, never localStorage (`web/src/api.ts`);
trade-off = reload forces re-login until httpOnly refresh cookie exists.

## Secrets scan (read-review; grep execution Blocked this run)
- `docker-compose.yml`: secrets via `${POSTGRES_PASSWORD:?…}` / `${JWT_SECRET:?…}`
  env interpolation — no hardcoded values. `.env.example` placeholders only.
- Known non-production defaults in code (must never reach production):
  `backend/app/config.py` dev JWT fallback; `backend/app/seed.py` demo password
  default `ChangeMe@123` (only when `SEED_DEMO_USERS=1`, `must_change_password`);
  test fixtures use the same demo password. README documents demo creds for
  local dev — rotate/disable before any shared deployment.
- QR checksum is a 4-hex-char unkeyed SHA-256 prefix (`security.py`): it is a
  typo check, **not** authentication; real control is the opaque UUID +
  revocability. Do not treat a scanned QR as proof of physical presence.
- `.gitignore` covers `.env`, `node_modules/`, `.venv/`, `*.db`, `storage/`,
  `dist/`, `coverage/`; hardened this run with `.env.*` (except example),
  `venv/`, `*.sqlite3`, logs, `tsconfig.tsbuildinfo`.

## Dependency audit
- **Blocked (not executed this run)** — see verification limits above.
- Declared deps use minimum-version ranges (`backend/requirements.txt`,
  `web/package.json`, `mobile/package.json`); lockfiles exist for web/mobile
  (`package-lock.json`), **no Python lockfile** — builds are not reproducible
  and a compromised/new release can enter silently. Residual risk.
- CI runs `pip-audit` + `npm audit --audit-level=high` as **non-blocking**
  (`|| true`): findings will not fail the build. Review CI logs before release;
  consider making high-severity findings blocking once baseline is clean.

## Container / DevOps findings (fixed this run where in scope)
- `web/Dockerfile` was **missing** while compose builds `./web` → compose web
  build would fail. Added multi-stage `web/Dockerfile` + `web/nginx.conf`
  (`/api` proxy to `api:8000`, SPA fallback, security headers).
- Backend image ran as root → added non-root `app` user in `backend/Dockerfile`.
- Compose: added `restart: unless-stopped`, API healthcheck + web
  `depends_on: service_healthy`, `no-new-privileges`, log rotation. DB port is
  not published (good). API/web ports published on all interfaces — put a TLS
  reverse proxy in front for production (DEVOPS.md).
- Docker runtime verification: **Blocked** (no Docker execution this run).

## Residual risks (honest list)
1. TLS, Postgres audit-table INSERT-only grants, off-host backups, antivirus
   scan of uploads: deployment steps, not code (DEVOPS.md).
2. In-memory per-process login rate limiter: multi-instance deploy needs a
   shared limiter (Redis) or limits multiply per instance.
3. No global rate limiting / report-cost limits (API4 Partial).
4. Offline drafts unencrypted at rest on device; no biometric app lock.
5. No cert pinning; factory Wi-Fi MITM relies on correct TLS deployment.
6. Python deps unpinned (no lockfile); audit steps non-blocking in CI.
   *Update 2026-12-27 (SEC-FPA-012): Python lockfiles exist and CI audit
   steps are now blocking (pip-audit with a single documented waiver for
   Pillow CVE-2026-137940, which has no published fix; npm audit high).
   See docs/DEPENDENCY-AUDIT.md.*
7. Dev JWT fallback + demo-user defaults are one env mistake away from prod.
8. Audit hash chain detects tampering only if verified — no scheduled
   chain-verification job exists yet.
9. Insider with legitimate QM/Admin role can still misuse access; four-eyes +
   audit reduce, not eliminate, this.

## Commands to produce fresh evidence (run outside this session / in CI)
```bash
cd backend && python -m pytest tests/test_security_attacks.py -q
pip install pip-audit && pip-audit -r backend/requirements.txt
cd web && npm audit --audit-level=high && npm test && npm run build
cd mobile && npm audit --audit-level=high && npx tsc --noEmit && npm test
grep -RInE "(password|secret|api[_-]?key)\s*=\s*['\"][^'\"]+" --exclude-dir=node_modules .
docker compose config && docker compose up --build   # runtime verification
```
